"""A submit whose caller has left is refused up to the point of no return (CAP-05).

The service-level side of ``tests/api/test_connector_disconnect.py``: the ``gone`` predicate is a
``threading.Event`` the test sets, and every wait is on an event or a lock state, never a sleep.
"""

from __future__ import annotations

import asyncio
import functools
import threading
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar

import httpx
import pytest

from vector_trading.connectors.caller import _abandon, queue
from vector_trading.connectors.errors import CallerGone
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import ConnectorConfig, Instrument, OrderAck, OrderRequest
from vector_trading.connectors.service import ConnectorService
from vector_trading.services.bots._lock import FileLock

T0 = datetime(2026, 11, 24, 9, 0, tzinfo=UTC)
CREDS = {"api_key": "public-key-1234", "api_secret": "secret-value-1234"}
TARGET = "fake:main"
LIMIT = {
    "client_order_id": "c1",
    "symbol": "BTCUSDT",
    "side": "BUY",
    "type": "LIMIT",
    "qty": "0.01",
    "limit_price": "30000",
}
DEADLINE = 15.0


class StepVenue(FakeConnector):
    """The fake venue on one book; ``hooks`` maps ``instrument`` or ``submit`` to a callback run
    when the call starts (the submit hook runs after the id is handed over, as on the wire)."""

    book: ClassVar[Path]
    hooks: ClassVar[dict[str, Callable[[], Any]]]
    sent: ClassVar[list[str]]

    def __init__(
        self,
        config: ConnectorConfig,
        http: httpx.AsyncClient | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        super().__init__(config, http, clock, root=self.book)

    async def _hook(self, step: str) -> None:
        hook = self.hooks.get(step)
        if hook is not None:
            outcome = hook()
            if asyncio.iscoroutine(outcome):
                await outcome

    async def instrument(self, symbol: str) -> Instrument:
        await self._hook("instrument")
        return await super().instrument(symbol)

    async def submit(self, order: OrderRequest) -> OrderAck:
        self.sent.append(order.client_order_id)
        await self._hook("submit")
        return await super().submit(order)


def venue(book: Path, **hooks: Callable[[], Any]) -> type[StepVenue]:
    book.mkdir(parents=True, exist_ok=True)
    return type("Step", (StepVenue,), {"book": book, "hooks": dict(hooks), "sent": []})


async def ready(home: Path, cls: type[StepVenue]) -> ConnectorService:
    svc = ConnectorService(
        home,
        clock=lambda: T0,
        connectors={"fake": cls},
        order_proof=lambda connector_id, cls: None,
        lock_wait=60.0,
    )
    svc.add_account(TARGET, environment="sandbox", fields=CREDS, caps_currency="USDT")
    svc.enable_live(TARGET, max_order_value="1000000", caps_currency="USDT")
    await svc.auth(TARGET)
    return svc


def order(order_id: str) -> dict[str, str]:
    return {**LIMIT, "client_order_id": order_id}


def rows(svc: ConnectorService, order_id: str) -> list[dict[str, Any]]:
    return [row for row in svc.audit(TARGET).read() if row["client_order_id"] == order_id]


def journal(svc: ConnectorService) -> list[str]:
    path = svc.send_journal(TARGET).path
    if not path.exists():
        return []
    return [
        line.split('"client_order_id":"')[1].split('"')[0] for line in path.read_text().splitlines()
    ]


def file_lock(home: Path) -> FileLock:
    return FileLock(home / "connectors" / "locks" / "fake-main.lock")


def assert_refused(svc: ConnectorService, cls: type[StepVenue], order_id: str) -> dict[str, Any]:
    [row] = rows(svc, order_id)
    assert row["sent"] is False
    assert row["error"]["code"] == "CANCELLED"
    assert order_id not in cls.sent
    assert order_id not in journal(svc)
    return row


def sync(func: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> None:
        asyncio.run(func(*args, **kwargs))

    return wrapper


async def wait_for(check: Callable[[], bool]) -> None:
    async with asyncio.timeout(DEADLINE):
        while not check():
            await asyncio.sleep(0)


@sync
async def test_a_caller_gone_before_the_call_sends_nothing(tmp_path: Path) -> None:
    cls = venue(tmp_path / "book")
    async with await ready(tmp_path / "home", cls) as svc:
        with pytest.raises(CallerGone) as caught:
            await svc.submit(TARGET, order("c1"), dry_run=False, abandoned=lambda: True)
        assert caught.value.code == "CANCELLED"
        assert caught.value.details == {"client_order_id": "c1"}
        row = assert_refused(svc, cls, "c1")
        assert row["risk"]["checks"] == []
        # The id is free: the same order from a caller that stays sends once.
        result = await svc.submit(TARGET, order("c1"), dry_run=False, abandoned=lambda: False)
        assert result["ack"]["duplicate"] is False
        assert cls.sent == ["c1"]


@sync
async def test_a_dry_run_whose_caller_left_is_refused_too(tmp_path: Path) -> None:
    cls = venue(tmp_path / "book")
    async with await ready(tmp_path / "home", cls) as svc:
        with pytest.raises(CallerGone):
            await svc.submit(TARGET, order("d1"), abandoned=lambda: True)
        [row] = rows(svc, "d1")
        assert row["dry_run"] is True
        assert row["sent"] is False


@sync
async def test_a_caller_gone_in_the_process_queue_leaves_it(tmp_path: Path) -> None:
    gone = threading.Event()
    release = asyncio.Event()
    entered = asyncio.Event()

    async def hold() -> None:
        entered.set()
        await release.wait()

    cls = venue(tmp_path / "book", submit=hold)
    async with await ready(tmp_path / "home", cls) as svc:
        first = asyncio.ensure_future(svc.submit(TARGET, order("a1"), dry_run=False))
        await entered.wait()
        waiting = asyncio.ensure_future(
            svc.submit(TARGET, order("c2"), dry_run=False, abandoned=gone.is_set)
        )
        third = asyncio.ensure_future(svc.submit(TARGET, order("a3"), dry_run=False))
        await asyncio.sleep(0)
        gone.set()
        with pytest.raises(CallerGone):
            await waiting
        assert not first.done()
        release.set()
        assert (await first)["ack"]["duplicate"] is False
        assert (await third)["ack"]["duplicate"] is False
        assert_refused(svc, cls, "c2")
        assert cls.sent == ["a1", "a3"]
        assert not svc._lock(TARGET).locked()


@sync
async def test_a_caller_gone_while_the_file_lock_is_held_elsewhere(tmp_path: Path) -> None:
    home = tmp_path / "home"
    gone = threading.Event()
    cls = venue(tmp_path / "book")
    async with await ready(home, cls) as svc:
        other = file_lock(home)
        assert other.try_acquire()
        try:
            waiting = asyncio.ensure_future(
                svc.submit(TARGET, order("c3"), dry_run=False, abandoned=gone.is_set)
            )
            await asyncio.sleep(0)
            gone.set()
            with pytest.raises(CallerGone):
                await waiting
        finally:
            other.release()
        assert_refused(svc, cls, "c3")
        assert not svc._lock(TARGET).locked()
        assert file_lock(home).try_acquire()


@sync
async def test_a_caller_gone_during_a_venue_read_is_refused_before_the_journal(
    tmp_path: Path,
) -> None:
    gone = threading.Event()
    cls = venue(tmp_path / "book", instrument=gone.set)
    async with await ready(tmp_path / "home", cls) as svc:
        with pytest.raises(CallerGone):
            await svc.submit(TARGET, order("c4"), dry_run=False, abandoned=gone.is_set)
        row = assert_refused(svc, cls, "c4")
        assert row["risk"]["ok"] is True
        assert [check["name"] for check in row["risk"]["checks"]][-1] == "order_value"


@sync
async def test_a_caller_gone_after_the_send_started_gets_the_send(tmp_path: Path) -> None:
    gone = threading.Event()
    cls = venue(tmp_path / "book", submit=gone.set)
    async with await ready(tmp_path / "home", cls) as svc:
        result = await svc.submit(TARGET, order("c5"), dry_run=False, abandoned=gone.is_set)
        assert result["ack"]["status"] == "NEW"
        [row] = rows(svc, "c5")
        assert row["sent"] is True
        assert journal(svc) == ["c5"]
        again = await svc.submit(TARGET, order("c5"), dry_run=False)
        assert again["ack"]["duplicate"] is True
        assert cls.sent == ["c5"]


@sync
async def test_the_service_default_applies_to_every_submit(tmp_path: Path) -> None:
    home = tmp_path / "home"
    cls = venue(tmp_path / "book")
    async with await ready(home, cls):
        pass
    async with ConnectorService(
        home,
        clock=lambda: T0,
        connectors={"fake": cls},
        order_proof=lambda connector_id, cls: None,
        abandoned=lambda: True,
    ) as svc:
        with pytest.raises(CallerGone):
            await svc.submit(TARGET, order("c6"), dry_run=False)
    assert cls.sent == []


@sync
async def test_a_cancel_runs_whatever_the_service_default_says(tmp_path: Path) -> None:
    home = tmp_path / "home"
    cls = venue(tmp_path / "book")
    async with await ready(home, cls) as svc:
        await svc.submit(TARGET, order("c7"), dry_run=False)
    async with ConnectorService(
        home,
        clock=lambda: T0,
        connectors={"fake": cls},
        order_proof=lambda connector_id, cls: None,
        abandoned=lambda: True,
    ) as svc:
        done = await svc.cancel(TARGET, "c7")
        assert done["canceled"] is True


@sync
async def test_queue_cancelled_while_waiting_holds_nothing() -> None:
    lock = asyncio.Lock()
    await lock.acquire()
    waiter = asyncio.ensure_future(queue(lock, lambda: False))
    await asyncio.sleep(0)
    waiter.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiter
    lock.release()
    await wait_for(lambda: not lock.locked())
    assert await queue(lock, lambda: False) is True
    lock.release()


@sync
async def test_queue_that_wins_as_its_caller_leaves_gives_the_lock_back() -> None:
    lock = asyncio.Lock()
    await lock.acquire()
    gone = threading.Event()
    reads = 0

    def leaves_after_release() -> bool:
        nonlocal reads
        reads += 1
        if reads == 2:
            # The holder releases in the same moment the caller is found gone.
            lock.release()
            gone.set()
        return gone.is_set()

    assert await queue(lock, leaves_after_release) is False
    # Nothing is left holding or queued: the next caller takes the lock at once.
    async with asyncio.timeout(DEADLINE):
        await lock.acquire()
    lock.release()
    await wait_for(lambda: not lock.locked())


@sync
async def test_an_acquire_that_already_won_is_released_on_abandon() -> None:
    lock = asyncio.Lock()
    acquire = asyncio.ensure_future(lock.acquire())
    await acquire
    assert lock.locked()
    _abandon(lock, acquire)
    await wait_for(lambda: not lock.locked())
