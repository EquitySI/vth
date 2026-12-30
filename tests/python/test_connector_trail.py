"""The account trail (Spec 33 section 14.6, CCR-33-7): the events file, the actor and the merge.

Every test runs on a temporary home with the fake connector: no network, no stored account.
"""

from __future__ import annotations

import asyncio
import functools
import json
import multiprocessing
import os
import pickle
import signal
import stat
import sys
import threading
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from tests.cli import test_live_session as sessions
from vector_trading.cli.main import app
from vector_trading.connectors import trail
from vector_trading.connectors.credentials import FileStore, MemoryStore
from vector_trading.connectors.errors import (
    ConnectorConfigError,
    ConnectorError,
    OrderRejected,
    VenueUnavailable,
)
from vector_trading.connectors.fake import FakeConnector, FakeOtpConnector
from vector_trading.connectors.models import OrderRequest, OrderType, Side
from vector_trading.connectors.service import AccountRef, ConnectorService, OrderAudit
from vector_trading.services import live
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.live_journal import Journal
from vector_trading.services.live_session_base import Files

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


# -- the orders whose result vth never learned (section 5.7, CCR-33-16) ----------------------------

REQUEST = {
    "symbol": "BTCUSDT",
    "side": "BUY",
    "type": "LIMIT",
    "qty": "0.01",
    "limit_price": "60000",
}
UNKNOWN_KEYS = {"at", "client_order_id", "state", "symbol", "side", "type", "qty", "limit_price",
                "order_value", "venue_order_id", "settled_at"}  # fmt: skip
ORDERS = ("connectors", "orders", KEY)


