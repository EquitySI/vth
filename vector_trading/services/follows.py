"""The datasets a person follows, and the supervisor that keeps their feeds running (Spec 27
section 4.2).

The follow list is ``<data dir>/.follows/list.json``. Nothing is on it until a person puts a
dataset there (``vth data follow <dataset>`` or the Follow switch of the Datasets page), and it
survives a restart. :class:`FollowSupervisor` runs inside ``vth serve``: it starts one feed for
each followed dataset, starts a feed that ended again after a growing pause, and writes what each
feed is doing to ``status.json``, which ``vth data follow --list`` reads from another process.
One server at a time supervises a home: it holds ``supervisor.lock``.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from vector_trading import _core
from vector_trading.errors import ConfigError, DataError
from vector_trading.services import data as data_service
from vector_trading.services import data_cache
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.jobs import TERMINAL, Job
from vector_trading.services.settings import Settings

log = logging.getLogger(__name__)

FOLDER = ".follows"
SCHEMA = "vt.follows.v1"
#: The pause before an ended feed starts again: doubled at each failure in a row, never over
#: ``MAX_PAUSE``. The first one is the least pause between two polls of a source.
FIRST_PAUSE, MAX_PAUSE = 15.0, 300.0
#: A feed that ran this long was healthy: its next failure counts as the first one again.
HEALTHY_AFTER = 600.0
#: How often the supervisor reads the list and looks at the feeds. It sends nothing.
TICK = 1.0


# ---- the list ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Follow:
    dataset: str
    since: str  # when the person turned it on, UTC


def _folder(settings: Settings) -> Path:
    return settings.data_dir / FOLDER


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _stamp(at: datetime) -> str:
    return at.strftime("%Y-%m-%dT%H:%M:%SZ")


def followed(settings: Settings) -> list[Follow]:
    """The follow list by dataset id; empty on a home where nobody followed anything."""
    path = _folder(settings) / "list.json"
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except ValueError as exc:
        raise ConfigError(f"the follow list {path} is not valid JSON ({exc}).") from exc
    try:
        if document["schema"] != SCHEMA:
            raise ValueError(f"schema is {document['schema']!r}, not {SCHEMA}")
        items = [Follow(str(item["dataset"]), str(item["since"])) for item in document["items"]]
    except (KeyError, TypeError, ValueError) as exc:
        raise ConfigError(f"the follow list {path} cannot be read ({exc}).") from exc
    return sorted(items, key=lambda item: item.dataset)


@contextmanager
def _editing(settings: Settings) -> Iterator[dict[str, Follow]]:
    """The list to change, under its lock; it is written when the change made a difference."""
    folder = _folder(settings)
    folder.mkdir(parents=True, exist_ok=True)
    with _core.FileLock(str(folder / "list.lock"), 10.0):
        items = {item.dataset: item for item in followed(settings)}
        before = dict(items)
        yield items
        if items != before:
            rows = [{"dataset": f.dataset, "since": f.since} for f in items.values()]
            rows.sort(key=lambda row: row["dataset"])
            text = json.dumps({"schema": SCHEMA, "items": rows}, indent=1)
            data_service.write_text_atomic(folder / "list.json", text + "\n")


def _held(settings: Settings, dataset_id: str) -> bool:
    return (settings.data_dir / f"{dataset_id}.parquet").is_file()


def follow(settings: Settings, dataset_id: str, now: datetime | None = None) -> bool:
    """Put a downloaded dataset on the list; ``False`` when it was there. Refuses one that no
    feed could keep current. A person's own action calls this, nothing else does."""
    from vector_trading.services import downloads

    if not data_service.ID_RE.match(dataset_id):
        raise ConfigError(f"dataset id '{dataset_id}' is invalid.")
    if not _held(settings, dataset_id):
        raise DataError(
            f"dataset '{dataset_id}' is not downloaded. Download it first with "
            "`vth data download`, then follow it."
        )
    downloads.check_live(settings, dataset_id)
    with _editing(settings) as items:
        if dataset_id in items:
            return False
        items[dataset_id] = Follow(dataset_id, _stamp(now or _utc_now()))
        return True


def unfollow(settings: Settings, dataset_id: str) -> bool:
    """Take a dataset off the list; ``False`` when it was not there."""
    if all(item.dataset != dataset_id for item in followed(settings)):
        return False
    with _editing(settings) as items:
        return items.pop(dataset_id, None) is not None


def listing(settings: Settings) -> dict[str, Any]:
    """``vt.data.follow.v1``: the list with what each feed is doing, and whether a server
    supervises this home (``running``). Without one every state is ``stopped``."""
    try:
        status = json.loads((_folder(settings) / "status.json").read_text(encoding="utf-8"))
        started = data_cache.process_start(int(status["pid"]))
        running = started is not None and started == status["process_start"]
        feeds = status["feeds"] if running else {}
    except (OSError, ValueError, KeyError, TypeError):  # no supervisor wrote one
        running, feeds = False, {}
    idle = {"state": "starting" if running else "stopped", **_NOTHING}
    return {
        "running": running,
        "items": [
            {"dataset": item.dataset, "since": item.since, **feeds.get(item.dataset, idle)}
            for item in followed(settings)
        ],
    }


# ---- the supervisor ---------------------------------------------------------------------------

