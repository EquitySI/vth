"""``GET /api/v1/usage/summary``: token and cost usage, for the host page of a JS plugin.

Read-only and gateway-guarded (Spec 41 section 8.6), called only by the host page with the plugin's
id as the query parameter ``plugin=<owner>/<name>`` (a bare name is ``equitysi/<name>``), and
refused for a plugin whose manifest lacks ``usage.read``, and for an iframe plugin of another owner
than the official one (``system_metrics.require_runtime``: a worker plugin of any owner is served).
The answer holds figures and the names of harnesses and models: never message text, a session
title or an id (``services/usage_summary.py``).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends

from vector_trading.server.context import Context, get_context
from vector_trading.server.routes.system_metrics import refuse, require_permission
from vector_trading.services import usage_summary
from vector_trading.services.chat.harnesses import get_db_path

__all__ = ["api"]

api = APIRouter(prefix="/usage", tags=["usage"])


@api.get("/summary", response_model=None)
def summary(
    plugin: str,
    group_by: str,
    since: str | None = None,
    until: str | None = None,
    ctx: Context = Depends(get_context),
) -> Any:
    refused = require_permission(plugin, "usage.read")
    if refused is not None:
        return refused
    try:
        first: datetime | None = usage_summary.parse_time(since, "since") if since else None
        last: datetime | None = usage_summary.parse_time(until, "until") if until else None
        return usage_summary.summary(get_db_path(ctx.settings.home), group_by, first, last)
    except usage_summary.Invalid as exc:
        return refuse("INVALID", str(exc), 422)
