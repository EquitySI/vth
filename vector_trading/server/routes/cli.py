"""The gateway: the CLI over HTTP (Spec 28 section 3).

``POST /api/v1/cli`` runs one ``pbt`` command in this process and returns its ``--json`` envelope.
``POST /api/v1/cli/stream`` does the same and streams the events as NDJSON. Nothing here knows a
feature; it only transports commands.
"""

from __future__ import annotations

import functools
import queue
import threading
import time
import uuid
from collections.abc import Iterator
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from vector_trading.cli import runner
from vector_trading.cli.main import root_command
from vector_trading.services.remote import scopes
from vector_trading.services.remote.errors import ForbiddenCommandError

router = APIRouter(prefix="/cli", tags=["cli"])

#: call id -> cancel token of a streaming call that is running
_CALLS: dict[str, Any] = {}
#: call id -> device id of the device that started the streaming call
_CALL_OWNERS: dict[str, str] = {}


class CliCall(BaseModel):
    argv: list[str] = Field(description="The arguments after `pbt`, for example ['runs', 'list'].")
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
    return runner.Shared(ctx.settings, ctx.store, ctx.http_factory, extra={"jobs": ctx.jobs})


@router.get("/commands", response_model=list[CommandRow])
def commands(request: Request) -> list[dict[str, Any]]:
    """The commands this gateway runs."""
    is_remote = getattr(request.app.state, "remote", False)
    rows = []
    for s in sorted(runner.REGISTRY.values(), key=lambda s: s.name):
        if not s.gateway:
            continue
        if is_remote and s.name not in scopes.MOBILE_COMMANDS:
            continue
        rows.append({"name": s.name, "schema": s.schema, "stream": s.stream, "help": s.help})
    return rows


@router.post("")
def run(body: CliCall, request: Request) -> Any:
    """Run a command and return its envelope (HTTP 200 even when the command failed)."""
    from fastapi.responses import JSONResponse

    is_remote = getattr(request.app.state, "remote", False)
    device = getattr(request.state, "device", None)
    cmd_path = ""
    audit_logger = getattr(request.app.state, "audit_logger", None)
    client_ip = request.client.host if request.client else "127.0.0.1"
    device_id = device.id if device is not None else ""

    if is_remote:
        try:
            cmd_path = scopes.check(body.argv)
        except ForbiddenCommandError as exc:
            if audit_logger is not None:
                audit_logger.log(
                    device_id=device_id,
                    command_path=exc.command or " ".join(body.argv[:2]),
                    ok=False,
                    duration_ms=0,
                    client_address=client_ip,
                )
            raise

    t0 = time.monotonic()
    envelope = runner.run_in_process(_root(), body.argv, shared=_shared(request), stdin=body.stdin)
    duration_ms = int((time.monotonic() - t0) * 1000)

    if is_remote and audit_logger is not None:
        audit_logger.log(
            device_id=device_id,
            command_path=cmd_path,
            ok=bool(envelope.get("ok", False)),
            duration_ms=duration_ms,
            client_address=client_ip,
        )

    return JSONResponse(content=_plain(envelope))


def _plain(value: Any) -> Any:
    import json

    return json.loads(runner.dumps(value))


@router.post("/stream")
def stream(body: CliCall, request: Request) -> StreamingResponse:
    """Run a command and stream its events, one JSON object per line."""
    from vector_trading import _core

    is_remote = getattr(request.app.state, "remote", False)
    device = getattr(request.state, "device", None)
    cmd_path = ""
    audit_logger = getattr(request.app.state, "audit_logger", None)
    client_ip = request.client.host if request.client else "127.0.0.1"
    device_id = device.id if device is not None else ""

    if is_remote:
        try:
            cmd_path = scopes.check(body.argv)
        except ForbiddenCommandError as exc:
            if audit_logger is not None:
                audit_logger.log(
                    device_id=device_id,
                    command_path=exc.command or " ".join(body.argv[:2]),
                    ok=False,
                    duration_ms=0,
                    client_address=client_ip,
                )
            raise

    shared = _shared(request)
    call_id = "c_" + uuid.uuid4().hex[:10]
    token = _core.CancelToken()
    _CALLS[call_id] = token
    if is_remote and device is not None:
        _CALL_OWNERS[call_id] = device.id

    events: queue.Queue[dict[str, Any] | None] = queue.Queue()

    def work() -> None:
        t0 = time.monotonic()
        try:
            events.put({"event": "start", "call_id": call_id, "command": " ".join(body.argv[:2])})
            envelope = runner.run_in_process(
                _root(),
                body.argv,
                shared=shared,
                emit=events.put,
                cancel=token,
                stdin=body.stdin,
            )
            duration_ms = int((time.monotonic() - t0) * 1000)
            if is_remote and audit_logger is not None:
                audit_logger.log(
                    device_id=device_id,
                    command_path=cmd_path,
                    ok=bool(envelope.get("ok", False)),
                    duration_ms=duration_ms,
                    client_address=client_ip,
                )
            if not envelope.get("ok", False) and envelope["error"]["code"] == "CANCELLED":
                events.put({"event": "cancelled", "message": envelope["error"]["message"]})
            events.put({"event": "result" if envelope.get("ok") else "error", **envelope})
        finally:
            events.put(None)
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
            token.cancel()  # the client went away: stop the command

    return StreamingResponse(lines(), media_type="application/x-ndjson")


@router.post("/{call_id}/cancel")
def cancel(call_id: str, request: Request) -> dict[str, Any]:
    """Cancel a streaming call."""
    is_remote = getattr(request.app.state, "remote", False)
    if is_remote:
        owner_id = _CALL_OWNERS.get(call_id)
        device = getattr(request.state, "device", None)
        if owner_id is not None and (device is None or device.id != owner_id):
            raise ForbiddenCommandError(
                command=f"cancel {call_id}",
                message="a call id cannot be cancelled by another device.",
            )
    token = _CALLS.get(call_id)
    if token is not None:
        token.cancel()
    return {"call_id": call_id, "cancelled": token is not None}
