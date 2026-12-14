"""``GET /api/v1/system/sample``: the figures of this machine, for the host page of a JS plugin.

Read-only, behind the gateway like every other route (Spec 41 section 8.6). Only the host page
calls it, with the plugin's id as the query parameter ``plugin=<owner>/<name>`` (a bare name is
``vth/<name>``); the plugin's own frame has an opaque origin and no token, so it can never reach
it. A plugin whose manifest lacks ``system.read`` is refused here as well, so the check does not
depend on the page alone.
"""

from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from vector_trading.server.remote import make_error_body
from vector_trading.services import js_plugins, system_metrics

__all__ = ["api", "find_plugin", "refuse", "require_permission", "split_plugin_id"]

api = APIRouter(prefix="/system", tags=["system"])


def refuse(code: str, message: str, status: int) -> JSONResponse:
    return JSONResponse(make_error_body(code, message), status_code=status)


#: ``<owner>/<name>``, or a bare ``<name>``, which means ``vth/<name>`` (the official owner).
_PLUGIN_ID = re.compile(
    r"(?:(?P<owner>[a-z0-9][a-z0-9-]{0,38})/)?(?P<name>[a-z0-9][a-z0-9-]{0,47})"
)
OFFICIAL_OWNER = "vth"


def split_plugin_id(plugin: str) -> tuple[str, str] | None:
    """``(owner, name)`` of a plugin id, or None when it is not one (no dot, no upper case)."""
    found = _PLUGIN_ID.fullmatch(plugin)
    if found is None:
        return None
    return found.group("owner") or OFFICIAL_OWNER, found.group("name")


def find_plugin(plugin: str) -> js_plugins.Installed:
    """The installed plugin of the id ``plugin``.

    The store of this build keeps one folder per name, the official owner's. A lookup of another
    owner is the store's job once it is keyed by owner; until then it finds nothing.
    """
    owner, name = split_plugin_id(plugin) or ("", "")
    if owner != OFFICIAL_OWNER:
        raise js_plugins.NotFound(plugin)
    return js_plugins.find(js_plugins.plugins_root(), name)


def require_permission(plugin: str, permission: str) -> JSONResponse | None:
    """The refusal for a plugin not installed or lacking ``permission``, else None."""
    if split_plugin_id(plugin) is None:
        return refuse("INVALID", "plugin is <owner>/<name>, or a name of the official owner", 422)
    try:
        found = find_plugin(plugin)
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
