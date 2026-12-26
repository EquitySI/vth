"""The scheduler: one process at a time evaluates the due schedules of a home and hands each run
to the executor protocol (Spec 32 sections 8.2 to 8.5, 8.9 and 8.10).

The module owns the single-instance lock and its heartbeat (``scheduler.json``), the exact tick
algorithm with the grace and misfire rules, :class:`SchedulerThread` (the loop of ``vth serve`` and
``vth bots schedules daemon``) and :func:`run_due` (one pass for the operating system's scheduler
and for tests). It never executes a chat turn itself: the executor writes run lines, claims the
per-bot lock and the global slots, and runs the child process.

A turn is handed to the pool only after its due time was moved on, so one due time never gives two
turns. Whatever fails before that releases the claim and starts nothing: the due time stays as it
is and the next tick tries it again (FINAL-60).
"""

from __future__ import annotations

import concurrent.futures
import contextlib
import importlib
import json
import logging
import os
import threading
from collections.abc import Callable
from concurrent.futures import Executor, Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final, Literal, Protocol

from vector_trading.services.bots._lock import FileLock, bots_lock
from vector_trading.services.bots.atomic import atomic_write
from vector_trading.services.bots.errors import (
    BotBusy,
    BotError,
    BotInvalid,
    BotNotFound,
    ScheduleInvalid,
    ScheduleNotFound,
)
from vector_trading.services.bots.model import load_bot
from vector_trading.services.bots.paths import (
    bots_root,
    list_bot_ids,
    lock_path,
    schedule_file,
    scheduler_file,
)
from vector_trading.services.bots.schedule_model import (
    Claim,
    RunBusy,
    RunRequest,
    load_schedules_file,
)
from vector_trading.services.bots.schedule_store import ScheduleStore
from vector_trading.services.bots.triggers import next_runs
from vector_trading.version import __version__

logger = logging.getLogger("vector_trading.schedules")

#: The loop waits at most this long between ticks (section 8.3).
TICK_SECONDS: Final = 30
#: A fire time this late still fires at once; later it is a misfire (section 8.4).
GRACE_SECONDS: Final = 300
#: The wait between attempts while another process holds the scheduler lock (section 8.3).
ACQUIRE_RETRY_SECONDS: Final = 60
#: The bound of :meth:`SchedulerThread.stop` (section 8.9).
STOP_TIMEOUT_SECONDS: Final = 10
#: The cap on the fire times one due window contributes (section 8.4).
MAX_FIRES: Final = 1_000
#: The heartbeat schema of section 8.2.
HEARTBEAT_SCHEMA: Final = "vt.scheduler.v1"
#: The worker count of the default pool.
POOL_WORKERS: Final = 4

_TIMESTAMP_FORMAT: Final = "%Y-%m-%dT%H:%M:%SZ"


def utc_now() -> datetime:
    """The wall clock in UTC, the default clock of a live scheduler."""
    return datetime.now(UTC)


def _format_utc(value: datetime) -> str:
    """Format an aware datetime as UTC ``YYYY-MM-DDTHH:MM:SSZ``."""
    return value.astimezone(UTC).strftime(_TIMESTAMP_FORMAT)


def _truncate(value: datetime) -> datetime:
    """Truncate an aware datetime to the second (section 8.4 reads the clock once)."""
    return value.astimezone(UTC).replace(microsecond=0)


def _parse_utc(text: str) -> datetime:
    """Parse the UTC timestamps a schedule file stores."""
    return datetime.strptime(text, _TIMESTAMP_FORMAT).replace(tzinfo=UTC)


def _release(claim: Claim) -> None:
    """Give back both locks of a claim; idempotent."""
    claim.slot_lock.release()
    claim.bot_lock.release()


def _ensure_dir(path: Path) -> None:
    """Create ``path`` with the private directory mode of the schedules layout."""
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "posix":
        with contextlib.suppress(OSError):
            path.chmod(0o700)


