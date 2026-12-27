"""The main's side of a command schedule that runs on a worker (FINAL-09, Spec 42 section 4.1).

:meth:`CommandDispatch.run` checks the command's pins, builds its spec, asks the one worker the
schedule names whether it takes the command, and then sends it as a job of the registry: the run
line gets the worker's ``node_id`` and the ``job_id`` before the job is sent. There is no other
worker to fall back to and no retry: a worker that is not ready gives :class:`NotRun` (the run is
``skipped`` with reason ``placement``), and one that stops answering gives ``failed`` with the code
``LOST``, because the command may have run.

:func:`end_run` writes the end of a dispatched run, once, from whoever learns it: the call that
follows the job, or ``recovery`` after a restart of the main. It writes only when the bot still has
that run open with that job, so a bot deleted and made again never gets the log of the old one.
"""

from __future__ import annotations

import contextlib
import logging
import os
import threading
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from vector_trading.errors import ConfigError
from vector_trading.services.bots._lock import bots_lock
from vector_trading.services.bots.audit import BotAudit
from vector_trading.services.bots.authority import origin_of
from vector_trading.services.bots.commands import CommandRegistry
from vector_trading.services.bots.errors import BotError
from vector_trading.services.bots.paths import bots_root, runs_file
from vector_trading.services.bots.run_logs import write_log
from vector_trading.services.bots.schedule_model import RUN_FIELDS, merge_run_lines, run_info
from vector_trading.services.bots.schedule_store import ScheduleStore
from vector_trading.services.dispatch import client, dispatcher, importer, placement, readiness
from vector_trading.services.dispatch.command_spec import COMMAND_KIND, command_spec
from vector_trading.services.dispatch.facts import Facts
from vector_trading.services.job_registry import TERMINAL, JobRegistry
from vector_trading.services.remote import node_watch
from vector_trading.services.remote.nodes import node_store
from vector_trading.services.settings import load_settings

_LOG = logging.getLogger(__name__)

_FMT: Final = "%Y-%m-%dT%H:%M:%SZ"
SCHEMA: Final = "vt.bots.command.v1"
IMPORT_FAILED: Final = "IMPORT_FAILED"


