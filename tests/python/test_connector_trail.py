"""The account trail (Spec 33 section 14.6, CCR-33-7): the events file, the actor and the merge.

Every test runs on a temporary home with the fake connector: no network, no stored account.
"""

from __future__ import annotations

import asyncio
import functools
import json
import stat
import threading
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from vector_trading.connectors import trail
from vector_trading.connectors.credentials import MemoryStore
from vector_trading.connectors.errors import ConnectorConfigError
from vector_trading.connectors.fake import FakeConnector, FakeOtpConnector
from vector_trading.connectors.service import ConnectorService, OrderAudit
from vector_trading.services.bots._lock import FileLock

MARKER = "S3CR3T-MARKER-c0de"
T0 = datetime(2026, 12, 9, 9, 0, tzinfo=UTC)
CREDS = {"api_key": "public-key-1234", "api_secret": f"secret-{MARKER}"}
BUY = {
    "client_order_id": "c1",
    "symbol": "BTCUSDT",
    "side": "BUY",
    "type": "MARKET",
    "qty": "0.01",
}
ITEM_KEYS = {
    "at",
    "kind",
    "actor",
    "client_order_id",
    "symbol",
    "side",
    "order_value",
    "currency",
    "price_source",
    "error",
    "reason",
}
KEY = "fake:main"


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now

    def tick(self) -> None:
        self.now += timedelta(seconds=1)


def sync(func: Callable[..., Awaitable[None]]) -> Callable[..., None]:
    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> None:
        asyncio.run(func(*args, **kwargs))  # type: ignore[arg-type]

    return wrapper


@pytest.fixture
def clock() -> Clock:
    return Clock()


def build(home: Path, clock: Clock, actor: str = "user", **kwargs: Any) -> ConnectorService:
    return ConnectorService(
        home,
        store=kwargs.pop("store", MemoryStore()),
        clock=clock,
        monotonic=lambda: 0.0,
        connectors={"fake": FakeConnector, "fake-otp": FakeOtpConnector},
        actor=actor,
        **kwargs,
    )


def events_file(home: Path) -> Path:
    return home / "connectors" / "fake-main.events.jsonl"


def events(home: Path) -> list[dict[str, Any]]:
    path = events_file(home)
    return [json.loads(line) for line in path.read_text().splitlines()]


def log(home: Path, limit: int = 100) -> dict[str, Any]:
    return trail.read_log(home / "connectors", "fake", "main", limit)


@sync
async def test_each_event_is_appended_once_with_its_actor(tmp_path: Path, clock: Clock) -> None:
    svc = build(tmp_path, clock, actor="bot:ops")
    svc.add_account(KEY, environment="sandbox", fields=CREDS, caps_currency="USDT")
    assert not events_file(tmp_path).exists()
    await svc.auth(KEY)
    clock.tick()
    svc.enable_live(KEY, max_order_value="500", caps_currency="USDT")
    clock.tick()
    svc.disable(KEY)
    clock.tick()
    svc.halt(KEY, "drift alert")
    clock.tick()
    svc.resume(KEY)
    rows = events(tmp_path)
    assert [row["kind"] for row in rows] == ["sign_in", "enable", "disable", "halt", "resume"]
    assert {row["actor"] for row in rows} == {"bot:ops"}
    assert {row["v"] for row in rows} == {1}
    assert [row["at"] for row in rows] == [
        "2026-12-09T09:00:00.000Z",
        "2026-12-09T09:00:01.000Z",
        "2026-12-09T09:00:02.000Z",
        "2026-12-09T09:00:03.000Z",
        "2026-12-09T09:00:04.000Z",
    ]
    assert [row["reason"] for row in rows] == [None, None, None, "drift alert", None]
    for row in rows:
        assert set(row) - {"caps"} == {"v", "at", "kind", "actor", "reason"}
    assert [row["kind"] for row in rows if "caps" in row] == ["enable"]


@sync
async def test_the_events_file_is_private(tmp_path: Path, clock: Clock) -> None:
    svc = build(tmp_path, clock)
    svc.add_account(KEY, environment="sandbox", fields=CREDS)
    svc.halt(KEY)
    svc.resume(KEY)
    assert stat.S_IMODE(events_file(tmp_path).stat().st_mode) == 0o600
    assert trail.events_path(tmp_path / "connectors", "fake", "main") == events_file(tmp_path)


