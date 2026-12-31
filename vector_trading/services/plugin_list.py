"""``vth plugins list`` (``vt.plugins.list.v1``, Spec 37 section 3).

Every catalog row, then every other installed distribution that registers a group, checked in one
new process when installed, then every installed profile and dataset (their install records, kind
``profile``, ``execution-profile`` or ``dataset``), with the catalog, the address or the folder it
came from. Each item carries its version fields (``latest``, ``update_available``, ``pinned``,
``yanked``) from the local copy of the catalog only, so ``list`` sends nothing, and its identity
(``owner``, ``slug``, ``display``, CCR-37-14), ``tier`` and ``display_name`` (CCR-37-23). The tier
of what is installed follows its recorded source (``names.is_official``); a row that is not
installed has the tier of its owner. The seams (``_distribution``, ``_install_mode``, ``_check``)
are looked up on ``plugin_manager`` at call time, where the tests replace them.

``included`` says that a plugin came with the program: the bundle record names it at the installed
version and commit (``plugin_bundle``, Spec 37 section 16.6). A frozen build lists those packages
too, from their metadata in the program.
"""

from __future__ import annotations

import os
from importlib import metadata
from types import ModuleType
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.extensions import ids, names
from vector_trading.extensions.catalog import CatalogEntry, version_key
from vector_trading.extensions.contracts import TIERS
from vector_trading.services import plugin_bundle, plugin_packages
from vector_trading.services.plugin_address import source_of
from vector_trading.services.plugin_check import (
    GROUP_KIND,
    _entry_package,
    _others,
    _source,
    _strip_url,
)
from vector_trading.services.plugin_sources import lookup, namespaced_id, registry
from vector_trading.services.plugin_sources.base import SourceCatalog

__all__ = ["list_plugins", "shown_fields"]


def _pm() -> ModuleType:
    from vector_trading.services import plugin_manager

    return plugin_manager


def _raw_name(spec: Any, dist: metadata.Distribution | None) -> str:
    """The name as the distribution's metadata spells it (a catalog row: its own name)."""
    if dist is None or spec in _pm().CATALOG:
        return str(spec.name)
    try:
        return str(dist.metadata["Name"] or spec.name)
    except (KeyError, OSError, ValueError):
        return str(spec.name)


def _item(
    spec: Any, check: dict[str, dict[str, Any]], dist: metadata.Distribution | None = None
) -> dict[str, Any]:
    pm = _pm()
    dist = dist or pm._distribution(spec.name)
    source = _source(dist) if dist is not None else None
    version = dist.version if dist is not None else None
    item: dict[str, Any] = {
        "name": spec.name,
        "kind": spec.kind,
        "group": spec.group,
        "package": spec.package,
        "installed": dist is not None,
        "version": version,
        "source": source,
        "status": "not_installed",
        "error": None,
        "provides": [],
    }
    found = check.get(spec.name if spec in pm.CATALOG else f"{spec.name}:{spec.group}")
    if dist is not None and found is not None:
        item["status"] = found["status"]
        item["error"] = found["error"]
        item["provides"] = found["provides"]
        if found["status"] == "not_installed":
            item["status"] = "broken"
            item["error"] = f"{spec.name} is installed here, but a new Python process finds none"
    raw = _raw_name(spec, dist)
    item.update(plugin_packages.version_fields(raw, version, source))
    commit = source.get("commit") if source is not None else None
    item["included"] = plugin_bundle.included(raw, version, commit)
    item.update(_identity(raw, source) if dist is not None else _identity(raw))
    if (parts := namespaced_id(raw)) is not None:  # its id and import path (CCR-37-14)
        item.update({"name": raw, "package": ids.import_path(*parts)})
    return item


def _frozen_item(spec: Any) -> dict[str, Any]:
    """A frozen build runs no check child, so every item reads as not installed."""
    return {
        "name": spec.name, "kind": spec.kind, "group": spec.group, "package": spec.package,
        "installed": False, "version": None, "source": None, "status": "not_installed",
        "error": None, "provides": [],
        "latest": None, "update_available": False, "pinned": False, "yanked": False,
        "included": False, **_identity(spec.name),
    }  # fmt: skip


def _frozen_included() -> list[dict[str, Any]]:
    """The packages of the bundle record that this frozen build holds, each once per group. What
    they provide are the names of their entry points: no check child runs."""
    pm = _pm()
    items = []
    for line in plugin_bundle.packages():
        dist = pm._distribution(line.package)
        if dist is None or not plugin_bundle.included(
            line.package, dist.version, plugin_bundle.commit_of(dist)
        ):
            continue
        source = _source(dist)
        for name, _dist, group, entries in _others([dist], []):
            spec = pm.PluginSpec(name, GROUP_KIND[group], group, _entry_package(entries[0].value))
            raw = _raw_name(spec, dist)
            parts = namespaced_id(raw)
            items.append(
                {
                    **_frozen_item(spec), **_identity(raw, source), "installed": True,
                    "version": dist.version, "source": source, "status": "ok", "included": True,
                    "provides": sorted(entry.name for entry in entries),
                    **plugin_packages.version_fields(raw, dist.version, source),
                    **({} if parts is None else {"name": raw, "package": ids.import_path(*parts)}),
                }
            )  # fmt: skip
    return items


