"""The expiry of an order session is checked before a real submit reserves its order id.

A lapsed session stops the order at the service guard with the otp step and the same
``AuthRequired`` as the connector's own refusal: no send journal line, no counted send, no order
request, no code sent. A live session sends the order once (Spec 33 sections 5.6 and C8). No
network: the venue and its connector are the ones of ``venue_double`` and the clock is the test's.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Coroutine
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from venue_double import ANSWER, CREDENTIALS, SESSION_LASTS, START, Clock, Exchange, on_mock

from vector_trading.connectors.errors import AuthRequired, ConnectorError, ConstraintViolation
from vector_trading.connectors.models import (
    ConnectorConfig,
    Environment,
    OrderRequest,
    OrderType,
    Side,
)
from vector_trading.connectors.service import ConnectorService

EXPIRES = START + SESSION_LASTS
TARGET = "dnse-sandbox:main"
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
EXPIRED_TEXT = "the session is over. Do the otp step."


class Venue(Exchange):
    """The venue every connector of the test reaches; ``on_read`` runs on each GET."""

    def __init__(self, clock: Clock) -> None:
        super().__init__(clock, coded=True)
        self.on_read: Callable[[httpx.Request], None] = lambda request: None

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            self.on_read(request)
        return super().handler(request)


class Desk:
    """A signed-in ``dnse-sandbox`` account in one long-lived service on ``home``."""

    def __init__(self, home: Path, **limits: Any) -> None:
        self.home = home
        self.clock = Clock()
        self.venue = Venue(self.clock)
        self.svc = ConnectorService(
            home,
            clock=self.clock,
            connectors={"dnse-sandbox": on_mock("dnse-sandbox", self.venue.handler)},
            order_proof=lambda connector_id, cls: None,
            lock_wait=5.0,
        )
        self.svc.add_account(
            TARGET,
            environment="sandbox",
            fields=CREDENTIALS,
            **(limits or LIMITS),
        )

    async def sign_in(self) -> None:
        """The stored credentials, then the code: the session starts at ``clock.now``."""
        await self.svc.auth(TARGET)
        done = await self.svc.auth(TARGET, ANSWER)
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
async def test_a_lapsed_session_asks_for_the_otp_step_and_reserves_nothing(tmp_path: Path) -> None:
    desk = Desk(tmp_path / "home")
    async with desk.svc:
        await desk.sign_in()
        before = desk.files()
        requests = len(desk.venue.requests)
        codes = desk.venue.codes_sent
        desk.clock.now = EXPIRES + timedelta(seconds=1)

        error = await refused(desk)

        assert_expired_refusal(error)
        assert desk.venue.requests[requests:] == []
        assert desk.venue.codes_sent == codes
        assert desk.journal_ids() == []
        assert_refusal_row_only(before, desk)
        (row,) = desk.audit_rows()
        assert row["client_order_id"] == "c1"
        assert row["error"] == {"code": "CONNECTOR_AUTH_REQUIRED", "message": EXPIRED_TEXT}

        # The otp step alone makes a new session; the same id is free and sends once.
        await desk.svc.auth(TARGET, ANSWER)
        result = await desk.svc.submit(TARGET, ORDER, dry_run=False)
        assert result["ack"]["duplicate"] is False
        assert desk.journal_ids() == ["c1"]
        assert len(desk.venue.writes) == 1
        # max_orders_per_day is 1: the cap counts only the order that was sent.
        with pytest.raises(ConstraintViolation):
            await desk.svc.submit(TARGET, {**ORDER, "client_order_id": "c2"}, dry_run=False)
    assert desk.journal_ids() == ["c1"]
    assert len(desk.venue.writes) == 1


@sync
async def test_a_session_one_second_before_its_expiry_sends_the_order(tmp_path: Path) -> None:
    desk = Desk(tmp_path / "home")
    async with desk.svc:
        await desk.sign_in()
        desk.clock.now = EXPIRES - timedelta(seconds=1)
        result = await desk.svc.submit(TARGET, ORDER, dry_run=False)
    assert result["ack"]["client_order_id"] == "c1"
    assert result["ack"]["duplicate"] is False
    assert desk.journal_ids() == ["c1"]
    assert len(desk.venue.writes) == 1


@sync
async def test_a_session_at_its_expiry_instant_has_lapsed(tmp_path: Path) -> None:
    desk = Desk(tmp_path / "home")
    async with desk.svc:
        await desk.sign_in()
        desk.clock.now = EXPIRES
        error = await refused(desk)
    assert_expired_refusal(error)
    assert desk.journal_ids() == []
    assert desk.venue.writes == []


@sync
async def test_the_check_of_the_connector_agrees_at_the_expiry_instant(tmp_path: Path) -> None:
    """The guard and the connector's send share one comparison: both refuse at the instant."""
    clock = Clock()
    venue = Venue(clock)
    config = ConnectorConfig(
        connector_id="dnse-sandbox",
        account="main",
        environment=Environment.SANDBOX,
        fields=CREDENTIALS,
    )
    connector = on_mock("dnse-sandbox", venue.handler)(config, clock=clock)
    await connector.connect()
    await connector.auth(CREDENTIALS)
    await connector.auth(ANSWER)
    assert connector.session_expires_at == EXPIRES
    clock.now = EXPIRES - timedelta(microseconds=1)
    connector.require_order_session()
    clock.now = EXPIRES
    with pytest.raises(AuthRequired) as guard:
        connector.require_order_session()
    assert_expired_refusal(guard.value)
    await connector.auth(ANSWER)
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
    assert venue.writes == []
    await connector.close()