@sync
async def test_enable_carries_its_caps(tmp_path: Path, clock: Clock) -> None:
    svc = build(tmp_path, clock)
    svc.add_account(KEY, environment="live", fields=CREDS)
    svc.enable_live(
        KEY,
        max_order_value="500",
        max_orders_per_day=3,
        max_notional_per_day="1500.5",
        caps_currency="usdt",
    )
    svc.enable_live(KEY, max_order_value="10", caps_currency="VND")
    first, second = events(tmp_path)
    assert first["caps"] == {
        "max_order_value": "500",
        "max_orders_per_day": 3,
        "max_notional_per_day": "1500.5",
        "caps_currency": "USDT",
    }
    assert second["caps"] == {
        "max_order_value": "10",
        "max_orders_per_day": None,
        "max_notional_per_day": None,
        "caps_currency": "VND",
    }


@sync
async def test_no_secret_reaches_the_events_file(tmp_path: Path, clock: Clock) -> None:
    svc = build(tmp_path, clock)
    svc.add_account(KEY, environment="sandbox", fields=CREDS)
    await svc.auth(KEY)
    svc.halt(KEY, f"typed by mistake: secret-{MARKER}\nsecond line")
    svc.enable_live(KEY, max_order_value="5", caps_currency="USDT")
    text = events_file(tmp_path).read_text()
    for needle in (MARKER, "public-key-1234", "api_secret", "api_key"):
        assert needle not in text
    halt = next(row for row in events(tmp_path) if row["kind"] == "halt")
    assert halt["reason"] == "typed by mistake: *** second line"
    assert text.count("\n") == len(events(tmp_path))


@sync
async def test_a_long_reason_is_cut(tmp_path: Path, clock: Clock) -> None:
    svc = build(tmp_path, clock)
    svc.add_account(KEY, environment="sandbox", fields=CREDS)
    svc.halt(KEY, "x" * 5000)
    (row,) = events(tmp_path)
    assert row["reason"] == "x" * trail.REASON_LIMIT


@sync
async def test_the_append_waits_for_the_account_lock(tmp_path: Path, clock: Clock) -> None:
    svc = build(tmp_path, clock)
    svc.add_account(KEY, environment="sandbox", fields=CREDS)
    lock = FileLock(tmp_path / "connectors" / "locks" / "fake-main.lock")
    assert lock.try_acquire()
    timer = threading.Timer(0.3, lock.release)
    timer.start()
    started = time.monotonic()
    svc.halt(KEY, "while a send holds the lock")
    waited = time.monotonic() - started
    timer.join()
    assert waited >= 0.25
    assert [row["kind"] for row in events(tmp_path)] == ["halt"]
    assert not FileLock(tmp_path / "connectors" / "locks" / "fake-main.lock").held


@sync
async def test_a_lock_that_stays_held_never_stops_a_halt(tmp_path: Path, clock: Clock) -> None:
    svc = build(tmp_path, clock, lock_wait=0.2)
    svc.add_account(KEY, environment="sandbox", fields=CREDS)
    lock = FileLock(tmp_path / "connectors" / "locks" / "fake-main.lock")
    assert lock.try_acquire()
    try:
        svc.halt(KEY, "stop")
    finally:
        lock.release()
    assert svc.halted(KEY) is True
    assert [row["kind"] for row in events(tmp_path)] == ["halt"]


@sync
async def test_an_unwritable_trail_never_stops_a_halt(tmp_path: Path, clock: Clock) -> None:
    svc = build(tmp_path, clock)
    svc.add_account(KEY, environment="sandbox", fields=CREDS)
    events_file(tmp_path).mkdir(parents=True)  # a directory where the file belongs
    svc.halt(KEY, "stop")
    assert svc.halted(KEY) is True
    svc.resume(KEY)
    assert svc.halted(KEY) is False


def test_odd_actors_are_refused(tmp_path: Path, clock: Clock) -> None:
    for bad in (
        "live:x",
        "",
        "root",
        "bot:",
        "bot:a b",
        "device:../x",
        "user\n",
        "bot:" + "a" * 65,
    ):
        with pytest.raises(ValueError, match="actor"):
            build(tmp_path, clock, actor=bad)
    for good in ("user", "export", "live", "bot:analyst", "device:d_0123456789"):
        assert build(tmp_path, clock, actor=good).actor == good


