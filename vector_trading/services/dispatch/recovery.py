"""Failure handling of dispatched jobs at the main (DIST-08).

A job placed on a worker can outlive the call that followed it: the main stopped or restarted, the
link dropped while the result was taken, or a person asks again later. :func:`check` asks the
job's worker now and settles the job only on what the worker says:

- it answers that the job runs: the heartbeat moves; a stop that was not confirmed is sent again;
- it answers that the job succeeded: the result waiting in its spool is pulled, its hash checked
  and imported (the spool replay); a result that fails the check stays there (``import_failed``)
  and a person may retry the import;
- it answers that the job failed, was cancelled or was lost there: the job ends so;
- it does not answer: the job is ``unverifiable`` (it may still run there), never stopped. Only
  when the heartbeat window has passed and a stop request also fails is the job ``lost``;
- it refuses this main (revoked, or another home answers at its address), or it has no record of
  the job: the job is ``lost``, because whether it still runs there cannot be known.

A lost, failed or cancelled compute job may then be retried, on the same or another worker
(``retry``). :func:`cancel` sends a stop and says whether the worker confirmed it
(``stop_unknown`` when it did not answer); :func:`mark_lost` stops waiting for a stop that was not
confirmed. :class:`Replay` runs :func:`check` over every job no call follows any more, in the
background of ``vth serve``: results a worker kept while the main was away come in when it
returns. A job that ran on the main, a live run or a paper session is never touched here.

The job of a bot's command (FINAL-09) also has a schedule run: when the job ends here, its run ends
with it (``command_run.end_run``). It is never retried: a command may have effects.
"""

from __future__ import annotations

import contextlib
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.services.dispatch import client, command_run, dispatcher
from vector_trading.services.dispatch.facts import Facts
from vector_trading.services.dispatch.rules import COMMAND_KIND, DISPATCHABLE
from vector_trading.services.job_registry import TERMINAL, JobRegistry, pid_alive
from vector_trading.services.remote import node_client
from vector_trading.services.remote.nodes import node_store

log = logging.getLogger(__name__)

REPLAY_SECONDS = 15.0
IMPORT_FAILED = "IMPORT_FAILED"
_FMT = "%Y-%m-%dT%H:%M:%SZ"
#: One check of a command's job at a time: the replay and the scheduler may both ask about it.
_commands = threading.Lock()


@dataclass
class Main:
    """The main's side of recovery: its home, store, registry and facts."""

    home: Path
    settings: Any
    store: Any
    registry: JobRegistry
    facts: Facts = field(init=False)
    lost_after: float = dispatcher.LOST_SECONDS
    clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    alive: Callable[[int], bool] = pid_alive

    def __post_init__(self) -> None:
        self.facts = Facts(self.settings.data_dir)


@dataclass(frozen=True)
class Answer:
    """What a check found: ``running``, ``imported``, ``waiting``, ``import_failed``,
    ``unverifiable``, ``stop_sent``, ``lost``, ``failed``, ``cancelled``, ``followed`` or
    ``ended``."""

    job_id: str
    answer: str
    message: str

    def public(self) -> dict[str, str]:
        return {"job_id": self.job_id, "answer": self.answer, "message": self.message}


def _job(main: Main, job_id: str) -> dict[str, Any]:
    job = main.registry.get(job_id)
    if job is None:
        raise ConfigError(f"job '{job_id}' not found")
    if job["worker_id"] is None:
        raise ConfigError(f"job {job_id} ran on the main: there is no worker to ask about it")
    return job


def followed(main: Main, job_id: str) -> bool:
    """True while a live process follows the job (the call that placed it)."""
    pid = main.facts.follower(job_id)
    return pid is not None and main.alive(pid)


def _retry_import(job: dict[str, Any]) -> bool:
    return job["state"] == "failed" and (job["error"] or {}).get("code") == IMPORT_FAILED


def _age(main: Main, job: dict[str, Any]) -> float:
    beat = job["heartbeat"] or job["started"] or job["created"]
    then = datetime.strptime(str(beat), _FMT).replace(tzinfo=UTC)
    return (main.clock() - then).total_seconds()


def _lost(main: Main, job_id: str, code: str, message: str) -> Answer:
    main.registry.settle(job_id, "lost", code, message)
    return Answer(job_id, "lost", message)


def _node(main: Main, job: dict[str, Any]) -> dict[str, Any] | None:
    node = node_store(main.home).get(job["worker_id"])
    if node is None or node["revoked"]:
        return None
    return node


def check(main: Main, job_id: str) -> Answer:
    """Ask the job's worker about it now and settle the job on its answer."""
    if _job(main, job_id)["command"] != COMMAND_KIND:
        return _check(main, job_id)
    with _commands:
        answer = _check(main, job_id)
        _end_run(main, job_id)
    return answer


def _end_run(main: Main, job_id: str) -> None:
    """End the schedule run of a command's job that has ended."""
    job = main.registry.get(job_id)
    if job is not None and job["command"] == COMMAND_KIND and job["state"] in TERMINAL:
        outcome = command_run.outcome_of(job)
        command_run.end_run(main.home, main.clock, job_id, job["argv"], outcome)


