"""The facts of a Python package that the change review and the catalog show (CCR-41-14).

``review_facts`` gives the three fields the review of ``prepare`` gains: ``distribution`` (the pip
name), ``imports_as`` (the module the package loads as) and ``contract_revision`` (of its
``[tool.vth]`` manifest); all three are null for a JS plugin, a profile and a dataset.
``accounts_of_removal`` names the connector accounts a removal makes unavailable (CCR-41-28).
``restart_pending`` says whether a package changed on disk after the process that answers started,
so that process loads the change only after a restart (Spec 37: a package loads at start).

Everything here reads this machine only: the ids, the installed distributions and the modules this
process has loaded. Nothing reads a source or the network.
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Mapping
from importlib import metadata
from pathlib import Path
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.extensions import ids

__all__ = [
    "PACKAGE_KINDS",
    "accounts_of_removal",
    "distribution_of",
    "imports_as",
    "process_started",
    "restart_pending",
    "review_facts",
]

#: The catalog kinds that are Python packages.
PACKAGE_KINDS = frozenset({"source", "execution", "connector", "harness"})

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
