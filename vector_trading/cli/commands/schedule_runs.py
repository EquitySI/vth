"""``bots schedules run``, ``runs``, ``log``, ``board``, ``run-due`` and ``daemon`` (Spec 32
sections 10.10, 10.12, 10.15 and 10.17).

``run`` executes one schedule now in this process and streams the runner's events; ``runs`` lists
the recorded runs of a bot; ``log`` shows the run log of one command run (the callers that may
read a bot's ``runs`` may read its logs; the phone may not); ``board`` gives the runs and the fire
times to come of every schedule over a window; ``run-due`` makes one scheduler pass for the
operating system's scheduler; ``daemon`` holds the scheduler lock in the foreground until
SIGINT or SIGTERM.

The commands are added to the ``bots schedules`` group that ``cli/commands/schedules.py`` creates.
``run``, ``runs``, ``log`` and ``board`` are gateway commands; ``run-due`` and ``daemon`` are not,
because the phone and the desktop app do not start schedulers.

This module does not use ``from __future__ import annotations``: Typer reads the real annotation
objects, so an optional positional stays a positional.
"""

import json
import logging
import os
import re
import signal
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any

import typer

from vector_trading.cli import render
from vector_trading.cli.runner import Env, Result, cmd

if TYPE_CHECKING:
    from vector_trading.services.bots.schedule_store import ScheduleStore

logger = logging.getLogger("vector_trading.schedules")

__all__ = ["add"]

#: The UTC text of ``--now`` and of every timestamp in the JSON data (Spec 32 section 10).
_UTC_TEXT_RE = re.compile(r"\A\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\Z", re.ASCII)
_UTC_FORMAT = "%Y-%m-%dT%H:%M:%SZ"

#: The longest single wait of the daemon in seconds: so soon it hears SIGINT and SIGTERM.
_POLL_S = 0.2


def _clock() -> datetime:
    """The current time of the commands (UTC, aware)."""
    return datetime.now(UTC)


def _store(env: Env) -> "ScheduleStore":
    """The schedule store of the home of this call."""
    from vector_trading.services.bots.authority import actor_name, origin_of
    from vector_trading.services.bots.schedule_store import ScheduleStore

    return ScheduleStore(
        env.settings.home,
        _clock,
        actor=actor_name(os.environ),
        origin=origin_of(os.environ),
    )


def _parse_now(text: str) -> datetime:
    """``--now``: an absolute UTC time written ``YYYY-MM-DDTHH:MM:SSZ`` (10.2)."""
    from vector_trading.services.bots.errors import ScheduleInvalid

    if _UTC_TEXT_RE.match(text) is None:
        raise ScheduleInvalid(f"invalid time '{text}': use YYYY-MM-DDTHH:MM:SSZ", reason="time")
    try:
        return datetime.strptime(text, _UTC_FORMAT).replace(tzinfo=UTC)
    except ValueError:
        raise ScheduleInvalid(
            f"invalid time '{text}': use YYYY-MM-DDTHH:MM:SSZ", reason="time"
        ) from None


def _fixed_clock(value: datetime) -> Callable[[], datetime]:
    """A clock that always returns ``value`` (the ``--now`` drill of 10.12)."""

    def clock() -> datetime:
        return value

    return clock


def _started_text(value: Any) -> str | None:
    """A UTC timestamp as ``YYYY-MM-DD HH:MM:SS`` for the run table."""
    if not isinstance(value, str) or len(value) < 20:
        return None
    return value[:19].replace("T", " ")


def _duration_text(milliseconds: Any) -> str:
    """A run duration as compact text (``7 s``, ``3 min 6 s``)."""
    if not isinstance(milliseconds, int) or isinstance(milliseconds, bool):
        return "-"
    seconds = max(0, milliseconds) // 1000
    if seconds < 60:
        return f"{seconds} s"
    minutes, rest = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes} min {rest} s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes} min"


def _error_text(error: Any) -> str:
    """A run error as ``CODE: message`` or ``-``."""
    if not isinstance(error, dict):
        return "-"
    code = str(error.get("code") or "")
    message = str(error.get("message") or "").replace("\n", " ").strip()
    if code and message:
        return f"{code}: {message}"
    return code or message or "-"


