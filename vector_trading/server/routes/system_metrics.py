"""``GET /api/v1/system/sample``: the figures of this machine, for the host page of a JS plugin.

Read-only, behind the gateway like every other route (Spec 41 section 8.6). Only the host page
calls it, with the plugin's full id as the query parameter ``plugin=<owner>/<name>``; the plugin's
own frame has an opaque origin and no token, so it can never
reach it. A plugin whose manifest lacks ``system.read`` is refused here as well, so the check does
not depend on the page alone.

Who gets machine and usage data is ``require_runtime`` (Spec 41 sections 8.6 and 8.8): a plugin of
the official owner (``ids.MAINTAINER_OWNER``), or a plugin whose installed manifest says
``runtime: worker``. A worker has no document, so it cannot spell data into a host name; an iframe
plugin of another owner can (Chromium resolves a host its frame names in a preconnect or
DNS-prefetch hint or in a refused navigation, and no page policy governs that), so it is refused
whatever its manifest asks for. Account data (``broker.read``) stays with the official owner for
every runtime: that is the owner's decision, until one release after the worker runtime ships.

A page of the official owner that was installed from a git address which is not EquitySI's is not
the official owner's for these reads (Spec 41 section 8.6, CCR-41-23): the owner in its id is only
what a person typed. A page from a local folder keeps its access: a person tests their own page.
"""

from __future__ import annotations

from typing import Any, Final

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from vector_trading.errors import ConfigError
from vector_trading.extensions import ids
from vector_trading.server.remote import make_error_body
from vector_trading.services import js_plugins, system_metrics
from vector_trading.services.js_plugin_layout import canonical_id, split_id
from vector_trading.services.plugin_sources import lookup

__all__ = [
    "WORKER_PERMISSIONS",
    "api",
    "find_plugin",
    "refuse",
    "require_official_owner",
    "require_permission",
    "require_runtime",
]

api = APIRouter(prefix="/system", tags=["system"])

#: What a worker plugin of any owner may read. ``broker.read`` is not here: the owner decided that
#: account data opens to other owners one release after the worker runtime ships (2026-12-16).
WORKER_PERMISSIONS: Final = frozenset({"system.read", "usage.read"})


def refuse(code: str, message: str, status: int) -> JSONResponse:
    return JSONResponse(make_error_body(code, message), status_code=status)


def find_plugin(plugin: str) -> js_plugins.Installed:
    """The installed plugin of the full id ``plugin``. ``ConfigError`` when ``plugin`` is not a full
    id (a bare name does not say whose plugin it is), ``NotFound`` when it is not installed."""
    if "/" not in plugin:
        raise ConfigError("give the full id <owner>/<name>")
    split_id(plugin)
    return js_plugins.find(js_plugins.plugins_root(), plugin)


def _from_elsewhere(plugin: str, found: js_plugins.Installed) -> bool:
    """Whether a page with the official owner's id came from an address that is not EquitySI's. A
    local folder, and a page without an install record, name no address."""
    source = found.source
    if source is None or source.get("kind") == "folder":
        return False
    return not lookup.official(split_id(plugin)[0], source)


def _elsewhere_refusal(plugin: str, permission: str) -> JSONResponse:
    full = canonical_id(plugin)
    return refuse(
        "PERMISSION",
        f"{permission} is granted to pages that came from EquitySI, and {full} was installed from "
        f"another address: install the page from the catalog. Run: vth plugins remove {full}, "
        f"then: vth plugins install {full}",
        403,
    )


def require_official_owner(plugin: str, permission: str) -> JSONResponse | None:
    """The refusal for a plugin whose owner is not the official owner, or that carries its id but
    was installed from another address, else None. ``plugin`` is an id ``split_id`` accepts."""
    owner, _ = split_id(plugin)
    if owner != ids.MAINTAINER_OWNER:
        return refuse(
            "PERMISSION", f"{permission} is granted to plugins of {ids.MAINTAINER_OWNER} only", 403
        )
    try:
        found = js_plugins.find(js_plugins.plugins_root(), plugin)
    except js_plugins.NotFound:
        return None
    return _elsewhere_refusal(plugin, permission) if _from_elsewhere(plugin, found) else None


def _runtime_refusal(
    plugin: str, found: js_plugins.Installed, permission: str
) -> JSONResponse | None:
    owner, _ = split_id(plugin)
    ours = owner == ids.MAINTAINER_OWNER
    if ours and not _from_elsewhere(plugin, found):
        return None
    if permission not in WORKER_PERMISSIONS:
        return require_official_owner(plugin, permission)
    if found.manifest.runtime == "worker":
        return None
    if ours:
        return _elsewhere_refusal(plugin, permission)
    return refuse(
        "PERMISSION",
        f"{permission} is granted to plugins of {ids.MAINTAINER_OWNER} and to worker plugins "
        "(runtime worker) only",
        403,
    )


def _installed(plugin: str) -> js_plugins.Installed | JSONResponse:
    try:
        return find_plugin(plugin)
    except ConfigError:
        return refuse("INVALID", "plugin is the full id <owner>/<name>", 422)
    except js_plugins.NotFound:
        return refuse("NOT_FOUND", f"plugin '{plugin}' is not installed", 404)


def require_runtime(plugin: str, permission: str) -> JSONResponse | None:
    """The refusal for a plugin whose owner and runtime do not open the data of ``permission``,
    else None. ``system.read`` and ``usage.read``: the official owner (a page that came from
    EquitySI or from a local folder), or a plugin whose installed manifest says
    ``runtime: worker``. Any other permission (``broker.read``): the official owner only. The
    runtime and the source are read from the version the store serves (the folder ``current.json``
    names, which is never edited), never from anything the request says; a plugin that is not
    installed is refused too."""
    found = _installed(plugin)
    if isinstance(found, JSONResponse):
        return found
    return _runtime_refusal(plugin, found, permission)


def require_permission(plugin: str, permission: str) -> JSONResponse | None:
    """The refusal for a plugin not installed, refused by ``require_runtime`` or lacking
    ``permission``, else None. One read of the installed manifest serves both checks."""
    found = _installed(plugin)
    if isinstance(found, JSONResponse):
        return found
    refused = _runtime_refusal(plugin, found, permission)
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
