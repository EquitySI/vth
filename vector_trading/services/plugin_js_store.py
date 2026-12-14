"""What the JS plugins on this machine are: the installed ones and the kept dry runs.

Read-only except for the one small review file a dry run keeps (Spec 41 section 9.3). Nothing
here runs plugin code or touches the network; ``services.plugin_js_versions`` changes the store.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.extensions.manifest import parse_js_manifest
from vector_trading.services.plugin_check import _strip_url
from vector_trading.services.plugin_sources import (
    _clean,
)

__all__ = ["js_list"]

MAX_BYTES = 5 * 1024 * 1024
MANIFEST = "vth-plugin.json"
RECORD = "install.json"

_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")
_DIRECTORY = re.compile(r"[0-9a-f]{40}|folder")
_LEFTOVER = re.compile(r"\.(?:stage|old|move)-.*|\.install\.json\.tmp|\.current\.json\.tmp")

Notice = Callable[[str], None]
Progress = Callable[..., None]


def _pm() -> ModuleType:
    from vector_trading.services import plugin_manager

    return plugin_manager


def _host() -> ModuleType:
    """The reader of the JS plugin host: one definition of the folder, of what is installed and
    of what is ``ok``, for ``js-list``, the install and the server routes."""
    from vector_trading.services import js_plugins

    return js_plugins


def _root() -> Path:
    root: Path = _host().plugins_root()
    return root


# ---------------------------------------------------------------------- what is installed


def _read_record(base: Path) -> dict[str, Any] | None:
    try:
        record = json.loads((base / RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    ok = isinstance(record, dict) and _DIRECTORY.fullmatch(str(record.get("dir", "")))
    return record if ok and isinstance(record.get("source"), dict) else None


def _state(name: str) -> dict[str, Any] | None:
    """``before`` or ``after`` of a change: ``{"version", "commit"}``, or ``None`` when the host
    would not serve the plugin."""
    host = _host()
    try:
        found = host.find(_root(), name)
    except host.NotFound:
        return None
    return {
        "version": found.manifest.version,
        "commit": host.layout(host.plugin_folder(_root(), name)).commit,
    }


def _manifest_of(name: str) -> dict[str, Any] | None:
    host = _host()
    try:
        manifest: dict[str, Any] = host.find(_root(), name).manifest.to_dict()
    except host.NotFound:
        return None
    return manifest


def _item_source(record: dict[str, Any] | None, commit: str | None) -> dict[str, Any] | None:
    """``source`` of an ``items`` row (Spec 41 section 9.3); null when the folder has no record."""
    if record is None:
        return None
    keys = ("kind", "url", "folder", "path", "id", "index_commit")
    source = {k: v for k, v in record["source"].items() if k in keys}
    if "url" in source:
        source = {**source, "url": _strip_url(str(source["url"])), "commit": commit}
    return source


_EPOCH = "1970-01-01T00:00:00Z"
_COMMIT = re.compile(r"[0-9a-f]{40}")


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _source_of(source: object) -> dict[str, Any]:
    """``JsPluginSource``: ``{kind: "git", url, folder}``, ``{kind: "path", path}`` or ``{kind:
    "catalog", id, url, index_commit}``; a user and password are removed from the URL."""
    if isinstance(source, dict) and source.get("kind") == "git":
        return {
            "kind": "git",
            "url": _strip_url(str(source.get("url", ""))),
            "folder": str(source.get("folder", "")),
        }
    if isinstance(source, dict) and source.get("kind") == "catalog":
        return {
            "kind": "catalog",
            "id": _clean(str(source.get("id", "")), 40),
            "url": _strip_url(str(source.get("url", ""))),
            "index_commit": _clean(str(source.get("index_commit", "")), 64),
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


def _plugin(row: dict[str, Any], found: Any, plugin_id: str) -> dict[str, Any]:
    """One installed plugin as ``JsPlugin`` (``installed`` of ``js-list``), from the row the host
    reads and the layout of its folder. A plugin that does not load is ``broken`` with the
    placeholder manifest of the host. ``current``, ``pinned`` and ``versions`` are those of
    Spec 41 section 9.3."""
    record = found.record or {}
    keys = ("name", "title", "version", "entry", "icon", "host_api", "permissions", "connect")
    manifest = {"schema": "vth.plugin.v1", **{k: row[k] for k in keys}, "sends": row["sends"]}
    stamp = record.get("installed_at")
    return {
        "plugin_id": plugin_id,
        "manifest": manifest,
        "source": _source_of(record.get("source")),
        "commit": row["commit"],
        "installed_at": stamp if isinstance(stamp, str) else _EPOCH,
        "checks": _checks_of(record.get("checks")),
        "status": row["status"],
        "error": row["error"],
        "current": found.current,
        "pinned": found.pinned,
        "versions": [dict(v) for v in found.versions]
        or ([] if found.current is None else [_legacy_version(found, stamp)]),
    }


def _legacy_version(found: Any, stamp: object) -> dict[str, Any]:
    """The one version of a plugin installed before the version store."""
    when = stamp if isinstance(stamp, str) else _EPOCH
    return {"version": found.current, "commit": found.commit, "installed_at": when}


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
    nothing is run. The installed plugins are the rows the JS host reads (``items``, with the
    ``source`` of the install record put after ``commit``), and ``installed`` the same plugins as
    ``JsPlugin``."""
    pm = _pm()
    mode = pm._install_mode()
    root = _root()
    host = _host()
    plugins = host.plugin_rows(root)
    ids = [plugin for plugin, _found, _row in plugins]
    layouts = [found for _plugin_id, found, _row in plugins]
    rows = [row for _plugin_id, _found, row in plugins]
    records = [found.record for found in layouts]
    items = []
    for row, record in zip(rows, records, strict=True):
        flat: dict[str, Any] = {}
        for key, value in row.items():
            flat[key] = value
            if key == "commit":
                flat["source"] = _item_source(record, row["commit"])
        items.append(flat)
    reviews = [r for n in _names(_reviews_root(), ".json") if (r := _review(n)) is not None]
    reviews.sort(key=lambda r: (r["staged_at"], r["manifest"]["name"]), reverse=True)
    return {
        "changes": pm._changes(mode, os.name),
        "cli": pm._cli(),
        "items": items,
        "installed": [
            _plugin(r, found, pid) for r, found, pid in zip(rows, layouts, ids, strict=True)
        ],
        "reviews": reviews,
    }
