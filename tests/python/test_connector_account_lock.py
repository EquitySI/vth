"""Submit and cancel on one account run one after the other across services and processes."""

from __future__ import annotations

import asyncio
import functools
import glob
import multiprocessing
import os
import stat
import time
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from multiprocessing.queues import Queue
from multiprocessing.synchronize import Barrier, Event
from pathlib import Path
from typing import Any, ClassVar

import httpx
import pytest
import venue_double

from vector_trading.connectors import account_files, trail
from vector_trading.connectors.credentials import AccountDocument, FileStore
from vector_trading.connectors.errors import (
    ConnectorConfigError,
    ConnectorError,
    ConstraintViolation,
    RateLimited,
)
from vector_trading.connectors.fake import FakeConnector, FakeOtpConnector, FakeSharedHostConnector
from vector_trading.connectors.models import (
    AuthStep,
    ConnectorConfig,
    Environment,
    OrderAck,
    OrderRequest,
    Side,
)
from vector_trading.connectors.service import AccountRef, ConnectorService, OrderAudit
from vector_trading.services import connector_health, drift
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.execution import ParentOrder, PriceRule, Slice
from vector_trading.services.execution.journal import ExecJournal, journal_path, plan_document
from vector_trading.services.execution.models import Window
from vector_trading.services.export.journals import OrdersSource

T0 = datetime(2026, 11, 24, 9, 0, tzinfo=UTC)
CREDS = {"api_key": "public-key-1234", "api_secret": "secret-value-1234"}
LATENCY = 0.05
TARGET = "fake:main"
BUY = {
    "client_order_id": "c1",
    "symbol": "BTCUSDT",
    "side": "BUY",
    "type": "MARKET",
    "qty": "0.01",
}
REST = {**BUY, "type": "LIMIT", "limit_price": "30000"}
PROCESS_TIMEOUT = 60.0


