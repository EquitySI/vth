"""One install front for every kind of the catalog (Spec 37 section 2 as changed by CCR-37-15,
Spec 41 sections 15 to 17).

``vth plugins install <id> [--version V]`` looks the id up in the catalog of the shipped sources and
dispatches on the entry's ``kind``: ``js`` to the JS store (``plugin_sources.install``), ``source``,
``execution`` and ``connector`` to the staged pip install (``plugin_packages``), ``profile`` to a
copy of one validated YAML (``plugin_profiles``) and ``dataset`` to the existing download job
(``plugin_datasets``). ``update``, ``remove`` and ``pin`` find the kind from what is installed, so a
removal reads no catalog. Each result is a ``vt.plugins.change.v1`` document.

The files of a profile or dataset version are read by ``read_payload``: git over https to the
repository's host, anonymous, with the settings of Spec 37 section 7, at the commit of the release
the catalog names, or at the head of the repository for a version without one; the folder must hold
that one plain file and nothing else.

``vth plugins migrate`` (``migrate``) moves what this machine holds to the kind names: the
install records of profiles and datasets from ``plugins/profiles/`` and ``plugins/datasets/`` to
``plugins/profile/`` and ``plugins/dataset/``, and ``pins.json`` from ``vt.plugins.pins.v1`` to
``vt.plugins.pins.v2``. It reads no catalog copy but the local one, sends nothing, and a second
run changes nothing.
"""

from __future__ import annotations

import contextlib
import filecmp
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.extensions import ids
from vector_trading.extensions.catalog import CatalogEntry, CatalogVersion
from vector_trading.extensions.contracts import COPY_KINDS
from vector_trading.services import plugin_packages
from vector_trading.services import plugin_sources as rules
from vector_trading.services.plugin_sources.base import (
    CatalogUnavailable,
    Listing,
    PluginSource,
    SourceCatalog,
)
from vector_trading.services.plugin_sources.lookup import read_all
from vector_trading.services.settings import Settings

__all__ = [
    "MIGRATE_SCHEMA",
    "Item",
    "find_item",
    "install",
    "migrate",
    "pin",
    "read_payload",
    "remove",
    "update",
]

MIGRATE_SCHEMA = "vt.plugins.migrate.v1"

Notice = Callable[[str], None]
Progress = Callable[..., None]

_REGULAR = ("100644", "100755")


@dataclass(frozen=True)
class Item:
    """An entry of a catalog, of any kind: where it was found and its catalog line."""

    source: PluginSource
    catalog: SourceCatalog
    listing: Listing

    @property
    def entry(self) -> CatalogEntry:
        return self.listing.entry

    @property
    def id(self) -> str:
        return self.listing.id


def _resolve(catalog: SourceCatalog, text: str) -> Listing | None:
    """The entry ``text`` names: its id, its display form, a package's distribution name, or a
    bare copy-kind name of the official owner (``yahoo-chart`` is ``equitysi/yahoo-chart``)."""
    for match in (
        lambda item: item.id == text,
        lambda item: item.entry.display == text,
        lambda item: (
            item.entry.kind not in COPY_KINDS and ids.pip_key(item.entry.name) == ids.pip_key(text)
        ),
        lambda item: (
            item.entry.kind in COPY_KINDS
            and item.entry.owner == ids.MAINTAINER_OWNER
            and item.entry.name == text
        ),
    ):
        found = next((item for item in catalog.entries if match(item)), None)
        if found is not None:
            return found
    return None


def find_item(text: str, sources: Sequence[PluginSource] | None = None) -> Item:
    """The first source whose catalog holds ``text``; ``CatalogUnavailable`` when no catalog could
    be read, ``ConfigError`` when none holds it."""
    if not isinstance(text, str) or not 0 < len(text) <= 120:
        raise ConfigError("an item is named by its id, such as owner/name or owner.slug")
    read, failed = read_all(sources)
    for source, catalog in read:
        listing = _resolve(catalog, text)
        if listing is not None:
            return Item(source, catalog, listing)
    if not read and failed:
        raise CatalogUnavailable(failed[-1][1])
    where = ", ".join(f"{source.id} ({catalog.as_of})" for source, catalog in read)
    raise ConfigError(f"no source holds {rules._clean(text, 60)}; read: {where or 'none'}")


