"""What the JS plugins on this machine are: the installed ones and the kept dry runs.

Read-only except for the one small review file a dry run keeps (Spec 41 section 9.3). Nothing
here runs plugin code or touches the network.
"""

from __future__ import annotations

import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.extensions.manifest import JsPluginManifest, parse_js_manifest
from vector_trading.services.plugin_check import _strip_url
from vector_trading.services.plugin_sources import _clean

__all__ = ["js_list"]

MAX_BYTES = 5 * 1024 * 1024
MANIFEST = "vth-plugin.json"
RECORD = "install.json"

_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")
_DIRECTORY = re.compile(r"[0-9a-f]{40}|folder")


def _pm() -> ModuleType:
    from vector_trading.services import plugin_manager

    return plugin_manager


def _root() -> Path:
    return Path.home() / ".vector-trading" / "plugins-js"


# ---------------------------------------------------------------------- what is installed


def _read_record(base: Path) -> dict[str, Any] | None:
    try:
        record = json.loads((base / RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    ok = isinstance(record, dict) and _DIRECTORY.fullmatch(str(record.get("dir", "")))
    return record if ok and isinstance(record.get("source"), dict) else None


def _load(name: str) -> tuple[dict[str, Any], JsPluginManifest]:
    """The record and the checked manifest of an installed plugin; raises when either is bad."""
    base = _root() / name
    record = _read_record(base)
    if record is None:
        raise ConfigError(f"{RECORD} is missing or not valid")
    folder = base / record["dir"]
    if folder.is_symlink() or (folder / MANIFEST).is_symlink():
        raise ConfigError("a plugin file is a symbolic link")
    manifest = parse_js_manifest((folder / MANIFEST).read_text(encoding="utf-8"))
    if manifest.name != name:
        raise ConfigError(f"its manifest names '{manifest.name}'")
    entry = folder / manifest.entry
    if entry.is_symlink() or not entry.is_file():
        raise ConfigError(f"the entry file {manifest.entry} is gone")
    return record, manifest


def _item(name: str) -> dict[str, Any]:
    """One installed plugin as ``vt.plugins.js.list.v1`` shows it."""
    item: dict[str, Any] = {
        "name": name, "title": None, "version": None, "commit": None, "source": None,
        "entry": None, "icon": None, "host_api": None, "permissions": [], "connect": [],
        "sends": None, "status": "broken", "error": None,
    }  # fmt: skip
    try:
        record, manifest = _load(name)
    except (OSError, ValueError, ConfigError) as error:
        return {**item, "error": _clean(f"{type(error).__name__}: {error}")}
    commit = record["dir"] if record["dir"] != "folder" else None
    source = {k: v for k, v in record["source"].items() if k in ("kind", "url", "folder", "path")}
    if "url" in source:
        source = {**source, "url": _strip_url(str(source["url"])), "commit": commit}
    shown = manifest.to_dict()
    for key in ("title", "version", "entry", "icon", "host_api", "permissions", "connect", "sends"):
        item[key] = shown[key]
    return {**item, "commit": commit, "source": source, "status": "ok"}


def _state(name: str) -> dict[str, Any] | None:
    """``before`` or ``after`` of a change: ``{"version", "commit"}``, or ``None``."""
    try:
        record, manifest = _load(name)
    except (OSError, ValueError, ConfigError):
        return None
    return {
        "version": manifest.version,
        "commit": None if record["dir"] == "folder" else record["dir"],
    }


def _manifest_of(name: str) -> dict[str, Any] | None:
    try:
        return _load(name)[1].to_dict()
    except (OSError, ValueError, ConfigError):
        return None


_EPOCH = "1970-01-01T00:00:00Z"
_COMMIT = re.compile(r"[0-9a-f]{40}")


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _source_of(source: object) -> dict[str, Any]:
    """``JsPluginSource``: ``{kind: "git", url, folder}`` or ``{kind: "path", path}``; a user and
    password are removed from the URL."""
    if isinstance(source, dict) and source.get("kind") == "git":
        return {
            "kind": "git",
            "url": _strip_url(str(source.get("url", ""))),
            "folder": str(source.get("folder", "")),
        }
    path = source.get("path", "") if isinstance(source, dict) else ""
    return {"kind": "path", "path": _clean(str(path), 300)}


def _checks_of(value: object) -> dict[str, Any]:
    """``JsPluginChecks`` of a stored record; zeros when it holds none or a wrong one."""
    ints = ("files", "bytes", "limit_bytes", "symlinks", "submodules")
    good = (
        isinstance(value, dict)
        and all(type(value.get(k)) is int for k in ints)
        and isinstance(value.get("types_allowed"), bool)
    )
    if good and isinstance(value, dict):
        return {k: value[k] for k in (*ints, "types_allowed")}
    return {"files": 0, "bytes": 0, "limit_bytes": MAX_BYTES, "types_allowed": True,
            "symlinks": 0, "submodules": 0}  # fmt: skip


def _plugin(name: str) -> dict[str, Any]:
    """One installed plugin as ``JsPlugin`` (``installed`` of ``js-list``). A plugin that does
    not load is ``broken`` with a placeholder manifest that holds its name."""
    record = _read_record(_root() / name) or {}
    error = None
    try:
        manifest = _load(name)[1].to_dict()
    except (OSError, ValueError, ConfigError) as problem:
        error = _clean(f"{type(problem).__name__}: {problem}")
        manifest = {
            "schema": "vth.plugin.v1", "name": name, "title": name, "version": "", "entry": "",
            "icon": "", "host_api": 1, "permissions": [], "connect": [], "sends": "",
        }  # fmt: skip
    directory = str(record.get("dir", ""))
    stamp = record.get("installed_at")
    return {
        "manifest": manifest,
        "source": _source_of(record.get("source")),
        "commit": directory if _COMMIT.fullmatch(directory) else None,
        "installed_at": stamp if isinstance(stamp, str) else _EPOCH,
        "checks": _checks_of(record.get("checks")),
        "status": "broken" if error else "ok",
        "error": error,
    }


def _reviews_root() -> Path:
    return _root() / ".reviews"


def _keep_review(name: str, review: dict[str, Any]) -> None:
    """Keep the dry run of ``name`` as one small file; the next dry run of it replaces the file."""
    root = _reviews_root()
    root.mkdir(parents=True, exist_ok=True)
    scratch = root / f".{name}.tmp"
    scratch.write_text(json.dumps(review, sort_keys=True), encoding="utf-8")
    os.replace(scratch, root / f"{name}.json")


def _drop_review(name: str) -> None:
    (_reviews_root() / f"{name}.json").unlink(missing_ok=True)


def _review(name: str) -> dict[str, Any] | None:
    """``JsPluginReview`` read from its file, or ``None`` when the file is not a valid one."""
    path = _reviews_root() / f"{name}.json"
    try:
        if path.is_symlink() or path.stat().st_size > 100_000:
            return None
        stored = json.loads(path.read_text(encoding="utf-8"))
        manifest = parse_js_manifest(json.dumps(stored["manifest"])).to_dict()
        problems = [_clean(str(p), 500) for p in stored["problems"][:20]]
        staged, commit = stored["staged_at"], stored["commit"]
    except (OSError, ValueError, KeyError, TypeError, ConfigError):
        return None
    if manifest["name"] != name or not isinstance(staged, str):
        return None
    if not (commit == "" or (isinstance(commit, str) and _COMMIT.fullmatch(commit))):
        return None
    state = _state(name)
    return {
        "manifest": manifest,
        "source": _source_of(stored.get("source")),
        "commit": commit,
        "staged_at": staged,
        "checks": _checks_of(stored.get("checks")),
        "problems": problems,
        "installed_version": state["version"] if state else None,
    }


def _names(root: Path, pattern: str) -> list[str]:
    if not root.is_dir():
        return []
    found = (p.name.removesuffix(".json") for p in root.iterdir() if p.name.endswith(pattern))
    return sorted(n for n in found if _NAME.fullmatch(n))


def js_list() -> dict[str, Any]:
    """``vt.plugins.js.list.v1``: the installed plugins and the kept dry runs, read from disk;
    nothing is run. ``items`` is the flat view of Spec 41 section 9.3, ``installed`` the same
    plugins as ``JsPlugin``."""
    pm = _pm()
    mode = pm._install_mode()
    root = _root()
    names = (
        sorted(p.name for p in root.iterdir() if p.is_dir() and _NAME.fullmatch(p.name))
        if root.is_dir()
        else []
    )
    reviews = [r for n in _names(_reviews_root(), ".json") if (r := _review(n)) is not None]
    reviews.sort(key=lambda r: (r["staged_at"], r["manifest"]["name"]), reverse=True)
    return {
        "changes": pm._changes(mode, os.name),
        "cli": pm._cli(),
        "items": [_item(name) for name in names],
        "installed": [_plugin(name) for name in names],
        "reviews": reviews,
    }
