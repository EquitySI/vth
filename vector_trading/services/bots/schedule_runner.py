"""Execute one schedule run: an agent schedule as a non-interactive ``vth chat send`` turn, a
command schedule as its registered command (Spec 32 sections 8.5 to 8.7 and 8.11).

The runner is the run executor the scheduler and run now call (Spec 32 section 8.3). It claims the
bot lock and one global slot, starts the turn as a child ``vth chat send --ndjson --schedule <id>``
process with the prompt on standard input, reads the NDJSON events, enforces the schedule's timeout
and the caller's cancellation, and records the final line of ``runs/<bot_id>.jsonl``.

The child is the user's own ``vth``: the bot scope applies to the turn because the child starts the
harness with ``VT_BOT_ID`` and ``VT_BOT_ORIGIN=schedule``. The runner itself never loads an agent
harness and never writes the prompt into an argv, a log line or a run record. A turn in which an
order command was refused or failed does not end ``ok``: the run fails with
``SCHEDULE_ORDER_REFUSED`` and raises one alert (FINAL-54). So does a run of a command schedule that
ended in error or had an order refused, and a run that was cut off when its process stopped
(FINAL-5705). A turn that certainly did not begin,
because the bots lock was busy, is started again, at most twice; one that began never is
(FINAL-59). A turn that did not start at all raises one alert; while its due time stays, the
scheduler tries it again and none is raised (FINAL-60).

A command schedule runs through :class:`CommandRunner`: the same claim, run lines, state update and
audit line, plus the command's exit code and its run log in the final line. When its schedule names
a worker (``on``), ``services/dispatch/command_run`` sends it there as a job instead.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import queue
import random
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, NamedTuple, Protocol

from vector_trading.connectors import trail
from vector_trading.services.bots._lock import FileLock, bots_lock
from vector_trading.services.bots.audit import BotAudit, format_audit_timestamp
from vector_trading.services.bots.authority import origin_of
from vector_trading.services.bots.command_runner import CommandRunner
from vector_trading.services.bots.demo_trade import TARGET_OF
from vector_trading.services.bots.errors import (
    BotError,
    BotInvalid,
    BotNotFound,
    ScheduleInvalid,
    ScheduleNotFound,
)
from vector_trading.services.bots.ids import check_bot_id
from vector_trading.services.bots.model import Bot, load_bot
from vector_trading.services.bots.paths import bots_root, lock_path, schedules_root
from vector_trading.services.bots.schedule_model import (
    ON_MAIN,
    RUN_FIELDS,
    Claim,
    RunBusy,
    RunRequest,
    merge_run_lines,
    run_info,
)
from vector_trading.services.bots.schedule_store import ScheduleStore

if TYPE_CHECKING:
    from vector_trading.services.alerts import AlertStore

__all__ = ["Child", "Runner", "Spawn", "spawn_pbt"]

_LOG = logging.getLogger("vector_trading.schedules")

_TIMESTAMP_FORMAT: Final = "%Y-%m-%dT%H:%M:%SZ"
_POLL_SECONDS: Final = 0.05
_READER_GRACE_SECONDS: Final = 2.0
_STDERR_TAIL_CHARS: Final = 2_000
_STDERR_BUFFER_BYTES: Final = 8_192
#: How often one run starts its turn at most, and the wait between two starts (section 8.7).
MAX_STARTS: Final = 3
PAUSE_SECONDS: Final = (1.0, 5.0)
_CANCELLED: Final = {"code": "CANCELLED", "message": "the run was cancelled"}
_REMOVED_ENV: Final = ("VT_BOT_ID", "VT_BOT_DIR", "VT_BOT_ORIGIN", "VT_CANCEL_FILE")


class Child(Protocol):
    """The child process interface the runner needs; tests inject their own."""

    def lines(self) -> Iterator[str]:
        """Yield the child's standard output lines."""
        ...

    def wait(self, timeout: float) -> int | None:
        """Wait up to ``timeout`` seconds; return the exit code, or ``None`` on timeout."""
        ...

    def stderr_tail(self) -> str:
        """Return the last 2 000 characters of standard error."""
        ...

    def kill_tree(self) -> None:
        """Stop the child and its descendants."""
        ...


Spawn = Callable[[list[str], dict[str, str], bytes], Child]


