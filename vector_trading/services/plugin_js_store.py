"""What the JS plugins on this machine are, and how their versions change (Spec 41 section 8.2).

The installed ones and the kept dry runs are read from disk (``js_list``). The store holds each
plugin as ``<name>/<version>/`` with ``<name>/current.json`` naming the version the tab loads;
``js_install``, ``js_update``, ``js_use``, ``js_pin``, ``js_unpin`` and ``js_prune`` change it,
each under the plugin lock. A plugin installed before the version store (``<name>/<commit or
folder>/`` and ``<name>/install.json``) stays readable; the first change of it moves it to its
version folder, with no bulk migration.

No plugin code runs here. Only an install or an update from a git source touches the network, and
it is the git of Spec 37 section 7 against the URL the person typed or that the install recorded.

**The stage seam.** ``stage`` takes a source and produces a staged version folder: the files of a
local folder or of a git commit (or of a folder of plain files that a source of a catalog has
read) copied beside the plugin, with the install checks passed and the manifest read.
``place`` makes a staged folder the current version. A catalog source calls
``stage(name, path=<its folder>, commit=<its revision>, source=<the record of the source>)`` and
then ``place``, inside ``plugin_lock``; nothing else of the installer needs to change.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import tempfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.extensions.catalog import version_key
from vector_trading.extensions.manifest import JsPluginManifest, parse_js_manifest
from vector_trading.services.plugin_check import _strip_url
from vector_trading.services.plugin_sources import (
    _check_commit,
    _check_url,
    _clean,
    _require_git,
    _resolve_head,
)

__all__ = [
    "StagedVersion",
    "js_install",
    "js_list",
    "js_pin",
    "js_prune",
    "js_unpin",
    "js_update",
    "js_use",
    "place",
    "plugin_lock",
    "stage",
]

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


# ---------------------------------------------------------------------- the version store


def _pj() -> ModuleType:
    """The reader and checker of a source: ``plugin_js`` imports this module, so it is imported
    where it is used."""
    from vector_trading.services import plugin_js

    return plugin_js


def plugin_lock() -> contextlib.AbstractContextManager[None]:
    """One plugin change at a time per Python environment; never waits (Spec 37 section 7)."""
    ctx: contextlib.AbstractContextManager[None] = _pm()._locked()
    return ctx


def _doc(
    action: str,
    name: str,
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
    status: str,
    manifest: JsPluginManifest | dict[str, Any] | None,
    *,
    diff: dict[str, Any] | None = None,
    pruned: list[str] | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    """``vt.plugins.js.change.v1`` (Spec 41 sections 9.4 and 9.5)."""
    shown = manifest.to_dict() if isinstance(manifest, JsPluginManifest) else manifest
    return {
        "action": action, "name": name, "before": before, "after": after, "status": status,
        "error": error, "manifest": shown, "diff": diff, "pruned": pruned or [],
    }  # fmt: skip


def _new_name(base: Path, prefix: str) -> Path:
    return base / f".{prefix}-{os.urandom(4).hex()}"


def _check_version(version: str) -> str:
    if not _host().valid_version(version):
        raise ConfigError(
            f"'{_clean(str(version), 60)}' is not a version a plugin can have here: use "
            "major.minor.patch with an optional -pre (no +build part), such as 1.0.0"
        )
    return version


def _write_json(path: Path, document: dict[str, Any]) -> None:
    scratch = path.with_name(f".{path.name}.tmp")
    scratch.write_text(json.dumps(document, sort_keys=True), encoding="utf-8")
    os.replace(scratch, path)


def _write_current(base: Path, version: str, pinned: bool, installed_at: str) -> None:
    _write_json(
        base / _host().CURRENT_FILE,
        {"version": version, "pinned": pinned, "installed_at": installed_at},
    )


def _version_state(base: Path, version: str) -> dict[str, Any]:
    record = _host().read_record(base / version)
    return {"version": version, "commit": record["commit"] if record else None}


def _pid(name: str) -> str:
    """The id ``owner/name`` of what a person typed: an id, or a bare name for ``vth/name``."""
    return str(_host().canonical_id(name))


def _folder_of(plugin_id: str, *, must_exist: bool = True) -> Path:
    """The folder a plugin is read from: its own, or the flat one it has not yet left."""
    base: Path = _host().plugin_folder(_root(), plugin_id)
    if must_exist and not (base.is_dir() and not base.is_symlink()):
        raise ConfigError(f"{plugin_id} is not installed.")
    return base


def _namespace(plugin_id: str) -> Path:
    """The folder ``<owner>/<name>`` of a plugin, moving there the flat ``<name>`` folder of the
    layout before the owner folders when that is where the plugin still is."""
    host = _host()
    root = _root()
    flat = host.plugin_folder(root, plugin_id)
    owner, name = host.split_id(plugin_id)
    target: Path = root / owner / name
    if flat == target:
        return target
    if flat != root / owner and host.is_flat_plugin(root / owner):
        raise ConfigError(
            f"{root / owner} is a plugin of the old layout and also the owner folder of {plugin_id}"
            "; remove or move it first"
        )
    moving = _new_name(root, "move")
    flat.rename(moving)
    (root / owner).mkdir(exist_ok=True)
    moving.rename(target)
    return target


def _prepare(plugin_id: str) -> Path:
    """The folder ``<owner>/<name>`` of a plugin that is about to change: moved there from the
    flat layout, with its files in a version folder and ``current.json`` written."""
    owner, _name = _host().split_id(plugin_id)
    if (_root() / owner).is_symlink():
        raise ConfigError(f"{_root() / owner} is a symbolic link; the store does not follow it")
    base = _namespace(plugin_id)
    _adopt_legacy(base)
    return base


def _adopt_legacy(base: Path) -> None:
    """Move a plugin installed before the version store to ``<version>/`` and write
    ``current.json``. A plugin whose files are unreadable stays where it is (it is not served
    once ``current.json`` names another version); nothing else of the folder changes."""
    host = _host()
    found = host.layout(base)
    if not found.legacy or found.directory is None or host.read_current(base)[0] is not None:
        return
    legacy = found.directory
    if host.valid_version(legacy.name):
        return
    try:
        version = host.read_manifest(legacy, base.name).version
    except (ConfigError, OSError, UnicodeDecodeError):
        return
    if not host.valid_version(version) or os.path.lexists(base / version):
        return
    record = found.record
    legacy.rename(base / version)
    (base / version / RECORD).unlink(missing_ok=True)  # a file of the plugin, not our note
    stamp = (record or {}).get("installed_at") or _EPOCH
    if record is not None:
        _write_json(
            base / version / RECORD,
            {
                "source": record["source"], "commit": found.commit,
                "folder": record.get("folder") or record["source"].get("folder"),
                "checks": record.get("checks"), "installed_at": stamp,
            },
        )  # fmt: skip
    (base / RECORD).unlink(missing_ok=True)
    _write_current(base, version, False, stamp)


@dataclass
class StagedVersion:
    """The files of one version, copied beside the plugin and checked; ``place`` makes them the
    current version. ``source`` is what ``install.json`` records of where they came from."""

    name: str
    directory: Path
    manifest: JsPluginManifest
    checks: dict[str, Any]
    commit: str | None
    source: dict[str, Any]
    problems: list[str] = field(default_factory=list)


def _source_record(url: str | None, path: Path | None, folder: str | None) -> dict[str, Any]:
    if url is not None:
        return {"kind": "git", "url": url, "folder": folder}
    return {"kind": "folder", "path": str(path)}


@contextlib.contextmanager
def stage(
    name: str,
    *,
    url: str | None = None,
    commit: str | None = None,
    path: Path | None = None,
    folder: str | None = None,
    source: dict[str, Any] | None = None,
) -> Iterator[StagedVersion]:
    """The staging seam of the installer: read a source, run every install check on it (the
    manifest, the extension list, no link or submodule, 5 MB) and copy its files to a folder
    ``.stage-*`` of the store that this context removes when it ends.

    ``name`` is the plugin id (a bare name is ``vth/name``). The source is a git ``url`` with a
    ``commit`` and the plugin's ``folder``, or a local ``path``. A source of a catalog gives the
    ``path`` of the folder of plain files it read, the ``commit`` that folder was read at and
    ``source``, the record to write into ``install.json`` (for a catalog ``{"kind": "catalog",
    "id", "url", "index_commit"}``). Nothing is placed: the caller holds ``plugin_lock`` and calls
    ``place`` inside this context. A refusal leaves no folder."""
    pj = _pj()
    plugin_id = _pid(name)
    slug = _host().split_id(plugin_id)[1]
    root = _root()
    directory: Path | None = None
    try:
        with pj._open(slug, url=url, commit=commit, path=path, folder=folder) as plugin:
            root.mkdir(parents=True, exist_ok=True)
            directory = Path(tempfile.mkdtemp(prefix=".stage-", dir=root))
            plugin.extract(directory)
            if os.path.lexists(directory / RECORD):
                raise ConfigError(
                    f"{RECORD} is a name the host keeps for its own note; rename that file"
                )
            recorded = source if source is not None else _source_record(url, path, folder)
            yield StagedVersion(
                plugin_id, directory, plugin.manifest, plugin.checks, commit, recorded,
                plugin.problems,
            )  # fmt: skip
    finally:
        if directory is not None:
            shutil.rmtree(directory, ignore_errors=True)


def _manifest_diff(old: dict[str, Any] | None, new: JsPluginManifest) -> dict[str, Any] | None:
    """What the new manifest changes in the old: ``None`` when there is no old one."""
    if old is None:
        return None

    def sides(key: str, now: tuple[str, ...]) -> dict[str, list[str]]:
        before = list(old.get(key, []))
        return {
            "added": [item for item in now if item not in before],
            "removed": [item for item in before if item not in now],
        }

    return {
        "permissions": sides("permissions", new.permissions),
        "connect": sides("connect", new.connect),
        "sends": {"before": old.get("sends", ""), "after": new.sends},
        "host_api": {"before": old.get("host_api"), "after": new.host_api},
    }


def _widens(diff: dict[str, Any] | None) -> bool:
    """A new permission or a new ``connect`` origin; no old manifest to compare is a widening."""
    if diff is None:
        return True
    return bool(diff["permissions"]["added"] or diff["connect"]["added"])


def _announce_diff(diff: dict[str, Any] | None, notice: Notice) -> None:
    if diff is None:
        notice("the installed manifest could not be read, so every permission counts as new")
        return
    for key in ("permissions", "connect"):
        for item in diff[key]["added"]:
            notice(f"{key}: + {item}")
        for item in diff[key]["removed"]:
            notice(f"{key}: - {item}")
    for key in ("sends", "host_api"):
        if diff[key]["before"] != diff[key]["after"]:
            notice(f"{key}: {diff[key]['before']!r} -> {diff[key]['after']!r}")


def place(staged: StagedVersion, *, action: str, notice: Notice) -> dict[str, Any]:
    """Make a staged version the current one of its plugin; the caller holds ``plugin_lock``.

    The files go to ``<owner>/<name>/<version>/`` with their ``install.json``, then ``current.json``
    names the version, so a reader sees the old files or the new ones. A plugin installed before
    the version store or the owner folders is moved to ``<owner>/<name>/`` first. A version
    number that is installed from another commit is refused; the same commit is not copied
    again. Only a local folder replaces a version that came from a local folder, because it has
    no commit to compare. The pin of the plugin stays as it was."""
    host = _host()
    name, manifest = staged.name, staged.manifest
    version = _check_version(manifest.version)
    before, previous = _state(name), _manifest_of(name)
    diff = _manifest_diff(previous, manifest)
    base = _prepare(name)
    base.mkdir(parents=True, exist_ok=True)
    target = host.version_folder(base, version)
    stale: Path | None = None
    reuse = False
    if os.path.lexists(target):
        record = host.read_record(target) if _is_dir(target) else None
        have = record["commit"] if record else "unknown"
        if record is None or have != staged.commit:
            raise ConfigError(
                f"{name} {version} is already installed from "
                f"{'a local folder' if have is None else _clean(str(have), 12)}; a version "
                "number is never reused for other files: bump the version"
            )
        reuse = staged.commit is not None
        stale = None if reuse else _new_name(base, "old")
    after = {"version": version, "commit": staged.commit}
    current, _ = host.read_current(base)
    pinned = bool(current and current["pinned"])
    if reuse:
        stamp = (host.read_record(target) or {}).get("installed_at") or _now()
        if before == after and current is not None and current["version"] == version:
            return _doc(action, name, before, after, "unchanged", manifest, diff=diff)
    else:
        stamp = _now()
        _write_json(
            staged.directory / RECORD,
            {
                "owner": host.split_id(name)[0], "source": staged.source,
                "commit": staged.commit, "folder": staged.source.get("folder"),
                "checks": staged.checks, "installed_at": stamp,
            },
        )  # fmt: skip
        if stale is not None:
            target.rename(stale)
        staged.directory.rename(target)
        if stale is not None:
            shutil.rmtree(stale, ignore_errors=True)
    _write_current(base, version, pinned, stamp)
    notice(f"{name}: {version} is now the current version")
    return _doc(action, name, before, after, "changed", manifest, diff=diff)


def _is_dir(path: Path) -> bool:
    return path.is_dir() and not path.is_symlink()


def _check_options(
    url: str | None, commit: str | None, path: str | None, folder: str | None
) -> tuple[str | None, str | None, Path | None, str | None]:
    """The source options of ``js-install``, checked as ``plugin_js.js_install`` checks them."""
    pj = _pj()
    if (url is None) == (path is None):
        raise ConfigError("give exactly one of --url and --path")
    if url is None and (folder is not None or commit is not None):
        raise ConfigError("--folder and --commit work only with a git URL")
    if url is not None and folder is None:
        raise ConfigError("--folder is required with --url: the plugin's folder in the repository")
    if folder is not None:
        folder = pj._check_name(folder)
    checked_url = _check_url(url) if url is not None else None
    checked_commit = _check_commit(commit) if commit is not None else None
    local = Path(os.path.abspath(path)) if path is not None else None
    if local is not None and not local.is_dir():
        raise ConfigError(f"{_clean(str(local), 300)} is not a folder")
    return checked_url, checked_commit, local, folder


def js_install(
    name: str,
    *,
    url: str | None,
    commit: str | None,
    path: str | None,
    folder: str | None,
    dry_run: bool,
    notice: Notice,
    progress: Progress,
) -> dict[str, Any]:
    """``vth plugins js-install``: from an https git URL (``commit`` or ``HEAD``, and the
    plugin's ``folder``) or a local folder, into ``<owner>/<name>/<version>/``, and make it
    current; ``name`` is the plugin id, a bare name being ``vth/name``. A dry run is the one of
    ``plugin_js``, which knows no owner: it keeps its review under the name and writes no
    version."""
    pj = _pj()
    name = _pid(name)
    if dry_run:
        done: dict[str, Any] = pj.js_install(
            _host().split_id(name)[1], url=url, commit=commit, path=path, folder=folder,
            dry_run=True, notice=notice, progress=progress,
        )  # fmt: skip
        return {**done, "name": name, "diff": None, "pruned": []}
    checked_url, checked_commit, local, folder = _check_options(url, commit, path, folder)
    with plugin_lock():
        before = _state(name)
        progress("resolve", 5.0, "checking git")
        if checked_url is not None:
            _require_git(checked_url)
            checked_commit = checked_commit or _resolve_head(checked_url)
            found = _host().layout(_folder_of(name, must_exist=False))
            same = {"kind": "git", "url": checked_url, "folder": folder}
            if (
                before is not None
                and before["commit"] == checked_commit
                and found.record is not None
                and found.record["source"] == same
            ):
                return _doc("js-install", name, before, before, "unchanged", _manifest_of(name))
        progress("inspect", 20.0, "reading the source")
        with stage(
            name, url=checked_url, commit=checked_commit, path=local, folder=folder
        ) as staged:
            pj._announce(
                name, checked_url, checked_commit, local, folder, staged.manifest, staged.checks,
                notice,
            )  # fmt: skip
            progress("install", 60.0, "copying")
            done = place(staged, action="js-install", notice=notice)
        _drop_review(_host().split_id(name)[1])
        return done


def _source_of_update(name: str, record: dict[str, Any] | None) -> dict[str, Any]:
    """The arguments of ``stage`` that read again what the current version came from."""
    if record is None:
        raise ConfigError(f"{name} has no record of where it came from; install it again.")
    source = record["source"]
    kind = source.get("kind")
    if kind == "git":
        url = _check_url(str(source.get("url", "")))
        return {"url": url, "folder": _pj()._check_name(str(source.get("folder", "")))}
    if kind == "folder":
        where = Path(str(source.get("path", "")))
        if not where.is_absolute() or not where.is_dir():
            raise ConfigError(f"the folder {_clean(str(where), 200)} is gone; install it again.")
        return {"path": where}
    raise ConfigError(
        f"{name} was installed from a {_clean(str(kind), 20)} source: it is updated from there, "
        "not from a folder or a repository."
    )


def _update_one(
    name: str, to: str | None, accept_changes: bool, notice: Notice, progress: Progress
) -> dict[str, Any]:
    pj, host = _pj(), _host()
    base = _folder_of(name)
    found = host.layout(base)
    if found.directory is None:
        raise ConfigError(f"{name} is not installed: {found.error or 'no files are installed.'}")
    if found.pinned and to is None:
        raise ConfigError(
            f"{name} is pinned to {found.current}: run js-unpin {name}, or name the version "
            "with --to"
        )
    if to is not None:
        _check_version(to)
    args = _source_of_update(name, found.record)
    before = _state(name)
    previous = _manifest_of(name)
    progress("resolve", 5.0, "checking git")
    if "url" in args:
        _require_git(args["url"])
        args["commit"] = _resolve_head(args["url"])
    progress("inspect", 20.0, "reading the source")
    with stage(name, **args) as staged:
        pj._announce(
            name, args.get("url"), args.get("commit"), args.get("path"), args.get("folder"),
            staged.manifest, staged.checks, notice,
        )  # fmt: skip
        version = staged.manifest.version
        if to is not None and version != to:
            raise ConfigError(f"the source of {name} holds {version}, not {to}")
        current = str(found.current)
        both = host.valid_version(version) and host.valid_version(current)
        if both and to is None and version_key(version) < version_key(current):
            raise ConfigError(
                f"the source of {name} holds {version}, which is older than {current}: "
                "name it with --to to go back to it"
            )
        diff = _manifest_diff(previous, staged.manifest)
        after = {"version": version, "commit": staged.commit}
        if version == current and (staged.commit == (found.commit if "url" in args else None)):
            return _doc("js-update", name, before, before, "unchanged", staged.manifest, diff=diff)
        _announce_diff(diff, notice)
        if _widens(diff) and not accept_changes:
            notice(
                "nothing was changed: this update adds a permission or a place to connect; "
                "run it again with --accept-changes to take it"
            )
            return _doc(
                "js-update", name, before, after, "needs_accept", staged.manifest, diff=diff
            )
        progress("install", 60.0, "copying")
        return place(staged, action="js-update", notice=notice)


def js_update(
    name: str | None,
    *,
    to: str | None,
    accept_changes: bool,
    notice: Notice,
    progress: Progress,
    emit: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """``vth plugins js-update``: read again the source the current version came from and, when
    it holds another version, make it current; the old version stays for ``js-use``. A new
    permission or ``connect`` origin changes nothing until ``accept_changes``. A pinned plugin is
    refused unless ``to`` names the version. Without a name every plugin that is not pinned is
    updated and the result lists one document per plugin (``emit`` gets each as it is done)."""
    if name is not None:
        name = _pid(name)
        with plugin_lock():
            return _update_one(name, to, accept_changes, notice, progress)
    if to is not None:
        raise ConfigError("--to names one plugin; give its name")
    items: list[dict[str, Any]] = []
    with plugin_lock():
        host = _host()
        for plugin, found, _row in host.plugin_rows(_root()):
            if found.pinned:
                continue
            try:
                doc = _update_one(plugin, None, accept_changes, notice, progress)
            except ConfigError as exc:
                doc = _doc("js-update", plugin, _state(plugin), None, "unchanged", None,
                           error=_clean(str(exc), 500))  # fmt: skip
            items.append(doc)
            if emit is not None:
                emit(doc)
    return {"items": items}


def _installed_version(name: str, version: str) -> Path:
    """The folder of an installed version that loads, or a refusal that names the problem."""
    _check_version(version)
    base = _folder_of(name)
    directory = base / version
    if not _is_dir(directory):
        have = ", ".join(v["version"] for v in _host().installed_versions(base)) or "none"
        raise ConfigError(f"{name} {version} is not installed (installed: {have})")
    try:
        _host().read_manifest(directory, _host().split_id(name)[1])
    except (ConfigError, OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"{name} {version} cannot be used: {_clean(str(exc), 300)}") from None
    return directory


def _switch(
    name: str, version: str | None, *, pin: bool | None, action: str, notice: Notice
) -> dict[str, Any]:
    """Make ``version`` (or the current one) current and set the pin to ``pin`` (or keep it)."""
    host = _host()
    _folder_of(name)
    base = _prepare(name)
    if version is not None:
        _installed_version(name, version)
    found = host.layout(base)
    if found.directory is None or found.current is None:
        raise ConfigError(f"{name} is not installed: {found.error or 'no files are installed.'}")
    wanted = version or found.current
    if not host.valid_version(wanted):
        raise ConfigError(f"{name} has no version folder yet: install or update it first")
    current, _ = host.read_current(base)
    before = _state(name)
    pinned = bool(current and current["pinned"]) if pin is None else pin
    if current is not None and current["version"] == wanted and current["pinned"] == pinned:
        return _doc(action, name, before, before, "unchanged", _manifest_of(name))
    record = host.read_record(base / wanted)
    stamp = (record or {}).get("installed_at") or (current or {}).get("installed_at") or _now()
    _write_current(base, wanted, pinned, str(stamp))
    notice(f"{name}: {wanted} is current" + (", pinned" if pinned else ""))
    return _doc(action, name, before, _version_state(base, wanted), "changed", _manifest_of(name))


def js_use(name: str, version: str, *, notice: Notice, progress: Progress) -> dict[str, Any]:
    """``vth plugins js-use``: switch to an installed version (a rollback); nothing is read from
    a source and a pin stays."""
    name = _pid(name)
    with plugin_lock():
        return _switch(name, version, pin=None, action="js-use", notice=notice)


def js_pin(name: str, version: str | None, *, notice: Notice, progress: Progress) -> dict[str, Any]:
    """``vth plugins js-pin``: pin the current version, or switch to an installed ``version`` and
    pin that; ``js-update --all`` and the update check then skip the plugin."""
    name = _pid(name)
    with plugin_lock():
        return _switch(name, version, pin=True, action="js-pin", notice=notice)


def js_unpin(name: str, *, notice: Notice, progress: Progress) -> dict[str, Any]:
    """``vth plugins js-unpin``: take the pin off; the version stays."""
    name = _pid(name)
    with plugin_lock():
        base = _folder_of(name)
        current, _ = _host().read_current(base)
        if current is None or not current["pinned"]:
            state = _state(name)
            return _doc("js-unpin", name, state, state, "unchanged", _manifest_of(name))
        return _switch(name, None, pin=False, action="js-unpin", notice=notice)


def js_prune(name: str, *, notice: Notice, progress: Progress) -> dict[str, Any]:
    """``vth plugins js-prune``: delete the installed versions except the current one and the
    previous one (the other version with the newest ``installed_at``), and what an interrupted or
    older install left in the plugin's folder."""
    name = _pid(name)
    host = _host()
    with plugin_lock():
        base = _folder_of(name)
        state = _state(name)
        current, _ = host.read_current(base)
        if current is None:
            return _doc("js-prune", name, state, state, "unchanged", _manifest_of(name))
        others = [
            row["version"] for row in host.installed_versions(base)
            if row["version"] != current["version"]
        ]  # fmt: skip
        gone = others[1:]
        touched = bool(gone)
        for version in gone:
            _remove(base / version)
        for child in list(base.iterdir()):
            if _DIRECTORY.fullmatch(child.name) and _is_dir(child):
                gone.append(child.name)
                _remove(child)
            elif _LEFTOVER.fullmatch(child.name) or child.name == RECORD:
                touched = True
                _remove(child)
        for child in list(_root().iterdir()):
            if _LEFTOVER.fullmatch(child.name):
                touched = True
                _remove(child)
        notice(f"{name}: kept {current['version']}" + (f" and {others[0]}" if others else ""))
        status = "changed" if touched or gone else "unchanged"
        return _doc("js-prune", name, state, state, status, _manifest_of(name), pruned=gone)


def js_remove(name: str, *, notice: Notice, progress: Progress) -> dict[str, Any]:
    """``vth plugins js-remove``: delete the plugin's folder with every version; the owner folder
    goes too when nothing else is in it. ``name`` is the plugin id."""
    name = _pid(name)
    with plugin_lock():
        base = _folder_of(name, must_exist=False)
        if not os.path.lexists(base):
            return _doc("js-remove", name, None, None, "unchanged", None)
        before, manifest = _state(name), _manifest_of(name)
        progress("install", 50.0, "removing")
        _remove(base)
        if base.parent != _root():
            with contextlib.suppress(OSError):
                base.parent.rmdir()
        notice(f"{name}: removed")
        return _doc("js-remove", name, before, None, "changed", manifest)


def _remove(path: Path) -> None:
    if path.is_symlink() or not path.is_dir():
        path.unlink(missing_ok=True)
    else:
        shutil.rmtree(path, ignore_errors=True)
