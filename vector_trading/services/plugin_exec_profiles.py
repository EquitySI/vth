"""Execution profiles from the catalog, an address or a folder (Spec 44 section 7, Spec 37).

An install reads one file, ``src/execution-profile.yaml``, at the commit of the release, and stores
it under ``<home>/execution-profiles/<owner>/<name>/`` as ``vth exec profiles save`` stores an own
one (``services/execution/profiles/store.py``, which holds the one rule: a stored version never
changes). It runs no code, asks no other host and needs no restart. An update stores the new version
beside the old ones and changes no choice of an account or a strategy.

The plugin is **at** the version it is pinned at, else at the highest one that is stored: what the
list and the page call installed. A pinned one that goes to a version by its number stays pinned.
``remove_profile`` removes every version of the plugin. The functions have the names and the
arguments of ``plugin_profiles``, which does the same for market profiles, so ``plugin_install``
calls either."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from vector_trading.errors import ConfigError
from vector_trading.extensions.catalog import CatalogVersion
from vector_trading.extensions.execution_profile_file import (
    FILENAME,
    parse_execution_profile_file,
)
from vector_trading.extensions.release import other_version
from vector_trading.services.execution.profiles import store, words
from vector_trading.services.execution.profiles.read import MAX_BYTES
from vector_trading.services.settings import Settings

if TYPE_CHECKING:
    from vector_trading.services.plugin_address import Found
    from vector_trading.services.plugin_install import Item

__all__ = [
    "KIND",
    "facts_at",
    "install_profile",
    "pin_record",
    "place_found",
    "place_profile",
    "record_at",
    "record_of",
    "records",
    "remove_profile",
    "remove_stored",
    "versions_of",
]

KIND = "execution-profile"


def _split(item_id: str) -> tuple[str, str]:
    """``(owner, name)`` of a plugin id; the owner of the own profiles is none of a plugin."""
    owner, name, _version = store.split(item_id)
    if owner is None or owner == store.LOCAL:
        raise ConfigError(
            f"{item_id[:80]} is no id of a plugin: the owner {store.LOCAL} is for the execution "
            "profiles you save yourself"
        )
    return owner, name


def _parts(item_id: str) -> tuple[str, str] | None:
    try:
        return _split(item_id)
    except ConfigError:
        return None


# ---------------------------------------------------------------------- what is installed


def record_at(item_id: str, version: str) -> dict[str, Any] | None:
    """The record of one stored version of the plugin, or ``None``."""
    parts = _parts(item_id)
    held = None if parts is None else store.stored(None, *parts, version)
    if held is None:
        return None
    return {
        "id": held.id, "version": held.version, "commit": held.commit,
        "source": dict(held.source) or None, "sha256": held.sha256,
        "installed_at": held.stored_at, "pinned": False,
    }  # fmt: skip


def versions_of(item_id: str) -> list[str]:
    """The stored versions, first the one the plugin is at, then the newest first."""
    parts = _parts(item_id)
    if parts is None:
        return []
    found = store.versions(None, *parts)
    at = store.current(None, *parts)
    return [version for version in (at, *(v for v in found if v != at)) if version is not None]


def record_of(item_id: str) -> dict[str, Any] | None:
    """The record of the version the plugin is at, or ``None`` when none is stored."""
    found = versions_of(item_id)
    record = record_at(item_id, found[0]) if found else None
    if record is not None:
        record["pinned"] = store.pinned(None, *_split(item_id)) is not None
    return record


def records() -> list[dict[str, Any]]:
    """One record for each execution profile that a plugin brought, sorted by id."""
    return [found for plugin_id in store.plugins(None) if (found := record_of(plugin_id))]


def facts_at(item_id: str, version: str) -> dict[str, Any] | None:
    """The key ``execution_profile`` of the page of a stored version: ``None`` when its file is
    missing, was changed or breaks a rule. No host is asked."""
    parts = _parts(item_id)
    if parts is None:
        return None
    try:
        return words.document(store.load(None, *parts, version)[1])
    except ConfigError:
        return None


# ---------------------------------------------------------------------- installing


def install_profile(
    item: Item,
    chosen: CatalogVersion,
    *,
    settings: Settings,
    dry_run: bool,
    notice: Callable[[str], None],
    action: str = "install",
) -> dict[str, Any]:
    """Store the ``execution-profile.yaml`` of ``chosen``, read at the commit of its release."""
    from vector_trading.services.plugin_install import read_payload

    _split(item.id)
    if chosen.folder is None or chosen.commit is None:
        raise ConfigError(f"{item.id} {chosen.version} names no commit of its files")
    text, commit = read_payload(
        item, chosen.folder, FILENAME, MAX_BYTES, commit=chosen.commit, exact=True
    )
    return place_profile(
        item.id, chosen.version, commit, text,
        source={"id": item.source.id, "url": item.source.url}, settings=settings, dry_run=dry_run,
        notice=notice, action=action,
    )  # fmt: skip


def place_found(
    action: str,
    found: Found,
    plugin_id: str,
    *,
    settings: Settings,
    dry_run: bool,
    notice: Callable[[str], None],
) -> dict[str, Any]:
    """Store the file of the plugin ``found`` at an address or in a local folder."""
    from vector_trading.services import plugin_install

    read: dict[str, Any] = {"beside": frozenset(), "exact": True}
    if found.url is None:
        text = plugin_install.read_local(found.folder, FILENAME, MAX_BYTES, **read)
    else:
        text = plugin_install.read_file(
            found.url, str(found.commit), found.payload, FILENAME, MAX_BYTES, **read
        )
    return place_profile(
        plugin_id, str(found.version), found.commit, text, source=found.source,
        settings=settings, dry_run=dry_run, notice=notice, action=action,
    )  # fmt: skip


def place_profile(
    item_id: str,
    version: str,
    commit: str | None,
    text: str,
    *,
    source: dict[str, Any],
    settings: Settings,
    dry_run: bool,
    notice: Callable[[str], None],
    action: str = "install",
) -> dict[str, Any]:
    """Check the file ``text`` of ``version`` and store it beside the versions that are here."""
    from vector_trading.services.plugin_profiles import _doc, _state

    owner, name = _split(item_id)
    found = parse_execution_profile_file(text, name=name)
    if found.version != version:
        raise other_version(item_id, version, str(commit), found.version)
    with store.within(settings):
        before = _state(record_of(item_id))
        beside = [held for held in versions_of(item_id) if held != version]
        record, _profile, changes = store.publish(
            settings, owner, text.encode("utf-8"), source=source, commit=commit, dry_run=dry_run
        )
        moves = store.pinned(settings, owner, name) not in (None, version)
        if moves and not dry_run:  # a pinned plugin goes only to a version that was named
            store.set_pin(settings, owner, name, version)
    notice(f"{item_id} {version}: execution profile")
    notice(f"writes: {record.path}")
    manifest: dict[str, Any] = {"kind": KIND, "file": FILENAME}
    after = {"version": version, "commit": commit}
    if dry_run:
        shown = {**manifest, "path": str(record.path), "text": text}
        return _doc(action, item_id, before, after, "dry_run", shown)
    if not changes and not moves:
        notice(f"{item_id} {version} is stored already with this content")
        return _doc(action, item_id, before, before, "unchanged", manifest)
    if moves:
        notice(f"{item_id}: the pin moves to {version}")
    if beside:
        notice(f"{version} stands beside {', '.join(beside)}; no choice of a version changes")
    notice(f"read its rules with: vth exec profiles show {item_id}@{version}")
    return _doc(action, item_id, before, after, "changed", manifest)


# ---------------------------------------------------------------------- removing and pinning


def remove_stored(settings: Settings, owner: str, name: str, version: str | None) -> list[str]:
    """Remove one stored version of an own profile or of a plugin's, or all of them without one,
    with the README that was kept for it. The versions that were removed."""
    from vector_trading.services import plugin_readme_store

    gone = store.discard(settings, owner, name, version)
    if owner != store.LOCAL:
        for found in gone:
            plugin_readme_store.forget(KIND, owner, name, found)
    return gone


def remove_profile(
    item_id: str, *, settings: Settings, notice: Callable[[str], None]
) -> dict[str, Any]:
    """Remove every version of the plugin. What uses one is named, and its next order is refused:
    no other version takes its place."""
    from vector_trading.services.plugin_profiles import _doc, _state

    owner, name = _split(item_id)
    with store.within(settings):
        before = _state(record_of(item_id))
        if before is None:
            raise ConfigError(f"no execution profile was installed from {item_id}")
        for use in store.uses(settings, owner, name):
            notice(
                f"the {use.kind} {use.name} uses {item_id}@{use.version}: its next order is refused"
            )
        gone = store.discard(settings, owner, name, None)
    notice(f"{item_id}: removed {', '.join(gone)}")
    return _doc("remove", item_id, before, None, "changed")


def pin_record(
    item_id: str, version: str | None, *, pinned: bool, notice: Callable[[str], None]
) -> dict[str, Any]:
    """Hold the plugin at a stored version (the one it is at without ``version``), or take the pin
    off: ``update`` then needs ``--version``. No stored version changes."""
    from vector_trading.services.plugin_profiles import _doc, _state

    record = record_of(item_id)
    if record is None:
        raise ConfigError(f"no execution profile was installed from {item_id}")
    owner, name = _split(item_id)
    held = versions_of(item_id)
    if version is not None and version not in held:
        raise ConfigError(f"{item_id} {', '.join(held)} is installed, not {version[:64]}")
    action = "pin" if pinned else "unpin"
    before, wanted = _state(record), (version or held[0]) if pinned else None
    if store.pinned(None, owner, name) == wanted:
        return _doc(action, item_id, before, before, "unchanged")
    store.set_pin(None, owner, name, wanted)
    notice(f"{item_id}: " + (f"pinned at {wanted}" if wanted else "unpinned"))
    return _doc(action, item_id, before, _state(record_of(item_id)), "changed")