_NOTHING: dict[str, Any] = {"restarts": 0, "error": None, "next_try": None}


@dataclass
class _Entry:
    """What the supervisor knows of one followed dataset."""

    due: float  # when to start the feed, on the supervisor's clock
    job: Job | None = None
    began: float = 0.0
    failures: int = 0  # in a row
    view: dict[str, Any] = field(default_factory=lambda: {"state": "starting", **_NOTHING})

    def show(self, state: str, **changes: Any) -> None:
        self.view = {**self.view, "error": None, "next_try": None, **changes, "state": state}


class FollowSupervisor:
    """Keeps one feed alive for every followed dataset.

    ``start(dataset_id)`` starts the feed (or returns the one that runs) as a job. ``clock`` counts
    the pauses and ``now`` stamps the status, so a test drives both and calls :meth:`tick`;
    :meth:`start` ticks every ``TICK`` seconds in a thread. A feed somebody else cancelled was
    stopped by a person, so its dataset leaves the list."""

    def __init__(
        self,
        settings: Settings,
        start: Callable[[str], Job],
        *,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = _utc_now,
    ) -> None:
        self.settings = settings
        self._start = start
        self._clock = clock
        self._now = now
        self._lock = FileLock(_folder(settings) / "supervisor.lock")
        self._entries: dict[str, _Entry] = {}
        self._published: str | None = None
        self._unreadable: str | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def tick(self) -> None:
        """Bring the feeds in line with the list once. The status is written with an empty list
        too, so that the first follow is answered with a server that runs."""
        if not self._lock.try_acquire():
            return
        try:
            wanted = [item.dataset for item in followed(self.settings)]
            self._unreadable = None
        except ConfigError as exc:  # the feeds stay as they are until the file is mended
            if str(exc) != self._unreadable:
                self._unreadable = str(exc)
                log.warning("%s", exc)
            return
        for dataset_id in [d for d in self._entries if d not in wanted]:
            self._cancel(self._entries.pop(dataset_id))
        for dataset_id in wanted:
            entry = self._entries.setdefault(dataset_id, _Entry(due=self._clock()))
            if not self._step(dataset_id, entry):
                del self._entries[dataset_id]
                unfollow(self.settings, dataset_id)
        self._publish()

    def _step(self, dataset_id: str, entry: _Entry) -> bool:
        """One look at a feed; ``False`` when a person stopped it."""
        job = entry.job
        if job is not None:
            if job.state not in TERMINAL:
                self._hear(entry, job)
                return True
            if job.state == "cancelled":
                return False
            entry.job = None
            if self._clock() - entry.began >= HEALTHY_AFTER:
                entry.failures = 0
            self._failed(dataset_id, entry, (job.error or {}).get("message") or "the feed ended.")
        if not _held(self.settings, dataset_id):
            entry.show("missing")
        elif self._clock() >= entry.due:
            try:
                entry.job = self._start(dataset_id)
            except Exception as exc:  # one dataset must not stop the others
                self._failed(dataset_id, entry, str(exc))
            else:
                entry.began = self._clock()
                self._hear(entry, entry.job)
        return True

    @staticmethod
    def _hear(entry: _Entry, job: Job) -> None:
        """A feed is at work only while its source answers. What went wrong last stays in the list
        until the next answer (LIV-R32)."""
        if job.trouble is None:
            entry.show("running")
        else:
            entry.show("starting", error=job.trouble[:500] or entry.view["error"])

    def _failed(self, dataset_id: str, entry: _Entry, error: str) -> None:
        pause = min(MAX_PAUSE, FIRST_PAUSE * 2.0 ** min(entry.failures, 10))
        entry.failures += 1
        entry.due = self._clock() + pause
        log.warning("the feed of %s ended: %s; starting it in %g s", dataset_id, error, pause)
        entry.show(
            "waiting",
            restarts=entry.view["restarts"] + 1,
            error=error[:500],
            next_try=_stamp(self._now() + timedelta(seconds=pause)),
        )

    @staticmethod
    def _cancel(entry: _Entry) -> None:
        if entry.job is not None:
            entry.job.cancel_token.cancel()

    def _publish(self) -> None:
        """Write the status when it changed."""
        document = {
            "pid": os.getpid(),
            "process_start": data_cache.process_start(os.getpid()),
            "feeds": {dataset_id: entry.view for dataset_id, entry in self._entries.items()},
        }
        text = json.dumps(document, indent=1) + "\n"
        if text != self._published:
            data_service.write_text_atomic(_folder(self.settings) / "status.json", text)
            self._published = text

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="vt-follows", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:  # a full disk must not end the supervisor
                log.exception("the follow supervisor failed; it tries again")
            self._stop.wait(TICK)

    def stop(self) -> None:
        """End the feeds and let another server take the home. The list stays as it is."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=10.0)
        for entry in self._entries.values():
            self._cancel(entry)
        self._entries.clear()
        if self._lock.held:
            (_folder(self.settings) / "status.json").unlink(missing_ok=True)
            self._lock.release()


__all__ = [
    "FIRST_PAUSE",
    "HEALTHY_AFTER",
    "MAX_PAUSE",
    "Follow",
    "FollowSupervisor",
    "follow",
    "followed",
    "listing",
    "unfollow",
]
