"""``vth plugins source list``: the sources the core reads plugin catalogs from (Spec 41 section
15.4). The list is shipped data and nothing edits it, so this is the only ``source`` command: there
is no ``source add`` and no ``source remove``.

It sends nothing: it prints the shipped list.

This module does not use ``from __future__ import annotations``: Typer reads the real annotation
objects.
"""

import typer

from vector_trading.cli import render
from vector_trading.cli.runner import Env, Result, cmd

__all__ = ["add"]

SCHEMA = "vt.plugins.source.list.v1"

source_app = typer.Typer(
    help="The plugin sources the core reads catalogs from (a fixed list).", no_args_is_help=True
)


def _text(data: dict[str, list[dict[str, object]]]) -> str:
    table = render.table(
        data["sources"],
        [("id", "Id", "l"), ("url", "Repository", "l"), ("title", "Title", "l")],
    )
    sends = [f"{item['id']}: sends {item['sends']}" for item in data["sources"]]
    return render.join(table, "\n".join(sends))


def add(plugins_app: typer.Typer) -> None:
    plugins_app.add_typer(source_app, name="source")

    @cmd(source_app, "list", SCHEMA, group="plugins source")
    def plugins_source_list(env: Env) -> Result:
        """List the plugin sources: id, repository, and what reading one sends."""
        from vector_trading.services.plugin_sources import registry

        data = {
            "sources": [
                {
                    "id": source.id,
                    "url": source.url,
                    "title": getattr(source, "title", source.id),
                    "hosts": list(source.hosts),
                    "sends": source.sends,
                }
                for source in registry.sources()
            ]
        }
        return Result(SCHEMA, data, lambda: _text(data))
