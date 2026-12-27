"""``plugins`` commands: list, install, update and remove the plugin packages, and install, update,
roll back, pin and prune JS plugins (Spec 37, Spec 41 section 8.2).

``list``, ``catalog``, ``js-list``, ``js-outdated`` and ``source list`` run everywhere and change
nothing, as do the other reads of the Plugins page and a JS plugin's tab in ``plugins_desktop.py``;
``js-versions`` reads a plugin catalog from its repository and runs only when a person types it.
``install``, ``update``, ``remove``, ``migrate``, ``js-install``, ``js-remove``, ``js-update``,
``js-use``, ``js-pin``, ``js-unpin`` and ``js-prune`` change the code that live, paper and exec
runs load or the app shows, or the files that say what is installed, so each first checks that a
person typed it on their own terminal and refuses before it imports the service. The services,
``services.plugin_manager``, ``services.plugin_js``, ``services.plugin_js_versions`` and
``services.plugin_js_update``, do the work.

This module does not use ``from __future__ import annotations``: Typer reads the real
annotation objects.
"""

from typing import Annotated, Any

import typer

from vector_trading.cli import render, runner
from vector_trading.cli.commands import plugins_catalog, plugins_desktop, plugins_source
from vector_trading.cli.commands.plugins_text import (
    _js_change_text,
    _js_list_text,
    _list_text,
    _migrate_text,
    _outdated_text,
    _state_text,
    _versions_text,
)
from vector_trading.cli.runner import EXIT_USER, Env, Result, cmd
from vector_trading.errors import ConfigError

__all__ = ["add"]

plugins_app = typer.Typer(
    help=(
        "Plugins of five kinds (profile, connector, dataset, execution, page): list, install, "
        "remove."
    ),
    no_args_is_help=True,
)

Name = Annotated[
    str,
    typer.Argument(help="The item: its full id owner/name, or a name that one item alone has."),
]
NameOpt = Annotated[
    str | None,
    typer.Argument(
        help="The item: its full id owner/name, or a name that one item alone has. It may be left "
        "out with --url https://github.com/... and with a --path that holds a package."
    ),
]
Version = Annotated[
    str | None,
    typer.Option(
        "--version",
        help="The version to install, of the catalog or of the releases (tags v<version>) of "
        "--url, or latest (the default).",
    ),
]
AllowYanked = Annotated[
    bool,
    typer.Option("--allow-yanked", help="Install a yanked version named with --version."),
]
PinVersion = Annotated[
    str | None, typer.Argument(help="The installed version to pin; default: the installed one.")
]
JsName = Annotated[
    str,
    typer.Argument(
        help="The JS plugin: its full id owner/name, or a name that one plugin alone has "
        "(js-install needs the full id)."
    ),
]
Url = Annotated[
    str | None, typer.Option("--url", help="An https git URL: https://host/owner/repo.")
]
Commit = Annotated[
    str | None, typer.Option("--commit", help="A full 40-character commit hash of --url.")
]
Folder = Annotated[
    str | None, typer.Option("--path", help="The local folder of a plugin of any kind.")
]
SubFolder = Annotated[
    str | None,
    typer.Option(
        "--folder",
        help="With --url: the folder of the plugin when it is not at the root of the repository, "
        "such as page/owner/name.",
    ),
]
DryRun = Annotated[
    bool,
    typer.Option(
        "--dry-run",
        help="Show the kind, id, version, commit, hosts, what it sends and its credentials; "
        "install nothing.",
    ),
]
JsFolder = Annotated[
    str | None,
    typer.Option("--folder", help="With --url: the plugin's folder when it is not at the root."),
]
JsPath = Annotated[str | None, typer.Option("--path", help="A local folder with vth-plugin.json.")]
JsNameOpt = Annotated[
    str | None,
    typer.Argument(help="The JS plugin: owner/name, or a name that one installed plugin has."),
]
JsVersion = Annotated[str, typer.Argument(help="An installed version, such as 1.0.0.")]
JsVersionOpt = Annotated[
    str | None, typer.Argument(help="An installed version to switch to and pin; default: now.")
]
JsVersionFlag = Annotated[
    str | None,
    typer.Option(
        "--version",
        help="A plugin installed by id from the catalog: its version, or latest (the default).",
    ),
]
JsTo = Annotated[
    str | None,
    typer.Option("--to", help="The version the source must hold; needed for a pinned plugin."),
]
JsAll = Annotated[
    bool, typer.Option("--all", help="Update every plugin that is not pinned, one by one.")
]
Yes = Annotated[
    bool,
    typer.Option("--yes", help="Remove without a prompt, also when accounts use the plugin."),
]
Accept = Annotated[
    bool,
    typer.Option(
        "--accept-changes", help="Take an update that adds a permission or a connect origin."
    ),
]


