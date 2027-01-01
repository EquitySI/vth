"""``vth plugins install --starter [group]`` and ``--missing``, the plugins ``vth examples setup``
offers (Spec 37 section 16).

A set is shown with the version, the hosts and what each plugin sends; one question is asked, then
the plugins are installed one after the other through the install of one plugin. A caller has
checked before that a person typed the command on their own terminal
(``plugins._typed_on_terminal``); nothing here installs without the answer or ``--yes``.
"""

from __future__ import annotations

import functools
from collections.abc import Mapping, Sequence
from typing import Any

import typer

from vector_trading.cli import render, runner
from vector_trading.cli.commands import plugins_cancel
from vector_trading.cli.commands.plugins_text import _set_items_text, _set_text
from vector_trading.cli.runner import EXIT_USER, Env, Result
from vector_trading.errors import CancelledError, ConfigError, DataError
from vector_trading.services import plugin_starter

__all__ = ["SCHEMA", "alone", "for_examples", "offer", "run"]

SCHEMA = "vt.plugins.install.set.v1"


def alone(starter: bool, missing: bool, others: Mapping[str, object]) -> None:
    """Refuse the two options together, and either of them with an option of one plugin."""
    if starter and missing:
        raise ConfigError("give --starter or --missing, not both")
    given = [name for name, value in others.items() if value]
    if given:
        chosen = "--starter" if starter else "--missing"
        raise ConfigError(f"{chosen} chooses the plugins itself: leave out {', '.join(given)}")


def _review(env: Env, wanted: Sequence[plugin_starter.Row]) -> list[plugin_starter.Reviewed]:
    """``plugin_starter.review`` of each plugin, at most six at a time, in the order of ``wanted``.
    The first asks for the catalog and the others wait for it: every read is one that the review of
    all of them made before, from the same source, and nothing new is asked for."""
    from vector_trading.services.plugin_sources import side_by_side

    def read(row: plugin_starter.Row) -> plugin_starter.Reviewed:
        return plugin_starter.review(
            (row,), settings=env.settings, progress=lambda *_a, **_k: None
        )[0]

    def done(ended: int) -> None:
        env.progress("resolve", 100.0 * ended / len(wanted), f"read {ended} of {len(wanted)}")

    cancel = env.cancel
    try:
        return side_by_side.in_order(wanted, read, done=done, cancelled=lambda: cancel.cancelled)
    except (CancelledError, ConfigError, DataError):
        if cancel.cancelled:  # a git that died of the Ctrl-C is not a failed read
            raise CancelledError(plugins_cancel.CANCELLED) from None
        raise


def offer(
    env: Env, items: Sequence[dict[str, Any]], found: Sequence[plugin_starter.Reviewed], yes: bool
) -> bool:
    """Show ``items``, ask once unless ``yes``, and install the ones that are ready, in order. Each
    item gets its own result. ``False`` when the answer was no: nothing was installed. A Ctrl-C
    ends the set: what was installed before it is named."""
    from vector_trading.cli.commands import connectors

    ready = [(item, one) for item, one in zip(items, found, strict=True) if one.status == "ready"]
    if not ready:
        return True
    for line in _set_items_text(items).splitlines():
        env.notice(line)
    _programs(env, found)
    if not yes:
        if not connectors._can_prompt(env):
            raise ConfigError("pass --yes to install these plugins without a question")
        many = "this plugin" if len(ready) == 1 else f"these {len(ready)} plugins"
        with plugins_cancel.asking(env):
            agreed = typer.confirm(f"Install {many}?", err=True)
        if not agreed:
            return False
    here: list[str] = []
    for item, one in ready:
        env.notice(f"{one.row.plugin} {one.version}: installing")
        try:
            done = plugins_cancel.change(env, functools.partial(_install, env, one))
        except CancelledError as stopped:
            if not here:
                raise
            begun = f" {plugins_cancel.BEGUN}" if str(stopped) == plugins_cancel.BEGUN else ""
            raise CancelledError(
                f"Cancelled. Installed before that: {', '.join(here)}.{begun}"
            ) from None
        ended = done["status"] in ("changed", "unchanged")
        item["status"] = done["status"] if ended else "failed"
        item["error"] = None if ended else done.get("error") or "it was not installed"
        item["restart_required"] = bool(done.get("restart_required"))
        if ended:
            here.append(one.row.plugin)
        else:
            env.notice(f"{one.row.plugin}: failed: {item['error']}")
    return True


def _programs(env: Env, found: Sequence[plugin_starter.Reviewed]) -> None:
    """Say what each chat harness starts and reads on this computer."""
    for one in found:
        for sentence in one.does if one.status == "ready" else ():
            env.notice(f"{one.row.plugin} {sentence}")


def _install(
    env: Env, one: plugin_starter.Reviewed, progress: plugins_cancel.Progress
) -> dict[str, Any]:
    return plugin_starter.install(one, settings=env.settings, notice=env.notice, progress=progress)


def run(env: Env, group: str | None, *, missing: bool, dry_run: bool, yes: bool) -> Result:
    """The command: a starter ``group`` (``None``: all five), or what this home misses."""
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
    found = _review(env, wanted)
    items = [one.document(used.get(one.row.plugin, ())) for one in found]
    if dry_run:
        _programs(env, found)
    elif not offer(env, items, found, yes):
        raise CancelledError(plugins_cancel.CANCELLED)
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


def _for_accounts() -> list[plugin_starter.Row]:
    """The plugins that the accounts of the example need and this machine lacks."""
    from vector_trading.services import examples_manifest

    venues = [row["venue"] for row in examples_manifest.load()["accounts"]]
    gone = [venue for venue in venues if examples_manifest.missing_plugin(venue) is not None]
    return [row for venue in gone if (row := plugin_starter.serving("connector", venue))]


def _for_chat() -> list[plugin_starter.Row]:
    """The plugins of the group ``chat`` for this computer, without those that are installed."""
    from vector_trading.services.chat import harness_registry

    here = harness_registry.installed_names()
    offered = plugin_starter.in_group(plugin_starter.CHAT)
    return [row for row in offered if not any(name in here for name in row.provides)]


def for_examples(env: Env, yes: bool) -> None:
    """Before ``vth examples setup``: name the plugins that its accounts need and the chat harnesses
    of this computer, as far as they are not installed, ask once and install them. Only a person on
    their own terminal is asked, and ``yes`` counts only there; for any other caller, after a no,
    and after a failure the setup goes on, and the step of the account says why it was left out."""
    import importlib

    from vector_trading.cli.commands import connectors
    from vector_trading.services.plugin_manager import RESTART

    accounts, chat = _for_accounts(), _for_chat()
    rows = tuple({row.plugin: row for row in (*accounts, *chat)}.values())
    if not rows or not runner._typed_local(("setup",)):
        return
    if not yes and not connectors._can_prompt(env):
        return
    needs = [text for text, there in (("accounts", accounts), ("chat", chat)) if there]
    env.notice(f"The {' and the '.join(needs)} of the example need these plugins:")
    try:
        found = _review(env, rows)
        items = [one.document() for one in found]
        if not offer(env, items, found, yes):
            left = " and ".join(f"these {text}" if text != "chat" else "a chat" for text in needs)
            env.notice(f"nothing was installed; the setup goes on without {left}.")
            return
    except (ConfigError, DataError) as error:
        env.notice(f"the plugins were not installed: {error}")
        return
    if any(item["restart_required"] for item in items):
        importlib.invalidate_caches()
        env.notice(RESTART)
