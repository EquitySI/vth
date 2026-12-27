"""``vth plugins install --starter [group]`` and ``--missing``, the plugins ``vth examples setup``
offers (Spec 37 section 16), and the question of ``vth plugins remove``.

A set is shown with the version, the hosts and what each plugin sends; one question is asked, then
the plugins are installed one after the other through the install of one plugin. A caller has
checked before that a person typed the command on their own terminal
(``plugins._typed_on_terminal``); nothing here installs without the answer or ``--yes``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import typer

from vector_trading.cli import render, runner
from vector_trading.cli.commands.plugins_text import _set_items_text, _set_text
from vector_trading.cli.runner import EXIT_USER, Env, Result
from vector_trading.errors import CancelledError, ConfigError
from vector_trading.services import plugin_starter

__all__ = ["SCHEMA", "alone", "confirm_accounts", "for_accounts", "offer", "run"]

SCHEMA = "vt.plugins.install.set.v1"


def alone(starter: bool, missing: bool, others: Mapping[str, object]) -> None:
    """Refuse the two options together, and either of them with an option of one plugin."""
    if starter and missing:
        raise ConfigError("give --starter or --missing, not both")
    given = [name for name, value in others.items() if value]
    if given:
        chosen = "--starter" if starter else "--missing"
        raise ConfigError(f"{chosen} chooses the plugins itself: leave out {', '.join(given)}")


def offer(
    env: Env, items: Sequence[dict[str, Any]], found: Sequence[plugin_starter.Reviewed], yes: bool
) -> bool:
    """Show ``items``, ask once unless ``yes``, and install the ones that are ready, in order. Each
    item gets its own result. ``False`` when the answer was no: nothing was installed."""
    from vector_trading.cli.commands import connectors

    ready = [(item, one) for item, one in zip(items, found, strict=True) if one.status == "ready"]
    if not ready:
        return True
    for line in _set_items_text(items).splitlines():
        env.notice(line)
    if not yes:
        if not connectors._can_prompt(env):
            raise ConfigError("pass --yes to install these plugins without a question")
        many = "this plugin" if len(ready) == 1 else f"these {len(ready)} plugins"
        if not typer.confirm(f"Install {many}?", err=True):
            return False
    for item, one in ready:
        env.notice(f"{one.row.plugin} {one.version}: installing")
        done = plugin_starter.install(
            one, settings=env.settings, notice=env.notice, progress=env.progress
        )
        ended = done["status"] in ("changed", "unchanged")
        item["status"] = done["status"] if ended else "failed"
        item["error"] = None if ended else done.get("error") or "it was not installed"
        item["restart_required"] = bool(done.get("restart_required"))
        if not ended:
            env.notice(f"{one.row.plugin}: failed: {item['error']}")
    return True


def run(env: Env, group: str | None, *, missing: bool, dry_run: bool, yes: bool) -> Result:
    """The command: a starter ``group`` (``None``: all four), or what this home misses."""
    unknown: list[dict[str, Any]] = []
    unread: tuple[str, ...] = ()
    used: dict[str, list[str]] = {}
    if missing:
        from vector_trading.services import plugin_needs

        home = plugin_needs.needs(env.settings)
        wanted, unread = home.rows, home.unread
        for need in home.needs:
            if need.plugin is None:
                unknown.append({"kind": need.kind, "id": need.id, "used_by": list(need.places)})
            else:
                places = used.setdefault(need.plugin, [])
                places += [place for place in need.places if place not in places]
    else:
        wanted = plugin_starter.in_group(group)
    found = plugin_starter.review(wanted, settings=env.settings, progress=env.progress)
    items = [one.document(used.get(one.row.plugin, ())) for one in found]
    if not dry_run and not offer(env, items, found, yes):
        raise CancelledError("nothing was installed.")
    data = {
        "set": "missing" if missing else "starter",
        "group": group,
        "dry_run": dry_run,
        "items": items,
        "unknown": unknown,
        "unread": list(unread),
        "restart_required": any(item["restart_required"] for item in items),
    }
    failed = any(item["status"] == "failed" for item in items)
    return Result(
        SCHEMA, data, lambda: render.join(_set_text(data)), exit_code=EXIT_USER if failed else 0
    )


def for_accounts(env: Env, yes: bool) -> None:
    """Before ``vth examples setup``: name the plugins its accounts need and this machine lacks, ask
    once and install them. Only a person on their own terminal is asked, and ``yes`` counts only
    there; for any other caller, after a no, and after a failure the setup goes on, and the step of
    the account says why it was left out."""
    import importlib

    from vector_trading.cli.commands import connectors
    from vector_trading.errors import DataError
    from vector_trading.services import examples_manifest
    from vector_trading.services.plugin_manager import RESTART

    venues = [row["venue"] for row in examples_manifest.load()["accounts"]]
    gone = [venue for venue in venues if examples_manifest.missing_plugin(venue) is not None]
    wanted = {row.plugin: row for v in gone if (row := plugin_starter.serving("connector", v))}
    if not wanted or not runner._typed_local(("setup",)):
        return
    if not yes and not connectors._can_prompt(env):
        return
    env.notice("The accounts of the example need these plugins:")
    try:
        rows = tuple(wanted.values())
        found = plugin_starter.review(rows, settings=env.settings, progress=env.progress)
        items = [one.document() for one in found]
        if not offer(env, items, found, yes):
            env.notice("nothing was installed; the setup goes on without these accounts.")
            return
    except (ConfigError, DataError) as error:
        env.notice(f"the plugins were not installed: {error}")
        return
    if any(item["restart_required"] for item in items):
        importlib.invalidate_caches()
        env.notice(RESTART)


def confirm_accounts(env: Env, name: str, yes: bool) -> None:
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
        raise CancelledError("nothing was removed.")
