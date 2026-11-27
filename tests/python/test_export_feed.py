"""Spec 38 section 4.2: the feed hub over fake sources, a fake clock and no sleep."""

from __future__ import annotations

import asyncio
import logging
import re
import threading
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from vector_trading.services.export import Feed
from vector_trading.services.export.events import Change, ExportEvent
from vector_trading.services.export.feed import OVERFLOW, Marker, Subscription

T0 = datetime(2026, 11, 27, 9, 0, tzinfo=UTC)
BOOT = "a1b2c3"


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now


class FakeSource:
    """Returns its queued batches one per poll; records each poll time."""

    def __init__(self, topic: str, kind: str, interval_s: float = 1.0) -> None:
        self.topic = topic
        self.kind = kind
        self.interval_s = interval_s
        self.batches: list[list[Change]] = []
        self.polls: list[datetime] = []
        self.state: list[Change] = []

    def add(self, *names: str) -> None:
        self.batches.append(
            [(self.kind, "2026-11-27T09:00:00Z", {"symbol": name}) for name in names]
        )

    def poll(self, now: datetime) -> list[Change]:
        self.polls.append(now)
        return self.batches.pop(0) if self.batches else []

    def recent(self, limit: int, account: str | None) -> list[Change]:
        return []

    def snapshot(self) -> list[Change]:
        return list(self.state)


class Broken(FakeSource):
    def poll(self, now: datetime) -> list[Change]:
        self.polls.append(now)
        raise ValueError("secret-in-the-message")

    def snapshot(self) -> list[Change]:
        raise OSError("secret-in-the-message")


def _run(main: Callable[[], Coroutine[Any, Any, None]]) -> None:
    asyncio.run(main())


def _feed(*sources: FakeSource, **kwargs: Any) -> tuple[Feed, Clock]:
    clock = Clock()
    return Feed(sources, clock=clock, boot=BOOT, **kwargs), clock


def _orders() -> FakeSource:
    return FakeSource("orders", "order.submit")


def _drain(sub: Subscription) -> list[ExportEvent | Marker]:
    items: list[ExportEvent | Marker] = []
    while not sub.queue.empty():
        items.append(sub.queue.get_nowait())
    return items


def _ids(items: list[ExportEvent | Marker]) -> list[str]:
    return [item.id if isinstance(item, ExportEvent) else item.value for item in items]


async def _settle() -> None:
    """Let the callbacks the feed scheduled with ``call_soon_threadsafe`` run."""
    for _ in range(3):
        await asyncio.sleep(0)


def test_default_boot_is_six_hex_characters() -> None:
    assert re.fullmatch(r"[0-9a-f]{6}", Feed([]).boot)


def test_ids_count_from_one_with_the_boot_prefix() -> None:
    orders = _orders()
    feed, clock = _feed(orders)
    orders.add("A", "B")
    orders.add("C")
    feed.poll_once()
    clock.now += timedelta(seconds=1)
    feed.poll_once()
    events = feed.recent("orders", 10)
    assert [event.id for event in events] == ["a1b2c3-1", "a1b2c3-2", "a1b2c3-3"]
    assert [event.data["symbol"] for event in events] == ["A", "B", "C"]
    assert {event.topic for event in events} == {"orders"}


def test_sources_are_polled_only_when_due() -> None:
    fast = _orders()
    slow = FakeSource("runs", "run.created", interval_s=2.0)
    feed, clock = _feed(fast, slow)
    for _ in range(5):
        feed.poll_once()
        clock.now += timedelta(seconds=0.5)
    assert fast.polls == [T0, T0 + timedelta(seconds=1), T0 + timedelta(seconds=2)]
    assert slow.polls == [T0, T0 + timedelta(seconds=2)]


def test_subscribers_get_only_their_topics() -> None:
    async def main() -> None:
        orders = _orders()
        runs = FakeSource("runs", "run.created")
        feed, _ = _feed(orders, runs)
        sub = feed.subscribe(["runs"], None, asyncio.get_running_loop())
        assert (sub.resumed, sub.reset, sub.overflowed) == (False, False, False)
        orders.add("A")
        runs.batches.append([("run.created", "2026-11-27T09:00:00Z", {"id": "r-1"})])
        feed.poll_once()
        await _settle()
        items = _drain(sub)
        assert _ids(items) == ["a1b2c3-2"]
        assert isinstance(items[0], ExportEvent)
        assert items[0].data == {"id": "r-1"}

    _run(main)


