"""The JS plugin host routes (Spec 41 section 8): the installed files and the two market reads.

``/plugins-static/<name>/<version>/<path>`` serves one installed file read-only, with the
manifest's own content security policy, for an installed plugin only. ``/api/v1/plugins-js`` lists
the installed plugins; its ``/<name>/datasets`` and ``/<name>/history`` answer the host page (never
the plugin: the plugin has an opaque origin and no token) and refuse a plugin whose manifest lacks
``market.read``.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse, Response

from vector_trading.server.context import Context, get_context
from vector_trading.server.remote import make_error_body
from vector_trading.services import js_plugins

static = APIRouter(tags=["js plugins"], include_in_schema=False)
api = APIRouter(prefix="/plugins-js", tags=["js plugins"])
catalog = APIRouter(prefix="/plugins", tags=["js plugins"])


def _refuse(code: str, message: str, status: int) -> JSONResponse:
    return JSONResponse(make_error_body(code, message), status_code=status)


@static.get("/plugins-static/{name}/{version}/{path:path}")
def serve(name: str, version: str, path: str) -> Response:
    try:
        plugin = js_plugins.find(js_plugins.plugins_root(), name, version)
        headers = js_plugins.response_headers(plugin)
        if path == js_plugins.SHIM_PATH:
            return Response(js_plugins.shim(plugin), media_type="text/javascript", headers=headers)
        body, media = js_plugins.read_file(plugin, path)
    except js_plugins.NotFound:
        return _refuse("NOT_FOUND", "not found", 404)
    if path == plugin.manifest.entry:
        body = js_plugins.with_shim(body, f"/plugins-static/{name}/{version}")
    return Response(body, media_type=media, headers=headers)


@api.get("")
def listing() -> dict[str, Any]:
    """The document of ``vth plugins js-list``: the installed plugins the host serves (``items``
    and ``installed``) and the dry runs kept for a decision (``reviews``), from one reader."""
    from vector_trading.services import plugin_js_store

    return {"schema": "vt.plugins.js.list.v1", **plugin_js_store.js_list()}


@catalog.get("/catalog", response_model=None)
def plugin_catalog(kind: str = Query("js")) -> Any:
    """``vt.plugins.catalog.v1``: the items of the catalog next to what is installed. It reads the
    local copy of the catalog first and asks the source at most once per minute, never for a copy
    younger than ten minutes (Spec 41 section 15)."""
    from vector_trading.errors import ConfigError, DataError
    from vector_trading.services.plugin_sources import views

    try:
        return views.catalog_listing(kind)
    except ConfigError as exc:
        return _refuse("INVALID", str(exc), 422)
    except DataError as exc:
        return _refuse("UNAVAILABLE", str(exc)[:300], 503)


def _plugin(name: str) -> js_plugins.Installed | None:
    try:
        return js_plugins.find(js_plugins.plugins_root(), name)
    except js_plugins.NotFound:
        return None


@api.get("/{name}/datasets", response_model=None)
def datasets(name: str, ctx: Context = Depends(get_context)) -> Any:
    plugin = _plugin(name)
    if plugin is None:
        return _refuse("NOT_FOUND", f"plugin '{name}' is not installed", 404)
    try:
        return js_plugins.datasets(ctx.settings, plugin)
    except js_plugins.PluginRefused as exc:
        return _refuse("PERMISSION", str(exc), 403)


@api.get("/{name}/history", response_model=None)
def history(
    name: str,
    dataset: str,
    symbols: str | None = None,
    start: str | None = None,
    end: str | None = None,
    limit: int | None = Query(None),
    ctx: Context = Depends(get_context),
) -> Any:
    plugin = _plugin(name)
    if plugin is None:
        return _refuse("NOT_FOUND", f"plugin '{name}' is not installed", 404)
    wanted = [item for item in symbols.split(",") if item] if symbols else None
    try:
        return js_plugins.history(ctx.settings, plugin, dataset, wanted, start, end, limit)
    except js_plugins.PluginRefused as exc:
        return _refuse("PERMISSION", str(exc), 403)
    except js_plugins.NotFound:
        return _refuse("NOT_FOUND", f"dataset '{dataset}' does not exist", 404)
    except ValueError as exc:
        return _refuse("INVALID", str(exc), 422)
