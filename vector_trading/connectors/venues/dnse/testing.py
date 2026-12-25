# ruff: noqa: S101, S105  # a pytest module shipped inside the package: asserts and placeholders
# a test module shipped inside the package: asserts and placeholders
"""A stateful DNSE OpenAPI stand-in over ``httpx.MockTransport``, and the contract case.

``DnseMock`` answers from ``fixtures/`` (documented response shapes with placeholder values),
verifies every request's ``X-API-Key``, ``X-Aux-Date`` and ``X-Signature`` exactly as the pinned
vendor SDK builds them, requires ``trading-token`` on order writes and keeps just enough order and
execution state to behave like the venue. It never opens a socket.

The recorded 200/400/500 shapes come from the pinned ``dnse-openapi-2026-09-15.yaml`` examples;
identities, account numbers and the trading token were replaced with obvious placeholders.
"""

from __future__ import annotations

import asyncio
import hmac
import json
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime, parsedate_to_datetime
from pathlib import Path
from typing import Any, cast
from urllib.parse import parse_qsl

import httpx
import pytest

from vector_trading.connectors.base import Connector  # type: ignore[import-untyped, unused-ignore]
from vector_trading.connectors.contract import (  # type: ignore[import-untyped, unused-ignore]
    ConnectorContract,
    ContractTransport,
)
from vector_trading.connectors.models import (  # type: ignore[import-untyped, unused-ignore]
    ConnectorConfig,
    Environment,
    Instrument,
    OrderStatus,
)

from .base import API_VERSION, CHALLENGE_TTL, DnseBase
from .sandbox import DnseSandbox
from .wire import SANDBOX_HOST, sign

__all__ = [
    "ACCOUNT_NO",
    "API_KEY",
    "API_SECRET",
    "MARKER",
    "OTP_CODE",
    "TOKEN",
    "ContractCase",
    "DnseMock",
    "MockClock",
    "Recorded",
    "fixture",
]

FIXTURES = Path(__file__).parent / "fixtures"
MARKER = ConnectorContract.secret_marker
API_KEY = f"key-{MARKER}"
API_SECRET = f"secret-{MARKER}"
ACCOUNT_NO = "0000000001"
TOKEN = "TOKEN-PLACEHOLDER-NOT-A-SECRET"
OTP_CODE = "123456"

_SIGNATURE = re.compile(
    r'^Signature keyId="(?P<key>[^"]+)",algorithm="(?P<algorithm>[^"]+)"'
    r',headers="(?P<headers>[^"]+)",signature="(?P<signature>[^"]+)"'
    r',nonce="(?P<nonce>[^"]+)"$'
)

#: Every word the mock may put in ``orderStatus`` and what the connector must make of it.
#: ``PendingReplace``/``PendingCancel`` stay UNKNOWN: the order may still trade.
VENUE_STATUSES: dict[str, OrderStatus] = {
    "Pending": OrderStatus.PENDING,
    "PendingNew": OrderStatus.PENDING,
    "New": OrderStatus.NEW,
    "PartiallyFilled": OrderStatus.PARTIALLY_FILLED,
    "Filled": OrderStatus.FILLED,
    "Canceled": OrderStatus.CANCELED,
    "Cancelled": OrderStatus.CANCELED,
    "Rejected": OrderStatus.REJECTED,
    "Expired": OrderStatus.EXPIRED,
    "DoneForDay": OrderStatus.EXPIRED,
    "PendingReplace": OrderStatus.UNKNOWN,
    "PendingCancel": OrderStatus.UNKNOWN,
    "A_WORD_DNSE_NEVER_SENDS": OrderStatus.UNKNOWN,
}


def fixture(name: str) -> dict[str, Any]:
    """Load ``fixtures/<name>.json`` (a sanitized request/response pair)."""
    return cast("dict[str, Any]", json.loads((FIXTURES / f"{name}.json").read_text("utf-8")))


def _signature_fields(header: str | None) -> dict[str, str] | None:
    """Split an ``X-Signature`` header into the fields the vendor SDK writes."""
    match = _SIGNATURE.fullmatch(header or "")
    return None if match is None else match.groupdict()


