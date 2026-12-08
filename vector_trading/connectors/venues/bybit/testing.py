# ruff: noqa: S101  # a pytest module shipped inside the package: its checks are asserts
"""A stateful Bybit v5 spot stand-in over ``httpx.MockTransport``, and the contract case.

``BybitMock`` answers from ``fixtures/`` (documented response shapes) and keeps just enough state
to be a venue: it verifies ``X-BAPI-API-KEY``, ``X-BAPI-TIMESTAMP`` (inside
``[server - recv_window, server + 1000)``), ``X-BAPI-RECV-WINDOW`` and ``X-BAPI-SIGN`` over the
raw query string or the raw JSON body it received, refuses any host other than the environment's,
applies the step/tick/minimum rules, fills ``MARKET`` orders at a test mark and keeps ``LIMIT``
orders open. A ``MARKET`` create without ``marketUnit: "baseCoin"`` is refused, because this
mock's quantities are base quantities. It never opens a socket. It implements the
``ContractTransport`` surface (``writes``, ``hosts``, ``headers``, ``venue_statuses``,
``inject``, ``expire_challenge``, ``force_venue_status``, ``fill_one``).
"""

from __future__ import annotations

import asyncio
import hmac
import json
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, cast
from urllib.parse import parse_qsl

import httpx
import pytest

from vector_trading.connectors.contract import ConnectorContract, ContractTransport
from vector_trading.connectors.models import (
    ConnectorConfig,
    Environment,
    OrderStatus,
)

from .sandbox import BybitSandbox
from .wire import (
    HOSTS,
    RECV_WINDOW,
    auth_payload,
    dec,
    ms_to_dt,
    sign,
)

__all__ = [
    "API_KEY",
    "API_SECRET",
    "MARKS",
    "BybitMock",
    "ContractCase",
    "Recorded",
    "fixture",
]

FIXTURES = Path(__file__).parent / "fixtures"
MARKER = ConnectorContract.secret_marker
API_KEY = f"key-{MARKER}"
API_SECRET = f"secret-{MARKER}"

#: Test marks for the mock's immediate MARKET fills. Not venue data, and not used by the client.
MARKS: dict[str, Decimal] = {
    "BTCUSDT": Decimal("20527.77"),
    "ETHUSDT": Decimal("1600"),
}

_OPEN_STATES = frozenset({"New", "PartiallyFilled", "Untriggered", "Triggered"})
_FIRST_ORDER_ID = 1321003749386327552
_FIRST_EXEC = 0xDAB3B
_WEEK_MS = 7 * 24 * 60 * 60 * 1000

#: The expected normalization of every word the mock may send; written out, not imported.
VENUE_STATUSES: dict[str, OrderStatus] = {
    "New": OrderStatus.NEW,
    "PartiallyFilled": OrderStatus.PARTIALLY_FILLED,
    "Untriggered": OrderStatus.PENDING,
    "Triggered": OrderStatus.NEW,
    "Rejected": OrderStatus.REJECTED,
    "PartiallyFilledCanceled": OrderStatus.CANCELED,
    "Filled": OrderStatus.FILLED,
    "Cancelled": OrderStatus.CANCELED,
    "Deactivated": OrderStatus.CANCELED,
    "A_WORD_BYBIT_NEVER_SENT": OrderStatus.UNKNOWN,
}


def fixture(name: str) -> Any:
    """Load ``fixtures/<name>.json``."""
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


@dataclass(frozen=True)
class Recorded:
    """One request the mock saw, as received; the headers hold the key and the signature."""

    method: str
    host: str
    path: str
    query: str
    body: str
    key: str | None
    timestamp: str | None
    recv_window: str | None
    signature: str | None

    @property
    def params(self) -> dict[str, str]:
        return dict(parse_qsl(self.query, keep_blank_values=True))

    @property
    def payload(self) -> dict[str, Any]:
        if not self.body:
            return {}
        decoded = json.loads(self.body)
        return cast("dict[str, Any]", decoded) if isinstance(decoded, dict) else {}


def _plain(value: Decimal) -> str:
    return format(value.normalize(), "f")


