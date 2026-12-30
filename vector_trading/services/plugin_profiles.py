"""Market profiles from the catalog (Spec 41 section 17.3, Spec 37 CCR-37-15, Spec 07 note).

A profile install runs no code and sends nothing after the catalog read and the git read of the
version's ``profile.yaml``. The file in the ``src/`` of a release (``schema: vth.profile.v2``)
states its version and holds the setup object under ``profile``. A file in a version folder is one
of two: with ``schema: vth.profile.v1`` it holds the ``MarketProfile`` setup object of Spec 07 under
``profile`` (kind ``spot``, ``stock`` or ``future``, self-contained), with its markdown description,
change log and assets; without a schema it is the setup object itself, of kind ``spot`` only
(``profile_file.parse_profile_file``). The core's own loader (``profiles.validate_yaml``, the one
behind ``vth profiles validate``) must accept the setup object. The install writes it to
``<profiles_dir>/<market_id>.yaml`` and nothing else, with a first comment line that names where it
came from, and keeps its record in ``~/.vector-trading/plugins/profile/<market_id>.json``
(``records_dir``; a record in the former ``plugins/profiles/`` folder is still read until ``vth
plugins migrate`` moves it). Only an official item takes the ``market_id`` of a built-in or of a
profile that left the core, and only the one its name says (``equitysi/vn-stock-hose`` takes
``vn_stock_hose``); its file then wins over the core's. A file that vth did not install from this
item is never written over. Nothing is written when a check fails. A dry run (the review of a
change) gives the path and the text of the file, and the install writes those bytes.

``remove`` deletes only the file vth installed, and only while it is what vth wrote.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from vector_trading.errors import ConfigError
from vector_trading.extensions.catalog import CatalogVersion
from vector_trading.extensions.profile_file import ProfileFile, parse_profile_file
from vector_trading.extensions.release import in_src, other_version
from vector_trading.services import profiles
from vector_trading.services.settings import Settings

if TYPE_CHECKING:
    from collections.abc import Callable

    from vector_trading.services.plugin_install import Item

__all__ = [
    "PROFILE_BYTES",
    "former_records_dir",
    "install_profile",
    "origin_of",
    "pin_record",
    "place_profile",
    "record_of",
    "records_dir",
    "remove_profile",
]

#: The largest ``profile.yaml`` a catalog version may hold (the text cap of a catalog read).
PROFILE_BYTES = 20_000
RECORD_SCHEMA = "vt.plugins.profile.v1"
_MARKET = re.compile(r"[a-z0-9_]{1,48}")


def records_dir() -> Path:
    """Where install records are written: the folder of the ``profile`` kind."""
    return Path.home() / ".vector-trading" / "plugins" / "profile"


def former_records_dir() -> Path:
    """The folder of the records written before the kinds were renamed; read, never written."""
    return Path.home() / ".vector-trading" / "plugins" / "profiles"


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    scratch = path.with_name(f".{path.name}.tmp")
    scratch.write_bytes(data)
    os.replace(scratch, path)


def _record_paths() -> list[Path]:
    """The record files, sorted by name: a file of ``records_dir`` hides the one of the same name
    in the former folder."""
    found: dict[str, Path] = {}
    for folder in (former_records_dir(), records_dir()):
        for path in folder.glob("*.json") if folder.is_dir() else []:
            found[path.name] = path
    return [found[name] for name in sorted(found)]


def _save(market_id: str, record: dict[str, Any]) -> None:
    """Write the record to ``records_dir`` and drop a copy left in the former folder."""
    _write(records_dir() / f"{market_id}.json", json.dumps(record, indent=1).encode("utf-8"))
    (former_records_dir() / f"{market_id}.json").unlink(missing_ok=True)


def _records() -> list[dict[str, Any]]:
    out = []
    for path in _record_paths():
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if (
            isinstance(record, dict)
            and record.get("schema") == RECORD_SCHEMA
            and isinstance(record.get("market_id"), str)
            and _MARKET.fullmatch(record["market_id"])
            and path.stem == record["market_id"]
        ):
            out.append(record)
    return out


def record_of(item_id: str) -> dict[str, Any] | None:
    """The record of the profile installed from ``item_id`` (``owner/name``), or ``None``."""
    return next((r for r in _records() if r.get("id") == item_id), None)


def origin_of(path: Path) -> str | None:
    """``community:<id>`` for a file in the profiles folder that vth installed, else ``None``."""
    for record in _records():
        if record.get("file") == path.name:
            return f"community:{record.get('id')}"
    return None


def _builtin_ids() -> set[str]:
    """The ids that only an official profile may take: the core's own and those that left it."""
    here = {pid for pid, f in profiles.profile_files(None).items() if f.builtin}
    return here | set(profiles.MOVED_PROFILES)


