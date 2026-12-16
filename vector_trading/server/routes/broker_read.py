"""``GET /api/v1/broker-read/{accounts,snapshot,quote}``: host API 3, an account, read only.

Behind the gateway like every other route (Spec 41 section 8.7). Only the host page calls it, with
the plugin's id as the query parameter ``plugin=<owner>/<name>``; the plugin's frame has an opaque
origin, no token and an empty ``connect``, so it can never reach it. A plugin that is not
installed, whose manifest lacks ``broker.read``, or whose owner is not the official owner is
refused here, so the check does not depend on the page alone; a worker plugin of another owner is
refused too (the owner's decision, pending one release; Spec 41 section 8.7). The reads are
``services.broker_read``: no route here sends, changes or removes an order.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from vector_trading.server.context import Context, get_context
from vector_trading.server.routes.connectors import get_service
from vector_trading.server.routes.system_metrics import (
    refuse,
    require_official_owner,
    require_permission,
)
from vector_trading.services import broker_read

__all__ = ["api"]

api = APIRouter(prefix="/broker-read", tags=["broker read"])

PERMISSION = "broker.read"


def _refused(plugin: str) -> JSONResponse | None:
    """The refusal for this plugin, else None. Account data goes to the official owner's plugins
    only, whatever their runtime: a worker plugin of another owner may read local data
    (``require_runtime``), but not an account. That is a decision of the owner (2026-12-16), not
    a limit of the worker: ``broker.read`` opens to other owners one release after the worker
    runtime ships. The owner check is named here too, so it holds whatever
    ``require_permission`` becomes."""
    return require_permission(plugin, PERMISSION) or require_official_owner(plugin, PERMISSION)


def _reader(request: Request, ctx: Context) -> broker_read.BrokerReader:
    reader: broker_read.BrokerReader | None = getattr(request.app.state, "broker_read", None)
    if reader is None:
        reader = broker_read.BrokerReader(get_service(request, ctx))
        request.app.state.broker_read = reader
    return reader


@api.get("/accounts", response_model=None)
def accounts(plugin: str, request: Request, ctx: Context = Depends(get_context)) -> Any:
    refused = _refused(plugin)
    if refused is not None:
        return refused
    try:
        return _reader(request, ctx).accounts()
    except broker_read.Unreadable as exc:
        return refuse("UNAVAILABLE", str(exc), 503)


@api.get("/snapshot", response_model=None)
async def snapshot(
    plugin: str, account_id: str, request: Request, ctx: Context = Depends(get_context)
) -> Any:
    refused = _refused(plugin)
    if refused is not None:
        return refused
    try:
        return await _reader(request, ctx).snapshot(account_id)
    except broker_read.Unknown:
        return refuse("NOT_FOUND", "no connected account has this account_id", 404)
    except broker_read.Unreadable as exc:
        return refuse("UNAVAILABLE", str(exc), 503)


@api.get("/quote", response_model=None)
async def quote(
    plugin: str,
    account_id: str,
    symbol: str,
    request: Request,
    ctx: Context = Depends(get_context),
) -> Any:
    refused = _refused(plugin)
    if refused is not None:
        return refused
    try:
        return await _reader(request, ctx).quote(account_id, symbol)
    except broker_read.Unknown:
        return refuse("NOT_FOUND", "no connected account has this account_id", 404)
    except broker_read.Unreadable as exc:
        return refuse("UNAVAILABLE", str(exc), 503)
    except ValueError as exc:
        return refuse("INVALID", str(exc), 422)