@dataclass(frozen=True)
class Recorded:
    """One request the mock saw; secrets are the fixed test placeholders."""

    method: str
    path: str
    query: str
    body: str
    key: str | None
    date: str | None
    signature: str | None
    version: str | None
    trading_token: str | None

    @property
    def params(self) -> dict[str, str]:
        return dict(parse_qsl(self.query, keep_blank_values=True))

    @property
    def payload(self) -> dict[str, Any]:
        if not self.body:
            return {}
        parsed = json.loads(self.body)
        return cast("dict[str, Any]", parsed) if isinstance(parsed, dict) else {}

    @property
    def header_fields(self) -> dict[str, str]:
        return _signature_fields(self.signature) or {}


class MockClock:
    """The connector's clock; ``expire_challenge`` moves it, nothing else does."""

    def __init__(self) -> None:
        self._now = datetime(2026, 3, 24, 3, 0, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self._now

    def advance(self, delta: timedelta) -> None:
        self._now += delta


class DnseMock:
    """The DNSE sandbox venue behind ``httpx.MockTransport(mock.handler)``.

    By default it answers like the pinned document. ``as_seen=True`` makes it answer as DNSE's
    sandbox did in the live test: 404 for ``/market/instruments``, ``/price/...`` and
    ``/executions``, and the holdings its own fills made, listed under ``deals``.
    """

    def __init__(
        self,
        clock: MockClock | None = None,
        *,
        registered_otp: tuple[str, ...] = ("email_otp",),
        as_seen: bool = False,
    ) -> None:
        self.as_seen = as_seen
        self.clock = clock or MockClock()
        self.writes = 0
        self.hosts: list[str] = []
        self.headers: list[dict[str, str]] = []
        self.requests: list[Recorded] = []
        self.venue_statuses: dict[str, OrderStatus] = dict(VENUE_STATUSES)
        self.emails_sent = 0
        self.tokens_minted = 0
        self._registered_otp = frozenset(registered_otp)
        self._injected: str | None = None
        self._next_code_error: tuple[int, str, str] | None = None
        self._limited: tuple[str, str] | None = None
        self._orders: dict[str, dict[str, Any]] = {}
        self._executions: dict[str, list[dict[str, Any]]] = {}
        self._next_order = 1001
        self._sequence = 0
        self._connector: DnseBase | None = None

    # ------------------------------------------------------------------ ContractTransport surface

    def inject(self, kind: str) -> None:
        """Fail the next matching operation: rate_limited, unavailable, rejected or halted."""
        if kind not in {"rate_limited", "unavailable", "rejected", "halted"}:
            raise ValueError(f"unknown failure kind '{kind}'.")
        self._injected = kind

    def reject_next_order_with_code(
        self, code: str, *, status: int = 400, message: str = "boom"
    ) -> None:
        """Answer the next order POST with a chosen ``code`` (token-scrubbing regression)."""
        self._next_code_error = (status, code, message)

    def limit_next(self, method: str, kind: str) -> None:
        """Refuse the next ``method`` request for a limit of DNSE: ``rate_limited`` (HTTP 429) or
        ``quota_used_up`` (HTTP 403, ``OA-401``). Nothing else about it is looked at or kept."""
        if kind not in {"rate_limited", "quota_used_up"}:
            raise ValueError(f"unknown limit '{kind}'.")
        self._limited = (method, kind)

    def expire_challenge(self) -> None:
        """Move the shared clock past the window of the pending OTP challenge."""
        self.clock.advance(CHALLENGE_TTL + timedelta(seconds=1))

    def force_venue_status(self, client_order_id: str, raw: str) -> None:
        """Set the venue's own status word of the order submitted as ``client_order_id``."""
        order = self._orders.get(self._venue_id(client_order_id))
        if order is None:
            raise KeyError(client_order_id)
        order["orderStatus"] = raw
        order["modifiedDate"] = self._stamp()

    def fill_one(self, client_order_ids: Sequence[str]) -> str:
        """Fill exactly one open order among ``client_order_ids``; return its client order id."""
        for client_order_id in client_order_ids:
            venue_order_id = self._venue_id(client_order_id)
            order = self._orders.get(venue_order_id)
            if order is None or str(order["orderStatus"]) in {
                "Filled",
                "Canceled",
                "Cancelled",
                "Rejected",
                "Expired",
                "DoneForDay",
            }:
                continue
            self.fill(venue_order_id)
            return client_order_id
        raise KeyError(next(iter(client_order_ids), "no open order"))

    # ------------------------------------------------------------------ test hooks

    def attach(self, connector: DnseBase) -> None:
        """Let ``force_venue_status`` resolve client ids to venue ids."""
        self._connector = connector

    def fill(self, venue_order_id: str) -> None:
        """Fill one order completely and append its execution report."""
        order = self._orders[str(venue_order_id)]
        quantity = int(order["quantity"])
        price = int(order["price"])
        self._sequence += 1
        at = self._stamp(self._sequence)
        order.update(
            orderStatus="Filled",
            fillQuantity=quantity,
            averagePrice=price,
            leaveQuantity=0,
            canceledQuantity=0,
            modifiedDate=at,
        )
        report = dict(fixture("execution")["response"]["body"]["reports"][0])
        report.update(
            lastQuantity=quantity,
            fillQuantity=quantity,
            lastPrice=price,
            averagePrice=price,
            createdDate=at,
            modifiedDate=at,
        )
        self._executions.setdefault(str(venue_order_id), []).append(report)

    def order(self, venue_order_id: str) -> dict[str, Any]:
        """The current venue row of one order (a copy)."""
        return dict(self._orders[str(venue_order_id)])

    # ------------------------------------------------------------------ routing

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        query = request.url.query.decode()
        body = request.content.decode("utf-8") if request.content else ""
        self.hosts.append(request.url.host)
        self.headers.append({name.lower(): value for name, value in request.headers.items()})
        self.requests.append(
            Recorded(
                method=request.method,
                path=path,
                query=query,
                body=body,
                key=request.headers.get("x-api-key"),
                date=request.headers.get("x-aux-date"),
                signature=request.headers.get("x-signature"),
                version=request.headers.get("version"),
                trading_token=request.headers.get("trading-token"),
            )
        )
        denial = self._authorize(request)
        if denial is not None:
            return denial
        if self._limited is not None and self._limited[0] == request.method:
            (_, limit), self._limited = self._limited, None
            return self._error(limit)
        if self._injected in {"rate_limited", "unavailable"}:
            kind, self._injected = self._injected, None
            return self._error(kind)

        if self.as_seen and (path.startswith(("/market/", "/price/")) or "/executions/" in path):
            return self._error("not_found")
        if request.method == "GET":
            if path == "/accounts":
                return self._reply(200, fixture("accounts")["response"]["body"])
            if path == "/market/instruments":
                return self._instruments_reply(dict(parse_qsl(query, keep_blank_values=True)))
            parts = [part for part in path.split("/") if part]
            if len(parts) == 3 and parts[0] == "accounts":
                section = parts[2]
                if section == "balances":
                    return self._reply(200, fixture("balances")["response"]["body"])
                if section == "positions":
                    return self._positions_reply()
                if section == "loan-packages":
                    return self._reply(200, fixture("loan_packages")["response"]["body"])
                if section == "ppse":
                    return self._ppse_reply(dict(parse_qsl(query, keep_blank_values=True)))
                if section == "orders":
                    return self._order_book_reply(dict(parse_qsl(query, keep_blank_values=True)))
            if len(parts) == 4 and parts[0] == "accounts":
                if parts[2] == "orders":
                    return self._order_detail_reply(parts[3])
                if parts[2] == "executions":
                    return self._executions_reply(parts[3])
            if len(parts) == 3 and parts[0] == "price" and parts[2] == "secdef":
                return self._secdef_reply(parts[1])
            if len(parts) == 4 and parts[0] == "price" and parts[2:] == ["quotes", "latest"]:
                return self._quotes_latest_reply(parts[1])

        if request.method == "POST":
            if path == "/registration/send-email-otp":
                self.emails_sent += 1
                return self._reply(200)
            if path == "/registration/trading-token":
                return self._token_reply(cast("dict[str, Any]", json.loads(body)) if body else {})
            parts = [part for part in path.split("/") if part]
            if len(parts) == 3 and parts[0] == "accounts" and parts[2] == "orders":
                payload = cast("dict[str, Any]", json.loads(body)) if body else {}
                return self._create_order(payload)

        if request.method == "DELETE":
            parts = [part for part in path.split("/") if part]
            if len(parts) == 4 and parts[0] == "accounts" and parts[2] == "orders":
                return self._cancel_order(parts[3])

        return self._error("not_found")

    def _authorize(self, request: httpx.Request) -> httpx.Response | None:
        if request.headers.get("x-api-key") != API_KEY:
            return self._error("unauthorized")
        if request.headers.get("version") != API_VERSION:
            return self._error("unauthorized")
        date = request.headers.get("x-aux-date")
        fields = _signature_fields(request.headers.get("x-signature"))
        if date is None or fields is None:
            return self._error("unauthorized")
        try:
            sent = parsedate_to_datetime(date)
        except (TypeError, ValueError):
            return self._error("unauthorized")
        if sent.tzinfo is None or abs((sent - self.clock()).total_seconds()) > 300:
            return self._error("unauthorized")
        if (
            fields["key"] != API_KEY
            or fields["algorithm"] != "hmac-sha256"
            or fields["headers"] != "(request-target) x-aux-date"
        ):
            return self._error("unauthorized")
        expected = sign(API_SECRET, request.method, request.url.path, date, fields["nonce"])
        if not hmac.compare_digest(fields["signature"], expected):
            return self._error("unauthorized")
        trading = (request.method == "POST" and request.url.path.endswith("/orders")) or (
            request.method == "DELETE" and "/orders/" in request.url.path
        )
        if trading and request.headers.get("trading-token") != TOKEN:
            return self._error("unauthorized")
        return None

    # ------------------------------------------------------------------ replies

    def _reply(
        self,
        status: int,
        body: Any = None,
        headers: Mapping[str, str] | None = None,
    ) -> httpx.Response:
        merged = {"Date": format_datetime(self.clock(), usegmt=True)}
        merged.update(headers or {})
        if body is None:
            return httpx.Response(status, headers=merged)
        return httpx.Response(status, json=body, headers=merged)

    def _error(self, name: str) -> httpx.Response:
        entry = fixture("errors")[name]
        return self._reply(
            int(entry["status"]), entry["body"], cast("dict[str, str]", entry.get("headers"))
        )

    def _stamp(self, offset_us: int = 0) -> str:
        moment = self.clock() + timedelta(microseconds=offset_us)
        return moment.isoformat(timespec="microseconds").replace("+00:00", "Z")

    def _venue_id(self, client_order_id: str) -> str:
        if self._connector is not None:
            mapping = getattr(self._connector, "_venue_ids", {})
            if client_order_id in mapping:
                return cast("str", mapping[client_order_id])
        raise KeyError(client_order_id)

    # ------------------------------------------------------------------ market data

    def _instruments_reply(self, params: dict[str, str]) -> httpx.Response:
        rows = list(fixture("instruments")["response"]["body"]["data"])
        symbols = params.get("symbol")
        if symbols:
            wanted = {item for item in symbols.split(",") if item}
            rows = [row for row in rows if row["symbol"] in wanted]
        for name, key in (("marketId", "marketId"), ("securityGroupId", "securityGroupId")):
            if params.get(name):
                rows = [row for row in rows if row.get(key) == params[name]]
        limit = int(params.get("limit", "500"))
        page = int(params.get("page", "1"))
        start = max(page - 1, 0) * limit
        return self._reply(
            200,
            {
                "data": rows[start : start + limit],
                "total": len(rows),
                "page": page,
                "pageSize": limit,
            },
        )

    def _secdef_reply(self, symbol: str) -> httpx.Response:
        recorded = fixture("secdef")
        if symbol in recorded["symbols"]:
            rows = [dict(recorded["symbols"][symbol])]
        elif symbol == "ACB":
            rows = [dict(row) for row in recorded["response"]["body"]]
        else:
            rows = []
        if rows and self._injected == "halted":
            self._injected = None
            rows[0]["securityStatus"] = "HALT"
        return self._reply(200, rows)

    def _quotes_latest_reply(self, symbol: str) -> httpx.Response:
        body = fixture("quotes_latest")["response"]["body"]
        rows = body.get("quotes")
        if not isinstance(rows, list) or not rows or rows[0].get("symbol") != symbol:
            return self._error("not_found")
        return self._reply(200, body)

    # ------------------------------------------------------------------ account

    def _positions_reply(self) -> httpx.Response:
        body = fixture("positions")["response"]["body"]
        body = dict(body)
        if self.as_seen:
            template = body.pop("positions")[0]
            deals = [
                {
                    **template,
                    "id": order["id"],
                    "symbol": order["symbol"],
                    "openQuantity": order["fillQuantity"],
                    "costPrice": order["averagePrice"],
                    "marketPrice": order["averagePrice"],
                }
                for order in self._orders.values()
                if order["fillQuantity"]
            ]
            return self._reply(200, {**body, "deals": deals, "total": len(deals)})
        body["positions"] = [
            row for row in body["positions"] if row.get("marketType") in (None, "STOCK")
        ]
        return self._reply(200, body)

    def _ppse_reply(self, params: dict[str, str]) -> httpx.Response:
        if not {"symbol", "price", "loanPackageId"} <= set(params):
            return self._error("rejected")
        body = dict(fixture("ppse")["response"]["body"])
        body["price"] = int(params["price"])
        return self._reply(200, body)

    # ------------------------------------------------------------------ auth

    def _token_reply(self, payload: dict[str, Any]) -> httpx.Response:
        if payload.get("otpType") not in self._registered_otp:
            return self._error("otp_not_registered")
        if payload.get("passcode") != OTP_CODE:
            return self._error("bad_passcode")
        self.tokens_minted += 1
        return self._reply(200, {"tradingToken": TOKEN})

    # ------------------------------------------------------------------ orders

    def _created_body(self, order: dict[str, Any]) -> dict[str, Any]:
        body = dict(fixture("order")["response"]["body"])
        body.update(
            id=str(order["id"]),
            symbol=order["symbol"],
            side=order["side"],
            price=order["price"],
            quantity=order["quantity"],
            loanPackageId=order["loanPackageId"],
            orderStatus=order["orderStatus"],
            transDate=order["transDate"],
            createdDate=order["createdDate"],
            modifiedDate=order["modifiedDate"],
        )
        return body

    def _create_order(self, payload: dict[str, Any]) -> httpx.Response:
        if self._next_code_error is not None:
            status, code, message = self._next_code_error
            self._next_code_error = None
            return self._reply(status, {"status": status, "code": code, "message": message})
        if self._injected == "rejected":
            self._injected = None
            return self._error("rejected")
        try:
            quantity = int(payload["quantity"])
            price = int(payload["price"])
            loan_package = int(payload["loanPackageId"])
        except (KeyError, TypeError, ValueError):
            return self._error("rejected")
        if (
            not isinstance(payload.get("symbol"), str)
            or payload.get("side") not in {"NB", "NS"}
            or payload.get("orderType") != "LO"
            or quantity <= 0
            or quantity % 100 != 0
            or price <= 0
            or loan_package <= 0
        ):
            return self._error("rejected")
        at = self._stamp()
        row = dict(fixture("order")["detail"])
        row.update(
            id=self._next_order,
            side=payload["side"],
            symbol=payload["symbol"],
            price=price,
            quantity=quantity,
            loanPackageId=loan_package,
            orderStatus="PendingNew",
            priceSecure=price,
            leaveQuantity=quantity,
            fillQuantity=0,
            canceledQuantity=0,
            transDate=self.clock().date().isoformat(),
            createdDate=at,
            modifiedDate=at,
        )
        self._next_order += 1
        self._orders[str(row["id"])] = row
        self.writes += 1
        return self._reply(200, self._created_body(row))

    def _order_book_reply(self, params: dict[str, str]) -> httpx.Response:
        size = int(params.get("pageSize", "100"))
        rows = [
            row
            for row in self._orders.values()
            if row.get("marketType") == "STOCK" and row.get("orderCategory") == "NORMAL"
        ]
        rows.sort(key=lambda row: int(row["id"]))
        return self._reply(
            200,
            {
                "orders": rows,
                "pageIndex": int(params.get("pageIndex", "0")),
                "pageSize": size,
                "totalPages": 1,
                "totalRecords": len(rows),
            },
        )

    def _order_detail_reply(self, order_id: str) -> httpx.Response:
        row = self._orders.get(order_id)
        if row is None:
            return self._error("not_found")
        return self._reply(200, row)

    def _cancel_order(self, order_id: str) -> httpx.Response:
        row = self._orders.get(order_id)
        if row is None:
            return self._error("not_found")
        row.update(
            orderStatus="Canceled",
            canceledQuantity=row["quantity"],
            leaveQuantity=0,
            modifiedDate=self._stamp(),
        )
        self.writes += 1
        return self._reply(200, row)

    def _executions_reply(self, order_id: str) -> httpx.Response:
        row = self._orders.get(order_id)
        if row is None:
            return self._error("not_found")
        body = dict(fixture("execution")["response"]["body"])
        body.update(
            id=int(row["id"]),
            symbol=row["symbol"],
            side=row["side"],
            reports=list(self._executions.get(order_id, [])),
        )
        return self._reply(200, body)


class ContractCase(ConnectorContract):  # type: ignore[misc, unused-ignore]
    """The core contract suite over ``DnseSandbox`` and ``DnseMock``."""

    connector_class: type[Any] = DnseSandbox
    _contract_mock: DnseMock

    def credentials(self) -> dict[str, str]:
        return {"api_key": API_KEY, "api_secret": API_SECRET}

    def bad_credentials(self) -> dict[str, str]:
        return {"api_key": API_KEY, "api_secret": f"wrong-{MARKER}"}

    def answers(self) -> dict[str, dict[str, str]]:
        return {"otp": {"otp_type": "email_otp", "passcode": OTP_CODE}}

    def foreign_cursor(self) -> str:
        return "dnse1|2026-03-24T00:00:00Z|not-a-fill"

    @pytest.fixture
    def clock(self) -> MockClock:
        return MockClock()

    @pytest.fixture
    def mock(self, clock: MockClock) -> DnseMock:
        return DnseMock(clock)

    @pytest.fixture
    def config(self) -> ConnectorConfig:
        # Two fills per page: three fills need two pages and a resume returns the third.
        return ConnectorConfig(
            connector_id="dnse-sandbox",
            account="main",
            environment=Environment.SANDBOX,
            fields=self.credentials(),
            options={"fills_page_size": "2"},
        )

    @pytest.fixture
    def connector(
        self, config: ConnectorConfig, mock: DnseMock, clock: MockClock
    ) -> Iterator[DnseSandbox]:
        self._contract_mock = mock
        http = httpx.AsyncClient(
            base_url=f"https://{SANDBOX_HOST}",
            transport=httpx.MockTransport(mock.handler),
        )
        connector = DnseSandbox(config, http=http, clock=clock)
        mock.attach(connector)
        yield connector
        asyncio.run(http.aclose())

    @pytest.fixture
    def transport(self, mock: DnseMock) -> ContractTransport:
        return cast("ContractTransport", mock)

    async def _fill_orders(self, connector: Connector, instrument: Instrument, count: int) -> None:
        """DNSE offers LIMIT only here; submit a limit and fill it at the venue."""
        for index in range(count):
            order = self.sample_order(instrument, f"fill-{index}")
            ack = await connector.submit(order)
            assert ack.venue_order_id is not None
            self._contract_mock.fill(ack.venue_order_id)

    def test_22d_base_url_is_normalized(  # type: ignore[override]
        self, connector: DnseSandbox, config: ConnectorConfig, mock: DnseMock, clock: MockClock
    ) -> None:
        """C9 with the mock transport; the base probe builds a connector that would go live."""
        canonical = connector.resolve_base_url(config.environment)
        if canonical is None:
            pytest.skip("the connector resolves no base URL")
        assert not canonical.endswith("/")
        for suffix in ("/", "//"):
            dirty = replace(config, base_url=f"{canonical}{suffix}")
            probe_clock = MockClock()
            probe = DnseMock(probe_clock)
            http = httpx.AsyncClient(
                base_url=canonical, transport=httpx.MockTransport(probe.handler)
            )
            variant = self.connector_class(dirty, http=http, clock=probe_clock)
            probe.attach(variant)
            try:
                assert variant.resolve_base_url(config.environment) == canonical
                asyncio.run(self._exercise_every_request(variant))
            finally:
                asyncio.run(http.aclose())
