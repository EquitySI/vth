"""DNSE: the trading token's expiry is checked before a real submit reserves its order id.

A lapsed 8-hour trading token stops the order at the service guard with the otp step and the
same ``AuthRequired`` as the connector's own refusal: no send journal line, no counted send, no
order request, no OTP email. A live token sends exactly the requests it always sent (Spec 33
sections 5.6 and C8). No network: ``DnseMock`` answers behind ``httpx.MockTransport`` and the
clock is the test's.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Coroutine
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest

from vector_trading.connectors.errors import AuthRequired, ConnectorError, ConstraintViolation
from vector_trading.connectors.models import (
    ConnectorConfig,
    Environment,
    OrderRequest,
    OrderType,
    Side,
)
from vector_trading.connectors.service import ConnectorService
from vector_trading.connectors.venues.dnse.base import TOKEN_TTL
from vector_trading.connectors.venues.dnse.sandbox import DnseSandbox
from vector_trading.connectors.venues.dnse.testing import (
    ACCOUNT_NO,
    API_KEY,
    API_SECRET,
    OTP_CODE,
    DnseMock,
    MockClock,
)
from vector_trading.connectors.venues.dnse.wire import SANDBOX_HOST

T0 = MockClock()()
EXPIRES = T0 + TOKEN_TTL
TARGET = "dnse-sandbox:main"
ORDERS = f"/accounts/{ACCOUNT_NO}/orders"
ORDER = {
    "client_order_id": "c1",
    "symbol": "ACB",
    "side": "BUY",
    "type": "LIMIT",
    "qty": "100",
    "limit_price": "1000000",
    "tif": "DAY",
}
LIMITS = {"max_order_value": "100000000", "max_orders_per_day": 1, "caps_currency": "VND"}
EXPIRED_TEXT = (
    "the DNSE trading token expired after 8 hours. Complete the otp step, then reconcile at "
    "DNSE with open_orders and fills_since before using a new id."
)
OTP = {"otp_type": "email_otp", "passcode": OTP_CODE}


class Clock(MockClock):
    """One clock for the service, its connector and the mock venue; the test sets ``now``."""

    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now


class Venue:
    """A ``DnseMock`` every connector of the test reaches; ``on_read`` runs on each GET."""

    def __init__(self, clock: Clock) -> None:
        self.mock = DnseMock(clock)
        self.on_read: Callable[[httpx.Request], None] = lambda request: None

    def handle(self, request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            self.on_read(request)
        return self.mock.handler(request)

    def connector_class(self) -> type[DnseSandbox]:
        venue = self

        class OnMock(DnseSandbox):
            def __init__(
                self,
                config: ConnectorConfig,
                http: httpx.AsyncClient | None = None,
                clock: Callable[[], datetime] | None = None,
            ) -> None:
                client = httpx.AsyncClient(
                    base_url=f"https://{SANDBOX_HOST}",
                    transport=httpx.MockTransport(venue.handle),
                )
                super().__init__(config, http=client, clock=clock)

        return OnMock

    def sent(self) -> list[tuple[str, str, str, str, bool]]:
        """Every request the venue saw: method, path, query, body, whether it held the token."""
        return [
            (row.method, row.path, row.query, row.body, row.trading_token is not None)
            for row in self.mock.requests
        ]

    def order_requests(self) -> list[dict[str, Any]]:
        return [
            json.loads(row.body)
            for row in self.mock.requests
            if row.method == "POST" and row.path == ORDERS
        ]


class Desk:
    """A signed-in ``dnse-sandbox`` account in one long-lived service on ``home``."""

    def __init__(self, home: Path, **limits: Any) -> None:
        self.home = home
        self.clock = Clock()
        self.venue = Venue(self.clock)
        self.svc = ConnectorService(
            home,
            clock=self.clock,
            connectors={"dnse-sandbox": self.venue.connector_class()},
            order_proof=lambda connector_id, cls: None,
            lock_wait=5.0,
        )
        self.svc.add_account(
            TARGET,
            environment="sandbox",
            fields={"api_key": API_KEY, "api_secret": API_SECRET},
            **(limits or LIMITS),
        )

    async def sign_in(self) -> None:
        """The stored credentials, then the email OTP: the token is minted at ``clock.now``."""
        await self.svc.auth(TARGET)
        done = await self.svc.auth(TARGET, OTP)
        assert done["authenticated"], done

    def files(self) -> dict[str, bytes]:
        """Every file of the home but the lock files, by relative path."""
        return {
            path.relative_to(self.home).as_posix(): path.read_bytes()
            for path in sorted(self.home.rglob("*"))
            if path.is_file() and "locks" not in path.relative_to(self.home).parts
        }

    def journal_ids(self) -> list[str]:
        path = self.svc.send_journal(TARGET).path
        if not path.exists():
            return []
        return [json.loads(line)["client_order_id"] for line in path.read_bytes().splitlines()]

    def audit_rows(self) -> list[dict[str, Any]]:
        return self.svc.audit(TARGET).read()


def sync(func: Callable[[Path], Coroutine[Any, Any, None]]) -> Callable[[Path], None]:
    def wrapper(tmp_path: Path) -> None:
        asyncio.run(func(tmp_path))

    wrapper.__name__ = func.__name__
    wrapper.__doc__ = func.__doc__
    return wrapper


async def refused(desk: Desk, order: dict[str, str] = ORDER) -> ConnectorError:
    with pytest.raises(ConnectorError) as caught:
        await desk.svc.submit(TARGET, order, dry_run=False)
    return caught.value


def assert_expired_refusal(error: ConnectorError) -> None:
    assert type(error) is AuthRequired
    assert error.code == "CONNECTOR_AUTH_REQUIRED"
    assert error.details["step"]["id"] == "otp"
    assert set(error.details) == {"step"}
    assert str(error) == EXPIRED_TEXT


def assert_refusal_row_only(before: dict[str, bytes], desk: Desk) -> None:
    """The refusal changed one file: the audit gained ``sent: false`` rows, nothing else."""
    after = desk.files()
    audit = desk.svc.audit(TARGET).path.relative_to(desk.home).as_posix()
    changed = sorted(name for name in after if after[name] != before.get(name))
    assert changed == [audit]
    assert sorted(set(before) - set(after)) == []
    assert all(not row["sent"] for row in desk.audit_rows())


@sync
async def test_a_lapsed_token_asks_for_the_otp_step_and_reserves_nothing(tmp_path: Path) -> None:
    desk = Desk(tmp_path / "home")
    async with desk.svc:
        await desk.sign_in()
        before = desk.files()
        requests = len(desk.venue.mock.requests)
        emails = desk.venue.mock.emails_sent
        desk.clock.now = EXPIRES + timedelta(seconds=1)

        error = await refused(desk)

        assert_expired_refusal(error)
        assert desk.venue.mock.requests[requests:] == []
        assert desk.venue.mock.emails_sent == emails
        assert desk.journal_ids() == []
        assert_refusal_row_only(before, desk)
        (row,) = desk.audit_rows()
        assert row["client_order_id"] == "c1"
        assert row["error"] == {"code": "CONNECTOR_AUTH_REQUIRED", "message": EXPIRED_TEXT}

        # The otp step alone mints a new token; the same id is free and sends once.
        await desk.svc.auth(TARGET, OTP)
        result = await desk.svc.submit(TARGET, ORDER, dry_run=False)
        assert result["ack"]["duplicate"] is False
        assert desk.journal_ids() == ["c1"]
        assert len(desk.venue.order_requests()) == 1
        # max_orders_per_day is 1: the cap counts only the order that was sent.
        with pytest.raises(ConstraintViolation):
            await desk.svc.submit(TARGET, {**ORDER, "client_order_id": "c2"}, dry_run=False)
    assert desk.journal_ids() == ["c1"]
    assert len(desk.venue.order_requests()) == 1


@sync
async def test_a_token_one_second_before_its_expiry_sends_the_order(tmp_path: Path) -> None:
    desk = Desk(tmp_path / "home")
    async with desk.svc:
        await desk.sign_in()
        desk.clock.now = EXPIRES - timedelta(seconds=1)
        result = await desk.svc.submit(TARGET, ORDER, dry_run=False)
    assert result["ack"]["client_order_id"] == "c1"
    assert result["ack"]["duplicate"] is False
    assert desk.journal_ids() == ["c1"]
    assert len(desk.venue.order_requests()) == 1


@sync
async def test_a_token_at_its_expiry_instant_has_lapsed(tmp_path: Path) -> None:
    desk = Desk(tmp_path / "home")
    async with desk.svc:
        await desk.sign_in()
        desk.clock.now = EXPIRES
        error = await refused(desk)
    assert_expired_refusal(error)
    assert desk.journal_ids() == []
    assert desk.venue.order_requests() == []


@sync
async def test_the_connector_s_own_check_agrees_at_the_expiry_instant(tmp_path: Path) -> None:
    """The guard and the connector's send share one comparison: both refuse at the instant."""
    clock = Clock()
    venue = Venue(clock)
    config = ConnectorConfig(
        connector_id="dnse-sandbox",
        account="main",
        environment=Environment.SANDBOX,
        fields={"api_key": API_KEY, "api_secret": API_SECRET},
    )
    connector = venue.connector_class()(config, clock=clock)
    await connector.connect()
    await connector.auth({"api_key": API_KEY, "api_secret": API_SECRET})
    await connector.auth(OTP)
    assert connector.session_expires_at == EXPIRES
    clock.now = EXPIRES - timedelta(microseconds=1)
    connector.require_order_session()
    clock.now = EXPIRES
    with pytest.raises(AuthRequired) as guard:
        connector.require_order_session()
    assert_expired_refusal(guard.value)
    await connector.auth(OTP)
    clock.now = connector.session_expires_at
    with pytest.raises(AuthRequired) as send:
        await connector.submit(
            OrderRequest(
                client_order_id="c1",
                symbol="ACB",
                side=Side.BUY,
                type=OrderType.LIMIT,
                qty=Decimal("100"),
                limit_price=Decimal("1000000"),
            )
        )
    assert_expired_refusal(send.value)
    assert venue.order_requests() == []
    await connector.close()


