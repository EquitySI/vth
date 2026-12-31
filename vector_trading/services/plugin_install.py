"""One install front for every kind of the catalog (Spec 37 section 2 as changed by CCR-37-15,
Spec 41 sections 15 to 17).

``vth plugins install <id> [--version V]`` looks the id up in the catalog of the shipped sources and
dispatches on the entry's ``kind``: ``js`` to the JS store (``plugin_sources.install``), ``source``,
``execution`` and ``connector`` to the staged pip install (``plugin_packages``), ``profile`` and
``execution-profile`` to a copy of one validated YAML (``plugin_profiles``,
``plugin_exec_profiles``) and ``dataset`` to the download job (``plugin_datasets``). ``update``,
``remove`` and ``pin`` find the kind from what is installed, so a removal reads no catalog.
Each result is a ``vt.plugins.change.v1`` document.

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
from pathlib import Path
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.extensions import names
from vector_trading.extensions.catalog import CatalogEntry, CatalogVersion
from vector_trading.services import plugin_packages, plugin_readme_store
from vector_trading.services import plugin_sources as rules
from vector_trading.services.execution.profiles.store import exact_text, in_home
from vector_trading.services.plugin_sources import lookup
from vector_trading.services.plugin_sources.base import Listing, PluginSource, SourceCatalog
from vector_trading.services.settings import Settings

__all__ = [
    "MIGRATE_SCHEMA",
    "Item",
    "find_item",
    "install",
    "install_from",
    "migrate",
    "pin",
    "read_payload",
    "remove",
    "typed_name",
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

    @property
    def display_name(self) -> str:
        """How a person reads the entry (``names.display_name``)."""
        return names.line_of(self.entry).display_name


def find_item(
    text: str,
    sources: Sequence[PluginSource] | None = None,
    *,
    command: str | None = None,
    notice: Notice | None = None,
) -> Item:
    """The first source whose catalog holds ``text``; ``CatalogUnavailable`` when no catalog could
    be read, ``ConfigError`` when none holds it. ``text`` is a full id or an exact package name, or
    with ``command`` what a person typed for it (``lookup.find_item``)."""
    found = lookup.find_item(text, sources, command=command, notice=notice)
    return Item(found.source, found.catalog, found.listing)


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
    exact: bool = False,
) -> tuple[str, str]:
    """``(text, commit)``: the one file ``filename`` of ``folder``, read with git at ``commit``
    (a release), or without one at the head of the item's repository (the files of a released
    version never change). The folder holds that
    plain file and nothing else but the folders ``beside`` names (a version 2 profile's
    ``assets``, which are never read here), no link and no Git LFS file; at most ``limit`` bytes
    of UTF-8. ``exact`` keeps every byte: line ends stay, and what is not UTF-8 is refused."""
    url = plugin_packages.git_url(item.source)
    rules._require_git(url)
    commit = rules._resolve_head(url) if commit is None else rules._check_commit(commit)
    return read_file(url, commit, folder, filename, limit, beside=beside, exact=exact), commit


def read_file(
    url: str,
    commit: str,
    folder: str,
    filename: str,
    limit: int,
    *,
    beside: frozenset[str],
    exact: bool = False,
) -> str:
    """The text of the one file ``filename`` of ``folder`` of ``url`` at ``commit``, under the rules
    of ``read_payload``."""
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
        if not exact:
            return blob(oid)
        done = rules._run(["git", "-C", look, "unpack-file", oid], timeout=rules.GIT_TIMEOUT)
        if done.returncode != 0:
            raise rules._git_failed(url, done)
        return exact_text(
            (Path(look) / Path((done.stdout or "").strip()).name).read_bytes(), filename
        )


def read_local(
    path: Path, filename: str, limit: int, *, beside: frozenset[str], exact: bool = False
) -> str:
    """The same of the local folder ``path``; no link is followed."""
    with os.scandir(path) as entries:
        others = {e.name: e.is_dir(follow_symlinks=False) for e in entries if e.name != filename}
    try:
        fd = os.open(path / filename, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        fd = -1
    if fd < 0 or any(name not in beside or not folder for name, folder in others.items()):
        if fd >= 0:
            os.close(fd)
        raise ConfigError(f"{path} must hold {filename} and nothing else")
    with os.fdopen(fd, "rb") as file:
        data = file.read(limit + 1)
    if len(data) > limit:
        raise ConfigError(f"{path / filename} is larger than {limit} bytes")
    return exact_text(data, filename) if exact else data.decode("utf-8", "replace")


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
        "display_name": doc.get("display_name"),
    }  # fmt: skip


@in_home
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

    ``text`` is what a person typed: a bare name that two owners use, and a bare former name, are
    refused before anything is read from a repository. Returns ``vt.plugins.change.v1``."""
    progress("resolve", 2.0, "reading the catalog")
    item = find_item(text, sources, command="install", notice=notice)
    chosen = choose(item, version, allow_yanked)
    notice(f"{item.display_name}: {item.entry.label.lower()} ({item.entry.tier})")
    with plugin_readme_store.reading(not dry_run):
        doc = _install_item(
            item, chosen, settings=settings, dry_run=dry_run, notice=notice, progress=progress
        )
        plugin_readme_store.keep_change(doc, notice)
    return {**doc, "display_name": item.display_name}