class LatencyVenue(FakeConnector):
    """The fake venue over one on-disk book, with 50 ms of network latency on a new order.

    Like a venue reached over HTTP, it looks the id up before the latency and books the order
    after it, so two unserialized submits of one new id both leave. Every request that leaves
    is one line of ``venue.log`` next to the book.
    """

    book: ClassVar[Path]

    def __init__(
        self,
        config: ConnectorConfig,
        http: httpx.AsyncClient | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        super().__init__(config, http, clock, root=self.book)

    def _log(self, line: str) -> None:
        with (self.book / "venue.log").open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")

    async def submit(self, order: OrderRequest) -> OrderAck:
        with self._store_lock():
            self._restore()
        if order.client_order_id not in self._content:
            self._log(f"submit {order.client_order_id}")
            await asyncio.sleep(LATENCY)
        ack = await super().submit(order)
        self._log(f"submitted {order.client_order_id}")
        return ack

    async def cancel(self, client_order_id: str) -> None:
        self._log(f"cancel {client_order_id}")
        await super().cancel(client_order_id)


def venue_class(book: Path) -> type[LatencyVenue]:
    book.mkdir(parents=True, exist_ok=True)
    return type("BookedLatencyVenue", (LatencyVenue,), {"book": book})


def service(home: Path, book: Path, **kwargs: Any) -> ConnectorService:
    """A service as one CLI command or one gateway call builds it: its own instance, one home."""
    return ConnectorService(
        home,
        clock=lambda: T0,
        connectors={"fake": venue_class(book)},
        order_proof=lambda connector_id, cls: None,
        **kwargs,
    )


def venue_log(book: Path) -> list[str]:
    path = book / "venue.log"
    if not path.exists():
        return []
    return path.read_text(encoding="utf-8").splitlines()


def lock_path(home: Path) -> Path:
    return home / "connectors" / "locks" / "fake-main.lock"


def sync(func: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> None:
        asyncio.run(func(*args, **kwargs))

    return wrapper


async def ready(home: Path, book: Path, **limits: Any) -> None:
    async with service(home, book) as svc:
        svc.add_account(TARGET, environment="sandbox", fields=CREDS, caps_currency="USDT", **limits)
        await svc.auth(TARGET)


def sent_rows(home: Path, book: Path) -> list[dict[str, Any]]:
    rows = service(home, book).audit(TARGET).read()
    return [row for row in rows if row["sent"]]


async def submit_both(
    home: Path, book: Path, first: dict[str, str], second: dict[str, str]
) -> list[Any]:
    async with service(home, book) as one, service(home, book) as two:
        outcomes: list[Any] = await asyncio.gather(
            one.submit(TARGET, first, dry_run=False),
            two.submit(TARGET, second, dry_run=False),
            return_exceptions=True,
        )
    return outcomes


async def wait_for_line(book: Path, line: str) -> None:
    deadline = time.monotonic() + 5.0
    while line not in venue_log(book):
        assert time.monotonic() < deadline, f"the venue never saw '{line}'"
        await asyncio.sleep(0.005)


def _submit_process(
    home: str, book: str, order_id: str, start: Barrier, results: Queue[tuple[str, str]]
) -> None:
    async def run() -> str:
        async with service(Path(home), Path(book)) as svc:
            try:
                await svc.submit(TARGET, {**BUY, "client_order_id": order_id}, dry_run=False)
            except ConnectorError as error:
                return error.code
        return "sent"

    start.wait(PROCESS_TIMEOUT)
    results.put((order_id, asyncio.run(run())))


def _submit_low_reference_process(
    home: str, book: str, order_id: str, start: Barrier, results: Queue[tuple[str, str]]
) -> None:
    async def run() -> str:
        async with service(Path(home), Path(book)) as svc:
            order = {**BUY, "client_order_id": order_id, "reference_price": "1"}
            try:
                await svc.submit(TARGET, order, dry_run=False)
            except ConnectorError as error:
                return error.code
        return "sent"

    start.wait(PROCESS_TIMEOUT)
    results.put((order_id, asyncio.run(run())))


def _hold_lock_process(path: str, held: Event) -> None:
    lock = FileLock(Path(path))
    if not lock.try_acquire():
        return
    held.set()
    time.sleep(PROCESS_TIMEOUT)


@sync
async def test_two_services_respect_max_orders_per_day(tmp_path: Path) -> None:
    home, book = tmp_path / "home", tmp_path / "venue"
    await ready(home, book, max_order_value="1000", max_orders_per_day=1)
    outcomes = await submit_both(home, book, BUY, {**BUY, "client_order_id": "c2"})
    refused = [item for item in outcomes if isinstance(item, BaseException)]
    assert len(refused) == 1, outcomes
    assert isinstance(refused[0], ConstraintViolation)
    assert refused[0].code == "ORDER_CONSTRAINT"
    assert refused[0].problems[0]["field"] == "max_orders_per_day"
    assert len(sent_rows(home, book)) == 1
    assert len([line for line in venue_log(book) if line.startswith("submit ")]) == 1


@sync
async def test_two_services_respect_max_notional_per_day(tmp_path: Path) -> None:
    home, book = tmp_path / "home", tmp_path / "venue"
    await ready(home, book, max_order_value="1000", max_notional_per_day="500")
    outcomes = await submit_both(home, book, BUY, {**BUY, "client_order_id": "c2"})
    refused = [item for item in outcomes if isinstance(item, BaseException)]
    assert len(refused) == 1, outcomes
    assert isinstance(refused[0], ConstraintViolation)
    assert refused[0].problems[0]["field"] == "max_notional_per_day"
    (row,) = sent_rows(home, book)
    assert row["risk"]["order_value"] == "310.0005"


@sync
async def test_one_id_from_two_services_reaches_the_venue_once(tmp_path: Path) -> None:
    home, book = tmp_path / "home", tmp_path / "venue"
    await ready(home, book, max_order_value="1000")
    first, second = await submit_both(home, book, BUY, BUY)
    assert venue_log(book).count("submit c1") == 1
    assert sorted([first["ack"]["duplicate"], second["ack"]["duplicate"]]) == [False, True]
    assert first["ack"]["venue_order_id"] == second["ack"]["venue_order_id"]


def test_two_processes_respect_max_orders_per_day(tmp_path: Path) -> None:
    home, book = tmp_path / "home", tmp_path / "venue"
    asyncio.run(ready(home, book, max_order_value="1000", max_orders_per_day=1))
    context = multiprocessing.get_context("spawn")
    start = context.Barrier(2)
    results: Queue[tuple[str, str]] = context.Queue()
    processes = [
        context.Process(
            target=_submit_process, args=(str(home), str(book), order_id, start, results)
        )
        for order_id in ("c1", "c2")
    ]
    for process in processes:
        process.start()
    outcomes = dict(results.get(timeout=PROCESS_TIMEOUT) for _ in processes)
    for process in processes:
        process.join(PROCESS_TIMEOUT)
        assert process.exitcode == 0
    assert sorted(outcomes.values()) == ["ORDER_CONSTRAINT", "sent"]
    (row,) = sent_rows(home, book)
    assert outcomes[row["client_order_id"]] == "sent"
    assert len([line for line in venue_log(book) if line.startswith("submit ")]) == 1


def test_two_processes_respect_max_notional_per_day_at_the_trusted_value(tmp_path: Path) -> None:
    """A reference price of 1 values each order at 0.01; the touch values it at 310.0005."""
    home, book = tmp_path / "home", tmp_path / "venue"
    asyncio.run(ready(home, book, max_order_value="1000", max_notional_per_day="500"))
    context = multiprocessing.get_context("spawn")
    start = context.Barrier(2)
    results: Queue[tuple[str, str]] = context.Queue()
    processes = [
        context.Process(
            target=_submit_low_reference_process,
            args=(str(home), str(book), order_id, start, results),
        )
        for order_id in ("c1", "c2")
    ]
    for process in processes:
        process.start()
    outcomes = dict(results.get(timeout=PROCESS_TIMEOUT) for _ in processes)
    for process in processes:
        process.join(PROCESS_TIMEOUT)
        assert process.exitcode == 0
    assert sorted(outcomes.values()) == ["ORDER_CONSTRAINT", "sent"]
    (row,) = sent_rows(home, book)
    assert outcomes[row["client_order_id"]] == "sent"
    assert row["risk"]["order_value"] == "310.0005"
    assert len([line for line in venue_log(book) if line.startswith("submit ")]) == 1


@sync
async def test_a_cancel_waits_while_a_submit_holds_the_account(tmp_path: Path) -> None:
    home, book = tmp_path / "home", tmp_path / "venue"
    await ready(home, book, max_order_value="1000")
    async with service(home, book) as one, service(home, book) as two:
        await one.submit(TARGET, REST, dry_run=False)
        submitting = asyncio.create_task(
            one.submit(TARGET, {**REST, "client_order_id": "c2"}, dry_run=False)
        )
        await wait_for_line(book, "submit c2")
        await two.cancel(TARGET, "c1")
        await submitting
    assert venue_log(book) == [
        "submit c1",
        "submitted c1",
        "submit c2",
        "submitted c2",
        "cancel c1",
    ]


@sync
async def test_a_held_lock_refuses_after_lock_wait_with_nothing_sent(tmp_path: Path) -> None:
    home, book = tmp_path / "home", tmp_path / "venue"
    await ready(home, book, max_order_value="1000")
    holder = FileLock(lock_path(home))
    assert holder.try_acquire()
    try:
        async with service(home, book, lock_wait=0.2) as svc:
            with pytest.raises(RateLimited) as submitted:
                await svc.submit(TARGET, BUY, dry_run=False)
            with pytest.raises(RateLimited) as cancelled:
                await svc.cancel(TARGET, "c1")
    finally:
        holder.release()
    for caught in (submitted, cancelled):
        assert caught.value.code == "CONNECTOR_RATE_LIMITED"
        assert caught.value.details == {"retry_after": 1}
        assert str(caught.value) == (
            "another process is sending or cancelling on account 'fake:main'. Retry in a second."
        )
    rows = service(home, book).audit(TARGET).read()
    assert [(row["action"], row["sent"], row["error"]["code"]) for row in rows] == [
        ("submit", False, "CONNECTOR_RATE_LIMITED"),
        ("cancel", False, "CONNECTOR_RATE_LIMITED"),
    ]
    assert venue_log(book) == []


@sync
async def test_a_killed_holder_process_frees_the_account(tmp_path: Path) -> None:
    home, book = tmp_path / "home", tmp_path / "venue"
    await ready(home, book, max_order_value="1000")
    context = multiprocessing.get_context("spawn")
    held = context.Event()
    holder = context.Process(target=_hold_lock_process, args=(str(lock_path(home)), held))
    holder.start()
    try:
        assert held.wait(PROCESS_TIMEOUT)
        async with service(home, book, lock_wait=0.2) as svc:
            with pytest.raises(RateLimited):
                await svc.submit(TARGET, BUY, dry_run=False)
        holder.kill()
        holder.join(PROCESS_TIMEOUT)
    finally:
        if holder.is_alive():
            holder.kill()
    async with service(home, book, lock_wait=5.0) as svc:
        result = await svc.submit(TARGET, BUY, dry_run=False)
    assert result["ack"]["duplicate"] is False
    assert venue_log(book) == ["submit c1", "submitted c1"]


@pytest.mark.skipif(os.name != "posix", reason="POSIX file modes")
@sync
async def test_the_lock_file_is_private(tmp_path: Path) -> None:
    home, book = tmp_path / "home", tmp_path / "venue"
    await ready(home, book, max_order_value="1000")
    async with service(home, book) as svc:
        await svc.submit(TARGET, BUY, dry_run=False)
    path = lock_path(home)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700


# -- every account has its own files, and earlier file names move to them ------------------------

SHARED = "fake-shared:main"
OTHER = "fake:shared-main"
EARLIER = "fake-shared-main"
OWN = "fake%2Dshared-main"


class MemoryFake(FakeConnector):
    def __init__(
        self,
        config: ConnectorConfig,
        http: httpx.AsyncClient | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        super().__init__(config, http, clock, root=None)


class MemoryShared(FakeSharedHostConnector):
    def __init__(
        self,
        config: ConnectorConfig,
        http: httpx.AsyncClient | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        super().__init__(config, http, clock, root=None)


def two_venues(home: Path, **kwargs: Any) -> ConnectorService:
    return ConnectorService(
        home,
        clock=lambda: T0,
        connectors={"fake": MemoryFake, "fake-shared": MemoryShared},
        order_proof=lambda connector_id, cls: None,
        **kwargs,
    )


async def trade(svc: ConnectorService, target: str, client_order_id: str) -> None:
    """Add, sign in, send one order and keep its fill: every account file gets written."""
    svc.add_account(
        target,
        environment="sandbox",
        fields=CREDS,
        max_order_value="1000",
        caps_currency="USDT",
    )
    await svc.auth(target)
    order = {**BUY, "client_order_id": client_order_id}
    assert (await svc.submit(target, order, dry_run=False))["ack"] is not None
    await svc.fills(target)


def files(root: Path) -> dict[str, tuple[bytes, int]]:
    """Every file directly under ``root``: its content and mode."""
    return {
        path.name: (path.read_bytes(), stat.S_IMODE(path.stat().st_mode))
        for path in sorted(root.iterdir())
        if path.is_file()
    }


def to_earlier_names(root: Path, own: str = OWN, earlier: str = EARLIER) -> list[str]:
    """Give the account's files the names ``<connector>-<account><suffix>`` they had before."""
    moved = []
    for path in sorted(root.glob(f"{glob.escape(own)}.*")):
        target = root / (earlier + path.name[len(own) :])
        path.rename(target)
        moved.append(target.name)
    return moved


@sync
async def test_two_accounts_that_once_shared_a_name_keep_their_own_files(tmp_path: Path) -> None:
    home = tmp_path / "home"
    async with two_venues(home) as svc:
        await trade(svc, SHARED, "s1")
        await trade(svc, OTHER, "o1")
        svc.halt(OTHER, "drill")
        assert svc.halted(OTHER) and not svc.halted(SHARED)
        assert (await svc.submit(SHARED, {**BUY, "client_order_id": "s2"}, dry_run=False))["ack"]
        assert [row["client_order_id"] for row in svc.audit(OTHER).read()] == ["o1"]
        assert set(svc.send_journal(SHARED).read()) == {"s1", "s2"}
        assert set(svc.send_journal(OTHER).read()) == {"o1"}
        shared_fills, _ = svc.fill_journal(SHARED).read()
        other_fills, _ = svc.fill_journal(OTHER).read()
        assert {fill["client_order_id"] for fill in shared_fills} == {"s1"}
        assert {fill["client_order_id"] for fill in other_fills} == {"o1"}
        assert {doc.key for doc in svc.store.list()} == {SHARED, OTHER}
    names = set(files(home / "connectors"))
    assert {f"{OWN}.enc", "fake-shared%2Dmain.enc", "fake-shared%2Dmain.halt"} <= names
    assert f"{OWN}.halt" not in names


@pytest.mark.skipif(os.name != "posix", reason="POSIX file modes")
@sync
async def test_earlier_file_names_move_with_content_and_mode_once(tmp_path: Path) -> None:
    home = tmp_path / "home"
    root = home / "connectors"
    async with two_venues(home) as svc:
        await trade(svc, SHARED, "s1")
        svc.halt(SHARED, "drill")
    moved = to_earlier_names(root)
    assert {name[len(EARLIER) :] for name in moved} == {
        ".enc", ".halt", ".sends.jsonl", ".orders.jsonl", ".events.jsonl", ".fills.jsonl",
        ".fills.state.json",
    }  # fmt: skip
    (root / f"{EARLIER}.events.jsonl").chmod(0o640)
    before = files(root)

    assert account_files.migrate(root, lambda: [("fake-shared", "main")]) == [
        (f"{EARLIER}{suffix}", f"{OWN}{suffix}")
        for suffix in account_files.ACCOUNT_SUFFIXES
        if suffix not in (".audit-checked.jsonl", *LATER_SUFFIXES)
    ]
    after = files(root)
    assert after == {name.replace(EARLIER, OWN): value for name, value in before.items()}
    assert after[f"{OWN}.enc"][1] == 0o600
    assert after[f"{OWN}.events.jsonl"][1] == 0o640
    assert account_files.migrate(root, lambda: [("fake-shared", "main")]) == []
    two_venues(home)
    assert files(root) == after


@sync
async def test_a_service_moves_the_files_before_any_call(tmp_path: Path) -> None:
    home = tmp_path / "home"
    root = home / "connectors"
    async with two_venues(home) as svc:
        await trade(svc, SHARED, "s1")
        svc.halt(SHARED, "drill")
    to_earlier_names(root)

    async with two_venues(home) as svc:
        assert not list(root.glob(f"{EARLIER}.*"))
        assert svc.halted(SHARED)
        assert svc.get_account(SHARED)["halted"] is True
        with pytest.raises(ConnectorError) as caught:
            await svc.submit(SHARED, {**BUY, "client_order_id": "s1"}, dry_run=False)
        assert caught.value.code == "CONNECTOR_HALTED"
        svc.resume(SHARED)
        assert not svc.halted(SHARED)
        svc.halt(SHARED, "again")
        assert (root / f"{OWN}.halt").is_file()
        svc.resume(SHARED)
        assert set(svc.send_journal(SHARED).read()) == {"s1"}
        again = await svc.submit(SHARED, {**BUY, "client_order_id": "s1"}, dry_run=False)
        assert again["ack"]["duplicate"] is True
        fills, _ = svc.fill_journal(SHARED).read()
        assert {fill["client_order_id"] for fill in fills} == {"s1"}
        kinds = [item["kind"] for item in trail.read_log(root, "fake-shared", "main")["items"]]
        assert kinds.count("halt") == 2 and kinds.count("resume") == 2


@sync
async def test_the_drift_and_export_readers_find_a_moved_audit(tmp_path: Path) -> None:
    home = tmp_path / "home"
    root = home / "connectors"
    async with two_venues(home) as svc:
        await trade(svc, SHARED, "s1")
    to_earlier_names(root)
    svc = two_venues(home)
    ref = AccountRef.parse(SHARED)
    assert drift.audit_path(home, ref) == svc.audit(SHARED).path == root / f"{OWN}.orders.jsonl"
    assert [row["client_order_id"] for row in OrderAudit(drift.audit_path(home, ref)).read()] == [
        "s1"
    ]
    recent = OrdersSource(root).recent(10, SHARED)
    assert [change[2]["account"] for change in recent] == [SHARED]


@sync
async def test_an_interrupted_move_is_finished_by_the_next_run(tmp_path: Path) -> None:
    home = tmp_path / "home"
    root = home / "connectors"
    async with two_venues(home) as svc:
        await trade(svc, SHARED, "s1")
        svc.halt(SHARED, "drill")
    to_earlier_names(root)
    # Cut after the link of the halt file and before the unlink of its earlier name.
    os.link(root / f"{EARLIER}.halt", root / f"{OWN}.halt")
    (root / f"{EARLIER}.sends.jsonl").rename(root / f"{OWN}.sends.jsonl")

    svc = two_venues(home)
    assert not list(root.glob(f"{EARLIER}.*"))
    assert svc.halted(SHARED)
    assert set(svc.send_journal(SHARED).read()) == {"s1"}


@sync
async def test_two_accounts_with_one_earlier_name_move_nothing(tmp_path: Path) -> None:
    home = tmp_path / "home"
    root = home / "connectors"
    async with two_venues(home) as svc:
        await trade(svc, SHARED, "s1")
        await trade(svc, OTHER, "o1")
    (root / f"{OWN}.sends.jsonl").rename(root / f"{EARLIER}.sends.jsonl")
    before = files(root)

    with pytest.raises(ConnectorConfigError) as caught:
        two_venues(home)
    message = str(caught.value)
    assert f"{EARLIER}.sends.jsonl" in message and SHARED in message and OTHER in message
    assert "No file was changed" in message
    assert caught.value.exit_code == 1
    assert files(root) == before


@sync
async def test_a_taken_new_name_moves_nothing(tmp_path: Path) -> None:
    home = tmp_path / "home"
    root = home / "connectors"
    async with two_venues(home) as svc:
        await trade(svc, SHARED, "s1")
        svc.halt(SHARED, "drill")
    to_earlier_names(root)
    (root / f"{OWN}.halt").write_text('{"at": "2026-11-24T09:00:00Z", "reason": "other"}\n')
    before = files(root)

    with pytest.raises(ConnectorConfigError) as caught:
        two_venues(home)
    assert f"{EARLIER}.halt" in str(caught.value) and f"{OWN}.halt" in str(caught.value)
    assert files(root) == before


@sync
async def test_a_held_account_lock_stops_the_move(tmp_path: Path) -> None:
    home = tmp_path / "home"
    root = home / "connectors"
    async with two_venues(home) as svc:
        await trade(svc, SHARED, "s1")
    to_earlier_names(root)
    before = files(root)
    lock = FileLock(root / "locks" / f"{EARLIER}.lock")
    assert lock.try_acquire()
    try:
        with pytest.raises(RateLimited):
            two_venues(home, lock_wait=0.1)
        assert files(root) == before
    finally:
        lock.release()
    two_venues(home)
    assert not list(root.glob(f"{EARLIER}.*"))


@sync
async def test_files_of_no_account_stay_and_block_adding_that_name(tmp_path: Path) -> None:
    home = tmp_path / "home"
    root = home / "connectors"
    async with two_venues(home) as svc:
        await trade(svc, SHARED, "s1")
        await svc.remove_account(SHARED)
    to_earlier_names(root)
    before = files(root)

    svc = two_venues(home)
    assert files(root) == before
    # Either account that had this earlier name could own them.
    for target in (SHARED, OTHER):
        with pytest.raises(ConnectorConfigError) as caught:
            svc.add_account(target, environment="sandbox", fields=CREDS)
        assert f"{EARLIER}.sends.jsonl" in str(caught.value)
        assert files(root) == before
    svc.add_account("fake:main", environment="sandbox", fields=CREDS)
    assert svc.store.load("fake", "main") is not None


def test_a_sandbox_account_stays_halted_after_the_move(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    venue_double.serve(monkeypatch, venue_double.CLASSES["bybit-sandbox"])
    home = tmp_path / "home"
    root = home / "connectors"
    target = "bybit-sandbox:Desk-1"
    svc = ConnectorService(home, clock=lambda: T0)
    svc.add_account(target, fields=CREDS)
    svc.halt(target, "drill")
    own = account_files.account_stem("bybit-sandbox", "Desk-1")
    assert own == "bybit%2Dsandbox-%44esk%2D1"
    to_earlier_names(root, own, "bybit-sandbox-Desk-1")

    svc = ConnectorService(home, clock=lambda: T0)
    assert svc.halted(target)
    assert (root / f"{own}.halt").is_file() and (root / f"{own}.enc").is_file()
    assert not list(root.glob("bybit-sandbox-Desk-1.*"))


# ---------------------------- the execution journal, doctor record and fake order book move too

#: The suffixes of the files an account gains beside its credentials, halt and journals.
LATER_SUFFIXES = (".exec.jsonl", ".health.json", ".fake.json")
CHECKED = [{"name": "fields", "ok": True}]


def test_the_two_accounts_of_one_earlier_name_have_six_file_names(tmp_path: Path) -> None:
    root = tmp_path / "connectors"
    names = set()
    for cls, account in ((FakeOtpConnector, "main"), (FakeConnector, "otp-main")):
        key = f"{cls.id}:{account}"
        names.add(journal_path(tmp_path, cls.id, account))
        names.add(connector_health.health_path(root, key))
        config = ConnectorConfig(cls.id, account, Environment.SANDBOX)
        names.add(cls(config, root=root).store_path)
    assert {path.name for path in names} == {
        "fake%2Dotp-main.exec.jsonl", "fake%2Dotp-main.health.json", "fake%2Dotp-main.fake.json",
        "fake-otp%2Dmain.exec.jsonl", "fake-otp%2Dmain.health.json", "fake-otp%2Dmain.fake.json",
    }  # fmt: skip
    assert {path.parent for path in names} == {root}
    assert set(LATER_SUFFIXES) < set(account_files.ACCOUNT_SUFFIXES)
    assert account_files.ACCOUNT_SUFFIXES[-1] == ".enc"
    assert journal_path(tmp_path, "fake", "main") == root / "fake-main.exec.jsonl"
    assert connector_health.health_path(root, "fake:main") == root / "fake-main.health.json"
    main = ConnectorConfig("fake", "main", Environment.SANDBOX)
    assert FakeConnector(main, root=root).store_path == root / "fake-main.fake.json"


def booked_venues(home: Path, **kwargs: Any) -> ConnectorService:
    """``two_venues``, with the order book of ``fake-shared`` kept in the home."""
    root = home / "connectors"

    class Booked(FakeSharedHostConnector):
        def __init__(
            self,
            config: ConnectorConfig,
            http: httpx.AsyncClient | None = None,
            clock: Callable[[], datetime] | None = None,
        ) -> None:
            super().__init__(config, http, clock, root=root)

    return ConnectorService(
        home,
        clock=lambda: T0,
        connectors={"fake": MemoryFake, "fake-shared": Booked},
        order_proof=lambda connector_id, cls: None,
        **kwargs,
    )


def plan_row(target: str) -> dict[str, Any]:
    window = Window(T0, T0 + timedelta(minutes=10), timedelta(minutes=5))
    parent = ParentOrder(
        parent_id="p-1",
        account=target,
        symbol="BTCUSDT",
        side=Side.BUY,
        qty=Decimal("0.02"),
        limit_price=None,
        window=window,
        algo="even-slices",
        options={},
    )
    slices = tuple(
        Slice(index, T0 + timedelta(minutes=5 * index), Decimal("0.01"), PriceRule.MARKET, None)
        for index in range(2)
    )
    return plan_document(parent=parent, slices=slices, attempt=1, at=T0, profile="default")


async def every_file(home: Path) -> str:
    """Trade on ``SHARED``, run its doctor record and journal one plan; returns its created_at."""
    root = home / "connectors"
    async with booked_venues(home) as svc:
        await trade(svc, SHARED, "s1")
        created = svc.get_account(SHARED)["created_at"]
    connector_health.record(root, SHARED, created, T0, CHECKED)
    ExecJournal(journal_path(home, "fake-shared", "main")).append(plan_row(SHARED))
    (root / f"{OWN}.fake.json.lock").unlink(missing_ok=True)
    return str(created)


def read_back(home: Path, created: str) -> None:
    """The journal, the doctor record and the order book of ``SHARED`` read under their names."""
    root = home / "connectors"
    rows = ExecJournal(journal_path(home, "fake-shared", "main")).read()
    assert [(row["row"], row["connector"], row["account"]) for row in rows] == [
        ("plan", "fake-shared", "main")
    ]
    assert connector_health.read(root, SHARED, created) == connector_health.Health(T0, True, ())
    config = ConnectorConfig("fake-shared", "main", Environment.SANDBOX)
    venue = FakeSharedHostConnector(config, root=root)
    assert venue.store_path == root / f"{OWN}.fake.json"
    assert list(venue._orders) == ["s1"]


@sync
async def test_the_journal_record_and_book_move_with_the_service_build(tmp_path: Path) -> None:
    home = tmp_path / "home"
    root = home / "connectors"
    created = await every_file(home)
    moved = to_earlier_names(root)
    assert {f"{EARLIER}{suffix}" for suffix in LATER_SUFFIXES} <= set(moved)
    before = files(root)

    booked_venues(home)
    after = files(root)
    assert after == {name.replace(EARLIER, OWN): value for name, value in before.items()}
    read_back(home, created)
    booked_venues(home)
    assert files(root) == after


@sync
async def test_an_interrupted_move_of_the_later_files_is_finished(tmp_path: Path) -> None:
    home = tmp_path / "home"
    root = home / "connectors"
    created = await every_file(home)
    to_earlier_names(root)
    before = files(root)
    # Cut after the link of the journal, and after the whole move of the doctor record.
    os.link(root / f"{EARLIER}.exec.jsonl", root / f"{OWN}.exec.jsonl")
    (root / f"{EARLIER}.health.json").rename(root / f"{OWN}.health.json")

    booked_venues(home)
    assert files(root) == {name.replace(EARLIER, OWN): value for name, value in before.items()}
    read_back(home, created)


@pytest.mark.parametrize("suffix", LATER_SUFFIXES)
@sync
async def test_a_later_file_whose_earlier_name_two_accounts_had_moves_nothing(
    tmp_path: Path, suffix: str
) -> None:
    home = tmp_path / "home"
    root = home / "connectors"
    await every_file(home)
    async with booked_venues(home) as svc:
        await trade(svc, OTHER, "o1")
        # An account whose own files could move: the refusal moves none of them either.
        svc.add_account("fake:Desk-1", environment="sandbox", fields=CREDS)
    connector_health.record(root, "fake:Desk-1", None, T0, CHECKED)
    to_earlier_names(root, "fake-%44esk%2D1", "fake-Desk-1")
    (root / f"{OWN}{suffix}").rename(root / f"{EARLIER}{suffix}")
    before = files(root)

    with pytest.raises(account_files.MoveRefused) as caught:
        booked_venues(home)
    message = str(caught.value)
    assert f"{EARLIER}{suffix}" in message and SHARED in message and OTHER in message
    assert "No file was changed" in message
    assert caught.value.code == "CONNECTOR_CONFIG"
    assert files(root) == before


@sync
async def test_a_journal_whose_plan_row_names_one_of_two_accounts_still_moves_nothing(
    tmp_path: Path,
) -> None:
    """The plan row of a journal is not used to give a name two accounts had to one of them."""
    home = tmp_path / "home"
    root = home / "connectors"
    await every_file(home)
    async with booked_venues(home) as svc:
        await trade(svc, OTHER, "o1")
    (root / f"{OWN}.exec.jsonl").rename(root / f"{EARLIER}.exec.jsonl")
    (plan,) = ExecJournal(root / f"{EARLIER}.exec.jsonl").read()
    assert (plan["connector"], plan["account"]) == ("fake-shared", "main")
    before = files(root)

    with pytest.raises(account_files.MoveRefused):
        booked_venues(home)
    assert files(root) == before


@pytest.mark.parametrize("suffix", LATER_SUFFIXES)
@sync
async def test_a_later_file_under_both_names_moves_nothing(tmp_path: Path, suffix: str) -> None:
    home = tmp_path / "home"
    root = home / "connectors"
    await every_file(home)
    to_earlier_names(root)
    # A half-moved home where a process wrote the new name while the earlier one stayed.
    (root / f"{OWN}{suffix}").write_bytes(b"written under the new name\n")
    before = files(root)

    with pytest.raises(account_files.MoveRefused) as caught:
        booked_venues(home)
    assert f"{EARLIER}{suffix}" in str(caught.value) and f"{OWN}{suffix}" in str(caught.value)
    assert files(root) == before


@sync
async def test_stale_temporary_files_and_folders_of_an_earlier_name_stay(tmp_path: Path) -> None:
    home = tmp_path / "home"
    root = home / "connectors"
    await every_file(home)
    moved = to_earlier_names(root)
    stale = {
        f".{EARLIER}.exec.jsonl.tmp.123.0": b"half a row",
        f".{EARLIER}.health.json.tmp.123.1": b"{",
        f".{EARLIER}.fake.json.tmp.123.2": b"",
        f"{EARLIER}.fake.json.lock": b"",
    }
    for name, data in stale.items():
        (root / name).write_bytes(data)
    (root / f"{EARLIER}.unknown.json").write_bytes(b"{}")
    (root / f"{EARLIER}-folder.health.json").mkdir()
    before = files(root)

    booked_venues(home)
    assert files(root) == {
        (name.replace(EARLIER, OWN) if name in moved else name): value
        for name, value in before.items()
    }
    assert (root / f"{EARLIER}-folder.health.json").is_dir()


# ------------------------------------------------- document changes hold the account lock

T_FIRST = T0 + timedelta(hours=1)
T_SECOND = T0 + timedelta(hours=2)
#: How long the first process holds the lock between its read and its save.
SAVE_HOLD = 1.0


class SlowSaveStore(FileStore):
    """A file store whose first save says so and then waits before it writes.

    A second process that read the document during that wait, outside the lock, would save over
    the first process's change.
    """

    def __init__(self, root: Path, inside: Event) -> None:
        super().__init__(root)
        self._inside = inside

    def save(self, document: AccountDocument) -> None:
        if not self._inside.is_set():
            self._inside.set()
            time.sleep(SAVE_HOLD)
        super().save(document)


def _change(svc: ConnectorService, command: str) -> None:
    if command == "enable":
        svc.enable_live(TARGET, max_order_value="500", max_orders_per_day=3, caps_currency="USDT")
    elif command == "disable":
        svc.disable(TARGET)
    elif command == "halt":
        svc.halt(TARGET, "stop")
    else:

        async def sign_in() -> None:
            async with svc:
                await svc.auth(TARGET)

        asyncio.run(sign_in())


def _change_process(
    home: str,
    book: str,
    command: str,
    first: bool,
    start: Barrier,
    inside: Event,
    results: Queue[tuple[str, str]],
) -> None:
    root = Path(home) / "connectors"
    store = SlowSaveStore(root, inside) if first else FileStore(root)
    at = T_FIRST if first else T_SECOND
    svc = ConnectorService(
        Path(home),
        store=store,
        clock=lambda: at,
        connectors={"fake": venue_class(Path(book))},
        order_proof=lambda connector_id, cls: None,
    )
    start.wait(PROCESS_TIMEOUT)
    if not first:
        inside.wait(PROCESS_TIMEOUT)
    try:
        _change(svc, command)
    except ConnectorError as error:
        results.put((command, error.code))
        return
    results.put((command, "ok"))


def run_two(home: Path, book: Path, first: str, second: str) -> dict[str, str]:
    """``first`` reads and saves slowly under the lock; ``second`` starts inside that window."""
    context = multiprocessing.get_context("spawn")
    start = context.Barrier(2)
    inside = context.Event()
    results: Queue[tuple[str, str]] = context.Queue()
    processes = [
        context.Process(
            target=_change_process,
            args=(str(home), str(book), command, command == first, start, inside, results),
        )
        for command in (first, second)
    ]
    for process in processes:
        process.start()
    try:
        outcomes = dict(results.get(timeout=PROCESS_TIMEOUT) for _ in processes)
        for process in processes:
            process.join(PROCESS_TIMEOUT)
            assert process.exitcode == 0
    finally:
        for process in processes:
            if process.is_alive():
                process.kill()
    return outcomes


@pytest.fixture
def private_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """HOME and VT_HOME of the test and of its processes are the temporary folder."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("VT_HOME", str(tmp_path / "home"))
    return tmp_path


@pytest.mark.parametrize(("first", "second"), [("enable", "disable"), ("disable", "enable")])
def test_two_processes_enable_and_disable_each_keep_their_change(
    private_home: Path, first: str, second: str
) -> None:
    home, book = private_home / "home", private_home / "venue"
    asyncio.run(ready(home, book))
    service(home, book).enable_live(TARGET, max_order_value="100", caps_currency="USDT")

    assert run_two(home, book, first, second) == {first: "ok", second: "ok"}

    document = FileStore(home / "connectors").load("fake", "main")
    assert document is not None
    assert (document.max_order_value, document.max_orders_per_day) == (Decimal("500"), 3)
    assert document.caps_currency == "USDT"
    assert document.live_enabled is (second == "enable")
    assert document.updated_at == T_SECOND
    assert document.authenticated_at == T0


@pytest.mark.parametrize(("first", "second"), [("auth", "halt"), ("halt", "auth")])
def test_two_processes_auth_and_halt_each_keep_their_change(
    private_home: Path, first: str, second: str
) -> None:
    home, book = private_home / "home", private_home / "venue"
    service(home, book).add_account(
        TARGET, environment="sandbox", fields=CREDS, caps_currency="USDT", max_order_value="100"
    )

    assert run_two(home, book, first, second) == {first: "ok", second: "ok"}

    document = FileStore(home / "connectors").load("fake", "main")
    assert document is not None
    signed_in = T_FIRST if first == "auth" else T_SECOND
    assert document.authenticated_at == signed_in
    assert document.session["method"] == "credentials"
    assert document.updated_at == T_SECOND
    assert service(home, book).halted(TARGET)
    events = trail.read_events(trail.events_path(home / "connectors", "fake", "main"))
    assert sorted(event["kind"] for event in events) == ["halt", "sign_in"]


class GatedVenue(LatencyVenue):
    """A venue whose sign-in answers only once the test opens the gate."""

    gate: ClassVar[asyncio.Event]
    asked: ClassVar[asyncio.Event]

    async def auth(self, inputs: dict[str, str]) -> AuthStep | None:
        self.asked.set()
        await self.gate.wait()
        return await super().auth(inputs)


@sync
async def test_auth_does_not_hold_the_lock_across_the_venue_call(tmp_path: Path) -> None:
    home, book = tmp_path / "home", tmp_path / "venue"
    venue = type("Gated", (GatedVenue,), {"book": book, "gate": asyncio.Event()})
    venue.asked = asyncio.Event()
    book.mkdir(parents=True)
    svc = ConnectorService(
        home,
        clock=lambda: T0,
        connectors={"fake": venue},
        order_proof=lambda connector_id, cls: None,
    )
    svc.add_account(TARGET, environment="sandbox", fields=CREDS)
    async with svc:
        signing_in = asyncio.create_task(svc.auth(TARGET))
        await asyncio.wait_for(venue.asked.wait(), 5.0)
        other = FileLock(lock_path(home))
        assert other.try_acquire(), "the lock is held while the venue answers"
        other.release()
        venue.gate.set()
        result = await signing_in
    assert result["authenticated"] is True


class RefreshingVenue(LatencyVenue):
    """A venue whose stored session renews without a person: the sign-in a submit makes."""

    async def refresh(self) -> bool:
        self._mark_authenticated()
        return True


@sync
async def test_a_submit_whose_sign_in_saves_does_not_wait_for_itself(tmp_path: Path) -> None:
    home, book = tmp_path / "home", tmp_path / "venue"
    book.mkdir(parents=True)
    venue = type("Refreshing", (RefreshingVenue,), {"book": book})
    svc = ConnectorService(
        home,
        clock=lambda: T0,
        connectors={"fake": venue},
        order_proof=lambda connector_id, cls: None,
        lock_wait=0.2,
    )
    svc.add_account(
        TARGET, environment="sandbox", fields=CREDS, caps_currency="USDT", max_order_value="1000"
    )
    async with svc:
        result = await svc.submit(TARGET, BUY, dry_run=False)
    assert result["ack"]["duplicate"] is False
    document = svc.store.load("fake", "main")
    assert document is not None and document.session["method"] == "refresh"
    assert venue_log(book) == ["submit c1", "submitted c1"]
