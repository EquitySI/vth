"""The worker's node routes, ``/api/v1/node/*``, served by ``vth serve --node`` (DIST-04, DIST-05).

Only a device of scope ``worker`` (a main that paired with this worker) reaches them; the remote
auth middleware has already checked its token. Each call writes one line to this worker's audit
log. The routes run what ``services/dispatch`` allows and nothing else.
"""

from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from vector_trading.errors import ConfigError
from vector_trading.server.remote import RemoteState, error_response
from vector_trading.services import data_fingerprint
from vector_trading.services.dispatch import readiness, rules
from vector_trading.services.dispatch.client import PROTOCOL_HEADER
from vector_trading.services.dispatch.node_server import NodeJobs, NodeRefused
from vector_trading.services.remote import nodes

router = APIRouter(prefix="/node", tags=["node"])

_ID = r"^jb_[0-9a-f]{12}$"
_SHA = r"^[0-9a-f]{64}$"


class JobBody(BaseModel):
    job_id: str = Field(pattern=_ID)
    spec: dict[str, Any]


class CommitBody(BaseModel):
    sha256: str = Field(pattern=_SHA)
    size: int = Field(ge=0)
    file: str = Field(min_length=1, max_length=140)
    meta: dict[str, Any] | None = None


class _Refusal(Exception):
    def __init__(self, kind: str, message: str, status: int) -> None:
        super().__init__(message)
        self.kind, self.message, self.status = kind, message, status


def _context(request: Request) -> tuple[RemoteState, NodeJobs, str]:
    state = getattr(request.app.state, "remote", None)
    jobs = getattr(request.app.state, "node_jobs", None)
    device = getattr(request.state, "device", None)
    if not isinstance(state, RemoteState) or not isinstance(jobs, NodeJobs) or device is None:
        raise _Refusal("NOT_FOUND", "not found", 404)
    if device.scope != "worker":
        raise _Refusal("FORBIDDEN", "only a paired main reaches the node routes", 403)
    return state, jobs, str(device.id)


def _check_protocol(value: str | None) -> None:
    """Refuse a main whose node protocol is outside this worker's range, naming the side to
    update (DIST-08). A main that sends none speaks the first protocol."""
    if value is None:
        return
    try:
        peer = int(value)
    except ValueError:
        raise nodes.VersionRefused(f"'{value[:16]}' is not a node protocol") from None
    nodes.check_protocol(peer, "main", "worker")


def _client(request: Request) -> str:
    return request.client.host if request.client else "127.0.0.1"


async def _serve(request: Request, route: str, command: str | None, work: Any) -> Any:
    """Run ``work(jobs, device_id)`` off the event loop; map refusals; write the audit line."""
    started = time.monotonic()
    try:
        state, jobs, device_id = _context(request)
    except _Refusal as exc:
        return error_response(kind=exc.kind, message=exc.message, status_code=exc.status)
    status, code = 200, None
    try:
        _check_protocol(request.headers.get(PROTOCOL_HEADER))
        result = await run_in_threadpool(work, jobs, device_id)
    except nodes.VersionRefused as exc:
        status, code = 409, "VERSION_MISMATCH"
        result = error_response(kind=code, message=str(exc), status_code=409)
    except NodeRefused as exc:
        status, code = exc.status, exc.kind
        result = error_response(kind=exc.kind, message=str(exc), status_code=exc.status)
    except ConfigError as exc:
        status, code = 422, "REFUSED"
        result = error_response(kind="REFUSED", message=str(exc), status_code=422)
    state.audit_log.write(
        device_id=device_id,
        route=route,
        command=command,
        status=status,
        ok=status == 200,
        code=code,
        reason=None,
        duration_ms=int((time.monotonic() - started) * 1000),
        client=_client(request),
    )
    return result


def _has_inputs(settings: Any, spec: dict[str, Any]) -> None:
    """Refuse a spec whose datasets or plugin versions this worker does not hold."""
    for wanted in spec["datasets"]:
        path = data_fingerprint.dataset_file(settings, str(wanted.get("id") or ""))
        if path is None or data_fingerprint.fingerprint(path) != wanted.get("fingerprint"):
            raise NodeRefused(
                "DATASET_MISSING", f"dataset {wanted.get('id')} with that fingerprint is not here"
            )
    have = {p["name"].lower(): p["version"] for p in readiness.installed_plugins()}
    for needed in spec["plugins"]:
        if have.get(str(needed.get("name", "")).lower()) != needed.get("version"):
            raise NodeRefused(
                "PLUGIN_MISSING", f"plugin {needed.get('name')} {needed.get('version')} is not here"
            )


@router.post("/jobs")
async def submit(body: JobBody, request: Request) -> Any:
    settings = request.app.state.ctx.settings

    def work(jobs: NodeJobs, device_id: str) -> Any:
        spec = rules.check_spec(body.spec)
        _has_inputs(settings, spec)
        return jobs.submit(body.job_id, spec, device_id)

    return await _serve(request, "node_job", str(body.spec.get("kind") or ""), work)


@router.get("/jobs/{job_id}")
async def show(job_id: str, request: Request) -> Any:
    return await _serve(request, "node_status", None, lambda j, d: j.view(job_id, d))


@router.post("/jobs/{job_id}/cancel")
async def cancel(job_id: str, request: Request) -> Any:
    return await _serve(request, "node_cancel", None, lambda j, d: j.cancel(job_id, d))


@router.get("/jobs/{job_id}/result")
async def result(job_id: str, request: Request, offset: int = 0, limit: int = 8 << 20) -> Any:
    def work(jobs: NodeJobs, device_id: str) -> Any:
        piece = jobs.read_result(job_id, device_id, offset, limit)
        return Response(content=piece, media_type="application/octet-stream")

    return await _serve(request, "node_result", None, work)


@router.delete("/jobs/{job_id}")
async def acknowledge(job_id: str, request: Request) -> Any:
    return await _serve(request, "node_ack", None, lambda j, d: j.acknowledge(job_id, d))


def _incoming(request: Request, jobs: NodeJobs) -> readiness.Incoming:
    return readiness.Incoming(jobs.home, request.app.state.ctx.settings)


@router.get("/datasets/{dataset_id}")
async def dataset_offset(dataset_id: str, sha256: str, size: int, request: Request) -> Any:
    def work(jobs: NodeJobs, _device: str) -> Any:
        return {"offset": _incoming(request, jobs).offset(sha256, size)}

    return await _serve(request, "node_dataset", dataset_id, work)


@router.put("/datasets/{dataset_id}")
async def dataset_piece(
    dataset_id: str, sha256: str, size: int, offset: int, request: Request
) -> Any:
    length = int(request.headers.get("content-length") or 0)
    if length > readiness.CHUNK_BYTES:
        return error_response(kind="TOO_LARGE", message="a piece is at most 8 MiB", status_code=413)
    piece = await request.body()

    def work(jobs: NodeJobs, _device: str) -> Any:
        return {"offset": _incoming(request, jobs).write(sha256, size, offset, piece)}

    return await _serve(request, "node_dataset", dataset_id, work)


@router.post("/datasets/{dataset_id}/commit")
async def dataset_commit(dataset_id: str, body: CommitBody, request: Request) -> Any:
    def work(jobs: NodeJobs, _device: str) -> Any:
        incoming = _incoming(request, jobs)
        return incoming.commit(dataset_id, body.sha256, body.size, body.file, body.meta)

    return await _serve(request, "node_dataset", dataset_id, work)


__all__ = ["router"]