@in_home
def install_from(typed: str | None, *, dry_run: bool, notice: Notice, **how: Any) -> dict[str, Any]:
    """``plugin_address.install``: the plugin at an address or in a local folder, of any kind, whose
    README is kept with it as ``install`` keeps it."""
    from vector_trading.services import plugin_address

    with plugin_readme_store.reading(not dry_run):
        doc = plugin_address.install(typed, dry_run=dry_run, notice=notice, **how)
        return plugin_readme_store.keep_change(doc, notice)


def _install_item(
    item: Item,
    chosen: CatalogVersion,
    *,
    settings: Settings,
    dry_run: bool,
    notice: Notice,
    progress: Progress,
) -> dict[str, Any]:
    kind = item.entry.kind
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
    if kind in ("profile", "execution-profile"):
        return _store_file(item, chosen, settings=settings, dry_run=dry_run, notice=notice)
    if kind == "dataset":
        from vector_trading.services import plugin_datasets

        return plugin_datasets.install_dataset(
            item, chosen, settings=settings, dry_run=dry_run, notice=notice, progress=progress
        )
    raise ConfigError(f"{item.id} is a {kind} item, which vth cannot install")


def _kind_and_key(plugin: names.Named) -> tuple[str, str]:
    if plugin.package is not None:
        return "python", plugin.package
    return ("js" if plugin.kind == "page" else plugin.kind), plugin.id


def _installed_kind(text: str) -> tuple[str, str]:
    """``(kind, key)`` of what is installed under ``text``, a full id or an exact package name,
    read from this machine only: ``python`` (the distribution name), ``profile``, ``dataset`` or
    ``js`` (the id). A package name that is not installed is ``python``, so its own message says
    so."""
    from vector_trading.services import plugin_manager as pm

    plugin = names.exact(text, lookup.installed())
    if plugin is not None:
        return _kind_and_key(plugin)
    spec = pm._installed_or_none(plugin_packages.dist_name(text))
    if spec is not None:
        return "python", spec.name
    raise ConfigError(f"nothing installed is called {rules._clean(text, 60)}; see vth plugins list")


def _typed_kind(text: str, command: str, notice: Notice) -> tuple[str, str]:
    """``_installed_kind`` of what a person typed for ``vth plugins <command>``."""
    plugin = lookup.typed(text, command, notice=notice)
    return _installed_kind(text) if plugin is None else _kind_and_key(plugin)