def choose(item: Item, version: str | None, allow_yanked: bool) -> CatalogVersion:
    """``latest`` or the named version; a yanked one only with ``allow_yanked``."""
    return plugin_packages.choose(item.entry, version, allow_yanked)


def read_payload(
    item: Item,
    folder: str,
    filename: str,
    limit: int,
    *,
    beside: frozenset[str] = frozenset(),
    commit: str | None = None,
) -> tuple[str, str]:
    """``(text, commit)``: the one file ``filename`` of ``folder``, read with git at ``commit``
    (a release), or without one at the head of the item's repository (the files of a released
    version never change). The folder holds that
    plain file and nothing else but the folders ``beside`` names (a version 2 profile's
    ``assets``, which are never read here), no link and no Git LFS file; at most ``limit`` bytes
    of UTF-8."""
    url = plugin_packages.git_url(item.source)
    rules._require_git(url)
    commit = rules._resolve_head(url) if commit is None else rules._check_commit(commit)
    where = f"{url} at {commit}"
    with rules._clone(url, commit, folder) as (look, tree, blob):
        others = {name: mode for name, mode in tree.root.items() if name != filename}
        if (
            tree.links
            or tree.root.get(filename) not in _REGULAR
            or any(name not in beside or mode != "040000" for name, mode in others.items())
        ):
            raise ConfigError(f"{folder} of {where} must hold {filename} and nothing else")
        rules._refuse_lfs(where, tree, blob)
        oid = tree.blobs[filename]
        size = rules._run(["git", "-C", look, "cat-file", "-s", oid], timeout=rules.GIT_TIMEOUT)
        if size.returncode != 0 or not (size.stdout or "").strip().isdigit():
            raise rules._git_failed(url, size)
        if int((size.stdout or "0").strip()) > limit:
            raise ConfigError(f"{folder}/{filename} is larger than {limit} bytes")
        text = blob(oid)
    return text, commit


def _change_doc(doc: dict[str, Any]) -> dict[str, Any]:
    """A JS change (``vt.plugins.js.change.v1``) as a ``vt.plugins.change.v1`` document; an update
    that waits for ``--accept-changes`` is refused with the command that takes it."""
    if doc["status"] == "needs_accept":
        raise ConfigError(
            f"{doc['name']} {(doc.get('after') or {}).get('version')} asks for a new permission or "
            f"origin; to take it, run: vth plugins js-update {doc['name']} --accept-changes"
        )
    return {
        "action": str(doc["action"]).removeprefix("js-"), "name": doc["name"],
        "before": doc["before"], "after": doc["after"], "status": doc["status"],
        "error": doc.get("error"), "restart_required": False, "manifest": doc.get("manifest"),
    }  # fmt: skip


def install(
    text: str,
    version: str | None,
    *,
    settings: Settings,
    allow_yanked: bool = False,
    dry_run: bool = False,
    notice: Notice,
    progress: Progress,
    sources: Sequence[PluginSource] | None = None,
) -> dict[str, Any]:
    """Install ``text`` at ``latest`` or ``version``, whatever its kind.

    Returns ``vt.plugins.change.v1``."""
    progress("resolve", 2.0, "reading the catalog")
    item = find_item(text, sources)
    chosen = choose(item, version, allow_yanked)
    kind = item.entry.kind
    notice(f"{item.id}: {item.entry.label.lower()} ({item.entry.tier})")
    if kind == "js":
        from vector_trading.services.plugin_sources.install import js_install_from_catalog

        doc = js_install_from_catalog(
            item.id, chosen.version, dry_run=dry_run, notice=notice, progress=progress,
            sources=[item.source],
        )  # fmt: skip
        return _change_doc(doc)
    if kind in plugin_packages.PACKAGE_KINDS:
        package = plugin_packages.Package(item.source, item.catalog, item.listing)
        return plugin_packages.install_package(
            package, chosen, dry_run=dry_run, notice=notice, progress=progress
        )
    if kind == "profile":
        from vector_trading.services import plugin_profiles

        return plugin_profiles.install_profile(
            item, chosen, settings=settings, dry_run=dry_run, notice=notice
        )
    if kind == "dataset":
        from vector_trading.services import plugin_datasets

        return plugin_datasets.install_dataset(
            item, chosen, settings=settings, dry_run=dry_run, notice=notice, progress=progress
        )
    raise ConfigError(f"{item.id} is a {kind} item, which vth cannot install")


