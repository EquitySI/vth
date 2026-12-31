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
a v1 line names one folder for all its versions; a v3 or v4 line names a version folder only for a
release that has one.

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
    RELEASE_SCHEMAS,
    CatalogEntry,
    CatalogVersion,
    version_key,
)
from vector_trading.extensions.ids import Identity as Identity
from vector_trading.extensions.ids import identity as identity
from vector_trading.services import plugin_address, plugin_pins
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
    "offered",
    "pin_package",
    "place_package",
    "unpin_package",
    "update_from_source",
    "update_package",
    "version_fields",
]

#: The catalog kinds (v1 names, ``CatalogEntry.kind``) that are Python packages.
PACKAGE_KINDS = frozenset({"source", "execution", "connector", "harness"})
_TEXT_MAX = 120

Notice = Callable[[str], None]
Progress = Callable[..., None]


def _pm() -> ModuleType:
    from vector_trading.services import plugin_manager

    return plugin_manager


# ---------------------------------------------------------------------- ids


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


def offered(name: str) -> bool:
    """Whether a source holds the package ``name``, so that ``vth plugins install`` could find it:
    by the local copy of the catalog, or by the list of the core while there is no copy."""
    if lookup.lines():
        return cached_entry(name) is not None
    from vector_trading.services.plugin_starter import rows

    return any(dist_name(row.plugin) == name for row in rows())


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
    accept_changes: bool,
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
            release=entry.id if package.catalog.schema in RELEASE_SCHEMAS else None,
            accept_changes=accept_changes,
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
    package: Package,
    chosen: CatalogVersion,
    *,
    dry_run: bool,
    accept_changes: bool = False,
    notice: Notice,
    progress: Progress,
) -> dict[str, Any]:
    """Install ``chosen`` of a package already found in a catalog (the install front's call).
    ``accept_changes``: the person said yes to what a chat harness asks for in addition."""
    return _change(
        "install", package, chosen, dry_run=dry_run, accept_changes=accept_changes, notice=notice,
        progress=progress,
    )  # fmt: skip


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
    accept_changes: bool = False,
    notice: Notice,
    progress: Progress,
    sources: Sequence[PluginSource] | None = None,
) -> dict[str, Any]:
    """``vth plugins update``. A package installed from a shipped source's repository moves to
    the catalog's latest version or ``version`` (a pinned one only with ``version``); any other,
    and one that ``commit`` names, is read again from its recorded address or folder
    (``update_from_source``). A chat harness that asks for more needs ``accept_changes``."""
    pm = _pm()
    if version is not None and commit is not None:
        raise ConfigError("give --version or --commit, not both")
    spec = pm._installed_spec(dist_name(name))
    dist = pm._distribution(spec.name)
    recorded = pm._source(dist) if dist is not None else None
    source = _catalog_source(recorded) if commit is None else None
    full = identity(spec.name).display
    if source is None:
        return update_from_source(
            spec.name, version=version, commit=commit, allow_yanked=allow_yanked,
            accept_changes=accept_changes, notice=notice, progress=progress,
        )  # fmt: skip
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
    return _change(
        "update", package, chosen, dry_run=False, accept_changes=accept_changes, notice=notice,
        progress=progress,
    )  # fmt: skip


def place_package(
    action: str,
    found: plugin_address.Found,
    name: str,
    *,
    dry_run: bool,
    accept_changes: bool = False,
    notice: Notice,
    progress: Progress,
) -> dict[str, Any]:
    """Hand the package ``found`` at an address or in a folder to the staged install; the caller
    holds the lock. The pin moves with the version."""
    pm = _pm()
    pm._refuse_frozen()
    spec = pm._package_spec(name)
    dist = pm._distribution(spec.name)
    release = found.chosen is not None and found.chosen.by == "release"
    # a package of the core's own catalog at the root of a repository may have no [tool.vth]
    folder = found.payload if found.payload or spec not in pm.CATALOG else None
    result: dict[str, Any] = pm._build(
        action, spec, pm._state(dist), url=found.url, commit=found.commit,
        path=None if found.path is None else found.folder,
        folder=folder if found.url is not None else None, dry_run=dry_run,
        installed=pm._source(dist) if dist is not None else None, notice=notice, progress=progress,
        expect_version=found.version if release else None, release=name if release else None,
        accept_changes=accept_changes,
    )  # fmt: skip
    key = identity(name).id
    pinned = plugin_pins.pinned(key)
    now = (result["after"] or {}).get("version")
    if result["status"] == "changed" and pinned not in (None, now):
        kind = (result["manifest"] or {}).get("kind") or spec.kind
        plugin_pins.pin(kind, key, str(now))
        notice(f"{name}: the pin moved from {pinned} to {now}")
    return result


def update_from_source(
    name: str,
    *,
    version: str | None = None,
    commit: str | None = None,
    allow_yanked: bool = False,
    accept_changes: bool = False,
    notice: Notice,
    progress: Progress,
) -> dict[str, Any]:
    """``vth plugins update`` of a package that came from an address or a local folder."""
    pm = _pm()
    spec = pm._installed_spec(name)
    pm._refuse_frozen()
    if commit is not None:
        rules._check_commit(commit)
    with pm._locked():
        dist = pm._distribution(spec.name)
        if dist is None:
            raise ConfigError(
                f"{spec.name} is not installed; run: vth plugins install {spec.name} with --url "
                "or --path"
            )
        source = pm._source(dist)
        if source is not None and source["kind"] == "folder" and source["editable"]:
            raise ConfigError(
                f"{spec.name} is installed in editable mode from {source['path']}; its changes "
                "apply after a restart, so there is nothing to update"
            )
        if source is None or source["kind"] == "other":
            raise ConfigError(
                f"{spec.name} was installed by hand or from a package index; install it again "
                "with --url or --path"
            )
        who = identity(str(dist.metadata["Name"] or spec.name))
        pinned = plugin_pins.pinned(who.id)
        if pinned is not None and version is None:
            raise ConfigError(
                f"{shown_name(spec.name, source)} is pinned at {pinned}: run vth "
                f"plugins unpin {who.display}, or name the version with --version"
            )
        found = plugin_address.follow(
            source, shown=spec.name, installed=dist.version, at=source.get("commit"),
            version=version, commit=commit, allow_yanked=allow_yanked,
            works=lambda: pm._check(spec.name, group=pm._extra(spec))[spec.name]["status"] == "ok",
            notice=notice, progress=progress,
        )  # fmt: skip
        if found is None:
            state = pm._state(dist)
            return dict(pm._result("update", spec, state, state, "unchanged"))
        if found.shape != "package":
            raise ConfigError(f"{found.where} holds a {found.shape}, not a package")
        if ids.pip_key(str(found.name)) != ids.pip_key(spec.name):
            raise ConfigError(f"{found.where} holds the package {found.name}, not {spec.name}")
        plugin_address.announce(found, spec.name, notice)
        return place_package(
            "update", found, spec.name, dry_run=False, accept_changes=accept_changes,
            notice=notice, progress=progress,
        )  # fmt: skip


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
