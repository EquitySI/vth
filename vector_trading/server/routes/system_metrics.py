"""``GET /api/v1/system/sample``: the figures of this machine, for the host page of a JS plugin.

Read-only, behind the gateway like every other route (Spec 41 section 8.6). Only the host page
calls it, with the plugin's name; the plugin's own frame has an opaque origin and no token, so it
can never reach it. A plugin whose manifest lacks ``system.read`` is refused here as well, so the
check does not depend on the page alone.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from vector_trading.server.remote import make_error_body
from vector_trading.services import js_plugins, system_metrics

__all__ = ["api", "refuse", "require_permission"]

api = APIRouter(prefix="/system", tags=["system"])


def refuse(code: str, message: str, status: int) -> JSONResponse:
    return JSONResponse(make_error_body(code, message), status_code=status)


def require_permission(plugin: str, permission: str) -> JSONResponse | None:
    """The refusal for a plugin not installed or lacking ``permission``, else None."""
    try:
        found = js_plugins.find(js_plugins.plugins_root(), plugin)
    except js_plugins.NotFound:
        return refuse("NOT_FOUND", f"plugin '{plugin}' is not installed", 404)
    if permission not in found.manifest.permissions:
        return refuse("PERMISSION", f"the manifest does not ask for {permission}", 403)
    return None


@api.get("/sample", response_model=None)
def sample(plugin: str, metrics: str | None = None) -> Any:
    refused = require_permission(plugin, "system.read")
    if refused is not None:
        return refused
    wanted = [item for item in metrics.split(",") if item] if metrics else None
    try:
        return system_metrics.sample(wanted)
    except system_metrics.Invalid as exc:
        return refuse("INVALID", str(exc), 422)
    except system_metrics.Unavailable as exc:
        return refuse("UNAVAILABLE", str(exc), 503)