def _typed_on_terminal(action: str, *forms: str) -> None:
    """Refuse unless a person typed this change, one of ``forms``, on their own terminal (Spec 37
    section 5)."""
    if runner._typed_local(forms):
        return
    raise ConfigError(
        f"vth plugins {action} runs only when a person types it on their own terminal (Linux or "
        "macOS); the gateway, the desktop app, bots, the phone and programs that start vth "
        "cannot change plugins. On Windows, install with pip as docs/cli/14_plugins.md shows, "
        "then run: vth plugins list"
    )


def _confirm_accounts(env: Env, name: str, yes: bool) -> None:
    """Name the connector accounts that removing ``name`` makes unavailable, then ask.

    A name that ships no connector, or that no account uses, is not asked about. A connector
    package that does not load cannot say which accounts it serves: that is said, and the removal
    goes on, because it is the way out.
    """
    from importlib import metadata

    from vector_trading.cli.commands import connectors
    from vector_trading.connectors.errors import ConnectorError
    from vector_trading.connectors.registry import ENTRY_POINT_GROUP
    from vector_trading.extensions.ids import pip_key
    from vector_trading.services.plugin_packages import dist_name

    wanted = pip_key(dist_name(name))
    installed = {e.dist.name for e in metadata.entry_points(group=ENTRY_POINT_GROUP) if e.dist}
    plugin = next((found for found in sorted(installed) if pip_key(found) == wanted), None)
    if plugin is None:
        return
    try:
        accounts = connectors._service(env).accounts_of_plugin(plugin)
    except ConnectorError as error:
        env.notice(f"vth cannot tell which accounts use {plugin} ({error.code}): {error}")
        return
    if not accounts:
        return
    env.notice(
        f"removing {plugin} makes {len(accounts)} account(s) unavailable: {', '.join(accounts)}. "
        "Their stored credentials stay until 'vth connectors remove <account>'."
    )
    if yes:
        return
    if not connectors._can_prompt(env):
        raise ConfigError(f"pass --yes to remove {plugin} without a prompt")
    if not typer.confirm(f"Remove {plugin}, used by {', '.join(accounts)}?", err=True):
        from vector_trading.errors import CancelledError

        raise CancelledError("nothing was removed.")


