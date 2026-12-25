"""How the versions of a JS plugin change: install, update, use, pin, unpin, prune and remove
(Spec 41 section 8.2).

Each plugin is ``<owner>/<name>/<version>/`` with ``<name>``'s ``current.json`` naming the version
the tab loads; the commands change it under the plugin lock, and ``plugin_id`` is ``owner/name``.
A person may type a bare or a former name for an installed plugin (``_pid``, Spec 41 section 8.6);
an install from an address or a folder needs the full id. A plugin installed before the version
store (``<name>/<commit or folder>/`` and ``<name>/install.json``) or under ``vth/<name>/`` stays
readable; the first change of it moves it to ``equitysi/<name>/<version>/``, with no bulk
migration.

No plugin code runs here. Only an install or an update from a git source touches the network, and
it is the git of Spec 37 section 7 against the URL the person typed or that the install recorded.

**The stage seam.** ``stage`` takes a source and produces a staged version folder: the files of a
local folder or of a git commit (or of a folder of plain files that a source of a catalog has
read) copied beside the store, with the install checks passed and the manifest read. ``place``
makes a staged folder the current version. A catalog source calls
``stage(plugin_id, path=<its folder>, commit=<its revision>, source=<the record of the source>)``
and then ``place``, inside ``plugin_lock``; nothing else of the installer needs to change.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.extensions.manifest import JsPluginManifest
from vector_trading.services.plugin_js_store import (
    _DIRECTORY,
    _EPOCH,
    RECORD,
    Notice,
    Progress,
    _doc,
    _drop_review,
    _host,
    _keep_review,
    _manifest_diff,
    _manifest_of,
    _names_of,
    _now,
    _pm,
    _root,
    _shown,
    _source_of,
    _state,
)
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
    "js_pin",
    "js_prune",
    "js_remove",
    "js_unpin",
    "js_use",
    "place",
    "plugin_lock",
    "stage",
]

_LEFTOVER = re.compile(r"\.(?:stage|old|move)-.*|\.install\.json\.tmp|\.current\.json\.tmp")


def _pj() -> ModuleType:
    """The reader and checker of a source: ``plugin_js`` imports this module, so it is imported
    where it is used."""
    from vector_trading.services import plugin_js

    return plugin_js


def plugin_lock() -> contextlib.AbstractContextManager[None]:
    """One plugin change at a time per Python environment; never waits (Spec 37 section 7)."""
    ctx: contextlib.AbstractContextManager[None] = _pm()._locked()
    return ctx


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


def _pid(text: str, command: str, notice: Notice) -> str:
    """The id ``owner/name`` of the installed page that a person means by ``text`` for ``vth
    plugins <command>``: its full id, or a bare or former name that one installed plugin has. The
    full id of a page that is not installed is given back, so the command itself says so."""
    host = _host()
    plugin_id = str(host.canonical_id(text)) if "/" in text else ""
    if plugin_id and os.path.lexists(host.plugin_folder(_root(), plugin_id)):
        return plugin_id
    from vector_trading.services.plugin_sources import lookup

    plugin = lookup.typed(text, command, notice=notice, first="page")
    if plugin is not None and plugin.kind != "page":
        raise ConfigError(
            f"{plugin.full} is a {plugin.kind}, not a page: use vth plugins "
            f"{command.removeprefix('js-')} {plugin.full}"
        )
    if plugin is None and not plugin_id:
        raise ConfigError(f"{_clean(text, 60)} is not installed; see vth plugins js-list")
    return plugin_id if plugin is None else plugin.id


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

    ``name`` is the plugin id. The source is a git ``url`` with a
    ``commit`` and the plugin's ``folder``, or a local ``path``. A source of a catalog gives the
    ``path`` of the folder of plain files it read, the ``commit`` that folder was read at and
    ``source``, the record to write into ``install.json`` (for a catalog ``{"kind": "catalog",
    "id", "url", "index_commit"}``). Nothing is placed: the caller holds ``plugin_lock`` and calls
    ``place`` inside this context. A refusal leaves no folder."""
    pj = _pj()
    plugin_id = str(_host().canonical_id(name))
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
    notice(f"{_shown(name)}: {version} is now the current version")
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
    current. ``name`` is the full id: nothing here can ask whose plugin a bare name is. A former
    address of a repository of the catalog is read at its present one. A dry run writes no version:
    it keeps what it found as ``.reviews/<owner>.<name>.json``."""
    from vector_trading.services.plugin_sources import lookup

    pj = _pj()
    if "/" not in name:
        raise ConfigError(
            f"{_clean(name, 60)!r} is no plugin id in full: give the full id <owner>/<name>"
        )
    name = str(_host().canonical_id(name))
    if url is not None:
        url = lookup.address(url, notice)
    checked_url, checked_commit, local, folder = _check_options(url, commit, path, folder)
    source = _source_record(checked_url, local, folder)
    shown = _names_of(name, source)[0]
    with contextlib.nullcontext() if dry_run else plugin_lock():
        before = _state(name)
        progress("resolve", 5.0, "checking git")
        if checked_url is not None:
            _require_git(checked_url)
            checked_commit = checked_commit or _resolve_head(checked_url)
            found = _host().layout(_folder_of(name, must_exist=False))
            if (
                not dry_run
                and before is not None
                and before["commit"] == checked_commit
                and found.record is not None
                and found.record["source"] == source
            ):
                return _doc("js-install", name, before, before, "unchanged", _manifest_of(name))
        progress("inspect", 20.0, "reading the source")
        at: dict[str, Any] = {
            "url": checked_url, "commit": checked_commit, "path": local, "folder": folder,
        }  # fmt: skip
        if dry_run:
            return _dry_run(name, shown, source, before, at, notice)
        with stage(name, **at) as staged:
            pj._announce(shown, *at.values(), staged.manifest, staged.checks, notice)
            progress("install", 60.0, "copying")
            done = place(staged, action="js-install", notice=notice)
        _drop_review(name)
        return done


def _dry_run(
    name: str,
    shown: str,
    source: dict[str, Any],
    before: dict[str, Any] | None,
    at: dict[str, Any],
    notice: Notice,
) -> dict[str, Any]:
    """Check a source, keep the review of it, and refuse one that failed a check."""
    pj = _pj()
    with pj._open(_host().split_id(name)[1], **at, strict=False) as plugin:
        manifest, checks, problems = plugin.manifest, plugin.checks, plugin.problems
        pj._announce(shown, *at.values(), manifest, checks, notice)
    _keep_review(
        name,
        {
            "manifest": manifest.to_dict(), "source": _source_of(source),
            "commit": at["commit"] or "", "staged_at": _now(),
            "checks": checks, "problems": problems,
        },
    )  # fmt: skip
    if problems:
        raise ConfigError(f"the dry run failed: {'; '.join(problems)}")
    after = {"version": manifest.version, "commit": at["commit"]}
    return _doc("js-install", name, before, after, "dry_run", manifest, shown=shown)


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
    notice(f"{_shown(name)}: {wanted} is current" + (", pinned" if pinned else ""))
    return _doc(action, name, before, _version_state(base, wanted), "changed", _manifest_of(name))


def js_use(name: str, version: str, *, notice: Notice, progress: Progress) -> dict[str, Any]:
    """``vth plugins js-use``: switch to an installed version (a rollback); nothing is read from
    a source and a pin stays."""
    name = _pid(name, "js-use", notice)
    with plugin_lock():
        return _switch(name, version, pin=None, action="js-use", notice=notice)


def js_pin(name: str, version: str | None, *, notice: Notice, progress: Progress) -> dict[str, Any]:
    """``vth plugins js-pin``: pin the current version, or switch to an installed ``version`` and
    pin that; ``js-update --all`` and the update check then skip the plugin."""
    name = _pid(name, "js-pin", notice)
    with plugin_lock():
        return _switch(name, version, pin=True, action="js-pin", notice=notice)


def js_unpin(name: str, *, notice: Notice, progress: Progress) -> dict[str, Any]:
    """``vth plugins js-unpin``: take the pin off; the version stays."""
    name = _pid(name, "js-unpin", notice)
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
    name = _pid(name, "js-prune", notice)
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
        notice(
            f"{_shown(name)}: kept {current['version']}" + (f" and {others[0]}" if others else "")
        )
        status = "changed" if touched or gone else "unchanged"
        return _doc("js-prune", name, state, state, status, _manifest_of(name), pruned=gone)


def js_remove(name: str, *, notice: Notice, progress: Progress) -> dict[str, Any]:
    """``vth plugins js-remove``: delete the plugin's folder with every version; the owner folder
    goes too when nothing else is in it. ``name`` is the plugin id."""
    name = _pid(name, "js-remove", notice)
    with plugin_lock():
        base = _folder_of(name, must_exist=False)
        if not os.path.lexists(base):
            return _doc("js-remove", name, None, None, "unchanged", None)
        before, manifest, shown = _state(name), _manifest_of(name), _shown(name)
        progress("install", 50.0, "removing")
        _remove(base)
        if base.parent != _root():
            with contextlib.suppress(OSError):
                base.parent.rmdir()
        notice(f"{shown}: removed")
        return _doc("js-remove", name, before, None, "changed", manifest, shown=shown)


def _remove(path: Path) -> None:
    if path.is_symlink() or not path.is_dir():
        path.unlink(missing_ok=True)
    else:
        shutil.rmtree(path, ignore_errors=True)
