"""The JS plugin host routes (Spec 41 section 8): the installed files and the two market reads.

A plugin is named by its id ``<owner>/<name>`` (CCR-41-6), two path segments checked by
``extensions.ids``. ``/plugins-static/<owner>/<name>/<version>/<path>`` serves one installed file
read-only, with the manifest's own content security policy, for an installed plugin only; the
one-segment form ``/plugins-static/<name>/<version>/<path>`` serves only a store folder written
before the owner folders. ``/api/v1/plugins-js`` lists the installed
plugins, each item with its ``id``; its ``/<owner>/<name>/datasets`` and ``/<owner>/<name>/history``
answer the host page (never the plugin: the plugin has an opaque origin and no token) and refuse a
plugin whose manifest lacks ``market.read``.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse, Response

from vector_trading.errors import ConfigError
from vector_trading.extensions import ids
from vector_trading.server.context import Context, get_context
from vector_trading.server.remote import make_error_body
from vector_trading.services import js_plugins

static = APIRouter(tags=["js plugins"], include_in_schema=False)
api = APIRouter(prefix="/plugins-js", tags=["js plugins"])
catalog = APIRouter(prefix="/plugins", tags=["js plugins"])


def _refuse(code: str, message: str, status: int) -> JSONResponse:
    return JSONResponse(make_error_body(code, message), status_code=status)


def _plugin_id(owner: str, name: str) -> str | None:
    """The id ``<owner>/<name>`` of two path segments, or None when they are not one: each segment
    passes the rule of ``extensions.ids`` (a reserved owner such as ``js`` or ``vth`` does not)
    and the id is written the one way the store keys it."""
    written = f"{owner}/{name}"
    try:
        plugin_id = ids.normalize_js_id(written)
    except ConfigError:
        return None
    return plugin_id if plugin_id == written else None


def _serve(plugin: js_plugins.Installed, path: str, base: str) -> Response:
    try:
        body, media = js_plugins.served(plugin, path, base)
    except js_plugins.NotFound:
        return _refuse("NOT_FOUND", "not found", 404)
    return Response(body, media_type=media, headers=js_plugins.response_headers(plugin))


def _installed(plugin_id: str, version: str) -> js_plugins.Installed | None:
    try:
        return js_plugins.find(js_plugins.plugins_root(), plugin_id, version)
    except js_plugins.NotFound:
        return None


@static.get("/plugins-static/{owner}/{name}/{version}/{path:path}")
def serve_namespaced(owner: str, name: str, version: str, path: str) -> Response:
    """One file of ``<owner>/<name>``; a path that names no installed plugin of that form is read
    as the one-segment form, whose version folder may hold sub-folders."""
    plugin_id = _plugin_id(owner, name)
    plugin = None if plugin_id is None else _installed(plugin_id, version)
    if plugin is not None:
        return _serve(plugin, path, f"/plugins-static/{owner}/{name}/{version}")
    return serve(owner, name, f"{version}/{path}")


@static.get("/plugins-static/{name}/{version}/{path:path}")
def serve(name: str, version: str, path: str) -> Response:
    """One file of a plugin the store still holds as ``<name>/``, the layout before the owner
    folders. A bare name reaches no page in an owner folder."""
    plugin = _installed(name, version)
    root = js_plugins.plugins_root()
    if plugin is None or js_plugins.plugin_folder(root, name) != root / name:
        return _refuse("NOT_FOUND", "not found", 404)
    return _serve(plugin, path, f"/plugins-static/{name}/{version}")


@api.get("")
def listing() -> dict[str, Any]:
    """The document of ``vth plugins js-list``: the installed plugins the host serves (``items``
    and ``installed``) and the dry runs kept for a decision (``reviews``), from one reader."""
    from vector_trading.services import plugin_js_store

    document = plugin_js_store.js_list()
    # ``items`` and ``installed`` are the same plugins in the same order: an item gains the id
    # the page builds its addresses from.
    for item, plugin in zip(document["items"], document["installed"], strict=True):
        item["id"] = plugin["plugin_id"]
    return {"schema": "vt.plugins.js.list.v1", **document}


@catalog.get("/catalog", response_model=None)
def plugin_catalog(kind: str = Query("js")) -> Any:
    """``vt.plugins.catalog.v1``: the items of the catalog next to what is installed. ``kind`` is
    one of the seven plugin kinds (``profile``, ``connector``, ``dataset``, ``execution``, ``page``,
    ``harness``, ``execution-profile``), ``all``, or a former name (``js``, the default, ``source``,
    ``python``); any other is ``INVALID``. It reads the local copy of the catalog first and asks the
    source at most once per minute, never for a copy younger than ten minutes (Spec 41 section
    15)."""
    from vector_trading.errors import ConfigError, DataError
    from vector_trading.services.plugin_sources import views

    try:
        return views.catalog_listing(kind)
    except ConfigError as exc:
        return _refuse("INVALID", str(exc), 422)
    except DataError as exc:
        return _refuse("UNAVAILABLE", str(exc)[:300], 503)


def _plugin(owner: str, name: str) -> js_plugins.Installed | None:
    plugin_id = _plugin_id(owner, name)
    if plugin_id is None:
        return None
    try:
        return js_plugins.find(js_plugins.plugins_root(), plugin_id)
    except js_plugins.NotFound:
        return None


@api.get("/{owner}/{name}/datasets", response_model=None)
def datasets(owner: str, name: str, ctx: Context = Depends(get_context)) -> Any:
    plugin = _plugin(owner, name)
    if plugin is None:
        return _refuse("NOT_FOUND", f"plugin '{owner}/{name}' is not installed", 404)
    try:
        return js_plugins.datasets(ctx.settings, plugin)
    except js_plugins.PluginRefused as exc:
        return _refuse("PERMISSION", str(exc), 403)


@api.get("/{owner}/{name}/history", response_model=None)
def history(
    owner: str,
    name: str,
    dataset: str,
    symbols: str | None = None,
    start: str | None = None,
    end: str | None = None,
    limit: int | None = Query(None),
    ctx: Context = Depends(get_context),
) -> Any:
    plugin = _plugin(owner, name)
    if plugin is None:
        return _refuse("NOT_FOUND", f"plugin '{owner}/{name}' is not installed", 404)
    wanted = [item for item in symbols.split(",") if item] if symbols else None
    try:
        return js_plugins.history(ctx.settings, plugin, dataset, wanted, start, end, limit)
    except js_plugins.PluginRefused as exc:
        return _refuse("PERMISSION", str(exc), 403)
    except js_plugins.NotFound:
        return _refuse("NOT_FOUND", f"dataset '{dataset}' does not exist", 404)
    except ValueError as exc:
        return _refuse("INVALID", str(exc), 422)