@pytest.fixture
def desk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home with a signed-in account whose order ``c1`` went through."""
    for name in list(os.environ):
        if name.startswith("VT_"):
            monkeypatch.delenv(name)

    async def sent() -> None:
        svc = build(tmp_path, Clock(), store=FileStore(tmp_path / "connectors", env={}))
        svc.add_account(KEY, environment="sandbox", fields=CREDS, caps_currency="USDT")
        await svc.auth(KEY)
        svc.enable_live(KEY, max_order_value="5000", caps_currency="USDT")
        order = {**BUY, "type": "LIMIT", "limit_price": "60000"}
        await svc.submit(KEY, order, dry_run=False)

    asyncio.run(sent())
    return tmp_path


def handed_over(home: Path, order_id: str, minute: int, **line: Any) -> None:
    """The line of the send journal that a process wrote just before it was killed."""
    at = (T0 + timedelta(minutes=minute)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    row = {"v": 1, "client_order_id": order_id, "at": at, "order_value": "600", "request": REQUEST}
    with (home / "connectors" / "fake-main.sends.jsonl").open("a") as file:
        file.write(json.dumps({**row, **line}) + "\n")


def settled(home: Path, *results: tuple[str, str]) -> None:
    """The session journal with a ``settled`` line for each pair of an id and its result."""
    ref = AccountRef.parse(KEY)
    lock = FileLock(Files(home, ref).lock)
    assert lock.try_acquire()
    try:
        for order_id, result in results:
            Journal(home, ref, lock).append(
                {
                    "at": "2026-12-09T09:30:00Z",
                    "session": "l_1",
                    "event": "settled",
                    "client_order_id": order_id,
                    "result": result,
                    "venue_order_id": "v-7" if result == "at_venue" else None,
                }
            )
    finally:
        lock.release()


def vth(home: Path, *args: str) -> str:
    done = CliRunner().invoke(app, [*args, "--home", str(home)])
    assert done.exit_code == 0, done.output
    return done.stdout


def orders_json(home: Path, *args: str) -> dict[str, Any]:
    answer: dict[str, Any] = json.loads(vth(home, *ORDERS, *args, "--json"))
    assert answer["schema"] == "vt.connectors.orders.v1"
    return answer["data"]  # type: ignore[no-any-return]


def files_of(home: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(home)): path.read_bytes()
        for path in sorted((home / "connectors").rglob("*"))
        if path.is_file() and ".lock" not in path.name
    }


def test_an_order_without_a_row_is_listed_as_result_unknown(desk: Path) -> None:
    before = orders_json(desk)
    assert (before["unknown"], before["notes"], len(before["history"])) == ([], [], 1)
    handed_over(desk, "c2", 3)
    kept = files_of(desk)
    after = orders_json(desk)
    assert after["unknown"] == [
        {
            "at": "2026-12-09T09:03:00.000Z",
            "client_order_id": "c2",
            "state": "result unknown",
            **REQUEST,
            "order_value": "600",
            "venue_order_id": None,
            "settled_at": None,
        }
    ]
    (note,) = after["notes"]
    for words in ("open orders", f"vth connectors fills {KEY}", f"vth live status {KEY}"):
        assert words in note
    # The rest is as it was, and the read wrote nothing.
    assert {key: after[key] for key in ("key", "open_orders", "history")} == {
        key: before[key] for key in ("key", "open_orders", "history")
    }
    assert set(after) == {"key", "open_orders", "history", "unknown", "notes"}
    assert files_of(desk) == kept
    text = vth(desk, *ORDERS)
    assert "Result unknown" in text and "c2" in text and note in " ".join(text.split())


def test_the_orders_are_listed_oldest_first_with_what_the_journal_knows(desk: Path) -> None:
    handed_over(desk, "c2", 3)
    handed_over(desk, "c3", 4, request=None, order_value=None)  # written by hand in a recovery
    found = orders_json(desk)["unknown"]
    assert [row["client_order_id"] for row in found] == ["c2", "c3"]
    assert all(set(row) == UNKNOWN_KEYS for row in found)
    assert {found[1][key] for key in (*REQUEST, "order_value")} == {None}
    assert "c3" in vth(desk, *ORDERS)


@pytest.mark.parametrize("result", ["at_venue", "not_at_venue", "day_over", "by_person"])
def test_a_settled_line_gives_its_result_in_place_of_result_unknown(
    desk: Path, result: str
) -> None:
    handed_over(desk, "c2", 3)
    settled(desk, ("other", "at_venue"), ("c2", result))
    found = orders_json(desk)
    (row,) = found["unknown"]
    assert (row["state"], row["settled_at"]) == (result, "2026-12-09T09:30:00Z")
    assert row["venue_order_id"] == ("v-7" if result == "at_venue" else None)
    assert found["notes"] == []  # nothing is left to find out
    handed_over(desk, "c3", 5)
    found = orders_json(desk)
    assert [item["state"] for item in found["unknown"]] == [result, "result unknown"]
    assert len(found["notes"]) == 1


def test_only_a_row_of_the_send_itself_counts_as_its_row(desk: Path) -> None:
    """A dry run, a refusal and a cancel of the same id say nothing about what the venue did, and
    of the errors of the send only a definite refusal does."""
    handed_over(desk, "c2", 3)
    audit = OrderAudit(trail.orders_path(desk / "connectors", "fake", "main"))
    no = ConnectorConfigError("no", field="x")
    rows: tuple[tuple[str, bool, bool, ConnectorError], ...] = (
        ("submit", True, False, no),
        ("submit", False, False, OrderRejected("no")),
        ("cancel", False, True, no),
        ("submit", False, True, OrderRejected("no")),
    )
    for action, dry_run, sent, error in rows:
        found = orders_json(desk)["unknown"]
        assert [row["client_order_id"] for row in found] == ["c2"], (action, dry_run, sent)
        audit.write(
            at=T0 + timedelta(minutes=9),
            action=action,  # type: ignore[arg-type]
            account=KEY,
            environment=_sandbox(),
            dry_run=dry_run,
            client_order_id="c2",
            request=None,
            risk={},
            sent=sent,
            result=None,
            error=error,
            latency_ms=0,
        )
    assert orders_json(desk)["unknown"] == []  # the venue refused its one send


def failed_send(home: Path, order_id: str, error: ConnectorError) -> None:
    """The audit row of a send that ended with ``error``."""
    OrderAudit(trail.orders_path(home / "connectors", "fake", "main")).write(
        at=T0 + timedelta(minutes=9),
        action="submit",
        account=KEY,
        environment=_sandbox(),
        dry_run=False,
        client_order_id=order_id,
        request=OrderRequest(
            order_id,
            "BTCUSDT",
            Side.BUY,
            OrderType.LIMIT,
            Decimal("0.01"),
            Decimal("60000"),
        ),
        risk={"order_value": "600"},
        sent=True,
        result=None,
        error=error,
        latency_ms=0,
    )


@pytest.mark.parametrize("in_the_journal", [True, False])
def test_a_send_without_an_answer_is_listed_as_result_unknown(
    desk: Path, in_the_journal: bool
) -> None:
    """Its audit row has an error that says nothing about the order; its line may be missing."""
    if in_the_journal:
        handed_over(desk, "c2", 9)
    failed_send(desk, "c2", VenueUnavailable("no answer"))
    found = orders_json(desk)
    assert found["unknown"] == [
        {
            "at": "2026-12-09T09:09:00.000Z",
            "client_order_id": "c2",
            "state": "result unknown",
            **REQUEST,
            "order_value": "600",
            "venue_order_id": None,
            "settled_at": None,
        }
    ]
    assert len(found["notes"]) == 1
    failed_send(desk, "c3", OrderRejected("no"))
    assert orders_json(desk)["unknown"] == found["unknown"]


def test_an_account_that_never_sent_an_order_has_no_note(tmp_path: Path) -> None:
    """It has no send journal, and nothing is missing. A dry run and a refusal send nothing."""

    async def looked() -> None:
        svc = build(tmp_path, Clock(), store=FileStore(tmp_path / "connectors", env={}))
        svc.add_account(KEY, environment="sandbox", fields=CREDS, caps_currency="USDT")
        await svc.auth(KEY)
        await svc.submit(KEY, BUY)
        with pytest.raises(ConnectorConfigError):  # no cap
            await svc.submit(KEY, BUY, dry_run=False)

    asyncio.run(looked())
    found = orders_json(tmp_path)
    assert (found["unknown"], found["notes"], len(found["history"])) == ([], [], 2)


@pytest.mark.parametrize(
    "damage",
    [b"{", b'{"v": 9}\n', b"\xff\xfe\n", b"[" * 200_000 + b"\n", None],
    ids=["a cut line", "another version", "no text", "deep", "no journal"],
)
def test_a_journal_that_cannot_be_read_gives_the_list_of_the_audit_and_says_so(
    desk: Path, damage: bytes | None
) -> None:
    before = orders_json(desk)
    path = desk / "connectors" / "fake-main.sends.jsonl"
    if damage is None:
        path.unlink()
    else:
        with path.open("ab") as file:
            file.write(damage)
    after = orders_json(desk)
    assert after["unknown"] == [] and after["history"] == before["history"]
    assert len(after["notes"]) == 1
    note = after["notes"][0]
    assert note.startswith("The send journal could not be read") and str(desk) not in note
    assert "The send journal could not be read" in vth(desk, *ORDERS)
    assert path.exists() is (damage is not None)  # the read made none


def test_a_damaged_session_journal_leaves_the_result_unknown_and_says_so(desk: Path) -> None:
    handed_over(desk, "c2", 3)
    settled(desk, ("c2", "at_venue"))
    with Journal(desk, AccountRef.parse(KEY)).path.open("ab") as file:
        file.write(b"{}\n")
    found = orders_json(desk)
    assert [row["state"] for row in found["unknown"]] == ["result unknown"]
    assert found["notes"][0].startswith("What a live session settled could not be read.")
    assert len(found["notes"]) == 2


def test_open_lists_the_open_orders_only(desk: Path) -> None:
    handed_over(desk, "c2", 3)
    found = orders_json(desk, "--open")
    assert (found["history"], found["unknown"], found["notes"]) == ([], [], [])
    assert "nknown" not in vth(desk, *ORDERS, "--open")


def test_the_list_asks_the_venue_for_the_open_orders_only(
    desk: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    handed_over(desk, "c2", 3)
    asked: list[str] = []
    for name in ("submit", "cancel", "fills_since", "account", "find_order", "open_orders"):
        real = getattr(FakeConnector, name, None)

        async def call(self: Any, *args: Any, _name: str = name, _real: Any = real) -> Any:
            asked.append(_name)
            return await _real(self, *args)

        if real is not None:
            monkeypatch.setattr(FakeConnector, name, call)
    orders_json(desk)
    assert asked == ["open_orders"]


@pytest.mark.skipif(sys.platform == "win32", reason="SIGKILL")
def test_a_killed_session_leaves_an_order_that_the_list_shows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The process of a session dies while the venue holds its third order: two have a row in the
    audit. ``vth connectors orders`` then names the third, and a comeback settles it."""
    monkeypatch.delenv("VT_HOME", raising=False)
    sessions.venue_double.serve(monkeypatch, *sessions.VENUES.values())
    world = sessions.World(tmp_path / "home")
    sessions.want(world)
    child = multiprocessing.get_context("spawn").Process(
        target=sessions._dies_at_the_third, args=(str(world.home),)
    )
    child.start()
    child.join(60)
    assert child.exitcode == -signal.SIGKILL
    kept = pickle.loads((world.home / "venue").read_bytes())  # noqa: S301 - this test wrote it
    world.mock.orders, world.mock.requests, world.bars, world.now = kept
    world.on_request = lambda request: asked.append(request.method)
    asked: list[str] = []
    line = sessions.the_command_line(world, monkeypatch)
    third = live.client_order_id(AccountRef.parse(sessions.KEY), sessions.at("00:00"), "HPG", 3)

    def listed() -> dict[str, Any]:
        done = line("connectors", "orders", sessions.KEY, "--json")
        assert done.exit_code == 0, done.output
        return json.loads(done.stdout)["data"]  # type: ignore[no-any-return]

    assert third in line("connectors", "orders", sessions.KEY).stdout
    found = listed()
    assert len(found["history"]) == 2 and set(asked) == {"GET"}
    assert [(row["client_order_id"], row["state"]) for row in found["unknown"]] == [
        (third, "result unknown")
    ]
    assert "result unknown" in line("connectors", "orders", sessions.KEY).stdout
    world.play("00:55", comeback=True)
    (row,) = listed()["unknown"]
    assert (row["client_order_id"], row["state"]) == (third, "at_venue")
    assert row["venue_order_id"] and row["settled_at"]
