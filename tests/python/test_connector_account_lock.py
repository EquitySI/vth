"""Submit and cancel on one account run one after the other across services and processes."""

from __future__ import annotations

import asyncio
import functools
import multiprocessing
import os
import stat
import time
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime
from multiprocessing.queues import Queue
from multiprocessing.synchronize import Barrier, Event
from pathlib import Path
from typing import Any, ClassVar

import httpx
import pytest

from vector_trading.connectors.errors import ConnectorError, ConstraintViolation, RateLimited
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import ConnectorConfig, OrderAck, OrderRequest
from vector_trading.connectors.service import ConnectorService
from vector_trading.services.bots._lock import FileLock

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
        home, clock=lambda: T0, connectors={"fake": venue_class(book)}, **kwargs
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
