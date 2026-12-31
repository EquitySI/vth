"""What a catalog says next to what is installed: ``js-versions`` (``vt.plugins.js.versions.v1``),
``js-outdated`` (``vt.plugins.js.outdated.v1``) and the listing of ``GET /api/v1/plugins/catalog``
(``vt.plugins.catalog.v1``), Spec 41 sections 9.6, 9.7 and 16.1.

Each reads the catalog of the shipped sources through ``lookup`` (so, at most one network call per
source per minute and none for a copy younger than ten minutes) and the store through the JS host's
reader. Nothing here installs, and nothing reads a source except the catalog and, for an update that
is available, its one manifest.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any

from vector_trading.errors import ConfigError, DataError
from vector_trading.extensions import ids, names
from vector_trading.extensions.catalog import CatalogEntry, version_key
from vector_trading.extensions.contracts import PLUGIN_KINDS, V1_KIND_OF, plugin_kind
from vector_trading.extensions.manifest import parse_js_manifest
from vector_trading.services.plugin_js_store import _host, _pm, _root, _shown
from vector_trading.services.plugin_review_facts import PACKAGE_KINDS, restart_pending
from vector_trading.services.plugin_sources import files, registry
from vector_trading.services.plugin_sources.base import (
    CatalogUnavailable,
    FileMissing,
    PluginSource,
    SourceCatalog,
)
from vector_trading.services.plugin_sources.lookup import find_item

__all__ = ["catalog_listing", "js_outdated", "js_versions"]

_MANIFEST_LIMIT = 100_000


def _stamp(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _newer(latest: str, current: str | None) -> bool:
    """Whether ``latest`` is above ``current``; false when either is not a version."""
    host = _host()
    if current is None or not (host.valid_version(latest) and host.valid_version(current)):
        return False
    return version_key(latest) > version_key(current)


def _state(plugin_id: str) -> tuple[bool, str | None, bool, tuple[str, ...]]:
    """``(installed, current, pinned, installed versions)`` of a JS plugin in the store."""
    host = _host()
    base = host.plugin_folder(_root(), plugin_id)
    found = host.layout(base)
    have = tuple(row["version"] for row in found.versions)
    return found.directory is not None, found.current, found.pinned, have


def js_versions(
    plugin: str,
    *,
    sources: Sequence[PluginSource] | None = None,
    notice: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """``vt.plugins.js.versions.v1``: the versions the catalog lists for ``plugin`` (what a person
    typed, read by the name rule), newest first, each with whether it is installed and whether it is
    the current one."""
    found = find_item(plugin, sources, command="js-versions", notice=notice)
    entry = found.listing.entry
    plugin_id = found.listing.id
    if entry.kind != "js":
        raise ConfigError(f"{entry.display} is a {entry.plugin_kind}, not a page")
    _installed, current, _pinned, have = _state(plugin_id)
    ordered = sorted(entry.versions, key=lambda v: version_key(v.version), reverse=True)
    return {
        "name": plugin_id,
        "source": found.source.id,
        "revision": found.catalog.revision,
        "latest": entry.latest,
        "versions": [
            {
                "version": item.version,
                "yanked": item.yanked,
                "installed": item.version in have,
                "current": item.version == current,
            }
            for item in ordered
        ],
        "display_name": names.line_of(entry).display_name,
    }


def _widening(
    source: PluginSource, catalog: SourceCatalog, entry: CatalogEntry, row: dict[str, Any]
) -> tuple[bool | None, bool | None]:
    """``(adds_permission, adds_host)`` of the catalog's latest manifest over the installed one;
    ``(None, None)`` when that manifest cannot be read."""
    latest = entry.version(entry.latest)
    if latest.folder is None:
        return None, None
    at = {} if latest.commit is None else {"commit": latest.commit}
    try:
        raw = source.read_file(f"{latest.folder}/vth-plugin.json", limit=_MANIFEST_LIMIT, **at)
        manifest = parse_js_manifest(raw.decode("utf-8"))
    except (ConfigError, DataError, FileMissing, UnicodeDecodeError):
        return None, None
    return (
        bool(set(manifest.permissions) - set(row["permissions"])),
        bool(set(manifest.connect) - set(row["connect"])),
    )


def js_outdated(
    *,
    sources: Sequence[PluginSource] | None = None,
    clock: Callable[[], float] = time.time,
) -> dict[str, Any]:
    """``vt.plugins.js.outdated.v1``: one row per installed JS plugin, compared with the catalog.

    A source whose catalog cannot be refreshed is ``failed`` with the reason; its last good copy,
    when there is one, is still what the rows are compared with."""
    host = _host()
    chosen = registry.sources() if sources is None else sources
    catalogs: list[tuple[PluginSource, SourceCatalog]] = []
    rows: list[dict[str, Any]] = []
    for source in chosen:
        try:
            catalog = source.catalog()
        except CatalogUnavailable as exc:
            rows.append({"id": source.id, "revision": None, "status": "failed", "error": str(exc)})
            continue
        catalogs.append((source, catalog))
        rows.append(
            {
                "id": source.id,
                "revision": catalog.revision,
                "status": "failed" if catalog.offline else "ok",
                "error": f"{catalog.as_of}: {catalog.error}" if catalog.offline else None,
            }
        )
    items = []
    for plugin_id, found, row in host.plugin_rows(_root()):
        held = next(
            (
                (source, catalog, listing)
                for source, catalog in catalogs
                if (listing := catalog.holds(plugin_id)) is not None and listing.entry.kind == "js"
            ),
            None,
        )
        current = found.current
        latest = yanked = None
        update = False
        adds: tuple[bool | None, bool | None] = (False, False)
        if held is not None:
            source, catalog, listing = held
            entry = listing.entry
            latest = entry.latest
            yanked = any(v.yanked for v in entry.versions if v.version == current)
            update = not found.pinned and _newer(latest, current)
            if update:
                adds = _widening(source, catalog, entry, row)
        items.append(
            {
                "name": plugin_id, "current": current, "latest": latest, "pinned": found.pinned,
                "yanked": bool(yanked), "update_available": update,
                "adds_permission": adds[0], "adds_host": adds[1],
                "display_name": _shown(plugin_id),
            }
        )  # fmt: skip
    return {"checked_at": _stamp(clock()), "sources": rows, "items": items}


def _python_state(name: str) -> tuple[bool, str | None, dict[str, Any] | None]:
    """``(installed, current, installed_from)`` of the package ``name``: ``installed_from`` is the
    ``source`` of its ``vt.plugins.list.v1`` item (CCR-41-15), read from this machine only."""
    pm = _pm()
    dist = pm._distribution(name)
    if dist is None:
        return False, None, None
    source: dict[str, Any] | None = pm._source(dist)
    return True, dist.version, source


def _python_pinned(name: str) -> bool:
    """Whether the package ``name`` is pinned in ``pins.json`` (``vth plugins pin``), keyed by its
    id as ``pin`` writes it."""
    from vector_trading.services import plugin_packages, plugin_pins

    return plugin_pins.pinned(plugin_packages.identity(name).id) is not None


#: The kinds of ``GET /api/v1/plugins/catalog?kind=`` (Spec 41 section 16.1): one of the plugin
#: kinds (``dataset`` is source packages and dataset recipes alike, ``connector`` the
#: connector packages alone, CCR-41-13), ``all`` every kind, and the former names that keep
#: working: ``js`` is ``page``, ``source`` the source packages alone and ``python`` every
#: package kind.
LISTING_KINDS = (*PLUGIN_KINDS, "all", "js", "source", "python")


def _wanted(entry_kind: str, kind: str) -> bool:
    """Whether a line of the version 1 catalog kind ``entry_kind`` is listed for ``kind``."""
    if kind == "all":
        return True
    if kind == "python":
        return entry_kind in PACKAGE_KINDS
    if kind == "source":
        return entry_kind == "source"
    return V1_KIND_OF[entry_kind] == plugin_kind(kind)  # type: ignore[index]


def _record(kind: str, item_id: str) -> dict[str, Any] | None:
    from vector_trading.services import plugin_datasets, plugin_exec_profiles, plugin_profiles

    if kind == "profile":
        return plugin_profiles.record_of(item_id)
    if kind == "execution-profile":
        return plugin_exec_profiles.record_of(item_id)
    return plugin_datasets.record_of(item_id)


def _copy_state(kind: str, item_id: str) -> tuple[bool, str | None, bool]:
    """``(installed, current, pinned)`` of a profile of either kind or a dataset, from its install
    record."""
    record = _record(kind, item_id)
    if record is None:
        return False, None, False
    return True, str(record["version"]), bool(record.get("pinned"))


#: The icon of an entry whose manifest names none: one per kind, as the kind chips draw them.
KIND_ICONS = {
    "js": "puzzle",
    "source": "database",
    "execution": "layers",
    "connector": "plug",
    "profile": "sliders",
    "execution-profile": "clock",
    "dataset": "grid",
    "harness": "bot",
}


def _adds(entry: CatalogEntry, item_id: str) -> str | None:
    """What installing the entry adds to its place's list, from what this machine holds: the
    dataset id a dataset installs into (its name), the market id of a profile (built in, or of its
    install record), the name of an execution profile, the one venue a connector package ships.
    ``None`` when the id is only in a file of the source (a profile not installed here) or the
    package ships no or several venues."""
    from vector_trading.connectors.venues import KNOWN_LIVE, VENUES
    from vector_trading.services import data as data_service

    if entry.kind in ("profile", "dataset"):
        record = _record(entry.kind, item_id)
        key = "market_id" if entry.kind == "profile" else "dataset_id"
        if record is not None and isinstance(record.get(key), str):
            return str(record[key])
        if entry.kind == "profile":
            return next((v.built_in for v in entry.versions if v.built_in), None)
        return entry.name if data_service.ID_RE.match(entry.name) else None
    if entry.kind == "execution-profile":
        return entry.name
    if entry.kind == "connector":
        name = ids.pip_key(entry.name)
        venues = [v.venue for v in VENUES if ids.pip_key(KNOWN_LIVE.get(v.live, "")) == name]
        return venues[0] if len(venues) == 1 else None
    return None


def _icon(entry: CatalogEntry, item_id: str, current: str | None) -> str:
    """A JS plugin's icon is the one of its installed manifest; any other entry, and a JS plugin
    not installed here, has the icon of its kind."""
    if entry.kind == "js" and current is not None:
        from vector_trading.services.plugin_change_rules import manifest_at

        found = manifest_at(item_id, current)
        if found is not None and isinstance(found.get("icon"), str):
            return str(found["icon"])
    return KIND_ICONS.get(entry.kind, "puzzle")


def _listed(source: PluginSource, catalog: SourceCatalog, listing: Any) -> dict[str, Any]:
    """One entry of the listing: the catalog line, its entry fields and what is installed."""
    entry = listing.entry
    have: tuple[str, ...] = ()
    installed_from: dict[str, Any] | None = None
    if entry.kind == "js":
        installed, current, pinned, have = _state(listing.id)
    elif entry.kind in ("profile", "execution-profile", "dataset"):
        installed, current, pinned = _copy_state(entry.kind, listing.id)
        if entry.kind == "execution-profile":  # its versions stand side by side
            from vector_trading.services import plugin_exec_profiles

            have = tuple(plugin_exec_profiles.versions_of(listing.id))
    else:
        installed, current, installed_from = _python_state(entry.name)
        pinned = _python_pinned(entry.name)
    shown = entry.listing
    cover = listing.cover
    released = catalog.released.get(listing.id, {})
    return {
        "id": listing.id, "owner": entry.owner, "tier": entry.tier,
        "display_name": names.line_of(entry).display_name,
        "repository": entry.repository, "former_names": list(entry.former_names),
        "name": entry.name, "title": entry.title, "kind": entry.kind,
        "summary": "" if shown is None else shown.summary,
        "tags": [] if shown is None else list(shown.tags),
        "license": None if shown is None else shown.license,
        "support_url": None if shown is None else shown.support_url,
        "hosts": [] if shown is None else list(shown.hosts),
        "permissions": [] if shown is None else list(shown.permissions),
        "cover": None if cover is None else {
            "url": files.asset_url(source.id, catalog.revision, cover.path), "alt": cover.alt,
        },
        "source": source.id, "repo_url": source.url, "folder": entry.folder,
        "plugin_kind": entry.plugin_kind,
        "wheels": [],
        "latest": entry.latest,
        "versions": [
            {
                "version": v.version, "yanked": v.yanked, "folder": v.folder,
                "commit": v.commit, "built_in": v.built_in, "installed": v.version in have,
                "released_at": released.get(v.version),
            }
            for v in entry.versions
        ],
        "installed": installed, "current": current, "pinned": pinned,
        "update_available": installed and not pinned and _newer(entry.latest, current),
        "adds": _adds(entry, listing.id), "icon": _icon(entry, listing.id, current),
        "restart_pending": entry.kind in PACKAGE_KINDS and restart_pending(entry.name),
        "installed_from": installed_from,
    }  # fmt: skip


def catalog_listing(kind: str, *, sources: Sequence[PluginSource] | None = None) -> dict[str, Any]:
    """``vt.plugins.catalog.v1`` for ``kind`` (``LISTING_KINDS``): the catalog's items next to
    what is installed, with the id, the owner, the tier and the entry fields, as the Plugins page
    lists them, and what the place that installs it needs (CCR-41-14): ``adds``, ``icon`` and
    ``restart_pending``; ``installed_from`` says how an installed package came here (CCR-41-15).
    ``released_at`` of a version is when it came out, or null when the source does not say
    (CCR-41-32).
    ``kind`` of an item is its catalog kind under the version 1 names (``js``, ``source``,
    ``execution``, ``connector``, ``profile``, ``dataset``, ``harness``, ``execution-profile``) and
    ``plugin_kind`` one of ``PLUGIN_KINDS``; ``wheels`` is always empty (no package installs from a
    prebuilt wheel).

    ``left_out`` counts the lines of the catalogs that were read whose kind this vth does not know:
    an update of vth would show them.

    ``revision`` and ``checked_at`` are those of the first source's catalog; ``reason`` says
    ``as of <time>, offline`` when that catalog is the last good copy of a failed read."""
    if kind not in LISTING_KINDS:
        raise ConfigError(f"kind must be one of {', '.join(LISTING_KINDS)}")
    chosen = registry.sources() if sources is None else sources
    first: SourceCatalog | None = None
    failure: CatalogUnavailable | None = None
    left_out = 0
    entries: list[dict[str, Any]] = []
    for source in chosen:
        try:
            catalog = source.catalog()
        except CatalogUnavailable as exc:
            failure = exc
            continue
        first = first or catalog
        left_out += catalog.left_out
        for listing in catalog.entries:
            if _wanted(listing.entry.kind, kind):
                entries.append(_listed(source, catalog, listing))
    if first is None:
        raise failure or CatalogUnavailable("catalog unavailable")
    pm = _pm()
    return {
        "schema": "vt.plugins.catalog.v1",
        "kind": kind,
        "revision": first.revision,
        "checked_at": first.checked_at,
        "changes": pm._changes(pm._install_mode(), os.name),
        "reason": first.as_of if first.offline else None,
        "entries": entries,
        "left_out": left_out,
    }