def _check(main: Main, job_id: str) -> Answer:
    job = _job(main, job_id)
    retry_import = _retry_import(job)
    if job["state"] in TERMINAL and not retry_import:
        return Answer(job_id, "ended", f"job {job_id} is {job['state']}")
    if not retry_import and followed(main, job_id):
        return Answer(job_id, "followed", f"job {job_id} is followed by the call that placed it")
    node = _node(main, job)
    if node is None:
        message = (
            f"worker {job['worker_id']} was revoked at this main; whether job {job_id} still "
            "runs there is unverifiable"
        )
        if retry_import:
            raise ConfigError(message)
        return _lost(main, job_id, "WORKER_REVOKED", message)
    try:
        view = client.status(main.home, node, job_id)
    except node_client.NodeRevoked:
        if retry_import:
            raise ConfigError(dispatcher.REVOKED_TEXT) from None
        return _lost(main, job_id, "WORKER_REVOKED", dispatcher.REVOKED_TEXT)
    except node_client.NodeUnreachable:
        return _silent(main, job, node, retry_import)
    except client.WorkerRefused as exc:
        if exc.kind != "JOB_NOT_FOUND":
            raise
        message = (
            f"worker {node['name']} has no record of job {job_id}: its result was taken or "
            "expired there, or it never started"
        )
        if retry_import:
            raise ConfigError(message) from None
        return _lost(main, job_id, "LOST", message)
    main.facts.answered(job_id)
    return _answered(main, job, node, view, retry_import)


def _silent(main: Main, job: dict[str, Any], node: dict[str, Any], retry_import: bool) -> Answer:
    """The worker did not answer: unverifiable, and lost only after the window and a failed
    stop check."""
    job_id = job["id"]
    main.facts.missed(job_id)
    missed = (main.facts.get(job_id) or {}).get("missed") or 1
    if retry_import:
        return Answer(
            job_id,
            "unverifiable",
            f"worker {node['name']} did not answer; the result stays in its spool",
        )
    if _age(main, job) <= main.lost_after:
        return Answer(
            job_id,
            "unverifiable",
            f"worker {node['name']} did not answer ({missed} times); the job may still run "
            f"there. It is lost only after {int(main.lost_after)} s and a failed stop check",
        )
    try:
        client.cancel(main.home, node, job_id)
    except node_client.NodeUnreachable:
        return _lost(
            main,
            job_id,
            "LOST",
            f"worker {node['id']} did not answer for {int(main.lost_after)} s and could not be "
            "asked to stop the job; whether it still runs there is unverifiable",
        )
    except node_client.NodeRevoked:
        return _lost(main, job_id, "WORKER_REVOKED", dispatcher.REVOKED_TEXT)
    except client.WorkerRefused:
        return _lost(main, job_id, "LOST", f"worker {node['name']} refused the stop check")
    main.facts.stop(job_id, True)
    return Answer(job_id, "stop_sent", f"worker {node['name']} answered the stop check")


def _answered(
    main: Main, job: dict[str, Any], node: dict[str, Any], view: dict[str, Any], again: bool
) -> Answer:
    job_id = job["id"]
    state = str(view.get("state"))
    if state == "running":
        if again:
            raise ConfigError(f"job {job_id} still runs on {node['name']}: nothing to import")
        main.registry.remote_beat(job_id, True, view.get("progress"))
        stop = (main.facts.get(job_id) or {}).get("stop")
        if stop == "stop_unknown" or job["cancel_requested"]:
            with contextlib.suppress(node_client.NodeUnreachable, client.WorkerRefused):
                client.cancel(main.home, node, job_id)
                main.facts.stop(job_id, True)
                return Answer(job_id, "stop_sent", f"{node['name']} confirmed the stop")
        return Answer(job_id, "running", f"job {job_id} runs on {node['name']}")
    if state == "succeeded":
        return _take(main, job, node, view, again)
    error = view.get("error") or (view.get("envelope") or {}).get("error") or {}
    message = str(error.get("message") or state)
    if state == "lost":
        answer = _lost(main, job_id, "LOST", f"{node['name']}: {message}")
    else:
        ended = main.registry.finish(job_id, {"ok": False, "error": error or {"code": "ERROR"}})
        answer = Answer(job_id, ended, f"job {job_id} {ended} on {node['name']}: {message}")
    with contextlib.suppress(node_client.NodeUnreachable, client.WorkerRefused):
        client.acknowledge(main.home, node, job_id)
    return answer


