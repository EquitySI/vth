"""``plugins`` commands: list, install, update and remove the plugin packages (Spec 37).

``list`` runs everywhere. ``install``, ``update`` and ``remove`` change the code that live, paper
and exec runs load, so each first checks that a person typed it on their own terminal and refuses
before it imports the service. The service, ``services.plugin_manager``, does the work.

This module does not use ``from __future__ import annotations``: Typer reads the real
annotation objects.
"""

from typing import Annotated, Any

import typer

from vector_trading.cli import render, runner
from vector_trading.cli.runner import EXIT_USER, Env, Result, cmd
from vector_trading.errors import ConfigError

__all__ = ["add"]

plugins_app = typer.Typer(
    help="Plugin packages for connectors and execution: list, install, update, remove.",
    no_args_is_help=True,
)

Name = Annotated[str, typer.Argument(help="The package: vector-trading-connectors or -exec.")]
Url = Annotated[
    str | None, typer.Option("--url", help="An https git URL: https://host/owner/repo.")
]
Commit = Annotated[
    str | None, typer.Option("--commit", help="A full 40-character commit hash of --url.")
]
Folder = Annotated[str | None, typer.Option("--path", help="A local folder with pyproject.toml.")]


def _typed_on_terminal(action: str, name: str) -> None:
    """Refuse unless a person typed this change on their own terminal (Spec 37 section 5)."""
    if runner._typed_local((name,)):
        return
    raise ConfigError(
        f"vth plugins {action} runs only when a person types it on their own terminal (Linux or "
        "macOS); the gateway, the desktop app, bots, the phone and programs that start vth "
        "cannot change plugins. On Windows, install with pip as docs/cli/14_plugins.md shows, "
        "then run: vth plugins list"
    )


def _source_text(source: dict[str, Any] | None) -> str | None:
    if source is None:
        return None
    if source["kind"] == "git":
        commit = source.get("commit") or "?"
        return f"git {source['url']} at {commit[:12]}"
    if source["kind"] == "folder":
        editable = " (editable)" if source.get("editable") else ""
        return f"folder {source['path']}{editable}"
    return str(source.get("url") or "other")


def _list_text(data: dict[str, Any]) -> str:
    rows = [{**item, "source": _source_text(item["source"])} for item in data["items"]]
    table = render.table(
        rows,
        [
            ("name", "Name", "l"),
            ("kind", "Kind", "l"),
            ("status", "Status", "l"),
            ("version", "Version", "l"),
            ("source", "Source", "l"),
            ("provides", "Provides", "l"),
        ],
    )
    errors = [f"{item['name']}: {item['error']}" for item in data["items"] if item["error"]]
    return render.join(table, "\n".join(errors))


def _state_text(state: dict[str, Any] | None) -> str | None:
    if state is None:
        return None
    commit = state.get("commit")
    return f"{state['version']} at {commit}" if commit else str(state["version"])


def _change(data: dict[str, Any]) -> Result:
    def text() -> str:
        from vector_trading.services.plugin_manager import RESTART

        block = render.record(
            [
                ("action", data["action"]),
                ("name", data["name"]),
                ("status", data["status"]),
                ("before", _state_text(data["before"])),
                ("after", _state_text(data["after"])),
                ("error", data["error"]),
            ]
        )
        return render.join(block, RESTART if data["restart_required"] else "")

    failed = data["status"] == "check_failed"
    return Result("vt.plugins.change.v1", data, text, exit_code=EXIT_USER if failed else 0)


def add(app: typer.Typer) -> None:
    app.add_typer(plugins_app, name="plugins")

    @cmd(plugins_app, "list", "vt.plugins.list.v1", group="plugins")
    def plugins_list(env: Env) -> Result:
        """List the plugin packages: installed, version, source and whether they load."""
        from vector_trading.services import plugin_manager

        data = plugin_manager.list_plugins()
        return Result("vt.plugins.list.v1", data, lambda: _list_text(data))

    @cmd(
        plugins_app,
        "install",
        "vt.plugins.change.v1",
        group="plugins",
        gateway=False,
        stream=True,
    )
    def plugins_install(
        env: Env, name: Name, url: Url = None, commit: Commit = None, path: Folder = None
    ) -> Result:
        """Install a plugin package from an https git URL or a local folder (terminal only)."""
        _typed_on_terminal("install", name)
        from vector_trading.services import plugin_manager

        return _change(
            plugin_manager.install(
                name,
                url=url,
                commit=commit,
                path=path,
                notice=env.notice,
                progress=env.progress,
            )
        )

    @cmd(
        plugins_app,
        "update",
        "vt.plugins.change.v1",
        group="plugins",
        gateway=False,
        stream=True,
    )
    def plugins_update(env: Env, name: Name, commit: Commit = None) -> Result:
        """Update a plugin package from the source it was installed from (terminal only)."""
        _typed_on_terminal("update", name)
        from vector_trading.services import plugin_manager

        return _change(
            plugin_manager.update(name, commit=commit, notice=env.notice, progress=env.progress)
        )

    @cmd(
        plugins_app,
        "remove",
        "vt.plugins.change.v1",
        group="plugins",
        gateway=False,
        stream=True,
    )
    def plugins_remove(env: Env, name: Name) -> Result:
        """Remove a plugin package (terminal only)."""
        _typed_on_terminal("remove", name)
        from vector_trading.services import plugin_manager

        return _change(plugin_manager.remove(name, notice=env.notice, progress=env.progress))
