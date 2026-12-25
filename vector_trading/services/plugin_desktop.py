"""The plugin reads of the Plugins page and of a JS plugin's tab as commands (Spec 41 sections 8
and 15, Spec 28 section 5.3): what the desktop app runs where the browser calls the REST API of
``vth serve``, which the app does not have.

Each function wraps the service the REST route calls, so a rule lives in one place:
``plugin_sources.views`` and ``plugin_sources.files`` (the catalog, an entry, a picture),
``js_plugins`` (a plugin's files, its datasets and its history reads) and
``plugin_change_rules.offered`` (what this machine offers). Nothing here changes a plugin.

A change stays where Spec 37 section 5 and Spec 41 section 16 put it. A command cannot tell the
desktop app from a bot, an agent or any other program that starts ``vth``: none of them is a
person at a terminal, and none of them can show a pairing code on one (CCR-41-11). So
``command_offers`` reports every kind the page could change by click or after pairing as
``terminal``, with the reason ``desktop_app``: the page then shows the command to type, and no
prepare, apply, pin or pairing command exists.
"""

from __future__ import annotations

import base64
from typing import Any

from vector_trading.errors import ConfigError, DataError
from vector_trading.extensions import ids
from vector_trading.services import js_plugins
from vector_trading.services.plugin_sources import lookup

#: The reason of a kind the page would change by click or after pairing.
DESKTOP_REASON = "desktop_app"
DESKTOP_MESSAGE = (
    "a command run by the desktop app or another program changes no plugin: type the command "
    "in a terminal on this computer"
)

__all__ = [
    "DESKTOP_MESSAGE",
    "DESKTOP_REASON",
    "HostRefused",
    "asset",
    "command_offers",
    "js_datasets",
    "js_file",
    "js_history",
]


class HostRefused(ConfigError):  # type: ignore[misc]
    """A read the host API refuses, with the code a plugin gets (``details.host_code``): the
    codes of the REST answer, ``PERMISSION`` or ``INVALID``."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.details = {"host_code": code}


def command_offers() -> dict[str, Any]:
    """``vt.plugins.changes.v1`` for a caller that runs commands: ``offered`` of this machine
    with no pairing, and ``terminal`` in place of ``click`` and ``pair``. A kind this machine
    cannot change at all (no git, the frozen bundle, Python on Windows) keeps its own reason."""
    from vector_trading.services.plugin_change_rules import offered

    doc = offered(local=True, ui=None)
    kinds: dict[str, dict[str, Any]] = {}
    for kind, offer in doc["kinds"].items():
        if offer["changes"] in ("click", "pair"):
            offer = {"changes": "terminal", "reason": DESKTOP_REASON, "message": DESKTOP_MESSAGE}
        kinds[kind] = offer
    return {**doc, "kinds": kinds}


def _encoded(data: bytes, media: str) -> dict[str, Any]:
    return {
        "media": media,
        "size": len(data),
        "encoding": "base64",
        "data": base64.b64encode(data).decode("ascii"),
    }


def asset(source: str, revision: str, path: str) -> dict[str, Any]:
    """One picture of the catalog, or of the README of a release when ``revision`` is its commit
    (``files.read_asset``), checked as the asset route checks it."""
    from vector_trading.services.plugin_sources import files

    try:
        data, media = files.read_asset(source, revision, path)
    except files.NotListed:
        raise DataError("neither the catalog nor the README of the release names it") from None
    return {"source": source, "revision": revision, "path": path, **_encoded(data, media)}


def _plugin_id(text: str, command: str) -> str:
    """The id ``<owner>/<name>`` of the installed page ``text`` means for ``vth plugins
    <command>``. The name rule reads a bare name (Spec 41 section 8.6); a full id is taken as it
    is, and what is wrong with it is said by the read."""
    if "/" not in text:
        plugin = lookup.typed(text, command, first="page")
        if plugin is None:
            ids.check_js_name(text)
            raise DataError(f"plugin '{text}' is not installed")
        return plugin.id
    try:
        plugin_id = ids.normalize_js_id(text)
    except ConfigError:
        raise ConfigError(f"'{text[:80]}' is not a JS plugin id: owner/name") from None
    if js_plugins.plugin_folder(js_plugins.plugins_root(), plugin_id).is_dir():
        return plugin_id
    plugin = lookup.typed(text, command, first="page")
    return plugin_id if plugin is None else plugin.id


def _installed(plugin_id: str, folder: str | None = None) -> js_plugins.Installed:
    try:
        return js_plugins.find(js_plugins.plugins_root(), plugin_id, folder)
    except js_plugins.NotFound:
        raise DataError(f"plugin '{plugin_id}' is not installed") from None


def js_file(plugin: str, folder: str, path: str) -> dict[str, Any]:
    """One file of an installed plugin as ``/plugins-static/<owner>/<name>/<folder>/<path>``
    serves it (``js_plugins.served``): the entry page with the shim, the shim, or the file."""
    plugin_id = _plugin_id(plugin, "js-file")
    found = _installed(plugin_id, folder)
    try:
        data, media = js_plugins.served(found, path, f"/plugins-static/{plugin_id}/{folder}")
    except js_plugins.NotFound:
        raise DataError(f"plugin '{plugin_id}' has no file '{path[:120]}'") from None
    return {"id": plugin_id, "folder": folder, "path": path, **_encoded(data, media)}


def js_datasets(settings: Any, plugin: str) -> dict[str, Any]:
    """The datasets a plugin with ``market.read`` may read (``js_plugins.datasets``)."""
    plugin_id = _plugin_id(plugin, "js-datasets")
    try:
        rows = js_plugins.datasets(settings, _installed(plugin_id))
    except js_plugins.PluginRefused as exc:
        raise HostRefused("PERMISSION", str(exc)) from None
    return {"id": plugin_id, "datasets": rows}


def js_history(
    settings: Any,
    plugin: str,
    dataset: str,
    symbols: list[str] | None,
    start: str | None,
    end: str | None,
    limit: int | None,
) -> dict[str, Any]:
    """The bars a plugin with ``market.read`` reads (``js_plugins.history``), as columns."""
    plugin_id = _plugin_id(plugin, "js-history")
    found = _installed(plugin_id)
    try:
        columns = js_plugins.history(settings, found, dataset, symbols, start, end, limit)
    except js_plugins.PluginRefused as exc:
        raise HostRefused("PERMISSION", str(exc)) from None
    except js_plugins.NotFound:
        raise DataError(f"dataset '{dataset[:80]}' does not exist") from None
    except ValueError as exc:
        raise HostRefused("INVALID", str(exc)) from None
    return {"id": plugin_id, **columns}