class BybitMock:
    """The Bybit demo venue behind ``httpx.MockTransport(mock.handler)``."""

    def __init__(
        self,
        api_key: str = API_KEY,
        api_secret: str = API_SECRET,
        *,
        environment: Environment = Environment.SANDBOX,
        clock_behind_ms: int = 0,
        open_page: int | None = None,
    ) -> None:
        self._key = api_key
        self._secret = api_secret
        self.environment = environment
        self.server_ms = int(fixture("time")["response"]["body"]["time"])
        self.clock_behind_ms = clock_behind_ms
        self.open_page = open_page
        self.writes = 0
        self.hosts: list[str] = []
        self.headers: list[dict[str, str]] = []
        self.requests: list[Recorded] = []
        self.venue_statuses: dict[str, OrderStatus] = dict(VENUE_STATUSES)
        self.ret_msg = "OK"
        self._injected: str | None = None
        self._next_reply: httpx.Response | None = None
        self._orders: dict[str, dict[str, Any]] = {}
        self._by_link: dict[str, str] = {}
        self._fills: list[dict[str, Any]] = []
        self._next_order = _FIRST_ORDER_ID
        self._next_exec = _FIRST_EXEC
        rows = fixture("instruments")["response"]["body"]["result"]["list"]
        self._instruments = {str(row["symbol"]): row for row in rows}
        self.wallet_body: dict[str, Any] = fixture("wallet_balance")["response"]["body"]

    # ------------------------------------------------------------------ ContractTransport surface

    def client_clock(self) -> datetime:
        """The connector's clock: the venue's time minus ``clock_behind_ms``."""
        return ms_to_dt(self.server_ms) - timedelta(milliseconds=self.clock_behind_ms)

    def inject(self, kind: str) -> None:
        """Fail the next signed request (rate_limited, unavailable) or create (rejected, halted)."""
        if kind not in {"rate_limited", "unavailable", "rejected", "halted"}:
            raise ValueError(kind)
        self._injected = kind

    def expire_challenge(self) -> None:
        """Bybit has no challenge step."""

    def force_venue_status(self, client_order_id: str, raw: str) -> None:
        """Set the ``orderStatus`` of the order whose ``orderLinkId`` is ``client_order_id``."""
        order_id = self._by_link[client_order_id]
        self._orders[order_id]["orderStatus"] = raw
        self._orders[order_id]["_forced"] = True

    def fill_one(self, client_order_ids: Sequence[str]) -> str:
        """Fill exactly one open order among ``client_order_ids``; return its id."""
        for link in client_order_ids:
            order = self._orders.get(self._by_link.get(link, ""))
            if order is None or order["orderStatus"] not in _OPEN_STATES:
                continue
            self._execute(order, dec(order["price"], "price"))
            return link
        raise KeyError("no open order among the submitted ids")

    # ------------------------------------------------------------------ test hooks

    def reply_next(self, response: httpx.Response) -> None:
        """Answer the next signed request with ``response`` (any shape, for edge cases)."""
        self._next_reply = response

    def add_order(self, **fields: Any) -> str:
        """Insert a ready-made order row (tests that need a state the API cannot reach)."""
        order_id = str(self._next_order)
        self._next_order += 1
        row = {
            "orderId": order_id,
            "orderLinkId": f"external-{order_id[-4:]}",
            "symbol": "BTCUSDT",
            "price": "1000.0",
            "qty": "0.005",
            "side": "Buy",
            "orderStatus": "New",
            "rejectReason": "EC_NoError",
            "avgPrice": "",
            "cumExecQty": "0",
            "timeInForce": "GTC",
            "orderType": "Limit",
            "marketUnit": "",
            "createdTime": str(self.server_ms),
            "updatedTime": str(self.server_ms),
            **fields,
        }
        self._orders[order_id] = row
        self._by_link[str(row["orderLinkId"])] = order_id
        return order_id

    def use_fills(self, rows: Sequence[dict[str, Any]]) -> None:
        """Replace the generated executions with fixed rows."""
        self._fills = [dict(row) for row in rows]

    # ------------------------------------------------------------------ replies

    def _envelope(self, result: Any, status: int = 200, ret_code: int = 0) -> httpx.Response:
        body = {
            "retCode": ret_code,
            "retMsg": self.ret_msg if ret_code == 0 else "refused",
            "result": result,
            "retExtInfo": {},
            "time": self.server_ms,
        }
        return httpx.Response(status, json=body)

    def _error(self, name: str) -> httpx.Response:
        entry = fixture("errors")[name]
        body = dict(entry["body"])
        if self.ret_msg != "OK":
            body["retMsg"] = self.ret_msg
        return httpx.Response(entry["status"], json=body)

    # ------------------------------------------------------------------ routing

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        query = request.url.query.decode("ascii")
        body = request.content.decode("utf-8") if request.content else ""
        host = request.url.host
        self.hosts.append(host)
        self.headers.append({name.lower(): value for name, value in request.headers.items()})
        self.requests.append(
            Recorded(
                request.method,
                host,
                path,
                query,
                body,
                request.headers.get("X-BAPI-API-KEY"),
                request.headers.get("X-BAPI-TIMESTAMP"),
                request.headers.get("X-BAPI-RECV-WINDOW"),
                request.headers.get("X-BAPI-SIGN"),
            )
        )
        if host not in HOSTS[self.environment]:
            return httpx.Response(421, json={"retCode": 10017, "retMsg": "Route not found."})
        params = dict(parse_qsl(query, keep_blank_values=True))
        if request.method == "GET" and path == "/v5/market/time":
            seconds, millis = divmod(self.server_ms, 1000)
            nano = f"{seconds}{millis:03d}000000"
            return self._envelope({"timeSecond": str(seconds), "timeNano": nano})
        if request.method == "GET" and path == "/v5/market/instruments-info":
            rows = list(self._instruments.values()) if params.get("category") == "spot" else []
            return self._envelope({"category": "spot", "list": rows})
        if request.method == "GET" and path == "/v5/market/tickers":
            return self._ticker_reply(params)
        if self._injected in {"rate_limited", "unavailable"}:
            kind, self._injected = self._injected, None
            return self._error(kind)
        denied = self._authorize(request, query, body)
        if denied is not None:
            return denied
        if self._next_reply is not None:
            reply, self._next_reply = self._next_reply, None
            return reply
        if request.method == "GET":
            if path == "/v5/account/wallet-balance" and params.get("accountType") == "UNIFIED":
                return httpx.Response(200, json=self.wallet_body)
            if path == "/v5/order/realtime":
                return self._realtime_reply(params)
            if path == "/v5/execution/list":
                return self._executions_reply(params)
        if request.method == "POST" and request.headers.get("Content-Type") == "application/json":
            payload = json.loads(body, parse_float=Decimal) if body else {}
            if path == "/v5/order/create":
                return self._create(cast("dict[str, Any]", payload))
            if path == "/v5/order/cancel":
                return self._cancel(cast("dict[str, Any]", payload))
        return self._error("route")

    def _authorize(self, request: httpx.Request, query: str, body: str) -> httpx.Response | None:
        key = request.headers.get("X-BAPI-API-KEY")
        if key is None or key != self._key:
            return self._error("bad_key")
        stamp = request.headers.get("X-BAPI-TIMESTAMP") or ""
        window = request.headers.get("X-BAPI-RECV-WINDOW") or ""
        if not stamp.isdigit() or window != RECV_WINDOW:
            return self._error("timestamp")
        if not self.server_ms - int(window) <= int(stamp) < self.server_ms + 1000:
            return self._error("timestamp")
        signed_part = body if request.method == "POST" else query
        expected = sign(self._secret, auth_payload(stamp, key, window, signed_part))
        received = request.headers.get("X-BAPI-SIGN") or ""
        if not hmac.compare_digest(received.encode("utf-8"), expected.encode("utf-8")):
            return self._error("bad_signature")
        return None

    def _ticker_reply(self, params: dict[str, str]) -> httpx.Response:
        body = fixture("tickers")["response"]["body"]
        row = body["result"]["list"][0]
        if params.get("category") != "spot" or params.get("symbol") != row["symbol"]:
            return self._error("symbol")
        return httpx.Response(200, json=body)

    # ------------------------------------------------------------------ orders

    @staticmethod
    def _public(order: dict[str, Any]) -> dict[str, Any]:
        return {key: value for key, value in order.items() if not key.startswith("_")}

    def _realtime_reply(self, params: dict[str, str]) -> httpx.Response:
        if params.get("category") != "spot":
            return self._error("parameter")
        link = params.get("orderLinkId")
        if link is not None:
            order = self._orders.get(self._by_link.get(link, ""))
            rows = [self._public(order)] if order is not None else []
            return self._envelope({"category": "spot", "list": rows, "nextPageCursor": ""})
        rows = [
            self._public(order)
            for order in self._orders.values()
            if order["orderStatus"] in _OPEN_STATES or order.get("_forced")
        ]
        rows.sort(key=lambda row: int(row["orderId"]), reverse=True)
        limit = min(int(params.get("limit", "20")), 50)
        if self.open_page is not None:
            limit = min(limit, self.open_page)
        start = 0
        cursor = params.get("cursor")
        if cursor:
            if not cursor.startswith("page_args%3D") or not cursor.endswith("%26"):
                return self._error("parameter")
            start = int(cursor[len("page_args%3D") : -len("%26")])
        page = rows[start : start + limit]
        following = start + limit
        token = f"page_args%3D{following}%26" if following < len(rows) else ""
        return self._envelope({"category": "spot", "list": page, "nextPageCursor": token})

    def _instrument_error(self, payload: dict[str, Any]) -> httpx.Response | None:
        """Refuse a body this mock's venue would refuse; ``None`` when it is acceptable."""
        string_fields = ("category", "symbol", "side", "orderType", "qty", "orderLinkId")
        if any(not isinstance(payload.get(name), str) for name in string_fields):
            return self._error("parameter")
        if payload.get("isLeverage") != 0 or payload.get("orderFilter") != "Order":
            return self._error("parameter")
        if any(isinstance(value, (float, Decimal)) for value in payload.values()):
            return self._error("parameter")
        instrument = self._instruments.get(str(payload["symbol"]))
        if payload["category"] != "spot" or instrument is None:
            return self._error("symbol")
        if payload["side"] not in {"Buy", "Sell"}:
            return self._error("parameter")
        lots = instrument["lotSizeFilter"]
        quantity = dec(payload["qty"], "qty")
        if quantity <= 0 or quantity % dec(lots["basePrecision"]) != 0:
            return self._error("quantity_decimals")
        if quantity < dec(lots["minOrderQty"]):
            return self._error("quantity_low")
        if payload["orderType"] == "Market":
            if payload.get("marketUnit") != "baseCoin" or "price" in payload:
                return self._error("parameter")
            if payload.get("timeInForce") != "IOC":
                return self._error("parameter")
            if quantity > dec(lots["maxMarketOrderQty"]):
                return self._error("quantity_high")
            return None
        if payload["orderType"] != "Limit" or "marketUnit" in payload:
            return self._error("parameter")
        if payload.get("timeInForce") not in {"GTC", "IOC", "FOK"}:
            return self._error("parameter")
        raw_price = payload.get("price")
        if not isinstance(raw_price, str):
            return self._error("parameter")
        price = dec(raw_price, "price")
        if price <= 0 or price % dec(instrument["priceFilter"]["tickSize"]) != 0:
            return self._error("price_decimals")
        if quantity > dec(lots["maxLimitOrderQty"]):
            return self._error("quantity_high")
        if quantity * price < dec(lots["minOrderAmt"]):
            return self._error("notional_low")
        return None

    def _create(self, payload: dict[str, Any]) -> httpx.Response:
        if self._injected in {"rejected", "halted"}:
            kind, self._injected = self._injected, None
            return self._error("insufficient" if kind == "rejected" else "halted")
        refused = self._instrument_error(payload)
        if refused is not None:
            return refused
        link = str(payload["orderLinkId"])
        if link in self._by_link:
            return self._error("duplicate")
        order_id = str(self._next_order)
        self._next_order += 1
        market = payload["orderType"] == "Market"
        order: dict[str, Any] = {
            "orderId": order_id,
            "orderLinkId": link,
            "blockTradeId": "",
            "symbol": payload["symbol"],
            "price": "0" if market else payload["price"],
            "qty": payload["qty"],
            "side": payload["side"],
            "isLeverage": "0",
            "positionIdx": 0,
            "orderStatus": "New",
            "cancelType": "UNKNOWN",
            "rejectReason": "EC_NoError",
            "avgPrice": "",
            "leavesQty": payload["qty"],
            "cumExecQty": "0",
            "cumExecValue": "0",
            "timeInForce": payload["timeInForce"],
            "orderType": payload["orderType"],
            "marketUnit": payload.get("marketUnit", ""),
            "createdTime": str(self.server_ms),
            "updatedTime": str(self.server_ms),
        }
        self._orders[order_id] = order
        self._by_link[link] = order_id
        self.writes += 1
        if market:
            self._execute(order, MARKS.get(str(order["symbol"]), Decimal(1)))
        return self._envelope({"orderId": order_id, "orderLinkId": link})

    def _execute(self, order: dict[str, Any], price: Decimal) -> None:
        """Fill the whole order at ``price``; the venue clock moves one millisecond."""
        self.server_ms += 1
        quantity = dec(order["qty"], "qty")
        order.update(
            orderStatus="Filled",
            cumExecQty=order["qty"],
            leavesQty="0",
            avgPrice=_plain(price),
            cumExecValue=_plain(quantity * price),
            updatedTime=str(self.server_ms),
        )
        order.pop("_forced", None)
        exec_id = f"e0cbe81d-0f18-5866-9415-cf319b{self._next_exec:06x}"
        self._next_exec += 1
        buy = order["side"] == "Buy"
        fee = quantity * Decimal("0.001") if buy else quantity * price * Decimal("0.001")
        self._fills.append(
            {
                "symbol": order["symbol"],
                "orderType": order["orderType"],
                "orderLinkId": order["orderLinkId"],
                "side": order["side"],
                "orderId": order["orderId"],
                "leavesQty": "0",
                "execTime": str(self.server_ms),
                "feeCurrency": str(order["symbol"])[:-4] if buy else "USDT",
                "isMaker": False,
                "execFee": _plain(fee),
                "feeRate": "0.001",
                "execId": exec_id,
                "execPrice": _plain(price),
                "orderQty": order["qty"],
                "orderPrice": order["price"],
                "execValue": _plain(quantity * price),
                "execType": "Trade",
                "execQty": order["qty"],
                "seq": self._next_exec,
            }
        )

    def _cancel(self, payload: dict[str, Any]) -> httpx.Response:
        link = str(payload.get("orderLinkId") or "")
        order = self._orders.get(self._by_link.get(link, ""))
        if (
            payload.get("category") != "spot"
            or order is None
            or order["symbol"] != payload.get("symbol")
            or order["orderStatus"] not in _OPEN_STATES
        ):
            return self._error("order_gone")
        order["orderStatus"] = "Cancelled"
        order["updatedTime"] = str(self.server_ms)
        order.pop("_forced", None)
        self.writes += 1
        return self._envelope({"orderId": order["orderId"], "orderLinkId": link})

    def _executions_reply(self, params: dict[str, str]) -> httpx.Response:
        if params.get("category") != "spot":
            return self._error("parameter")
        start = params.get("startTime")
        end = params.get("endTime")
        if (start is None) != (end is None):
            return self._error("parameter")
        if start is not None and end is not None:
            low, high = int(start), int(end)
            if high < low or high - low > _WEEK_MS:
                return self._error("parameter")
        else:
            low, high = self.server_ms - _WEEK_MS, self.server_ms
        rows = [row for row in self._fills if low <= int(row["execTime"]) <= high]
        rows.sort(key=lambda row: (int(row["execTime"]), str(row["execId"])), reverse=True)
        limit = min(int(params.get("limit", "50")), 100)
        offset = int(params.get("cursor") or "0")
        page = rows[offset : offset + limit]
        following = offset + limit
        token = str(following) if following < len(rows) else ""
        return self._envelope({"category": "spot", "list": page, "nextPageCursor": token})


