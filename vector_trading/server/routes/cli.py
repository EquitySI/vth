"""The gateway: the CLI over HTTP (Spec 28 section 3, Spec 30 section 3).

``POST /api/v1/cli`` runs one ``vth`` command in this process and returns its ``--json`` envelope.
``POST /api/v1/cli/stream`` does the same and streams the events as NDJSON. Nothing here knows a
feature; it only transports commands.
"""

from __future__ import annotations

import functools
import queue
import re
import secrets
import threading
import time
from collections.abc import AsyncIterator, Callable, Iterator
from typing import Any

from fastapi import APIRouter, Request
from fastapi.concurrency import iterate_in_threadpool, run_in_threadpool
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field, model_validator

from vector_trading import _core
from vector_trading.cli import runner
from vector_trading.cli.main import root_command
from vector_trading.server.caller import watch_caller
from vector_trading.server.remote import RemoteState, error_response
from vector_trading.server.routes import cli_jobs
from vector_trading.server.running import RunningCalls
from vector_trading.services.job_registry import JOB_ID_RE, REQUEST_ID_RE
from vector_trading.services.remote import audit_command, scopes, scopes_nodes
from vector_trading.services.remote.calls import CallLimitReached
from vector_trading.services.remote.errors import CommandForbidden

router = APIRouter(prefix="/cli", tags=["cli"])

# In normal mode, these track calls process-wide:
_CALLS: dict[str, Any] = {}


_REQUEST_ID = Field(None, pattern=REQUEST_ID_RE.pattern, description="Replays a repeated call.")


class CliCall(BaseModel):
    argv: list[str] = Field(description="The arguments after `vth`, for example ['runs', 'list'].")
    stdin: str | None = Field(None, description="Text a command reads from standard input.")
    request_id: str | None = _REQUEST_ID


CALL_ID_RE = re.compile(r"^c_[0-9a-f]{10}$")
DETACHABLE = "chat send"
GONE_POLL_SECONDS = 0.25


class StreamCall(BaseModel):
    """A stream request: start a command (optionally detached) or attach to a detached call."""

    argv: list[str] | None = Field(None, description="The arguments after `vth`.")
    stdin: str | None = Field(None, description="Text a command reads from standard input.")
    detach: bool = Field(False, description="Keep the call running when the client goes away.")
    attach: str | None = Field(None, description="The id of a detached call or a job to attach to.")
    after: int | None = Field(None, ge=0, description="Replay the events after this number.")
    durable: bool = Field(False, description="Keep the job and its events past the client.")
    request_id: str | None = _REQUEST_ID

    @model_validator(mode="after")
    def _one_form(self) -> StreamCall:
        if self.attach is None:
            if self.argv is None:
                raise ValueError("argv is required")
            if self.after is not None:
                raise ValueError("after needs attach")
            return self
        if self.argv is not None or self.stdin is not None or self.detach or self.durable:
            raise ValueError("attach takes no argv, stdin, detach or durable")
        if not (CALL_ID_RE.fullmatch(self.attach) or JOB_ID_RE.fullmatch(self.attach)):
            raise ValueError("attach must be a call id")
        return self


class CommandRow(BaseModel):
    name: str
    schema_name: str = Field(alias="schema")
    stream: bool
    help: str

    model_config = {"populate_by_name": True}


@functools.cache
def _root() -> Any:
    return root_command()


def _shared(request: Request) -> runner.Shared:
    ctx = request.app.state.ctx
    origin = (
        "remote" if isinstance(getattr(request.app.state, "remote", None), RemoteState) else "local"
    )
    return runner.Shared(
        ctx.settings,
        ctx.store,
        ctx.http_factory,
        extra={"jobs": ctx.jobs, "origin": origin, "job_registry": cli_jobs.registry_of(request)},
    )


