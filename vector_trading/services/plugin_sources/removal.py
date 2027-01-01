"""What the removal of a plugin takes away from this home, by name (CCR-41-35, CCR-41-36).

``stops_of_removal`` names what the plugin adds and what this home uses of it: the review of the
Plugins page shows it. ``uses_of_removal`` is the second part alone, in full, for the question of
``vth plugins remove``.

It is a file of its own because it reads the bots and their schedules: ``plugin_review_facts`` is in
the import graph of every connector, and those are not (Spec 34, behaviour 27).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from vector_trading.errors import ConfigError, StoreError
from vector_trading.extensions import ids
from vector_trading.services import plugin_review_facts as facts
from vector_trading.services.settings import Settings

__all__ = ["MAX_STOPS", "stops_of_removal", "uses_of_removal"]

#: What a package adds, by its entry point group: the ``kind`` of ``stops_of_removal``.
_STOPS = {
    "vector_trading.connectors": "connector",
    "vector_trading.sources": "source",
    "vector_trading.execution": "execution",
    "vector_trading.harnesses": "harness",
}
#: The most items a review of a removal names, and the longest name it shows.
MAX_STOPS = 50
#: The ``kind`` of an item that says what could not be checked, and the most of them in a review.
UNREAD = "unread"
_MAX_UNREAD = 10
_NAME_CHARS = 200

#: The kind of ``plugin_needs.uses`` of what each entry point group adds.
_SERVES = {
    "vector_trading.connectors": "connector",
    "vector_trading.sources": "dataset",
    "vector_trading.execution": "execution",
    "vector_trading.harnesses": "harness",
}


def stops_of_removal(settings: Settings, kind: str, plugin_id: str) -> list[dict[str, str]]:
    """What stops working when the installed ``plugin_id`` is removed: ``[{"kind", "name"}]``,
    sorted by kind, then name, at most ``MAX_STOPS``. For the review of the page and for a command:
    plain data in and out.

    ``kind`` is the kind of the change: ``js`` or ``page`` (its ``tab``, by the title of the
    installed manifest), ``python``, ``connector``, ``source``, ``execution`` or ``harness`` (each
    entry point of the package ``<owner>.<slug>``, which is **not** imported), ``profile`` (its
    ``market``), ``dataset`` (its ``dataset``) or ``execution-profile``, which adds nothing that
    runs: only the accounts and strategies that follow it are named. ``settings`` are those of the
    call, as for ``remove``. The items of ``uses_of_removal`` follow the same order; an ``unread``
    one is never left out for the limit. A removal goes on when something cannot be read, because it
    is the way out."""
    unread: list[str] = []
    try:
        added = _stops(kind, plugin_id)
    except (ConfigError, OSError, ValueError):
        added, unread = [], ["what this plugin adds"]
    uses = uses_of_removal(settings, kind, plugin_id)
    unread += [item["name"] for item in uses if item["kind"] == UNREAD]
    if len(unread) > _MAX_UNREAD:
        more = len(unread) - _MAX_UNREAD + 1
        unread = [*unread[: _MAX_UNREAD - 1], f"{more} more"]
    named = _items(added) + [item for item in uses if item["kind"] != UNREAD]
    named.sort(key=_order)
    return sorted(
        named[: MAX_STOPS - len(unread)] + _items((UNREAD, w) for w in unread), key=_order
    )


def _order(item: Mapping[str, str]) -> tuple[str, str]:
    return item["kind"], item["name"]


def _items(found: Iterable[tuple[str, Any]]) -> list[dict[str, str]]:
    """``found`` as items, each one once, sorted, with no control character in a name."""
    from vector_trading.services.plugin_sources import _clean

    named = {(what, _clean(str(name), _NAME_CHARS)) for what, name in found if name}
    return [{"kind": what, "name": name} for what, name in sorted(named) if name]


def uses_of_removal(settings: Settings, kind: str, plugin_id: str) -> list[dict[str, str]]:
    """What of this home uses the installed ``plugin_id``: items as ``stops_of_removal`` gives them,
    all of them. ``kind`` is an ``account``, ``agent``, ``alpha``, ``bot``, ``chat``, ``default``,
    ``download``, ``follow``, ``profile``, ``schedule`` or ``strategy`` (``plugin_needs.uses``), or
    ``unread``: a store or a file that could not be checked. A plugin that is not installed is used
    by nothing, and a package is not imported: what it serves is read from its entry points, from
    the list of the core and from the names vth kept when an account was added."""
    from vector_trading.services import plugin_needs

    unread: list[str] = []
    try:
        if kind == "execution-profile":
            return _items(_following(settings, plugin_id))
        served = _served(settings, kind, plugin_id, unread)
    except (ConfigError, StoreError, OSError, ValueError):
        return [{"kind": UNREAD, "name": "what uses this plugin"}]
    found, unchecked = plugin_needs.uses(settings, served)
    return _items([*found, *((UNREAD, what) for what in (*unread, *unchecked))])


def _following(settings: Settings, plugin_id: str) -> list[tuple[str, str]]:
    """The accounts and strategies whose next order is refused without the execution profile."""
    from vector_trading.services.execution.profiles import store
    from vector_trading.services.strategies import db as strategy_db

    owner, name, _version = store.split(plugin_id)
    uses = store.uses(settings, str(owner), name)
    found: list[tuple[str, str]] = [(use.kind, f"{use.name} (uses {use.version})") for use in uses]
    for row in strategy_db.chosen_profiles(settings, strategy_db.now()):
        told = row["execution_profile"]
        if told["id"] == f"{owner}/{name}":
            named = f"{row['strategy']}@{row['version']} on {row['account']}"
            found.append(("strategy", f"{named} (uses {told['version']})"))
    return found


def _served(
    settings: Settings, kind: str, plugin_id: str, unread: list[str]
) -> dict[str, set[str]]:
    """The ids that only ``plugin_id`` serves here, by the kinds of ``plugin_needs.uses``. What the
    core serves itself goes on after the removal, so it is left out."""
    from vector_trading.services import plugin_datasets, plugin_profiles
    from vector_trading.services.chat import harness_registry

    if kind == "profile":
        market = (plugin_profiles.record_of(plugin_id) or {}).get("market_id")
        return {"profile": {market} - _core("profile")} if market else {}
    if kind == "dataset":
        made = (plugin_datasets.record_of(plugin_id) or {}).get("dataset_id")
        return {"data": {made}} if made else {}
    dist = (
        facts._installed(facts.distribution_of(plugin_id))
        if kind in facts.PACKAGE_KINDS | {"python"}
        else None
    )
    if dist is None:
        return {}
    served: dict[str, set[str]] = {}
    for entry in dist.entry_points:
        if entry.group in _SERVES:
            served.setdefault(_SERVES[entry.group], set()).add(entry.name)
    for what, names in served.items():
        if what == "harness":  # a name of the list is served by its own package only
            names -= set(harness_registry.listed_names())
        names |= _listed_ids(what, str(dist.name))
        names -= _core(what)
    if "connector" in served:
        from vector_trading.services import plugin_needs

        try:
            kept = plugin_needs.kept_connectors(settings)
        except (OSError, ValueError):
            unread.append("the accounts")
        else:
            own = ids.pip_key(str(dist.name))
            for connector_id, package in kept.items():
                if ids.pip_key(package) == own:
                    served["connector"].add(connector_id)
                else:
                    served["connector"].discard(connector_id)
    return served


def _listed_ids(what: str, distribution: str) -> set[str]:
    """The ids that the list of the core says the package ``distribution`` serves."""
    from vector_trading.services.plugin_starter import rows

    own = ids.pip_key(distribution)
    return {
        item_id
        for row in rows()
        if row.kind == what
        and ids.pip_key(facts.distribution_of(row.plugin.replace("/", "."))) == own
        for item_id in row.provides
    }


def _core(what: str) -> set[str]:
    """The ids of the kind that the core serves without any plugin."""
    if what == "profile":
        from vector_trading.services import profiles

        return {pid for pid, file in profiles.profile_files(None).items() if file.builtin}
    if what == "dataset":
        from vector_trading.services.sources import CORE_SOURCES

        return set(CORE_SOURCES)
    if what == "execution":
        from vector_trading.services.execution.algos import BUILTIN_ALGOS

        return set(BUILTIN_ALGOS)
    return set()


def _stops(kind: str, plugin_id: str) -> list[tuple[str, Any]]:
    if kind in facts.PACKAGE_KINDS or kind == "python":
        dist = facts._installed(facts.distribution_of(plugin_id))
        entries = () if dist is None else dist.entry_points
        return [(_STOPS[e.group], e.name) for e in entries if e.group in _STOPS]
    if kind in ("js", "page"):
        from vector_trading.services import plugin_change_rules as pages

        layout = pages.installed(plugin_id)
        manifest = layout and pages.manifest_at(plugin_id, str(layout.current))
        return [("tab", (manifest or {}).get("title"))]
    from vector_trading.services import plugin_datasets, plugin_profiles

    if kind == "profile":
        return [("market", (plugin_profiles.record_of(plugin_id) or {}).get("market_id"))]
    if kind == "dataset":
        return [("dataset", (plugin_datasets.record_of(plugin_id) or {}).get("dataset_id"))]
    return []