class NotRun(Exception):
    """The command was not started anywhere: how the run ends (``skipped`` or ``failed``)."""

    def __init__(self, status: str, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.reason = "placement" if status == "skipped" else None
        self.error = {"code": code, "message": message}


class Detached(Exception):
    """The main is stopping: the job goes on at the worker and recovery takes its result."""


def job_argv(bot_id: str, command_id: str, run_id: str) -> list[str]:
    """What the job row keeps of a command's job: which run it is of, never its content."""
    return [*COMMAND_KIND.split(), bot_id, command_id, run_id]


def job_ids(argv: Any) -> tuple[str, str, str] | None:
    """``(bot_id, command_id, run_id)`` of a job row's argv."""
    words = COMMAND_KIND.split()
    if not isinstance(argv, list) or len(argv) != len(words) + 3 or argv[: len(words)] != words:
        return None
    return str(argv[-3]), str(argv[-2]), str(argv[-1])


# -- the end of a run -----------------------------------------------------------------------------


def _failed(code: str, message: str, status: str = "failed") -> dict[str, Any]:
    return {
        "status": status,
        "exit_code": None,
        "error": {"code": code, "message": message},
        "log": None,
        "cut": False,
        "duration_ms": 0,
    }


def outcome_of(job: Mapping[str, Any] | None) -> dict[str, Any]:
    """How a run ends whose job ended with no outcome of the command (or has no row any more)."""
    if job is None:
        return _failed("LOST", "the job of this run is no longer in the job registry")
    error = job["error"] or {}
    code = str(error.get("code") or "SCHEDULE_FAILED")
    message = str(error.get("message") or f"the job ended {job['state']}")
    if job["state"] == "lost":
        return _failed("LOST", message)
    if job["state"] == "cancelled":
        return _failed("CANCELLED", message)
    if code == "TIME_LIMIT":
        return _failed("SCHEDULE_TIMEOUT", message, "timeout")
    return _failed(code, message)


def _open(run: Mapping[str, Any]) -> bool:
    """True while the end of a dispatched run may be written: it runs, or its result failed the
    hash check and a person may import it again."""
    error = run["error"] or {}
    return run["status"] == "running" or (
        run["status"] == "failed" and error.get("code") == IMPORT_FAILED
    )


def end_run(
    home: Path,
    clock: Callable[[], datetime],
    job_id: str,
    argv: Any,
    outcome: Mapping[str, Any],
) -> dict[str, Any] | None:
    """Write the last line of the run of job ``job_id`` with its log, state and audit line, and
    return the run as it is then; ``None`` when the bot has no such run of this job."""
    ids = job_ids(argv)
    if ids is None:
        return None
    bot_id, command_id, run_id = ids
    root = bots_root(home)
    store = ScheduleStore(home, clock)
    with bots_lock(root):
        found = merge_run_lines(_lines(runs_file(root, bot_id)))
        run = next((r for r in found if r["run_id"] == run_id), None)
        if run is None or run["job_id"] != job_id:
            return None
        if not _open(run):
            return run
        finished = clock().astimezone(UTC)
        stamp = finished.strftime(_FMT)
        log = run["log"]
        if outcome["log"] is not None:
            exit_code = outcome["exit_code"]
            log = write_log(
                root,
                bot_id,
                run_id,
                header=(
                    f"# run {run_id}: bot {bot_id}, command {command_id}, started "
                    f"{run['started_at']}, on worker {run['node_id']}"
                ),
                output=str(outcome["log"]).encode("utf-8", "replace"),
                footer=(
                    f"# exit {'none' if exit_code is None else exit_code}, status "
                    f"{outcome['status']}, finished {stamp}"
                ),
                cut=bool(outcome["cut"]),
            )
        started = datetime.strptime(run["started_at"], _FMT).replace(tzinfo=UTC)
        final = {
            **{key: run[key] for key in RUN_FIELDS},
            "finished_at": stamp,
            "status": outcome["status"],
            "reason": outcome.get("reason"),
            "error": outcome["error"],
            "exit_code": outcome["exit_code"],
            "log": log,
            "duration_ms": max(0, int((finished - started).total_seconds() * 1000)),
        }
        info = run_info(store.append_run(final))
        _keep_state(store, info)
        error = info["error"] or {}
        BotAudit(root, clock).write(
            kind="run",
            actor=str(info["actor"]),
            origin="schedule" if info["trigger"] == "schedule" else origin_of(os.environ),
            command="bots schedules run",
            target=bot_id,
            ok=info["status"] == "ok",
            code=error.get("code"),
            exit=None,
            duration_ms=int(info["duration_ms"]),
        )
    _tell(home, clock, info)
    return info


def _tell(home: Path, clock: Callable[[], datetime], run: Mapping[str, Any]) -> None:
    """The one alert of a run that did not end well, whoever learned its end."""
    from vector_trading.services.alert_check import scheduled_command_ended
    from vector_trading.services.alerts import AlertStore

    try:
        db_path = load_settings({**os.environ, "VT_HOME": str(home)}).db_path
        scheduled_command_ended(AlertStore(db_path, clock), home, run)
    except Exception as exc:
        _LOG.warning("run %s raised no alert: %s", run["run_id"], type(exc).__name__)


def _lines(path: Path) -> list[str]:
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []


def _keep_state(store: ScheduleStore, info: Mapping[str, Any]) -> None:
    """The schedule's last run, unless a later one was already noted."""
    bot_id, schedule_id = str(info["bot_id"]), str(info["schedule_id"])
    with contextlib.suppress(BotError):
        last = store.get(bot_id, schedule_id)["state"]["last_started_at"]
        if last is None or last <= info["started_at"]:
            store.set_state(
                bot_id,
                schedule_id,
                last_run_id=info["run_id"],
                last_status=info["status"],
                last_started_at=info["started_at"],
                last_finished_at=info["finished_at"],
            )


def take(
    home: Path, clock: Callable[[], datetime], bundle: Path, job_id: str, argv: Any
) -> dict[str, Any]:
    """Read the outcome in a checked bundle and end its run; the importer of this kind."""
    ids = job_ids(argv)
    if ids is None:
        raise ConfigError(f"job {job_id} does not say which command run it is of")
    outcome = importer.read_command(bundle, *ids)
    end_run(home, clock, job_id, argv, outcome)
    return {key: outcome[key] for key in ("status", "exit_code", "error", "duration_ms")}


def envelope(argv: Any, result: Mapping[str, Any] | None, dispatch: dict[str, Any]) -> Any:
    """What the job row keeps when the worker handed the command's outcome back: the job failed
    when the command did."""
    if result is None:
        error: Any = {"code": "CRASHED", "message": "the worker handed no outcome back"}
        return {"ok": False, "error": error}
    if result["status"] != "ok":
        return {"ok": False, "error": result["error"]}
    ids = job_ids(argv) or ("", "", "")
    data = {
        "bot_id": ids[0],
        "command_id": ids[1],
        "schedule_run_id": ids[2],
        "status": result["status"],
        "exit_code": result["exit_code"],
        "duration_ms": result["duration_ms"],
        "dispatch": dispatch,
    }
    return {"ok": True, "schema": SCHEMA, "data": data}


def open_runs(home: Path, bot_id: str, *, but: str | None = None) -> list[dict[str, Any]]:
    """The dispatched runs of a bot that have not ended, less the run ``but``."""
    found = merge_run_lines(_lines(runs_file(bots_root(home), bot_id)))
    return [r for r in found if r["status"] == "running" and r["job_id"] and r["run_id"] != but]


# -- placing and following ------------------------------------------------------------------------


class _Hooks(dispatcher.Hooks):
    """The dispatcher's waits: they end early when the run is cancelled or the main stops."""

    detach: threading.Event | None = None

    def cancelled(self) -> bool:
        return bool(getattr(self.cancel, "cancelled", False))

    def sleep(self, seconds: float) -> None:
        if self.detach is None:
            time.sleep(seconds)
        elif self.detach.wait(seconds):
            raise Detached


class CommandDispatch:
    """Runs registered commands of the bots of one home on the worker their schedule names."""

    def __init__(
        self,
        home: Path,
        clock: Callable[[], datetime],
        *,
        cancel: Any = None,
        detach: threading.Event | None = None,
        environ: Mapping[str, str] | None = None,
        monotonic: Callable[[], float] = time.monotonic,
        poll: float = dispatcher.POLL_SECONDS,
        lost_after: float = dispatcher.LOST_SECONDS,
        start_wait: float = dispatcher.START_WAIT_SECONDS,
    ) -> None:
        self.home = Path(home)
        self._clock = clock
        self._environ = environ
        self.hooks = _Hooks(
            cancel=cancel,
            clock=monotonic,
            poll=poll,
            lost_after=lost_after,
            start_wait=start_wait,
            wall=clock,
        )
        self.hooks.detach = detach

    @property
    def settings(self) -> Any:
        return load_settings({**os.environ, "VT_HOME": str(self.home)})

    def _check(self, spec: dict[str, Any], node: dict[str, Any]) -> placement.Candidate:
        state, reason, report = node_watch.ask(self.home, node)
        node_watch.record(self.home, node["id"], state, reason, report)
        verdict = readiness.verdict(spec, report) if state == "connected" else None
        return placement.Candidate(node, state, reason, verdict)

    def _place(self, spec: dict[str, Any], on: str) -> placement.Placement:
        if on in (placement.AUTO, placement.MAIN):
            raise ConfigError(f"a command does not run on a worker with on '{on}'")
        nodes = node_store(self.home).list_nodes()
        return placement.place(COMMAND_KIND, on, nodes, lambda node: self._check(spec, node))

    def run(self, bot_id: str, name: str, on: str, started: Mapping[str, Any]) -> dict[str, Any]:
        """Run command ``name`` of ``bot_id`` on the worker ``on`` as the run ``started``; returns
        the run as it ended, or still ``running`` when recovery is to end it."""
        run_id = str(started["run_id"])
        try:
            record = CommandRegistry(self.home, self._clock).verify(bot_id, name)
            environ = os.environ if self._environ is None else self._environ
            spec = command_spec(record, bot_id=bot_id, run_id=run_id, environ=environ)
        except BotError as exc:
            raise NotRun("failed", exc.code, str(exc)) from None
        except ConfigError as exc:
            raise NotRun("skipped", "PLACEMENT_REFUSED", str(exc)) from None
        try:
            chosen = self._place(spec, on)
        except (ConfigError, OSError) as exc:
            raise NotRun("skipped", "PLACEMENT_REFUSED", str(exc)) from None
        node = chosen.node
        if node is None:
            raise NotRun("skipped", "PLACEMENT_REFUSED", "no worker was chosen")
        settings = self.settings
        registry = JobRegistry(settings.data_dir)
        argv = job_argv(bot_id, name, run_id)
        job_id, _ = registry.open(
            command=COMMAND_KIND,
            argv=argv,
            stdin=None,
            kind="stream",
            caller=str(started["actor"]),
        )
        facts = Facts(settings.data_dir)
        facts.follow(job_id, os.getpid())
        try:
            registry.place(job_id, node["id"], chosen.reason)
            line = {**{key: started[key] for key in RUN_FIELDS}, "node_id": node["id"]}
            running = ScheduleStore(self.home, self._clock).append_run({**line, "job_id": job_id})
            outcome = self._dispatch(settings, registry, facts, node, job_id, argv, spec, chosen)
        except Detached:
            return run_info(running)
        finally:
            facts.unfollow(job_id)
        if outcome is None:
            return run_info(running)
        return end_run(self.home, self._clock, job_id, argv, outcome) or run_info(running)

    def _dispatch(
        self,
        settings: Any,
        registry: JobRegistry,
        facts: Facts,
        node: dict[str, Any],
        job_id: str,
        argv: list[str],
        spec: dict[str, Any],
        chosen: placement.Placement,
    ) -> dict[str, Any] | None:
        """Send, follow and take the job; its outcome, or ``None`` while its result waits."""
        refused = self._start(registry, node, job_id, spec)
        if refused is not None:
            return refused
        try:
            view = dispatcher._follow(self.home, node, registry, job_id, self.hooks, facts)
        except (ConfigError, OSError) as exc:  # lost, revoked, or no record of the job there
            registry.settle(job_id, "lost", "LOST", str(exc))
            return outcome_of(registry.get(job_id))
        error = view.get("error") or {}
        if view["state"] != "succeeded":
            if view["state"] == "lost":
                registry.settle(job_id, "lost", "LOST", str(error.get("message") or "lost"))
            else:
                registry.finish(job_id, {"ok": False, "error": error})
            self._acknowledge(node, job_id)
            return outcome_of(registry.get(job_id))
        job_spec = {"kind": COMMAND_KIND, "argv": argv}
        try:
            result = dispatcher.take_result(
                self.home, settings, None, node, job_id, job_spec, view, None, self.hooks
            )
        except dispatcher.ResultWaiting:
            return None
        except dispatcher.ImportFailed as exc:
            registry.settle(job_id, "failed", IMPORT_FAILED, str(exc))
            return outcome_of(registry.get(job_id))
        except (ConfigError, OSError, ValueError) as exc:
            registry.settle(job_id, "failed", "IMPORT_REFUSED", str(exc))
            return outcome_of(registry.get(job_id))
        dispatch = {
            "job_id": job_id,
            "where": f"{node['name']} ({node['id']})",
            "worker_id": node["id"],
            "placement": chosen.reason,
        }
        registry.finish(job_id, envelope(argv, result, dispatch))
        return outcome_of(registry.get(job_id))  # the run was ended with its log by the import

    def _start(
        self, registry: JobRegistry, node: dict[str, Any], job_id: str, spec: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Send the job; the outcome when it did not start. Only a worker that says it has no
        such job proves that: silence after a send does not, and the command may have run."""
        try:
            dispatcher.submit(self.home, node, registry, job_id, spec, self.hooks)
            return None
        except client.WorkerRefused as exc:
            text = str(exc)
        except (ConfigError, OSError) as exc:
            text = str(exc)
            try:
                client.status(self.home, node, job_id)
                return None  # it did start: follow it
            except client.WorkerRefused as answer:
                if answer.kind != "JOB_NOT_FOUND":
                    return self._unknown(registry, job_id, text)
            except (ConfigError, OSError):
                return self._unknown(registry, job_id, text)
        registry.settle(job_id, "failed", "START_FAILED", text)
        if self.hooks.cancelled():
            return _failed("CANCELLED", "the run was cancelled")
        message = f"worker {node['name']} ({node['id']}) did not take the command: {text}"
        return {**_failed("PLACEMENT_REFUSED", message, "skipped"), "reason": "placement"}

    @staticmethod
    def _unknown(registry: JobRegistry, job_id: str, text: str) -> dict[str, Any]:
        message = f"{text}; whether the command ran there is unverifiable"
        registry.settle(job_id, "lost", "LOST", message)
        return outcome_of(registry.get(job_id))

    def _acknowledge(self, node: dict[str, Any], job_id: str) -> None:
        with contextlib.suppress(ConfigError, OSError):
            client.acknowledge(self.home, node, job_id)

    def settle_open(self, bot_id: str, run_id: str) -> dict[str, Any] | None:
        """Ask about the bot's earlier dispatched runs no call follows any more (the main stopped
        while they ran); the first one that has still not ended, or ``None``."""
        from vector_trading.services.dispatch import recovery

        for run in open_runs(self.home, bot_id, but=run_id):
            settings = self.settings
            main = recovery.Main(self.home, settings, None, JobRegistry(settings.data_dir))
            job_id = str(run["job_id"])
            job = main.registry.get(job_id)
            if job is not None and job["state"] not in TERMINAL:
                with contextlib.suppress(ConfigError, OSError):
                    recovery.check(main, job_id)
                job = main.registry.get(job_id)
            if job is not None and job["state"] not in TERMINAL:
                return run
            argv = job_argv(bot_id, "command", str(run["run_id"])) if job is None else job["argv"]
            end_run(self.home, self._clock, job_id, argv, outcome_of(job))
        return None


__all__ = [
    "CommandDispatch",
    "Detached",
    "NotRun",
    "end_run",
    "envelope",
    "job_argv",
    "job_ids",
    "open_runs",
    "outcome_of",
    "take",
]
