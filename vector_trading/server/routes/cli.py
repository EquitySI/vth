"""The gateway: the CLI over HTTP (Spec 28 section 3, Spec 30 section 3).

``POST /api/v1/cli`` runs one ``vth`` command in this process and returns its ``--json`` envelope.
``POST /api/v1/cli/stream`` does the same and streams the events as NDJSON. Nothing here knows a
feature; it only transports commands.
"""

from __future__ import annotations

import functools
import queue
import secrets
import threading
import time
from collections.abc import AsyncIterator, Callable, Iterator
from typing import Any

from fastapi import APIRouter, Request
from fastapi.concurrency import iterate_in_threadpool, run_in_threadpool
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from vector_trading import _core
from vector_trading.cli import runner
from vector_trading.cli.main import root_command
from vector_trading.server.caller import watch_caller
from vector_trading.server.remote import RemoteState, error_response
from vector_trading.services.remote import scopes
from vector_trading.services.remote.errors import CommandForbidden

router = APIRouter(prefix="/cli", tags=["cli"])

# In normal mode, these track calls process-wide:
_CALLS: dict[str, Any] = {}


class CliCall(BaseModel):
    argv: list[str] = Field(description="The arguments after `vth`, for example ['runs', 'list'].")
    stdin: str | None = Field(None, description="Text a command reads from standard input.")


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
        extra={"jobs": ctx.jobs, "origin": origin},
    )


@router.get("/commands", response_model=list[CommandRow])
def commands(request: Request) -> list[dict[str, Any]]:
    """The commands this gateway runs (Spec 30 §3.2, §3.9)."""
    t0 = time.monotonic()
    remote_state: RemoteState | None = getattr(request.app.state, "remote", None)
    is_remote = isinstance(remote_state, RemoteState)

    rows = []
    for s in sorted(runner.REGISTRY.values(), key=lambda s: s.name):
        if not s.gateway:
            continue
        if is_remote and s.name not in scopes.MOBILE:
            continue
        rows.append({"name": s.name, "schema": s.schema, "stream": s.stream, "help": s.help})

    if is_remote and remote_state is not None:
        device = getattr(request.state, "device", None)
        client = request.client.host if request.client else "127.0.0.1"
        dur = int((time.monotonic() - t0) * 1000)
        remote_state.audit_log.write(
            device_id=device.id if device else None,
            route="commands",
            command=None,
            status=200,
            ok=True,
            code=None,
            reason=None,
            duration_ms=dur,
            client=client,
        )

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
            dur = int((time.monotonic() - t0) * 1000)
            if remote_state is not None:
                remote_state.audit_log.write(
                    device_id=device_id,
                    route="cli",
                    command=None,
                    status=403,
                    ok=False,
                    code="FORBIDDEN_COMMAND",
                    reason="stdin",
                    duration_ms=dur,
                    client=client_ip,
                )
            raise CommandForbidden(command="", reason="stdin")

        stdin_val = ""  # Pass stdin="" to runner in remote mode
        try:
            cmd_path = scopes.check(body.argv)
        except CommandForbidden as exc:
            dur = int((time.monotonic() - t0) * 1000)
            if remote_state is not None:
                remote_state.audit_log.write(
                    device_id=device_id,
                    route="cli",
                    command=exc.command or None,
                    status=403,
                    ok=False,
                    code="FORBIDDEN_COMMAND",
                    reason=exc.reason,
                    duration_ms=dur,
                    client=client_ip,
                )
            raise

    envelope = runner.run_in_process(
        _root(), body.argv, shared=_shared(request), stdin=stdin_val, gone=gone
    )
    dur = int((time.monotonic() - t0) * 1000)

    if is_remote and remote_state is not None:
        ok = bool(envelope.get("ok", False))
        err_code = None
        if not ok and isinstance(envelope.get("error"), dict):
            err_code = envelope["error"].get("code")
        remote_state.audit_log.write(
            device_id=device_id,
            route="cli",
            command=cmd_path,
            status=200,
            ok=ok,
            code=err_code,
            reason=None,
            duration_ms=dur,
            client=client_ip,
        )

    return JSONResponse(content=_plain(envelope))


def _plain(value: Any) -> Any:
    import json

    return json.loads(runner.dumps(value))


