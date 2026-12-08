# a test module shipped inside the package: asserts and placeholders
# ruff: noqa: S101  # a pytest module shipped inside the package: its checks are asserts
"""A stateful OKX v5 spot stand-in over ``httpx.MockTransport``, and the contract case.

``OkxMock`` answers from ``fixtures/`` (documented response shapes, placeholder values) and keeps
just enough state to be a venue: it verifies ``OK-ACCESS-KEY``, ``OK-ACCESS-PASSPHRASE``, the ISO
millisecond ``OK-ACCESS-TIMESTAMP`` and ``OK-ACCESS-SIGN`` exactly as OKX documents, requires the
``x-simulated-trading: 1`` header in SANDBOX and refuses it in LIVE, applies the lot/tick/minimum
rules, fills MARKET orders at a test mark and keeps LIMIT orders open. It never opens a socket.
It implements the ``ContractTransport`` surface (``writes``, ``hosts``, ``venue_statuses``,
``inject``, ``expire_challenge``, ``force_venue_status``).
"""

from __future__ import annotations

import asyncio
import hmac
import json
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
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

from .sandbox import OkxSandbox
from .wire import (
    auth_payload,
    dec,
    dt_to_ms,
    ms_to_dt,
    sign,
    venue_client_order_id,
)

__all__ = [
    "API_KEY",
    "API_SECRET",
    "MARKS",
    "PASSPHRASE",
    "ContractCase",
    "OkxMock",
    "Recorded",
    "fixture",
]

FIXTURES = Path(__file__).parent / "fixtures"
MARKER = ConnectorContract.secret_marker
API_KEY = f"key-{MARKER}"
API_SECRET = f"secret-{MARKER}"
PASSPHRASE = f"pass-{MARKER}"

#: Test marks for the mock's immediate MARKET fills. Not venue data, and not used by the client.
MARKS: dict[str, Decimal] = {
    "BTC-USDT": Decimal("50000"),
    "ETH-USDT": Decimal("3000"),
}

_TERMINAL = frozenset({"filled", "canceled", "mmp_canceled"})
_OPEN_STATES = frozenset({"live", "partially_filled"})
_FIRST_ORDER_ID = 100000000000000001
_FIRST_BILL_ID = 744876980
_FIRST_TRADE_ID = 744876981
_MAX_LIMIT = 100

#: The expected normalization of every word the mock may send; written out, not imported.
VENUE_STATUSES: dict[str, OrderStatus] = {
    "live": OrderStatus.NEW,
    "partially_filled": OrderStatus.PARTIALLY_FILLED,
    "filled": OrderStatus.FILLED,
    "canceled": OrderStatus.CANCELED,
    "mmp_canceled": OrderStatus.CANCELED,
    "A_WORD_OKX_NEVER_SENT": OrderStatus.UNKNOWN,
}


def fixture(name: str) -> Any:
    """Load ``fixtures/<name>.json`` (a sanitized recorded pair)."""
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


@dataclass(frozen=True)
class Recorded:
    """One request the mock saw; the headers hold the key, passphrase and signature."""

    method: str
    path: str
    query: str
    body: str
    key: str | None
    passphrase: str | None
    timestamp: str | None
    signature: str | None
    simulated: str | None

    @property
    def params(self) -> dict[str, str]:
        return dict(parse_qsl(self.query, keep_blank_values=True))

    @property
    def payload(self) -> dict[str, Any]:
        if not self.body:
            return {}
        parsed = json.loads(self.body)
        return cast("dict[str, Any]", parsed) if isinstance(parsed, dict) else {}


def _reply(status: int, body: Any, headers: dict[str, str] | None = None) -> httpx.Response:
    return httpx.Response(status, json=body, headers=headers or {})


def _error(name: str) -> httpx.Response:
    entry = fixture("errors")[name]
    return _reply(entry["status"], entry["body"], entry.get("headers"))


def _plain(value: Decimal) -> str:
    return format(value.normalize(), "f")