@router.get("/commands", response_model=list[CommandRow])
def commands(request: Request) -> list[dict[str, Any]]:
    """The commands this gateway runs (Spec 30 §3.2, §3.9)."""
    t0 = time.monotonic()
    remote_state: RemoteState | None = getattr(request.app.state, "remote", None)
    is_remote = isinstance(remote_state, RemoteState)

    device = getattr(request.state, "device", None)
    allowed = scopes_nodes.rules_for(device.scope if device is not None else "mobile")
    rows = []
    for s in sorted(runner.REGISTRY.values(), key=lambda s: s.name):
        if not s.gateway:
            continue
        if is_remote and s.name not in allowed:
            continue
        rows.append({"name": s.name, "schema": s.schema, "stream": s.stream, "help": s.help})

    if is_remote and remote_state is not None:
        device = getattr(request.state, "device", None)
        client = request.client.host if request.client else "127.0.0.1"
        _audit(remote_state, "commands", device.id if device else None, client, t0=t0)

    return rows


@router.post("")
async def run(body: CliCall, request: Request) -> Any:
    """Run a command and return its envelope (HTTP 200 even when the command failed).

    The command runs in a worker thread, as before; an order whose caller disconnects before it is
    sent is not sent (CAP-05).
    """
    async with watch_caller(request) as gone:
        return await run_in_threadpool(_run_call, body, request, gone)


def _run_call(body: CliCall, request: Request, gone: Callable[[], bool]) -> Any:
    t0 = time.monotonic()
    remote_state: RemoteState | None = getattr(request.app.state, "remote", None)
    is_remote = isinstance(remote_state, RemoteState)
    device = getattr(request.state, "device", None)
    client_ip = request.client.host if request.client else "127.0.0.1"
    device_id = device.id if device is not None else None

    cmd_path: str | None = None
    stdin_val = body.stdin

    if is_remote:
        # Refuse request stdin (Spec 30 §3.9)
        if body.stdin is not None:
            if remote_state is not None:
                _audit(
                    remote_state,
                    "cli",
                    device_id,
                    client_ip,
                    status=403,
                    ok=False,
                    code="FORBIDDEN_COMMAND",
                    reason="stdin",
                    t0=t0,
                )
            raise CommandForbidden(command="", reason="stdin")

        stdin_val = ""  # Pass stdin="" to runner in remote mode
        try:
            cmd_path = scopes.check(body.argv, device.scope if device else "mobile")
        except CommandForbidden as exc:
            if remote_state is not None:
                _audit(
                    remote_state,
                    "cli",
                    device_id,
                    client_ip,
                    command=audit_command.audit_command(exc.command),
                    status=403,
                    ok=False,
                    code="FORBIDDEN_COMMAND",
                    reason=exc.reason,
                    t0=t0,
                )
            raise

    job = cli_jobs.track(
        request, body.argv, stdin_val, stream=False, request_id=body.request_id, device_id=device_id
    )
    envelope = (
        job.replay(gone)
        if job.existing is not None
        else job.run(
            lambda token: runner.run_in_process(
                _root(),
                body.argv,
                shared=_shared(request),
                cancel=token,
                stdin=stdin_val,
                gone=gone,
                actor=_actor(device_id),
            )
        )
    )

    if is_remote and remote_state is not None:
        ok = bool(envelope.get("ok", False))
        err_code = None
        if not ok and isinstance(envelope.get("error"), dict):
            err_code = envelope["error"].get("code")
        _audit(
            remote_state, "cli", device_id, client_ip, command=cmd_path, ok=ok, code=err_code, t0=t0
        )

    return JSONResponse(content=_plain(envelope))


def _audit(
    state: RemoteState | None, route: str, device_id: str | None, client: str, **fields: Any
) -> None:
    """One line of the remote audit log (Spec 30 section 3.10); nothing in normal mode."""
    if state is None:
        return
    t0 = fields.pop("t0")
    line = {"command": None, "status": 200, "ok": True, "code": None, "reason": None, **fields}
    duration = int((time.monotonic() - t0) * 1000)
    state.audit_log.write(
        device_id=device_id, route=route, duration_ms=duration, client=client, **line
    )


