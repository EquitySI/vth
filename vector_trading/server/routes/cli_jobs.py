"""Job rows for the gateway's calls (Spec 28 section 3.1): the hook of ``routes/cli.py``.

Every stream gets a job row, and so does a call that carries a ``request_id``. A request id is
unique per caller (this machine, or one paired device): the same id again replays the first job,
waiting for it when it still runs, and never starts the command twice.
"""

from __future__ import annotations

import threading
import time
from collections.abc import AsyncIterator, Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

from fastapi import Request
from fastapi.concurrency import iterate_in_threadpool
from fastapi.responses import StreamingResponse

from vector_trading import _core
from vector_trading.cli import runner
from vector_trading.server.caller import watch_caller
from vector_trading.server.remote import RemoteState, error_response
from vector_trading.services.job_events import EventFile, follow, wait
from vector_trading.services.job_registry import JobRegistry

_LOCK = threading.Lock()


def registry_of(request: Request) -> JobRegistry:
    """The app's registry, opened on first use (finished jobs past the kept number are pruned)."""
    state = request.app.state
    found: JobRegistry | None = getattr(state, "job_registry", None)
    if found is not None:
        return found
    with _LOCK:
        found = getattr(state, "job_registry", None)
        if found is None:
            found = JobRegistry(state.ctx.settings.data_dir)
            found.prune()
            state.job_registry = found
    return found


def _error(code: str, message: str, **details: str) -> dict[str, Any]:
    return runner.error_envelope({"code": code, "message": message, "details": details})


@dataclass
class Tracked:
    """The job of one gateway call; with no registry it records nothing."""

    registry: JobRegistry | None = None
    job_id: str | None = None
    existing: dict[str, Any] | None = None
    mismatch: bool = False
    events: EventFile | None = field(default=None, repr=False)
    envelope: dict[str, Any] = field(
        default_factory=lambda: _error("INTERNAL", "the command stopped without an answer")
    )
    closed: bool = False

    def wrap(self, emit: Callable[[dict[str, Any]], None]) -> Callable[[dict[str, Any]], None]:
        """``emit`` that keeps the job's progress and, for a durable job, numbers and keeps
        the event first."""
        registry, job_id, events = self.registry, self.job_id, self.events
        if registry is None or job_id is None:
            return emit

        def send(event: dict[str, Any]) -> None:
            if event.get("event") == "progress":
                registry.note_progress(job_id, event.get("percent"))
            emit(events.append(event) if events is not None else event)

        return send

    def run(
        self, call: Callable[[Any], dict[str, Any]], token: Any = None, defer: bool = False
    ) -> dict[str, Any]:
        """Run ``call(token)`` as the job: running, then its end from the envelope.

        With ``defer`` the end is recorded by :meth:`close`, after the caller's final events."""
        if self.registry is None or self.job_id is None:
            return call(token)
        token = token if token is not None else _core.CancelToken()
        self.registry.start(self.job_id, token)
        try:
            self.envelope = call(token)
            return self.envelope
        finally:
            if not defer:
                self.close()

    def close(self) -> None:
        """Record the end of the job (once), then close its event file."""
        if self.registry is None or self.job_id is None or self.closed:
            return
        self.closed = True
        seq = self.events.seq if self.events is not None else 0
        self.registry.finish(self.job_id, self.envelope, events=seq)
        if self.events is not None:
            self.events.close()

    def abandon(self, code: str, message: str) -> None:
        """End a job whose call was refused before it started."""
        if self.registry is None or self.job_id is None:
            return
        self.registry.finish(self.job_id, _error(code, message))
        if self.events is not None:
            self.events.close()

    def replay(self, gone: Callable[[], bool]) -> dict[str, Any]:
        """The first envelope of a repeated request id (waits while that job runs)."""
        if self.registry is None or self.existing is None:
            return _error("INTERNAL", "no earlier job")
        if self.mismatch:
            return reused(self.existing["id"])
        found = wait(self.registry, self.existing["id"], gone)
        if found is None:
            return _error("CANCELLED", "the caller left before the first job ended")
        return found

    def replay_lines(self, gone: Callable[[], bool]) -> Iterator[dict[str, Any]]:
        """The events of the earlier job of a repeated request id, as an attach gives them."""
        if self.registry is None or self.existing is None:
            return iter(())
        return follow(self.registry, self.existing["id"], 0, gone=gone, header={"replayed": True})