def _may_replace(market_id: str, item_id: str, source: dict[str, Any]) -> bool:
    """Whether ``item_id`` from ``source`` may take the id of the built-in ``market_id``: it is
    official (``names.is_official``) and the id is its name with ``-`` read as ``_``."""
    from vector_trading.services import plugin_address
    from vector_trading.services.plugin_sources import lookup

    owner, _, name = item_id.partition("/")
    where = plugin_address.source_of({"source": source})
    return name.replace("-", "_") == market_id and lookup.official(owner, where)


def _validate(
    found: ProfileFile, item_id: str, source: dict[str, Any], settings: Settings
) -> tuple[str, str]:
    """``(market_id, setup)`` after every check: ``setup`` is the YAML of the setup object the
    profiles folder gets. ``ConfigError`` with the problems when one fails."""
    checked = profiles.validate_yaml(found.setup, settings)
    if not checked["valid"]:
        raise ConfigError("the profile does not load: " + "; ".join(checked["problems"])[:500])
    if checked.get("kind") != found.kind:
        raise ConfigError(f"the profile loads as kind {checked.get('kind')}, not {found.kind}")
    market_id = found.market_id
    if market_id in _builtin_ids() and not _may_replace(market_id, item_id, source):
        if market_id in profiles.MOVED_PROFILES:
            owner = profiles.MOVED_PROFILES[market_id]
            raise ConfigError(f"{market_id} belongs to the official profile {owner}")
        raise ConfigError(
            f"{market_id} is the id of a built-in profile; only the official profile "
            f"equitysi/{market_id.replace('_', '-')} can replace it"
        )
    return market_id, found.setup


def _doc(
    action: str, name: str, before: Any, after: Any, status: str, manifest: Any = None
) -> dict[str, Any]:
    return {
        "action": action, "name": name, "before": before, "after": after, "status": status,
        "error": None, "restart_required": False, "manifest": manifest,
    }  # fmt: skip


def _state(record: dict[str, Any] | None) -> dict[str, Any] | None:
    if record is None:
        return None
    return {"version": record["version"], "commit": record.get("commit")}


def install_profile(
    item: Item,
    chosen: CatalogVersion,
    *,
    settings: Settings,
    dry_run: bool,
    notice: Callable[[str], None],
    action: str = "install",
) -> dict[str, Any]:
    """Copy the validated ``profile.yaml`` of ``chosen`` to the profiles folder."""
    from vector_trading.services.plugin_install import read_payload

    if chosen.built_in is not None:
        raise ConfigError(f"{item.id} is built in ({chosen.built_in}): there is nothing to install")
    if chosen.folder is None:
        raise ConfigError(f"{item.id} {chosen.version} has no folder")
    src = in_src(chosen.folder)
    text, commit = read_payload(
        item, chosen.folder, "profile.yaml", PROFILE_BYTES,
        beside=frozenset() if src else frozenset({"assets"}), commit=chosen.commit,
    )  # fmt: skip
    return place_profile(
        item.id, chosen.version, commit, text, src=src,
        source={"id": item.source.id, "url": item.source.url}, settings=settings, dry_run=dry_run,
        notice=notice, action=action,
    )  # fmt: skip


def _written(
    item_id: str, version: str, commit: str | None, setup: str, target: Path
) -> tuple[bytes, dict[str, Any]]:
    """``(data, shown)``: the bytes an install writes to ``target``, and what its review says of
    them (CCR-41-33), ``path`` and ``text``. Both come from here, so what is written is what was
    reviewed. The review shows the file whole, so a longer one than ``PROFILE_BYTES`` is refused."""
    text = f"# installed from {item_id} {version} {commit or 'folder'}\n{setup}"
    data = text.encode()
    if len(data) > PROFILE_BYTES:
        raise ConfigError(
            f"{target.name} would hold {len(data)} bytes; a profile holds at most "
            f"{PROFILE_BYTES} bytes"
        )
    return data, {"path": str(target), "text": text}


