"""``plugins`` commands: list, install, update and remove the plugin packages, and install, update,
roll back, pin and prune JS plugins (Spec 37, Spec 41 section 8.2).

``list`` and ``js-list`` run everywhere. ``install``, ``update``, ``remove``, ``js-install``,
``js-remove``, ``js-update``, ``js-use``, ``js-pin``, ``js-unpin`` and ``js-prune`` change the code
that live, paper and exec runs load or the app shows, so each first checks that a person typed it
on their own terminal and refuses before it imports the service. The services,
``services.plugin_manager``, ``services.plugin_js``, ``services.plugin_js_versions`` and
``services.plugin_js_update``, do the work.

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
    help="Plugin packages (sources, execution, brokers) and JS plugins: list, install, remove.",
    no_args_is_help=True,
)

Name = Annotated[str, typer.Argument(help="The package name (its pyproject.toml [project].name).")]
JsName = Annotated[
    str,
    typer.Argument(help="The JS plugin: owner/name, or a name alone for vth/name."),
]
Url = Annotated[
    str | None, typer.Option("--url", help="An https git URL: https://host/owner/repo.")
]
Commit = Annotated[
    str | None, typer.Option("--commit", help="A full 40-character commit hash of --url.")
]
Folder = Annotated[str | None, typer.Option("--path", help="A local folder with pyproject.toml.")]
SubFolder = Annotated[
    str | None,
    typer.Option("--folder", help="With --url: data/<name>, execution/<name> or broker/<name>."),
]
DryRun = Annotated[
    bool, typer.Option("--dry-run", help="Show the manifest and the commit; install nothing.")
]
JsFolder = Annotated[
    str | None, typer.Option("--folder", help="With --url: the plugin's folder (its name).")
]
JsPath = Annotated[str | None, typer.Option("--path", help="A local folder with vth-plugin.json.")]
JsNameOpt = Annotated[
    str | None, typer.Argument(help="The JS plugin: owner/name, or a name alone for vth/name.")
]
JsVersion = Annotated[str, typer.Argument(help="An installed version, such as 1.0.0.")]
JsVersionOpt = Annotated[
    str | None, typer.Argument(help="An installed version to switch to and pin; default: now.")
]
JsTo = Annotated[
    str | None,
    typer.Option("--to", help="The version the source must hold; needed for a pinned plugin."),
]
JsAll = Annotated[
    bool, typer.Option("--all", help="Update every plugin that is not pinned, one by one.")
]
Accept = Annotated[
    bool,
    typer.Option(
        "--accept-changes", help="Take an update that adds a permission or a connect origin."
    ),
]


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
        where = f" ({source['folder']})" if source.get("folder") else ""
        return f"git {source['url']} at {commit[:12]}{where}"
    if source["kind"] == "catalog":
        return f"catalog {source['id']} {source['url']}"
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
        if data["status"] == "dry_run":
            return render.join(block, "Dry run: nothing was installed.")
        return render.join(block, RESTART if data["restart_required"] else "")

    failed = data["status"] == "check_failed"
    return Result("vt.plugins.change.v1", data, text, exit_code=EXIT_USER if failed else 0)


def _js_list_text(data: dict[str, Any]) -> str:
    rows = [
        {
            **item,
            "name": plugin["plugin_id"],
            "source": _source_text(item["source"]),
            "pin": "pinned" if plugin["pinned"] else "",
        }
        for item, plugin in zip(data["items"], data["installed"], strict=True)
    ]
    table = render.table(
        rows,
        [
            ("name", "Name", "l"),
            ("title", "Title", "l"),
            ("version", "Version", "l"),
            ("pin", "Pin", "l"),
            ("status", "Status", "l"),
            ("source", "Source", "l"),
        ],
    )
    errors = [f"{item['name']}: {item['error']}" for item in data["items"] if item["error"]]
    return render.join(table, "\n".join(errors), _reviews_text(data["reviews"]))


def _reviews_text(reviews: list[dict[str, Any]]) -> str:
    """The dry runs kept for a decision: what was checked and what stops the install."""
    if not reviews:
        return ""
    rows = [
        {
            "name": review["manifest"]["name"],
            "version": review["manifest"]["version"],
            "commit": review["commit"][:12] or "-",
            "files": review["checks"]["files"],
            "problems": len(review["problems"]),
        }
        for review in reviews
    ]
    table = render.table(
        rows,
        [
            ("name", "Dry run of", "l"),
            ("version", "Version", "l"),
            ("commit", "Commit", "l"),
            ("files", "Files", "r"),
            ("problems", "Problems", "r"),
        ],
    )
    notes = [
        f"{review['manifest']['name']}: {problem}"
        for review in reviews
        for problem in review["problems"]
    ]
    return render.join(table, "\n".join(notes))


def _js_change_text(data: dict[str, Any]) -> str:
    if "items" in data:
        return render.join(*(_js_change_text(item) for item in data["items"])) or (
            "Nothing to update."
        )
    block = render.record(
        [
            ("action", data["action"]),
            ("name", data["name"]),
            ("status", data["status"]),
            ("before", _state_text(data["before"])),
            ("after", _state_text(data["after"])),
            ("pruned", ", ".join(data.get("pruned") or []) or None),
            ("error", data.get("error")),
        ]
    )
    if data["status"] == "dry_run":
        note = "Dry run: nothing was installed."
    elif data["status"] == "needs_accept":
        note = "Nothing was changed: run it again with --accept-changes to take this update."
    else:
        note = ""
    return render.join(block, note)


def _js_exit(data: dict[str, Any]) -> int:
    """2 when an update waits for ``--accept-changes``; 1 when a plugin of ``--all`` failed."""
    docs = data.get("items", [data])
    if any(doc["status"] == "needs_accept" for doc in docs):
        return 2
    return EXIT_USER if any(doc.get("error") for doc in docs) else 0


def _js_result(data: dict[str, Any]) -> Result:
    return Result(
        "vt.plugins.js.change.v1", data, lambda: _js_change_text(data), exit_code=_js_exit(data)
    )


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
        env: Env,
        name: Name,
        url: Url = None,
        commit: Commit = None,
        path: Folder = None,
        folder: SubFolder = None,
        dry_run: DryRun = False,
    ) -> Result:
        """Install a plugin package from an https git URL (and --folder) or a local folder
        (terminal only)."""
        _typed_on_terminal("install", name)
        from vector_trading.services import plugin_manager

        return _change(
            plugin_manager.install(
                name,
                url=url,
                commit=commit,
                path=path,
                folder=folder,
                dry_run=dry_run,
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

    @cmd(plugins_app, "js-list", "vt.plugins.js.list.v1", group="plugins")
    def plugins_js_list(env: Env) -> Result:
        """List the installed JS plugins: version, source and whether their files are intact."""
        from vector_trading.services import plugin_js

        data = plugin_js.js_list()
        return Result("vt.plugins.js.list.v1", data, lambda: _js_list_text(data))

    @cmd(
        plugins_app,
        "js-install",
        "vt.plugins.js.change.v1",
        group="plugins",
        gateway=False,
        stream=True,
    )
    def plugins_js_install(
        env: Env,
        name: JsName,
        url: Url = None,
        commit: Commit = None,
        path: JsPath = None,
        folder: JsFolder = None,
        dry_run: DryRun = False,
    ) -> Result:
        """Install a JS plugin from an https git URL (and --folder) or a local folder (terminal
        only), as <name>/<version>, and make it the current version. No plugin code runs on this
        machine."""
        _typed_on_terminal("js-install", name)
        from vector_trading.services import plugin_js_versions

        data = plugin_js_versions.js_install(
            name,
            url=url,
            commit=commit,
            path=path,
            folder=folder,
            dry_run=dry_run,
            notice=env.notice,
            progress=env.progress,
        )
        return _js_result(data)

    @cmd(
        plugins_app,
        "js-update",
        "vt.plugins.js.change.v1",
        group="plugins",
        gateway=False,
        stream=True,
    )
    def plugins_js_update(
        env: Env,
        name: JsNameOpt = None,
        to: JsTo = None,
        accept_changes: Accept = False,
        all_plugins: JsAll = False,
    ) -> Result:
        """Update a JS plugin from the source it was installed from (terminal only). It prints
        what the manifest changes first; a new permission or connect origin exits 2 and changes
        nothing until --accept-changes. A pinned plugin is refused unless --to is given. The old
        version stays: js-use switches back."""
        if (name is None) == (not all_plugins):
            raise ConfigError("give a plugin name, or --all")
        _typed_on_terminal("js-update", name or "--all")
        from vector_trading.services import plugin_js_update

        data = plugin_js_update.js_update(
            name,
            to=to,
            accept_changes=accept_changes,
            notice=env.notice,
            progress=env.progress,
            emit=lambda doc: env.event("change", document=doc),
        )
        return _js_result(data)

    @cmd(
        plugins_app,
        "js-use",
        "vt.plugins.js.change.v1",
        group="plugins",
        gateway=False,
        stream=True,
    )
    def plugins_js_use(env: Env, name: JsName, version: JsVersion) -> Result:
        """Switch a JS plugin to an installed version, a rollback (terminal only)."""
        _typed_on_terminal("js-use", name)
        from vector_trading.services import plugin_js_versions

        data = plugin_js_versions.js_use(name, version, notice=env.notice, progress=env.progress)
        return _js_result(data)

    @cmd(
        plugins_app,
        "js-pin",
        "vt.plugins.js.change.v1",
        group="plugins",
        gateway=False,
        stream=True,
    )
    def plugins_js_pin(env: Env, name: JsName, version: JsVersionOpt = None) -> Result:
        """Pin a JS plugin at its current version, or at an installed version (terminal only):
        js-update --all and the update check skip a pinned plugin."""
        _typed_on_terminal("js-pin", name)
        from vector_trading.services import plugin_js_versions

        data = plugin_js_versions.js_pin(name, version, notice=env.notice, progress=env.progress)
        return _js_result(data)

    @cmd(
        plugins_app,
        "js-unpin",
        "vt.plugins.js.change.v1",
        group="plugins",
        gateway=False,
        stream=True,
    )
    def plugins_js_unpin(env: Env, name: JsName) -> Result:
        """Take the pin off a JS plugin (terminal only); its version stays."""
        _typed_on_terminal("js-unpin", name)
        from vector_trading.services import plugin_js_versions

        data = plugin_js_versions.js_unpin(name, notice=env.notice, progress=env.progress)
        return _js_result(data)

    @cmd(
        plugins_app,
        "js-prune",
        "vt.plugins.js.change.v1",
        group="plugins",
        gateway=False,
        stream=True,
    )
    def plugins_js_prune(env: Env, name: JsName) -> Result:
        """Delete the installed versions of a JS plugin except the current one and the previous
        one (terminal only)."""
        _typed_on_terminal("js-prune", name)
        from vector_trading.services import plugin_js_versions

        data = plugin_js_versions.js_prune(name, notice=env.notice, progress=env.progress)
        return _js_result(data)

    @cmd(
        plugins_app,
        "js-remove",
        "vt.plugins.js.change.v1",
        group="plugins",
        gateway=False,
        stream=True,
    )
    def plugins_js_remove(env: Env, name: JsName) -> Result:
        """Remove an installed JS plugin and all its versions (terminal only)."""
        _typed_on_terminal("js-remove", name)
        from vector_trading.services import plugin_js_versions

        data = plugin_js_versions.js_remove(name, notice=env.notice, progress=env.progress)
        return _js_result(data)
