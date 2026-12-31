"""The main's side of one dispatched job: send, submit, follow, take the result (DIST-04).

After placement the main sends the datasets the worker lacks, submits the spec and follows the job:
each answer of the worker writes the job's heartbeat and progress in the main's registry. A worker
that stops answering leaves the job ``running`` with health ``unverifiable``; only after
:data:`LOST_SECONDS` without an answer and a stop request that also fails is it settled ``lost``
(a compute job is deterministic and free of side effects, so a person may retry it). A cancel, from
this call or from ``vth jobs cancel`` in another process, is passed on to the worker.

When the job succeeded the main downloads the bundle (resuming a cut download), checks its SHA-256
and size, imports it into its own store or data folder and then tells the worker to free its spool.
A bundle that fails the check is not imported and stays in the worker's spool (``IMPORT_FAILED``);
a link that drops during the download leaves the result waiting there (``RESULT_WAITING``), and
``services/dispatch/recovery`` takes it when the worker answers again. Each miss, answer and result
of a job is noted in its facts (``facts``).
"""

from __future__ import annotations

import contextlib
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.services import data_fingerprint
from vector_trading.services.dispatch import client, importer
from vector_trading.services.dispatch.command_spec import COMMAND_KIND
from vector_trading.services.dispatch.facts import Facts
from vector_trading.services.job_log import MAX_STARTS, JobLog
from vector_trading.services.job_registry import JobRegistry
from vector_trading.services.remote import node_client

POLL_SECONDS = 1.0
LOST_SECONDS = 90.0
#: The wait before the second start of a job the worker did not take, doubled for the third.
START_WAIT_SECONDS = 2.0
TERMINAL = frozenset({"succeeded", "failed", "cancelled", "lost"})
#: Refusals a later start may get past: the worker runs another job, or answered with an error.
RESTARTABLE = frozenset({"BUSY"})


class WorkerJobFailed(ConfigError):  # type: ignore[misc]
    """The job ended on the worker without a result; ``details`` carry its code and job id."""

    def __init__(self, message: str, code: str, job_id: str) -> None:
        super().__init__(message)
        self.details = {"worker_code": code, "job_id": job_id}


class JobLost(ConfigError):  # type: ignore[misc]
    """The worker stopped answering and could not be asked to stop: the job is lost."""


class ImportFailed(ConfigError):  # type: ignore[misc]
    """The result did not match the hash the worker announced: not imported, kept there."""

    code = "IMPORT_FAILED"


class StartFailed(ConfigError):  # type: ignore[misc]
    """The worker did not take the job in :data:`job_log.MAX_STARTS` starts."""

    kind = "START_FAILED"


class ResultWaiting(ConfigError):  # type: ignore[misc]
    """The link dropped while the result was taken: it waits in the worker's spool."""

    code = "RESULT_WAITING"


def facts_of(registry: JobRegistry) -> Facts:
    return Facts(registry.path.parent)


@dataclass
class Hooks:
    """What the caller gives the dispatcher: its cancel token and where progress goes."""

    cancel: Any = None
    notice: Callable[[str], None] = lambda _message: None
    progress: Callable[[str, float, str], None] = lambda _stage, _percent, _label: None
    clock: Callable[[], float] = time.monotonic
    poll: float = POLL_SECONDS
    lost_after: float = LOST_SECONDS
    start_wait: float = START_WAIT_SECONDS
    wall: Callable[[], datetime] = lambda: datetime.now(UTC)

    def cancelled(self) -> bool:
        return bool(self.cancel is not None and self.cancel.cancelled)

    def sleep(self, seconds: float) -> None:
        if self.cancel is not None:
            self.cancel.wait(seconds)
        else:
            time.sleep(seconds)


def submit(
    home: Path,
    node: dict[str, Any],
    registry: JobRegistry,
    job_id: str,
    spec: dict[str, Any],
    hooks: Hooks,
) -> dict[str, Any]:
    """Start the job at the worker; a start the worker does not take (no answer, or it runs
    another job) is sent again, up to :data:`job_log.MAX_STARTS` starts. The same job id makes
    a start idempotent at the worker. Each start and failed start is counted in ``job_log``."""
    log = JobLog(registry.path.parent)
    for start in range(1, MAX_STARTS + 1):
        log.started(job_id)
        try:
            return client.submit(home, node, job_id, spec)
        except node_client.NodeUnreachable as exc:
            code, message = "UNREACHABLE", str(exc)
        except client.WorkerRefused as exc:
            again = exc.kind in RESTARTABLE or (exc.status >= 500 and exc.status != 507)
            if not again:  # a refusal a later start would get too (a full spool, a bad spec)
                log.start_failed(job_id, exc.kind, str(exc))
                raise
            code, message = exc.kind, str(exc)
        log.start_failed(job_id, code, message)
        if start == MAX_STARTS or hooks.cancelled():
            break
        hooks.notice(f"start {start} of {MAX_STARTS} on {node['name']} failed ({code}); again")
        hooks.sleep(hooks.start_wait * start)
    raise StartFailed(
        f"worker {node['id']} did not take job {job_id} in {MAX_STARTS} starts: {message}"
    )


def follow(
    home: Path, node: dict[str, Any], registry: JobRegistry, job_id: str, hooks: Hooks
) -> dict[str, Any]:
    """Poll the worker until the job ends; returns the worker's last view of it.

    Nobody follows the job after this. A call that also takes the result writes the follower
    itself, before it places the job, and calls :func:`_follow`."""
    facts = facts_of(registry)
    facts.follow(job_id, os.getpid())
    try:
        return _follow(home, node, registry, job_id, hooks, facts)
    finally:
        facts.unfollow(job_id)