def test_resume_replays_later_matching_events() -> None:
    async def main() -> None:
        orders = _orders()
        runs = FakeSource("runs", "run.created")
        feed, _ = _feed(orders, runs)
        orders.add("A", "B", "C")
        runs.batches.append([("run.created", "2026-11-27T09:00:00Z", {"id": "r-1"})])
        feed.poll_once()
        sub = feed.subscribe(["orders"], "a1b2c3-1", asyncio.get_running_loop())
        assert (sub.resumed, sub.reset) == (True, False)
        assert _ids(_drain(sub)) == ["a1b2c3-2", "a1b2c3-3"]
        newest = feed.subscribe(["orders", "runs"], "a1b2c3-4", asyncio.get_running_loop())
        assert (newest.resumed, newest.reset) == (True, False)
        assert _drain(newest) == []

    _run(main)


@pytest.mark.parametrize(
    "last_event_id",
    [
        "ffffff-2",
        "a1b2c3-1",
        "a1b2c3-99",
        "garbage",
        "a1b2c3-",
        "a1b2c3-0",
        "a1b2c3-02",
        "a1b2c3-1-2",
        "-3",
        "a1b2c3-" + "9" * 40,
    ],
)
def test_reset_for_another_boot_an_old_or_a_malformed_id(last_event_id: str) -> None:
    async def main() -> None:
        orders = _orders()
        feed, _ = _feed(orders, ring_size=2)
        orders.add("A", "B", "C")
        feed.poll_once()
        sub = feed.subscribe(["orders"], last_event_id, asyncio.get_running_loop())
        assert (sub.resumed, sub.reset) == (False, True)
        assert _drain(sub) == []

    _run(main)


def test_the_ring_keeps_the_newest_events() -> None:
    orders = _orders()
    feed, _ = _feed(orders, ring_size=2)
    orders.add("A", "B", "C")
    feed.poll_once()
    assert [event.id for event in feed.recent("orders", 10)] == ["a1b2c3-2", "a1b2c3-3"]


def test_a_subscriber_too_far_behind_reads_overflow_and_nothing_more() -> None:
    async def main() -> None:
        orders = _orders()
        feed, clock = _feed(orders, queue_size=3)
        sub = feed.subscribe(["orders"], None, asyncio.get_running_loop())
        orders.add("A", "B", "C", "D", "E")
        feed.poll_once()
        await _settle()
        assert sub.overflowed
        orders.add("F")
        clock.now += timedelta(seconds=1)
        feed.poll_once()
        await _settle()
        items = _drain(sub)
        assert _ids(items) == ["a1b2c3-1", "a1b2c3-2", "a1b2c3-3", "overflow"]
        assert items[-1] is OVERFLOW

    _run(main)


def test_a_raising_source_does_not_stop_the_others(caplog: pytest.LogCaptureFixture) -> None:
    broken = Broken("runs", "run.created")
    orders = _orders()
    feed, clock = _feed(broken, orders)
    caplog.set_level(logging.WARNING, logger="vector_trading.services.export.feed")
    for name in ("A", "B"):
        orders.add(name)
        feed.poll_once()
        clock.now += timedelta(seconds=1)
    assert len(broken.polls) == 2
    assert [event.data["symbol"] for event in feed.recent("orders", 10)] == ["A", "B"]
    assert [record.getMessage() for record in caplog.records] == [
        "export source runs failed: ValueError"
    ]
    assert "secret-in-the-message" not in caplog.text


def test_snapshot_events_have_the_empty_id() -> None:
    orders = _orders()
    broken = Broken("runs", "run.created")
    accounts = FakeSource("accounts", "account.snapshot")
    accounts.state = [
        ("account.snapshot", "2026-11-27T09:00:00Z", {"account": "fake:main", "note": "x"})
    ]
    orders.state = [("order.submit", "2026-11-27T09:00:00Z", {"symbol": "A"})]
    feed, _ = _feed(orders, broken, accounts)
    events = feed.snapshot(["accounts", "runs"])
    assert [event.to_dict() for event in events] == [
        {
            "id": "",
            "topic": "accounts",
            "kind": "account.snapshot",
            "at": "2026-11-27T09:00:00Z",
            "data": {"account": "fake:main"},
        }
    ]
    assert feed.recent("accounts", 10) == []


