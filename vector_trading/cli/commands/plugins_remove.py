"""``vth plugins remove``: name what uses the plugin, ask once, then remove it (Spec 37 section 6).

What uses it comes from ``plugin_sources.removal.uses_of_removal``, which the review of the Plugins
page shows too. The package that is removed is not imported for it, and nothing is deleted before
the answer.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import typer

from vector_trading.cli.commands import plugins_cancel
from vector_trading.cli.runner import Env
from vector_trading.errors import CancelledError, ConfigError

__all__ = ["remove"]

#: How the list calls each kind of use, in the order in which it is shown.
_LINES: Mapping[str, str] = {
    "account": "accounts",
    "profile": "market profiles that extend it",
    "download": "datasets downloaded from it",
    "follow": "followed datasets",
    "alpha": "alphas",
    "strategy": "saved strategies",
    "agent": "agents",
    "bot": "commands of agents",
    "schedule": "schedules",
    "chat": "chats",
    "default": "the chat default",
    "unread": "could not be checked",
}


def remove(env: Env, text: str, yes: bool) -> dict[str, Any]:
    """Remove what ``text`` names after the question; the ``vt.plugins.change.v1`` document."""
    from vector_trading.services import plugin_install
    from vector_trading.services.plugin_sources import lookup

    plugin = lookup.typed(text, "remove", notice=env.notice)
    if plugin is None:
        absent = _not_installed(text)
        if absent is not None:
            env.notice(f"{absent['name']} is not installed: nothing was changed")
            return absent
        name = text
    else:
        name = plugin.package or plugin.id
        _confirm(env, *plugin_install._kind_and_key(plugin), yes)

    def work(progress: plugins_cancel.Progress) -> dict[str, Any]:
        return plugin_install.remove(
            name, settings=env.settings, notice=env.notice, progress=progress
        )

    return plugins_cancel.change(env, work)


def _not_installed(text: str) -> dict[str, Any] | None:
    """The answer for a plugin id that nothing here has: ``unchanged``. ``None`` for a text that is
    no plugin id, and for a package of the old catalog, whose own answer says the same."""
    from vector_trading.extensions import ids, names
    from vector_trading.services import plugin_manager, plugin_packages

    if plugin_manager._installed_or_none(plugin_packages.dist_name(text)) is not None:
        return None
    parts = names.split(text)
    if parts is None:
        return None
    name = "/".join(parts)
    try:
        ids.parse_js_id(name, maintainer=True)
    except ConfigError:
        try:
            ids.parse_python_id(name, maintainer=True)
        except ConfigError:
            return None
    return {
        "action": "remove", "name": name, "before": None, "after": None, "status": "unchanged",
        "error": None, "restart_required": False, "manifest": None,
    }  # fmt: skip


def _confirm(env: Env, kind: str, key: str, yes: bool) -> None:
    """Name what uses the plugin, then ask. A plugin that nothing uses is not asked about."""
    from vector_trading.cli.commands import connectors
    from vector_trading.services.plugin_sources.removal import uses_of_removal

    found = uses_of_removal(env.settings, kind, key)
    if not found:
        return
    for line in _list(kind, key, found):
        # The list is part of the question, so ``--quiet`` does not take it away.
        if env.call.quiet and env.call.mode != "ndjson" and env.call.emit is None:
            typer.echo(line, err=True)
        else:
            env.notice(line)
    if yes:
        return
    if not connectors._can_prompt(env):
        raise ConfigError(f"pass --yes to remove {key} without a prompt")
    with plugins_cancel.asking(env):
        agreed = typer.confirm(f"Remove {key}?", err=True)
    if not agreed:
        raise CancelledError(plugins_cancel.CANCELLED)


def _list(kind: str, key: str, found: Sequence[Mapping[str, str]]) -> list[str]:
    """``found`` for a person, one line for each kind of use."""
    named = {use: [item["name"] for item in found if item["kind"] == use] for use in _LINES}
    used = any(names for use, names in named.items() if use != "unread")
    orders = kind == "execution-profile"  # what it stops is the next order, not a connection
    effect = "and their next order is refused" if orders else "and stop working"
    head = f"These use {key} {effect} without it:" if used else f"Before {key} is removed:"
    lines = [f"  {_LINES[use]}: {', '.join(names)}" for use, names in named.items() if names]
    if named["account"] and not orders:
        lines.append(
            "  The stored credentials of the accounts stay until 'vth connectors remove <account>'."
        )
    return [head, *lines]
