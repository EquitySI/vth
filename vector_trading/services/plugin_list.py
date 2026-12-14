"""``vth plugins list`` (``vt.plugins.list.v1``, Spec 37 section 3).

Every catalog row, then every other installed distribution that registers a group, checked in one
new process when installed. Each item carries its version fields (``latest``, ``update_available``,
``pinned``, ``yanked``) from the local copy of the catalog only, so ``list`` sends nothing, and its
identity (``owner``, ``slug``, ``display``, CCR-37-14). The
seams (``_distribution``, ``_install_mode``, ``_check``) are looked up on ``plugin_manager`` at
call time, where the tests replace them.
"""

from __future__ import annotations

import os
from importlib import metadata
from types import ModuleType
from typing import Any

from vector_trading.extensions import ids
from vector_trading.services import plugin_packages
from vector_trading.services.plugin_check import GROUP_KIND, _entry_package, _others, _source
from vector_trading.services.plugin_sources import namespaced_id

__all__ = ["list_plugins"]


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
    item.update(_identity(raw))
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
        **_identity(spec.name),
    }  # fmt: skip


def _identity(name: str) -> dict[str, str]:
    who = plugin_packages.identity(name)
    return {"owner": who.owner, "slug": who.slug, "display": who.display}


def list_plugins() -> dict[str, Any]:
    """``vt.plugins.list.v1``: every catalog row, checked in one new process when installed."""
    pm = _pm()
    mode = pm._install_mode()
    changes = pm._changes(mode, os.name)
    if mode == "frozen_sidecar":
        items = [_frozen_item(spec) for spec in pm.CATALOG]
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
    return {"install_mode": mode, "changes": changes, "cli": pm._cli(), "items": items}