class ContractCase(ConnectorContract):
    """The core contract suite over ``BybitSandbox`` and ``BybitMock``."""

    connector_class: type[Any] = BybitSandbox

    def credentials(self) -> dict[str, str]:
        return {"api_key": API_KEY, "api_secret": API_SECRET}

    def bad_credentials(self) -> dict[str, str]:
        return {"api_key": API_KEY, "api_secret": f"wrong-{MARKER}"}

    @pytest.fixture
    def mock(self) -> BybitMock:
        return BybitMock()

    @pytest.fixture
    def config(self) -> ConnectorConfig:
        # A page of two fills: three market fills need two pages, and a resume returns the rest.
        return ConnectorConfig(
            connector_id="bybit-sandbox",
            account="main",
            environment=Environment.SANDBOX,
            fields=self.credentials(),
            options={"fills_page_size": "2"},
        )

    @pytest.fixture
    def connector(self, config: ConnectorConfig, mock: BybitMock) -> Iterator[BybitSandbox]:
        http = httpx.AsyncClient(transport=httpx.MockTransport(mock.handler))
        yield BybitSandbox(config, http=http, clock=mock.client_clock)
        asyncio.run(http.aclose())

    @pytest.fixture
    def transport(self, mock: BybitMock) -> ContractTransport:
        return cast("ContractTransport", mock)

    def test_22d_base_url_is_normalized(  # type: ignore[override]
        self, connector: BybitSandbox, config: ConnectorConfig, mock: BybitMock
    ) -> None:
        """C9 with the mock transport; the base probe builds a connector that would go live."""
        canonical = connector.resolve_base_url(config.environment)
        assert canonical == "https://api-demo.bybit.com"
        for suffix in ("/", "//"):
            dirty = replace(config, base_url=f"{canonical}{suffix}")
            probe = BybitMock()
            http = httpx.AsyncClient(transport=httpx.MockTransport(probe.handler))
            variant = self.connector_class(dirty, http=http, clock=probe.client_clock)
            try:
                assert variant.resolve_base_url(config.environment) == canonical
                asyncio.run(self._exercise_every_request(variant))
                assert all("//v5" not in item.path for item in probe.requests)
            finally:
                asyncio.run(http.aclose())
