"""The MCP endpoint: ``POST /api/v1/export/mcp`` (Spec 38 section 7).

The key check runs first: the body is read only for a key that passed it. The body is at most
``MAX_BODY`` bytes; the answer is JSON, never an event stream, and no session is kept.
"""

from __future__ import annotations

import json
from typing import Any, NoReturn

import anyio.to_thread
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response

from vector_trading.server.export_auth import require_key
from vector_trading.server.remote import make_error_body
from vector_trading.services.export import Feed
from vector_trading.services.export.mcp import PARSE_ERROR, SUPPORTED, handle
from vector_trading.services.export_keys import ExportKey
from vector_trading.version import __version__

router = APIRouter(prefix="/export", tags=["export"])

#: The largest request body read, in bytes.
MAX_BODY = 64 * 1024
_MCP_HEADERS = ("mcp-protocol-version", "mcp-method", "mcp-name")
_NO_STORE = {"Cache-Control": "no-store"}


class _TooLarge(Exception):
    pass


def _feed(request: Request) -> Feed:
    feed = getattr(request.app.state, "export_feed", None)
    if not isinstance(feed, Feed):
        raise RuntimeError("the export feed is not configured")
    return feed


async def _body(request: Request) -> bytes:
    """The request body, or :class:`_TooLarge` past ``MAX_BODY`` bytes."""
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > MAX_BODY:
        raise _TooLarge
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_BODY:
            raise _TooLarge
        chunks.append(chunk)
    return b"".join(chunks)


def _reject_constant(_: str) -> NoReturn:
    raise ValueError("not JSON")


def _rpc_error(status: int, code: int, message: str, headers: dict[str, str]) -> JSONResponse:
    body = {"jsonrpc": "2.0", "id": None, "error": {"code": code, "message": message}}
    return JSONResponse(body, status_code=status, headers=headers)


def _mcp_headers(request: Request) -> dict[str, str]:
    """The MCP headers; a repeated one is joined, so it matches no body value."""
    found: dict[str, str] = {}
    for name in _MCP_HEADERS:
        values = request.headers.getlist(name)
        if values:
            found[name] = ", ".join(values)
    return found


@router.post("/mcp", include_in_schema=False)
async def mcp(request: Request, key: ExportKey = Depends(require_key)) -> Response:
    """One JSON-RPC message of an MCP client holding an export key."""
    headers = _mcp_headers(request)
    answer = dict(_NO_STORE)
    version = headers.get("mcp-protocol-version")
    if version in SUPPORTED:
        answer["MCP-Protocol-Version"] = version
    try:
        raw = await _body(request)
    except _TooLarge:
        return _rpc_error(413, -32600, f"the body is larger than {MAX_BODY} bytes", answer)
    try:
        body: Any = json.loads(raw, parse_constant=_reject_constant)
    except (ValueError, RecursionError):
        return _rpc_error(400, PARSE_ERROR, "parse error", answer)
    feed = _feed(request)
    feed.ensure_started()
    status, payload = await anyio.to_thread.run_sync(handle, body, headers, key, feed, __version__)
    if payload is None:
        return Response(status_code=status, headers=answer)
    return JSONResponse(payload, status_code=status, headers=answer)


@router.api_route("/mcp", methods=["GET", "DELETE"], include_in_schema=False)
async def mcp_other(_key: ExportKey = Depends(require_key)) -> JSONResponse:
    """No event stream and no session: 405 after the key check (Spec 38 section 7.1)."""
    body = make_error_body("METHOD_NOT_ALLOWED", "send MCP messages with POST")
    return JSONResponse(body, status_code=405, headers={"Allow": "POST", **_NO_STORE})


__all__ = ["MAX_BODY", "router"]