def _follow(
    home: Path,
    node: dict[str, Any],
    registry: JobRegistry,
    job_id: str,
    hooks: Hooks,
    facts: Facts,
) -> dict[str, Any]:
    answered = hooks.clock()
    asked_stop = False
    missed = False
    while True:
        job = registry.get(job_id)
        if job is not None and job["state"] in TERMINAL:  # settled elsewhere: marked lost
            error = job["error"] or {}
            raise JobLost(
                f"job {job_id} was settled {job['state']} while it ran: "
                f"{error.get('message') or error.get('code') or ''}".rstrip(": ")
            )
        asked = bool(job and job["cancel_requested"])
        if not asked_stop and (hooks.cancelled() or asked):
            try:
                client.cancel(home, node, job_id)
                asked_stop = True
                facts.stop(job_id, True)
            except node_client.NodeUnreachable:
                facts.stop(job_id, False)
        try:
            view = client.status(home, node, job_id)
        except node_client.NodeRevoked:
            registry.settle(job_id, "lost", "WORKER_REVOKED", REVOKED_TEXT)
            raise
        except node_client.NodeUnreachable:
            facts.missed(job_id)
            missed = True
            if hooks.clock() - answered > hooks.lost_after:
                _stop_check(home, node, registry, job_id, hooks)
            hooks.sleep(hooks.poll)
            continue
        answered = hooks.clock()
        if missed:
            facts.answered(job_id)
            missed = False
        state = str(view.get("state"))
        registry.remote_beat(job_id, state == "running", view.get("progress"))
        percent = view.get("progress")
        if isinstance(percent, int | float) and state == "running":
            hooks.progress("worker", float(percent), f"on {node['name']}")
        if state in TERMINAL:
            JobLog(registry.path.parent).keep(job_id, view.get("log"))
            return view
        hooks.sleep(hooks.poll)


REVOKED_TEXT = (
    "the worker no longer accepts this main (revoked, or another home answers at its address); "
    "whether the job still runs there is unverifiable"
)


def _stop_check(
    home: Path, node: dict[str, Any], registry: JobRegistry, job_id: str, hooks: Hooks
) -> None:
    """The last try before a job is lost: ask the worker to stop it."""
    try:
        client.cancel(home, node, job_id)
    except node_client.NodeUnreachable:
        message = (
            f"worker {node['id']} did not answer for {int(hooks.lost_after)} s and could not be "
            "asked to stop the job; whether it still runs there is unverifiable"
        )
        registry.settle(job_id, "lost", "LOST", message)
        raise JobLost(message) from None


def expected_fingerprint(settings: Any, kind: str, argv: list[str]) -> str | None:
    """The main's fingerprint now of the dataset a download writes (None: it has none)."""
    if kind != "data download":
        return None
    path = data_fingerprint.dataset_file(settings, argv[argv.index("--id") + 1])
    return data_fingerprint.fingerprint(path) if path is not None else None


def take_result(
    home: Path,
    settings: Any,
    store: Any,
    node: dict[str, Any],
    job_id: str,
    spec: dict[str, Any],
    view: dict[str, Any],
    expected: str | None,
    hooks: Hooks,
) -> dict[str, Any] | None:
    """Download, check and import the job's bundle, then free the worker's spool; the job's
    log, the bundle's hash and the time of the import are kept in ``job_log``."""
    bundle = view.get("bundle")
    imported: dict[str, Any] | None = None
    log = JobLog(settings.data_dir)
    log.keep(job_id, view.get("log"))
    if isinstance(bundle, dict):
        size = int(bundle["size"])
        part = settings.data_dir / "dispatch" / f"{job_id}.tar.part"

        def shown(have: int, total: int) -> None:
            hooks.progress("result", 99.0 * have / max(total, 1), "taking the result")

        facts = Facts(settings.data_dir)
        facts.waiting(job_id, view.get("finished"), size)
        try:
            client.fetch_result(home, node, job_id, part, size, shown)
        except node_client.NodeUnreachable:
            raise ResultWaiting(
                f"the link to worker {node['id']} dropped while the result of job {job_id} was "
                "taken; it waits in the worker's spool and is imported when the worker answers "
                f"again (vth jobs import {job_id})"
            ) from None
        got = data_fingerprint.content_sha256(part)
        if part.stat().st_size != size or got != bundle["sha256"]:
            facts.import_failed(job_id, str(bundle["sha256"]), got, part.stat().st_size)
            part.unlink()
            raise ImportFailed(
                f"the result of job {job_id} does not match the hash the worker announced; it was "
                f"not imported and stays in the worker's spool (retry: vth jobs import {job_id})"
            )
        whole = part.with_suffix("")
        os.replace(part, whole)
        try:
            if spec["kind"] == COMMAND_KIND:
                from vector_trading.services.dispatch import command_run

                imported = command_run.take(home, hooks.wall, whole, job_id, spec["argv"])
            elif spec["kind"] == "data download":
                argv = spec["argv"]
                dataset_id = argv[argv.index("--id") + 1]
                imported = importer.import_dataset(settings, whole, dataset_id, expected)
            else:
                imported = importer.import_run(store, whole)
        finally:
            whole.unlink()
        facts.imported(job_id)
        log.imported(job_id, got)
    with contextlib.suppress(node_client.NodeUnreachable):
        client.acknowledge(home, node, job_id)
    return imported


__all__ = [
    "LOST_SECONDS",
    "POLL_SECONDS",
    "Hooks",
    "ImportFailed",
    "JobLost",
    "ResultWaiting",
    "StartFailed",
    "WorkerJobFailed",
    "expected_fingerprint",
    "follow",
    "submit",
    "take_result",
]
