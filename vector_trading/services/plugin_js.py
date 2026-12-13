"""JS plugins: install, remove and list them (Spec 37 section 15, Spec 41 section 8.2).

A JS plugin is a folder of static files. Installing one runs no pip, no build and no plugin code:
vth reads the file list and the manifest, checks them, prints the manifest, and only then copies
the files into ``~/.vector-trading/plugins-js/<name>/<commit>/`` (``folder`` for a ``--path``) in
a temporary sibling folder that is renamed into place. ``install.json`` beside it records the
source. The git settings, the environment rule and the lock are those of the Python install.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import stat
import tarfile
import tempfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from types import ModuleType
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.extensions.manifest import JsPluginManifest, parse_js_manifest
from vector_trading.services.plugin_check import _strip_url
from vector_trading.services.plugin_sources import (
    FETCH_TIMEOUT,
    _check_commit,
    _check_url,
    _clean,
    _clone,
    _git_failed,
    _refuse_lfs,
    _require_git,
    _resolve_head,
    _run,
    _submodules,
)

__all__ = ["js_install", "js_list", "js_remove"]

#: The only file types a JS plugin may hold (Spec 41 section 8.2).
EXTENSIONS = (".html", ".js", ".css", ".json", ".svg", ".png", ".woff2", ".txt")
MAX_BYTES = 5 * 1024 * 1024
MAX_FILES = 500
MANIFEST = "vth-plugin.json"
RECORD = "install.json"

_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")
_PART = re.compile(r"[A-Za-z0-9._-]{1,100}")
_DIRECTORY = re.compile(r"[0-9a-f]{40}|folder")
_REGULAR = ("100644", "100755")
_KIND = {"120000": "a symbolic link", "160000": "a submodule"}

Notice = Callable[[str], None]
Progress = Callable[..., None]
#: ``(path relative to the plugin folder, tree mode, size in bytes)``
_File = tuple[str, str, int]


def _pm() -> ModuleType:
    from vector_trading.services import plugin_manager

    return plugin_manager


def _root() -> Path:
    return Path.home() / ".vector-trading" / "plugins-js"


def _check_name(name: str) -> str:
    if not _NAME.fullmatch(name):
        raise ConfigError(
            f"'{_clean(name, 60)}' is not a plugin name: use lower-case letters, digits and "
            "hyphens, starting with a letter or digit, at most 48 characters"
        )
    return name


# ---------------------------------------------------------------------- reading a source


def _check_files(source: str, files: list[_File]) -> None:
    """Refuse a link, a submodule, a special file, a name or type that is not allowed, more than
    ``MAX_FILES`` files or ``MAX_BYTES`` bytes."""
    total = 0
    for rel, mode, size in files:
        if mode in _KIND:
            if mode == "160000":
                raise _submodules(source)
            raise ConfigError(f"{source} holds {_KIND[mode]}: {_clean(rel, 100)}")
        parts = rel.split("/")
        if mode not in _REGULAR or not all(
            _PART.fullmatch(p) and p not in (".", "..") for p in parts
        ):
            raise ConfigError(f"{source} holds a file that is not allowed: {_clean(rel, 100)}")
        if PurePosixPath(rel).suffix not in EXTENSIONS:
            raise ConfigError(
                f"{source} holds {_clean(rel, 100)}, which is not an allowed file type "
                f"(allowed: {' '.join(EXTENSIONS)})"
            )
        total += size
    if len(files) > MAX_FILES or total > MAX_BYTES:
        raise ConfigError(
            f"{source} holds {len(files)} files and {total / 1e6:.1f} MB; a plugin has at most "
            f"{MAX_FILES} files and {MAX_BYTES // 1024 // 1024} MB"
        )


def _manifest(
    source: str, name: str, folder: str | None, text: str | None, files: list[_File]
) -> JsPluginManifest:
    if text is None:
        raise ConfigError(f"{source} has no {MANIFEST}")
    try:
        manifest = parse_js_manifest(text)
    except ConfigError as error:
        raise ConfigError(f"{source} has no valid {MANIFEST}: {_clean(str(error), 300)}") from None
    if manifest.name != name:
        raise ConfigError(f"{source} holds the plugin '{manifest.name}', not {name}")
    if folder is not None and manifest.name != folder:
        raise ConfigError(
            f"{source} is in the folder {folder}, but its manifest names the plugin {manifest.name}"
        )
    if manifest.entry not in {rel for rel, _mode, _size in files}:
        raise ConfigError(f"{source} has no entry file {manifest.entry}")
    return manifest


def _scan(path: Path) -> list[_File]:
    """The files under a local folder; a link is a link, whatever it points to."""
    files: list[_File] = []
    pending = [path]
    while pending:
        with os.scandir(pending.pop()) as entries:
            for entry in sorted(entries, key=lambda e: e.name):
                rel = os.path.relpath(entry.path, path).replace(os.sep, "/")
                if entry.is_symlink():
                    files.append((rel, "120000", 0))
                elif entry.is_dir(follow_symlinks=False):
                    pending.append(Path(entry.path))
                elif entry.is_file(follow_symlinks=False):
                    files.append((rel, "100644", entry.stat(follow_symlinks=False).st_size))
                else:
                    files.append((rel, "000000", 0))
                if len(files) > MAX_FILES:
                    return files
    return files


def _copy(path: Path, dest: Path, files: list[_File]) -> None:
    """Copy the checked files; a file swapped for a link meanwhile is refused (no follow)."""
    left = MAX_BYTES
    for rel, _mode, _size in files:
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(path / rel, os.O_RDONLY | os.O_NOFOLLOW)
        except OSError:
            raise ConfigError(
                f"{_clean(str(path / rel), 200)} changed during the install"
            ) from None
        with os.fdopen(fd, "rb") as source:
            if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                raise ConfigError(f"{_clean(str(path / rel), 200)} changed during the install")
            data = source.read(left + 1)
        left -= len(data)
        if left < 0:
            raise ConfigError(f"{path} holds more than {MAX_BYTES // 1024 // 1024} MB")
        target.write_bytes(data)


def _unpack(look: str, commit: str, folder: str, dest: Path, files: list[_File], url: str) -> None:
    """The folder of the commit, from ``git archive`` into ``dest``: only the listed regular
    files are written, each checked again, so nothing a tar can hold besides them lands."""
    tarball = Path(look).parent / "plugin.tar"
    argv = ["git", "-C", look, "archive", "--format=tar", "-o", str(tarball), f"{commit}:{folder}"]
    done = _run(argv, timeout=FETCH_TIMEOUT)
    if done.returncode != 0:
        raise _git_failed(url, done)
    allowed = {rel for rel, _mode, _size in files}
    seen: set[str] = set()
    total = 0
    with tarfile.open(tarball, "r:") as tar:
        for member in tar:
            if member.isdir():
                continue
            rel = member.name
            total += member.size
            if not member.isreg() or rel not in allowed or rel in seen or total > MAX_BYTES:
                raise ConfigError(f"{url} at {commit} gave an unexpected file: {_clean(rel, 100)}")
            seen.add(rel)
            target = dest / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            extracted = tar.extractfile(member)
            if extracted is None:
                raise ConfigError(f"{url} at {commit} gave an unreadable file: {_clean(rel, 100)}")
            with extracted, open(target, "xb") as out:
                shutil.copyfileobj(extracted, out)
    if seen != allowed:
        raise ConfigError(f"{url} at {commit} gave other files than it lists (git export-ignore?)")


@dataclass
class _Plugin:
    manifest: JsPluginManifest
    extract: Callable[[Path], None]


@contextlib.contextmanager
def _open(
    name: str, *, url: str | None, commit: str | None, path: Path | None, folder: str | None
) -> Iterator[_Plugin]:
    """Read and check a source (nothing is copied); ``extract(dest)`` copies its files."""
    if path is not None:
        files = _scan(path)
        _check_files(str(path), files)
        has = any(rel == MANIFEST for rel, _mode, _size in files)
        found = (path / MANIFEST).read_text(encoding="utf-8", errors="replace") if has else None
        manifest = _manifest(str(path), name, None, found, files)
        yield _Plugin(manifest, lambda dest: _copy(path, dest, files))
        return
    if url is None or commit is None or folder is None:
        raise ConfigError("give exactly one of --url and --path")
    source = f"{url} at {commit}"
    with _clone(url, commit, folder) as (look, tree, blob):
        listing = ["git", "-C", look, "ls-tree", "-r", "-l", "-z", "--full-tree", commit]
        done = _run([*listing, "--", f"{folder}/"], timeout=FETCH_TIMEOUT)
        if done.returncode != 0:
            raise _git_failed(url, done)
        files, blobs = [], {}
        for record in filter(None, (done.stdout or "").split("\0")):
            meta, _, entry = record.partition("\t")
            fields = meta.split()
            rel = entry[len(folder) + 1 :]
            size = int(fields[3]) if len(fields) == 4 and fields[3].isdigit() else 0
            files.append((rel, fields[0], size))
            blobs[rel] = fields[2]
        _check_files(source, files)
        _refuse_lfs(source, tree, blob)
        found = blob(blobs[MANIFEST]) if MANIFEST in blobs else None
        manifest = _manifest(source, name, folder, found, files)
        yield _Plugin(manifest, lambda dest: _unpack(look, commit, folder, dest, files, url))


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


def js_list() -> dict[str, Any]:
    """``vt.plugins.js.list.v1``: every installed plugin, read from disk; nothing is run."""
    pm = _pm()
    mode = pm._install_mode()
    root = _root()
    names = (
        sorted(p.name for p in root.iterdir() if p.is_dir() and _NAME.fullmatch(p.name))
        if root.is_dir()
        else []
    )
    items = [_item(name) for name in names]
    return {"changes": pm._changes(mode, os.name), "cli": pm._cli(), "items": items}


# ---------------------------------------------------------------------- changes


def _result(
    action: str, name: str, before: dict[str, Any] | None, after: dict[str, Any] | None,
    status: str, manifest: JsPluginManifest | dict[str, Any] | None,
) -> dict[str, Any]:  # fmt: skip
    shown = manifest.to_dict() if isinstance(manifest, JsPluginManifest) else manifest
    return {
        "action": action, "name": name, "before": before, "after": after,
        "status": status, "error": None, "manifest": shown,
    }  # fmt: skip


def _announce(
    name: str, url: str | None, commit: str | None, path: Path | None, folder: str | None,
    manifest: JsPluginManifest, notice: Notice,
) -> None:  # fmt: skip
    """The notice before anything is copied: the source and the manifest."""
    notice(f"{name}: {url} at {commit}" if url else f"{name}: folder {path}")
    if folder is not None:
        notice(f"folder: {folder}")
    notice(f"title: {manifest.title}")
    notice(f"version: {manifest.version}")
    notice(f"permissions: {', '.join(manifest.permissions) or 'none'}")
    notice(f"connect: {', '.join(manifest.connect) or 'none'}")
    notice(f"sends: {manifest.sends}")
    notice(
        "A JS plugin runs in the browser sandbox, not on this machine: review the origins it "
        "may connect to and what it sends."
    )


def _place(
    name: str, directory: str, extract: Callable[[Path], None], record: dict[str, Any]
) -> None:
    """Copy into a temporary sibling, rename it into place, record the source, drop the rest."""
    base = _root() / name
    base.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".stage-", dir=base))
    try:
        extract(stage)
        target = base / directory
        if target.exists():
            target.rename(base / f".old-{os.urandom(4).hex()}")
        stage.rename(target)
        scratch = base / f".{RECORD}.tmp"
        scratch.write_text(
            json.dumps({**record, "dir": directory}, sort_keys=True), encoding="utf-8"
        )
        os.replace(scratch, base / RECORD)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    for other in base.iterdir():
        if other.name in (directory, RECORD):
            continue
        if other.is_dir() and not other.is_symlink():
            shutil.rmtree(other, ignore_errors=True)
        else:
            other.unlink(missing_ok=True)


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
    plugin's ``folder``) or a local folder. Runs no plugin code."""
    name = _check_name(name)
    if (url is None) == (path is None):
        raise ConfigError("give exactly one of --url and --path")
    if url is None and (folder is not None or commit is not None):
        raise ConfigError("--folder and --commit work only with a git URL")
    if url is not None and folder is None:
        raise ConfigError("--folder is required with --url: the plugin's folder in the repository")
    if folder is not None:
        folder = _check_name(folder)
    checked_url = _check_url(url) if url is not None else None
    checked_commit = _check_commit(commit) if commit is not None else None
    local = Path(os.path.abspath(path)) if path is not None else None
    if local is not None and not local.is_dir():
        raise ConfigError(f"{_clean(str(local), 300)} is not a folder")
    with contextlib.nullcontext() if dry_run else _pm()._locked():
        before = _state(name)
        progress("resolve", 5.0, "checking git")
        if checked_url is not None:
            _require_git(checked_url)
            checked_commit = checked_commit or _resolve_head(checked_url)
            record = _read_record(_root() / name)
            same = {"kind": "git", "url": checked_url, "folder": folder}
            if (
                not dry_run
                and before is not None
                and before["commit"] == checked_commit
                and (record is not None and record["source"] == same)
            ):
                return _result("js-install", name, before, before, "unchanged", _manifest_of(name))
        progress("inspect", 20.0, "reading the source")
        with _open(
            name, url=checked_url, commit=checked_commit, path=local, folder=folder
        ) as plugin:
            _announce(name, checked_url, checked_commit, local, folder, plugin.manifest, notice)
            version = plugin.manifest.version
            after = {"version": version, "commit": checked_commit}
            if dry_run:
                return _result("js-install", name, before, after, "dry_run", plugin.manifest)
            progress("install", 60.0, "copying")
            source = (
                {"kind": "git", "url": checked_url, "folder": folder}
                if checked_url is not None
                else {"kind": "folder", "path": str(local)}
            )
            _place(
                name, checked_commit or "folder", plugin.extract, {"name": name, "source": source}
            )
        return _result("js-install", name, before, after, "changed", plugin.manifest)


def js_remove(name: str, *, notice: Notice, progress: Progress) -> dict[str, Any]:
    """``vth plugins js-remove``: delete the plugin's folder; nothing else changes."""
    name = _check_name(name)
    with _pm()._locked():
        base = _root() / name
        if not base.is_dir() and not base.is_symlink():
            return _result("js-remove", name, None, None, "unchanged", None)
        before, manifest = _state(name), _manifest_of(name)
        progress("install", 50.0, "removing")
        if base.is_symlink():
            base.unlink()
        else:
            shutil.rmtree(base)
        notice(f"{name}: removed")
        return _result("js-remove", name, before, None, "changed", manifest)
