"""Market profiles from the catalog (Spec 41 section 17.3, Spec 37 CCR-37-15, Spec 07 note).

A profile install runs no code and sends nothing after the catalog read and the git read of the
version's ``profile.yaml``. Only the simplest supported profile is taken: a self-contained
``kind: spot`` mapping with no ``extends`` and none of the stock or future fields
(``entry.check_profile_text``), which the core's own loader (``profiles.validate_yaml``, the one
behind ``vth profiles validate``) then accepts. The install writes
``<profiles_dir>/<market_id>.yaml`` and nothing else, with a first comment line that names where it
came from, and keeps its record in
``~/.vector-trading/plugins/profiles/<market_id>.json``. It refuses a built-in's ``market_id`` and a
user file of that id that vth did not install from this item. Nothing is written when a check fails.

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
from vector_trading.extensions.entry import check_profile_text
from vector_trading.services import profiles
from vector_trading.services.settings import Settings

if TYPE_CHECKING:
    from collections.abc import Callable

    from vector_trading.services.plugin_install import Item

__all__ = [
    "PROFILE_BYTES",
    "install_profile",
    "origin_of",
    "pin_record",
    "record_of",
    "records_dir",
    "remove_profile",
]

#: The largest ``profile.yaml`` a catalog version may hold (the text cap of a catalog read).
PROFILE_BYTES = 20_000
RECORD_SCHEMA = "vt.plugins.profile.v1"
_MARKET = re.compile(r"[a-z0-9_]{1,48}")


def records_dir() -> Path:
    return Path.home() / ".vector-trading" / "plugins" / "profiles"


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    scratch = path.with_name(f".{path.name}.tmp")
    scratch.write_bytes(data)
    os.replace(scratch, path)


def _records() -> list[dict[str, Any]]:
    folder = records_dir()
    out = []
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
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
    return {pid for pid, f in profiles.profile_files(None).items() if f.builtin}


def validate(text: str, settings: Settings) -> str:
    """The ``market_id`` of a catalog profile, after every check; ``ConfigError`` with the
    problems when one fails."""
    market_id = check_profile_text(text)
    checked = profiles.validate_yaml(text, settings)
    if not checked["valid"]:
        raise ConfigError("the profile does not load: " + "; ".join(checked["problems"])[:500])
    if checked.get("kind") != "spot":
        raise ConfigError("a catalog profile is kind spot")
    if market_id in _builtin_ids():
        raise ConfigError(
            f"{market_id} is the id of a built-in profile; a catalog profile cannot replace it"
        )
    return market_id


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
    text, commit = read_payload(item, chosen.folder, "profile.yaml", PROFILE_BYTES)
    market_id = validate(text, settings)
    target = settings.profiles_dir / f"{market_id}.yaml"
    mine = record_of(item.id)
    held = profiles.profile_files(settings).get(market_id)
    if held is not None and not held.builtin and (mine is None or held.path.name != target.name):
        raise ConfigError(
            f"the profiles folder already holds {market_id} ({held.path.name}), which vth did not "
            f"install from {item.id}; nothing was written"
        )
    if (
        mine is not None
        and target.is_file()
        and hashlib.sha256(target.read_bytes()).hexdigest() != mine.get("sha256")
    ):
        raise ConfigError(
            f"{target.name} was changed after vth installed it; nothing was written. Move your "
            "copy away first if you want the catalog's"
        )
    other = next((r for r in _records() if r["market_id"] == market_id), None)
    if other is not None and other.get("id") != item.id:
        raise ConfigError(
            f"{market_id} was installed from {other.get('id')}; remove that first: nothing was "
            "written"
        )
    manifest = {"kind": "profile", "market_id": market_id, "file": target.name}
    before = _state(mine)
    after = {"version": chosen.version, "commit": commit}
    notice(f"{item.id} {chosen.version}: market profile {market_id}")
    notice(f"writes: {target}")
    if dry_run:
        return _doc(action, item.id, before, after, "dry_run", manifest)
    content = f"# installed from {item.id} {chosen.version} {commit}\n{text}"
    if (
        mine is not None
        and mine.get("version") == chosen.version
        and target.is_file()
        and hashlib.sha256(target.read_bytes()).hexdigest() == mine.get("sha256")
    ):
        return _doc(action, item.id, before, before, "unchanged", manifest)
    data = content.encode("utf-8")
    _write(target, data)
    record = {
        "schema": RECORD_SCHEMA, "id": item.id, "version": chosen.version, "commit": commit,
        "source": {"id": item.source.id, "url": item.source.url}, "market_id": market_id,
        "file": target.name, "sha256": hashlib.sha256(data).hexdigest(),
        "pinned": bool(mine and mine.get("pinned")),
        "installed_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }  # fmt: skip
    _write(records_dir() / f"{market_id}.json", json.dumps(record, indent=1).encode("utf-8"))
    notice(f"{market_id}: installed; check it with vth profiles validate {market_id}")
    return _doc(action, item.id, before, after, "changed", manifest)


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
    (records_dir() / f"{record['market_id']}.json").unlink(missing_ok=True)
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
    _write(records_dir() / f"{record['market_id']}.json", json.dumps(record, indent=1).encode())
    notice(f"{item_id}: " + (f"pinned at {record['version']}" if pinned else "unpinned"))
    return _doc(action, item_id, state, state, "changed")