class _ProcessChild:
    """The default :class:`Child`: a ``subprocess.Popen`` with a draining stderr thread."""

    def __init__(self, proc: subprocess.Popen[bytes], prompt: bytes) -> None:
        self._proc = proc
        self._tail = bytearray()
        self._tail_lock = threading.Lock()
        self._reader = threading.Thread(
            target=self._drain_stderr, name="vt-schedule-stderr", daemon=True
        )
        self._reader.start()
        try:
            if proc.stdin is not None:
                proc.stdin.write(prompt)
                proc.stdin.close()
        except (BrokenPipeError, OSError):
            pass

    def _drain_stderr(self) -> None:
        stream = self._proc.stderr
        if stream is None:
            return
        while True:
            try:
                chunk = stream.read(1024)
            except (OSError, ValueError):
                return
            if not chunk:
                return
            with self._tail_lock:
                self._tail.extend(chunk)
                if len(self._tail) > _STDERR_BUFFER_BYTES:
                    del self._tail[:-_STDERR_BUFFER_BYTES]

    def lines(self) -> Iterator[str]:
        stream = self._proc.stdout
        if stream is None:
            return
        for raw in stream:
            yield raw.decode("utf-8", "replace").rstrip("\r\n")

    def wait(self, timeout: float) -> int | None:
        try:
            return self._proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            return None

    def stderr_tail(self) -> str:
        self._reader.join(timeout=1.0)
        with self._tail_lock:
            text = bytes(self._tail).decode("utf-8", "replace")
        return text[-_STDERR_TAIL_CHARS:]

    def kill_tree(self) -> None:
        from vector_trading.services.chat.drivers.base import terminate_process_tree

        terminate_process_tree(self._proc)


def spawn_pbt(argv: list[str], env: dict[str, str], prompt: bytes) -> Child:
    """Start ``argv`` in its own process group and write ``prompt`` to its standard input."""
    options: dict[str, Any] = {}
    if os.name == "nt":
        options["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        options["start_new_session"] = True
    proc = subprocess.Popen(  # noqa: S603
        argv,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        **options,
    )
    return _ProcessChild(proc, prompt)


def _timestamp(clock: Callable[[], datetime]) -> str:
    return clock().astimezone(UTC).strftime(_TIMESTAMP_FORMAT)


def _duration_ms(started_at: str, finished_at: str) -> int:
    try:
        start = datetime.strptime(started_at, _TIMESTAMP_FORMAT).replace(tzinfo=UTC)
        end = datetime.strptime(finished_at, _TIMESTAMP_FORMAT).replace(tzinfo=UTC)
    except (TypeError, ValueError):
        return 0
    return max(0, int((end - start).total_seconds() * 1000))


def _base_argv() -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable]
    return [sys.executable, "-m", "vector_trading.cli.main"]


class _Turn(NamedTuple):
    """How a turn ended, and whether it began; ``began`` is true in any doubt."""

    status: str
    error: dict[str, str] | None
    session_id: str | None = None
    message_id: str | None = None
    harness: str | None = None
    began: bool = True


def _pause_seconds() -> float:
    """The wait before a turn is started again: random, so that turns do not meet a second time."""
    return random.uniform(*PAUSE_SECONDS)  # noqa: S311 - a wait, not a secret


