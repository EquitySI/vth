"""Versions of the Python packages of the default catalog (Spec 37 sections 3, 4 and 6 as changed
by CCR-37-13, Spec 41 section 15).

``vth plugins install <name> [--version V]`` with no ``--url`` and no ``--path`` looks the package
up in the catalog of the shipped sources (``plugin_sources.lookup``), takes ``latest`` or the named
version, and runs the one staged install of ``plugin_manager`` from the repository's git URL, the
entry's folder and that version's commit: the inspect, the build rule, the stage rule, the check
child and the lock are those of any ``--url`` install, and the version ``pyproject.toml`` holds at
that commit must be the catalog's (the folder is the version's own, or the package's when the
release has its code in ``src/``). ``update`` moves a package that came from the catalog to the
latest version, or to ``--version``; a pinned package moves only with ``--version``, and the pin
moves with it. A rollback is an install of an older version. A yanked version installs only with
``--allow-yanked``. ``pin`` and ``unpin`` write ``pins.json``. Nothing runs by itself. A package
is Python only: a version is always built from its folder at its commit, never from a prebuilt
wheel. A catalog v2 line names the folder of each version (``<kind>/<owner>/<name>/<version>``);
a v1 line names one folder for all its versions; a v3 line names a version folder only for a release
that has one.

``list`` reads only the local copy of a catalog (``cached``): it sends nothing.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from types import ModuleType
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.extensions import ids, names
from vector_trading.extensions.catalog import (
    CATALOG_SCHEMA_V3,
    CatalogEntry,
    CatalogVersion,
    version_key,
)
from vector_trading.services import plugin_pins
from vector_trading.services import plugin_sources as rules
from vector_trading.services.plugin_sources import lookup, registry
from vector_trading.services.plugin_sources.base import (
    CatalogUnavailable,
    Listing,
    PluginSource,
    SourceCatalog,
)
from vector_trading.services.plugin_sources.lookup import read_all

__all__ = [
    "PACKAGE_KINDS",
    "Identity",
    "Package",
    "cached_entry",
    "choose",
    "dist_name",
    "find_package",
    "git_url",
    "identity",
    "install_from_catalog",
    "install_package",
    "pin_package",
    "unpin_package",
    "update_package",
    "version_fields",
]

#: The catalog kinds (v1 names, ``CatalogEntry.kind``) that are Python packages.
PACKAGE_KINDS = frozenset({"source", "execution", "connector"})
_TEXT_MAX = 120

Notice = Callable[[str], None]
Progress = Callable[..., None]


def _pm() -> ModuleType:
    from vector_trading.services import plugin_manager

    return plugin_manager


# ---------------------------------------------------------------------- ids


@dataclass(frozen=True)
class Identity:
    """How a person reads a package: ``id`` (``kimnt93.ppo``, ``equitysi.exec`` for a legacy
    package, the name for any other), ``owner``, ``slug`` and ``display`` (``kimnt93/ppo``). A
    package whose name has no owner has the owner ``""`` and its own name as ``display``."""

    id: str
    owner: str
    slug: str
    display: str


def identity(name: str) -> Identity:
    """The identity of a distribution ``name`` as its metadata spells it (CCR-37-14): a legacy
    package is owned by ``equitysi`` with its folder name as slug, ``<owner>.<slug>`` is a
    namespaced package, and any other name names no owner (CCR-37-23)."""
    legacy = ids.legacy_package(name)
    if legacy is not None:
        return Identity(
            legacy.id, legacy.owner, legacy.slug, ids.display_id(legacy.owner, legacy.slug)
        )
    if "." in name:
        with contextlib.suppress(ConfigError):
            owner, slug = ids.parse_python_id(name, maintainer=True)
            if f"{owner}.{slug}" == name:
                return Identity(name, owner, slug, ids.display_id(owner, slug))
    key = ids.pip_key(name)
    return Identity(key, "", key, name)


def shown_name(name: str, source: dict[str, Any] | None) -> str:
    """How a person reads the package ``name`` installed from ``source`` (``names.display_name``):
    ``exec`` for one of EquitySI, ``kimnt93/ppo`` for any other."""
    who = identity(name)
    if not who.owner:
        return who.display
    return names.display_name(who.owner, who.slug, lookup.official(who.owner, source))


def dist_name(text: str) -> str:
    """The distribution name ``text`` means: a legacy package's id (``equitysi.exec``,
    ``equitysi/exec``) gives its old name, the display form of an id its dot form."""
    candidate = text.replace("/", ".", 1)
    legacy = next((p for p in ids.LEGACY.values() if p.id == candidate), None)
    return legacy.name if legacy is not None else candidate


def _text(text: str) -> str:
    if not isinstance(text, str) or not 0 < len(text) <= _TEXT_MAX:
        raise ConfigError("a package is named by its id (owner.slug or owner/slug) or its name")
    return text


# ---------------------------------------------------------------------- the catalog


@dataclass(frozen=True)
class Package:
    """A package of a catalog: where it was found and its catalog line."""

    source: PluginSource
    catalog: SourceCatalog
    listing: Listing

    @property
    def entry(self) -> CatalogEntry:
        return self.listing.entry


def git_url(source: PluginSource) -> str:
    """The repository git reads a version from (``RawSource.git_url``; else the source URL)."""
    url = getattr(source, "git_url", None)
    return url if isinstance(url, str) else source.url


def _held(catalog: SourceCatalog, text: str) -> Listing | None:
    """The line ``text`` names in full: its id, its display form or its distribution name."""
    found = names.exact(text, [names.line_of(listing.entry) for listing in catalog.entries])
    return None if found is None else catalog.holds(found.id)


def find_package(text: str, sources: Sequence[PluginSource] | None = None) -> Package:
    """The first source whose catalog holds the package ``text``; ``CatalogUnavailable`` when no
    catalog could be read, ``ConfigError`` when none holds it or it is not a Python package."""
    wanted = _text(text)
    read, failed = read_all(sources)
    for source, catalog in read:
        listing = _held(catalog, wanted)
        if listing is None:
            continue
        if listing.entry.kind not in PACKAGE_KINDS:
            raise ConfigError(f"{listing.id} is a {listing.entry.kind} item, not a Python package")
        return Package(source, catalog, listing)
    if not read and failed:
        raise CatalogUnavailable(failed[-1][1])
    where = ", ".join(f"{source.id} ({catalog.as_of})" for source, catalog in read)
    raise ConfigError(
        f"no source holds a package {rules._clean(wanted, 60)}; read: {where or 'none'}. A "
        "package from another repository needs --url and --folder"
    )


def cached_entry(name: str) -> CatalogEntry | None:
    """The catalog line of the distribution ``name`` in the local copy of a shipped source's
    catalog, without any request; ``None`` when no copy holds it."""
    for source in registry.sources():
        cached = getattr(source, "cached", None)
        catalog = cached() if callable(cached) else None
        if not isinstance(catalog, SourceCatalog):
            continue
        listing = _held(catalog, name)
        if listing is not None and listing.entry.kind in PACKAGE_KINDS:
            return listing.entry
    return None


def choose(entry: CatalogEntry, version: str | None, allow_yanked: bool) -> CatalogVersion:
    """``latest`` (``None`` or ``"latest"``) or the named version; a yanked one only with
    ``allow_yanked``."""
    if version is not None and version != "latest":
        version_key(version)  # a ConfigError names the version rule
    chosen = entry.resolve(version)
    if chosen.yanked and not allow_yanked:
        shown = names.line_of(entry).display_name
        raise ConfigError(
            f"{shown} {chosen.version} is yanked; to install it anyway, name it with "
            "--version and add --allow-yanked"
        )
    return chosen


def _spec(entry: CatalogEntry) -> Any:
    pm = _pm()
    return pm._catalog(entry.name) or pm._folder_spec(entry.name, entry.folder)


def _announce(package: Package, chosen: CatalogVersion, notice: Notice) -> None:
    notice(f"source: {package.source.id} {package.source.url}")
    if package.catalog.offline:
        notice(f"the catalog is {package.catalog.as_of}; the files are read from git")
    notice(f"version: {chosen.version} (latest {package.entry.latest})")
    if chosen.yanked:
        name = names.line_of(package.entry).display_name
        notice(f"{name} {chosen.version} is yanked: you named it, so it installs")


def _change(
    action: str,
    package: Package,
    chosen: CatalogVersion,
    *,
    dry_run: bool,
    notice: Notice,
    progress: Progress,
) -> dict[str, Any]:
    """The staged install of ``chosen`` (under the lock unless a dry run), then the pin moves."""
    pm = _pm()
    entry = package.entry
    spec = _spec(entry)
    pm._refuse_frozen()
    folder = rules._check_folder_name(str(chosen.folder or entry.folder))
    key = identity(entry.name).id
    _announce(package, chosen, notice)
    with contextlib.nullcontext() if dry_run else pm._locked():
        dist = pm._distribution(spec.name)
        result: dict[str, Any] = pm._build(
            action, spec, pm._state(dist),
            url=git_url(package.source), commit=chosen.commit, path=None, folder=folder,
            dry_run=dry_run, installed=pm._source(dist) if dist is not None else None,
            notice=notice, progress=progress, expect_version=chosen.version,
            release=entry.id if package.catalog.schema == CATALOG_SCHEMA_V3 else None,
        )  # fmt: skip
        pinned = plugin_pins.pinned(key)
        if result["status"] == "changed" and pinned not in (None, chosen.version):
            plugin_pins.pin(entry.plugin_kind, key, chosen.version)
            shown = names.line_of(entry).display_name
            notice(f"{shown}: the pin moved from {pinned} to {chosen.version}")
    return result


def install_from_catalog(
    text: str,
    version: str | None,
    *,
    allow_yanked: bool = False,
    dry_run: bool = False,
    notice: Notice,
    progress: Progress,
    sources: Sequence[PluginSource] | None = None,
) -> dict[str, Any]:
    """``vth plugins install <name> [--version V]``: the package at ``latest`` or ``V`` from the
    catalog; ``vt.plugins.change.v1``. An older version than the installed one is a rollback."""
    progress("resolve", 2.0, "reading the catalog")
    package = find_package(text, sources)
    chosen = choose(package.entry, version, allow_yanked)
    return install_package(package, chosen, dry_run=dry_run, notice=notice, progress=progress)


def install_package(
    package: Package, chosen: CatalogVersion, *, dry_run: bool, notice: Notice, progress: Progress
) -> dict[str, Any]:
    """Install ``chosen`` of a package already found in a catalog (the install front's call)."""
    return _change("install", package, chosen, dry_run=dry_run, notice=notice, progress=progress)


def _catalog_source(source: dict[str, Any] | None) -> PluginSource | None:
    """The shipped source whose repository an installed package's record names, if any: a
    ``git`` source by its git URL, or by a former address of its repository."""
    if source is None or source.get("kind") != "git":
        return None
    url = lookup.address(str(source.get("url")))
    return next((s for s in registry.sources() if git_url(s) == url), None)


def _same_entry(source: dict[str, Any] | None, entry: CatalogEntry) -> bool:
    """The installed record names ``entry``: the entry's folder, or for a v2 line one of its
    version folders."""
    folder = (source or {}).get("folder")
    if folder is None:
        return False
    return folder == entry.folder or any(v.folder == folder for v in entry.versions)


def update_package(
    name: str,
    *,
    version: str | None,
    commit: str | None,
    allow_yanked: bool = False,
    notice: Notice,
    progress: Progress,
    sources: Sequence[PluginSource] | None = None,
) -> dict[str, Any]:
    """``vth plugins update``. A package installed from a shipped source's repository moves to
    the catalog's latest version or ``version`` (a pinned one only with ``version``); any other
    goes to ``plugin_manager.update`` as before (``--commit``), or is read from the present address
    of its repository when its record names a former one."""
    pm = _pm()
    if version is not None and commit is not None:
        raise ConfigError("give --version or --commit, not both")
    spec = pm._installed_spec(dist_name(name))
    dist = pm._distribution(spec.name)
    recorded = pm._source(dist) if dist is not None else None
    source = _catalog_source(recorded) if commit is None else None
    full = identity(spec.name).display
    if source is None:
        if version is not None or allow_yanked:
            raise ConfigError(
                f"{spec.name} was not installed from the catalog; --version and --allow-yanked "
                f"work for a package installed with: vth plugins install {full}"
            )
        url = str(recorded.get("url")) if recorded and recorded["kind"] == "git" else ""
        if url and lookup.address(url) != url:
            return _update_moved(spec, lookup.address(url), commit, notice, progress)
        result: dict[str, Any] = pm.update(
            spec.name, commit=commit, notice=notice, progress=progress
        )
        return result
    progress("resolve", 2.0, "reading the catalog")
    package = find_package(spec.name, sources or [source])
    if not _same_entry(recorded, package.entry):
        raise ConfigError(
            f"{spec.name} was installed from another folder than the catalog names "
            f"({package.entry.folder}); install it again with: vth plugins install {full}"
        )
    key = identity(package.entry.name).id
    pinned = plugin_pins.pinned(key)
    if pinned is not None and version is None:
        raise ConfigError(
            f"{shown_name(spec.name, recorded)} is pinned at {pinned}: run vth plugins unpin "
            f"{full}, or name the version with --version"
        )
    chosen = choose(package.entry, version, allow_yanked)
    return _change("update", package, chosen, dry_run=False, notice=notice, progress=progress)


def _update_moved(
    spec: Any, url: str, commit: str | None, notice: Notice, progress: Progress
) -> dict[str, Any]:
    """The update of ``plugin_manager`` for a package whose record names a former address: the same
    folder of the repository at ``url``, which the record then names."""
    pm = _pm()
    pm._refuse_frozen()
    checked = rules._check_commit(commit) if commit is not None else None
    with pm._locked():
        dist = pm._distribution(spec.name)
        recorded = pm._source(dist) or {}
        folder = recorded.get("folder")
        if spec not in pm.CATALOG and folder is None:
            raise ConfigError(
                f"{spec.name} was not installed with --folder; install it again with --url and "
                "--folder"
            )
        result: dict[str, Any] = pm._build(
            "update", spec, pm._state(dist), url=rules._check_url(url), commit=checked, path=None,
            folder=None if folder is None else rules._check_folder_name(folder),
            installed=recorded, notice=notice, progress=progress,
        )  # fmt: skip
        return result


def _pin_doc(
    action: str, name: str, state: dict[str, Any] | None, status: str, shown: str
) -> dict[str, Any]:
    return {
        "action": action, "name": name, "before": state, "after": state, "status": status,
        "error": None, "restart_required": False, "manifest": None, "display_name": shown,
    }  # fmt: skip


def pin_package(name: str, version: str | None, *, notice: Notice) -> dict[str, Any]:
    """``vth plugins pin <name> [VERSION]``: pin an installed package at its installed version
    (``VERSION``, when given, must be that version). ``update`` without ``--version`` then
    refuses it. Nothing is installed."""
    pm = _pm()
    spec = pm._installed_spec(dist_name(name))
    dist = pm._distribution(spec.name)
    if dist is None:
        raise ConfigError(f"{spec.name} is not installed; install it first")
    if version is not None and version != dist.version:
        raise ConfigError(
            f"{spec.name} {dist.version} is installed, not {rules._clean(version, 64)}; install "
            f"that version first: vth plugins install {identity(spec.name).display} --version "
            f"{rules._clean(version, 64)}"
        )
    key = identity(dist.metadata["Name"] or spec.name).id
    changed = plugin_pins.pin(spec.kind, key, dist.version)
    shown = shown_name(spec.name, pm._source(dist))
    notice(f"{shown}: pinned at {dist.version}")
    status = "changed" if changed else "unchanged"
    return _pin_doc("pin", spec.name, pm._state(dist), status, shown)


def unpin_package(name: str, *, notice: Notice) -> dict[str, Any]:
    """``vth plugins unpin <name>``: take the pin off; the installed version stays."""
    pm = _pm()
    spec = pm._installed_spec(dist_name(name))
    dist = pm._distribution(spec.name)
    raw = dist.metadata["Name"] if dist is not None else None
    key = identity(raw or spec.name).id
    changed = plugin_pins.unpin(key)
    shown = shown_name(spec.name, pm._source(dist) if dist is not None else None)
    notice(f"{shown}: " + ("unpinned" if changed else "was not pinned"))
    status = "changed" if changed else "unchanged"
    return _pin_doc("unpin", spec.name, pm._state(dist), status, shown)


def version_fields(name: str, version: str | None, source: dict[str, Any] | None) -> dict[str, Any]:
    """``latest``, ``update_available``, ``pinned`` and ``yanked`` of a list item (CCR-37-13),
    from the local copy of the catalog only. ``update_available`` is true only for a package that
    was installed from that repository, is not pinned and has a newer latest version."""
    who = identity(name)
    pinned = plugin_pins.pinned(who.id) is not None
    entry = cached_entry(name)
    if entry is None:
        return {"latest": None, "update_available": False, "pinned": pinned, "yanked": False}
    yanked = any(v.yanked for v in entry.versions if v.version == version)
    from_catalog = _catalog_source(source) is not None and _same_entry(source, entry)
    newer = False
    if version is not None and from_catalog and not pinned:
        with contextlib.suppress(ConfigError):
            newer = version_key(entry.latest) > version_key(version)
    return {"latest": entry.latest, "update_available": newer, "pinned": pinned, "yanked": yanked}
