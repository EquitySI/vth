"""The connector service: accounts, the live guard (C7), the order audit, the lock and errors."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import functools
import json
import os
import stat
import subprocess
import sys
import threading
import time
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, ClassVar

import pytest
from venue_double import (
    ANSWER,
    CLASSES,
    CREDENTIALS,
    TOLD_FILE,
    Exchange,
    Gap,
    on_mock,
    serve,
    write_site,
)

from vector_trading.connectors import service as service_module
from vector_trading.connectors.auth import AccountAlert
from vector_trading.connectors.base import Connector
from vector_trading.connectors.credentials import (
    KEY_ENV,
    AccountDocument,
    FileStore,
    MemoryStore,
)
from vector_trading.connectors.errors import (
    AccountHalted,
    AuthRequired,
    ConnectorConfigError,
    ConnectorEnvironmentUnavailable,
    ConnectorNotFound,
    ConstraintViolation,
    OrderRejected,
    RateLimited,
    UnknownOrderState,
    VenueUnavailable,
)
from vector_trading.connectors.fake import OTP_CODE, FakeConnector, FakeOtpConnector
from vector_trading.connectors.models import (
    AccountSnapshot,
    Capabilities,
    ConnectorConfig,
    Constraints,
    Environment,
    Fill,
    FillsPage,
    Instrument,
    OrderAck,
    OrderRequest,
    OrderType,
    Quote,
    Side,
    TimeInForce,
)
from vector_trading.connectors.service import ConnectorService
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.live_journal import Journal

MARKER = "S3CR3T-MARKER-c0de"
T0 = datetime(2026, 11, 24, 9, 0, tzinfo=UTC)
CREDS = {"api_key": "public-key-1234", "api_secret": f"secret-{MARKER}"}
BUY = {
    "client_order_id": "c1",
    "symbol": "BTCUSDT",
    "side": "BUY",
    "type": "MARKET",
    "qty": "0.01",
}
AUDIT_KEYS = {
    "at",
    "action",
    "actor",
    "account",
    "environment",
    "dry_run",
    "client_order_id",
    "request",
    "risk",
    "sent",
    "latency_ms",
}


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


def sync(func: Callable[..., Awaitable[None]]) -> Callable[..., None]:
    """Run one async test body on its own loop; the service and its locks live inside it."""

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> None:
        asyncio.run(func(*args, **kwargs))  # type: ignore[arg-type]

    return wrapper


class SlowVenue(FakeConnector):
    """A venue whose idempotency is check-then-act across a network await, like real HTTP.

    ``sent`` counts requests that left for the venue; two unserialized submits with one id
    both leave.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.sent = 0

    async def submit(self, order: OrderRequest) -> OrderAck:
        self.require_authenticated()
        if order.client_order_id in self._acks:
            return replace(self._acks[order.client_order_id], duplicate=True)
        await asyncio.sleep(0)
        self.sent += 1
        await asyncio.sleep(0)
        return await super().submit(order)


class NoPositions(FakeConnector):
    """An account with no position, so a MARKET order has no mark to be valued at."""

    async def account(self) -> AccountSnapshot:
        snapshot = await super().account()
        return replace(snapshot, positions=())


class NoTouch(FakeConnector):
    """A venue that reads no touch, so only a BUY LIMIT order can be valued."""

    capabilities: ClassVar[Capabilities] = replace(FakeConnector.capabilities, supports_quote=False)


class CheapTouch(FakeConnector):
    """A touch of 999.95 / 1000.05, so 0.001 BTCUSDT is worth less than min_notional 10."""

    async def quote(self, symbol: str, *, at: datetime | None = None) -> Quote | None:
        touch = await super().quote(symbol, at=at)
        assert touch is not None
        return replace(touch, bid=Decimal("999.95"), ask=Decimal("1000.05"))


class LeakyVenue(FakeConnector):
    """Raises a library exception whose text carries a secret."""

    async def submit(self, order: OrderRequest) -> OrderAck:
        raise KeyError(f"Authorization: Bearer {MARKER}")


class HangingVenue(FakeConnector):
    """Accepts the write, then never answers: the caller's task gets cancelled mid-call."""

    async def submit(self, order: OrderRequest) -> OrderAck:
        ack = await super().submit(order)
        await asyncio.Event().wait()
        return ack

    async def cancel(self, client_order_id: str) -> None:
        await super().cancel(client_order_id)
        await asyncio.Event().wait()


class GatedVenue(FakeConnector):
    """Runs ``during`` inside ``constraints()``, i.e. during the guard's venue round trips."""

    during: Callable[[], object] | None = None

    async def constraints(self, symbol: str) -> Constraints:
        if self.during is not None:
            self.during()
        await asyncio.sleep(0)
        return await super().constraints(symbol)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def store() -> MemoryStore:
    return MemoryStore()


def make(
    home: Path,
    store: MemoryStore | FileStore,
    clock: Clock,
    classes: dict[str, type[Connector]] | None = None,
    **kwargs: Any,
) -> ConnectorService:
    return ConnectorService(
        home,
        store=store,
        clock=clock,
        monotonic=lambda: 0.0,
        connectors=classes or {"fake": FakeConnector, "fake-otp": FakeOtpConnector},
        order_proof=lambda connector_id, cls: None,
        **kwargs,
    )


@pytest.fixture
def svc(tmp_path: Path, store: MemoryStore, clock: Clock) -> ConnectorService:
    return make(tmp_path, store, clock)


def venue(svc: ConnectorService, target: str = "fake:main") -> Any:
    """The connector the service opened; tests reach it, callers of the service cannot."""
    return svc._open[target]


async def writes(svc: ConnectorService, target: str = "fake:main") -> int:
    count: int = venue(svc, target).transport.writes
    return count


def audit_rows(svc: ConnectorService, target: str = "fake:main") -> list[dict[str, Any]]:
    return svc.audit(target).read()


async def ready(svc: ConnectorService, **limits: Any) -> None:
    limits.setdefault("caps_currency", "USDT")
    svc.add_account("fake:main", environment="sandbox", fields=CREDS, **limits)
    await svc.auth("fake:main")


# ---------------------------------------------------------------------- accounts


def test_add_account_validates_then_lists_redacted(svc: ConnectorService) -> None:
    view = svc.add_account("fake:main", environment="sandbox", fields=CREDS)
    assert view["key"] == "fake:main"
    assert view["environment"] == "SANDBOX"
    assert view["halted"] is False
    accounts = svc.accounts()
    assert [item["key"] for item in accounts] == ["fake:main"]
    assert MARKER not in json.dumps(accounts)
    assert MARKER not in json.dumps(svc.get_account("fake:main"))


@pytest.mark.parametrize(
    ("kwargs", "field"),
    [
        ({"fields": {"api_key": "k", "nope": "x"}}, "nope"),
        ({"fields": {"api_key": ""}}, "api_key"),
        ({"environment": "paper"}, "environment"),
        ({"max_order_value": 10.5}, "max_order_value"),
        ({"max_order_value": "-1"}, "max_order_value"),
        ({"max_orders_per_day": 0}, "max_orders_per_day"),
    ],
)
def test_add_account_refuses_bad_input_and_writes_nothing(
    svc: ConnectorService, store: MemoryStore, kwargs: dict[str, Any], field: str
) -> None:
    arguments: dict[str, Any] = {"environment": "sandbox", **kwargs}
    with pytest.raises(ConnectorConfigError) as caught:
        svc.add_account("fake:main", **arguments)
    assert caught.value.details["field"] == field
    assert store.list() == []


def test_add_account_refuses_unknown_connectors_duplicates_and_bad_targets(
    svc: ConnectorService,
) -> None:
    with pytest.raises(ConnectorNotFound):
        svc.add_account("nope:main", environment="sandbox")
    with pytest.raises(ConnectorConfigError, match="<connector>:<account>"):
        svc.add_account("fake", environment="sandbox")
    svc.add_account("fake:main", environment="sandbox")
    with pytest.raises(ConnectorConfigError, match="already exists"):
        svc.add_account("fake:main", environment="sandbox")


@sync
async def test_remove_account(svc: ConnectorService) -> None:
    svc.add_account("fake:main", environment="sandbox")
    assert await svc.remove_account("fake:main") == {"key": "fake:main", "removed": True}
    assert svc.accounts() == []
    with pytest.raises(ConnectorConfigError):
        await svc.remove_account("fake:main")


@pytest.mark.parametrize("target", ["fake:../etc", "fake:a/b", "Fake:main", "fake:main:x"])
def test_targets_that_are_not_safe_file_names_are_refused(
    svc: ConnectorService, tmp_path: Path, target: str
) -> None:
    with pytest.raises(ConnectorConfigError):
        svc.add_account(target, environment="sandbox")
    with pytest.raises(ConnectorConfigError):
        svc.halt(target)
    assert not (tmp_path / "connectors").exists()


def test_enable_live_needs_a_positive_cap_and_disable_keeps_it(svc: ConnectorService) -> None:
    svc.add_account("fake:main", environment="live")
    with pytest.raises(ConnectorConfigError):
        svc.enable_live("fake:main", max_order_value="0")
    view = svc.enable_live(
        "fake:main", max_order_value="500", max_orders_per_day=3, caps_currency="USDT"
    )
    assert view["live_enabled"] is True
    assert view["max_order_value"] == "500"
    assert view["max_orders_per_day"] == 3
    view = svc.disable("fake:main")
    assert view["live_enabled"] is False
    assert view["max_order_value"] == "500"


# ---------------------------------------------------------------------- auth and doctor


@sync
async def test_auth_through_the_service_and_a_clean_doctor(svc: ConnectorService) -> None:
    svc.add_account("fake:main", environment="sandbox", fields=CREDS)
    result = await svc.auth("fake:main")
    assert result["authenticated"] is True
    assert result["step"] is None
    checks = await svc.doctor("fake:main")
    names = [item["name"] for item in checks]
    for name in ("fields", "session", "credentials", "permissions", "clock_skew", "ip_allowlist"):
        assert name in names
    assert names[-2:] == ["halt", "live_guard"]
    assert all(item["ok"] for item in checks), checks
    assert set(checks[0]) == {"name", "ok", "detail", "fix"}
    assert MARKER not in json.dumps(checks)
    assert "public-key-1234" not in json.dumps(checks)


@sync
async def test_doctor_reports_missing_fields_session_and_halt(svc: ConnectorService) -> None:
    svc.add_account("fake:main", environment="live")
    svc.halt("fake:main")
    checks = {item["name"]: item for item in await svc.doctor("fake:main")}
    assert checks["fields"]["ok"] is False
    assert "api_key" in checks["fields"]["detail"]
    assert checks["session"]["ok"] is False
    assert checks["credentials"]["ok"] is False
    assert checks["halt"]["ok"] is False
    assert checks["halt"]["fix"].startswith("Run 'vth connectors resume")
    assert checks["live_guard"]["ok"] is True
    assert "dry run only" in checks["live_guard"]["detail"]