def _copy_id(text: str) -> str | None:
    """The id of a profile, dataset or JS item ``text`` names (a bare name is ``equitysi``'s)."""
    try:
        return ids.normalize_js_id(text)
    except ConfigError:
        return None


def _installed_kind(text: str) -> tuple[str, str]:
    """``(kind, key)`` of what is installed under ``text``, read from this machine only:
    ``python`` (the distribution name), ``profile``, ``dataset`` or ``js`` (the id). A package
    name that is not installed is ``python``, so its own message says so."""
    from vector_trading.services import plugin_datasets, plugin_profiles
    from vector_trading.services import plugin_manager as pm

    spec = pm._installed_or_none(plugin_packages.dist_name(text))
    if spec is not None and pm._distribution(spec.name) is not None:
        return "python", spec.name
    item_id = _copy_id(text)
    if item_id is not None:
        if plugin_profiles.record_of(item_id) is not None:
            return "profile", item_id
        if plugin_datasets.record_of(item_id) is not None:
            return "dataset", item_id
        from vector_trading.services.plugin_js_store import _host, _root

        if _host().plugin_folder(_root(), item_id).is_dir():
            return "js", item_id
    if spec is not None:
        return "python", spec.name
    raise ConfigError(f"nothing installed is called {rules._clean(text, 60)}; see vth plugins list")


def update(
    text: str,
    version: str | None,
    *,
    settings: Settings,
    commit: str | None = None,
    allow_yanked: bool = False,
    notice: Notice,
    progress: Progress,
    sources: Sequence[PluginSource] | None = None,
) -> dict[str, Any]:
    """Update what is installed under ``text`` to the catalog's latest or ``version``."""
    kind, key = _installed_kind(text)
    if commit is not None and kind != "python":
        raise ConfigError("--commit works only for a Python package installed from a git URL")
    if kind == "python":
        return plugin_packages.update_package(
            key, version=version, commit=commit, allow_yanked=allow_yanked, notice=notice,
            progress=progress, sources=sources,
        )  # fmt: skip
    if kind == "js":
        from vector_trading.services import plugin_js_update

        if allow_yanked:
            raise ConfigError("--allow-yanked works with vth plugins install of a JS plugin")
        doc = plugin_js_update.js_update(
            key, to=version, accept_changes=False, notice=notice, progress=progress,
            emit=lambda _doc: None, sources=sources,
        )  # fmt: skip
        return _change_doc(doc)
    item = find_item(key, sources)
    from vector_trading.services import plugin_datasets, plugin_profiles

    module: Any = plugin_profiles if kind == "profile" else plugin_datasets
    record = module.record_of(key)
    if record is not None and record.get("pinned") and version is None:
        raise ConfigError(
            f"{key} is pinned at {record['version']}: run vth plugins unpin {key}, or name the "
            "version with --version"
        )
    chosen = choose(item, version, allow_yanked)
    if kind == "profile":
        return plugin_profiles.install_profile(
            item, chosen, settings=settings, dry_run=False, notice=notice, action="update"
        )
    return plugin_datasets.install_dataset(
        item, chosen, settings=settings, dry_run=False, notice=notice, progress=progress,
        action="update",
    )  # fmt: skip


def remove(text: str, *, settings: Settings, notice: Notice, progress: Progress) -> dict[str, Any]:
    """Remove what is installed under ``text``; reads no catalog and sends nothing."""
    kind, key = _installed_kind(text)
    if kind == "python":
        from vector_trading.services import plugin_manager as pm

        result: dict[str, Any] = pm.remove(key, notice=notice, progress=progress)
        return result
    if kind == "js":
        from vector_trading.services import plugin_js_versions

        return _change_doc(plugin_js_versions.js_remove(key, notice=notice, progress=progress))
    from vector_trading.services import plugin_datasets, plugin_profiles

    if kind == "profile":
        return plugin_profiles.remove_profile(key, settings=settings, notice=notice)
    return plugin_datasets.remove_dataset(key, settings=settings, notice=notice)