def _actor(device_id: str | None) -> str | None:
    """The actor of a call: a paired device (``device:<id>``, Spec 33 section 14.6), else the
    runner's own rule."""
    return None if device_id is None else f"device:{device_id}"


def _plain(value: Any) -> Any:
    import json

    return json.loads(runner.dumps(value))


@router.post("/stream")
def stream(body: StreamCall, request: Request) -> Any:
    """Run a command and stream its events, one JSON object per line (Spec 30 §3.9, §11)."""
    t0 = time.monotonic()
    remote_state: RemoteState | None = getattr(request.app.state, "remote", None)
    is_remote = isinstance(remote_state, RemoteState)
    device = getattr(request.state, "device", None)
    client_ip = request.client.host if request.client else "127.0.0.1"
    device_id = device.id if device is not None else None

    if body.attach is not None and JOB_ID_RE.fullmatch(body.attach):
        return cli_jobs.attach_response(request, body.attach, body.after or 0, is_remote)
    if is_remote and body.durable:
        return error_response(
            kind="ConfigError", message="durable jobs exist only in normal mode", status_code=422
        )
    if not is_remote and (body.detach or body.attach is not None):
        return error_response(
            kind="ConfigError",
            message="detached calls exist only in remote mode",
            status_code=422,
        )
    if body.attach is not None and remote_state is not None and device is not None:
        return cli_jobs.attach_call(
            remote_state, device.id, body.attach, body.after or 0, client_ip, t0
        )
    if body.argv is None:  # the validator guarantees it; keeps the type checker honest
        return error_response(kind="ConfigError", message="argv is required", status_code=422)
    argv: list[str] = body.argv

    cmd_path: str | None = None
    stdin_val = body.stdin

    if is_remote:
        # 1. Refuse request stdin (Spec 30 §3.9)
        if body.stdin is not None:
            if remote_state is not None:
                _audit(
                    remote_state,
                    "stream",
                    device_id,
                    client_ip,
                    status=403,
                    ok=False,
                    code="FORBIDDEN_COMMAND",
                    reason="stdin",
                    t0=t0,
                )
            raise CommandForbidden(command="", reason="stdin")

        stdin_val = ""  # Pass stdin="" to runner in remote mode

        # 2. Scope check
        try:
            cmd_path = scopes.check(argv, device.scope if device else "mobile")
        except CommandForbidden as exc:
            if remote_state is not None:
                _audit(
                    remote_state,
                    "stream",
                    device_id,
                    client_ip,
                    command=exc.command or None,
                    status=403,
                    ok=False,
                    code="FORBIDDEN_COMMAND",
                    reason=exc.reason,
                    t0=t0,
                )
            raise

        # Only a chat turn may outlive its client (Spec 30 §11.2).
        if body.detach and cmd_path != DETACHABLE:
            if remote_state is not None:
                _audit(
                    remote_state,
                    "stream",
                    device_id,
                    client_ip,
                    command=cmd_path,
                    status=403,
                    ok=False,
                    code="FORBIDDEN_COMMAND",
                    reason="detach",
                    t0=t0,
                )
            raise CommandForbidden(command=cmd_path or "", reason="detach")

        # 3. Stream concurrency limit (at most 4 per device)
        if remote_state is not None and device is not None:
            with remote_state.lock:
                active = remote_state.active_device_streams.get(device.id, set())
                if len(active) >= 4:
                    _audit(
                        remote_state,
                        "stream",
                        device_id,
                        client_ip,
                        command=cmd_path,
                        status=429,
                        ok=False,
                        code="TOO_MANY_CALLS",
                        t0=t0,
                    )
                    return error_response(
                        kind="TOO_MANY_CALLS",
                        message="this phone already has 4 commands running; wait for one to finish",
                        status_code=429,
                        details={"limit": "4"},
                    )

    job = cli_jobs.track(
        request,
        argv,
        stdin_val,
        stream=True,
        request_id=body.request_id,
        device_id=device_id,
        durable=body.durable,
    )
    if job.existing is not None:
        return cli_jobs.replay_response(request, job)
    shared = _shared(request)
    # A chat turn belongs to the server: a client that goes away does not stop it (Spec 29 §6).
    outlives_client = " ".join(argv[:2]) == DETACHABLE or body.durable
    running_calls: RunningCalls | None = getattr(request.app.state, "running_calls", None)
    call_id = "c_" + secrets.token_hex(5)
    token = _core.CancelToken()
    detached = body.detach and remote_state is not None and device is not None

    if detached and remote_state is not None and device is not None:
        try:
            remote_state.detached.register(call_id, device.id, cmd_path or "", token)
        except CallLimitReached as exc:
            job.abandon("TOO_MANY_CALLS", str(exc))
            _audit(
                remote_state,
                "stream",
                device_id,
                client_ip,
                command=cmd_path,
                status=429,
                ok=False,
                code="TOO_MANY_CALLS",
                t0=t0,
            )
            return error_response(
                kind="TOO_MANY_CALLS",
                message=str(exc),
                status_code=429,
                details={"limit": str(exc.limit)},
            )

    if is_remote and remote_state is not None and device is not None:
        with remote_state.lock:
            remote_state.call_owners[call_id] = device.id
            remote_state.call_tokens[call_id] = token
            remote_state.active_device_streams.setdefault(device.id, set()).add(call_id)
    else:
        _CALLS[call_id] = token

    events: queue.Queue[dict[str, Any] | None] = queue.Queue()
    emit: Callable[[dict[str, Any]], None] = events.put
    if detached and remote_state is not None:
        emit = functools.partial(remote_state.detached.emit, call_id)
    emit = job.wrap(emit)

    stop_watcher = threading.Event()
    gone = threading.Event()

    # Revocation watcher thread for remote mode (Spec 30 §3.9: re-read device every 2 s). For a
    # detached call it also applies the unattended and lifetime limits (§11.6, §11.7).
    if is_remote and remote_state is not None and device is not None:
        dev_id = device.id
        interval = remote_state.watch_interval

        def watcher() -> None:
            while not stop_watcher.wait(timeout=interval):
                # Check if device was revoked in SQLite
                with remote_state.store._lock, remote_state.store._connect() as conn:
                    cur = conn.execute("SELECT revoked FROM devices WHERE id = ?", (dev_id,))
                    row = cur.fetchone()
                    if row is None or int(row[0]) == 1:
                        if detached:
                            remote_state.detached.revoke_device(dev_id)
                        token.cancel()
                        break
                if detached and remote_state.detached.check(call_id) is not None:
                    break

        threading.Thread(target=watcher, name=f"vt-watch-{call_id}", daemon=True).start()

    def work() -> None:
        try:
            first: dict[str, Any] = {
                "event": "start",
                "call_id": call_id,
                "command": " ".join(argv[:2]),
            }
            if detached:
                first["detached"] = True
            if job.job_id is not None and not is_remote:
                first["job_id"] = job.job_id
            emit(first)
            envelope = job.run(
                lambda tok: runner.run_in_process(
                    _root(),
                    argv,
                    shared=shared,
                    emit=emit,
                    cancel=tok,
                    stdin=stdin_val,
                    gone=gone.is_set,
                    actor=_actor(device_id),
                ),
                token,
                defer=True,
            )
            if is_remote and remote_state is not None:
                ok = bool(envelope.get("ok", False))
                err_code = None
                if not ok and isinstance(envelope.get("error"), dict):
                    err_code = envelope["error"].get("code")
                _audit(
                    remote_state,
                    "stream",
                    device_id,
                    client_ip,
                    command=cmd_path,
                    ok=ok,
                    code=err_code,
                    reason=remote_state.detached.reason(call_id) if detached else None,
                    t0=t0,
                )
            if (
                not envelope.get("ok", False)
                and envelope.get("error", {}).get("code") == "CANCELLED"
            ):
                emit({"event": "cancelled", "message": envelope["error"]["message"]})
            emit({"event": "result" if envelope.get("ok") else "error", **envelope})
        finally:
            job.close()
            stop_watcher.set()
            if detached and remote_state is not None:
                remote_state.detached.finish(call_id)
            else:
                events.put(None)
            if is_remote and remote_state is not None and device is not None:
                with remote_state.lock:
                    remote_state.call_owners.pop(call_id, None)
                    remote_state.call_tokens.pop(call_id, None)
                    st_dev = remote_state.active_device_streams.get(device.id)
                    if st_dev:
                        st_dev.discard(call_id)
            else:
                _CALLS.pop(call_id, None)
            if running_calls is not None:
                running_calls.done(call_id)

    worker = threading.Thread(target=work, name=f"vt-{call_id}", daemon=True)
    if running_calls is not None:
        running_calls.add(call_id, token, worker)
    worker.start()

    def lines() -> Iterator[str]:
        try:
            while True:
                try:
                    item = events.get(timeout=GONE_POLL_SECONDS)
                except queue.Empty:
                    # The client left while no line was due: end the response.
                    if gone.is_set():
                        return
                    continue
                if item is None:
                    return
                yield runner.dumps(item) + "\n"
        finally:
            if not outlives_client:
                token.cancel()  # client went away: stop command (Spec 30 §3.9)

    # A detached call reads its buffer, which holds every event from the first, so the reader
    # misses none; closing that response detaches the call instead of cancelling it (§11.3). Its
    # caller still counts as gone for an order once it disconnects (CAP-05).
    source: Iterator[str] = lines()
    if detached and remote_state is not None:
        source = remote_state.detached.lines(call_id, 0, header=False)

    async def watched() -> AsyncIterator[str]:
        """The lines; a caller that disconnects first sends no order (CAP-05).

        The watch sees a disconnect while no line is due; a stream cut off before its end (the
        server stops it when the caller goes) marks the caller gone too.
        """
        ended = False
        async with watch_caller(request, gone):
            try:
                async for line in iterate_in_threadpool(source):
                    yield line
                ended = True
            finally:
                if not ended:
                    gone.set()

    return StreamingResponse(watched(), media_type="application/x-ndjson")