class RunExecutor(Protocol):
    """What the scheduler needs from the run executor (section 8.3)."""

    def claim(self, bot_id: str, max_slots: int) -> Claim:
        """Take the bot lock and one slot, or raise :class:`RunBusy`."""
        ...

    def start(self, request: RunRequest, claim: Claim) -> dict[str, Any]:
        """Write the running line and return its RunInfo."""
        ...

    def finish(self, request: RunRequest, claim: Claim, started: dict[str, Any]) -> dict[str, Any]:
        """Run the turn, write the final line, release the claim and return its RunInfo."""
        ...

    def skip(self, request: RunRequest, reason: str) -> dict[str, Any]:
        """Write one skipped run line and return its RunInfo."""
        ...

    def fail(
        self,
        request: RunRequest,
        started: dict[str, Any],
        error: dict[str, str],
        *,
        given_up: bool,
    ) -> dict[str, Any]:
        """Write the failed line of a run whose turn never started and return its RunInfo; one
        alert when its due time is ``given_up``."""
        ...

    def report_lost(self, request: RunRequest, run_id: str, code: str) -> None:
        """Raise the one alert of a due time that is given up without a turn."""
        ...

    def repair(self) -> int:
        """Repair interrupted runs and return how many were repaired."""
        ...


@dataclass
class TickReport:
    """The outcome of one tick (section 8.3)."""

    status: Literal["done", "paused", "idle"]
    now: str
    started: list[dict[str, Any]] = field(default_factory=list)
    skipped: list[dict[str, Any]] = field(default_factory=list)
    waiting: int = 0


@dataclass
class _Pending:
    """One run submitted to the pool and not collected yet."""

    request: RunRequest
    started: dict[str, Any]
    future: Future[dict[str, Any]]


@dataclass
class _Unwritten:
    """The end of a run whose turn did not start, kept until its line is written."""

    request: RunRequest
    started: dict[str, Any]
    error: dict[str, str]
    given_up: bool


