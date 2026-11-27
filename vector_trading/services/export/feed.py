"""The change feed of the export (Spec 38 section 4.2).

One daemon thread polls each due source, numbers its changes ``<boot>-<seq>``, keeps the last
events in a ring and hands each to the async subscribers of its topic. Nothing is persisted. One
lock guards the ring, the sequence and the subscribers; sources are polled outside it.
"""

from __future__ import annotations

import asyncio
import logging
import re
import secrets
import threading
from collections import deque
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from typing import Final, Protocol

from vector_trading.services.export.events import Change, ExportEvent, event_from_change

__all__ = ["OVERFLOW", "WAKE_S", "Feed", "Marker", "Source", "Subscription", "utc_now"]

logger = logging.getLogger(__name__)

#: How often the feed thread wakes to poll the sources that are due.
WAKE_S: Final = 0.25
_JOIN_S: Final = 2.0
_ID: Final = re.compile(r"(?P<boot>[0-9a-zA-Z]+)-(?P<seq>[1-9][0-9]{0,18})")


def utc_now() -> datetime:
    """Wall-clock UTC; tests pass a fake clock."""
    return datetime.now(UTC)


class Source(Protocol):
    """A read-only poller of one durable store (``services/export/sources.py``)."""

    topic: str
    interval_s: float

    def poll(self, now: datetime) -> list[Change]:
        """The changes since the previous poll."""
        ...

    def recent(self, limit: int, account: str | None) -> list[Change]:
        """The newest rows of the store, oldest first."""
        ...

    def snapshot(self) -> list[Change]:
        """The current state, sent on connect without an id."""
        ...


class Marker(Enum):
    """A control item in a subscriber's queue."""

    OVERFLOW = "overflow"


#: Read after the queued events by a subscriber that fell too far behind; nothing follows it.
OVERFLOW: Final = Marker.OVERFLOW


@dataclass(eq=False)
class Subscription:
    """One consumer: its queue, its topics and how its ``Last-Event-ID`` was taken."""

    queue: asyncio.Queue[ExportEvent | Marker]
    topics: frozenset[str]
    loop: asyncio.AbstractEventLoop
    limit: int
    resumed: bool = False
    reset: bool = False
    overflowed: bool = False
    closed: bool = field(default=False, repr=False)

    def offer(self, event: ExportEvent) -> None:
        """Queue ``event`` on the loop's thread; the ``limit``-th unread event overflows."""
        if self.overflowed or self.closed:
            return
        if self.queue.qsize() >= self.limit:
            self.overflowed = True
            self.queue.put_nowait(OVERFLOW)
            return
        self.queue.put_nowait(event)