def place_profile(
    item_id: str,
    version: str,
    commit: str | None,
    text: str,
    *,
    src: bool,
    source: dict[str, Any],
    settings: Settings,
    dry_run: bool,
    notice: Callable[[str], None],
    action: str = "install",
) -> dict[str, Any]:
    """Check the ``profile.yaml`` ``text`` of ``version`` and write its setup object to the profiles
    folder. ``src`` says it is the file of a ``src/`` folder, which states its version; ``source``
    is what the record says of where it came from (``commit`` is ``None`` for a local folder)."""
    found = parse_profile_file(text, src=src)
    if src and found.version != version:
        raise other_version(item_id, version, str(commit), found.version)
    market_id, setup = _validate(found, item_id, source, settings)
    target = settings.profiles_dir / f"{market_id}.yaml"
    mine = record_of(item_id)
    held = profiles.profile_files(settings).get(market_id)
    if held is not None and not held.builtin and (mine is None or held.path.name != target.name):
        raise ConfigError(
            f"the profiles folder already holds {market_id} ({held.path.name}), which vth did not "
            f"install from {item_id}; nothing was written"
        )
    if os.path.lexists(target) and (mine is None or mine.get("file") != target.name):
        raise ConfigError(
            f"the profiles folder already holds a file {target.name}, which vth did not install "
            f"from {item_id}; nothing was written"
        )
    if (
        mine is not None
        and target.is_file()
        and hashlib.sha256(target.read_bytes()).hexdigest() != mine.get("sha256")
    ):
        raise ConfigError(
            f"{target.name} was changed after vth installed it; nothing was written. Move your "
            f"copy away first if you want the one of {item_id}"
        )
    other = next((r for r in _records() if r["market_id"] == market_id), None)
    if other is not None and other.get("id") != item_id:
        raise ConfigError(
            f"{market_id} was installed from {other.get('id')}; remove that first: nothing was "
            "written"
        )
    manifest = {"kind": "profile", "market_id": market_id, "file": target.name}
    before = _state(mine)
    after = {"version": version, "commit": commit}
    notice(f"{item_id} {version}: market profile {market_id}")
    notice(f"writes: {target}")
    data, shown = _written(item_id, version, commit, setup, target)
    if dry_run:
        return _doc(action, item_id, before, after, "dry_run", {**manifest, **shown})
    if (
        mine is not None
        and mine.get("version") == version
        and mine.get("source") == source
        and (commit is not None or hashlib.sha256(data).hexdigest() == mine.get("sha256"))
        and target.is_file()  # what it holds is what vth wrote: checked above
    ):
        return _doc(action, item_id, before, before, "unchanged", manifest)
    _write(target, data)
    record = {
        "schema": RECORD_SCHEMA, "id": item_id, "version": version, "commit": commit,
        "source": source, "market_id": market_id,
        "file": target.name, "sha256": hashlib.sha256(data).hexdigest(),
        "pinned": bool(mine and mine.get("pinned")),
        "installed_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }  # fmt: skip
    _save(market_id, record)
    notice(f"{market_id}: installed; check it with vth profiles validate {market_id}")
    return _doc(action, item_id, before, after, "changed", manifest)


def remove_profile(
    item_id: str, *, settings: Settings, notice: Callable[[str], None]
) -> dict[str, Any]:
    """Delete the file vth installed from ``item_id``, and its record; any other file stays."""
    record = record_of(item_id)
    if record is None:
        raise ConfigError(f"no profile was installed from {item_id}")
    target = settings.profiles_dir / str(record["file"])
    before = _state(record)
    if target.is_file():
        if hashlib.sha256(target.read_bytes()).hexdigest() != record.get("sha256"):
            raise ConfigError(
                f"{target.name} was changed after vth installed it; nothing was removed. Delete it "
                "by hand if you no longer want it"
            )
        target.unlink()
    for folder in (records_dir(), former_records_dir()):
        (folder / f"{record['market_id']}.json").unlink(missing_ok=True)
    notice(f"{item_id}: removed {target.name}")
    return _doc("remove", item_id, before, None, "changed")


def pin_record(
    item_id: str, version: str | None, *, pinned: bool, notice: Callable[[str], None]
) -> dict[str, Any]:
    """Pin or unpin an installed profile in its record: ``update`` then needs ``--version``."""
    record = record_of(item_id)
    if record is None:
        raise ConfigError(f"no profile was installed from {item_id}")
    if version is not None and version != record["version"]:
        raise ConfigError(f"{item_id} {record['version']} is installed, not {version[:64]}")
    state = _state(record)
    action = "pin" if pinned else "unpin"
    if bool(record.get("pinned")) == pinned:
        return _doc(action, item_id, state, state, "unchanged")
    record["pinned"] = pinned
    _save(str(record["market_id"]), record)
    notice(f"{item_id}: " + (f"pinned at {record['version']}" if pinned else "unpinned"))
    return _doc(action, item_id, state, state, "changed")