def _change(data: dict[str, Any]) -> Result:
    def text() -> str:
        from vector_trading.services.plugin_manager import RESTART

        block = render.record(
            [
                ("action", data["action"]),
                ("name", data.get("display_name", data["name"])),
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
    plugins_source.add(plugins_app)
    plugins_catalog.add(plugins_app)
    plugins_desktop.add(plugins_app)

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
        name: NameOpt = None,
        url: Url = None,
        commit: Commit = None,
        path: Folder = None,
        folder: SubFolder = None,
        dry_run: DryRun = False,
        version: Version = None,
        allow_yanked: AllowYanked = False,
    ) -> Result:
        """Install a plugin of any kind (terminal only): by id from the catalog, from an https git
        URL (its highest release, --version or --commit) or from a local folder."""
        if name is not None:
            _typed_on_terminal("install", name)
        elif url is not None:
            _typed_on_terminal("install", url, f"--url={url}")
        elif path is not None:
            _typed_on_terminal("install", path, f"--path={path}")
        else:
            _typed_on_terminal("install", "install")
            raise ConfigError("give the name of a plugin, or --url or --path")
        if url is None and path is None:
            from vector_trading.services import plugin_install

            if commit is not None or folder is not None:
                raise ConfigError("--commit and --folder work only with --url")
            data = plugin_install.install(
                str(name), version, settings=env.settings, allow_yanked=allow_yanked,
                dry_run=dry_run, notice=env.notice, progress=env.progress,
            )  # fmt: skip
            return _change(data)
        from vector_trading.services import plugin_install

        data = plugin_install.install_from(
            name, url=url, path=path, version=version, commit=commit, folder=folder,
            allow_yanked=allow_yanked, dry_run=dry_run, settings=env.settings, notice=env.notice,
            progress=env.progress,
        )  # fmt: skip
        return _change(data)

    @cmd(
        plugins_app,
        "update",
        "vt.plugins.change.v1",
        group="plugins",
        gateway=False,
        stream=True,
    )
    def plugins_update(
        env: Env,
        name: Name,
        commit: Commit = None,
        version: Version = None,
        allow_yanked: AllowYanked = False,
    ) -> Result:
        """Update what is installed under a name from where it came from (terminal only): the
        catalog or an address, to its highest version or --version (which may be older: a rollback),
        or a local folder. A pinned one moves only with --version."""
        _typed_on_terminal("update", name)
        from vector_trading.services import plugin_install

        return _change(
            plugin_install.update(
                name,
                version,
                settings=env.settings,
                commit=commit,
                allow_yanked=allow_yanked,
                notice=env.notice,
                progress=env.progress,
            )
        )

    @cmd(plugins_app, "pin", "vt.plugins.change.v1", group="plugins", gateway=False)
    def plugins_pin(env: Env, name: Name, version: PinVersion = None) -> Result:
        """Pin what is installed under a name at its version (terminal only): update then moves
        it only to a version named with --version."""
        _typed_on_terminal("pin", name)
        from vector_trading.services import plugin_install

        return _change(
            plugin_install.pin(
                name, version, settings=env.settings, notice=env.notice, progress=env.progress
            )
        )

    @cmd(plugins_app, "unpin", "vt.plugins.change.v1", group="plugins", gateway=False)
    def plugins_unpin(env: Env, name: Name) -> Result:
        """Take the pin off what is installed under a name (terminal only); its version stays."""
        _typed_on_terminal("unpin", name)
        from vector_trading.services import plugin_install

        return _change(
            plugin_install.pin(
                name,
                None,
                settings=env.settings,
                unpin=True,
                notice=env.notice,
                progress=env.progress,
            )
        )

    @cmd(
        plugins_app,
        "remove",
        "vt.plugins.change.v1",
        group="plugins",
        gateway=False,
        stream=True,
    )
    def plugins_remove(env: Env, name: Name, yes: Yes = False) -> Result:
        """Remove what is installed under a name (terminal only): a package, a JS plugin, or a
        profile or dataset vth installed from the catalog; it reads no catalog. When accounts use
        a connector package, it names them and asks first."""
        _typed_on_terminal("remove", name)
        from vector_trading.services import plugin_install

        name = plugin_install.typed_name(name, "remove", env.notice)
        _confirm_accounts(env, name, yes)
        return _change(
            plugin_install.remove(
                name, settings=env.settings, notice=env.notice, progress=env.progress
            )
        )

    @cmd(plugins_app, "migrate", "vt.plugins.migrate.v1", group="plugins", gateway=False)
    def plugins_migrate(env: Env) -> Result:
        """Move this machine's plugin records and pins to the kind names (terminal only): the
        profile and dataset install records and pins.json. Sends nothing; a second run changes
        nothing."""
        _typed_on_terminal("migrate", "migrate")
        from vector_trading.services import plugin_install

        data = plugin_install.migrate(notice=env.notice)
        return Result("vt.plugins.migrate.v1", data, lambda: _migrate_text(data))

    @cmd(plugins_app, "js-list", "vt.plugins.js.list.v1", group="plugins")
    def plugins_js_list(env: Env) -> Result:
        """List the installed JS plugins: version, source and whether their files are intact."""
        from vector_trading.services import plugin_js

        data = plugin_js.js_list()
        return Result("vt.plugins.js.list.v1", data, lambda: _js_list_text(data))

    @cmd(
        plugins_app,
        "js-versions",
        "vt.plugins.js.versions.v1",
        group="plugins",
        gateway=False,
    )
    def plugins_js_versions(env: Env, name: JsName) -> Result:
        """List the versions of a JS plugin that the catalog holds, and which are installed
        (reads the catalog from its repository; terminal only)."""
        _typed_on_terminal("js-versions", name)
        from vector_trading.services.plugin_sources.views import js_versions

        data = js_versions(name, notice=env.notice)
        return Result("vt.plugins.js.versions.v1", data, lambda: _versions_text(data))

    @cmd(
        plugins_app,
        "js-outdated",
        "vt.plugins.js.outdated.v1",
        group="plugins",
        gateway=False,
    )
    def plugins_js_outdated(env: Env) -> Result:
        """Compare the installed JS plugins with the catalog: which have a newer version, which
        are yanked, and whether an update adds a permission or a host. Read-only."""
        from vector_trading.services.plugin_sources.views import js_outdated

        data = js_outdated()
        return Result("vt.plugins.js.outdated.v1", data, lambda: _outdated_text(data))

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
        version: JsVersionFlag = None,
    ) -> Result:
        """Install a JS plugin as <name>/<version> and make it the current version (terminal only):
        by id from the catalog (the latest version, or --version), or from an https git URL (its
        highest release, or --commit) or a local folder. No plugin code runs on this machine."""
        _typed_on_terminal("js-install", name)
        if url is None and path is None:
            if folder is not None or commit is not None:
                raise ConfigError("--folder and --commit work only with --url")
            from vector_trading.services.plugin_readme_store import reading
            from vector_trading.services.plugin_sources.install import js_install_from_catalog

            with reading(not dry_run):
                data = js_install_from_catalog(
                    name, version, dry_run=dry_run, notice=env.notice, progress=env.progress
                )
            return _js_result(data)
        if version is not None:
            raise ConfigError("--version works with an install by id: leave out --url and --path")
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
        from vector_trading.services import plugin_js_update, plugin_readme_store

        with plugin_readme_store.reading():
            data = plugin_js_update.js_update(
                name, to=to, accept_changes=accept_changes, notice=env.notice,
                progress=env.progress, emit=lambda doc: env.event("change", document=doc),
            )  # fmt: skip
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
