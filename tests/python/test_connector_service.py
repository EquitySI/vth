"""The connector service: accounts, the live guard (C7), the order audit, the lock and errors."""

from __future__ import annotations

import asyncio
import functools
import json
import stat
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, ClassVar

import pytest

from vector_trading.connectors import service as service_module
from vector_trading.connectors.base import Connector
from vector_trading.connectors.credentials import FileStore, MemoryStore
from vector_trading.connectors.errors import (
    AccountHalted,
    AuthRequired,
    ConnectorConfigError,
    ConnectorNotFound,
    ConstraintViolation,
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
    OrderAck,
    OrderRequest,
    Quote,
)
from vector_trading.connectors.service import ConnectorService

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
    view = svc.enable_live("fake:main", max_order_value="500", max_orders_per_day=3)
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
    svc.enable_live("fake:main", max_order_value="1000")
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


@sync
async def test_an_unauthenticated_real_submit_is_auth_required(
    svc: ConnectorService,
) -> None:
    svc.add_account("fake-otp:main", environment="sandbox", fields=CREDS, max_order_value="1000")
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
    svc.enable_live("fake:main", max_order_value="1000")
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