def pin(
    text: str,
    version: str | None,
    *,
    settings: Settings,
    unpin: bool = False,
    notice: Notice,
    progress: Progress,
) -> dict[str, Any]:
    """Pin (or ``unpin``) what is installed under ``text``; ``update`` then needs ``--version``."""
    kind, key = _installed_kind(text)
    if kind == "python":
        if unpin:
            return plugin_packages.unpin_package(key, notice=notice)
        return plugin_packages.pin_package(key, version, notice=notice)
    if kind == "js":
        from vector_trading.services import plugin_js_versions

        if unpin:
            doc = plugin_js_versions.js_unpin(key, notice=notice, progress=progress)
        else:
            doc = plugin_js_versions.js_pin(key, version, notice=notice, progress=progress)
        return _change_doc(doc)
    from vector_trading.services import plugin_datasets, plugin_profiles

    module: Any = plugin_profiles if kind == "profile" else plugin_datasets
    result: dict[str, Any] = module.pin_record(key, version, pinned=not unpin, notice=notice)
    return result


# ---------------------------------------------------------------------- migrate


def _pin_kind(key: str) -> Any:
    """The kind of the package a v1 pin names: its installed distribution's, else its line in
    the local copy of a catalog, else ``None``."""
    from vector_trading.services import plugin_manager as pm

    name = plugin_packages.dist_name(key)
    spec = pm._installed_or_none(name)
    if spec is not None:
        return spec.kind
    entry = plugin_packages.cached_entry(name)
    return None if entry is None else entry.plugin_kind


def _move_records(kind: str, module: Any) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Move the record files of ``kind`` from the former folder to ``records_dir``: ``(moved,
    kept)``. A file whose name is already in the new folder with the same bytes is dropped; with
    other bytes the new one wins and the former stays where it is, reported as kept."""
    former, folder = module.former_records_dir(), module.records_dir()
    moved: list[dict[str, str]] = []
    kept: list[dict[str, str]] = []
    if not former.is_dir():
        return moved, kept
    for path in sorted(former.glob("*.json")):
        target = folder / path.name
        if target.exists():
            if target.is_file() and filecmp.cmp(path, target, shallow=False):
                path.unlink()
                moved.append(
                    {"kind": kind, "file": path.name, "from": str(path), "to": str(target)}
                )
            else:
                kept.append({"kind": kind, "file": path.name, "from": str(path), "to": str(target)})
            continue
        folder.mkdir(parents=True, exist_ok=True)
        os.replace(path, target)
        moved.append({"kind": kind, "file": path.name, "from": str(path), "to": str(target)})
    with contextlib.suppress(OSError):
        former.rmdir()  # only when nothing is left in it
    return moved, kept


def migrate(*, notice: Notice) -> dict[str, Any]:
    """``vth plugins migrate``: ``vt.plugins.migrate.v1``. Moves the profile and dataset install
    records to the folders of their kinds and writes ``pins.json`` as v2. ``status`` is
    ``changed`` when a file moved or was written, else ``unchanged``. ``kept`` lists the former
    records left in place because the new folder holds another file of that name; ``unplaced``
    the v1 pins whose package is neither installed nor in a local catalog copy (still read)."""
    from vector_trading.services import plugin_datasets, plugin_pins, plugin_profiles
    from vector_trading.services import plugin_manager as pm

    with pm._locked():
        return _migrate(notice, plugin_profiles, plugin_datasets, plugin_pins)


def _migrate(notice: Notice, profiles: Any, datasets: Any, pins: Any) -> dict[str, Any]:
    moved: list[dict[str, str]] = []
    kept: list[dict[str, str]] = []
    for kind, module in (("profile", profiles), ("dataset", datasets)):
        done, left = _move_records(kind, module)
        moved += done
        kept += left
    for row in moved:
        notice(f"{row['kind']} record {row['file']}: moved to {row['to']}")
    for row in kept:
        notice(
            f"{row['kind']} record {row['file']}: kept in {row['from']}, because {row['to']} "
            "is another file; delete the one you do not want"
        )
    pins_changed, sorted_ids, unplaced = pins.upgrade(_pin_kind)
    if pins_changed:
        notice(f"pins: {pins.pins_path()} is {pins.PINS_SCHEMA}")
    for key in unplaced:
        notice(f"pin {key}: its kind is unknown (not installed, not in a catalog copy); kept")
    return {
        "status": "changed" if moved or pins_changed else "unchanged",
        "moved": moved,
        "kept": kept,
        "pins": {"schema": pins.PINS_SCHEMA, "sorted": sorted_ids, "unplaced": unplaced},
    }