def _identity(name: str, source: Any = lookup.FROM_CATALOG) -> dict[str, str]:
    who = plugin_packages.identity(name)
    return {
        "owner": who.owner, "slug": who.slug, "display": who.display,
        "tier": TIERS[0 if lookup.official(who.owner, source) else 1],
        "display_name": plugin_packages.shown_name(name, source),
    }  # fmt: skip


def shown_fields(name: str) -> dict[str, str]:
    """``display``, ``display_name`` and ``tier`` of the installed distribution ``name``."""
    dist = _pm()._distribution(name)
    fields = _identity(name, None if dist is None else _source(dist))
    return {key: fields[key] for key in ("display", "display_name", "tier")}


def _cached_copy(kind: str, item_id: str) -> CatalogEntry | None:
    """The catalog line of a profile or dataset ``item_id`` in the local copy of a shipped
    source's catalog, without any request."""
    for source in registry.sources():
        cached = getattr(source, "cached", None)
        catalog = cached() if callable(cached) else None
        if not isinstance(catalog, SourceCatalog):
            continue
        for listing in catalog.entries:
            if listing.entry.kind == kind and listing.entry.id == item_id:
                return listing.entry
    return None


def _newer(latest: str, version: str) -> bool:
    try:
        return version_key(latest) > version_key(version)
    except ConfigError:
        return False


def _copy_item(kind: str, record: dict[str, Any]) -> dict[str, Any] | None:
    """The item of a profile or dataset install record; ``None`` for a record whose id is not
    ``<owner>/<name>``."""
    item_id, version = str(record.get("id", "")), str(record.get("version", ""))
    try:
        owner, name = ids.parse_js_id(item_id, maintainer=True)
    except ConfigError:
        return None
    pinned = bool(record.get("pinned"))
    entry = _cached_copy(kind, item_id)
    latest = None if entry is None else entry.latest
    yanked = entry is not None and any(v.yanked for v in entry.versions if v.version == version)
    source = source_of(record)
    listed = source["kind"] == "catalog"
    if source["kind"] == "git":
        source = {
            "kind": "git", "url": _strip_url(str(source.get("url"))),
            "commit": record.get("commit"), "folder": source.get("folder"),
        }  # fmt: skip
    elif source["kind"] == "folder":
        source = {"kind": "folder", "path": str(source.get("path")), "editable": False}
    mark = lookup.official(owner, source)
    shown = source if isinstance(record.get("source"), dict) else None  # an older record names none
    ids_of = {"profile": record.get("market_id"), "execution-profile": name}
    provides = ids_of.get(kind, record.get("dataset_id"))
    return {
        "name": item_id, "kind": kind, "group": None, "package": None, "installed": True,
        "version": version, "source": shown, "status": "ok", "error": None,
        "provides": [provides] if isinstance(provides, str) else [],
        "latest": latest,
        "update_available": (
            listed and latest is not None and not pinned and _newer(latest, version)
        ),
        "pinned": pinned, "yanked": listed and yanked,
        "included": plugin_bundle.included(item_id, version, record.get("commit")),
        "owner": owner, "slug": name, "display": ids.display_id(owner, name),
        "tier": TIERS[0 if mark else 1], "display_name": names.display_name(owner, name, mark),
    }  # fmt: skip


def _copies() -> list[dict[str, Any]]:
    """The items of the installed market profiles, execution profiles, then datasets, each sorted
    by its record's file."""
    from vector_trading.services import plugin_datasets, plugin_exec_profiles, plugin_profiles

    out: list[dict[str, Any]] = []
    for kind, records in (
        ("profile", plugin_profiles._records()),
        ("execution-profile", plugin_exec_profiles.records()),
        ("dataset", plugin_datasets.records()),
    ):
        for record in records:
            item = _copy_item(kind, record)
            if item is not None:
                out.append(item)
    return out


def list_plugins() -> dict[str, Any]:
    """``vt.plugins.list.v1``: every catalog row, checked in one new process when installed."""
    pm = _pm()
    mode = pm._install_mode()
    changes = pm._changes(mode, os.name)
    if mode == "frozen_sidecar":
        items = _frozen_included()
        held = {item["group"] and item["name"] for item in items}
        items = [_frozen_item(s) for s in pm.CATALOG if s.name not in held] + items + _copies()
        return {"install_mode": mode, "changes": changes, "cli": pm._cli(), "items": items}
    others = _others(pm._distributions(), [spec.name for spec in pm.CATALOG])
    installed = any(pm._distribution(spec.name) is not None for spec in pm.CATALOG)
    check = (
        pm._check(None, discover=[(n, g) for n, _d, g, _e in others]) if installed or others else {}
    )
    items = [_item(spec, check) for spec in pm.CATALOG]
    for name, dist, group, entries in others:
        spec = pm.PluginSpec(name, GROUP_KIND[group], group, _entry_package(entries[0].value))
        items.append(_item(spec, check, dist))
    items += _copies()
    return {"install_mode": mode, "changes": changes, "cli": pm._cli(), "items": items}
