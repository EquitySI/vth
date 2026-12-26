"""The start of a scheduled turn: its due time, its claim and the hand-over to the pool (Spec 32
section 8.4, FINAL-60).

A turn is handed to the pool only after its due time was moved on, so one due time never gives two
turns. Whatever fails before that releases the claim and starts nothing: the due time stays as it
is and the next tick of :mod:`vector_trading.services.bots.scheduler` tries it again.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from concurrent.futures import Executor, Future
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from vector_trading.services.bots._lock import bots_lock
from vector_trading.services.bots.errors import (
    BotBusy,
    BotError,
    BotNotFound,
    ScheduleNotFound,
)
from vector_trading.services.bots.schedule_model import Claim, RunRequest
from vector_trading.services.bots.schedule_store import ScheduleStore
from vector_trading.services.bots.triggers import next_runs

if TYPE_CHECKING:
    from vector_trading.services.bots.scheduler import RunExecutor

logger = logging.getLogger("vector_trading.schedules")


def _release(claim: Claim) -> None:
    """Give back both locks of a claim; idempotent."""
    claim.slot_lock.release()
    claim.bot_lock.release()


@dataclass
class _Unwritten:
    """The end of a run whose turn did not start, kept until its line is written."""

    request: RunRequest
    started: dict[str, Any]
    error: dict[str, str]
    given_up: bool


class TurnStart:
    """Starts, skips and gives up the due times of one scheduler."""

    def __init__(
        self, root: Path, executor: RunExecutor, note_next: Callable[[str, datetime], None]
    ) -> None:
        self.root = root
        self._executor = executor
        self._note_next = note_next
        self._unwritten: list[_Unwritten] = []
        #: Per schedule, the last due time whose turn did not start here, and the error code.
        self._unstarted: dict[tuple[str, str], tuple[str | None, str]] = {}
        #: A running line may be left without a run: the next tick repairs.
        self.repair_needed = False

    def owes_an_end(self, bot_id: str) -> bool:
        """Whether the last run of the bot still waits for its failed line."""
        return any(item.request.bot_id == bot_id for item in self._unwritten)

    def skip(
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

    def start(
        self, store: ScheduleStore, request: RunRequest, claim: Claim, now: datetime, pool: Executor
    ) -> tuple[dict[str, Any], Future[dict[str, Any]] | None] | None:
        """Write the running line, move the due time on, and only then hand the turn to the pool.

        The RunInfo of the running line, and the future of the run unless the pool began it and
        still reported an error. ``None`` when the turn did not start: whatever failed, the claim is
        free and the turn never runs, also when the pool kept it and reported an error.
        """
        started: dict[str, Any] | None = None
        # Taken once: by the pool when it begins the run, or below when the run must not begin.
        begins = threading.Lock()
        try:
            started = self._executor.start(request, claim)
            if not self._advance(store, request, now):
                raise RuntimeError("the schedule was changed or deleted before its turn started")
            future = pool.submit(self._finish, begins, request, claim, started)
        except Exception as exc:
            if started is not None and not begins.acquire(blocking=False):
                logger.warning("the pool began a run and reported an error: %s", exc)
                return started, None
            self._did_not_start(store, request, claim, started, exc)
            return None
        # A run that a shutdown takes out of the pool never releases its claim itself.
        future.add_done_callback(lambda _: _release(claim))
        return started, future

    def _finish(
        self, begins: threading.Lock, request: RunRequest, claim: Claim, started: dict[str, Any]
    ) -> dict[str, Any]:
        """Run the turn on the pool, unless :meth:`start` has given it up."""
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
                self.repair_needed = self.repair_needed or not isinstance(exc, BotBusy)
            else:
                error = {"code": code, "message": str(exc)}
                given_up = not self._still_due(store, request)
                self._unwritten.append(_Unwritten(request, started, error, given_up))
                self.write_ends()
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

    def write_ends(self) -> None:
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
            self._note_next(upcoming[0], now)
        return True


__all__ = ["TurnStart"]