def test_recent_is_oldest_first_limited_and_pages_after_an_id() -> None:
    orders = _orders()
    runs = FakeSource("runs", "run.created")
    feed, _ = _feed(orders, runs)
    orders.add("A", "B", "C", "D")
    runs.batches.append([("run.created", "2026-11-27T09:00:00Z", {"id": "r-1"})])
    feed.poll_once()

    def ids(events: list[ExportEvent]) -> list[str]:
        return [event.id for event in events]

    assert ids(feed.recent("orders", 2)) == ["a1b2c3-3", "a1b2c3-4"]
    assert ids(feed.recent("orders", 2, after_id="a1b2c3-1")) == ["a1b2c3-2", "a1b2c3-3"]
    assert ids(feed.recent("orders", 10, after_id="a1b2c3-4")) == []
    assert ids(feed.recent("orders", 2, after_id="ffffff-9")) == ["a1b2c3-1", "a1b2c3-2"]
    assert ids(feed.recent(["orders", "runs"], 2)) == ["a1b2c3-4", "a1b2c3-5"]
    assert ids(feed.recent("runs", 10)) == ["a1b2c3-5"]
    assert feed.recent("orders", 0) == []


def test_a_change_outside_the_topic_table_is_dropped_and_gets_no_id() -> None:
    orders = _orders()
    feed, _ = _feed(orders)
    orders.batches.append(
        [
            ("order.amend", "2026-11-27T09:00:00Z", {"symbol": "X"}),
            ("order.submit", "2026-11-27T09:00:00Z", {"symbol": "A", "note": "free text"}),
        ]
    )
    feed.poll_once()
    (event,) = feed.recent("orders", 10)
    assert (event.id, event.data) == ("a1b2c3-1", {"symbol": "A"})
    assert feed.dropped == 1


def test_unsubscribe_stops_delivery() -> None:
    async def main() -> None:
        orders = _orders()
        feed, _ = _feed(orders)
        sub = feed.subscribe(["orders"], None, asyncio.get_running_loop())
        feed.unsubscribe(sub)
        feed.unsubscribe(sub)
        orders.add("A")
        feed.poll_once()
        await _settle()
        assert _drain(sub) == []

    _run(main)


def test_a_subscriber_on_a_closed_loop_is_dropped() -> None:
    orders = _orders()
    feed, clock = _feed(orders)
    loop = asyncio.new_event_loop()
    stale = feed.subscribe(["orders"], None, loop)
    loop.close()
    orders.add("A")
    feed.poll_once()
    assert stale.closed

    async def main() -> None:
        sub = feed.subscribe(["orders"], None, asyncio.get_running_loop())
        orders.add("B")
        clock.now += timedelta(seconds=1)
        feed.poll_once()
        await _settle()
        assert _ids(_drain(sub)) == ["a1b2c3-2"]

    _run(main)


def test_the_thread_delivers_and_stops() -> None:
    async def main() -> None:
        orders = _orders()
        feed, _ = _feed(orders)
        sub = feed.subscribe(["orders"], None, asyncio.get_running_loop())
        orders.add("A")
        feed.ensure_started()
        feed.ensure_started()
        threads = [item for item in threading.enumerate() if item.name == "vt-export-feed"]
        assert len(threads) == 1
        assert threads[0].daemon
        item = await asyncio.wait_for(sub.queue.get(), timeout=10)
        assert isinstance(item, ExportEvent)
        assert item.id == "a1b2c3-1"
        await asyncio.to_thread(feed.stop)
        assert not threads[0].is_alive()
        feed.ensure_started()
        assert not any(item.name == "vt-export-feed" for item in threading.enumerate())

    _run(main)


def test_stop_without_start_returns() -> None:
    feed, _ = _feed(_orders())
    feed.stop()
    feed.ensure_started()
    assert not any(item.name == "vt-export-feed" for item in threading.enumerate())
