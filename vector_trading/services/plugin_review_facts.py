"""The facts of a Python package that the change review and the catalog show (CCR-41-14).

``review_facts`` gives the three fields the review of ``prepare`` gains: ``distribution`` (the pip
name), ``imports_as`` (the module the package loads as) and ``contract_revision`` (of its
``[tool.vth]`` manifest); all three are null for a JS plugin, a profile and a dataset.
``accounts_of_removal`` names the connector accounts a removal makes unavailable (CCR-41-28).
``stops_of_removal`` names what stops working when a plugin is removed (CCR-41-35), what this home
uses of it included (CCR-41-36): the review of the page shows it. ``uses_of_removal`` is that second
part alone, in full, for the question of ``vth plugins remove``.
``restart_pending`` says whether a package changed on disk after the process that answers started,
so that process loads the change only after a restart (Spec 37: a package loads at start).

Everything here reads this machine only: the ids, the installed distributions and the modules this
process has loaded. Nothing reads a source or the network.
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Iterable, Mapping
from importlib import metadata
from pathlib import Path
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.extensions import ids
from vector_trading.services.settings import Settings

__all__ = [
    "MAX_STOPS",
    "PACKAGE_KINDS",
    "accounts_of_removal",
    "distribution_of",
    "imports_as",
    "process_started",
    "restart_pending",
    "review_facts",
    "stops_of_removal",
    "uses_of_removal",
]

#: The catalog kinds that are Python packages.
PACKAGE_KINDS = frozenset({"source", "execution", "connector"})

#: What a package adds, by its entry point group: the ``kind`` of ``stops_of_removal``.
_STOPS = {
    "vector_trading.connectors": "connector",
    "vector_trading.sources": "source",
    "vector_trading.execution": "execution",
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
}

#: The two legacy packages whose module is not their distribution name with ``_`` for ``-``.
_LEGACY_MODULES = {
    "vector-trading-connectors": "vector_trading_connectors",
    "vector-trading-exec": "vector_trading_exec",
}

_started: float | None = None


def distribution_of(plugin_id: str) -> str:
    """The pip distribution name of the package ``plugin_id`` (``<owner>.<slug>`` or a legacy
    distribution name): a legacy package keeps its old name, any other package's name is its id."""
    legacy = ids.legacy_package(plugin_id)
    if legacy is not None:
        return legacy.name
    owner, _, slug = plugin_id.partition(".")
    found = next((p for p in ids.LEGACY.values() if (p.owner, p.slug) == (owner, slug)), None)
    return found.name if found is not None else plugin_id


def imports_as(distribution: str) -> str | None:
    """The module ``distribution`` imports as: ``vth.community_<owner_>.<slug_>`` for a namespaced
    package, the legacy module for a legacy one; ``None`` when the name is neither."""
    legacy = ids.legacy_package(distribution)
    if legacy is not None:
        return _LEGACY_MODULES.get(legacy.name, legacy.name.replace("-", "_"))
    try:
        owner, slug = ids.parse_python_id(distribution, maintainer=True)
    except ConfigError:
        return None
    return ids.import_path(owner, slug)


def review_facts(kind: str, plugin_id: str, manifest: Mapping[str, Any] | None) -> dict[str, Any]:
    """``{distribution, imports_as, contract_revision}`` of the review of ``plugin_id`` of the
    catalog ``kind``; null for every kind that is not a package. ``contract_revision`` is the
    manifest's, null for a remove (it has no manifest)."""
    if kind not in PACKAGE_KINDS:
        return {"distribution": None, "imports_as": None, "contract_revision": None}
    distribution = distribution_of(plugin_id)
    revision = None if manifest is None else manifest.get("contract_revision")
    return {
        "distribution": distribution,
        "imports_as": imports_as(distribution),
        "contract_revision": revision if isinstance(revision, int) else None,
    }


def accounts_of_removal(home: Path, plugin_id: str) -> dict[str, Any]:
    """``{accounts, accounts_error}`` of the review of a removal of the package ``plugin_id``:
    the ``<connector>:<account>`` keys it makes unavailable, as ``vth plugins remove`` names them.
    ``accounts_error`` says why they are not known: a connector package that does not load cannot
    say which accounts it serves. The removal goes on then, because it is the way out."""
    from vector_trading.connectors.errors import ConnectorError
    from vector_trading.connectors.registry import ENTRY_POINT_GROUP
    from vector_trading.connectors.service import ConnectorService
    from vector_trading.services.plugin_sources import _clean

    wanted = ids.pip_key(distribution_of(plugin_id))
    shipped = {e.dist.name for e in metadata.entry_points(group=ENTRY_POINT_GROUP) if e.dist}
    plugin = next((name for name in sorted(shipped) if ids.pip_key(name) == wanted), None)
    if plugin is None:
        return {"accounts": [], "accounts_error": None}
    try:
        found = ConnectorService(home).accounts_of_plugin(plugin)
    except ConnectorError as error:
        return {"accounts": [], "accounts_error": _clean(str(error), 300)}
    return {"accounts": found, "accounts_error": None}