@sync
async def test_two_submits_at_once_with_a_lapsed_token_both_refuse(tmp_path: Path) -> None:
    desk = Desk(tmp_path / "home", max_order_value="100000000", caps_currency="VND")
    async with desk.svc:
        await desk.sign_in()
        before = desk.files()
        desk.clock.now = EXPIRES + timedelta(minutes=5)
        results = await asyncio.gather(
            desk.svc.submit(TARGET, ORDER, dry_run=False),
            desk.svc.submit(TARGET, {**ORDER, "client_order_id": "c2"}, dry_run=False),
            return_exceptions=True,
        )
        assert [type(item) for item in results] == [AuthRequired, AuthRequired]
        assert desk.journal_ids() == []
        assert desk.venue.order_requests() == []
        assert desk.venue.mock.emails_sent == 0
        assert_refusal_row_only(before, desk)
        assert sorted(row["client_order_id"] for row in desk.audit_rows()) == ["c1", "c2"]
        await desk.sign_in()
        for order_id in ("c1", "c2"):
            result = await desk.svc.submit(
                TARGET, {**ORDER, "client_order_id": order_id}, dry_run=False
            )
            assert result["ack"]["duplicate"] is False
    assert desk.journal_ids() == ["c1", "c2"]
    assert len(desk.venue.order_requests()) == 2