@router.post("/{call_id}/cancel")
def cancel(call_id: str, request: Request) -> dict[str, Any]:
    """Cancel a streaming call (Spec 30 §3.9)."""
    t0 = time.monotonic()
    remote_state: RemoteState | None = getattr(request.app.state, "remote", None)
    is_remote = isinstance(remote_state, RemoteState)
    device = getattr(request.state, "device", None)
    client_ip = request.client.host if request.client else "127.0.0.1"
    device_id = device.id if device is not None else None

    cancelled = False
    if is_remote and remote_state is not None:
        with remote_state.lock:
            owner = remote_state.call_owners.get(call_id)
            tok = remote_state.call_tokens.get(call_id)
            # Owner-only cancel rule (Spec 30 §3.9):
            # A cancel by the owning device cancels it. A cancel by another device, or of an
            # unknown or finished call, returns 200 {"call_id": "...", "cancelled": false}.
            if owner is not None and device is not None and owner == device.id and tok is not None:
                tok.cancel()
                cancelled = True

        _audit(remote_state, "cancel", device_id, client_ip, t0=t0)
    else:
        tok = _CALLS.get(call_id)
        if tok is not None:
            tok.cancel()
            cancelled = True

    return {"call_id": call_id, "cancelled": cancelled}


__all__ = ["router"]