@sync
async def test_every_audit_row_carries_the_actor(tmp_path: Path, clock: Clock) -> None:
    svc = build(tmp_path, clock, actor="device:d_1")
    svc.add_account(KEY, environment="sandbox", fields=CREDS, caps_currency="USDT")
    await svc.auth(KEY)
    svc.enable_live(KEY, max_order_value="1000", caps_currency="USDT")
    await svc.submit(KEY, BUY)
    await svc.submit(
        KEY,
        {**BUY, "client_order_id": "lim", "type": "LIMIT", "limit_price": "20000"},
        dry_run=False,
    )
    await svc.cancel(KEY, "lim")
    rows = svc.audit(KEY).read()
    assert [row["action"] for row in rows] == ["submit", "submit", "cancel"]
    assert [row["actor"] for row in rows] == ["device:d_1"] * 3
    assert list(rows[0])[0] == "at"  # the audit scan finds a row by its first key


@sync
async def test_the_log_merges_orders_and_events_newest_first(tmp_path: Path, clock: Clock) -> None:
    svc = build(tmp_path, clock)
    svc.add_account(KEY, environment="sandbox", fields=CREDS, caps_currency="USDT")
    await svc.auth(KEY)  # sign_in
    clock.tick()
    svc.enable_live(KEY, max_order_value="1000", caps_currency="USDT")
    clock.tick()
    await svc.submit(KEY, BUY)  # dry_run
    clock.tick()
    await svc.submit(KEY, BUY, dry_run=False)  # sent
    clock.tick()
    svc.halt(KEY, "drift alert")
    clock.tick()
    with pytest.raises(Exception, match="halted"):
        await svc.submit(KEY, {**BUY, "client_order_id": "c2"}, dry_run=False)  # refused
    clock.tick()
    svc.resume(KEY)
    clock.tick()
    await svc.submit(
        KEY,
        {**BUY, "client_order_id": "lim", "type": "LIMIT", "limit_price": "20000"},
        dry_run=False,
    )
    clock.tick()
    await svc.cancel(KEY, "lim")  # cancel
    clock.tick()
    svc.disable(KEY)
    data = log(tmp_path)
    assert set(data) == {"key", "items", "total"}
    assert data["key"] == KEY
    assert data["total"] == 10
    assert [item["kind"] for item in data["items"]] == [
        "disable",
        "cancel",
        "sent",
        "resume",
        "refused",
        "halt",
        "sent",
        "dry_run",
        "enable",
        "sign_in",
    ]
    assert [item["at"] for item in data["items"]] == sorted(
        (item["at"] for item in data["items"]), reverse=True
    )
    for item in data["items"]:
        assert set(item) == ITEM_KEYS
        assert item["actor"] == "user"


@sync
async def test_an_item_holds_what_its_row_holds_and_null_elsewhere(
    tmp_path: Path, clock: Clock
) -> None:
    svc = build(tmp_path, clock, actor="device:phone")
    svc.add_account(KEY, environment="sandbox", fields=CREDS, caps_currency="USDT")
    await svc.auth(KEY)
    svc.enable_live(KEY, max_order_value="10000", caps_currency="USDT")
    clock.tick()
    await svc.submit(KEY, BUY, dry_run=False)
    clock.tick()
    svc.halt(KEY, "drift alert")
    clock.tick()
    with pytest.raises(Exception, match="halted"):
        await svc.submit(KEY, {**BUY, "client_order_id": "c2"}, dry_run=False)
    items = {item["kind"]: item for item in log(tmp_path)["items"]}
    sent = items["sent"]
    assert (sent["client_order_id"], sent["symbol"], sent["side"]) == ("c1", "BTCUSDT", "BUY")
    assert sent["currency"] == "USDT"
    assert sent["order_value"] is not None
    assert sent["price_source"] in {"bid", "ask", "reference_price", "limit"}
    assert sent["error"] is None and sent["reason"] is None and sent["actor"] == "device:phone"
    refused = items["refused"]
    assert refused["error"] == "CONNECTOR_HALTED"
    assert refused["client_order_id"] == "c2"
    halt = items["halt"]
    assert halt["reason"] == "drift alert"
    for field in (
        "client_order_id",
        "symbol",
        "side",
        "order_value",
        "currency",
        "price_source",
        "error",
    ):
        assert halt[field] is None
    assert items["sign_in"]["reason"] is None
    assert items["sign_in"]["error"] is None


