"""Versions of the Python packages of the default catalog (Spec 37 sections 3, 4 and 6 as changed
by CCR-37-13, Spec 41 section 15).

``vth plugins install <name> [--version V]`` with no ``--url`` and no ``--path`` looks the package
up in the catalog of the shipped sources (``plugin_sources.lookup``), takes ``latest`` or the named
version, and runs the one staged install of ``plugin_manager`` from the repository's git URL, the
entry's folder and that version's commit: the inspect, the build rule, the stage rule, the check
child and the lock are those of any ``--url`` install, and the version ``pyproject.toml`` holds at
that commit must be the catalog's. ``update`` moves a package that came from the catalog to the
latest version, or to ``--version``; a pinned package moves only with ``--version``, and the pin
moves with it. A rollback is an install of an older version. A yanked version installs only with
``--allow-yanked``. ``pin`` and ``unpin`` write ``pins.json``. Nothing runs by itself. A version
whose catalog line lists prebuilt wheels installs the one for this machine instead
(``plugin_wheel``): nothing is built here.

A package installed from a wheel has a ``wheel`` source (``plugin_wheel_record``): ``update``
finds its catalog by that record's source id and repository and takes the same path again.

``list`` reads only the local copy of a catalog (``cached``): it sends nothing.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from types import ModuleType
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.extensions import ids
from vector_trading.extensions.catalog import CatalogEntry, CatalogVersion, version_key
from vector_trading.services import plugin_pins, plugin_wheel
from vector_trading.services import plugin_sources as rules
from vector_trading.services.plugin_sources import registry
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

#: The catalog kinds that are Python packages.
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
    package, the name for any other), ``owner``, ``slug`` and ``display`` (``kimnt93/ppo``)."""

    id: str
    owner: str
    slug: str
    display: str


def identity(name: str) -> Identity:
    """The identity of a distribution ``name`` as its metadata spells it (CCR-37-14): a legacy
    package is owned by ``equitysi`` with its folder name as slug, ``<owner>.<slug>`` is a
    namespaced package, and any other name is owned by ``equitysi`` with the name as slug."""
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
    owner = ids.MAINTAINER_OWNER
    return Identity(key, owner, key, ids.display_id(owner, key))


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


