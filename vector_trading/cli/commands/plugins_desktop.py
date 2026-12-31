"""The read-only ``plugins`` commands of the Plugins page and a JS plugin's tab (Spec 28 section
5.3, Spec 41 sections 8 and 15): ``entry``, ``asset``, ``offers``, ``js-file``, ``js-datasets``
and ``js-history``; the page's listing is ``catalog`` (``plugins_catalog.py``). The desktop app
has no ``vth serve`` and reaches the core only through the commands of its allow-list, so these
are the same reads as the REST routes the browser calls, over ``services.plugin_desktop``.

None of them changes anything. ``entry`` and ``asset`` read the plugin catalog from the shipped
sources the REST routes read (its local copy first); the others read this machine. A change
(install, update, use, remove, pin) stays a command a person types on their own terminal
(``plugins.py``): ``offers`` says so for every kind.

This module does not use ``from __future__ import annotations``: Typer reads the real annotation
objects.
"""

from typing import Annotated, Any

import typer

from vector_trading.cli import render
from vector_trading.cli.runner import Env, Result, cmd

__all__ = ["add"]

ItemId = Annotated[
    str,
    typer.Argument(help="The catalog item: its full id owner/name, or a name that one item has."),
]
Source = Annotated[str, typer.Argument(help="The catalog source of the picture, such as default.")]
Revision = Annotated[
    str,
    typer.Argument(help="The catalog revision it was listed at, or the commit of its release."),
]
Version = Annotated[
    str | None, typer.Option("--version", help="A released version (the latest when not given).")
]
AssetPath = Annotated[str, typer.Argument(help="The picture's path in that revision.")]
Plugin = Annotated[
    str, typer.Argument(help="The JS plugin: owner/name, or a name that one installed plugin has.")
]
Folder = Annotated[
    str, typer.Argument(help="The version folder: the commit, or folder for a path install.")
]
FilePath = Annotated[str, typer.Argument(help="The file in that folder, such as index.html.")]
Dataset = Annotated[str, typer.Option("--dataset", help="A dataset id js-datasets lists.")]
Symbols = Annotated[
    str | None, typer.Option("--symbols", help="Symbols of the dataset, comma separated.")
]
Start = Annotated[str | None, typer.Option("--start", help="The first day or time, ISO 8601.")]
End = Annotated[str | None, typer.Option("--end", help="The last day or time, ISO 8601.")]
Limit = Annotated[
    int | None, typer.Option("--limit", help="The most recent rows to return (1 to 5000).")
]


def _encoded_text(data: dict[str, Any], keys: list[str]) -> str:
    return render.record([(key, data[key]) for key in [*keys, "media", "size"]])


def _entry_text(data: dict[str, Any]) -> str:
    keys = ["display_name", "id", "kind", "title", "version", "commit", "revision"]
    rows = render.pairs_of(data, keys)
    if data["readme"] is not None:
        rows.append(("readme", data["readme"]["state"]))
    return render.record([*rows, *render.pairs_of(data, ["description", "changelog"])])


def _offers_text(data: dict[str, Any]) -> str:
    rows = [
        {"kind": kind, "changes": offer["changes"], "why": offer["message"] or ""}
        for kind, offer in data["kinds"].items()
    ]
    return render.table(
        rows, [("kind", "Kind", "l"), ("changes", "Changes", "l"), ("why", "", "l")]
    )


def _history_text(data: dict[str, Any]) -> str:
    times = data["datetime"]
    return render.record(
        [
            ("id", data["id"]),
            ("rows", len(times)),
            ("first", times[0] if times else None),
            ("last", times[-1] if times else None),
        ]
    )


def add(plugins_app: typer.Typer) -> None:
    @cmd(plugins_app, "entry", "vt.plugins.entry.v1", group="plugins")
    def plugins_entry(env: Env, item: ItemId, version: Version = None) -> Result:
        """Show the README text, the changelog and the pictures of one catalog item."""
        from vector_trading.services.execution.profiles.store import within
        from vector_trading.services.plugin_sources import files

        try:
            with within(env.settings):
                data = files.read_entry(item, version=version, command="entry", notice=env.notice)
        except files.NotListed:
            from vector_trading.errors import DataError

            which = "" if version is None else f" with version '{version[:64]}'"
            raise DataError(f"the catalog lists no item '{item[:80]}'{which}") from None
        return Result("vt.plugins.entry.v1", data, lambda: _entry_text(data))

    @cmd(plugins_app, "asset", "vt.plugins.asset.v1", group="plugins")
    def plugins_asset(env: Env, source: Source, revision: Revision, path: AssetPath) -> Result:
        """Read one picture of the catalog (PNG, JPEG or WebP), base64 encoded."""
        from vector_trading.services import plugin_desktop

        data = plugin_desktop.asset(source, revision, path)
        text = lambda: _encoded_text(data, ["source", "revision", "path"])  # noqa: E731
        return Result("vt.plugins.asset.v1", data, text)

    @cmd(plugins_app, "offers", "vt.plugins.changes.v1", group="plugins")
    def plugins_offers(env: Env) -> Result:
        """Say how each kind of plugin changes on this computer: only by a command typed in a
        terminal (a command run by a program changes none)."""
        from vector_trading.services import plugin_desktop

        data = plugin_desktop.command_offers()
        return Result("vt.plugins.changes.v1", data, lambda: _offers_text(data))

    @cmd(plugins_app, "js-file", "vt.plugins.js.file.v1", group="plugins")
    def plugins_js_file(env: Env, plugin: Plugin, folder: Folder, path: FilePath) -> Result:
        """Read one file of an installed JS plugin as its tab loads it, base64 encoded."""
        from vector_trading.services import plugin_desktop

        data = plugin_desktop.js_file(plugin, folder, path)
        text = lambda: _encoded_text(data, ["id", "folder", "path"])  # noqa: E731
        return Result("vt.plugins.js.file.v1", data, text)

    @cmd(plugins_app, "js-datasets", "vt.plugins.js.datasets.v1", group="plugins")
    def plugins_js_datasets(env: Env, plugin: Plugin) -> Result:
        """List the datasets a JS plugin with market.read may read."""
        from vector_trading.services import plugin_desktop

        data = plugin_desktop.js_datasets(env.settings, plugin)
        columns = [("id", "Id", "l"), ("market", "Market", "l"), ("interval", "Interval", "l")]
        return Result(
            "vt.plugins.js.datasets.v1", data, lambda: render.table(data["datasets"], columns)
        )

    @cmd(plugins_app, "js-history", "vt.plugins.js.history.v1", group="plugins")
    def plugins_js_history(
        env: Env,
        plugin: Plugin,
        dataset: Dataset,
        symbols: Symbols = None,
        start: Start = None,
        end: End = None,
        limit: Limit = None,
    ) -> Result:
        """Read the bars a JS plugin with market.read asks for, as columns."""
        from vector_trading.services import plugin_desktop

        wanted = [item for item in symbols.split(",") if item] if symbols else None
        data = plugin_desktop.js_history(env.settings, plugin, dataset, wanted, start, end, limit)
        return Result("vt.plugins.js.history.v1", data, lambda: _history_text(data))