def _run_text(run: dict[str, Any]) -> str:
    """The text form of one ``run`` result (Spec 32 section 10.10)."""
    lines = [f"Run {run['run_id']}: {run['status']}"]
    if run.get("session_id"):
        lines.append(f"Session: {run['session_id']}")
    error = run.get("error")
    if isinstance(error, dict):
        message = str(error.get("message") or "").replace("\n", " ").strip()
        lines.append(f"Error [{error.get('code')}]: {message}")
    return "\n".join(lines)


def _run_due_text(data: dict[str, Any]) -> str:
    """The text form of ``run-due`` (Spec 32 section 10.12)."""
    if data["status"] == "busy":
        return "Another scheduler runs for this home"
    if data["status"] == "paused":
        return "All schedules are paused"
    lines = [f"Started {len(data['started'])} run(s), skipped {len(data['skipped'])}"]
    for run in data["started"]:
        lines.append(f"Run {run['run_id']}: {run['status']}")
    for run in data["skipped"]:
        lines.append(f"Skipped {run['run_id']}: {run['reason']}")
    return "\n".join(lines)


def _board_text(data: dict[str, Any]) -> str:
    """The run table and the fire times to come of ``board`` (Spec 32 section 10.15)."""
    rows = [
        {
            "started": _started_text(run["started_at"]),
            "bot": run["bot_id"],
            "schedule": run["schedule_id"],
            "status": run["status"],
            "duration": _duration_text(run["duration_ms"]),
            "session": run.get("session_id"),
        }
        for run in data["runs"]
    ]
    table = render.table(
        rows,
        [
            ("started", "Started (UTC)", "l"),
            ("bot", "Bot", "l"),
            ("schedule", "Schedule", "l"),
            ("status", "Status", "l"),
            ("duration", "Duration", "r"),
            ("session", "Session", "l"),
        ],
    )
    lines = [
        f"{item['due_at'][:16].replace('T', ' ')} UTC  {item['bot_id']}  {item['schedule_id']}"
        for item in data["upcoming"]
    ]
    return render.join(table, "Next:\n" + ("\n".join(lines) if lines else "(none)"))


def _holder_text(root: Path) -> str:
    """The message of a scheduler lock that another process holds (Spec 32 section 10.12)."""
    from vector_trading.services.bots.paths import scheduler_file

    try:
        payload = json.loads(scheduler_file(root).read_text(encoding="utf-8"))
        pid = int(payload["pid"])
        host = str(payload["host"])
    except (OSError, ValueError, KeyError, TypeError):
        return "another scheduler runs for this home"
    return f"another scheduler runs for this home (pid {pid}, {host})"


def _wait(stop: threading.Event, seconds: float) -> None:
    """Wait ``seconds``, or until ``stop``. Python runs a signal handler in the main thread only,
    and one long wait does not wake up for a signal that the system gave to another thread."""
    until = time.monotonic() + seconds
    while (left := until - time.monotonic()) > 0:
        if stop.wait(min(left, _POLL_S)):
            return


def _install_stop_handlers(stop: threading.Event) -> Callable[[], None]:
    """Stop the daemon loop on SIGINT/SIGTERM and return a function that restores the handlers."""
    previous: dict[int, Any] = {}

    def handler(_signum: int, _frame: Any) -> None:
        stop.set()

    for name in ("SIGINT", "SIGTERM"):
        signum = getattr(signal, name, None)
        if signum is None:
            continue
        try:
            previous[signum] = signal.getsignal(signum)
            signal.signal(signum, handler)
        except (OSError, ValueError):
            previous.pop(signum, None)

    def restore() -> None:
        for signum, old in previous.items():
            try:
                signal.signal(signum, old)
            except (OSError, ValueError):
                continue

    return restore