def _matches(entry: CatalogEntry, listing: Listing, text: str) -> bool:
    """``text`` names ``entry``: its id, its display form or its distribution name (PEP 503)."""
    if listing.id == text or entry.display == text:
        return True
    return ids.pip_key(entry.name) == ids.pip_key(text)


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
    for listing in catalog.entries:
        if _matches(listing.entry, listing, text):
            return listing
    return None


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
        raise ConfigError(
            f"{entry.display} {chosen.version} is yanked; to install it anyway, name it with "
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
        notice(f"{package.entry.display} {chosen.version} is yanked: you named it, so it installs")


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
    folder = rules._check_folder_name(str(entry.folder))
    key = identity(entry.name).id
    _announce(package, chosen, notice)
    with contextlib.nullcontext() if dry_run else pm._locked():
        dist = pm._distribution(spec.name)
        result: dict[str, Any]
        if plugin_wheel.wheels_of(entry, chosen.version):
            result = plugin_wheel.install_wheel(
                action, spec, pm._state(dist), source=package.source, entry=entry, chosen=chosen,
                dry_run=dry_run, notice=notice, progress=progress,
            )  # fmt: skip
        else:
            result = pm._build(
                action, spec, pm._state(dist),
                url=git_url(package.source), commit=chosen.commit, path=None, folder=folder,
                dry_run=dry_run, installed=pm._source(dist) if dist is not None else None,
                notice=notice, progress=progress, expect_version=chosen.version,
            )  # fmt: skip
        pinned = plugin_pins.pinned("python", key)
        if result["status"] == "changed" and pinned not in (None, chosen.version):
            plugin_pins.pin("python", key, chosen.version)
            notice(f"{entry.display}: the pin moved from {pinned} to {chosen.version}")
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
    ``git`` source by its git URL, a ``wheel`` source by its source id and catalog repository."""
    if source is None:
        return None
    if source.get("kind") == "wheel":
        return next(
            (s for s in registry.sources() if (s.id, s.url) == (source["source"], source["repo"])),
            None,
        )
    if source.get("kind") != "git":
        return None
    return next((s for s in registry.sources() if git_url(s) == source.get("url")), None)


def _same_entry(source: dict[str, Any] | None, entry: CatalogEntry) -> bool:
    """The installed record names ``entry``: its folder (a git build) or its id (a wheel)."""
    if source is not None and source.get("kind") == "wheel":
        return bool(source.get("id") == entry.name)
    return bool((source or {}).get("folder") == entry.folder)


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
    goes to ``plugin_manager.update`` as before (``--commit``)."""
    pm = _pm()
    if version is not None and commit is not None:
        raise ConfigError("give --version or --commit, not both")
    spec = pm._installed_spec(dist_name(name))
    dist = pm._distribution(spec.name)
    recorded = pm._source(dist) if dist is not None else None
    source = _catalog_source(recorded) if commit is None else None
    if source is None and recorded is not None and recorded["kind"] == "wheel":
        why, then = (
            ("a wheel has no commit", f"vth plugins update {spec.name} without --commit")
            if commit is not None
            else ("no shipped source reads it now", f"vth plugins install {spec.name} --version V")
        )
        raise ConfigError(
            f"{spec.name} was installed from a prebuilt wheel of {recorded['repo']} and {why}; "
            f"run: {then}"
        )
    if source is None:
        if version is not None or allow_yanked:
            raise ConfigError(
                f"{spec.name} was not installed from the catalog; --version and --allow-yanked "
                f"work for a package installed with: vth plugins install {spec.name}"
            )
        result: dict[str, Any] = pm.update(
            spec.name, commit=commit, notice=notice, progress=progress
        )
        return result
    progress("resolve", 2.0, "reading the catalog")
    package = find_package(spec.name, sources or [source])
    if not _same_entry(recorded, package.entry):
        raise ConfigError(
            f"{spec.name} was installed from another folder than the catalog names "
            f"({package.entry.folder}); install it again with: vth plugins install {spec.name}"
        )
    key = identity(package.entry.name).id
    pinned = plugin_pins.pinned("python", key)
    if pinned is not None and version is None:
        raise ConfigError(
            f"{spec.name} is pinned at {pinned}: run vth plugins unpin {spec.name}, or name the "
            "version with --version"
        )
    chosen = choose(package.entry, version, allow_yanked)
    return _change("update", package, chosen, dry_run=False, notice=notice, progress=progress)


def _pin_doc(action: str, name: str, state: dict[str, Any] | None, status: str) -> dict[str, Any]:
    return {
        "action": action, "name": name, "before": state, "after": state, "status": status,
        "error": None, "restart_required": False, "manifest": None,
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
            f"that version first: vth plugins install {spec.name} --version "
            f"{rules._clean(version, 64)}"
        )
    key = identity(dist.metadata["Name"] or spec.name).id
    changed = plugin_pins.pin("python", key, dist.version)
    notice(f"{spec.name}: pinned at {dist.version}")
    return _pin_doc("pin", spec.name, pm._state(dist), "changed" if changed else "unchanged")


def unpin_package(name: str, *, notice: Notice) -> dict[str, Any]:
    """``vth plugins unpin <name>``: take the pin off; the installed version stays."""
    pm = _pm()
    spec = pm._installed_spec(dist_name(name))
    dist = pm._distribution(spec.name)
    raw = dist.metadata["Name"] if dist is not None else None
    key = identity(raw or spec.name).id
    changed = plugin_pins.unpin("python", key)
    notice(f"{spec.name}: " + ("unpinned" if changed else "was not pinned"))
    state = pm._state(dist)
    return _pin_doc("unpin", spec.name, state, "changed" if changed else "unchanged")


def version_fields(name: str, version: str | None, source: dict[str, Any] | None) -> dict[str, Any]:
    """``latest``, ``update_available``, ``pinned`` and ``yanked`` of a list item (CCR-37-13),
    from the local copy of the catalog only. ``update_available`` is true only for a package that
    was installed from that repository, is not pinned and has a newer latest version."""
    who = identity(name)
    pinned = plugin_pins.pinned("python", who.id) is not None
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