@sync
async def test_fake_otp_resumes_across_processes(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    first = make(tmp_path, store, clock)
    first.add_account("fake-otp:main", environment="sandbox", fields=CREDS)
    result = await first.auth("fake-otp:main")
    assert result["step"]["id"] == "otp"
    assert result["account"]["pending"]["step_id"] == "otp"
    await first.aclose()

    second = make(tmp_path, store, clock)
    result = await second.auth("fake-otp:main", {"otp": OTP_CODE})
    assert result["authenticated"] is True
    assert result["account"]["pending"] is None
    assert result["account"]["authenticated_at"] == "2026-11-24T09:00:00Z"


@sync
async def test_a_credentials_account_restores_in_a_new_process(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    first = make(tmp_path, store, clock)
    await ready(first, max_order_value="1000")
    await first.aclose()

    second = make(tmp_path, store, clock)
    result = await second.submit("fake:main", BUY, dry_run=False)
    assert result["ack"]["status"] == "FILLED"
    assert await writes(second) == 1


@sync
async def test_env_overrides_authenticate_and_are_never_stored(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    secret = f"env-{MARKER}"
    svc = make(tmp_path, store, clock, overrides={"fake": {"api_secret": secret, "x": "y"}})
    svc.add_account("fake:main", environment="sandbox", fields={"api_key": "public-key-1234"})
    assert (await svc.auth("fake:main"))["authenticated"] is True
    view = svc.get_account("fake:main")
    rows = {row["name"]: row for row in view["fields"]}
    assert rows["api_secret"]["source"] == "env"
    document = store.load("fake", "main")
    assert document is not None
    assert "api_secret" not in document.fields
    assert secret not in json.dumps(document.to_storage())


# ---------------------------------------------------------------------- the live guard


@sync
async def test_submit_is_a_dry_run_by_default(svc: ConnectorService) -> None:
    await ready(svc)
    result = await svc.submit("fake:main", BUY)
    assert result["dry_run"] is True
    assert result["would_submit"] is False
    failing = [item["name"] for item in result["risk"]["checks"] if not item["ok"]]
    assert failing == ["max_order_value"]
    assert "ack" not in result
    assert await writes(svc) == 0
    (row,) = audit_rows(svc)
    assert row["dry_run"] is True
    assert row["sent"] is False
    assert row["result"] == {"would_submit": False}


@sync
async def test_a_sandbox_account_sends_with_a_cap_and_no_live_enabled(
    svc: ConnectorService,
) -> None:
    await ready(svc, max_order_value="1000")
    plan = await svc.submit("fake:main", BUY)
    assert plan["would_submit"] is True
    assert plan["risk"]["order_value"] == "310.0005"
    assert await writes(svc) == 0

    result = await svc.submit("fake:main", BUY, dry_run=False)
    assert result["dry_run"] is False
    assert result["ack"]["client_order_id"] == "c1"
    assert result["ack"]["duplicate"] is False
    assert await writes(svc) == 1
    rows = audit_rows(svc)
    assert [row["dry_run"] for row in rows] == [True, False]
    assert rows[1]["sent"] is True
    assert rows[1]["result"]["status"] == "FILLED"
    assert rows[1]["environment"] == "SANDBOX"


@sync
async def test_a_sandbox_account_without_a_cap_refuses_a_real_submit(
    svc: ConnectorService,
) -> None:
    await ready(svc)
    with pytest.raises(ConnectorConfigError) as caught:
        await svc.submit("fake:main", BUY, dry_run=False)
    assert caught.value.details == {"field": "max_order_value", "guard": "max_order_value"}
    assert await writes(svc) == 0
    (row,) = audit_rows(svc)
    assert row["error"]["code"] == "CONNECTOR_CONFIG"
    assert row["sent"] is False


@sync
async def test_a_live_account_needs_live_enabled(svc: ConnectorService) -> None:
    svc.add_account("fake:main", environment="live", fields=CREDS, max_order_value="1000")
    await svc.auth("fake:main")
    plan = await svc.submit("fake:main", BUY)
    assert plan["would_submit"] is False
    with pytest.raises(ConnectorConfigError) as caught:
        await svc.submit("fake:main", BUY, dry_run=False)
    assert caught.value.details["guard"] == "live_enabled"
    assert await writes(svc) == 0


@sync
async def test_a_live_account_needs_a_cap_even_when_enabled(
    svc: ConnectorService, store: MemoryStore
) -> None:
    svc.add_account("fake:main", environment="live", fields=CREDS)
    document = store.load("fake", "main")
    assert document is not None
    store.save(replace(document, live_enabled=True))
    await svc.auth("fake:main")
    with pytest.raises(ConnectorConfigError) as caught:
        await svc.submit("fake:main", BUY, dry_run=False)
    assert caught.value.details["guard"] == "max_order_value"
    checks = {item["name"]: item for item in await svc.doctor("fake:main")}
    assert checks["live_guard"]["ok"] is False


@sync
async def test_a_live_account_with_live_enabled_and_a_cap_sends(svc: ConnectorService) -> None:
    svc.add_account("fake:main", environment="live", fields=CREDS)
    svc.enable_live("fake:main", max_order_value="1000", caps_currency="USDT")
    await svc.auth("fake:main")
    result = await svc.submit("fake:main", BUY, dry_run=False)
    assert result["ack"]["status"] == "FILLED"
    assert await writes(svc) == 1
    assert audit_rows(svc)[0]["environment"] == "LIVE"


@sync
async def test_an_order_above_the_cap_is_a_constraint_before_the_venue(
    svc: ConnectorService,
) -> None:
    await ready(svc, max_order_value="100")
    with pytest.raises(ConstraintViolation) as caught:
        await svc.submit("fake:main", BUY, dry_run=False)
    assert caught.value.code == "ORDER_CONSTRAINT"
    assert caught.value.details["guard"] == "order_value"
    assert caught.value.problems[0]["field"] == "max_order_value"
    assert caught.value.problems[0]["message"] == (
        "order c1 is worth 310.0005, above max_order_value 100 by 210.0005"
    )
    assert await writes(svc) == 0
    (row,) = audit_rows(svc)
    assert row["error"]["code"] == "ORDER_CONSTRAINT"
    assert row["sent"] is False
    assert row["risk"]["cap"] == "100"
    assert row["risk"]["order_value"] == "310.0005"
    assert row["risk"]["ok"] is False


@sync
async def test_the_halt_file_stops_submits_until_resume(svc: ConnectorService) -> None:
    await ready(svc, max_order_value="1000")
    svc.halt("fake:main", reason="manual")
    assert svc.halt_path(service_module.AccountRef("fake", "main")).name == "fake-main.halt"
    assert svc.get_account("fake:main")["halted"] is True
    with pytest.raises(AccountHalted) as caught:
        await svc.submit("fake:main", BUY, dry_run=False)
    assert caught.value.code == "CONNECTOR_HALTED"
    assert caught.value.details["reason"] == "halt"
    assert caught.value.details["guard"] == "halt"
    assert await writes(svc) == 0
    (row,) = audit_rows(svc)
    assert row["error"]["code"] == "CONNECTOR_HALTED"
    assert row["sent"] is False
    svc.resume("fake:main")
    await svc.submit("fake:main", BUY, dry_run=False)
    assert await writes(svc) == 1


@sync
async def test_daily_order_cap_counts_new_ids_only(svc: ConnectorService, clock: Clock) -> None:
    await ready(svc, max_order_value="1000", max_orders_per_day=1)
    await svc.submit("fake:main", BUY, dry_run=False)
    repeat = await svc.submit("fake:main", BUY, dry_run=False)
    assert repeat["ack"]["duplicate"] is True
    with pytest.raises(ConstraintViolation) as caught:
        await svc.submit("fake:main", {**BUY, "client_order_id": "c2"}, dry_run=False)
    assert caught.value.code == "ORDER_CONSTRAINT"
    assert caught.value.problems[0]["field"] == "max_orders_per_day"
    assert caught.value.problems[0]["message"] == (
        "2 orders today, above max_orders_per_day 1 by 1"
    )
    assert await writes(svc) == 1
    assert audit_rows(svc)[-1]["error"]["code"] == "ORDER_CONSTRAINT"
    clock.advance(days=1)
    await svc.submit("fake:main", {**BUY, "client_order_id": "c2"}, dry_run=False)
    assert await writes(svc) == 2


@sync
async def test_daily_notional_cap(svc: ConnectorService) -> None:
    await ready(svc, max_order_value="1000", max_notional_per_day="500")
    await svc.submit("fake:main", BUY, dry_run=False)
    with pytest.raises(ConstraintViolation) as caught:
        await svc.submit("fake:main", {**BUY, "client_order_id": "c2"}, dry_run=False)
    assert caught.value.code == "ORDER_CONSTRAINT"
    assert caught.value.problems[0]["field"] == "max_notional_per_day"
    assert caught.value.problems[0]["message"] == (
        "today's notional would be 620.0010, above max_notional_per_day 500 by 120.0010"
    )
    assert await writes(svc) == 1
    assert audit_rows(svc)[-1]["error"]["code"] == "ORDER_CONSTRAINT"


@sync
async def test_a_market_order_on_a_flat_account_is_valued_at_the_touch(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    svc = make(tmp_path, store, clock, {"fake": NoPositions})
    await ready(svc, max_order_value="1000")
    result = await svc.submit("fake:main", BUY, dry_run=False, reference_price="30000")
    assert (result["risk"]["order_value"], result["risk"]["price_source"]) == ("310.0005", "ask")
    assert await writes(svc) == 1


@sync
async def test_a_market_order_below_min_notional_is_refused_before_the_venue(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    svc = make(tmp_path, store, clock, {"fake": CheapTouch})
    await ready(svc, max_order_value="1000")
    order = {**BUY, "qty": "0.001", "reference_price": "1"}
    with pytest.raises(ConstraintViolation) as caught:
        await svc.submit("fake:main", order, dry_run=False)
    assert caught.value.details["guard"] == "constraints"
    assert caught.value.problems == [
        {"field": "qty", "message": "notional 1.00005 is below min_notional 10."}
    ]
    assert await writes(svc) == 0


@sync
async def test_a_market_order_without_a_price_reports_the_notional_not_applicable(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    svc = make(tmp_path, store, clock, {"fake": NoTouch})
    await ready(svc, max_order_value="1000")
    result = await svc.submit("fake:main", BUY)
    checks = {item["name"]: item for item in result["risk"]["checks"]}
    assert checks["valuation"]["ok"] is False
    assert checks["constraints"]["ok"] is True
    assert "not applicable: min_notional" in checks["constraints"]["detail"]
    assert await writes(svc) == 0


@sync
async def test_the_order_may_carry_its_reference_price(svc: ConnectorService) -> None:
    await ready(svc, max_order_value="1000")
    with pytest.raises(ConnectorConfigError) as caught:
        await svc.submit("fake:main", {**BUY, "reference_price": 20000.0})
    assert caught.value.details["field"] == "reference_price"
    result = await svc.submit("fake:main", {**BUY, "reference_price": "40000"}, dry_run=False)
    assert result["risk"]["order_value"] == "400.00"
    assert audit_rows(svc)[0]["risk"]["order_value"] == "400.00"
    assert await writes(svc) == 1


@sync
async def test_a_limit_order_is_valued_at_its_limit(svc: ConnectorService) -> None:
    await ready(svc, max_order_value="200")
    order = {**BUY, "type": "LIMIT", "qty": "0.01", "limit_price": "20000.00"}
    result = await svc.submit("fake:main", order, dry_run=False)
    assert result["risk"]["order_value"] == "200.0000"
    assert result["ack"]["status"] == "NEW"


@sync
async def test_constraint_problems_are_listed_and_never_sent(svc: ConnectorService) -> None:
    await ready(svc, max_order_value="1000")
    bad = {**BUY, "qty": "0.0105"}
    plan = await svc.submit("fake:main", bad)
    assert plan["would_submit"] is False
    assert plan["problems"] == [
        {"field": "qty", "message": "qty 0.0105 is not a multiple of step_size 0.001."}
    ]
    with pytest.raises(ConstraintViolation) as caught:
        await svc.submit("fake:main", bad, dry_run=False)
    assert caught.value.problems[0]["field"] == "qty"
    assert caught.value.details["guard"] == "constraints"
    assert await writes(svc) == 0


@pytest.mark.parametrize(
    ("order", "detail"),
    [
        (
            {"qty": "0.0105"},
            "qty 0.0105 is not a multiple of step_size 0.001 at price 31000.05.",
        ),
        (
            {"qty": "0.0105", "type": "LIMIT", "limit_price": "20000.005"},
            "qty 0.0105 is not a multiple of step_size 0.001; "
            "limit_price 20000.005 is not a multiple of tick_size 0.01 at price 20000.005.",
        ),
        ({}, "the request meets the instrument constraints at price 31000.05"),
    ],
    ids=["one problem", "two problems", "none"],
)
@sync
async def test_the_detail_of_the_constraints_has_one_full_stop(
    svc: ConnectorService, order: dict[str, str], detail: str
) -> None:
    await ready(svc, max_order_value="1000")
    plan = await svc.submit("fake:main", {**BUY, **order})
    checks = {row["name"]: row["detail"] for row in plan["risk"]["checks"]}
    assert checks["constraints"] == detail


@sync
async def test_an_unauthenticated_real_submit_is_auth_required(
    svc: ConnectorService,
) -> None:
    svc.add_account(
        "fake-otp:main",
        environment="sandbox",
        fields=CREDS,
        max_order_value="1000",
        caps_currency="USDT",
    )
    plan = await svc.submit("fake-otp:main", BUY)
    checks = {item["name"]: item["ok"] for item in plan["risk"]["checks"]}
    assert checks["authenticated"] is False
    assert checks["valuation"] is False
    with pytest.raises(AuthRequired) as caught:
        await svc.submit("fake-otp:main", BUY, dry_run=False)
    assert caught.value.details["step"]["id"] == "credentials"
    assert await writes(svc, "fake-otp:main") == 0


@pytest.mark.parametrize(
    ("order", "field"),
    [
        ({**BUY, "qty": 0.01}, "qty"),
        ({**BUY, "price": "1"}, "price"),
        ({**BUY, "side": "HOLD"}, "order"),
    ],
)
def test_malformed_orders_are_connector_config(
    svc: ConnectorService, order: dict[str, Any], field: str
) -> None:
    svc.add_account("fake:main", environment="sandbox")
    with pytest.raises(ConnectorConfigError) as caught:
        asyncio.run(svc.submit("fake:main", order))
    assert caught.value.details["field"] == field


# ---------------------------------------------------------------------- the per-account lock


@sync
async def test_two_parallel_submits_with_one_id_reach_the_venue_once(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    svc = make(tmp_path, store, clock, {"fake": SlowVenue})
    await ready(svc, max_order_value="1000")
    first, second = await asyncio.gather(
        svc.submit("fake:main", BUY, dry_run=False),
        svc.submit("fake:main", BUY, dry_run=False),
    )
    assert venue(svc).sent == 1
    assert sorted([first["ack"]["duplicate"], second["ack"]["duplicate"]]) == [False, True]
    assert first["ack"]["venue_order_id"] == second["ack"]["venue_order_id"]


@sync
async def test_without_the_lock_the_slow_venue_double_sends(clock: Clock) -> None:
    slow = SlowVenue(
        ConnectorConfig("fake", "main", Environment.SANDBOX, fields=CREDS), clock=clock
    )
    await slow.connect()
    await slow.auth(CREDS)
    request = OrderRequest(**{**BUY, "qty": Decimal("0.01")})
    await asyncio.gather(slow.submit(request), slow.submit(request))
    assert slow.sent == 2  # the control: the service lock is what makes it one


# ---------------------------------------------------------------------- errors and audit


@sync
async def test_connector_errors_pass_through(svc: ConnectorService) -> None:
    await ready(svc, max_order_value="1000")
    venue(svc).fail_next(RateLimited(retry_after=3.0))
    with pytest.raises(RateLimited) as caught:
        await svc.account_snapshot("fake:main")
    assert caught.value.details == {"retry_after": 3.0}


@sync
async def test_other_exceptions_become_venue_unavailable_with_the_class_name(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    svc = make(tmp_path, store, clock, {"fake": LeakyVenue})
    await ready(svc, max_order_value="1000")
    with pytest.raises(VenueUnavailable) as caught:
        await svc.submit("fake:main", BUY, dry_run=False)
    assert caught.value.details == {"cause": "KeyError"}
    assert caught.value.__cause__ is None
    assert MARKER not in str(caught.value)
    (row,) = audit_rows(svc)
    assert row["error"]["code"] == "VENUE_UNAVAILABLE"
    assert row["sent"] is True
    assert MARKER not in svc.audit("fake:main").path.read_text()


@sync
async def test_audit_rows_have_explicit_fields_mode_0600_and_no_secret(
    svc: ConnectorService,
) -> None:
    await ready(svc, max_order_value="1000")
    await svc.submit("fake:main", BUY)
    await svc.submit("fake:main", BUY, dry_run=False)
    await svc.submit(
        "fake:main",
        {**BUY, "client_order_id": "lim", "type": "LIMIT", "limit_price": "20000.00"},
        dry_run=False,
    )
    await svc.cancel("fake:main", "lim")
    with pytest.raises(UnknownOrderState):
        await svc.cancel("fake:main", "missing")
    path = svc.audit("fake:main").path
    assert path.name == "fake-main.orders.jsonl"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    text = path.read_text()
    assert MARKER not in text
    assert "public-key-1234" not in text
    rows = audit_rows(svc)
    assert [row["action"] for row in rows] == ["submit", "submit", "submit", "cancel", "cancel"]
    for row in rows:
        assert set(row) - {"result", "error"} == AUDIT_KEYS
        assert ("result" in row) != ("error" in row)
        assert set(row["risk"]) == {
            "ok",
            "cap",
            "currency",
            "order_value",
            "price",
            "price_source",
            "quote",
            "checks",
        }
        assert row["at"].endswith("Z")
        assert row["latency_ms"] == 0
    assert rows[3]["result"] == {"key": "fake:main", "client_order_id": "lim", "canceled": True}
    assert rows[4]["error"]["code"] == "ORDER_UNKNOWN"


@sync
async def test_cancel_is_allowed_while_halted(svc: ConnectorService) -> None:
    await ready(svc, max_order_value="1000")
    order = {**BUY, "client_order_id": "lim", "type": "LIMIT", "limit_price": "20000.00"}
    await svc.submit("fake:main", order, dry_run=False)
    svc.halt("fake:main")
    assert (await svc.cancel("fake:main", "lim"))["canceled"] is True
    assert await svc.open_orders("fake:main") == []


# ---------------------------------------------------------------------- reads


@sync
async def test_reads_go_through_the_session(svc: ConnectorService) -> None:
    await ready(svc, max_order_value="1000")
    snapshot = await svc.account_snapshot("fake:main")
    assert snapshot["account_id"] == "fake:main"
    order = {**BUY, "client_order_id": "lim", "type": "LIMIT", "limit_price": "20000.00"}
    await svc.submit("fake:main", order, dry_run=False)
    await svc.submit("fake:main", BUY, dry_run=False)
    assert [item["client_order_id"] for item in await svc.open_orders("fake:main")] == ["lim"]
    page = await svc.fills("fake:main")
    assert [item["client_order_id"] for item in page["fills"]] == ["c1"]
    assert (await svc.fills("fake:main", page["cursor"]))["cursor"] == page["cursor"]


@sync
async def test_reads_of_an_unauthenticated_account_raise_auth_required(
    svc: ConnectorService,
) -> None:
    svc.add_account("fake-otp:main", environment="sandbox", fields=CREDS)
    await svc.auth("fake-otp:main")
    with pytest.raises(AuthRequired) as caught:
        await svc.open_orders("fake-otp:main")
    assert caught.value.details["step"]["id"] == "otp"


@sync
async def test_instruments_with_and_without_an_account(svc: ConnectorService) -> None:
    listed = await svc.instruments("fake")
    assert [item["symbol"] for item in listed] == ["BTCUSDT", "ETHUSDT"]
    svc.add_account("fake:main", environment="sandbox")
    assert await svc.instruments("fake:main") == listed
    with pytest.raises(ConnectorConfigError):
        await svc.submit("fake:main", {**BUY, "symbol": "DOGEUSDT"})


@sync
async def test_unknown_accounts_are_connector_config(svc: ConnectorService) -> None:
    with pytest.raises(ConnectorConfigError) as caught:
        await svc.submit("fake:ghost", BUY)
    assert caught.value.details["field"] == "account"
    with pytest.raises(ConnectorNotFound):
        await svc.doctor("ghost:main")


@sync
async def test_end_to_end_on_a_file_store(tmp_path: Path, clock: Clock) -> None:
    store = FileStore(tmp_path / "connectors")
    async with make(tmp_path, store, clock) as svc:
        await ready(svc, max_order_value="1000")
        await svc.submit("fake:main", BUY, dry_run=False)
    root = tmp_path / "connectors"
    names = sorted(path.name for path in root.iterdir())
    assert names == [
        "fake-main.enc",
        "fake-main.events.jsonl",
        "fake-main.orders.jsonl",
        "fake-main.sends.jsonl",
        "key",
        "locks",
    ]
    locks = root / "locks"
    assert stat.S_IMODE(locks.stat().st_mode) == 0o700
    assert sorted(path.name for path in locks.iterdir()) == ["fake-main.lock"]
    files = [root / name for name in names if name != "locks"] + [locks / "fake-main.lock"]
    for path in files:
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert MARKER.encode() not in path.read_bytes()


def test_the_service_reads_no_process_environment() -> None:
    source = Path(service_module.__file__).read_text(encoding="utf-8")
    assert "os.environ" not in source
    assert "getenv" not in source


# ---------------------------------------------------------------------- review findings


def test_the_service_hands_out_no_connector() -> None:
    public = [name for name in dir(ConnectorService) if not name.startswith("_")]
    assert "open" not in public
    for name in public:
        annotation = getattr(ConnectorService, name).__annotations__.get("return", "")
        assert "Connector" not in str(annotation).replace("ConnectorService", ""), name


async def _cancel_when(task: asyncio.Task[Any], ready_now: Callable[[], bool]) -> None:
    for _ in range(200):
        if ready_now():
            break
        await asyncio.sleep(0)
    assert ready_now()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


@sync
async def test_a_submit_cancelled_after_the_send_is_audited_and_counted(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    svc = make(tmp_path, store, clock, {"fake": HangingVenue})
    await ready(svc, max_order_value="1000", max_orders_per_day=1)
    task = asyncio.create_task(svc.submit("fake:main", BUY, dry_run=False))
    await _cancel_when(task, lambda: "fake:main" in svc._open and venue(svc).transport.writes == 1)
    (row,) = audit_rows(svc)
    assert row["error"]["code"] == "ORDER_UNKNOWN"
    assert row["sent"] is True
    assert row["client_order_id"] == "c1"
    # The interrupted order counts against the daily cap: a second id is refused.
    with pytest.raises(ConstraintViolation) as caught:
        await svc.submit("fake:main", {**BUY, "client_order_id": "c2"}, dry_run=False)
    assert caught.value.code == "ORDER_CONSTRAINT"
    assert caught.value.problems[0]["field"] == "max_orders_per_day"
    assert await writes(svc) == 1


@sync
async def test_a_submit_cancelled_before_the_send_is_audited_as_not_sent(
    svc: ConnectorService,
) -> None:
    await ready(svc, max_order_value="1000")
    entered = asyncio.Event()
    target = venue(svc)

    async def stuck(symbol: str) -> Constraints:
        entered.set()
        await asyncio.Event().wait()
        return await FakeConnector.constraints(target, symbol)

    target.constraints = stuck
    task = asyncio.create_task(svc.submit("fake:main", BUY, dry_run=False))
    await _cancel_when(task, entered.is_set)
    (row,) = audit_rows(svc)
    assert row["error"]["code"] == "ORDER_UNKNOWN"
    assert row["sent"] is False
    assert await writes(svc) == 0


@sync
async def test_a_cancel_interrupted_mid_call_is_audited(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    svc = make(tmp_path, store, clock, {"fake": HangingVenue})
    await ready(svc, max_order_value="1000")
    order = {**BUY, "client_order_id": "lim", "type": "LIMIT", "limit_price": "20000.00"}
    venue(svc).transport.writes = 0
    task = asyncio.create_task(svc.submit("fake:main", order, dry_run=False))
    await _cancel_when(task, lambda: venue(svc).transport.writes == 1)
    task = asyncio.create_task(svc.cancel("fake:main", "lim"))
    await _cancel_when(task, lambda: venue(svc).transport.writes == 2)
    row = audit_rows(svc)[-1]
    assert row["action"] == "cancel"
    assert row["error"]["code"] == "ORDER_UNKNOWN"
    assert row["sent"] is True


@sync
async def test_a_halt_written_during_the_guard_stops_the_send(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    svc = make(tmp_path, store, clock, {"fake": GatedVenue})
    await ready(svc, max_order_value="1000")
    venue(svc).during = lambda: svc.halt("fake:main", reason="other process")
    with pytest.raises(AccountHalted) as caught:
        await svc.submit("fake:main", BUY, dry_run=False)
    assert caught.value.details == {"reason": "halt", "guard": "halt"}
    assert await writes(svc) == 0
    (row,) = audit_rows(svc)
    assert row["sent"] is False
    assert row["risk"]["ok"] is False
    assert row["risk"]["checks"][-1] == {
        "name": "halt",
        "ok": False,
        "detail": "the halt file appeared before the send",
    }


@sync
async def test_disable_during_the_guard_stops_a_live_send(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    svc = make(tmp_path, store, clock, {"fake": GatedVenue})
    svc.add_account("fake:main", environment="live", fields=CREDS)
    svc.enable_live("fake:main", max_order_value="1000", caps_currency="USDT")
    await svc.auth("fake:main")
    venue(svc).during = lambda: svc.disable("fake:main")
    with pytest.raises(ConnectorConfigError) as caught:
        await svc.submit("fake:main", BUY, dry_run=False)
    assert caught.value.details["guard"] == "live_enabled"
    assert await writes(svc) == 0


@sync
async def test_a_cap_lowered_during_the_guard_stops_the_send(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    svc = make(tmp_path, store, clock, {"fake": GatedVenue})
    await ready(svc, max_order_value="1000")

    def lower() -> None:
        document = store.load("fake", "main")
        assert document is not None
        store.save(replace(document, max_order_value=Decimal("100")))

    venue(svc).during = lower
    with pytest.raises(ConstraintViolation) as caught:
        await svc.submit("fake:main", BUY, dry_run=False)
    assert caught.value.code == "ORDER_CONSTRAINT"
    assert caught.value.details["guard"] == "order_value"
    assert caught.value.problems[0]["field"] == "max_order_value"
    assert caught.value.problems[0]["message"] == (
        "order c1 is worth 310.0005, above max_order_value 100 by 210.0005"
    )
    assert await writes(svc) == 0


# ---------------------------------------------------------------------- the caps currency (D8)

ETHBTC = Instrument(
    symbol="ETHBTC",
    base="ETH",
    quote="BTC",
    kind="spot",
    market="spot",
    tick_size=Decimal("0.00001"),
    step_size=Decimal("0.001"),
    min_qty=Decimal("0.001"),
    max_qty=Decimal("10000"),
    min_notional=Decimal("0.0001"),
)
ETHBTC_BUY = {
    "client_order_id": "x1",
    "symbol": "ETHBTC",
    "side": "BUY",
    "type": "LIMIT",
    "qty": "10",
    "limit_price": "0.07",
}


class CrossVenue(FakeConnector):
    """The fake plus ETHBTC, quoted in BTC; counts every instrument read."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.instrument_reads = 0
        self.list_reads = 0

    def _instrument(self, symbol: str) -> Instrument:
        return ETHBTC if symbol == "ETHBTC" else super()._instrument(symbol)

    async def instruments(self) -> list[Instrument]:
        self.list_reads += 1
        return [*await super().instruments(), ETHBTC]

    async def instrument(self, symbol: str) -> Instrument:
        self.instrument_reads += 1
        return await super().instrument(symbol)


class Answer(CrossVenue):
    """``instrument()`` answers whatever ``answer`` returns for the symbol."""

    answer: ClassVar[Callable[[Instrument], Any]]

    async def instrument(self, symbol: str) -> Any:
        listed = await super().instrument(symbol)
        return type(self).answer(listed)


def answering(answer: Callable[[Instrument], Any]) -> type[Answer]:
    return type("AnswerVenue", (Answer,), {"answer": staticmethod(answer)})


class Raising(CrossVenue):
    """``instrument()`` raises ``error()``."""

    error: ClassVar[Callable[[], BaseException]]

    async def instrument(self, symbol: str) -> Instrument:
        self.instrument_reads += 1
        raise type(self).error()


def raising(error: Callable[[], BaseException]) -> type[Raising]:
    return type("RaisingVenue", (Raising,), {"error": staticmethod(error)})


class BaseDefault(CrossVenue):
    """A connector without an ``instrument`` override: the base default reads ``instruments()``."""

    instrument = Connector.instrument  # type: ignore[assignment]


class TouchGated(CrossVenue):
    """Runs ``during`` in the touch read: after the caps currency check, before the send."""

    during: Callable[[], object] | None = None

    async def quote(self, symbol: str, *, at: datetime | None = None) -> Quote | None:
        if self.during is not None:
            self.during()
        return await super().quote(symbol, at=at)


def cross(tmp_path: Path, store: MemoryStore | FileStore, clock: Clock, cls: type = CrossVenue):
    return make(tmp_path, store, clock, {"fake": cls})


def refused_row(svc: ConnectorService) -> dict[str, Any]:
    (row,) = audit_rows(svc)
    assert row["sent"] is False
    return row


@sync
async def test_a_real_submit_without_a_caps_currency_is_refused_before_any_venue_read(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    svc = cross(tmp_path, store, clock)
    await ready(svc, max_order_value="1000", caps_currency=None)
    with pytest.raises(ConnectorConfigError) as caught:
        await svc.submit("fake:main", BUY, dry_run=False)
    assert caught.value.code == "CONNECTOR_CONFIG"
    assert caught.value.details == {"field": "caps_currency", "guard": "caps_currency"}
    assert "--caps-currency C" in str(caught.value)
    assert venue(svc).instrument_reads == 0
    assert await writes(svc) == 0
    row = refused_row(svc)
    assert row["error"]["code"] == "CONNECTOR_CONFIG"
    assert row["risk"]["currency"] is None


@sync
async def test_a_dry_run_without_a_caps_currency_shows_it_and_the_quote_currency(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    svc = cross(tmp_path, store, clock)
    await ready(svc, max_order_value="1000", caps_currency=None)
    plan = await svc.submit("fake:main", BUY)
    assert plan["would_submit"] is False
    failing = [item for item in plan["risk"]["checks"] if not item["ok"]]
    assert failing == [
        {
            "name": "caps_currency",
            "ok": False,
            "detail": "no caps_currency is set (BTCUSDT is quoted in USDT)",
        }
    ]
    assert plan["risk"]["currency"] is None
    assert venue(svc).instrument_reads == 1
    assert await writes(svc) == 0


@sync
async def test_an_order_quoted_in_another_currency_is_refused(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    """ETHBTC is quoted in BTC: its 0.70 would be checked against a cap in USDT."""
    svc = cross(tmp_path, store, clock)
    await ready(svc, max_order_value="1000", caps_currency="USDT")
    plan = await svc.submit("fake:main", ETHBTC_BUY)
    assert plan["would_submit"] is False
    assert {item["name"]: item for item in plan["risk"]["checks"]}["caps_currency"] == {
        "name": "caps_currency",
        "ok": False,
        "detail": "ETHBTC is quoted in BTC; the caps are in USDT",
    }
    with pytest.raises(ConstraintViolation) as caught:
        await svc.submit("fake:main", ETHBTC_BUY, dry_run=False)
    assert caught.value.code == "ORDER_CONSTRAINT"
    assert caught.value.details["guard"] == "caps_currency"
    assert caught.value.problems == [
        {
            "field": "caps_currency",
            "message": (
                "ETHBTC is quoted in BTC, not in the caps currency USDT; nothing is converted"
            ),
        }
    ]
    assert await writes(svc) == 0
    rows = audit_rows(svc)
    assert [row["sent"] for row in rows] == [False, False]
    assert rows[1]["risk"]["currency"] == "USDT"
    assert rows[1]["error"]["code"] == "ORDER_CONSTRAINT"


@sync
async def test_the_same_order_is_sent_when_the_caps_are_in_its_quote_currency(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    svc = cross(tmp_path, store, clock)
    await ready(svc, max_order_value="1", caps_currency="btc")
    assert svc.get_account("fake:main")["caps_currency"] == "BTC"
    result = await svc.submit("fake:main", ETHBTC_BUY, dry_run=False)
    assert result["ack"]["status"] == "NEW"
    assert (result["risk"]["order_value"], result["risk"]["currency"]) == ("0.70", "BTC")
    assert await writes(svc) == 1


@pytest.mark.parametrize("currency", ["USDC", "USD", "BUSD", "FDUSD", "UST", "USDT0", "VND"])
@sync
async def test_a_look_alike_caps_currency_is_another_currency(
    tmp_path: Path, store: MemoryStore, clock: Clock, currency: str
) -> None:
    """USDT, USDC and USD stay distinct: no stablecoin parity, no conversion."""
    svc = cross(tmp_path, store, clock)
    await ready(svc, max_order_value="1000", caps_currency=currency)
    with pytest.raises(ConstraintViolation) as caught:
        await svc.submit("fake:main", BUY, dry_run=False)
    assert caught.value.details["guard"] == "caps_currency"
    assert await writes(svc) == 0
    assert refused_row(svc)["risk"]["currency"] == currency


@pytest.mark.parametrize("quote", ["usdt", "USDT ", "USD\u0422", "USD"])
@sync
async def test_a_venue_quote_currency_is_compared_exactly(
    tmp_path: Path, store: MemoryStore, clock: Clock, quote: str
) -> None:
    """A venue's lower-case or look-alike quote is not read as the caps currency."""
    cls = answering(lambda listed: replace(listed, quote=quote))
    svc = cross(tmp_path, store, clock, cls)
    await ready(svc, max_order_value="1000", caps_currency="USDT")
    with pytest.raises(ConstraintViolation):
        await svc.submit("fake:main", BUY, dry_run=False)
    assert await writes(svc) == 0


@pytest.mark.parametrize(
    "answer",
    [
        lambda listed: None,
        lambda listed: {"symbol": listed.symbol, "quote": listed.quote},
        lambda listed: "USDT",
        lambda listed: replace(listed, symbol="ETHUSDT"),
        lambda listed: replace(listed, symbol="btcusdt"),
        lambda listed: ETHBTC,
    ],
    ids=["none", "dict", "text", "other-symbol", "other-case", "other-instrument"],
)
@sync
async def test_an_instrument_answer_that_is_not_the_symbols_instrument_sends_nothing(
    tmp_path: Path, store: MemoryStore, clock: Clock, answer: Callable[[Instrument], Any]
) -> None:
    svc = cross(tmp_path, store, clock, answering(answer))
    await ready(svc, max_order_value="1000", caps_currency="USDT")
    for dry_run in (True, False):
        with pytest.raises(ConnectorConfigError) as caught:
            await svc.submit("fake:main", BUY, dry_run=dry_run)
        assert caught.value.details["field"] == "instrument"
    assert await writes(svc) == 0
    assert [row["sent"] for row in audit_rows(svc)] == [False, False]


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (lambda: ConnectorConfigError("unknown symbol", field="symbol"), "CONNECTOR_CONFIG"),
        (lambda: VenueUnavailable("down"), "VENUE_UNAVAILABLE"),
        (lambda: RateLimited("slow down", retry_after=1.0), "CONNECTOR_RATE_LIMITED"),
        (lambda: RuntimeError("boom"), "VENUE_UNAVAILABLE"),
    ],
    ids=["unknown-symbol", "unavailable", "rate-limited", "library-error"],
)
@sync
async def test_an_instrument_read_error_keeps_its_code_and_sends_nothing(
    tmp_path: Path,
    store: MemoryStore,
    clock: Clock,
    error: Callable[[], BaseException],
    code: str,
) -> None:
    svc = cross(tmp_path, store, clock, raising(error))
    await ready(svc, max_order_value="1000", caps_currency="USDT")
    with pytest.raises(service_module.ConnectorError) as caught:
        await svc.submit("fake:main", BUY, dry_run=False)
    assert caught.value.code == code
    assert await writes(svc) == 0
    row = refused_row(svc)
    assert row["error"]["code"] == code


@sync
async def test_an_unknown_symbol_is_refused_with_nothing_sent(svc: ConnectorService) -> None:
    await ready(svc, max_order_value="1000")
    order = {**BUY, "symbol": "NOPEUSDT"}
    with pytest.raises(ConnectorConfigError) as caught:
        await svc.submit("fake:main", order, dry_run=False)
    assert caught.value.details["field"] == "symbol"
    assert await writes(svc) == 0


@sync
async def test_a_connector_without_an_override_uses_the_base_default(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    svc = cross(tmp_path, store, clock, BaseDefault)
    await ready(svc, max_order_value="1000", caps_currency="USDT")
    result = await svc.submit("fake:main", BUY, dry_run=False)
    assert result["ack"]["status"] == "FILLED"
    assert venue(svc).list_reads == 1
    with pytest.raises(ConstraintViolation):
        await svc.submit("fake:main", {**ETHBTC_BUY, "client_order_id": "x2"}, dry_run=False)
    assert await writes(svc) == 1


@pytest.mark.parametrize("change", ["other", "removed", "lower-case-file"])
@sync
async def test_a_caps_currency_changed_between_the_check_and_the_send_is_refused(
    tmp_path: Path, store: MemoryStore, clock: Clock, change: str
) -> None:
    svc = cross(tmp_path, store, clock, TouchGated)
    await ready(svc, max_order_value="1000", caps_currency="USDT")

    def edit() -> None:
        document = store.load("fake", "main")
        assert document is not None
        if change == "other":
            svc.enable_live("fake:main", max_order_value="1000", caps_currency="USDC")
        elif change == "removed":
            store.save(replace(document, caps_currency=None))
        else:
            raw = json.loads(store._items[("fake", "main")])
            raw["caps_currency"] = "usdt"
            store._items[("fake", "main")] = json.dumps(raw).encode()

    venue(svc).during = edit
    expected = {
        "other": ConstraintViolation,
        "removed": ConnectorConfigError,
        "lower-case-file": ConnectorConfigError,
    }[change]
    with pytest.raises(expected) as caught:
        await svc.submit("fake:main", BUY, dry_run=False)
    assert caught.value.details.get("guard", caught.value.details.get("field")) == "caps_currency"
    assert await writes(svc) == 0
    assert refused_row(svc)["sent"] is False


@sync
async def test_a_caps_currency_changed_by_another_process_before_the_send_is_refused(
    tmp_path: Path, clock: Clock
) -> None:
    key = base64.b64encode(bytes(range(32))).decode()
    root = tmp_path / "connectors"
    store = FileStore(root, env={KEY_ENV: key})
    svc = cross(tmp_path, store, clock, TouchGated)
    await ready(svc, max_order_value="1000", caps_currency="USDT")
    script = (
        "import sys\n"
        "from dataclasses import replace\n"
        "from pathlib import Path\n"
        "from vector_trading.connectors.credentials import FileStore, KEY_ENV\n"
        "store = FileStore(Path(sys.argv[1]), env={KEY_ENV: sys.argv[2]})\n"
        "document = store.load('fake', 'main')\n"
        "store.save(replace(document, caps_currency='USDC'))\n"
    )

    def other_process() -> None:
        subprocess.run([sys.executable, "-c", script, str(root), key], check=True)

    venue(svc).during = other_process
    with pytest.raises(ConstraintViolation) as caught:
        await svc.submit("fake:main", BUY, dry_run=False)
    assert caught.value.details["guard"] == "caps_currency"
    assert caught.value.problems[0]["message"] == (
        "BTCUSDT is quoted in USDT, not in the caps currency USDC; nothing is converted"
    )
    assert await writes(svc) == 0
    assert refused_row(svc)["risk"]["checks"][-1] == {
        "name": "caps_currency",
        "ok": False,
        "detail": "caps_currency changed to USDC before the send",
    }


@sync
async def test_a_repeated_id_is_answered_from_the_audit_only_while_the_currency_holds(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    svc = cross(tmp_path, store, clock)
    await ready(svc, max_order_value="1000", max_notional_per_day="1000", caps_currency="USDT")
    first = await svc.submit("fake:main", BUY, dry_run=False)
    again = await svc.submit("fake:main", BUY, dry_run=False)
    assert again["ack"] == {**first["ack"], "duplicate": True}
    assert await writes(svc) == 1
    svc.enable_live("fake:main", max_order_value="1000", caps_currency="USDC")
    with pytest.raises(ConstraintViolation):
        await svc.submit("fake:main", BUY, dry_run=False)
    assert await writes(svc) == 1


@sync
async def test_an_existing_version_1_account_sends_nothing_real_until_enabled_with_a_currency(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    svc = cross(tmp_path, store, clock)
    await ready(svc, max_order_value="1000", caps_currency=None)
    raw = json.loads(store._items[("fake", "main")])
    raw["version"] = 1
    del raw["caps_currency"]
    store._items[("fake", "main")] = json.dumps(raw).encode()
    assert svc.get_account("fake:main")["caps_currency"] is None
    checks = {item["name"]: item for item in await svc.doctor("fake:main")}
    assert checks["live_guard"]["ok"] is False
    assert "--caps-currency C" in checks["live_guard"]["fix"]
    with pytest.raises(ConnectorConfigError) as caught:
        await svc.submit("fake:main", BUY, dry_run=False)
    assert caught.value.details["field"] == "caps_currency"
    with pytest.raises(ConnectorConfigError) as caught:
        svc.enable_live("fake:main", max_order_value="1000")
    assert caught.value.details["field"] == "caps_currency"
    assert svc.get_account("fake:main")["caps_currency"] is None
    svc.enable_live("fake:main", max_order_value="1000", caps_currency="USDT")
    assert json.loads(store._items[("fake", "main")])["version"] == 2
    result = await svc.submit("fake:main", BUY, dry_run=False)
    assert result["ack"]["status"] == "FILLED"
    assert await writes(svc) == 1


@pytest.mark.parametrize(
    "currency", [None, "", "usd\u0422", "U S", "USDT\n", "\uff35\uff33\uff24\uff34"]
)
def test_enable_needs_a_valid_caps_currency_every_time_and_keeps_none_silently(
    svc: ConnectorService, store: MemoryStore, currency: str | None
) -> None:
    svc.add_account("fake:main", environment="live", caps_currency="USDT")
    svc.enable_live("fake:main", max_order_value="500", caps_currency="USDT")
    svc.disable("fake:main")
    before = store.load("fake", "main")
    with pytest.raises(ConnectorConfigError) as caught:
        svc.enable_live("fake:main", max_order_value="900", caps_currency=currency)
    assert caught.value.details["field"] == "caps_currency"
    assert store.load("fake", "main") == before


@pytest.mark.parametrize("currency", ["", "usd\u0422", "U S", "1", "TOOLONGCODE1"])
def test_add_refuses_a_bad_caps_currency_and_writes_nothing(
    svc: ConnectorService, store: MemoryStore, currency: str
) -> None:
    with pytest.raises(ConnectorConfigError) as caught:
        svc.add_account("fake:main", environment="sandbox", caps_currency=currency)
    assert caught.value.details["field"] == "caps_currency"
    assert store.list() == []


def test_disable_keeps_the_caps_currency_and_the_view_shows_it(svc: ConnectorService) -> None:
    svc.add_account("fake:main", environment="live")
    assert svc.get_account("fake:main")["caps_currency"] is None
    view = svc.enable_live("fake:main", max_order_value="500", caps_currency="usdt")
    assert view["caps_currency"] == "USDT"
    assert svc.disable("fake:main")["caps_currency"] == "USDT"
    assert [item["caps_currency"] for item in svc.accounts()] == ["USDT"]


@sync
async def test_doctor_names_the_caps_currency(svc: ConnectorService) -> None:
    await ready(svc, max_order_value="1000")
    checks = {item["name"]: item for item in await svc.doctor("fake:main")}
    assert checks["live_guard"] == {
        "name": "live_guard",
        "ok": True,
        "detail": "real submits allowed up to 1000 USDT per order",
        "fix": "",
    }


@sync
async def test_a_cancel_needs_no_caps_currency(svc: ConnectorService, store: MemoryStore) -> None:
    await ready(svc, max_order_value="100000")
    limit = {**BUY, "type": "LIMIT", "limit_price": "20000"}
    await svc.submit("fake:main", limit, dry_run=False)
    document = store.load("fake", "main")
    assert document is not None
    store.save(replace(document, caps_currency=None))
    assert (await svc.cancel("fake:main", "c1"))["canceled"] is True


# ---------------------------------------------------------------------- one id, one environment


def test_add_takes_the_connectors_environment_and_env_must_equal_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    serve(monkeypatch, CLASSES["binance-sandbox"])
    service = ConnectorService(tmp_path, store=MemoryStore())
    assert service.add_account("binance-sandbox:main")["environment"] == "SANDBOX"
    assert service.add_account("fake:main")["environment"] == "SANDBOX"
    for target, environment, use in (
        ("binance-sandbox:other", "live", "'binance'"),
        ("binance:other", "sandbox", "'binance-sandbox'"),
        ("binance:other", "live", "vector-trading-connectors"),
        ("binance:other", None, "vector-trading-connectors"),
    ):
        with pytest.raises(ConnectorEnvironmentUnavailable) as caught:
            service.add_account(target, environment=environment, fields=CREDS)
        assert use in str(caught.value), (target, environment)
    assert [item["key"] for item in service.accounts()] == ["binance-sandbox:main", "fake:main"]


# ---------------------------------------------------------------------- accounts before the split

SPLIT_ORDER = {
    "client_order_id": "before-the-split-1",
    "symbol": "BTCUSDT",
    "side": "BUY",
    "type": "LIMIT",
    "qty": "0.001",
    "limit_price": "20000",
    "tif": "GTC",
}


def _files(root: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in sorted(root.iterdir()) if path.is_file()}


def _old_binance_account(home: Path, store: MemoryStore | FileStore, at: datetime) -> None:
    """What the release before the split left: the document, the journal line, the audit row."""
    store.save(
        AccountDocument(
            connector="binance",
            account="main",
            environment=Environment.SANDBOX,
            created_at=at,
            updated_at=at,
            authenticated_at=at,
            fields=CREDENTIALS,
            max_order_value=Decimal("1000"),
            caps_currency="USDT",
        )
    )
    root = home / "connectors"
    root.mkdir(mode=0o700, exist_ok=True)
    stamp = at.strftime("%Y-%m-%dT%H:%M:%S.000Z")
    request = {**SPLIT_ORDER, "reduce_only": False, "note": ""}
    line = {
        "v": 1,
        "client_order_id": SPLIT_ORDER["client_order_id"],
        "at": stamp,
        "order_value": "20.000",
        "request": request,
    }
    (root / "binance-main.sends.jsonl").write_text(json.dumps(line) + "\n", encoding="utf-8")
    row = {
        "at": stamp,
        "action": "submit",
        "account": "binance:main",
        "environment": "SANDBOX",
        "dry_run": False,
        "client_order_id": SPLIT_ORDER["client_order_id"],
        "request": request,
        "risk": {"ok": True, "order_value": "20.000", "checks": []},
        "sent": True,
        "latency_ms": 1,
        "result": {
            "client_order_id": SPLIT_ORDER["client_order_id"],
            "venue_order_id": "9001",
            "status": "NEW",
            "submitted_at": stamp,
            "duplicate": False,
        },
    }
    (root / "binance-main.orders.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")


@sync
async def test_an_account_made_before_the_split_never_sends_an_id_twice(tmp_path: Path) -> None:
    """The replay across the split: the same files, ``duplicate: true`` and no order call."""
    mock = Exchange(Clock())
    _old_binance_account(tmp_path, FileStore(tmp_path / "connectors"), T0)
    before = _files(tmp_path / "connectors")
    service = ConnectorService(
        tmp_path,
        clock=mock.clock,
        connectors={"binance-sandbox": on_mock("binance-sandbox", mock.handler)},
        order_proof=lambda connector_id, cls: None,
    )
    try:
        result = await service.submit("binance:main", SPLIT_ORDER, dry_run=False)
    finally:
        await service.aclose()

    assert result["ack"]["duplicate"] is True
    assert result["ack"]["venue_order_id"] == "9001"
    assert [item for item in mock.requests if item.method != "GET"] == []
    assert set(mock.hosts) == {"testnet.binance.vision"}
    after = _files(tmp_path / "connectors")
    assert after["binance-main.sends.jsonl"] == before["binance-main.sends.jsonl"]
    assert after["binance-main.orders.jsonl"].startswith(before["binance-main.orders.jsonl"])
    assert not [name for name in after if name.startswith("binance-sandbox")]
    assert {name for name in after if not name.endswith(".lock")} >= set(before)


@sync
async def test_the_halt_file_of_an_old_account_still_halts_it(tmp_path: Path) -> None:
    mock = Exchange(Clock())
    store = MemoryStore()
    _old_binance_account(tmp_path, store, T0)
    service = ConnectorService(
        tmp_path,
        store=store,
        clock=mock.clock,
        connectors={"binance-sandbox": on_mock("binance-sandbox", mock.handler)},
        order_proof=lambda connector_id, cls: None,
    )
    (tmp_path / "connectors" / "binance-main.halt").touch()
    with pytest.raises(AccountHalted):
        await service.submit("binance:main", SPLIT_ORDER, dry_run=False)
    assert mock.requests == []


def test_the_alias_serves_the_old_document_and_no_new_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    serve(monkeypatch, CLASSES["binance-sandbox"])
    store = MemoryStore()
    _old_binance_account(tmp_path, store, T0)
    service = ConnectorService(tmp_path, store=store)
    assert service.get_account("binance:main")["environment"] == "SANDBOX"
    assert [item["key"] for item in service.accounts()] == ["binance:main"]
    for environment in ("sandbox", None):
        with pytest.raises(ConnectorEnvironmentUnavailable):
            service.add_account("binance:second", environment=environment)
    assert store.load("binance", "second") is None


# ---------------------------------------------------------------------- a live name's records


class BinanceLiveFake(FakeConnector):
    """A stand-in for the package's live class: in memory, ``LIVE`` only, under the venue id."""

    id = "binance"
    capabilities: ClassVar[Capabilities] = replace(
        FakeConnector.capabilities, environments=(Environment.LIVE,)
    )


def _refused_live(service: ConnectorService, target: str, root: Path) -> None:
    before = _files(root)
    with pytest.raises(ConnectorConfigError) as caught:
        service.add_account(target, environment="live")
    assert caught.value.details["field"] == "account"
    assert "Pick another account name" in str(caught.value)
    assert _files(root) == before
    assert target not in [item["key"] for item in service.accounts()]


@sync
async def test_live_is_refused_over_an_old_sandbox_accounts_records(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    _old_binance_account(tmp_path, store, T0)
    service = make(
        tmp_path,
        store,
        clock,
        classes={"binance-sandbox": CLASSES["binance-sandbox"], "binance": BinanceLiveFake},
    )
    await service.remove_account("binance:main")
    _refused_live(service, "binance:main", tmp_path / "connectors")
    assert service.add_account("binance:fresh", environment="live")["environment"] == "LIVE"


@sync
async def test_live_is_refused_over_a_removed_sandbox_accounts_send(
    svc: ConnectorService,
) -> None:
    await ready(svc, max_order_value="1000")
    await svc.submit("fake:main", BUY, dry_run=False)
    await svc.remove_account("fake:main")
    _refused_live(svc, "fake:main", svc.root)


@pytest.mark.parametrize(
    ("name", "content"),
    [
        (
            "fake-main.sends.jsonl",
            '{"v":1,"client_order_id":"c1","at":"2026-11-24T09:00:00.000Z",'
            '"order_value":null,"request":null}\n',
        ),
        ("fake-main.sends.jsonl", "not a line\n"),
        ("fake-main.orders.jsonl", "not a line\n"),
        (
            "fake-main.orders.jsonl",
            '{"at":"2026-11-24T09:00:00.000Z","action":"submit","client_order_id":"c1",'
            '"sent":false,"dry_run":true}\n',
        ),
        (
            "fake-main.fills.jsonl",
            '{"v":1,"fill_id":"f1","client_order_id":"c1","symbol":"BTCUSDT","side":"BUY",'
            '"qty":"0.01","price":"20000","fee":"0","fee_currency":"USDT",'
            '"at":"2026-11-24T09:00:00.000Z","read_at":"2026-11-24T09:00:00.000Z"}\n',
        ),
        ("fake-main.fills.jsonl", '{"v":1,"fill_id":"f1"'),
        (
            "fake-main.fills.state.json",
            '{"v":1,"cursor":null,"anchor":null,"since":null,'
            '"read_through":"2026-11-24T09:00:00.000Z","bytes":0,'
            '"sha256":"e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",'
            '"excused":[]}\n',
        ),
    ],
)
def test_live_is_refused_over_records_whose_environment_cannot_be_told(
    svc: ConnectorService, name: str, content: str
) -> None:
    svc.root.mkdir(mode=0o700, parents=True, exist_ok=True)
    (svc.root / name).write_text(content, encoding="utf-8")
    _refused_live(svc, "fake:main", svc.root)


@sync
async def test_a_live_account_is_added_again_over_its_own_records(
    svc: ConnectorService,
) -> None:
    async def live() -> None:
        svc.add_account("fake:main", environment="live", fields=CREDS)
        svc.enable_live("fake:main", max_order_value="1000", caps_currency="USDT")
        await svc.auth("fake:main")

    await live()
    await svc.submit("fake:main", BUY)
    first = await svc.submit("fake:main", BUY, dry_run=False)
    await svc.fills("fake:main")
    fills, unreadable = svc.fill_journal("fake:main").read()
    assert [item["client_order_id"] for item in fills] == ["c1"] and unreadable == 0
    assert svc.fill_journal("fake:main").state_path.exists()
    await svc.remove_account("fake:main")
    await live()
    again = await svc.submit("fake:main", BUY, dry_run=False)
    assert again["ack"] == {**first["ack"], "duplicate": True}
    assert await writes(svc) == 0


class BybitLiveFake(BinanceLiveFake):
    """The package's live ``bybit`` class, in memory."""

    id = "bybit"


def _tree(root: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


@sync
async def test_live_is_refused_over_an_old_sandbox_accounts_fill_journal(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    """An old ``bybit:main`` that left only fills: no audit row and no send."""
    store.save(
        AccountDocument(
            connector="bybit",
            account="main",
            environment=Environment.SANDBOX,
            created_at=T0,
            updated_at=T0,
        )
    )
    service = make(
        tmp_path,
        store,
        clock,
        classes={"bybit-sandbox": CLASSES["bybit-sandbox"], "bybit": BybitLiveFake},
    )
    journal = service.fill_journal("bybit:main")
    fill = Fill(
        fill_id="e1",
        client_order_id="1321003749386327552",
        symbol="BTCUSDT",
        side=Side.BUY,
        qty=Decimal("0.005"),
        price=Decimal("20000"),
        fee=Decimal("0.000005"),
        fee_currency="BTC",
        at=T0,
    )
    after = "bybit1:1795510800000:e1"
    journal.record_locked(None, FillsPage(fills=(fill,), cursor=after), T0)
    journal.record_locked(after, FillsPage(fills=(), cursor=after), T0)
    assert journal.state().read_through == T0
    await service.remove_account("bybit:main")
    before = _tree(service.root)
    assert set(before) == {
        "bybit-main.fills.jsonl",
        "bybit-main.fills.state.json",
        "locks/bybit-main.lock",
    }

    _refused_live(service, "bybit:main", service.root)

    assert _tree(service.root) == before
    assert service.add_account("bybit:fresh", environment="live")["environment"] == "LIVE"


def test_live_is_refused_over_a_fill_journal_that_cannot_be_opened(
    svc: ConnectorService, tmp_path: Path
) -> None:
    svc.root.mkdir(mode=0o700, parents=True, exist_ok=True)
    elsewhere = tmp_path / "elsewhere.jsonl"
    elsewhere.write_text("", encoding="utf-8")
    (svc.root / "fake-main.fills.jsonl").symlink_to(elsewhere)
    _refused_live(svc, "fake:main", svc.root)


def _renaming_fills(venue_name: Callable[[str, str], str]) -> type[Connector]:
    """A venue whose fills carry its own form of the id, as a read by another process does."""

    class Renamed(FakeConnector):
        async def fills_since(self, cursor: str | None) -> FillsPage:
            page = await super().fills_since(cursor)
            fills = tuple(
                replace(item, client_order_id=venue_name(item.client_order_id, item.fill_id))
                for item in page.fills
            )
            return replace(page, fills=fills)

    return Renamed


@pytest.mark.parametrize(
    ("order_id", "venue_name"),
    [
        pytest.param(
            "okx-main-1796774400-BTC-USDT-1-of-6",
            lambda core_id, _: CLASSES["okx-sandbox"].sent_as(core_id),
            id="okx",
        ),
        pytest.param(
            "binance-mainaccount-1796774400-BTCUSDT-1",
            lambda core_id, _: CLASSES["binance-demo"].sent_as(core_id),
            id="binance-over-36",
        ),
        pytest.param(
            "dnse-main-1796774400-ACB-1",
            lambda _, fill_id: f"dnse-{fill_id}",
            id="dnse",
        ),
    ],
)
@sync
async def test_a_live_account_whose_fills_do_not_name_its_orders_needs_a_new_name(
    tmp_path: Path,
    store: MemoryStore,
    clock: Clock,
    order_id: str,
    venue_name: Callable[[str, str], str],
) -> None:
    """Spec 34, 12.4: such a journal cannot be told from another account's, so it refuses."""
    service = make(tmp_path, store, clock, classes={"fake": _renaming_fills(venue_name)})
    service.add_account("fake:main", environment="live", fields=CREDS)
    service.enable_live("fake:main", max_order_value="1000", caps_currency="USDT")
    await service.auth("fake:main")
    await service.submit("fake:main", {**BUY, "client_order_id": order_id}, dry_run=False)
    page = await service.fills("fake:main")
    assert [item["client_order_id"] for item in page["fills"]] != [order_id]
    assert len(page["fills"]) == 1
    await service.remove_account("fake:main")
    _refused_live(service, "fake:main", service.root)


# ---------------------------------------------------------------------- on_alert (Spec 30 14.5)


def test_halt_calls_on_alert_after_the_file_and_not_for_a_second_halt(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    seen: list[tuple[AccountAlert, bool]] = []
    path = tmp_path / "connectors" / "fake-main.halt"
    svc = make(tmp_path, store, clock, on_alert=lambda alert: seen.append((alert, path.is_file())))
    svc.add_account("fake:main", environment="live")
    svc.halt("fake:main", "from the phone")
    svc.halt("fake:main", "again")
    ((alert, file_was_there),) = seen
    assert file_was_there is True
    assert (alert.kind, alert.account, alert.environment) == (
        "live_halted",
        "fake:main",
        Environment.LIVE,
    )
    assert alert.reason == "from the phone"
    # The halt file keeps its meaning: the last call's text, as before.
    assert json.loads(path.read_text())["reason"] == "again"


def test_a_failing_on_alert_leaves_the_halt_done(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    def boom(alert: AccountAlert) -> None:
        raise OSError("disk full")

    svc = make(tmp_path, store, clock, on_alert=boom)
    svc.add_account("fake:main", environment="sandbox")
    assert svc.halt("fake:main") == {"key": "fake:main", "halted": True, "reason": ""}
    assert svc.halted("fake:main") is True


def test_halting_an_unknown_account_calls_on_alert_never(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    seen: list[AccountAlert] = []
    svc = make(tmp_path, store, clock, on_alert=seen.append)
    with pytest.raises(ConnectorConfigError):
        svc.halt("fake:nope")
    assert seen == []


@sync
async def test_a_call_that_needs_a_sign_in_calls_on_alert_with_the_last_sign_in(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    seen: list[AccountAlert] = []
    svc = make(tmp_path, store, clock, on_alert=seen.append)
    svc.add_account("fake-otp:desk", environment="live", fields=CREDS)
    with pytest.raises(AuthRequired):
        await svc.account_snapshot("fake-otp:desk")
    (alert,) = seen
    assert (alert.kind, alert.account, alert.cause) == (
        "needs_sign_in",
        "fake-otp:desk",
        "required",
    )
    assert alert.signed_in_at is None
    assert alert.environment is Environment.LIVE


@sync
async def test_the_guard_and_the_audit_are_the_same_with_and_without_on_alert(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    """The callable adds an alert and moves no check: a halted submit is refused as before."""
    seen: list[AccountAlert] = []
    svc = make(tmp_path, store, clock, on_alert=seen.append)
    await ready(svc, max_order_value="1000")
    svc.halt("fake:main", reason="manual")
    with pytest.raises(AccountHalted) as caught:
        await svc.submit("fake:main", BUY, dry_run=False)
    assert caught.value.details == {"reason": "halt", "guard": "halt"}
    assert await writes(svc) == 0
    (row,) = audit_rows(svc)
    assert row["sent"] is False and row["error"]["code"] == "CONNECTOR_HALTED"
    assert [alert.kind for alert in seen] == ["live_halted"]


# ---------------------------------------------------------------------- the document lock


def locked_service(home: Path, store: MemoryStore, clock: Clock, wait: float) -> ConnectorService:
    """A service on the real monotonic clock, so a wait for the account lock runs out."""
    return ConnectorService(
        home,
        store=store,
        clock=clock,
        connectors={"fake": FakeConnector, "fake-otp": FakeOtpConnector},
        lock_wait=wait,
    )


def account_lock(home: Path) -> FileLock:
    return FileLock(home / "connectors" / "locks" / "fake-main.lock")


def wait_until(condition: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 5.0
    while not condition():
        assert time.monotonic() < deadline, "the condition never held"
        time.sleep(0.01)


@sync
async def test_a_held_lock_past_lock_wait_refuses_every_document_change_and_changes_nothing(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    svc = locked_service(tmp_path, store, clock, wait=0.2)
    svc.add_account("fake:main", environment="sandbox", fields=CREDS)
    before = store.load("fake", "main")
    clock.advance(hours=1)
    holder = account_lock(tmp_path)
    assert holder.try_acquire()
    caught: list[RateLimited] = []
    try:
        for change in (
            lambda: svc.enable_live("fake:main", max_order_value="500", caps_currency="USDT"),
            lambda: svc.disable("fake:main"),
        ):
            with pytest.raises(RateLimited) as refused:
                change()
            caught.append(refused.value)
        with pytest.raises(RateLimited) as refused:
            await svc.auth("fake:main")
        caught.append(refused.value)
    finally:
        holder.release()
        await svc.aclose()
    for error in caught:
        assert error.code == "CONNECTOR_RATE_LIMITED"
        assert error.details == {"retry_after": 1}
        assert str(error) == "another call is using account 'fake:main'. Retry in a second."
    assert store.load("fake", "main") == before
    assert not (tmp_path / "connectors" / "fake-main.events.jsonl").exists()


def test_halt_writes_its_file_at_once_and_its_stamp_waits_for_the_lock(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    svc = locked_service(tmp_path, store, clock, wait=10.0)
    svc.add_account("fake:main", environment="live")
    clock.advance(hours=1)
    holder = account_lock(tmp_path)
    assert holder.try_acquire()
    done: list[dict[str, Any]] = []
    halting = threading.Thread(target=lambda: done.append(svc.halt("fake:main", "now")))
    halting.start()
    try:
        wait_until(svc.halt_path(service_module.AccountRef("fake", "main")).is_file)
        time.sleep(0.2)
        assert halting.is_alive() and not done
        stamped = store.load("fake", "main")
        assert stamped is not None and stamped.updated_at == T0
    finally:
        holder.release()
        halting.join(10.0)
    assert done == [{"key": "fake:main", "halted": True, "reason": "now"}]
    stamped = store.load("fake", "main")
    assert stamped is not None and stamped.updated_at == T0 + timedelta(hours=1)


def test_a_halt_whose_stamp_waits_past_lock_wait_stands_and_is_logged(
    tmp_path: Path, store: MemoryStore, clock: Clock, caplog: pytest.LogCaptureFixture
) -> None:
    svc = locked_service(tmp_path, store, clock, wait=0.2)
    svc.add_account("fake:main", environment="live")
    clock.advance(hours=1)
    holder = account_lock(tmp_path)
    assert holder.try_acquire()
    try:
        with caplog.at_level("WARNING", logger=service_module.__name__):
            assert svc.halt("fake:main", "now")["halted"] is True
    finally:
        holder.release()
    assert svc.halted("fake:main")
    stamped = store.load("fake", "main")
    assert stamped is not None and stamped.updated_at == T0
    assert "the halt time of fake:main was not saved: RateLimited" in caplog.text


def test_enable_applies_its_change_to_the_document_read_under_the_lock(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    svc = locked_service(tmp_path, store, clock, wait=10.0)
    svc.add_account("fake:main", environment="sandbox", fields=CREDS)
    holder = account_lock(tmp_path)
    assert holder.try_acquire()
    enabling = threading.Thread(
        target=lambda: svc.enable_live("fake:main", max_order_value="500", caps_currency="USDT")
    )
    enabling.start()
    try:
        time.sleep(0.2)
        # Another process signs in while it holds the lock.
        current = store.load("fake", "main")
        assert current is not None
        store.save(replace(current, authenticated_at=T0, session={"method": "credentials"}))
    finally:
        holder.release()
        enabling.join(10.0)
    document = store.load("fake", "main")
    assert document is not None
    assert (document.live_enabled, document.max_order_value) == (True, Decimal("500"))
    assert (document.authenticated_at, document.session) == (T0, {"method": "credentials"})


class HeldVenue(FakeConnector):
    """A venue whose order waits until the test lets it go."""

    gate: ClassVar[asyncio.Event]
    sending: ClassVar[asyncio.Event]

    async def submit(self, order: OrderRequest) -> OrderAck:
        self.sending.set()
        await self.gate.wait()
        return await super().submit(order)


@sync
async def test_a_document_change_on_the_loop_of_a_submit_holding_the_account_is_refused_at_once(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    venue = type("Held", (HeldVenue,), {"gate": asyncio.Event(), "sending": asyncio.Event()})
    svc = ConnectorService(
        tmp_path,
        store=store,
        clock=clock,
        connectors={"fake": venue},
        order_proof=lambda connector_id, cls: None,
        lock_wait=10.0,
    )
    await ready(svc, max_order_value="1000")
    before = store.load("fake", "main")
    sending = asyncio.create_task(svc.submit("fake:main", BUY, dry_run=False))
    await asyncio.wait_for(venue.sending.wait(), 5.0)
    started = time.monotonic()
    with pytest.raises(RateLimited):
        svc.disable("fake:main")
    assert time.monotonic() - started < 1.0
    venue.gate.set()
    result = await sending
    await svc.aclose()
    assert result["ack"]["duplicate"] is False
    assert store.load("fake", "main") == before


def test_a_monotonic_clock_that_does_not_move_still_ends_the_wait(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    svc = make(tmp_path, store, clock, lock_wait=0.2)
    svc.add_account("fake:main", environment="sandbox")
    holder = account_lock(tmp_path)
    assert holder.try_acquire()
    started = time.monotonic()
    try:
        with pytest.raises(RateLimited):
            svc.disable("fake:main")
    finally:
        holder.release()
    assert time.monotonic() - started < 2.0


# -- the connector's own check before the journal line (Spec 33 section 5.6) --------------------------


class Desk(FakeConnector):
    """A venue without a reduce-only order. ``calls`` is what the core asked of it, in order."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.calls: list[tuple[str, str]] = []
        self.during: Callable[[], Any] = lambda: None

    def remember_orders(self, orders: Any) -> None:
        self.calls.append(("remember_orders", " ".join(orders)))

    def _takes(self, order: OrderRequest) -> None:
        if order.reduce_only:
            raise ConstraintViolation("no reduce_only here", field="reduce_only")

    async def submit(self, order: OrderRequest) -> OrderAck:
        self.calls.append(("submit", order.client_order_id))
        self._takes(order)
        return await super().submit(order)

    async def cancel(self, client_order_id: str) -> None:
        self.calls.append(("cancel", client_order_id))
        await super().cancel(client_order_id)


class CheckingDesk(Desk):
    """The same venue, and it says so before the order counts as sent."""

    async def check_order(self, order: OrderRequest) -> None:
        self.calls.append(("check_order", order.client_order_id))
        found = self.during()
        if asyncio.iscoroutine(found):
            await found
        self._takes(order)

    async def check_cancel(self, client_order_id: str) -> None:
        self.calls.append(("check_cancel", client_order_id))
        found = self.during()
        if asyncio.iscoroutine(found):
            await found
        if client_order_id not in [row.client_order_id for row in await self.open_orders()]:
            raise UnknownOrderState("no such open order", client_order_id=client_order_id)


LIMIT = {**BUY, "client_order_id": "l1", "type": "LIMIT", "limit_price": "20000"}
REDUCE = {**LIMIT, "client_order_id": "r-1", "reduce_only": True}


async def desk(
    tmp_path: Path, store: MemoryStore, clock: Clock, cls: type[Desk], **limits: Any
) -> tuple[ConnectorService, Any]:
    svc = make(tmp_path, store, clock, {"fake": cls})
    await ready(svc, **{"max_order_value": "1000", **limits})
    venue(svc).calls.clear()
    return svc, venue(svc)


def failed(result: dict[str, Any]) -> dict[str, str]:
    return {row["name"]: row["detail"] for row in result["risk"]["checks"] if not row["ok"]}


@sync
async def test_a_connector_without_the_methods_is_called_as_before(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    """The calls, the answers and the audit of today: what it refuses in ``submit`` is sent."""
    svc, asked = await desk(tmp_path, store, clock, Desk, max_orders_per_day=2)
    dry = await svc.submit("fake:main", REDUCE)
    assert (dry["would_submit"], failed(dry)) == (True, {})
    assert "venue_rules" not in [row["name"] for row in dry["risk"]["checks"]]
    assert asked.calls == []
    with pytest.raises(ConstraintViolation, match="no reduce_only here"):
        await svc.submit("fake:main", REDUCE, dry_run=False)
    with pytest.raises(UnknownOrderState):
        await svc.submit("fake:main", REDUCE, dry_run=False)
    sent = await svc.submit("fake:main", LIMIT, dry_run=False)
    assert "venue_rules" not in [row["name"] for row in sent["risk"]["checks"]]
    with pytest.raises(ConstraintViolation, match="max_orders_per_day"):  # both count
        await svc.submit("fake:main", {**LIMIT, "client_order_id": "l2"}, dry_run=False)
    await svc.cancel("fake:main", "l1")
    with pytest.raises(UnknownOrderState):
        await svc.cancel("fake:main", "l1")
    names = ("remember_orders", "l1")
    assert asked.calls == [
        ("submit", "r-1"),
        ("submit", "l1"),
        names,
        ("cancel", "l1"),
        names,
        ("cancel", "l1"),
    ]
    assert [(row["action"], row["client_order_id"], row["sent"]) for row in audit_rows(svc)] == [
        ("submit", "r-1", False),
        ("submit", "r-1", True),
        ("submit", "r-1", False),
        ("submit", "l1", True),
        ("submit", "l2", False),
        ("cancel", "l1", True),
        ("cancel", "l1", True),
    ]


@sync
async def test_an_order_that_the_check_refuses_is_not_sent_and_its_id_stays_free(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    svc, asked = await desk(tmp_path, store, clock, CheckingDesk, max_orders_per_day=1)
    for _ in range(2):
        with pytest.raises(ConstraintViolation, match="no reduce_only here"):
            await svc.submit("fake:main", REDUCE, dry_run=False)
    assert asked.calls == [("check_order", "r-1")] * 2
    assert [row["sent"] for row in audit_rows(svc)] == [False, False]
    assert not svc.send_journal("fake:main").path.exists()
    good = await svc.submit("fake:main", {**LIMIT, "client_order_id": "r-1"}, dry_run=False)
    assert {"name": "venue_rules", "ok": True} in [
        {"name": row["name"], "ok": row["ok"]} for row in good["risk"]["checks"]
    ]
    assert asked.calls[2:] == [("check_order", "r-1"), ("submit", "r-1")]
    assert audit_rows(svc)[-1]["sent"] is True


@sync
async def test_an_order_over_a_cap_is_not_checked(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    svc, asked = await desk(tmp_path, store, clock, CheckingDesk, max_order_value="100")
    with pytest.raises(ConstraintViolation):
        await svc.submit("fake:main", LIMIT, dry_run=False)
    assert asked.calls == []


@pytest.mark.parametrize("action", ["submit", "cancel"])
def test_a_halt_set_while_the_check_runs_stops_the_order(
    tmp_path: Path, store: MemoryStore, clock: Clock, action: str
) -> None:
    """A submit stops. A cancel does not: a halted account may take its orders back (C7)."""

    async def run() -> None:
        svc, asked = await desk(tmp_path, store, clock, CheckingDesk)
        if action == "cancel":
            await svc.submit("fake:main", LIMIT, dry_run=False)
        # As another process writes it: this one holds the lock of the account.
        asked.during = svc.halt_path(service_module.AccountRef.parse("fake:main")).touch
        if action == "cancel":
            await svc.cancel("fake:main", "l1")
            assert audit_rows(svc)[-1]["sent"] is True
            return
        with pytest.raises(AccountHalted):
            await svc.submit("fake:main", LIMIT, dry_run=False)
        assert asked.calls == [("check_order", "l1")]
        (row,) = audit_rows(svc)
        assert (row["sent"], row["error"]["code"]) == (False, "CONNECTOR_HALTED")
        assert not svc.send_journal("fake:main").path.exists()

    asyncio.run(run())


@sync
async def test_a_repeat_gets_the_first_answer_and_runs_no_check(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    svc, asked = await desk(tmp_path, store, clock, CheckingDesk)
    first = await svc.submit("fake:main", LIMIT, dry_run=False)
    asked.calls.clear()
    again = await svc.submit("fake:main", LIMIT, dry_run=False)
    assert again["ack"] == {**first["ack"], "duplicate": True}
    dry = await svc.submit("fake:main", LIMIT)
    assert dry["ack"] == again["ack"]
    assert (dry["would_submit"], list(failed(dry))) == (False, ["order_id"])
    other = await svc.submit("fake:main", {**LIMIT, "qty": "0.02"})
    assert (other["would_submit"], list(failed(other))) == (False, ["order_id"])
    assert failed(other)["order_id"].startswith("ORDER_DUPLICATE")
    assert "ack" not in other
    assert asked.calls == []
    assert await writes(svc) == 1


@sync
async def test_a_dry_run_says_what_the_check_refuses(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    svc, asked = await desk(tmp_path, store, clock, CheckingDesk)
    dry = await svc.submit("fake:main", REDUCE)
    assert (dry["would_submit"], failed(dry)) == (False, {"venue_rules": "no reduce_only here"})
    assert (await svc.submit("fake:main", LIMIT))["would_submit"] is True
    assert asked.calls == [("check_order", "r-1"), ("check_order", "l1")]

    def lost() -> None:
        raise VenueUnavailable("no answer")

    asked.during = lost
    with pytest.raises(VenueUnavailable):  # as the reads of a dry run
        await svc.submit("fake:main", LIMIT)
    assert [row["sent"] for row in audit_rows(svc)] == [False] * 3


@sync
async def test_the_check_of_a_cancel_runs_after_the_names_and_before_the_cancel(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    svc, asked = await desk(tmp_path, store, clock, CheckingDesk)
    await svc.submit("fake:main", LIMIT, dry_run=False)
    asked.calls.clear()
    await svc.cancel("fake:main", "l1")
    with pytest.raises(UnknownOrderState, match="no such open order"):
        await svc.cancel("fake:main", "l1")
    names = ("remember_orders", "l1")
    check = ("check_cancel", "l1")
    assert asked.calls == [names, check, ("cancel", "l1"), names, check]
    assert [row["sent"] for row in audit_rows(svc)] == [True, True, False]


@pytest.mark.parametrize("action", ["submit", "cancel"])
def test_an_interruption_of_the_check_says_that_nothing_was_sent(
    tmp_path: Path, store: MemoryStore, clock: Clock, action: str
) -> None:
    async def run() -> None:
        svc, asked = await desk(tmp_path, store, clock, CheckingDesk)
        if action == "cancel":
            await svc.submit("fake:main", LIMIT, dry_run=False)
        entered = asyncio.Event()

        async def stuck() -> None:
            entered.set()
            await asyncio.Event().wait()

        asked.during = stuck
        call = (
            svc.submit("fake:main", LIMIT, dry_run=False)
            if action == "submit"
            else svc.cancel("fake:main", "l1")
        )
        await _cancel_when(asyncio.create_task(call), entered.is_set)
        row = audit_rows(svc)[-1]
        assert (row["action"], row["sent"], row["error"]["code"]) == (
            action,
            False,
            "ORDER_UNKNOWN",
        )
        assert "before anything left. Nothing was sent." in row["error"]["message"]

    asyncio.run(run())


# -- the send time of each order, for a connector that asks (Spec 33 section 5.3) ----------------------


class ToldVenue(FakeConnector):
    """A venue that keeps no client id. ``told`` is what the core gives it, call by call."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.told: list[tuple[str, dict[str, Any]]] = []

    def remember_orders(self, orders: Any) -> None:
        self.told.append(("orders", dict(orders)))

    async def submit(self, order: OrderRequest) -> OrderAck:
        if order.client_order_id == "no":
            raise OrderRejected("no")
        if order.client_order_id == "lost":
            raise VenueUnavailable("no answer")
        return await super().submit(order)


class TimedVenue(ToldVenue):
    """The same venue, and it asks for the send times."""

    def remember_send_times(self, times: Any) -> None:
        self.told.append(("times", dict(times)))


class NamedVenue(ToldVenue):
    names_by_client_id = True


class NamedTimedVenue(TimedVenue):
    names_by_client_id = True


L1 = OrderRequest("l1", "BTCUSDT", Side.BUY, OrderType.LIMIT, Decimal("0.01"), Decimal("20000"))
L2 = replace(L1, client_order_id="l2")


async def told_by_each_call(
    home: Path, store: MemoryStore, clock: Clock, cls: type[ToldVenue]
) -> list[list[tuple[str, dict[str, Any]]]]:
    """What a new process tells the connector in ``open_orders``, ``fills`` and ``cancel``."""
    svc = make(home, store, clock, {"fake": cls})
    await svc.auth("fake:main")
    heard = []
    for call in (
        lambda: svc.open_orders("fake:main"),
        lambda: svc.fills("fake:main"),
        lambda: svc.cancel("fake:main", "l1"),
    ):
        venue(svc).told.clear()
        with contextlib.suppress(UnknownOrderState):  # the book of the fake is another process's
            await call()
        heard.append(list(venue(svc).told))
    return heard


async def two_orders(home: Path, store: MemoryStore, clock: Clock) -> dict[str, str]:
    """``l1`` acknowledged at 09:00:00 and ``l2`` at 09:01:00, and what gives no time: a dry run, a
    submit that is refused, one that the venue rejects and one without an answer. The venue's ids."""
    svc = make(home, store, clock, {"fake": ToldVenue})
    await ready(svc, max_order_value="1000")
    submit = functools.partial(svc.submit, "fake:main")
    first = await submit(LIMIT, dry_run=False)
    await submit({**LIMIT, "client_order_id": "dry"})
    with pytest.raises(ConstraintViolation):
        await submit({**LIMIT, "client_order_id": "refused", "qty": "1"}, dry_run=False)
    for name, error in (("no", OrderRejected), ("lost", VenueUnavailable)):
        with pytest.raises(error):
            await submit({**LIMIT, "client_order_id": name}, dry_run=False)
    clock.advance(minutes=1)
    second = await submit({**LIMIT, "client_order_id": "l2"}, dry_run=False)
    clock.advance(minutes=5)
    return {name: ack["ack"]["venue_order_id"] for name, ack in (("l1", first), ("l2", second))}


@sync
async def test_a_connector_that_asks_gets_the_send_times_right_before_the_orders(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    ids = await two_orders(tmp_path, store, clock)
    times = {"l1": T0, "l2": T0 + timedelta(minutes=1)}
    orders = {"l1": (ids["l1"], L1), "l2": (ids["l2"], L2)}
    heard = await told_by_each_call(tmp_path, store, clock, TimedVenue)
    assert heard == [[("times", times), ("orders", orders)]] * 3


@sync
async def test_a_connector_without_the_method_is_called_as_before(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    """The calls and their content are written out, so they hold on a core without the send times
    too. One with ``names_by_client_id`` gets no times, whether it has the method or not."""
    ids = await two_orders(tmp_path, store, clock)
    orders = {"l1": (ids["l1"], L1), "l2": (ids["l2"], L2)}
    heard = await told_by_each_call(tmp_path, store, clock, ToldVenue)
    assert heard == [[("orders", orders)]] * 3
    without = {name: ("", replace(L1, client_order_id=name)) for name in ("no", "lost")}
    for cls in (NamedVenue, NamedTimedVenue):
        heard = await told_by_each_call(tmp_path, store, clock, cls)
        assert heard == [[("orders", {**orders, **without})]] * 3


@sync
async def test_a_row_that_is_no_acknowledged_order_of_this_environment_gives_no_time(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    """The rows of ``two_orders`` and one of ``LIVE``. An unreadable time leaves its order there."""
    ids = await two_orders(tmp_path, store, clock)
    path = make(tmp_path, store, clock).audit("fake:main").path
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    other = json.loads(json.dumps(rows[0]).replace('"l1"', '"live"'))
    other |= {"environment": "LIVE"}
    other["result"]["venue_order_id"] = "live-1"
    rows[-1]["result"]["submitted_at"] = "2026-11-24T09:01:00"  # no zone
    path.write_text("".join(json.dumps(row) + "\n" for row in (*rows, other)))
    orders = {"l1": (ids["l1"], L1), "l2": (ids["l2"], L2)}
    heard = await told_by_each_call(tmp_path, store, clock, TimedVenue)
    assert heard == [[("times", {"l1": T0}), ("orders", orders)]] * 3


@pytest.mark.parametrize("last", ["2026-11-24T10:30:00Z", None])
@sync
async def test_an_id_that_an_older_release_sent_twice_has_the_time_of_its_last_row(
    tmp_path: Path, store: MemoryStore, clock: Clock, last: str | None
) -> None:
    """Its order is that of the last row too; an earlier time would be a guess."""
    ids = await two_orders(tmp_path, store, clock)
    path = make(tmp_path, store, clock).audit("fake:main").path
    again = json.loads(path.read_text().splitlines()[0])
    again["result"] |= {"venue_order_id": "again-1", "submitted_at": last}
    with path.open("a") as file:
        file.write(json.dumps(again) + "\n")
    times = {"l2": T0 + timedelta(minutes=1)}
    times |= {} if last is None else {"l1": T0 + timedelta(minutes=90)}
    orders = {"l1": ("again-1", L1), "l2": (ids["l2"], L2)}
    heard = await told_by_each_call(tmp_path, store, clock, TimedVenue)
    assert heard == [[("times", times), ("orders", orders)]] * 3


def settled_as(home: Path, *lines: tuple[str, str, str | None]) -> Path:
    """The session journal of ``fake:main`` with such ``settled`` lines."""
    path = Journal(home, service_module.AccountRef.parse("fake:main")).path
    path.write_text(
        "".join(
            json.dumps(
                {
                    "v": 1,
                    "seq": number,
                    "at": "2026-11-24T09:05:00Z",
                    "session": "s-1",
                    "event": "settled",
                    "client_order_id": order_id,
                    "result": result,
                    "venue_order_id": venue_id,
                }
            )
            + "\n"
            for number, (order_id, result, venue_id) in enumerate(lines, start=1)
        )
    )
    return path


@sync
async def test_an_order_settled_as_at_the_venue_is_told_with_the_time_of_its_journal_line(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    ids = await two_orders(tmp_path, store, clock)
    times = {"l1": T0, "l2": T0 + timedelta(minutes=1)}
    orders = {"l1": (ids["l1"], L1), "l2": (ids["l2"], L2)}
    lost = replace(L1, client_order_id="lost")
    # A venue id of an acknowledgement, a result that is not at the venue, and an id without a line.
    settled_as(tmp_path, ("lost", "at_venue", ids["l1"]), ("none", "at_venue", "v-8"))
    heard = await told_by_each_call(tmp_path, store, clock, TimedVenue)
    assert heard == [[("times", times), ("orders", orders)]] * 3
    settled_as(tmp_path, ("lost", "day_over", None))
    heard = await told_by_each_call(tmp_path, store, clock, TimedVenue)
    assert heard == [[("times", times), ("orders", orders)]] * 3
    settled_as(tmp_path, ("lost", "at_venue", "v-9"), ("l2", "at_venue", "v-10"))
    heard = await told_by_each_call(tmp_path, store, clock, TimedVenue)
    told = [("times", {**times, "lost": T0}), ("orders", {**orders, "lost": ("v-9", lost)})]
    assert heard == [told] * 3
    heard = await told_by_each_call(tmp_path, store, clock, NamedVenue)
    named = {**orders, "lost": ("v-9", lost), "no": ("", replace(L1, client_order_id="no"))}
    assert heard == [[("orders", named)]] * 3


@pytest.mark.parametrize("damaged", ["session journal", "send journal"])
@sync
async def test_a_file_that_cannot_be_read_is_logged_and_changes_no_name(
    tmp_path: Path,
    store: MemoryStore,
    clock: Clock,
    caplog: pytest.LogCaptureFixture,
    damaged: str,
) -> None:
    ids = await two_orders(tmp_path, store, clock)
    path = settled_as(tmp_path, ("lost", "at_venue", "v-9"))
    if damaged == "send journal":
        path = make(tmp_path, store, clock).send_journal("fake:main").path
    with path.open("ab") as file:
        file.write(b"{}\n")
    kept = path.read_bytes()
    with caplog.at_level("WARNING", logger=service_module.__name__):
        svc = make(tmp_path, store, clock, {"fake": TimedVenue})
        await svc.auth("fake:main")
        venue(svc).told.clear()
        await svc.open_orders("fake:main")
    assert venue(svc).told == [
        ("times", {"l1": T0, "l2": T0 + timedelta(minutes=1)}),
        ("orders", {"l1": (ids["l1"], L1), "l2": (ids["l2"], L2)}),
    ]
    assert "fake:main: the sent orders could not all be read" in caplog.text
    assert str(tmp_path) not in caplog.text
    assert path.read_bytes() == kept


def test_vth_gives_the_connector_the_send_times_first_in_every_new_process(tmp_path: Path) -> None:
    """``vth connectors orders``, ``fills`` and ``cancel``, each a process of its own on one home."""
    target, told = "dnse-sandbox:main", tmp_path / "told"
    paths = write_site(tmp_path / "site", tmp_path / "book", tmp_path / "wire", "dnse-sandbox")
    environ = {name: value for name, value in os.environ.items() if not name.startswith("VT_")}
    environ |= {"HOME": str(tmp_path), "PYTHONPATH": paths, TOLD_FILE: str(told)}
    program = str(Path(sys.executable).parent / "vth")

    def vth(*args: str, given: Any = None, code: int = 0) -> Any:
        done = subprocess.run(
            [program, "connectors", *args, "--json", "--home", str(tmp_path / "home")],
            input="" if given is None else json.dumps(given),
            capture_output=True,
            text=True,
            env=environ,
            timeout=600,
        )
        assert done.returncode == code, done.stdout + done.stderr
        return json.loads(done.stdout)

    vth("add", "dnse-sandbox", "--account", "main", "--fields-file", "-", given=CREDENTIALS)
    vth("auth", target, code=6)
    vth("auth", target, "--fields-file", "-", given=ANSWER)
    vth("enable", target, "--max-order-value", "10000000", "--caps-currency", "VND")
    order = {"client_order_id": "h1", "symbol": "HPG", "side": "BUY", "type": "LIMIT"}
    order |= {"tif": "DAY", "qty": "200", "limit_price": "20000"}
    vth("submit", target, "--order", "-", given=order)  # a dry run
    ack = vth("submit", target, "--order", "-", "--live", given=order)["data"]["ack"]
    assert not told.exists()
    at = datetime.fromisoformat(ack["submitted_at"]).isoformat()
    for call in (
        ("orders", target, "--open"),
        ("fills", target),
        ("cancel", target, "--client-order-id", "h1"),
    ):
        vth(*call)
        heard = [json.loads(line) for line in told.read_text().splitlines()]
        assert heard == [["times", {"h1": at}], ["orders", {"h1": ack["venue_order_id"]}]], call
        told.unlink()


# ---------------------------------------------------------------------- one instrument, a gap


@sync
async def test_one_instrument_is_the_row_of_the_list_and_leaves_no_audit_row(
    svc: ConnectorService,
) -> None:
    svc.add_account("fake:main", environment="sandbox", fields=CREDS)
    listed = {item["symbol"]: item for item in await svc.instruments("fake:main")}
    for symbol, row in listed.items():
        assert await svc.instrument("fake:main", symbol) == row
    with pytest.raises(ConnectorConfigError) as caught:
        await svc.instrument("fake:main", "NOPEUSDT")
    assert caught.value.details["field"] == "symbol"
    with pytest.raises(ConnectorConfigError) as caught:
        await svc.instrument("fake:ghost", "BTCUSDT")
    assert caught.value.details["field"] == "account"
    assert audit_rows(svc) == []


@pytest.mark.parametrize(
    "answer", [lambda listed: None, lambda listed: ETHBTC], ids=["none", "other"]
)
@sync
async def test_one_instrument_that_is_another_one_is_a_config_error(
    tmp_path: Path, store: MemoryStore, clock: Clock, answer: Callable[[Instrument], Any]
) -> None:
    svc = cross(tmp_path, store, clock, answering(answer))
    await ready(svc, max_order_value="1000", caps_currency="USDT")
    with pytest.raises(ConnectorConfigError) as caught:
        await svc.instrument("fake:main", "BTCUSDT")
    assert caught.value.details["field"] == "instrument"
    assert audit_rows(svc) == []


@sync
async def test_one_instrument_of_a_venue_that_has_no_list(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    exchange = Exchange(clock, bare=True)
    kind = on_mock("dnse-sandbox", exchange.handler, bare=True)
    svc = make(tmp_path, store, clock, {"dnse-sandbox": kind})
    svc.add_account("dnse-sandbox:main", environment="sandbox", fields=CREDENTIALS)
    assert (await svc.instrument("dnse-sandbox:main", "HPG"))["symbol"] == "HPG"
    with pytest.raises(ConnectorConfigError):
        await svc.instruments("dnse-sandbox:main")
    with pytest.raises(ConnectorConfigError) as caught:
        await svc.instrument("dnse-sandbox:main", "NOPE")
    assert caught.value.details["field"] == "symbol"
    assert exchange.orders == {}


class LacksData(CrossVenue):
    """Says that it has no market data for BTCUSDT, in any environment, and counts the touch reads."""

    asked: ClassVar[list[str]] = []
    error: ClassVar[Exception | None] = None

    async def market_gap(self, symbol: str) -> Gap | None:
        if type(self).error is not None:
            raise type(self).error
        return Gap() if symbol == "BTCUSDT" else None

    async def quote(self, symbol: str, *, at: datetime | None = None) -> Quote | None:
        type(self).asked.append(symbol)
        return await super().quote(symbol, at=at)


@sync
async def test_a_reported_gap_of_a_sandbox_is_no_touch(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    kind = type("Lacks", (LacksData,), {"asked": []})
    svc = cross(tmp_path, store, clock, kind)
    await ready(svc, max_order_value="1000", caps_currency="USDT")
    assert await svc.quote("fake:main", "BTCUSDT") is None
    assert kind.asked == []
    touch = await svc.quote("fake:main", "ETHUSDT")
    assert touch is not None and kind.asked == ["ETHUSDT"]
    svc.add_account("fake:real", environment="live", fields=CREDS)
    await svc.auth("fake:real")
    assert await svc.quote("fake:real", "BTCUSDT") is not None  # LIVE is not asked for a gap


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (VenueUnavailable("503"), "VENUE_UNAVAILABLE"),
        (RateLimited("slow"), "CONNECTOR_RATE_LIMITED"),
    ],
    ids=["unavailable", "rate-limited"],
)
@sync
async def test_a_gap_that_cannot_be_read_keeps_its_code(
    tmp_path: Path, store: MemoryStore, clock: Clock, error: Exception, code: str
) -> None:
    kind = type("Lacks", (LacksData,), {"asked": [], "error": error})
    svc = cross(tmp_path, store, clock, kind)
    await ready(svc, max_order_value="1000", caps_currency="USDT")
    with pytest.raises(service_module.ConnectorError) as caught:
        await svc.quote("fake:main", "BTCUSDT")
    assert (caught.value.code, kind.asked) == (code, [])


@sync
async def test_the_order_forms_are_what_the_connector_declares(
    tmp_path: Path, store: MemoryStore, clock: Clock
) -> None:
    forms = {"order_types": (OrderType.LIMIT,), "tifs": (TimeInForce.DAY,)}
    kind = type(
        "DayOnly", (CrossVenue,), {"capabilities": replace(FakeConnector.capabilities, **forms)}
    )
    svc = cross(tmp_path, store, clock, kind)
    svc.add_account("fake:main", environment="sandbox")
    assert svc.order_forms("fake:main") == ((OrderType.LIMIT,), (TimeInForce.DAY,))
    with pytest.raises(ConnectorConfigError):
        svc.order_forms("fake:ghost")