class Feed:
    """The hub between the sources and the export streams; built in the lifespan, started lazily."""

    def __init__(
        self,
        sources: Sequence[Source],
        clock: Callable[[], datetime] = utc_now,
        ring_size: int = 1000,
        queue_size: int = 1000,
        boot: str | None = None,
    ) -> None:
        self.sources = tuple(sources)
        self.boot = secrets.token_hex(3) if boot is None else boot
        self.dropped = 0
        self._clock = clock
        self._queue_size = queue_size
        self._ring: deque[tuple[int, ExportEvent]] = deque(maxlen=ring_size)
        self._seq = 0
        self._subscribers: list[Subscription] = []
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_poll: list[datetime | None] = [None] * len(self.sources)
        self._logged: set[int] = set()

    # ----------------------------------------------------------------------------- thread

    def ensure_started(self) -> None:
        """Start the ``vt-export-feed`` thread once; later calls and calls after ``stop`` do
        nothing."""
        with self._lock:
            if self._thread is not None or self._stop.is_set():
                return
            self._thread = threading.Thread(target=self._run, name="vt-export-feed", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        """Stop the thread and wait for it up to 2 s."""
        self._stop.set()
        thread = self._thread
        if thread is not None:
            thread.join(_JOIN_S)

    def _run(self) -> None:
        while not self._stop.is_set():
            self.poll_once()
            self._stop.wait(WAKE_S)

    def poll_once(self) -> None:
        """One wake of the thread: poll each due source and publish what it returns."""
        now = self._clock()
        for index, source in enumerate(self.sources):
            last = self._last_poll[index]
            if last is not None and (now - last).total_seconds() < source.interval_s:
                continue
            self._last_poll[index] = now
            try:
                changes = source.poll(now)
            except Exception as exc:
                self._log_once(index, source, exc)
                continue
            self._publish(source.topic, changes)

    def _log_once(self, index: int, source: Source, exc: Exception) -> None:
        if index in self._logged:
            return
        self._logged.add(index)
        logger.warning("export source %s failed: %s", source.topic, type(exc).__name__)

    def _publish(self, topic: str, changes: Iterable[Change]) -> None:
        with self._lock:
            for change in changes:
                event = event_from_change(f"{self.boot}-{self._seq + 1}", topic, change)
                if event is None:
                    self.dropped += 1
                    continue
                self._seq += 1
                self._ring.append((self._seq, event))
                for sub in self._subscribers:
                    if topic in sub.topics and not (sub.overflowed or sub.closed):
                        self._deliver(sub, event)
            self._subscribers = [sub for sub in self._subscribers if not sub.closed]

    @staticmethod
    def _deliver(sub: Subscription, event: ExportEvent) -> None:
        try:
            sub.loop.call_soon_threadsafe(sub.offer, event)
        except RuntimeError:
            sub.closed = True

    # ------------------------------------------------------------------------ subscribers

    def subscribe(
        self,
        topics: Iterable[str],
        last_event_id: str | None,
        loop: asyncio.AbstractEventLoop,
    ) -> Subscription:
        """A new subscriber of ``topics``; call it on ``loop``'s thread.

        A ``last_event_id`` of this boot still in the ring queues the later matching events
        (``resumed``); a malformed one, one of another boot or one older than the ring sets
        ``reset``.
        """
        sub = Subscription(
            queue=asyncio.Queue(maxsize=self._queue_size + 1),
            topics=frozenset(topics),
            loop=loop,
            limit=self._queue_size,
        )
        with self._lock:
            if last_event_id:
                after = self._ring_seq(last_event_id)
                if after is None:
                    sub.reset = True
                else:
                    sub.resumed = True
                    for seq, event in self._ring:
                        if seq > after and event.topic in sub.topics:
                            sub.offer(event)
            self._subscribers.append(sub)
        return sub

    def unsubscribe(self, sub: Subscription) -> None:
        """Remove ``sub``; nothing more is queued for it."""
        with self._lock:
            sub.closed = True
            self._subscribers = [item for item in self._subscribers if item is not sub]

    def _parse(self, event_id: str) -> int | None:
        """The sequence of an id of this boot, or ``None``."""
        match = _ID.fullmatch(event_id)
        if match is None or match["boot"] != self.boot:
            return None
        return int(match["seq"])

    def _ring_seq(self, event_id: str) -> int | None:
        """The sequence of an id of this boot that is still in the ring, or ``None``."""
        seq = self._parse(event_id)
        if seq is None or not self._ring or not self._ring[0][0] <= seq <= self._ring[-1][0]:
            return None
        return seq

    # ----------------------------------------------------------------------------- reads

    def recent(
        self, topic: str | Iterable[str], limit: int, after_id: str | None = None
    ) -> list[ExportEvent]:
        """Ring events of ``topic`` (one name or several), oldest first, at most ``limit``.

        Without ``after_id`` these are the newest; with one, the first after it. An ``after_id``
        that is not of this boot, or older than the ring, starts at the oldest kept event.
        """
        topics = frozenset((topic,) if isinstance(topic, str) else topic)
        if limit <= 0:
            return []
        with self._lock:
            matching = [(seq, event) for seq, event in self._ring if event.topic in topics]
            after = None if after_id is None else (self._parse(after_id) or 0)
        if after is None:
            return [event for _, event in matching[-limit:]]
        return [event for seq, event in matching if seq > after][:limit]

    def snapshot(self, topics: Iterable[str]) -> list[ExportEvent]:
        """The current state of the sources of ``topics``, each event with the id ``""``."""
        wanted = frozenset(topics)
        events: list[ExportEvent] = []
        for index, source in enumerate(self.sources):
            if source.topic not in wanted:
                continue
            try:
                changes = source.snapshot()
            except Exception as exc:
                self._log_once(index, source, exc)
                continue
            for change in changes:
                event = event_from_change("", source.topic, change)
                if event is not None:
                    events.append(event)
        return events