@sync
async def test_two_submits_at_once_with_a_lapsed_session_both_refuse(tmp_path: Path) -> None:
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
        assert desk.venue.writes == []
        assert desk.venue.codes_sent == 0
        assert_refusal_row_only(before, desk)
        assert sorted(row["client_order_id"] for row in desk.audit_rows()) == ["c1", "c2"]
        await desk.sign_in()
        for order_id in ("c1", "c2"):
            result = await desk.svc.submit(
                TARGET, {**ORDER, "client_order_id": order_id}, dry_run=False
            )
            assert result["ack"]["duplicate"] is False
    assert desk.journal_ids() == ["c1", "c2"]
    assert len(desk.venue.writes) == 2


@sync
async def test_a_session_that_lapses_during_the_guard_s_reads_reserves_nothing(
    tmp_path: Path,
) -> None:
    """The session is live when the guard starts and lapses while it reads the instrument."""
    desk = Desk(tmp_path / "home")
    async with desk.svc:
        await desk.sign_in()
        desk.clock.now = EXPIRES - timedelta(seconds=1)

        def lapse(request: httpx.Request) -> None:
            if request.url.path == "/instruments":
                desk.clock.now = EXPIRES

        desk.venue.on_read = lapse
        error = await refused(desk)
    assert_expired_refusal(error)
    assert desk.journal_ids() == []
    assert desk.venue.writes == []
    (row,) = desk.audit_rows()
    assert row["sent"] is False
    assert row["risk"]["checks"][-1] == {
        "name": "authenticated",
        "ok": False,
        "detail": "the order session lapsed before the send",
    }


@sync
async def test_a_dry_run_with_a_lapsed_session_would_not_submit(tmp_path: Path) -> None:
    desk = Desk(tmp_path / "home")
    async with desk.svc:
        await desk.sign_in()
        desk.clock.now = EXPIRES + timedelta(seconds=1)
        result = await desk.svc.submit(TARGET, ORDER, dry_run=True)
    assert result["would_submit"] is False
    checks = {item["name"]: item["ok"] for item in result["risk"]["checks"]}
    assert checks["authenticated"] is False
    assert desk.journal_ids() == []
    assert desk.venue.writes == []


@sync
async def test_a_live_session_goes_with_the_order_and_with_no_read(tmp_path: Path) -> None:
    desk = Desk(tmp_path / "home")
    async with desk.svc:
        await desk.sign_in()
        desk.clock.now = START + timedelta(hours=1)
        start = len(desk.venue.requests)
        result = await desk.svc.submit(TARGET, ORDER, dry_run=False)
    sent = [(row.method, row.path, "x-session" in row.headers) for row in desk.venue.requests]
    assert [row for row in sent[start:] if row[0] != "GET"] == [("POST", "/order", True)]
    assert [row for row in sent[start:] if row[0] == "GET" and row[2]] == []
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
    (sent,) = desk.venue.writes
    assert sent.body["limit_price"] == "1000000.000000000000"
    assert sent.body["qty"] == "100.0000000000"
    assert desk.audit_rows()[-1]["risk"]["order_value"] == result["risk"]["order_value"]
