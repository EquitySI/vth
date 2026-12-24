# ruff: noqa: S101  # a pytest module shipped inside the package: its checks are asserts
"""A stateful Binance spot stand-in over ``httpx.MockTransport`` and its contract case.

``BinanceMock`` answers from ``fixtures/`` (response shapes of the pinned docs, placeholder values)
and keeps just enough state to be a venue: it verifies the ``X-MBX-APIKEY`` header, the HMAC
signature and the timestamp window exactly as Binance documents, applies the lot and tick filters,
fills ``MARKET`` orders at the fixture mark and keeps ``LIMIT`` orders open. It never opens a
socket. It implements the ``ContractTransport`` surface (``writes``, ``hosts``, ``venue_statuses``,
``inject``, ``expire_challenge``, ``force_venue_status``).
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, cast
from urllib.parse import parse_qsl

import httpx
import pytest

from vector_trading.connectors.contract import (
    ConnectorContract,
    ContractTransport,
)
from vector_trading.connectors.models import (
    ConnectorConfig,
    Environment,
    OrderStatus,
)

from .sandbox import BinanceSandbox
from .wire import ms_to_dt

__all__ = ["API_KEY", "API_SECRET", "BinanceMock", "ContractCase", "fixture"]

FIXTURES = Path(__file__).parent / "fixtures"
MARKER = ConnectorContract.secret_marker
API_KEY = f"key-{MARKER}"
API_SECRET = f"secret-{MARKER}"

_TERMINAL = {"FILLED", "CANCELED", "REJECTED", "EXPIRED", "EXPIRED_IN_MATCH"}
_FIRST_TRADE_ID = 500
_FIRST_ORDER_ID = 1000

#: The expected normalization of every word the mock may send; written out, not imported.
VENUE_STATUSES: dict[str, OrderStatus] = {
    "NEW": OrderStatus.NEW,
    "PENDING_NEW": OrderStatus.PENDING,
    "PARTIALLY_FILLED": OrderStatus.PARTIALLY_FILLED,
    "FILLED": OrderStatus.FILLED,
    "CANCELED": OrderStatus.CANCELED,
    "PENDING_CANCEL": OrderStatus.UNKNOWN,
    "REJECTED": OrderStatus.REJECTED,
    "EXPIRED": OrderStatus.EXPIRED,
    "EXPIRED_IN_MATCH": OrderStatus.EXPIRED,
    "A_WORD_BINANCE_NEVER_SENT": OrderStatus.UNKNOWN,
}


def fixture(name: str) -> Any:
    """Load ``fixtures/<name>.json``."""
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


@dataclass(frozen=True)
class Recorded:
    """One request the mock saw (the raw query holds the timestamp and signature)."""

    method: str
    path: str
    query: str
    api_key: str | None

    @property
    def params(self) -> dict[str, str]:
        return dict(parse_qsl(self.query, keep_blank_values=True))


def _reply(status: int, body: Any, headers: dict[str, str] | None = None) -> httpx.Response:
    return httpx.Response(status, json=body, headers=headers or {})


def _error(name: str) -> httpx.Response:
    entry = fixture("errors")[name]
    return _reply(entry["status"], entry["body"], entry["headers"])


class BinanceMock:
    """The venue behind ``httpx.MockTransport(mock.handler)``."""

    def __init__(
        self, api_key: str = API_KEY, api_secret: str = API_SECRET, *, clock_behind_ms: int = 0
    ) -> None:
        self._key = api_key
        self._secret = api_secret
        self.server_ms: int = fixture("server_time")["response"]["body"]["serverTime"]
        self.clock_behind_ms = clock_behind_ms
        #: The venue's clock while it answered the last request, without the way back.
        self.answered_ms = self.server_ms
        self.writes = 0
        self.hosts: list[str] = []
        self.headers: list[dict[str, str]] = []
        self.requests: list[Recorded] = []
        self.venue_statuses: dict[str, OrderStatus] = dict(VENUE_STATUSES)
        self._injected: str | None = None
        self._delays: dict[str, list[tuple[int, int]]] = {}
        self._refused_stamps: list[tuple[str, str]] = []
        self._orders: dict[int, dict[str, Any]] = {}
        self._next_order = _FIRST_ORDER_ID
        self._trades: dict[str, list[dict[str, Any]]] = {}
        self._next_trade = _FIRST_TRADE_ID
        info = fixture("exchange_info")["response"]["body"]["symbols"]
        self._symbols = {item["symbol"]: item for item in info}
        self._marks = {
            row["symbol"]: Decimal(row["price"])
            for row in fixture("ticker_price")["response"]["body"]
        }
        self.account_body: dict[str, Any] = fixture("account")["response"]["body"]

    # ------------------------------------------------------------------ ContractTransport

    def client_clock(self) -> datetime:
        """The connector's clock: the venue's time minus ``clock_behind_ms``."""
        return ms_to_dt(self.server_ms) - timedelta(milliseconds=self.clock_behind_ms)

    def inject(self, kind: str) -> None:
        """Fail the next matching request: rate_limited, unavailable, rejected, halted."""
        if kind not in {"rate_limited", "unavailable", "rejected", "halted"}:
            raise ValueError(kind)
        self._injected = kind

    def delay(self, path: str, *, out_ms: int = 0, back_ms: int = 0) -> None:
        """Make the next request to ``path`` that has no delay yet slow on its way out, on its way
        back or on both. Time passes for the venue and for ``client_clock`` alike."""
        self._delays.setdefault(path, []).append((out_ms, back_ms))

    def refuse_timestamp(self, method: str, path: str, times: int = 1) -> None:
        """Answer the next ``times`` signed requests of this route with ``-1021``."""
        self._refused_stamps += [(method, path)] * times

    def forget_faults(self) -> None:
        """Drop every delay and refused timestamp that no request has met yet."""
        self._delays.clear()
        self._refused_stamps.clear()

    def expire_challenge(self) -> None:
        """Binance has no challenge step."""

    def force_venue_status(self, client_order_id: str, raw: str) -> None:
        """Set the status word of the order whose ``newClientOrderId`` is ``client_order_id``."""
        for order in self._orders.values():
            if order["clientOrderId"] == client_order_id:
                order["status"] = raw
                return
        raise KeyError(client_order_id)

    def fill_one(self, client_order_ids: Sequence[str]) -> str:
        """Fill exactly one open order among ``client_order_ids``; return its client order id.

        The venue picks the first in submission order, never the caller's guess: the contract
        suite uses this to prove a fill is attributed only when the venue echoes the order id.
        """
        wanted = set(client_order_ids)
        for order in self._orders.values():
            if order["clientOrderId"] not in wanted or order["status"] in _TERMINAL:
                continue
            quantity = Decimal(order["origQty"])
            price = Decimal(order["price"]) if order["price"] != "0.00000000" else Decimal(0)
            if price <= 0:
                price = self._marks[order["symbol"]]
            self._trade(order, price)
            order.update(
                status="FILLED",
                executedQty=order["origQty"],
                cummulativeQuoteQty=str(quantity * price),
            )
            return str(order["clientOrderId"])
        raise KeyError(next(iter(wanted), "no open order"))

    def add_order(self, **fields: Any) -> int:
        """Insert a ready-made order (tests that need a state the API cannot reach)."""
        order_id = self._next_order
        self._next_order += 1
        self._orders[order_id] = {"orderId": order_id, "orderListId": -1, **fields}
        return order_id

    # ------------------------------------------------------------------ routing

    def handler(self, request: httpx.Request) -> httpx.Response:
        waiting = self._delays.get(request.url.path)
        out_ms, back_ms = waiting.pop(0) if waiting else (0, 0)
        self.server_ms += out_ms
        self.answered_ms = self.server_ms
        try:
            return self._answer(request)
        finally:
            self.server_ms += back_ms

    def _answer(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.hosts.append(request.url.host)
        self.headers.append(dict(request.headers))
        self.requests.append(
            Recorded(
                request.method,
                path,
                request.url.query.decode(),
                request.headers.get("X-MBX-APIKEY"),
            )
        )
        if path == "/api/v3/time":
            return _reply(200, {"serverTime": self.server_ms})
        if self._injected in {"rate_limited", "unavailable"}:
            kind, self._injected = self._injected, None
            return _error("rate_limited" if kind == "rate_limited" else "unavailable")
        if path == "/api/v3/exchangeInfo":
            return _reply(200, fixture("exchange_info")["response"]["body"])
        if path == "/api/v3/ticker/price":
            return _reply(200, fixture("ticker_price")["response"]["body"])
        if path == "/api/v3/ticker/bookTicker":
            body = fixture("book_ticker")["response"]["body"]
            params = dict(parse_qsl(request.url.query.decode()))
            if params.get("symbol") != body["symbol"]:
                return _error("bad_symbol")
            return _reply(200, body)
        denied = self._authorize(request)
        if denied is not None:
            return denied
        params = dict(parse_qsl(request.url.query.decode().rpartition("&signature=")[0]))
        route = (request.method, path)
        if route == ("GET", "/api/v3/account"):
            return _reply(200, self.account_body)
        if route == ("POST", "/api/v3/order"):
            return self._post_order(params)
        if route == ("DELETE", "/api/v3/order"):
            return self._delete_order(params)
        if route == ("GET", "/api/v3/order"):
            found = self._find(params)
            return _reply(200, found) if found else _error("no_such_order")
        if route == ("GET", "/api/v3/openOrders"):
            rows = [o for o in self._orders.values() if o["status"] not in _TERMINAL]
            return _reply(200, list(reversed(rows)))
        if route == ("GET", "/api/v3/myTrades"):
            return self._my_trades(params)
        return _reply(404, {"code": -1121, "msg": "Invalid symbol."})

    def _authorize(self, request: httpx.Request) -> httpx.Response | None:
        if request.headers.get("X-MBX-APIKEY") != self._key:
            return _error("bad_key")
        query = request.url.query.decode()
        payload, _, signature = query.rpartition("&signature=")
        expected = hmac.new(self._secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            return _error("bad_signature")
        params = dict(parse_qsl(payload))
        stamp = int(params["timestamp"])
        window = float(params.get("recvWindow", "5000"))
        if not (stamp < self.server_ms + 1000 and self.server_ms - stamp <= window):
            return _error("timestamp")
        route = (request.method, request.url.path)
        if route in self._refused_stamps:
            self._refused_stamps.remove(route)
            return _error("timestamp")
        return None

    # ------------------------------------------------------------------ orders

    def _filters(self, symbol: str) -> dict[str, dict[str, Any]]:
        return {f["filterType"]: f for f in self._symbols[symbol]["filters"]}

    def _find(self, params: dict[str, str]) -> dict[str, Any] | None:
        for order in self._orders.values():
            if order["symbol"] != params.get("symbol"):
                continue
            if params.get("origClientOrderId") == order["clientOrderId"] or params.get(
                "orderId"
            ) == str(order["orderId"]):
                return order
        return None

    def _post_order(self, params: dict[str, str]) -> httpx.Response:
        self.writes += 1
        if self._injected in {"rejected", "halted"}:
            kind, self._injected = self._injected, None
            return _error("rejected" if kind == "rejected" else "trading_disabled")
        symbol = params["symbol"]
        if symbol not in self._symbols:
            return _error("bad_symbol")
        filters = self._filters(symbol)
        quantity = Decimal(params["quantity"])
        lot = filters["LOT_SIZE"]
        if (
            quantity % Decimal(lot["stepSize"]) != 0
            or quantity < Decimal(lot["minQty"])
            or quantity > Decimal(lot["maxQty"])
        ):
            return _error("filter_failure")
        kind = params["type"]
        if kind == "LIMIT":
            price = Decimal(params["price"])
            if price % Decimal(filters["PRICE_FILTER"]["tickSize"]) != 0:
                return _error("filter_failure")
            if params.get("timeInForce") not in {"GTC", "IOC", "FOK"}:
                return _reply(400, {"code": -1102, "msg": "Mandatory parameter was not sent."})
        elif "price" in params or "timeInForce" in params:
            return _reply(400, {"code": -1106, "msg": "Parameter was sent when not required."})
        client_id = params["newClientOrderId"]
        for other in self._orders.values():
            if (
                other["symbol"] == symbol
                and other["clientOrderId"] == client_id
                and other["status"] != "FILLED"
            ):
                return _error("duplicate")
        order_id = self._next_order
        self._next_order += 1
        order: dict[str, Any] = {
            "symbol": symbol,
            "orderId": order_id,
            "orderListId": -1,
            "clientOrderId": client_id,
            "transactTime": self.server_ms,
            "updateTime": self.server_ms,
            "time": self.server_ms,
            "price": params.get("price", "0.00000000"),
            "origQty": params["quantity"],
            "executedQty": "0.00000000",
            "cummulativeQuoteQty": "0.00000000",
            "status": "NEW",
            "timeInForce": params.get("timeInForce", "GTC"),
            "type": kind,
            "side": params["side"],
            "fills": [],
        }
        if kind == "MARKET":
            mark = self._marks[symbol]
            self._trade(order, mark)
            order.update(
                status="FILLED",
                executedQty=params["quantity"],
                cummulativeQuoteQty=str(quantity * mark),
            )
        self._orders[order_id] = order
        return _reply(200, order)

    def _trade(self, order: dict[str, Any], price: Decimal) -> None:
        trade_id = self._next_trade
        self._next_trade += 1
        quantity = Decimal(order["origQty"])
        self._trades.setdefault(order["symbol"], []).append(
            {
                "symbol": order["symbol"],
                "id": trade_id,
                "orderId": order["orderId"],
                "orderListId": -1,
                "price": str(price),
                "qty": str(quantity),
                "quoteQty": str(quantity * price),
                "commission": "0.00100000",
                "commissionAsset": "BNB",
                "time": self.server_ms + trade_id,
                "isBuyer": order["side"] == "BUY",
                "isMaker": False,
                "isBestMatch": True,
            }
        )

    def _delete_order(self, params: dict[str, str]) -> httpx.Response:
        self.writes += 1
        order = self._find(params)
        if order is None or order["status"] in _TERMINAL:
            return _error("cancel_unknown")
        order["status"] = "CANCELED"
        return _reply(200, {**order, "origClientOrderId": order["clientOrderId"]})

    def _my_trades(self, params: dict[str, str]) -> httpx.Response:
        if "symbol" not in params:
            return _reply(400, {"code": -1102, "msg": "Mandatory parameter 'symbol' missing."})
        start = int(params.get("fromId", "0"))
        limit = int(params.get("limit", "500"))
        rows = [t for t in self._trades.get(params["symbol"], []) if t["id"] >= start]
        return _reply(200, rows[:limit])


class ContractCase(ConnectorContract):
    """The core contract suite over ``BinanceSandbox`` (or a subclass's ``connector_class``) and
    ``BinanceMock``."""

    connector_class: type[Any] = BinanceSandbox

    def credentials(self) -> dict[str, str]:
        return {"api_key": API_KEY, "api_secret": API_SECRET}

    def bad_credentials(self) -> dict[str, str]:
        return {"api_key": API_KEY, "api_secret": f"wrong-{MARKER}"}

    def foreign_cursor(self) -> str:
        """A well-formed payload whose MAC this account never issued."""
        return f"bn1:BTCUSDT=1:{'0' * 64}"

    @pytest.fixture
    def mock(self) -> BinanceMock:
        return BinanceMock()

    @pytest.fixture
    def config(self) -> ConnectorConfig:
        # A page of two fills: three market fills need two pages, and a resume returns the rest.
        return ConnectorConfig(
            connector_id=self.connector_class.id,
            account="main",
            environment=Environment.SANDBOX,
            fields=self.credentials(),
            options={"fills_page_size": "2"},
        )

    @pytest.fixture
    def connector(self, config: ConnectorConfig, mock: BinanceMock) -> BinanceSandbox:
        http = httpx.AsyncClient(transport=httpx.MockTransport(mock.handler))
        return cast(
            BinanceSandbox,
            self.connector_class(config, http=http, clock=mock.client_clock),
        )

    @pytest.fixture
    def transport(self, mock: BinanceMock) -> ContractTransport:
        return cast(ContractTransport, mock)  # structurally a ContractTransport

    def test_22d_base_url_is_normalized(  # type: ignore[override]
        self, connector: BinanceSandbox, config: ConnectorConfig, mock: BinanceMock
    ) -> None:
        """C9 with the mock transport; the base probe builds a connector that would go live."""
        canonical = connector.resolve_base_url(config.environment)
        if canonical is None:
            pytest.skip("the connector resolves no base URL")
        assert not canonical.endswith("/")
        for suffix in ("/", "//"):
            dirty = replace(config, base_url=f"{canonical}{suffix}")
            probe = BinanceMock()
            http = httpx.AsyncClient(
                base_url=canonical, transport=httpx.MockTransport(probe.handler)
            )
            variant = self.connector_class(dirty, http=http, clock=probe.client_clock)
            try:
                assert variant.resolve_base_url(config.environment) == canonical
                asyncio.run(self._exercise_every_request(variant))
            finally:
                asyncio.run(http.aclose())