@router.post("/stream")
def stream(body: CliCall, request: Request) -> Any:
    """Run a command and stream its events, one JSON object per line (Spec 30 §3.9)."""
    t0 = time.monotonic()
    remote_state: RemoteState | None = getattr(request.app.state, "remote", None)
    is_remote = isinstance(remote_state, RemoteState)
    device = getattr(request.state, "device", None)
    client_ip = request.client.host if request.client else "127.0.0.1"
    device_id = device.id if device is not None else None

    cmd_path: str | None = None
    stdin_val = body.stdin

    if is_remote:
        # 1. Refuse request stdin (Spec 30 §3.9)
        if body.stdin is not None:
            dur = int((time.monotonic() - t0) * 1000)
            if remote_state is not None:
                remote_state.audit_log.write(
                    device_id=device_id,
                    route="stream",
                    command=None,
                    status=403,
                    ok=False,
                    code="FORBIDDEN_COMMAND",
                    reason="stdin",
                    duration_ms=dur,
                    client=client_ip,
                )
            raise CommandForbidden(command="", reason="stdin")

        stdin_val = ""  # Pass stdin="" to runner in remote mode

        # 2. Scope check
        try:
            cmd_path = scopes.check(body.argv)
        except CommandForbidden as exc:
            dur = int((time.monotonic() - t0) * 1000)
            if remote_state is not None:
                remote_state.audit_log.write(
                    device_id=device_id,
                    route="stream",
                    command=exc.command or None,
                    status=403,
                    ok=False,
                    code="FORBIDDEN_COMMAND",
                    reason=exc.reason,
                    duration_ms=dur,
                    client=client_ip,
                )
            raise

        # 3. Stream concurrency limit (at most 4 per device)
        if remote_state is not None and device is not None:
            with remote_state.lock:
                active = remote_state.active_device_streams.get(device.id, set())
                if len(active) >= 4:
                    dur = int((time.monotonic() - t0) * 1000)
                    remote_state.audit_log.write(
                        device_id=device_id,
                        route="stream",
                        command=cmd_path,
                        status=429,
                        ok=False,
                        code="TOO_MANY_CALLS",
                        reason=None,
                        duration_ms=dur,
                        client=client_ip,
                    )
                    return error_response(
                        kind="TOO_MANY_CALLS",
                        message="this phone already has 4 commands running; wait for one to finish",
                        status_code=429,
                        details={"limit": "4"},
                    )

    shared = _shared(request)
    call_id = "c_" + secrets.token_hex(5)
    token = _core.CancelToken()

    if is_remote and remote_state is not None and device is not None:
        with remote_state.lock:
            remote_state.call_owners[call_id] = device.id
            remote_state.call_tokens[call_id] = token
            remote_state.active_device_streams.setdefault(device.id, set()).add(call_id)
    else:
        _CALLS[call_id] = token

    events: queue.Queue[dict[str, Any] | None] = queue.Queue()
    stop_watcher = threading.Event()
    gone = threading.Event()

    # Revocation watcher thread for remote mode (Spec 30 §3.9: re-read device every 2 s)
    if is_remote and remote_state is not None and device is not None:
        dev_id = device.id

        def watcher() -> None:
            while not stop_watcher.wait(timeout=2.0):
                # Check if device was revoked in SQLite
                with remote_state.store._lock, remote_state.store._connect() as conn:
                    cur = conn.execute("SELECT revoked FROM devices WHERE id = ?", (dev_id,))
                    row = cur.fetchone()
                    if row is None or int(row[0]) == 1:
                        token.cancel()
                        break

        threading.Thread(target=watcher, name=f"vt-watch-{call_id}", daemon=True).start()

    def work() -> None:
        try:
            events.put({"event": "start", "call_id": call_id, "command": " ".join(body.argv[:2])})
            envelope = runner.run_in_process(
                _root(),
                body.argv,
                shared=shared,
                emit=events.put,
                cancel=token,
                stdin=stdin_val,
                gone=gone.is_set,
            )
            dur = int((time.monotonic() - t0) * 1000)
            if is_remote and remote_state is not None:
                ok = bool(envelope.get("ok", False))
                err_code = None
                if not ok and isinstance(envelope.get("error"), dict):
                    err_code = envelope["error"].get("code")
                remote_state.audit_log.write(
                    device_id=device_id,
                    route="stream",
                    command=cmd_path,
                    status=200,
                    ok=ok,
                    code=err_code,
                    reason=None,
                    duration_ms=dur,
                    client=client_ip,
                )
            if (
                not envelope.get("ok", False)
                and envelope.get("error", {}).get("code") == "CANCELLED"
            ):
                events.put({"event": "cancelled", "message": envelope["error"]["message"]})
            events.put({"event": "result" if envelope.get("ok") else "error", **envelope})
        finally:
            stop_watcher.set()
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

    threading.Thread(target=work, name=f"vt-{call_id}", daemon=True).start()

    def lines() -> Iterator[str]:
        try:
            while True:
                item = events.get()
                if item is None:
                    return
                yield runner.dumps(item) + "\n"
        finally:
            token.cancel()  # client went away: stop command (Spec 30 §3.9)

    async def watched() -> AsyncIterator[str]:
        """The lines; a caller that disconnects first sends no order (CAP-05).

        The watch sees a disconnect while no line is due; a stream cut off before its end (the
        server stops it when the caller goes) marks the caller gone too.
        """
        ended = False
        async with watch_caller(request, gone):
            try:
                async for line in iterate_in_threadpool(lines()):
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

        dur = int((time.monotonic() - t0) * 1000)
        remote_state.audit_log.write(
            device_id=device_id,
            route="cancel",
            command=None,
            status=200,
            ok=True,
            code=None,
            reason=None,
            duration_ms=dur,
            client=client_ip,
        )
    else:
        tok = _CALLS.get(call_id)
        if tok is not None:
            tok.cancel()
            cancelled = True

    return {"call_id": call_id, "cancelled": cancelled}


__all__ = ["router"]