def test_a_dry_run_with_an_error_and_a_repeat_that_sent_nothing_read_as_refused(
    tmp_path: Path,
) -> None:
    root = tmp_path / "connectors"
    audit = OrderAudit(trail.orders_path(root, "fake", "main"))

    def row(order_id: str, minute: int, *, dry_run: bool, error: Exception | None) -> None:
        audit.write(
            at=T0 + timedelta(minutes=minute),
            action="submit",
            account=KEY,
            environment=_sandbox(),
            dry_run=dry_run,
            client_order_id=order_id,
            request=None,
            risk={"ok": False},
            sent=False,
            result=None if error else {"duplicate": True},
            error=error,  # type: ignore[arg-type]
            latency_ms=0,
        )

    row("d1", 1, dry_run=True, error=ConnectorConfigError("no", field="x"))
    row("r1", 2, dry_run=False, error=None)
    row("d2", 3, dry_run=True, error=None)
    items = trail.read_log(root, "fake", "main", 100)["items"]
    assert [(i["client_order_id"], i["kind"]) for i in items] == [
        ("d2", "dry_run"),
        ("r1", "refused"),
        ("d1", "refused"),
    ]
    assert items[2]["error"] == "CONNECTOR_CONFIG"


@sync
async def test_limit_one_and_five_hundred_hold_and_zero_and_501_are_refused(
    tmp_path: Path, clock: Clock
) -> None:
    svc = build(tmp_path, clock)
    svc.add_account(KEY, environment="sandbox", fields=CREDS)
    for _ in range(3):
        clock.tick()
        svc.halt(KEY, "again")
    assert [len(log(tmp_path, n)["items"]) for n in (1, 2, 500)] == [1, 2, 3]
    assert log(tmp_path, 1)["total"] == 3
    assert log(tmp_path, 1)["items"][0]["at"] == "2026-12-09T09:00:03.000Z"
    assert len(trail.read_log(tmp_path / "connectors", "fake", "main")["items"]) == 3
    for bad in (0, 501, -1):
        with pytest.raises(ConnectorConfigError) as caught:
            log(tmp_path, bad)
        assert caught.value.details["field"] == "limit"
    for bad_type in (True, "5", 1.0):
        with pytest.raises(ConnectorConfigError):
            log(tmp_path, bad_type)  # type: ignore[arg-type]


def test_a_row_written_before_the_trail_reads_as_actor_null(tmp_path: Path, clock: Clock) -> None:
    root = tmp_path / "connectors"
    OrderAudit(trail.orders_path(root, "fake", "main")).write(
        at=T0,
        action="submit",
        account=KEY,
        environment=_sandbox(),
        dry_run=True,
        client_order_id="old-1",
        request=None,
        risk={"ok": True},
        sent=False,
        result={"would_submit": True},
        error=None,
        latency_ms=0,
    )
    legacy = {
        "at": "2026-12-08T09:00:00.000Z",
        "action": "cancel",
        "account": KEY,
        "environment": "SANDBOX",
        "dry_run": False,
        "client_order_id": "old-0",
        "request": None,
        "risk": {"ok": True},
        "sent": False,
        "latency_ms": 1,
        "result": {"canceled": True},
    }
    with trail.orders_path(root, "fake", "main").open("a") as handle:
        handle.write(json.dumps(legacy, separators=(",", ":")) + "\n")
    items = trail.read_log(root, "fake", "main", 100)["items"]
    assert [(item["kind"], item["actor"]) for item in items] == [
        ("dry_run", None),
        ("cancel", None),
    ]


def _sandbox() -> Any:
    from vector_trading.connectors.models import Environment

    return Environment.SANDBOX


def test_a_damaged_or_unknown_line_is_skipped_and_nothing_is_written(
    tmp_path: Path,
) -> None:
    root = tmp_path / "connectors"
    root.mkdir()
    path = trail.events_path(root, "fake", "main")
    good = {
        "v": 1,
        "at": "2026-12-09T09:00:00.000Z",
        "kind": "halt",
        "actor": "user",
        "reason": "r",
    }
    odd = [
        "{not json",
        json.dumps({**good, "kind": "unknown"}),
        json.dumps({**good, "v": 2}),
        json.dumps([1, 2]),
        json.dumps({**good, "at": 5}),
        json.dumps({**good, "kind": "resume", "actor": None, "at": "2026-12-09T09:00:01.000Z"}),
        json.dumps(good),
    ]
    path.write_text("\n".join(odd) + "\n")
    before = sorted(p.name for p in root.rglob("*"))
    data = trail.read_log(root, "fake", "main", 100)
    assert [(i["kind"], i["actor"]) for i in data["items"]] == [("resume", None), ("halt", "user")]
    assert sorted(p.name for p in root.rglob("*")) == before


def test_reading_a_log_creates_nothing(tmp_path: Path) -> None:
    data = trail.read_log(tmp_path / "connectors", "fake", "main", 100)
    assert data == {"key": KEY, "items": [], "total": 0}
    assert not (tmp_path / "connectors").exists()