class OkxMock:
    """The OKX demo/live venue behind ``httpx.MockTransport(mock.handler)``."""

    def __init__(
        self,
        api_key: str = API_KEY,
        api_secret: str = API_SECRET,
        passphrase: str = PASSPHRASE,
        *,
        environment: Environment = Environment.SANDBOX,
        clock_behind_ms: int = 0,
        perm: str = "read_only,trade",
    ) -> None:
        self._key = api_key
        self._secret = api_secret
        self._passphrase = passphrase
        self.environment = environment
        self.server_ms = int(fixture("time")["response"]["body"]["data"][0]["ts"])
        self.clock_behind_ms = clock_behind_ms
        self.perm = perm
        self.writes = 0
        self.hosts: list[str] = []
        self.headers: list[dict[str, str]] = []
        self.requests: list[Recorded] = []
        self.venue_statuses: dict[str, OrderStatus] = dict(VENUE_STATUSES)
        self._injected: str | None = None
        self._next_auth_error: tuple[int, str] | None = None
        self._ip_blocked = False
        self._wrong_environment = False
        self._reject_timestamp_once = False
        self._duplicate_next_place = False
        self._orders: dict[str, dict[str, Any]] = {}
        self._order_by_cid: dict[str, str] = {}
        self._fills: list[dict[str, Any]] = []
        self._next_order = _FIRST_ORDER_ID
        self._next_bill = _FIRST_BILL_ID
        self._next_trade = _FIRST_TRADE_ID
        instruments = fixture("instruments")["response"]["body"]["data"]
        self._instruments = {
            str(row["instId"]): row
            for row in instruments
            if isinstance(row, dict) and row.get("instType") == "SPOT"
        }
        self.account_body: dict[str, Any] = fixture("balance")["response"]["body"]
        self.account_config: dict[str, Any] = fixture("account_config")["response"]["body"]

    # ------------------------------------------------------------------ ContractTransport surface

    def client_clock(self) -> datetime:
        """The connector's clock: the venue's time minus ``clock_behind_ms``."""
        return ms_to_dt(self.server_ms) - timedelta(milliseconds=self.clock_behind_ms)

    def inject(self, kind: str) -> None:
        """Fail the next non-public request: rate_limited, unavailable, rejected, halted."""
        if kind not in {"rate_limited", "unavailable", "rejected", "halted"}:
            raise ValueError(kind)
        self._injected = kind

    def expire_challenge(self) -> None:
        """OKX has no challenge step."""

    def force_venue_status(self, client_order_id: str, raw: str) -> None:
        """Set the state word of the order whose ``clOrdId`` maps from ``client_order_id``."""
        venue_id = venue_client_order_id(client_order_id)
        for order in self._orders.values():
            if order["clOrdId"] in {client_order_id, venue_id}:
                order["state"] = raw
                order["_forced"] = True
                return
        raise KeyError(client_order_id)

    def fill_one(self, client_order_ids: Sequence[str]) -> str:
        """Fill exactly one open order among ``client_order_ids``; return its client order id."""
        for client_order_id in client_order_ids:
            venue_id = venue_client_order_id(client_order_id)
            for order in self._orders.values():
                if order["clOrdId"] != venue_id or str(order["state"]) in _TERMINAL:
                    continue
                quantity = dec(order["sz"], "sz")
                price = (
                    dec(order["px"], "px")
                    if order.get("px")
                    else MARKS.get(str(order["instId"]), Decimal("1"))
                )
                order.update(
                    state="filled",
                    accFillSz=_plain(quantity),
                    avgPx=_plain(price),
                    fillPx=_plain(price),
                    fillSz=_plain(quantity),
                    uTime=str(self.server_ms + len(self._fills) + 1),
                )
                self._add_fill(order, price)
                return client_order_id
        raise KeyError("no open order among the submitted ids")

    # ------------------------------------------------------------------ test hooks

    def block_ip(self) -> None:
        """Refuse every private request with 50110."""
        self._ip_blocked = True

    def wrong_environment(self) -> None:
        """Refuse every private request with 50101."""
        self._wrong_environment = True

    def reject_timestamp_once(self) -> None:
        """Refuse the next private request with 50102, once."""
        self._reject_timestamp_once = True

    def refuse_auth(self, code: str, *, status: int = 401) -> None:
        """Refuse the next signed request with ``code`` (for error-table pinning)."""
        self._next_auth_error = (status, code)

    def use_fills(self, rows: Sequence[dict[str, Any]]) -> None:
        """Replace the generated fills with a fixed fixture (for cursor pinning)."""
        self._fills = [dict(row) for row in rows]

    def duplicate_next_place(self) -> None:
        """Create the order on the next POST, then answer 51016 (a concurrent duplicate race)."""
        self._duplicate_next_place = True

    def add_order(self, **fields: Any) -> str:
        """Insert a ready-made order (tests that need a state the API cannot reach)."""
        payload = {
            "instId": "BTC-USDT",
            "tdMode": "cash",
            "clOrdId": f"external-{self._next_order}",
            "side": "buy",
            "ordType": "limit",
            "sz": "0.001",
            "px": "50000",
            **fields,
        }
        order = self._create_order(payload)
        return str(order["ordId"])

    # ------------------------------------------------------------------ routing

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        query = request.url.query.decode()
        body = request.content.decode("utf-8") if request.content else ""
        self.hosts.append(request.url.host)
        self.headers.append({name.lower(): value for name, value in request.headers.items()})
        simulated = request.headers.get("x-simulated-trading")
        self.requests.append(
            Recorded(
                request.method,
                path,
                query,
                body,
                request.headers.get("OK-ACCESS-KEY"),
                request.headers.get("OK-ACCESS-PASSPHRASE"),
                request.headers.get("OK-ACCESS-TIMESTAMP"),
                request.headers.get("OK-ACCESS-SIGN"),
                simulated,
            )
        )
        if self.environment is Environment.SANDBOX:
            if simulated != "1":
                return _reply(
                    401,
                    {"code": "50103", "msg": 'Request header "x-simulated-trading" is missing.'},
                )
        elif simulated is not None:
            return _reply(
                400,
                {"code": "50014", "msg": "The demo header is not valid on a live request."},
            )
        if path == "/api/v5/public/time":
            return _reply(200, {"code": "0", "msg": "", "data": [{"ts": str(self.server_ms)}]})
        if path == "/api/v5/public/instruments":
            params = dict(parse_qsl(query, keep_blank_values=True))
            rows = list(self._instruments.values()) if params.get("instType") == "SPOT" else []
            return _reply(200, {"code": "0", "msg": "", "data": rows})
        if path == "/api/v5/market/ticker":
            return self._ticker_reply(dict(parse_qsl(query, keep_blank_values=True)))
        if self._injected in {"rate_limited", "unavailable"}:
            kind, self._injected = self._injected, None
            return _error("rate_limited" if kind == "rate_limited" else "unavailable")
        denied = self._authorize(request)
        if denied is not None:
            return denied
        if request.method == "GET":
            if path == "/api/v5/account/balance":
                return _reply(200, self.account_body)
            if path == "/api/v5/account/config":
                return self._config_reply()
            if path == "/api/v5/trade/orders-pending":
                return self._pending_reply(query)
            if path == "/api/v5/trade/order":
                return self._order_detail_reply(query)
            if path == "/api/v5/trade/fills-history":
                return self._fills_reply(query)
        if request.method == "POST":
            payload = json.loads(body) if body else {}
            if path == "/api/v5/trade/order":
                return self._place_order(cast("dict[str, Any]", payload))
            if path == "/api/v5/trade/cancel-order":
                return self._cancel_order(cast("dict[str, Any]", payload))
        return _reply(404, {"code": "50005", "msg": "API endpoint is inactive or unavailable."})

    def _authorize(self, request: httpx.Request) -> httpx.Response | None:
        if self._next_auth_error is not None:
            status, code = self._next_auth_error
            self._next_auth_error = None
            return _reply(status, {"code": code, "msg": "Refused for the test."})
        if self._ip_blocked:
            return _error("ip_blocked")
        if self._wrong_environment:
            return _error("wrong_environment")
        key = request.headers.get("OK-ACCESS-KEY")
        if key is None or key != self._key:
            return _error("bad_key")
        passphrase = request.headers.get("OK-ACCESS-PASSPHRASE")
        if passphrase is None or not hmac.compare_digest(
            passphrase.encode("utf-8"), self._passphrase.encode("utf-8")
        ):
            return _error("bad_passphrase")
        stamp = request.headers.get("OK-ACCESS-TIMESTAMP")
        if stamp is None:
            return _error("timestamp")
        try:
            moment = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=UTC)
        except ValueError:
            return _error("timestamp")
        if self._reject_timestamp_once:
            self._reject_timestamp_once = False
            return _error("timestamp")
        if abs(dt_to_ms(moment) - self.server_ms) > 30_000:
            return _error("timestamp")
        signature = request.headers.get("OK-ACCESS-SIGN")
        if signature is None:
            return _error("bad_signature")
        query = request.url.query.decode()
        request_path = f"{request.url.path}?{query}" if query else request.url.path
        body = request.content.decode("utf-8") if request.content else ""
        expected = sign(self._secret, auth_payload(stamp, request.method, request_path, body))
        if not hmac.compare_digest(signature.encode("utf-8"), expected.encode("utf-8")):
            return _error("bad_signature")
        return None

    # ------------------------------------------------------------------ balances

    def _config_reply(self) -> httpx.Response:
        body = json.loads(json.dumps(self.account_config))
        rows = body.get("data")
        if isinstance(rows, list) and rows and isinstance(rows[0], dict):
            rows[0]["perm"] = self.perm
        return _reply(200, body)

    @staticmethod
    def _ticker_reply(params: dict[str, str]) -> httpx.Response:
        row = fixture("ticker")["response"]["body"]["data"][0]
        if params.get("instId") != row["instId"]:
            return _reply(404, {"code": "51001", "msg": "Instrument ID does not exist."})
        return _reply(200, {"code": "0", "msg": "", "data": [row]})

    # ------------------------------------------------------------------ orders

    def _is_pending(self, order: dict[str, Any]) -> bool:
        return str(order.get("state")) in _OPEN_STATES or bool(order.get("_forced"))

    @staticmethod
    def _public_order(order: dict[str, Any]) -> dict[str, Any]:
        return {key: value for key, value in order.items() if not key.startswith("_")}

    def _pending_reply(self, query: str) -> httpx.Response:
        params = dict(parse_qsl(query, keep_blank_values=True))
        limit = min(int(params.get("limit", str(_MAX_LIMIT))), _MAX_LIMIT)
        rows = [
            self._public_order(order) for order in self._orders.values() if self._is_pending(order)
        ]
        after = params.get("after")
        if after:
            rows = [row for row in rows if int(row["ordId"]) < int(after)]
        before = params.get("before")
        if before:
            rows = [row for row in rows if int(row["ordId"]) > int(before)]
        rows.sort(key=lambda row: int(row["ordId"]), reverse=True)
        return _reply(200, {"code": "0", "msg": "", "data": rows[:limit]})

    def _order_detail_reply(self, query: str) -> httpx.Response:
        params = dict(parse_qsl(query, keep_blank_values=True))
        inst = params.get("instId")
        ord_id = params.get("ordId")
        cid = params.get("clOrdId")
        for order in self._orders.values():
            if inst and order["instId"] != inst:
                continue
            if (ord_id and order["ordId"] == ord_id) or (cid and order["clOrdId"] == cid):
                return _reply(200, {"code": "0", "msg": "", "data": [self._public_order(order)]})
        return _error("order_not_found")

    def _place_order(self, payload: dict[str, Any]) -> httpx.Response:
        if self._injected == "rejected":
            self._injected = None
            return _error("insufficient")
        if self._injected == "halted":
            self._injected = None
            return _error("halted")
        required = ("instId", "tdMode", "clOrdId", "side", "ordType", "sz")
        if any(not payload.get(field) for field in required):
            return _reply(200, {"code": "51000", "msg": "Parameter error", "data": []})
        inst_id = str(payload["instId"])
        instrument = self._instruments.get(inst_id)
        if instrument is None:
            return _reply(200, {"code": "51001", "msg": "Instrument ID doesn't exist", "data": []})
        if payload["tdMode"] != "cash":
            return _reply(200, {"code": "51000", "msg": "Parameter tdMode error", "data": []})
        side = str(payload["side"])
        ord_type = str(payload["ordType"])
        if side not in {"buy", "sell"} or ord_type not in {
            "market",
            "limit",
            "ioc",
            "fok",
            "post_only",
        }:
            return _reply(200, {"code": "51000", "msg": "Parameter error", "data": []})
        quantity = dec(payload["sz"], "sz")
        step = dec(instrument["lotSz"], "lotSz")
        minimum = dec(instrument["minSz"], "minSz")
        if quantity <= 0 or step <= 0 or quantity % step != 0:
            return self._scode("51121", "Order quantity must be a multiple of the lot size.")
        if quantity < minimum:
            return self._scode("51120", "Order amount is less than the minimum.")
        if ord_type == "market":
            if payload.get("px"):
                return _reply(200, {"code": "51000", "msg": "Parameter px error", "data": []})
            if payload.get("tgtCcy") != "base_ccy":
                return _reply(200, {"code": "51000", "msg": "Parameter tgtCcy error", "data": []})
            ban_amend = payload.get("banAmend")
            if ban_amend is not None and not isinstance(ban_amend, bool):
                # The Place order table types banAmend Boolean; a string is a request error.
                return _reply(200, {"code": "51000", "msg": "Parameter banAmend error", "data": []})
        else:
            if not payload.get("px"):
                return _reply(200, {"code": "51000", "msg": "Parameter px is empty", "data": []})
            price = dec(payload["px"], "px")
            tick = dec(instrument["tickSz"], "tickSz")
            if price <= 0 or tick <= 0 or price % tick != 0:
                return self._scode("51006", "Order price is not within the price limit")
            max_lmt = dec(instrument.get("maxLmtSz") or "0", "maxLmtSz")
            if max_lmt > 0 and quantity > max_lmt:
                return self._scode("51101", "Order size is above the maximum.")
        cid = str(payload["clOrdId"])
        if self._duplicate_next_place:
            self._duplicate_next_place = False
            self._create_order(payload)
            self.writes += 1
            return self._scode("51016", "Client order ID already exists.")
        if cid in self._order_by_cid:
            return self._scode("51016", "Client order ID already exists.")
        order = self._create_order(payload)
        self.writes += 1
        return _reply(
            200,
            {
                "code": "0",
                "msg": "",
                "data": [
                    {
                        "clOrdId": cid,
                        "ordId": order["ordId"],
                        "tag": "",
                        "ts": str(self.server_ms),
                        "sCode": "0",
                        "sMsg": "",
                        "subCode": "",
                    }
                ],
            },
        )

    def _create_order(self, payload: dict[str, Any]) -> dict[str, Any]:
        inst_id = str(payload["instId"])
        ord_type = str(payload["ordType"])
        quantity = dec(payload["sz"], "sz")
        market = ord_type == "market"
        mark = MARKS.get(inst_id, Decimal("1"))
        ord_id = str(self._next_order)
        self._next_order += 1
        trade_id = ""
        filled = Decimal(0)
        if market:
            filled = quantity
            trade_id = str(self._next_trade)
            self._next_trade += 1
        order: dict[str, Any] = {
            "instType": "SPOT",
            "instId": inst_id,
            "tgtCcy": str(payload.get("tgtCcy") or ""),
            "ordId": ord_id,
            "clOrdId": str(payload["clOrdId"]),
            "tag": "",
            "px": str(payload.get("px") or ""),
            "sz": _plain(quantity),
            "ordType": ord_type,
            "side": str(payload["side"]),
            "posSide": "net",
            "tdMode": str(payload.get("tdMode") or "cash"),
            "accFillSz": _plain(filled),
            "avgPx": _plain(mark) if market else "",
            "fillPx": _plain(mark) if market else "",
            "fillSz": _plain(filled) if market else "0",
            "fillTime": str(self.server_ms + len(self._fills) + 1) if market else "",
            "tradeId": trade_id,
            "state": "filled" if market else "live",
            "fee": "0",
            "feeCcy": "USDT",
            "rebate": "0",
            "rebateCcy": "USDT",
            "reduceOnly": "false",
            "cTime": str(self.server_ms),
            "uTime": str(self.server_ms + len(self._fills) + 1 if market else self.server_ms),
        }
        self._orders[ord_id] = order
        self._order_by_cid[order["clOrdId"]] = ord_id
        if market:
            self._add_fill(order, mark)
        return order

    def _add_fill(self, order: dict[str, Any], price: Decimal) -> None:
        bill_id = str(self._next_bill)
        self._next_bill += 1
        quantity = dec(order["sz"], "sz")
        fee = -(quantity * price * Decimal("0.001"))
        at = self.server_ms + len(self._fills) + 1
        self._fills.append(
            {
                "instType": "SPOT",
                "instId": order["instId"],
                "tradeId": order["tradeId"],
                "ordId": order["ordId"],
                "clOrdId": order["clOrdId"],
                "billId": bill_id,
                "subType": "1" if order["side"] == "buy" else "2",
                "tag": "",
                "fillPx": _plain(price),
                "fillSz": _plain(quantity),
                "fillPnl": "0",
                "side": order["side"],
                "posSide": "net",
                "execType": "T",
                "feeCcy": "USDT",
                "fee": format(fee, "f"),
                "ts": str(at),
                "fillTime": str(at),
                "feeRate": "-0.001",
                "tradeQuoteCcy": "USDT",
            }
        )

    def _cancel_order(self, payload: dict[str, Any]) -> httpx.Response:
        inst_id = str(payload.get("instId") or "")
        ord_id = str(payload.get("ordId") or "")
        cid = str(payload.get("clOrdId") or "")
        for order in self._orders.values():
            if order["instId"] != inst_id:
                continue
            if (ord_id and order["ordId"] == ord_id) or (cid and order["clOrdId"] == cid):
                if str(order["state"]) in _TERMINAL:
                    return _error("cancel_gone")
                order["state"] = "canceled"
                order["uTime"] = str(self.server_ms + 2)
                self.writes += 1
                return _reply(
                    200,
                    {
                        "code": "0",
                        "msg": "",
                        "data": [
                            {
                                "clOrdId": order["clOrdId"],
                                "ordId": order["ordId"],
                                "ts": str(self.server_ms + 2),
                                "sCode": "0",
                                "sMsg": "",
                            }
                        ],
                    },
                )
        return _error("cancel_gone")

    def _fills_reply(self, query: str) -> httpx.Response:
        params = dict(parse_qsl(query, keep_blank_values=True))
        limit = min(int(params.get("limit", str(_MAX_LIMIT))), _MAX_LIMIT)
        rows = list(self._fills)
        after = params.get("after")
        if after:
            rows = [row for row in rows if int(row["billId"]) < int(after)]
        before = params.get("before")
        if before:
            rows = [row for row in rows if int(row["billId"]) > int(before)]
        rows.sort(key=lambda row: int(row["billId"]), reverse=True)
        return _reply(200, {"code": "0", "msg": "", "data": rows[:limit]})

    @staticmethod
    def _scode(code: str, message: str) -> httpx.Response:
        return _reply(
            200,
            {
                "code": "0",
                "msg": "",
                "data": [
                    {
                        "clOrdId": "",
                        "ordId": "",
                        "ts": "0",
                        "sCode": code,
                        "sMsg": message,
                    }
                ],
            },
        )