@sync
async def test_a_token_that_lapses_during_the_guard_s_reads_reserves_nothing(
    tmp_path: Path,
) -> None:
    """The token is live when the guard starts and lapses while it reads the instrument."""
    desk = Desk(tmp_path / "home")
    async with desk.svc:
        await desk.sign_in()
        desk.clock.now = EXPIRES - timedelta(seconds=1)

        def lapse(request: httpx.Request) -> None:
            if request.url.path == "/market/instruments":
                desk.clock.now = EXPIRES

        desk.venue.on_read = lapse
        error = await refused(desk)
    assert_expired_refusal(error)
    assert desk.journal_ids() == []
    assert desk.venue.order_requests() == []
    (row,) = desk.audit_rows()
    assert row["sent"] is False
    assert row["risk"]["checks"][-1] == {
        "name": "authenticated",
        "ok": False,
        "detail": "the order session lapsed before the send",
    }


@sync
async def test_a_dry_run_with_a_lapsed_token_would_not_submit(tmp_path: Path) -> None:
    desk = Desk(tmp_path / "home")
    async with desk.svc:
        await desk.sign_in()
        desk.clock.now = EXPIRES + timedelta(seconds=1)
        result = await desk.svc.submit(TARGET, ORDER, dry_run=True)
    assert result["would_submit"] is False
    checks = {item["name"]: item["ok"] for item in result["risk"]["checks"]}
    assert checks["authenticated"] is False
    assert desk.journal_ids() == []
    assert desk.venue.order_requests() == []


#: What a live-token submit sends, request by request.
INSTRUMENT = ("GET", "/market/instruments", "symbol=ACB&limit=100&page=1", "", False)
LIVE_RUN: list[tuple[str, str, str, str, bool]] = [
    INSTRUMENT,
    INSTRUMENT,
    # The service asks a sandbox whether it has a price band, before it values the order.
    ("GET", "/price/ACB/secdef", "boardId=G1", "", False),
    INSTRUMENT,
    ("GET", "/price/ACB/secdef", "boardId=G1", "", False),
    ("GET", f"/accounts/{ACCOUNT_NO}/loan-packages", "marketType=STOCK&symbol=ACB", "", False),
    (
        "POST",
        ORDERS,
        "marketType=STOCK&orderCategory=NORMAL",
        '{"symbol":"ACB","side":"NB","orderType":"LO","price":1000000,"quantity":100,'
        '"loanPackageId":5757}',
        True,
    ),
]


@sync
async def test_a_live_token_sends_the_same_requests_as_before(tmp_path: Path) -> None:
    desk = Desk(tmp_path / "home")
    async with desk.svc:
        await desk.sign_in()
        desk.clock.now = T0 + timedelta(hours=1)
        start = len(desk.venue.mock.requests)
        result = await desk.svc.submit(TARGET, ORDER, dry_run=False)
    assert desk.venue.sent()[start:] == LIVE_RUN
    assert result["ack"]["duplicate"] is False


@sync
async def test_many_decimal_places_are_sent_exactly(tmp_path: Path) -> None:
    desk = Desk(tmp_path / "home")
    order = {**ORDER, "qty": "100.0000000000", "limit_price": "1000000.000000000000"}
    async with desk.svc:
        await desk.sign_in()
        result = await desk.svc.submit(TARGET, order, dry_run=False)
    assert result["request"]["qty"] == "100.0000000000"
    assert result["request"]["limit_price"] == "1000000.000000000000"
    assert result["risk"]["order_value"] == "100000000.0000000000000000000000"
    (body,) = desk.venue.order_requests()
    assert body["price"] == 1000000
    assert body["quantity"] == 100
    assert desk.audit_rows()[-1]["risk"]["order_value"] == result["risk"]["order_value"]
