"""``vth plugins catalog``: every item of the plugin catalog next to what is installed, the same
listing as ``GET /api/v1/plugins/catalog`` (``vt.plugins.catalog.v1``, Spec 41 section 16.1): its
name, id, kind (one of the plugin kinds), tier, whether and which version is installed, the
latest version and the hosts it reaches.

It changes nothing. It reads the catalog of the shipped sources through the same local copy as
the Plugins page (at most one read of the catalog's host a minute, none for a copy younger than
ten minutes); no other host is reached.

This module does not use ``from __future__ import annotations``: Typer reads the real annotation
objects.
"""

from typing import Annotated, Any

import typer

from vector_trading.cli import render
from vector_trading.cli.runner import Env, Result, cmd

__all__ = ["add"]

SCHEMA = "vt.plugins.catalog.v1"

Kind = Annotated[
    str,
    typer.Option(
        "--kind",
        help=(
            "profile, connector, dataset, execution, page, harness, execution-profile or all "
            "(default); the former js, source and python (every package) still work."
        ),
    ),
]


def _row(entry: dict[str, Any]) -> dict[str, Any]:
    latest = str(entry["latest"])
    return {
        "name": entry["display_name"],
        "id": entry["id"],
        "kind": entry["plugin_kind"],
        "tier": entry["tier"],
        "installed": "yes" if entry["installed"] else "no",
        "current": entry["current"] or "",
        "latest": f"{latest} (update)" if entry["update_available"] else latest,
        "hosts": ", ".join(entry["hosts"]),
    }


def left_out_text(count: int) -> str:
    """The line about the plugins of a kind that this vth does not know; empty when there are
    none."""
    if not count:
        return ""
    shown = "1 more plugin is" if count == 1 else f"{count} more plugins are"
    what = "it" if count == 1 else "them"
    return f"{shown} of a kind that this vth does not know yet: an update of vth would show {what}."


def _text(data: dict[str, Any]) -> str:
    rows = [_row(entry) for entry in data["entries"]]
    table = render.table(
        rows,
        [
            ("name", "Name", "l"),
            ("id", "Id", "l"),
            ("kind", "Kind", "l"),
            ("tier", "Tier", "l"),
            ("installed", "Installed", "l"),
            ("current", "Current", "l"),
            ("latest", "Latest", "l"),
            ("hosts", "Hosts", "l"),
        ],
    )
    pairs: list[tuple[str, Any]] = [("revision", data["revision"]), ("changes", data["changes"])]
    if data["reason"]:
        pairs.append(("as of", f"{data['reason']}, offline"))
    return render.join(table, left_out_text(data.get("left_out", 0)), render.record(pairs))


def add(plugins_app: typer.Typer) -> None:
    @cmd(plugins_app, "catalog", SCHEMA, group="plugins")
    def plugins_catalog(env: Env, kind: Kind = "all") -> Result:
        """List the catalog's items of every kind: installed or not, tier and hosts. Read-only."""
        from vector_trading.services.execution.profiles.store import within
        from vector_trading.services.plugin_sources.views import catalog_listing

        with within(env.settings):
            data = catalog_listing(kind)
        return Result(SCHEMA, data, lambda: _text(data))