class Scheduler:
    """The tick algorithm over one home, guarded by the single-instance lock (sections 8.2-8.4)."""

    def __init__(
        self,
        home: Path,
        clock: Callable[[], datetime],
        executor: RunExecutor,
        *,
        host: str,
        pool: Executor | None = None,
    ) -> None:
        self.home = home
        self.root = bots_root(home)
        self.host = host
        self._clock = clock
        self._executor = executor
        self._lock = FileLock(lock_path(self.root, "scheduler"))
        self._owns_pool = pool is None
        self._pool: Executor = (
            pool
            if pool is not None
            else ThreadPoolExecutor(max_workers=POOL_WORKERS, thread_name_prefix="vt-schedule-run")
        )
        self._started_at: str | None = None
        self._repair_pending = False
        self._repaired = 0
        self._pending: list[_Pending] = []
        self._completed: list[dict[str, Any]] = []
        self._unwritten: list[_Unwritten] = []
        #: Per schedule, the last due time whose turn did not start here, and the error code.
        self._unstarted: dict[tuple[str, str], tuple[str | None, str]] = {}
        self._next_due: datetime | None = None
        self._closed = False

    # -- the single-instance lock and its heartbeat -------------------------------------------

    @property
    def held(self) -> bool:
        """Whether this instance holds the scheduler lock."""
        return self._lock.held

    @property
    def repaired(self) -> int:
        """The number of interrupted runs repaired since the acquisition."""
        return self._repaired

    def try_acquire(self) -> bool:
        """Take the scheduler lock without waiting; write the heartbeat when taken."""
        if self._lock.held:
            return True
        if not self._lock.try_acquire():
            return False
        stamp = _format_utc(self._clock())
        self._started_at = stamp
        self._repair_pending = True
        self._repaired = 0
        self._write_heartbeat(stamp)
        logger.info("scheduler acquired (pid %d, host %s)", os.getpid(), self.host)
        return True

    def release(self) -> None:
        """Release the scheduler lock and remove its heartbeat; idempotent."""
        was_held = self._lock.held
        self._lock.release()
        if not was_held:
            return
        self._remove_heartbeat()
        self._started_at = None
        logger.info("scheduler released (pid %d, host %s)", os.getpid(), self.host)

    def shutdown(self) -> None:
        """Stop the pool, let the executor stop its runs when it can, and release the lock."""
        if self._closed:
            return
        self._closed = True
        hook = getattr(self._executor, "shutdown", None)
        if callable(hook):
            try:
                hook()
            except Exception as exc:
                logger.warning("the run executor did not stop cleanly: %s", exc)
        if self._owns_pool:
            self._pool.shutdown(wait=False, cancel_futures=True)
        self.release()

    def _write_heartbeat(self, stamp: str) -> None:
        path = scheduler_file(self.root)
        _ensure_dir(path.parent)
        payload = {
            "schema": HEARTBEAT_SCHEMA,
            "pid": os.getpid(),
            "host": self.host,
            "started_at": self._started_at,
            "heartbeat_at": stamp,
            "version": __version__,
        }
        atomic_write(path, (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode())

    def _remove_heartbeat(self) -> None:
        with contextlib.suppress(OSError):
            scheduler_file(self.root).unlink()

    # -- the tick ------------------------------------------------------------------------------

    def tick(self) -> TickReport:
        """Evaluate every due schedule once (section 8.4); the caller holds the lock."""
        now = _truncate(self._clock())
        now_text = _format_utc(now)
        self._next_due = None
        if not self.root.is_dir():
            return TickReport("idle", now_text)
        store = ScheduleStore(self.home, lambda: now, actor="scheduler", origin="local")
        settings = store.settings()
        if self._repair_pending:
            self._repaired += self._executor.repair()
            self._repair_pending = False
        self._write_ends()
        if not settings["enabled"]:
            self._write_heartbeat(now_text)
            return TickReport("paused", now_text)
        started: list[dict[str, Any]] = []
        skipped: list[dict[str, Any]] = []
        waiting = 0
        max_slots = int(settings["max_concurrent_runs"])
        for bot_id in list_bot_ids(self.root):
            try:
                bot = load_bot(self.root / bot_id)
            except (BotInvalid, BotNotFound) as exc:
                logger.warning("bot '%s' cannot be read: %s", bot_id, exc)
                continue
            if not bot.enabled:
                continue
            schedules = self._read_schedules(bot_id)
            if schedules is None:
                continue
            for schedule in sorted(schedules, key=lambda item: item["id"]):
                if self._closed:
                    break  # stopped during a wait for a lock: the rest stays due
                try:
                    outcome = self._advance_due(store, bot_id, schedule, now, max_slots)
                except Exception as exc:
                    logger.warning(
                        "schedule '%s' of bot '%s' waits for the next tick: %s",
                        schedule["id"],
                        bot_id,
                        exc,
                    )
                    outcome = "waiting", {}
                if outcome is None:
                    continue
                kind, value = outcome
                if kind == "started":
                    started.append(value)
                elif kind == "skipped":
                    skipped.append(value)
                else:
                    waiting += 1
        self._write_heartbeat(now_text)
        return TickReport("done", now_text, started, skipped, waiting)

    def _read_schedules(self, bot_id: str) -> list[dict[str, Any]] | None:
        """The schedules of one bot, or ``None`` when the file is unreadable."""
        try:
            raw = schedule_file(self.root, bot_id).read_bytes()
        except FileNotFoundError:
            return []
        except OSError as exc:
            logger.warning("schedules of bot '%s' cannot be read: %s", bot_id, exc)
            return None
        try:
            return load_schedules_file(raw, bot_id=bot_id)
        except ScheduleInvalid as exc:
            logger.warning("schedules of bot '%s' cannot be read: %s", bot_id, exc)
            return None

    def _advance_due(
        self,
        store: ScheduleStore,
        bot_id: str,
        schedule: dict[str, Any],
        now: datetime,
        max_slots: int,
    ) -> tuple[Literal["started", "skipped", "waiting"], dict[str, Any]] | None:
        """Apply the section 8.4 decision to one schedule; ``None`` when it is not due."""
        if not schedule["enabled"] or schedule["state"]["done"]:
            return None
        next_text = schedule["state"]["next_run_at"]
        if next_text is None:
            return None
        due = _parse_utc(next_text)
        if due > now:
            self._note_next(due, now)
            return None
        if any(item.request.bot_id == bot_id for item in self._unwritten):
            return "waiting", {}  # a bot has one run at a time, and the last one has no end yet
        late = int((now - due).total_seconds())
        fires = self._fires(schedule["trigger"], due, next_text, now)
        count = len(fires)
        within_grace = late <= GRACE_SECONDS
        within_catchup = schedule["misfire"] == "run-once" and late <= (
            int(schedule["catchup_minutes"]) * 60
        )
        skipping = self._request(bot_id, schedule, next_text, late, count)
        if not within_grace and not within_catchup:
            return "skipped", self._skip(store, skipping, "missed", now)
        try:
            claim = self._executor.claim(bot_id, max_slots)
        except RunBusy as busy:
            if busy.reason == "overlap":
                return "skipped", self._skip(store, skipping, "overlap", now)
            return "waiting", {}
        request = self._request(bot_id, schedule, next_text, late, count - 1)
        started = self._start_turn(store, request, claim, now)
        return ("waiting", {}) if started is None else ("started", started)

    def _skip(
        self, store: ScheduleStore, request: RunRequest, reason: str, now: datetime
    ) -> dict[str, Any]:
        """Skip one due time: its line and the next due time under one hold of the bots lock, so a
        busy lock leaves neither; one alert when an earlier tick could not start its turn."""
        code = self._kept_from_starting(store, request)
        with bots_lock(self.root):
            skipped = self._executor.skip(request, reason)
            self._advance(store, request, now)
        if code is not None:
            self._executor.report_lost(request, str(skipped["run_id"]), code)
        return skipped

    def _kept_from_starting(self, store: ScheduleStore, request: RunRequest) -> str | None:
        """The error code of an earlier try of this due time, by this scheduler or, from the run
        lines, by one before it; ``None`` when nobody tried."""
        due_at, code = self._unstarted.get((request.bot_id, request.schedule_id), (None, ""))
        if due_at == request.due_at:
            return code
        for run in store.runs(request.bot_id, request.schedule_id, limit=500, status="failed"):
            if run["due_at"] == request.due_at:
                return str((run["error"] or {}).get("code") or "SCHEDULE_FAILED")
        return None

    # -- the start of a turn -------------------------------------------------------------------

    def _start_turn(
        self, store: ScheduleStore, request: RunRequest, claim: Claim, now: datetime
    ) -> dict[str, Any] | None:
        """Write the running line, move the due time on, and only then hand the turn to the pool.

        ``None`` when the turn did not start: whatever failed, the claim is free and the turn never
        runs, also when the pool kept it and reported an error.
        """
        started: dict[str, Any] | None = None
        # Taken once: by the pool when it begins the run, or below when the run must not begin.
        begins = threading.Lock()
        try:
            started = self._executor.start(request, claim)
            if not self._advance(store, request, now):
                raise RuntimeError("the schedule was changed or deleted before its turn started")
            future = self._pool.submit(self._finish, begins, request, claim, started)
        except Exception as exc:
            if not begins.acquire(blocking=False):
                logger.warning("the pool began a run and reported an error: %s", exc)
                return started
            self._did_not_start(store, request, claim, started, exc)
            return None
        # A run that a shutdown takes out of the pool never releases its claim itself.
        future.add_done_callback(lambda _: _release(claim))
        self._pending.append(_Pending(request=request, started=started, future=future))
        return started

    def _finish(
        self, begins: threading.Lock, request: RunRequest, claim: Claim, started: dict[str, Any]
    ) -> dict[str, Any]:
        """Run the turn on the pool, unless :meth:`_start_turn` has given it up."""
        if not begins.acquire(blocking=False):
            return started
        return self._executor.finish(request, claim, started)

    def _did_not_start(
        self,
        store: ScheduleStore,
        request: RunRequest,
        claim: Claim,
        started: dict[str, Any] | None,
        exc: Exception,
    ) -> None:
        """End the run of a turn that did not start and release its claim."""
        try:
            code = exc.code if isinstance(exc, BotError) else "SCHEDULE_FAILED"
            logger.warning(
                "the turn of schedule '%s' of bot '%s' did not start: %s",
                request.schedule_id,
                request.bot_id,
                exc,
            )
            self._unstarted[(request.bot_id, request.schedule_id)] = (request.due_at, code)
            if started is None:
                # A busy lock wrote nothing. After another error the running line may be there.
                self._repair_pending = self._repair_pending or not isinstance(exc, BotBusy)
            else:
                error = {"code": code, "message": str(exc)}
                given_up = not self._still_due(store, request)
                self._unwritten.append(_Unwritten(request, started, error, given_up))
                self._write_ends()
        finally:
            _release(claim)

    @staticmethod
    def _still_due(store: ScheduleStore, request: RunRequest) -> bool:
        """Whether a later tick finds the due time of ``request`` again."""
        try:
            state = store.get(request.bot_id, request.schedule_id)["state"]
        except (BotNotFound, ScheduleNotFound):
            return False
        except (BotError, OSError):
            return True  # a file that cannot be read now: its due time is still in it
        return bool(state["next_run_at"] == request.due_at)

    def _write_ends(self) -> None:
        """Write the failed lines that are still owed; what a busy lock or a full disk refuses waits
        for the next tick."""
        for item in list(self._unwritten):
            try:
                self._executor.fail(item.request, item.started, item.error, given_up=item.given_up)
            except (BotBusy, OSError) as exc:
                logger.warning("the end of run %s waits: %s", item.started["run_id"], exc)
                return
            except Exception as exc:
                logger.warning("the end of run %s is lost: %s", item.started["run_id"], exc)
            self._unwritten.remove(item)

    def _request(
        self,
        bot_id: str,
        schedule: dict[str, Any],
        due_text: str,
        late: int,
        missed: int,
    ) -> RunRequest:
        return RunRequest(
            home=self.home,
            bot_id=bot_id,
            schedule_id=schedule["id"],
            trigger="schedule",
            actor="scheduler",
            due_at=due_text,
            late_seconds=late,
            missed_count=missed,
        )

    def _fires(
        self, trigger: dict[str, Any], due: datetime, due_text: str, now: datetime
    ) -> list[str]:
        """The fire times of ``due <= t <= now``, capped at :data:`MAX_FIRES`, at least one."""
        fires = [due_text]
        for text in next_runs(trigger, due, MAX_FIRES - 1):
            if _parse_utc(text) > now:
                break
            fires.append(text)
        return fires

    def _advance(self, store: ScheduleStore, request: RunRequest, now: datetime) -> bool:
        """Move ``state`` past the due time of ``request`` under the bots lock (section 8.4).

        ``False``, and nothing is written, when that due time is no longer the stored one: somebody
        changed, paused or deleted the schedule since the tick read it.
        """
        bot_id, schedule_id = request.bot_id, request.schedule_id
        with bots_lock(self.root):
            try:
                stored = store.get(bot_id, schedule_id)
            except (BotNotFound, ScheduleNotFound):
                return False
            if stored["state"]["next_run_at"] != request.due_at:
                return False
            if stored["trigger"]["kind"] == "once":
                store.set_state(bot_id, schedule_id, done=True, next_run_at=None)
                return True
            upcoming = next_runs(stored["trigger"], now, 1)
            store.set_state(bot_id, schedule_id, next_run_at=upcoming[0] if upcoming else None)
        if upcoming:
            self._note_next(_parse_utc(upcoming[0]), now)
        return True

    def _note_next(self, due: datetime, now: datetime) -> None:
        """Remember the earliest future fire time for the loop's wait."""
        if due <= now:
            return
        if self._next_due is None or due < self._next_due:
            self._next_due = due

    # -- submitted runs ------------------------------------------------------------------------

    def wait_seconds(self, now: datetime) -> float:
        """The loop wait of section 8.4: ``max(1, min(TICK_SECONDS, until the next run))``."""
        if self._next_due is None:
            return float(TICK_SECONDS)
        return max(1.0, min(float(TICK_SECONDS), (self._next_due - now).total_seconds()))

    def wait_idle(self, timeout: float | None = None) -> None:
        """Wait for the runs submitted so far and collect their final RunInfo."""
        if not self._pending:
            return
        pending = list(self._pending)
        concurrent.futures.wait([item.future for item in pending], timeout=timeout)
        collected: list[_Pending] = []
        for item in pending:
            if not item.future.done():
                continue
            try:
                final = item.future.result()
            except Exception as exc:
                logger.warning(
                    "run of schedule '%s' of bot '%s' failed: %s",
                    item.request.schedule_id,
                    item.request.bot_id,
                    exc,
                )
                final = item.started
            self._completed.append(final)
            collected.append(item)
        for item in collected:
            self._pending.remove(item)

    def final_runs(self) -> list[dict[str, Any]]:
        """The final RunInfo of every run collected so far, in submission order."""
        return list(self._completed)


class SchedulerThread:
    """The background loop of ``vth serve`` and ``vth bots schedules daemon`` (sections 8.2, 8.9).

    The loop takes the scheduler lock once and holds it until :meth:`stop`, ticks, then waits on
    the stop event for the section 8.4 delay. It never calls :func:`time.sleep`.
    """

    def __init__(
        self,
        home: Path,
        *,
        host: str = "serve",
        clock: Callable[[], datetime] = utc_now,
        sleep_event: threading.Event | None = None,
        executor: RunExecutor | None = None,
    ) -> None:
        self.home = home
        self.host = host
        self._clock = clock
        self._stop = sleep_event if sleep_event is not None else threading.Event()
        self._executor = executor
        self._scheduler: Scheduler | None = None
        self._thread: threading.Thread | None = None
        self._busy_logged = False
        self._lock = threading.Lock()

    def start(self) -> None:
        """Start the loop once; later calls while it runs do nothing."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            executor = self._executor
            if executor is None:
                # The real executor lives in its own module; tests inject a fake one.
                module = importlib.import_module("vector_trading.services.bots.schedule_runner")
                executor = module.Runner(self.home, self._clock)
                self._executor = executor
            self._scheduler = Scheduler(self.home, self._clock, executor, host=self.host)
            self._thread = threading.Thread(target=self._run, name="vt-scheduler", daemon=True)
            self._thread.start()

    def stop(self, timeout: float = STOP_TIMEOUT_SECONDS) -> None:
        """Stop ticking and release the lock within ``timeout`` seconds (section 8.9)."""
        self._stop.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout)
            if thread.is_alive():
                logger.warning("the scheduler loop did not stop within %s seconds", timeout)
        with self._lock:
            scheduler = self._scheduler
            self._scheduler = None
            self._thread = None
        if scheduler is not None:
            scheduler.shutdown()

    def _run(self) -> None:
        scheduler = self._scheduler
        if scheduler is None:  # pragma: no cover - start() always sets it
            return
        while not self._stop.is_set():
            if scheduler.try_acquire():
                break
            if not self._busy_logged:
                logger.info(self._busy_message())
                self._busy_logged = True
            self._stop.wait(ACQUIRE_RETRY_SECONDS)
        else:
            return
        try:
            while not self._stop.is_set():
                try:
                    scheduler.tick()
                except Exception as exc:
                    logger.warning("scheduler tick failed: %s", exc)
                self._stop.wait(scheduler.wait_seconds(_truncate(self._clock())))
        finally:
            scheduler.shutdown()

    def _busy_message(self) -> str:
        path = scheduler_file(bots_root(self.home))
        try:
            holder = json.loads(path.read_text(encoding="utf-8"))
            pid = int(holder["pid"])
            host = str(holder["host"])
        except (OSError, ValueError, KeyError, TypeError):
            return "another scheduler runs for this home"
        return f"another scheduler runs for this home (pid {pid}, {host})"


def run_due(home: Path, clock: Callable[[], datetime], executor: RunExecutor) -> dict[str, Any]:
    """Run one pass for the operating system's scheduler (section 8.4).

    Returns the ``vt.bots.schedules.run_due.v1`` data of section 10.12: ``status``, ``now``,
    ``started`` (the final RunInfo of each run), ``skipped``, ``waiting`` and ``repaired``.
    """
    if not bots_root(home).is_dir():
        return {
            "status": "idle",
            "now": _format_utc(_truncate(clock())),
            "started": [],
            "skipped": [],
            "waiting": 0,
            "repaired": 0,
        }
    scheduler = Scheduler(home, clock, executor, host="run-due")
    if not scheduler.try_acquire():
        return {
            "status": "busy",
            "now": _format_utc(_truncate(clock())),
            "started": [],
            "skipped": [],
            "waiting": 0,
            "repaired": 0,
        }
    try:
        report = scheduler.tick()
        scheduler.wait_idle()
        repaired = scheduler.repaired
        finals = scheduler.final_runs()
    finally:
        scheduler.shutdown()
    return {
        "status": report.status,
        "now": report.now,
        "started": finals,
        "skipped": report.skipped,
        "waiting": report.waiting,
        "repaired": repaired,
    }


__all__ = [
    "ACQUIRE_RETRY_SECONDS",
    "GRACE_SECONDS",
    "STOP_TIMEOUT_SECONDS",
    "TICK_SECONDS",
    "RunExecutor",
    "Scheduler",
    "SchedulerThread",
    "TickReport",
    "run_due",
    "utc_now",
]
