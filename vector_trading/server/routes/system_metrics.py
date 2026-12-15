"""``GET /api/v1/system/sample``: the figures of this machine, for the host page of a JS plugin.

Read-only, behind the gateway like every other route (Spec 41 section 8.6). Only the host page
calls it, with the plugin's id as the query parameter ``plugin=<owner>/<name>`` (a bare name is
``equitysi/<name>``); the plugin's own frame has an opaque origin and no token, so it can never
reach it. A plugin whose manifest lacks ``system.read`` is refused here as well, so the check does
not depend on the page alone. Only plugins of the official owner (``ids.MAINTAINER_OWNER``) get
machine and usage data, whatever their manifest asks for: WebRTC is closed in the plugin's frame,
but Chromium still resolves and connects to a host the frame names in a preconnect or DNS-prefetch
hint or in a navigation its policy refuses, and no page policy governs that (Spec 41 section 8.6).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from vector_trading.errors import ConfigError
from vector_trading.extensions import ids
from vector_trading.server.remote import make_error_body
from vector_trading.services import js_plugins, system_metrics
from vector_trading.services.js_plugin_layout import split_id

__all__ = ["api", "find_plugin", "refuse", "require_official_owner", "require_permission"]

api = APIRouter(prefix="/system", tags=["system"])


def refuse(code: str, message: str, status: int) -> JSONResponse:
    return JSONResponse(make_error_body(code, message), status_code=status)


def find_plugin(plugin: str) -> js_plugins.Installed:
    """The installed plugin of the id ``plugin``: the store's own lookup, which reads a bare name
    as ``equitysi/<name>``. ``ConfigError`` when ``plugin`` is not an id, ``NotFound`` when it is
    not installed."""
    split_id(plugin)
    return js_plugins.find(js_plugins.plugins_root(), plugin)


def require_official_owner(plugin: str, permission: str) -> JSONResponse | None:
    """The refusal for a plugin whose owner is not the official owner, else None. ``plugin`` is an
    id ``split_id`` accepts; a bare name is the official owner's."""
    owner, _ = split_id(plugin)
    if owner != ids.MAINTAINER_OWNER:
        return refuse(
            "PERMISSION", f"{permission} is granted to plugins of {ids.MAINTAINER_OWNER} only", 403
        )
    return None


def require_permission(plugin: str, permission: str) -> JSONResponse | None:
    """The refusal for a plugin not installed, not of the official owner or lacking
    ``permission``, else None."""
    try:
        found = find_plugin(plugin)
    except ConfigError:
        return refuse("INVALID", "plugin is <owner>/<name>, or a name of the official owner", 422)
    except js_plugins.NotFound:
        return refuse("NOT_FOUND", f"plugin '{plugin}' is not installed", 404)
    refused = require_official_owner(plugin, permission)
    if refused is not None:
        return refused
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