def add(app: typer.Typer) -> None:
    """Register the run commands on the ``bots schedules`` group."""

    # -- run now ------------------------------------------------------------------------------

    @cmd(app, "run", "vt.bots.schedules.run.v1", group="bots schedules", stream=True)
    def schedules_run(
        env: Env,
        bot_id: Annotated[str, typer.Argument(help="Bot id.")],
        schedule_id: Annotated[str, typer.Argument(help="Schedule id.")],
    ) -> Result:
        """Run one schedule now and wait for it."""
        from vector_trading.services.bots._lock import bots_lock
        from vector_trading.services.bots.authority import actor_name, require_target
        from vector_trading.services.bots.errors import BotForbidden, ScheduleBusy
        from vector_trading.services.bots.model import load_bot
        from vector_trading.services.bots.paths import bots_root
        from vector_trading.services.bots.schedule_model import RunBusy, RunRequest
        from vector_trading.services.bots.schedule_runner import Runner

        root = bots_root(env.settings.home)
        with bots_lock(root):
            require_target(root, os.environ, "bots schedules run", bot_id, "self-or-member")
        store = _store(env)
        store.get(bot_id, schedule_id)
        bot = load_bot(root / bot_id)
        if not bot.enabled:
            raise BotForbidden(
                f"bot '{bot_id}' is disabled; enable it with: vth bots enable {bot_id}",
                reason="disabled",
            )
        max_slots = int(store.settings()["max_concurrent_runs"])

        runner = Runner(env.settings.home, _clock, cancel=env.cancel)
        request = RunRequest(
            home=env.settings.home,
            bot_id=bot_id,
            schedule_id=schedule_id,
            trigger="manual",
            actor=actor_name(os.environ),
            due_at=None,
        )
        try:
            claim = runner.claim(bot_id, max_slots)
        except RunBusy as busy:
            if busy.reason == "overlap":
                raise ScheduleBusy(
                    f"bot '{bot_id}' is already running a scheduled turn", reason="overlap"
                ) from None
            raise ScheduleBusy(
                f"{max_slots} scheduled turns are already running; try again later",
                reason="capacity",
            ) from None
        started = runner.start(request, claim)
        env.event("run", run=started)
        final = runner.finish(request, claim, started)
        return Result(
            "vt.bots.schedules.run.v1",
            final,
            _run_text(final),
            exit_code=0 if final["status"] == "ok" else 1,
        )

    # -- runs ---------------------------------------------------------------------------------

    @cmd(app, "runs", "vt.bots.schedules.runs.v1", group="bots schedules")
    def schedules_runs(
        env: Env,
        bot_id: Annotated[str, typer.Argument(help="Bot id.")],
        schedule_id: Annotated[
            str | None, typer.Argument(help="Only the runs of this schedule.")
        ] = None,
        limit: Annotated[
            int, typer.Option("--limit", help="Newest runs to show, 1 to 500 (default 50).")
        ] = 50,
        status: Annotated[
            str | None,
            typer.Option(
                "--status",
                help="running, ok, failed, timeout or skipped.",
            ),
        ] = None,
    ) -> Result:
        """List the recorded runs of one bot, newest first."""
        items = _store(env).runs(bot_id, schedule_id, limit=limit, status=status)
        rows = [
            {
                "run_id": item["run_id"],
                "status": item["status"],
                "started": _started_text(item["started_at"]),
                "duration": _duration_text(item["duration_ms"]),
                "session": item.get("session_id"),
                "error": _error_text(item.get("error")),
            }
            for item in items
        ]
        text = render.table(
            rows,
            [
                ("run_id", "Run", "l"),
                ("status", "Status", "l"),
                ("started", "Started (UTC)", "l"),
                ("duration", "Duration", "r"),
                ("session", "Session", "l"),
                ("error", "Error", "l"),
            ],
        )
        data = {
            "bot_id": bot_id,
            "schedule_id": schedule_id,
            "items": items,
            "total": len(items),
        }
        return Result("vt.bots.schedules.runs.v1", data, text)

    # -- the run log of one command run --------------------------------------------------------

    @cmd(app, "log", "vt.bots.schedules.log.v1", group="bots schedules")
    def schedules_log(
        env: Env,
        bot_id: Annotated[str, typer.Argument(help="Bot id.")],
        run_id: Annotated[str, typer.Argument(help="Run id, as bots schedules runs lists it.")],
        tail: Annotated[
            int | None,
            typer.Option("--tail", help="Only the last N lines, 1 to 2000."),
        ] = None,
    ) -> Result:
        """Show the run log of one command run: its output, exit code and status."""
        from vector_trading.services.bots.errors import ScheduleInvalid
        from vector_trading.services.bots.ids import check_bot_id
        from vector_trading.services.bots.model import load_bot
        from vector_trading.services.bots.paths import bots_root
        from vector_trading.services.bots.run_logs import MAX_TAIL_LINES, read_log

        root = bots_root(env.settings.home)
        load_bot(root / check_bot_id(bot_id, creating=False))
        if tail is not None and not 1 <= tail <= MAX_TAIL_LINES:
            raise ScheduleInvalid(f"--tail must be 1 to {MAX_TAIL_LINES}", reason="limit")
        found = [item for item in _store(env).runs(bot_id, limit=500) if item["run_id"] == run_id]
        if not found:
            raise ScheduleInvalid(
                f"bot '{bot_id}' has no run '{run_id}'; list them with: "
                f"vth bots schedules runs {bot_id}",
                reason="run",
            )
        run = found[0]
        lines = read_log(root, bot_id, run_id, tail=tail) if run.get("log") else None
        if lines is None:
            raise ScheduleInvalid(
                f"run '{run_id}' of bot '{bot_id}' has no run log: only a command run that "
                "started keeps one, for the newest 200 runs of the bot",
                reason="log",
            )
        data = {
            "bot_id": bot_id,
            "run_id": run_id,
            "schedule_id": run.get("schedule_id"),
            "status": run.get("status"),
            "exit_code": run.get("exit_code"),
            "lines": lines,
            "tail": tail,
        }
        return Result("vt.bots.schedules.log.v1", data, "\n".join(lines))

    # -- the runs board -----------------------------------------------------------------------

    @cmd(app, "board", "vt.bots.schedules.board.v1", group="bots schedules")
    def schedules_board(
        env: Env,
        range_name: Annotated[
            str, typer.Option("--range", help="24h (default) or 7d back from now.")
        ] = "24h",
        bot: Annotated[str | None, typer.Option("--bot", help="Only this bot.")] = None,
        status: Annotated[
            str | None,
            typer.Option("--status", help="Only runs that are running, ok, failed, ..."),
        ] = None,
    ) -> Result:
        """Show the runs of every schedule and the fire times to come."""
        data = _store(env).board(range_name=range_name, bot_id=bot, status=status)
        return Result("vt.bots.schedules.board.v1", data, _board_text(data))

    # -- one pass for the operating system's scheduler ----------------------------------------

    @cmd(
        app,
        "run-due",
        "vt.bots.schedules.run_due.v1",
        group="bots schedules",
        gateway=False,
    )
    def schedules_run_due(
        env: Env,
        now: Annotated[
            str | None,
            typer.Option("--now", help="Evaluate as if this UTC time were now (drills)."),
        ] = None,
    ) -> Result:
        """Run one scheduler pass for the operating system's scheduler."""
        from vector_trading.services.bots.schedule_runner import Runner
        from vector_trading.services.bots.scheduler import run_due, utc_now

        fixed = _parse_now(now) if now is not None else None
        clock = utc_now if fixed is None else _fixed_clock(fixed)
        home = env.settings.home
        data = run_due(home, clock, Runner(home, clock))
        return Result("vt.bots.schedules.run_due.v1", data, _run_due_text(data))

    # -- foreground loop ----------------------------------------------------------------------

    @cmd(
        app,
        "daemon",
        "vt.bots.schedules.daemon.v1",
        group="bots schedules",
        gateway=False,
    )
    def schedules_daemon(env: Env) -> Result:
        """Run the scheduler loop in the foreground until SIGINT or SIGTERM."""
        from vector_trading.services.bots.errors import ScheduleBusy
        from vector_trading.services.bots.paths import bots_root
        from vector_trading.services.bots.schedule_runner import Runner
        from vector_trading.services.bots.scheduler import Scheduler, utc_now

        home = env.settings.home
        clock = utc_now
        scheduler = Scheduler(home, clock, Runner(home, clock), host="daemon")
        if not scheduler.try_acquire():
            message = _holder_text(bots_root(home))
            scheduler.shutdown()
            raise ScheduleBusy(message, reason="scheduler")
        stop = threading.Event()
        restore = _install_stop_handlers(stop)
        ticks = 0
        try:
            label = home.name or str(home)
            typer.echo(f"Scheduler running for {label}; stop with Ctrl-C", err=True)
            while not stop.is_set():
                try:
                    scheduler.tick()
                    ticks += 1
                except Exception as exc:  # one bad tick must not stop the loop
                    logger.warning("scheduler tick failed: %s", exc)
                _wait(stop, scheduler.wait_seconds(clock()))
        finally:
            restore()
            scheduler.shutdown()
        return Result(
            "vt.bots.schedules.daemon.v1",
            {"stopped": True, "ticks": ticks},
            "",
        )