def stops_of_removal(settings: Settings, kind: str, plugin_id: str) -> list[dict[str, str]]:
    """What stops working when the installed ``plugin_id`` is removed: ``[{"kind", "name"}]``,
    sorted by kind, then name, at most ``MAX_STOPS``. For the review of the page and for a command:
    plain data in and out.

    ``kind`` is the kind of the change: ``js`` or ``page`` (its ``tab``, by the title of the
    installed manifest), ``python``, ``connector``, ``source`` or ``execution`` (each entry point of
    the package ``<owner>.<slug>``, which is **not** imported), ``profile`` (its ``market``) or
    ``dataset`` (its ``dataset``). ``settings`` are those of the call, as for ``remove``. The items
    of ``uses_of_removal`` follow the same order; an ``unread`` one is never left out for the limit.
    A removal goes on when something cannot be read, because it is the way out."""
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
    all of them. ``kind`` is an ``account``, ``alpha``, ``bot``, ``download``, ``follow``,
    ``profile``, ``schedule`` or ``strategy`` (``plugin_needs.uses``), or ``unread``: a store or a
    file that could not be checked. A plugin that is not installed is used by nothing, and a
    package is not imported: what it serves is read from its entry points, from the list of the core
    and from the names vth kept when an account was added."""
    from vector_trading.services import plugin_needs

    unread: list[str] = []
    try:
        served = _served(settings, kind, plugin_id, unread)
    except (ConfigError, OSError, ValueError):
        return [{"kind": UNREAD, "name": "what uses this plugin"}]
    found, unchecked = plugin_needs.uses(settings, served)
    return _items([*found, *((UNREAD, what) for what in (*unread, *unchecked))])


def _served(
    settings: Settings, kind: str, plugin_id: str, unread: list[str]
) -> dict[str, set[str]]:
    """The ids that only ``plugin_id`` serves here, by the kinds of ``plugin_needs.uses``. What the
    core serves itself goes on after the removal, so it is left out."""
    from vector_trading.services import plugin_datasets, plugin_profiles

    if kind == "profile":
        market = (plugin_profiles.record_of(plugin_id) or {}).get("market_id")
        return {"profile": {market} - _core("profile")} if market else {}
    if kind == "dataset":
        made = (plugin_datasets.record_of(plugin_id) or {}).get("dataset_id")
        return {"data": {made}} if made else {}
    dist = _installed(distribution_of(plugin_id)) if kind in PACKAGE_KINDS | {"python"} else None
    if dist is None:
        return {}
    served: dict[str, set[str]] = {}
    for entry in dist.entry_points:
        if entry.group in _SERVES:
            served.setdefault(_SERVES[entry.group], set()).add(entry.name)
    for what, names in served.items():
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
        if row.kind == what and ids.pip_key(distribution_of(row.plugin.replace("/", "."))) == own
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
    if kind in PACKAGE_KINDS or kind == "python":
        dist = _installed(distribution_of(plugin_id))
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


def process_started() -> float:
    """When this process started, in epoch seconds (read once)."""
    global _started
    if _started is None:
        import psutil  # type: ignore[import-untyped, unused-ignore]

        _started = float(psutil.Process().create_time())
    return _started


def _changed_at(dist: metadata.Distribution) -> float | None:
    """The time the ``METADATA`` file of ``dist`` was last written: when pip installed it."""
    for path in dist.files or ():
        if path.name == "METADATA" and path.parent.name.endswith(".dist-info"):
            try:
                return Path(str(dist.locate_file(path))).stat().st_mtime
            except OSError:
                return None
    return None


def _installed(name: str) -> metadata.Distribution | None:
    try:
        return metadata.distribution(name)
    except metadata.PackageNotFoundError:
        return None


def restart_pending(
    distribution: str | None,
    *,
    started: Callable[[], float] = process_started,
    find: Callable[[str], metadata.Distribution | None] = _installed,
    modules: Mapping[str, Any] | None = None,
) -> bool:
    """The package ``distribution`` changed after this process started: it was installed or
    updated since (its ``METADATA`` is newer than the start), or it was removed while its module
    is still loaded. False for ``None`` and for a package this process loaded as it is."""
    if distribution is None:
        return False
    dist = find(distribution)
    if dist is None:
        module = imports_as(distribution) or distribution.replace("-", "_")
        return module in (sys.modules if modules is None else modules)
    changed = _changed_at(dist)
    return changed is not None and changed > started()