def _take(
    main: Main, job: dict[str, Any], node: dict[str, Any], view: dict[str, Any], again: bool
) -> Answer:
    """Pull, check and import the result the worker keeps; the job then succeeded."""
    job_id = job["id"]
    kind, argv = str(job["command"]), job["argv"]
    if kind not in DISPATCHABLE or not isinstance(argv, list):
        return _lost(main, job_id, "LOST", f"job {job_id} has no arguments to import a result by")
    known, expected = main.facts.expected(job_id)
    if not known:
        expected = dispatcher.expected_fingerprint(main.settings, kind, argv)
    if again:
        main.registry.reopen(job_id, IMPORT_FAILED)
    spec = {"kind": kind, "argv": argv}
    try:
        imported = dispatcher.take_result(
            main.home,
            main.settings,
            main.store,
            node,
            job_id,
            spec,
            view,
            expected,
            dispatcher.Hooks(wall=main.clock),
        )
    except dispatcher.ResultWaiting as exc:
        return Answer(job_id, "waiting", str(exc))
    except dispatcher.ImportFailed as exc:
        main.registry.settle(job_id, "failed", IMPORT_FAILED, str(exc))
        return Answer(job_id, "import_failed", str(exc))
    except ConfigError as exc:
        main.registry.settle(job_id, "failed", "IMPORT_REFUSED", str(exc))
        return Answer(job_id, "failed", str(exc))
    envelope = view.get("envelope") or {}
    data = dict(envelope.get("data") or {})
    data["dispatch"] = {
        "job_id": job_id,
        "where": f"{node['name']} ({node['id']})",
        "worker_id": node["id"],
        "placement": job["placement"],
        "imported": imported,
    }
    if kind == COMMAND_KIND:
        ended = main.registry.finish(job_id, command_run.envelope(argv, imported, data["dispatch"]))
        return Answer(job_id, "imported", f"command of job {job_id} {ended} on {node['name']}")
    main.registry.finish(job_id, {"ok": True, "schema": DISPATCHABLE[kind], "data": data})
    ref = f": {data['run_id']}" if isinstance(data.get("run_id"), str) else ""
    return Answer(job_id, "imported", f"took the result of job {job_id} from {node['name']}{ref}")


def cancel(main: Main, job_id: str) -> dict[str, Any]:
    """Ask the job's worker to stop it; ``stop`` says whether the worker confirmed."""
    job = _job(main, job_id)
    data = main.registry.request_cancel(job_id)
    if not data["cancel_requested"]:
        return {**data, "stop": None, "worker_confirmed": None}
    node = _node(main, job)
    confirmed = False
    if node is not None:
        try:
            client.cancel(main.home, node, job_id)
            confirmed = True
        except (node_client.NodeUnreachable, node_client.NodeRevoked, client.WorkerRefused):
            confirmed = False
    main.facts.stop(job_id, confirmed)
    return {**data, "stop": "sent" if confirmed else "stop_unknown", "worker_confirmed": confirmed}


def mark_lost(main: Main, job_id: str) -> dict[str, Any]:
    """Stop waiting for a worker that does not confirm: the job is lost. A result it sends later
    is not imported, and a retry may run the job a second time while the first still runs."""
    job = _job(main, job_id)
    if job["state"] in TERMINAL:
        raise ConfigError(f"job {job_id} already ended: {job['state']}")
    found = main.facts.get(job_id) or {}
    if found.get("stop") != "stop_unknown" and not found.get("unverifiable_since"):
        raise ConfigError(
            f"job {job_id} is not waiting for an unconfirmed stop; cancel it first "
            f"(vth jobs cancel {job_id})"
        )
    message = (
        "marked lost by a person: the stop was not confirmed and whether the job still runs on "
        f"worker {job['worker_id']} is unverifiable"
    )
    main.registry.settle(job_id, "lost", "MARKED_LOST", message)
    _end_run(main, job_id)
    return {"job_id": job_id, "state": "lost", "marked_lost": True}


def open_jobs(main: Main) -> list[dict[str, Any]]:
    """The jobs placed on a worker that no call follows any more."""
    found = []
    for state in ("placed", "running"):
        for job in main.registry.list_jobs(state=state, limit=500):
            if job["worker_id"] is not None and not followed(main, job["id"]):
                found.append(job)
    return found


def replay(main: Main) -> list[Answer]:
    """Check every job no call follows: take the results that wait, settle the ones that ended."""
    answers: list[Answer] = []
    for job in open_jobs(main):
        try:
            answers.append(check(main, job["id"]))
        except (ConfigError, OSError) as exc:
            log.warning("recovery of job %s failed: %s", job["id"], exc)
    return answers


class Replay(threading.Thread):
    """The spool replay of ``vth serve``: :func:`replay` now and every :data:`REPLAY_SECONDS`."""

    def __init__(self, main: Main, every: float = REPLAY_SECONDS) -> None:
        super().__init__(name="vt-dispatch-replay", daemon=True)
        self.main = main
        self.every = every
        self._stop_event = threading.Event()

    def run(self) -> None:
        while True:
            try:
                replay(self.main)
            except Exception as exc:
                log.warning("dispatch replay failed: %s", exc)
            if self._stop_event.wait(self.every):
                return

    def stop(self) -> None:
        self._stop_event.set()
        self.join(timeout=10)


def main_of(settings: Any, store: Any, registry: JobRegistry | None = None) -> Main:
    return Main(settings.home, settings, store, registry or JobRegistry(settings.data_dir))


__all__ = [
    "REPLAY_SECONDS",
    "Answer",
    "Main",
    "Replay",
    "cancel",
    "check",
    "followed",
    "main_of",
    "mark_lost",
    "open_jobs",
    "replay",
]