class ContractCase(ConnectorContract):
    """The core contract suite over ``OkxSandbox`` and ``OkxMock``."""

    connector_class: type[Any] = OkxSandbox

    def credentials(self) -> dict[str, str]:
        return {"api_key": API_KEY, "api_secret": API_SECRET, "passphrase": PASSPHRASE}

    def bad_credentials(self) -> dict[str, str]:
        return {
            "api_key": API_KEY,
            "api_secret": f"wrong-{MARKER}",
            "passphrase": PASSPHRASE,
        }

    @pytest.fixture
    def mock(self) -> OkxMock:
        return OkxMock()

    @pytest.fixture
    def config(self) -> ConnectorConfig:
        # A page of two fills: three market fills need two pages, and a resume returns the rest.
        return ConnectorConfig(
            connector_id="okx-sandbox",
            account="main",
            environment=Environment.SANDBOX,
            fields=self.credentials(),
            options={"fills_page_size": "2"},
        )

    @pytest.fixture
    def connector(self, config: ConnectorConfig, mock: OkxMock) -> Iterator[OkxSandbox]:
        http = httpx.AsyncClient(transport=httpx.MockTransport(mock.handler))
        yield OkxSandbox(config, http=http, clock=mock.client_clock)
        asyncio.run(http.aclose())

    @pytest.fixture
    def transport(self, mock: OkxMock) -> ContractTransport:
        return cast("ContractTransport", mock)

    def test_22d_base_url_is_normalized(  # type: ignore[override]
        self, connector: OkxSandbox, config: ConnectorConfig, mock: OkxMock
    ) -> None:
        """C9 with the mock transport; the base probe builds a connector that would go live."""
        canonical = connector.resolve_base_url(config.environment)
        if canonical is None:
            pytest.skip("the connector resolves no base URL")
        assert not canonical.endswith("/")
        for suffix in ("/", "//"):
            dirty = replace(config, base_url=f"{canonical}{suffix}")
            probe = OkxMock()
            http = httpx.AsyncClient(
                base_url=canonical, transport=httpx.MockTransport(probe.handler)
            )
            variant = self.connector_class(dirty, http=http, clock=probe.client_clock)
            try:
                assert variant.resolve_base_url(config.environment) == canonical
                asyncio.run(self._exercise_every_request(variant))
            finally:
                asyncio.run(http.aclose())