def typed_name(text: str, command: str, notice: Notice) -> str:
    """The full id or package name of the installed plugin that ``text`` means, or ``text`` when
    nothing installed has the name: for a question asked before the change."""
    plugin = lookup.typed(text, command, notice=notice)
    return text if plugin is None else plugin.package or plugin.id


def catalog_name(plugin_id: str) -> str:
    """The display name of a plugin whose files came from the catalog, by its full id."""
    from vector_trading.services import plugin_address

    return plugin_address.shown_copy(plugin_id, lookup.FROM_CATALOG)


def shown_installed(kind: str, key: str) -> str:
    """The display name of an installed package (``python``), profile or dataset, by its record."""
    from vector_trading.services import plugin_address

    if kind == "python":
        from vector_trading.services import plugin_manager as pm
        from vector_trading.services.plugin_check import _source

        dist = pm._distribution(key)
        return plugin_packages.shown_name(key, None if dist is None else _source(dist))
    record = _copies_of(kind).record_of(key)
    return plugin_address.shown_copy(key, plugin_address.source_of(record))


def _copies_of(kind: str) -> Any:
    """The module that installs the plugins of a kind of plain files that is no page."""
    from vector_trading.services import plugin_datasets, plugin_exec_profiles, plugin_profiles

    files = {"profile": plugin_profiles, "execution-profile": plugin_exec_profiles}
    return files.get(kind, plugin_datasets)


def _store_file(item: Item, chosen: CatalogVersion, **how: Any) -> dict[str, Any]:
    """The install of a market or an execution profile."""
    doc: dict[str, Any] = _copies_of(item.entry.kind).install_profile(item, chosen, **how)
    return doc


@in_home
def update(
    text: str,
    version: str | None,
    *,
    settings: Settings,
    commit: str | None = None,
    allow_yanked: bool = False,
    accept_changes: bool = False,
    notice: Notice,
    progress: Progress,
    sources: Sequence[PluginSource] | None = None,
) -> dict[str, Any]:
    """Update what is installed under ``text`` to the catalog's latest or ``version``. A plugin
    whose id is a former one of a line of the catalog is refused (``names.renamed_text``), and a
    chat harness that asks for more than the installed one without ``accept_changes``."""
    kind, key = _typed_kind(text, "update", notice)
    renamed = lookup.renamed(plugin_packages.identity(key).id if kind == "python" else key)
    if renamed is not None:
        raise ConfigError(renamed)
    with plugin_readme_store.reading():
        doc = _update(
            kind, key, version, settings=settings, commit=commit, allow_yanked=allow_yanked,
            accept_changes=accept_changes, notice=notice, progress=progress, sources=sources,
        )  # fmt: skip
        plugin_readme_store.keep_change(doc, notice)
    return doc if kind == "js" else {**doc, "display_name": shown_installed(kind, key)}


def _update(
    kind: str,
    key: str,
    version: str | None,
    *,
    settings: Settings,
    commit: str | None,
    allow_yanked: bool,
    accept_changes: bool,
    notice: Notice,
    progress: Progress,
    sources: Sequence[PluginSource] | None,
) -> dict[str, Any]:
    if kind == "python":
        return plugin_packages.update_package(
            key, version=version, commit=commit, allow_yanked=allow_yanked,
            accept_changes=accept_changes, notice=notice, progress=progress, sources=sources,
        )  # fmt: skip
    if kind == "js":
        from vector_trading.services import plugin_js_update

        doc = plugin_js_update.js_update(
            key, to=version, accept_changes=False, notice=notice, progress=progress,
            emit=lambda _doc: None, sources=sources, commit=commit, allow_yanked=allow_yanked,
        )  # fmt: skip
        return _change_doc(doc)
    from vector_trading.services import plugin_address, plugin_datasets

    record = _copies_of(kind).record_of(key)
    if record is not None and record.get("pinned") and version is None:
        raise ConfigError(
            f"{shown_installed(kind, key)} is pinned at {record['version']}: run vth plugins unpin "
            f"{key}, or name the version with --version"
        )
    if record is not None and plugin_address.source_of(record)["kind"] != "catalog":
        return _update_copy(
            kind, key, record, version=version, commit=commit, allow_yanked=allow_yanked,
            settings=settings, notice=notice, progress=progress,
        )  # fmt: skip
    if commit is not None:
        raise ConfigError("--commit works only for a plugin installed from a git URL")
    item = find_item(key, sources)
    chosen = choose(item, version, allow_yanked)
    if kind in ("profile", "execution-profile"):
        return _store_file(
            item, chosen, settings=settings, dry_run=False, notice=notice, action="update"
        )
    return plugin_datasets.install_dataset(
        item, chosen, settings=settings, dry_run=False, notice=notice, progress=progress,
        action="update",
    )  # fmt: skip