class Runner:
    """Run one schedule as a ``chat send`` subprocess (Spec 32 sections 8.5 to 8.7)."""

    def __init__(
        self,
        home: Path,
        clock: Callable[[], datetime],
        *,
        spawn: Spawn = spawn_pbt,
        cancel: Any = None,
        on_event: Callable[[dict[str, Any]], None] | None = None,
        commands: CommandRunner | None = None,
        dispatch: Any = None,
        pause: Callable[[], float] = _pause_seconds,
    ) -> None:
        self.home = Path(home)
        self.root = bots_root(self.home)
        self._clock = clock
        self._spawn = spawn
        self.cancel = cancel
        self.on_event = on_event
        self.store = ScheduleStore(self.home, clock)
        self.audit = BotAudit(self.root, clock)
        self.commands = commands
        self.dispatch = dispatch
        self._pause = pause
        self._detach = threading.Event()

    def shutdown(self) -> None:
        """The scheduler stops: the runs on a worker go on there and recovery takes their end, and
        a turn that has not begun is not started again."""
        self._detach.set()

    def _kind_of(self, request: RunRequest) -> str:
        """The kind of the requested schedule; ``agent`` when it cannot be read."""
        try:
            return str(self.store.get(request.bot_id, request.schedule_id).get("kind", "agent"))
        except Exception:
            return "agent"

    # -- claim ---------------------------------------------------------------------------------

    def claim(self, bot_id: str, max_slots: int) -> Claim:
        """Take the bot lock, then the first free slot; release everything on failure."""
        bot_lock = FileLock(lock_path(self.root, f"run-{bot_id}"))
        if not bot_lock.try_acquire():
            raise RunBusy("overlap")
        try:
            for index in range(max(0, int(max_slots))):
                slot_lock = FileLock(lock_path(self.root, f"slot-{index}"))
                if slot_lock.try_acquire():
                    return Claim(bot_lock=bot_lock, slot_lock=slot_lock)
        except Exception:
            bot_lock.release()
            raise
        bot_lock.release()
        raise RunBusy("capacity")

    # -- run records ---------------------------------------------------------------------------

    def start(self, request: RunRequest, claim: Claim) -> dict[str, Any]:
        """Write the ``running`` line and return its RunInfo; release the claim on failure."""
        try:
            started_at = _timestamp(self._clock)
            record: dict[str, Any] = {
                "run_id": self.store.new_run_id(request.bot_id, request.schedule_id, started_at),
                "bot_id": request.bot_id,
                "schedule_id": request.schedule_id,
                "trigger": request.trigger,
                "actor": request.actor,
                "due_at": request.due_at,
                "started_at": started_at,
                "finished_at": None,
                "status": "running",
                "reason": None,
                "late_seconds": request.late_seconds,
                "missed_count": request.missed_count,
                "session_id": None,
                "message_id": None,
                "error": None,
                "duration_ms": 0,
                "kind": self._kind_of(request),
                "exit_code": None,
                "log": None,
                "node_id": None,
                "job_id": None,
                "harness": None,
            }
            started = self.store.append_run(record)
        except Exception:
            claim.slot_lock.release()
            claim.bot_lock.release()
            raise
        _LOG.info("run started: %s %s %s", request.bot_id, request.schedule_id, started["run_id"])
        return run_info(started)

    def finish(self, request: RunRequest, claim: Claim, started: dict[str, Any]) -> dict[str, Any]:
        """Run the turn, write the final line, update the state and release the claim."""
        try:
            final = self._finish(request, started)
        finally:
            claim.slot_lock.release()
            claim.bot_lock.release()
        if self.on_event is not None:
            self.on_event({"event": "run", "run": final})
        return final

    def skip(self, request: RunRequest, reason: str) -> dict[str, Any]:
        """Write one ``skipped`` line and return its RunInfo."""
        now = _timestamp(self._clock)
        record: dict[str, Any] = {
            "run_id": self.store.new_run_id(request.bot_id, request.schedule_id, now),
            "bot_id": request.bot_id,
            "schedule_id": request.schedule_id,
            "trigger": request.trigger,
            "actor": request.actor,
            "due_at": request.due_at,
            "started_at": now,
            "finished_at": now,
            "status": "skipped",
            "reason": reason,
            "late_seconds": request.late_seconds,
            "missed_count": request.missed_count,
            "session_id": None,
            "message_id": None,
            "error": None,
            "duration_ms": 0,
            "kind": self._kind_of(request),
            "exit_code": None,
            "log": None,
            "node_id": None,
            "job_id": None,
            "harness": None,
        }
        skipped = self.store.append_run(record)
        info = run_info(skipped)
        self._update_state(request, info, now)
        self._write_audit(request, info, "SCHEDULE_SKIPPED")
        if self.on_event is not None:
            self.on_event({"event": "run", "run": info})
        return info

    def fail(
        self,
        request: RunRequest,
        started: dict[str, Any],
        error: dict[str, str],
        *,
        given_up: bool,
    ) -> dict[str, Any]:
        """Write the ``failed`` line of a run whose turn never started and return its RunInfo.

        ``given_up``: no later tick tries its due time again, which raises the one alert. The line
        comes last under one hold of the bots lock, so a call that raised can be repeated.
        """
        finished_at = _timestamp(self._clock)
        record: dict[str, Any] = {key: started.get(key) for key in RUN_FIELDS}
        record.update(
            finished_at=finished_at,
            status="failed",
            error=error,
            duration_ms=_duration_ms(str(started.get("started_at", "")), finished_at),
        )
        info = run_info(record)
        with bots_lock(self.root):
            with contextlib.suppress(ScheduleInvalid):  # a damaged schedule file keeps no line back
                self._update_state(request, info, finished_at)
            info = run_info(self.store.append_run(record))
        self._write_audit(request, info, error["code"])
        if given_up:
            self.report_lost(request, str(info["run_id"]), error["code"])
        return info

    def repair(self) -> int:
        """Mark runs left ``running`` by a stopped process as ``failed`` (section 8.7).

        A run with a ``job_id`` is left to the recovery of dispatched jobs: its worker may still
        run it."""
        directory = schedules_root(self.root) / "runs"
        if not directory.is_dir():
            return 0
        repaired = 0
        for path in sorted(directory.iterdir()):
            if path.suffix != ".jsonl" or not path.is_file():
                continue
            try:
                check_bot_id(path.stem, creating=False)
            except BotInvalid:
                continue
            try:
                lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            running = [
                record
                for record in merge_run_lines(lines)
                if record.get("status") == "running"
                and record.get("job_id") is None
                and isinstance(record.get("bot_id"), str)
                and isinstance(record.get("schedule_id"), str)
                and isinstance(record.get("started_at"), str)
            ]
            if not running:
                continue
            probe = FileLock(lock_path(self.root, f"run-{path.stem}"))
            if not probe.try_acquire():
                continue
            probe.release()
            finished_at = _timestamp(self._clock)
            for record in running:
                final_record: dict[str, Any] = {key: record.get(key) for key in RUN_FIELDS}
                final_record["finished_at"] = finished_at
                final_record["status"] = "failed"
                final_record["error"] = {
                    "code": "SCHEDULE_INTERRUPTED",
                    "message": (
                        "the run stopped before it finished (the scheduler or the computer stopped)"
                    ),
                }
                final_record["duration_ms"] = _duration_ms(
                    str(record.get("started_at", "")), finished_at
                )
                # First the alert: a crash between the two repeats both, and a run raises one alert.
                told = not self._still_due(record) and self._run_cut(final_record)
                try:
                    repaired_info = run_info(self.store.append_run(final_record))
                except ScheduleInvalid:
                    continue
                request = RunRequest(
                    home=self.home,
                    bot_id=str(record["bot_id"]),
                    schedule_id=str(record["schedule_id"]),
                    trigger="schedule" if record.get("trigger") == "schedule" else "manual",
                    actor=str(record.get("actor") or "scheduler"),
                    due_at=record.get("due_at"),
                )
                self._write_audit(request, repaired_info, "SCHEDULE_INTERRUPTED")
                if not told:
                    self._tell(request, repaired_info)
                repaired += 1
        return repaired

    # -- execution -----------------------------------------------------------------------------

    def _finish(self, request: RunRequest, started: dict[str, Any]) -> dict[str, Any]:
        schedule: dict[str, Any] | None = None
        error: dict[str, str] | None = None
        try:
            schedule = self.store.get(request.bot_id, request.schedule_id)
        except ScheduleNotFound as exc:
            error = {"code": "SCHEDULE_NOT_FOUND", "message": str(exc)}
        except BotNotFound as exc:
            error = {"code": "BOT_NOT_FOUND", "message": str(exc)}
        except Exception as exc:  # an unreadable schedule file still ends the run
            error = {"code": "SCHEDULE_FAILED", "message": str(exc)}

        bot: Bot | None = None
        if schedule is not None:
            try:
                bot = load_bot(self.root / request.bot_id)
            except BotNotFound as exc:
                error = {"code": "BOT_NOT_FOUND", "message": str(exc)}
            except Exception as exc:
                error = {"code": "SCHEDULE_FAILED", "message": str(exc)}
            else:
                if not bot.enabled:
                    error = {
                        "code": "BOT_FORBIDDEN",
                        "message": (
                            f"bot '{request.bot_id}' is disabled; enable it with: "
                            f"vth bots enable {request.bot_id}"
                        ),
                    }

        status = "failed"
        reason: str | None = None
        if error is None and (still := self._still_running(request, started)) is not None:
            status, reason = "skipped", "overlap"
            error = {
                "code": "SCHEDULE_BUSY",
                "message": (
                    f"run {still['run_id']} of this bot has not ended on worker "
                    f"{still['node_id']} (job {still['job_id']})"
                ),
            }
        session_id: str | None = None
        message_id: str | None = None
        harness: str | None = None
        exit_code: int | None = None
        log: str | None = None
        # Whether an agent's turn began. A command run has none, and none is reported lost.
        began = started.get("kind") != "agent"
        alerted = False  # an alert tells this run already
        if (
            schedule is not None
            and bot is not None
            and error is None
            and schedule.get("kind") == "command"
            and schedule.get("on", ON_MAIN) != ON_MAIN
        ):
            run, refused = self._on_worker(request, schedule, started)
            if run is not None:
                if run["status"] == "ok":  # ``end_run`` raised the alert of any other end
                    self._tell(request, run)
                return run
            status, reason, error = refused.status, refused.reason, refused.error
        elif (
            schedule is not None
            and bot is not None
            and error is None
            and (schedule.get("kind") == "command")
        ):
            runner = self.commands or CommandRunner(self.home, self._clock, cancel=self.cancel)
            outcome = runner.run(request.bot_id, str(schedule["command"]), str(started["run_id"]))
            status, error, exit_code, log = (
                outcome.status,
                outcome.error,
                outcome.exit_code,
                outcome.log,
            )
        elif schedule is not None and bot is not None and error is None:
            since = format_audit_timestamp(self._clock())
            turn = self._turn(request, schedule)
            status, error, session_id, message_id, harness, began = turn
            refused_order = self._refused_order(request, str(started["run_id"]), since)
            if refused_order is not None and status == "ok":
                status, error = "failed", refused_order
            began = began or refused_order is not None
            alerted = refused_order is not None
        if status == "failed" and not began and error is not None and error != _CANCELLED:
            self.report_lost(request, str(started["run_id"]), error["code"])
            alerted = True

        finished_at = _timestamp(self._clock)
        final_record: dict[str, Any] = {key: started.get(key) for key in RUN_FIELDS}
        final_record["finished_at"] = finished_at
        final_record["status"] = status
        final_record["reason"] = reason
        final_record["error"] = error
        final_record["session_id"] = session_id
        final_record["message_id"] = message_id
        final_record["harness"] = harness
        kind = schedule.get("kind") if schedule is not None else started.get("kind")
        final_record["kind"] = kind or "agent"
        final_record["exit_code"] = exit_code
        final_record["log"] = log
        final_record["duration_ms"] = _duration_ms(str(started.get("started_at", "")), finished_at)
        if final_record["kind"] == "command" and not alerted:
            alerted = self._command_ended(final_record)
        final = run_info(self.store.append_run(final_record))

        if schedule is not None:
            self._update_state(request, final, finished_at)
        self._write_audit(request, final, error["code"] if error is not None else None)
        if not alerted:
            self._tell(request, final)
        if status == "ok":
            _LOG.info("run finished: %s %s ok", request.bot_id, request.schedule_id)
        else:
            _LOG.warning(
                "run finished: %s %s %s %s",
                request.bot_id,
                request.schedule_id,
                status,
                error["code"] if error is not None else "",
            )
        return final

    def _still_running(self, request: RunRequest, started: dict[str, Any]) -> dict[str, Any] | None:
        """An earlier run of the bot that still runs on a worker: the main stopped while it ran,
        so the bot's lock no longer says so (section 8.5)."""
        lines = self.store.runs(request.bot_id, limit=500, status="running")
        if not any(run["job_id"] for run in lines if run["run_id"] != started["run_id"]):
            return None
        found: dict[str, Any] | None = self._dispatcher().settle_open(
            request.bot_id, started["run_id"]
        )
        return found

    def _dispatcher(self) -> Any:
        from vector_trading.services.dispatch.command_run import CommandDispatch

        if self.dispatch is not None:
            return self.dispatch
        return CommandDispatch(self.home, self._clock, cancel=self.cancel, detach=self._detach)

    def _on_worker(
        self, request: RunRequest, schedule: dict[str, Any], started: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, Any]:
        """Run the command on the worker its schedule names: the run as it is now, or why it was
        started nowhere."""
        from vector_trading.services.dispatch.command_run import NotRun

        try:
            run = self._dispatcher().run(
                request.bot_id, str(schedule["command"]), str(schedule["on"]), started
            )
        except NotRun as exc:
            return None, exc
        return run, None

    def _argv(self, request: RunRequest, schedule: dict[str, Any]) -> list[str]:
        """The ``chat send`` argv; every run opens a new chat session (section 8.7, D-129)."""
        argv = [
            *_base_argv(),
            "chat",
            "send",
            "--ndjson",
            "--schedule",
            request.schedule_id,
            "--new",
            "--bot",
            request.bot_id,
        ]
        for flag, value in (
            ("--harness", schedule["harness"]),
            ("--model", schedule["model"]),
            ("--reasoning", schedule["reasoning"]),
        ):
            if value is not None:
                argv += [flag, str(value)]
        argv += ["--", "new", "-"]
        return argv

    def _environment(self) -> dict[str, str]:
        env = {key: value for key, value in os.environ.items() if key not in _REMOVED_ENV}
        env["VT_HOME"] = str(self.home.resolve())
        env["VT_BOT_ORIGIN"] = "schedule"
        env["PYTHONIOENCODING"] = "utf-8"
        return env

    def _turn(self, request: RunRequest, schedule: dict[str, Any]) -> _Turn:
        """Run the turn, and start it again while the bots lock kept it from beginning.

        A second child is started only when it is certain that no turn began: the first one ended
        with ``BOT_BUSY``, sent nothing of an agent (``began``), and no message was stored in a
        chat session of this schedule. The message comes before the harness, so a turn that could
        have sent an order left one. Any doubt ends the run.
        """
        argv, env = self._argv(request, schedule), self._environment()
        prompt = str(schedule["prompt"]).encode("utf-8")
        minutes = int(schedule["timeout_minutes"])
        deadline = self._clock() + timedelta(minutes=minutes)
        spoken = self._spoken(request)
        starts = 0
        while True:
            starts += 1
            try:
                child = self._spawn(argv, env, prompt)
            except Exception as exc:
                # Only the operating system's own refusal says that no process was made.
                error = {"code": "SCHEDULE_FAILED", "message": str(exc)}
                return _Turn("failed", error, began=not isinstance(exc, OSError))
            turn = self._run_child(child, deadline, minutes)
            if not turn.began and (spoken is None or self._spoken(request) != spoken):
                turn = turn._replace(began=True)
            busy = turn.error is not None and turn.error["code"] == "BOT_BUSY"
            if turn.began or not busy or starts == MAX_STARTS:
                return turn
            if not self._may_start_again(request, schedule, deadline):
                return turn._replace(error=dict(_CANCELLED)) if self._cancelled() else turn
            _LOG.info("the turn did not begin: %s %s", request.bot_id, request.schedule_id)

    def _cancelled(self) -> bool:
        return bool(getattr(self.cancel, "cancelled", False))

    def _spoken(self, request: RunRequest) -> frozenset[str] | None:
        """The chat sessions of the schedule that hold a message, each one a turn that began;
        ``None`` when they cannot be read."""
        from vector_trading.services.chat import ChatStore, get_db_path

        path = get_db_path(self.home)
        try:
            if not path.exists():
                return frozenset()
            sessions = ChatStore(path).list_sessions(limit=sys.maxsize, bot_id=request.bot_id)
        except Exception as exc:
            _LOG.warning("the chat sessions were not read: %s", type(exc).__name__)
            return None
        return frozenset(
            session.id
            for session in sessions
            if session.schedule_id == request.schedule_id and session.message_count
        )

    def _may_start_again(
        self, request: RunRequest, schedule: dict[str, Any], deadline: datetime
    ) -> bool:
        """Wait a moment; whether the run may still start its turn after it.

        Not after a cancel or a shutdown, not past the time limit of the run, and not when the
        schedule was changed, paused or switched off while nothing ran.
        """
        left = self._pause()
        if self._clock() + timedelta(seconds=left) >= deadline:
            return False
        while left > 0 and not self._cancelled() and not self._detach.is_set():
            self._detach.wait(min(left, _POLL_SECONDS))
            left -= _POLL_SECONDS
        if self._cancelled() or self._detach.is_set() or self._clock() >= deadline:
            return False
        try:
            now = self.store.get(request.bot_id, request.schedule_id)
            wanted = request.trigger != "schedule" or bool(self.store.settings()["enabled"])
        except Exception:
            return False
        return wanted and {**now, "state": None} == {**schedule, "state": None}

    def _run_child(self, child: Child, deadline: datetime, timeout_minutes: int) -> _Turn:
        """The outcome of one child, from its events."""
        events: queue.Queue[dict[str, Any] | None] = queue.Queue()

        def read() -> None:
            try:
                for line in child.lines():
                    try:
                        payload = json.loads(line)
                    except (json.JSONDecodeError, TypeError):
                        payload = None
                    # What cannot be read may be a word of the agent: an event without a name.
                    events.put(payload if isinstance(payload, dict) else {})
            except Exception:
                _LOG.debug("the run's stdout reader stopped", exc_info=True)
                events.put({})
            finally:
                events.put(None)

        reader = threading.Thread(target=read, name="vt-schedule-stdout", daemon=True)
        reader.start()
        timed_out = False
        cancelled = False
        exit_code: int | None = None
        while True:
            if self._cancelled():
                cancelled = True
                child.kill_tree()
                break
            if self._clock() >= deadline:
                timed_out = True
                child.kill_tree()
                break
            code = child.wait(_POLL_SECONDS)
            if code is not None:
                exit_code = code
                break
        reader.join(timeout=_READER_GRACE_SECONDS)

        session_id: str | None = None
        message_id: str | None = None
        harness: str | None = None
        error: dict[str, str] | None = None
        result_seen = False
        read_to_the_end = False
        said: list[Any] = []
        while True:
            try:
                event = events.get_nowait()
            except queue.Empty:
                break
            if event is None:
                read_to_the_end = True
                continue
            # Every ``vth`` command names itself first; the start of a turn has a session.
            if event.get("event") != "start" or not event.keys() <= {"event", "command"}:
                said.append(event.get("event"))
            session = event.get("session")
            if isinstance(session, dict) and isinstance(session.get("harness"), str):
                harness = session["harness"]
            if session_id is None and isinstance(session, dict):
                candidate = session.get("id")
                if isinstance(candidate, str):
                    session_id = candidate
            if event.get("event") == "result" and event.get("ok") is True:
                result_seen = True
                data = event.get("data")
                if isinstance(data, dict):
                    message = data.get("message")
                    if isinstance(message, dict) and isinstance(message.get("id"), str):
                        message_id = message["id"]
                    if session_id is None and isinstance(data.get("session"), dict):
                        candidate = data["session"].get("id")
                        if isinstance(candidate, str):
                            session_id = candidate
            if event.get("event") == "error":
                payload = event.get("error")
                if isinstance(payload, dict) and isinstance(payload.get("code"), str):
                    error = {
                        "code": payload["code"],
                        "message": str(payload.get("message", "")),
                    }

        status = "failed"
        if cancelled:
            error = dict(_CANCELLED)
        elif timed_out:
            status = "timeout"
            error = {
                "code": "SCHEDULE_TIMEOUT",
                "message": f"the run took longer than {timeout_minutes} minutes and was stopped",
            }
        elif error is None and exit_code == 0 and result_seen:
            status = "ok"
        elif error is None:
            error = {"code": "SCHEDULE_FAILED", "message": child.stderr_tail()}
        # Certain that no turn began: the child failed by itself, all it wrote was read, and that
        # was its own start line and at most the one error it ended with.
        nothing = read_to_the_end and exit_code not in (None, 0) and said in ([], ["error"])
        return _Turn(status, error, session_id, message_id, harness, began=not nothing)

    def _refused_order(self, request: RunRequest, run_id: str, since: str) -> dict[str, str] | None:
        """The error of a turn whose order commands did not all go through, after its one alert.

        It asks the bots audit (every order command of this bot in a scheduled turn since
        ``since``: what the scope refused and what ended with an error) and the account trail
        (every order of this run). What cannot be read is logged and changes no run.
        """
        bot = request.bot_id
        try:
            lines = self.audit.read(sys.maxsize, "father" if bot == "father" else f"bot:{bot}")
            failed = [
                line
                for line in lines
                if line.get("ok") is False
                and line.get("origin") == "schedule"
                and line.get("command") in TARGET_OF
                and str(line.get("ts")) >= since
            ]
            codes = [str(line["code"]) for line in reversed(failed) if line.get("code")]
            codes += trail.run_errors(self.home / "connectors", f"bot:{bot}", run_id)
            if not failed and not codes:
                return None
            command = str(failed[-1]["command"]) if failed else "order"
            from vector_trading.services.alert_check import scheduled_order_refused

            message = scheduled_order_refused(
                self._alerts(),
                bot,
                request.schedule_id,
                command,
                codes[0] if codes else None,
                run_id,
            )
        except Exception as exc:
            _LOG.warning("the orders of run %s were not checked: %s", run_id, type(exc).__name__)
            return None
        return {"code": "SCHEDULE_ORDER_REFUSED", "message": message}

    def _alerts(self) -> AlertStore:
        from vector_trading.services.alerts import AlertStore
        from vector_trading.services.settings import load_settings

        return AlertStore(load_settings(self._environment()).db_path, self._clock)

    def _command_ended(self, run: dict[str, Any]) -> bool:
        """Whether an alert tells the person how this run of a command schedule ended."""
        try:
            from vector_trading.services.alert_check import scheduled_command_ended

            return scheduled_command_ended(self._alerts(), self.home, run)
        except Exception as exc:
            _LOG.warning("run %s raised no alert: %s", run["run_id"], type(exc).__name__)
            return False

    def _still_due(self, run: dict[str, Any]) -> bool:
        """Whether ``run`` never got its turn: one is handed over only after its due time was moved
        on (AGT-R5). The scheduler then starts that due time again or raises the alert for it."""
        if run.get("trigger") != "schedule" or run.get("due_at") is None:
            return False
        try:
            schedule = self.store.get(str(run["bot_id"]), str(run["schedule_id"]))
        except (BotError, OSError):
            return False
        return bool(schedule["state"]["next_run_at"] == run["due_at"])

    def _run_cut(self, run: dict[str, Any]) -> bool:
        """The one alert of a run that a stopped process left behind; whether it could be raised."""
        try:
            from vector_trading.services.alert_check import scheduled_run_cut

            ids = (str(run["bot_id"]), str(run["schedule_id"]))
            scheduled_run_cut(self._alerts(), *ids, run["error"]["code"], str(run["run_id"]))
        except Exception as exc:
            _LOG.warning("the cut run %s raised no alert: %s", run["run_id"], type(exc).__name__)
            return False
        return True

    def report_lost(self, request: RunRequest, run_id: str, code: str) -> None:
        """The one alert of a run that failed, or a due time given up, because no turn started."""
        try:
            from vector_trading.services.alert_check import scheduled_turn_lost

            scheduled_turn_lost(self._alerts(), request.bot_id, request.schedule_id, code, run_id)
        except Exception as exc:
            _LOG.warning("the lost run %s raised no alert: %s", run_id, type(exc).__name__)

    def _tell(self, request: RunRequest, info: dict[str, Any]) -> None:
        """The run's one row in the activity list (Spec 30 section 14.14): ``chat send`` and the
        guard write none for a scheduled turn. A skipped, cancelled or open run has no row."""
        kind = {"ok": "finished", "failed": "failed"}.get(str(info["status"]))
        if kind is None or (info["error"] or {}).get("code") == "CANCELLED":
            return
        from vector_trading.services.agent_events import AgentEvents
        from vector_trading.services.settings import load_settings

        session = info["session_id"]
        details = {"code": info["error"]["code"]} if info["error"] else {}
        try:
            command = self._command_to_confirm(session) if kind == "finished" else None
            if command is not None:
                kind, details = "confirm", {"command": command}
            db_path = load_settings(self._environment()).db_path
        except Exception as exc:
            _LOG.warning("run %s has no activity row: %s", info["run_id"], type(exc).__name__)
            return
        AgentEvents(self.home, db_path, self._clock).record(
            kind,
            request.bot_id,
            session=session,
            schedule=request.schedule_id,
            details=details,
        )

    def _command_to_confirm(self, session_id: str | None) -> str | None:
        """The command the person must confirm after a turn of this chat, else ``None``."""
        if session_id is None:
            return None
        from vector_trading.services.chat import ChatStore, get_db_path

        session = ChatStore(get_db_path(self.home)).get_session(session_id)
        needs = None if session is None or session.work is None else session.work["needs"]
        return None if needs is None else str(needs["command"])

    # -- final state and audit -----------------------------------------------------------------

    def _update_state(self, request: RunRequest, info: dict[str, Any], finished_at: str) -> None:
        self.store.set_state(
            request.bot_id,
            request.schedule_id,
            last_run_id=info["run_id"],
            last_status=info["status"],
            last_started_at=info["started_at"],
            last_finished_at=finished_at,
        )

    def _write_audit(self, request: RunRequest, info: dict[str, Any], code: str | None) -> None:
        origin = "schedule" if request.trigger == "schedule" else origin_of(os.environ)
        self.audit.write(
            kind="run",
            actor=request.actor,
            origin=origin,
            command="bots schedules run",
            target=request.bot_id,
            ok=info["status"] == "ok",
            code=code,
            exit=None,
            duration_ms=int(info.get("duration_ms") or 0),
        )