def reused(job_id: str) -> dict[str, Any]:
    return _error(
        "REQUEST_ID_REUSED",
        f"this request id already started job {job_id} with another command",
        job_id=job_id,
    )


def track(
    request: Request,
    argv: list[str],
    stdin: str | None,
    *,
    stream: bool,
    request_id: str | None,
    device_id: str | None,
    durable: bool = False,
) -> Tracked:
    """Open the job of a gateway call, or find the earlier job of its request id."""
    spec = runner.resolve(argv)
    if spec is None or spec.name.split()[0] == "jobs" or (not stream and request_id is None):
        return Tracked()
    registry = registry_of(request)
    caller = "local" if device_id is None else f"device:{device_id}"
    job_id, existing = registry.open(
        command=spec.name,
        argv=list(argv),
        stdin=stdin,
        kind="stream" if stream else "call",
        caller=caller,
        request_id=request_id,
        durable=durable,
    )
    if existing is not None:
        same = existing["command"] == spec.name and (
            existing["argv"] is None or existing["argv"] == list(argv)
        )
        return Tracked(registry, job_id, existing, mismatch=not same)
    events = EventFile(registry.event_path(job_id), runner.dumps) if durable else None
    return Tracked(registry, job_id, events=events)


def attach_response(request: Request, job_id: str, after: int, is_remote: bool) -> Any:
    """Attach to a job of this machine and replay its events after ``after``.

    Remote mode keeps no job events (Spec 30 section 3.11): there ``attach`` takes a call id."""
    if is_remote:
        return error_response(kind="ConfigError", message="attach takes a call id", status_code=422)
    registry = registry_of(request)
    if registry.get(job_id) is None:
        return error_response(kind="JOB_NOT_FOUND", message=f"no job {job_id}", status_code=404)
    gone = threading.Event()
    return _ndjson(request, follow(registry, job_id, after, gone=gone.is_set), gone)


def replay_response(request: Request, job: Tracked) -> Any:
    """The answer to a stream whose request id was used before: the first job's events."""
    if job.mismatch and job.existing is not None:
        error = reused(job.existing["id"])["error"]
        return error_response(kind=error["code"], message=error["message"], status_code=409)
    gone = threading.Event()
    return _ndjson(request, job.replay_lines(gone.is_set), gone)


def _ndjson(request: Request, events: Iterator[dict[str, Any]], gone: threading.Event) -> Any:
    async def lines() -> AsyncIterator[str]:
        async with watch_caller(request, gone):
            async for event in iterate_in_threadpool(events):
                yield runner.dumps(event) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson")


CALL_NOT_FOUND_MSG = "this reply is no longer on the PC; reload the chat"


def attach_call(
    state: RemoteState, device_id: str, call_id: str, after: int, client_ip: str, t0: float
) -> Any:
    """Attach to a detached call of this device and replay after ``after`` (Spec 30 §11.5).

    A call, not a job: its events live in the remote state's memory only."""

    def audit(status: int, code: str | None, command: str | None) -> None:
        state.audit_log.write(
            device_id=device_id,
            route="attach",
            command=command,
            status=status,
            ok=status < 400,
            code=code,
            reason=None,
            duration_ms=int((time.monotonic() - t0) * 1000),
            client=client_ip,
        )

    try:
        found = state.detached.attach(call_id, device_id, after)
    except ValueError as exc:
        audit(422, "ConfigError", None)
        return error_response(kind="ConfigError", message=str(exc), status_code=422)
    if found is None:
        audit(404, "CALL_NOT_FOUND", None)
        return error_response(kind="CALL_NOT_FOUND", message=CALL_NOT_FOUND_MSG, status_code=404)

    def lines() -> Iterator[str]:
        try:
            yield from state.detached.lines(call_id, after, header=True)
        finally:
            audit(200, None, found.command)

    return StreamingResponse(lines(), media_type="application/x-ndjson")


__all__ = [
    "CALL_NOT_FOUND_MSG",
    "Tracked",
    "attach_call",
    "attach_response",
    "registry_of",
    "replay_response",
    "reused",
    "track",
]