def _update_copy(
    kind: str,
    plugin_id: str,
    record: dict[str, Any],
    *,
    version: str | None,
    commit: str | None,
    allow_yanked: bool,
    settings: Settings,
    notice: Notice,
    progress: Progress,
) -> dict[str, Any]:
    """``vth plugins update`` of a profile or a dataset whose ``record`` names an address or a
    folder."""
    from vector_trading.services import plugin_address
    from vector_trading.services import plugin_manager as pm
    from vector_trading.services.plugin_profiles import _doc, _state

    with pm._locked():
        found = plugin_address.follow(
            plugin_address.source_of(record), shown=plugin_id, installed=str(record["version"]),
            at=record.get("commit"), version=version, commit=commit, allow_yanked=allow_yanked,
            notice=notice, progress=progress,
        )  # fmt: skip
        if found is None:
            state = _state(record)
            return _doc("update", plugin_id, state, state, "unchanged")
        if plugin_address.KINDS.get(found.shape) != kind:
            raise ConfigError(f"{found.where} holds a {found.shape}, not a {kind}")
        plugin_address.announce(found, plugin_id, notice)
        return plugin_address.place(
            "update", found, plugin_id, settings=settings, dry_run=False, notice=notice,
            progress=progress,
        )  # fmt: skip


@in_home
def remove(text: str, *, settings: Settings, notice: Notice, progress: Progress) -> dict[str, Any]:
    """Remove what is installed under ``text``; reads no catalog and sends nothing."""
    kind, key = _typed_kind(text, "remove", notice)
    if kind == "js":
        from vector_trading.services import plugin_js_versions

        return _change_doc(plugin_js_versions.js_remove(key, notice=notice, progress=progress))
    from vector_trading.services import plugin_datasets
    from vector_trading.services import plugin_manager as pm

    shown = shown_installed(kind, key)
    known = names.exact(key, lookup.installed())
    if kind == "python":
        doc = pm.remove(key, notice=notice, progress=progress)
    elif kind in ("profile", "execution-profile"):
        doc = _copies_of(kind).remove_profile(key, settings=settings, notice=notice)
    else:
        doc = plugin_datasets.remove_dataset(key, settings=settings, notice=notice)
    if known is not None:
        plugin_readme_store.forget(known.kind, known.owner, known.name)
    return {**doc, "display_name": shown}


@in_home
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
    kind, key = _typed_kind(text, "unpin" if unpin else "pin", notice)
    if kind == "js":
        from vector_trading.services import plugin_js_versions

        if unpin:
            doc = plugin_js_versions.js_unpin(key, notice=notice, progress=progress)
        else:
            doc = plugin_js_versions.js_pin(key, version, notice=notice, progress=progress)
        return _change_doc(doc)
    result: dict[str, Any]
    if kind == "python" and unpin:
        result = plugin_packages.unpin_package(key, notice=notice)
    elif kind == "python":
        result = plugin_packages.pin_package(key, version, notice=notice)
    else:
        result = _copies_of(kind).pin_record(key, version, pinned=not unpin, notice=notice)
    return {**result, "display_name": shown_installed(kind, key)}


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
