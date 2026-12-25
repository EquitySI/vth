"""How the JS plugins are laid out in the store, and how that layout is read (Spec 41 section 8.2).

``<owner>/<name>/<version>/`` with the ``current.json`` that names the served version. Two older
layouts stay readable until the first change of the plugin moves it to ``equitysi/<name>/``: the
flat ``<name>/<commit or folder>/`` with ``<name>/install.json``, and ``vth/<name>/``, the folder of
the official owner before ``equitysi``. A plugin is keyed by one string, its id ``owner/name``;
``vth/name`` is ``equitysi/name``, and so is a bare ``name``, only because a flat folder of the
store has no owner: what a person types is read by ``extensions/names.py``. Every path of the store
is built by ``plugin_folder`` and ``version_folder``: no other code joins an owner, a name and a
version. ``services.js_plugins`` serves what this reads; ``services.plugin_js_versions`` changes it.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from vector_trading.errors import ConfigError
from vector_trading.extensions import ids
from vector_trading.extensions.manifest import JsPluginManifest, parse_js_manifest

MANIFEST_FILE: Final = "vth-plugin.json"
#: In ``<name>/``: the version the tab loads, and whether a person pinned it.
CURRENT_FILE: Final = "current.json"
#: In ``<name>/<version>/``: where the files came from. A plugin cannot ship a file of this name.
RECORD_FILE: Final = "install.json"

_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")
_OWNER = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
VERSION_DIR = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
#: ``major.minor.patch[-pre]``, the versions of a catalog (Spec 41 section 15.1); the name of a
#: version folder.
_VERSION = re.compile(r"\d{1,9}\.\d{1,9}\.\d{1,9}(?:-[0-9A-Za-z.-]{1,32})?")
_LEGACY_DIR = re.compile(r"[0-9a-f]{40}|folder")
_COMMIT = re.compile(r"[0-9a-f]{40}")
_SMALL = 100_000


def real_dir(path: Path) -> bool:
    return path.is_dir() and not path.is_symlink()


def split_id(plugin_id: str) -> tuple[str, str]:
    """``(owner, name)`` of a plugin id ``owner/name``; ``vth/name`` is ``equitysi/name``. A bare
    ``name`` is read as ``equitysi/name`` for the store folders written before the owner folders;
    no caller passes on a bare name that a person or a page gave (Spec 41 section 8.6.1).

    This is the one place that holds the rule for an id, so that the rule of the shared id module
    can replace it here and nowhere else. ``ConfigError`` when ``plugin_id`` is not an id."""
    owner, slash, name = plugin_id.rpartition("/")
    if not slash or owner == ids.FORMER_OWNER:
        owner = ids.MAINTAINER_OWNER
    if not _OWNER.fullmatch(owner) or not _NAME.fullmatch(name):
        shown = plugin_id[:60]
        raise ConfigError(
            f"'{shown}' is not a plugin id: use owner/name, in lower-case letters, "
            "digits and hyphens, starting with a letter or digit"
        )
    return owner, name


def canonical_id(plugin_id: str) -> str:
    """The canonical ``owner/name`` of an id or of a bare name."""
    owner, name = split_id(plugin_id)
    return f"{owner}/{name}"


def is_flat_plugin(path: Path) -> bool:
    """A folder of the layout before the owner folders: ``<name>/`` with ``install.json`` or with
    a version folder that holds a manifest, as opposed to an owner folder of plugin folders."""
    if not real_dir(path):
        return False
    if os.path.lexists(path / RECORD_FILE):
        return True
    try:
        return any(
            real_dir(child) and os.path.lexists(child / MANIFEST_FILE) for child in path.iterdir()
        )
    except OSError:
        return False


def _former(root: Path, name: str) -> Path | None:
    """``<root>/vth/<name>``: an official plugin stored under the former official owner, when
    ``<root>/vth`` is an owner folder and not a flat plugin called ``vth``."""
    owner = root / ids.FORMER_OWNER
    folder = owner / name
    if real_dir(owner) and not is_flat_plugin(owner) and real_dir(folder):
        return folder
    return None


def plugin_folder(root: Path, plugin_id: str) -> Path:
    """The folder of a plugin: ``<root>/<owner>/<name>``. For ``equitysi/<name>`` that is not there
    yet and has not been changed since an older layout wrote it, the folder of the former owner
    ``<root>/vth/<name>``, else the flat ``<root>/<name>``.

    The one join of an owner and a name; ``ConfigError`` when ``plugin_id`` is not an id."""
    owner, name = split_id(plugin_id)
    namespaced = root / owner / name
    if owner == ids.MAINTAINER_OWNER and not os.path.lexists(namespaced):
        former = _former(root, name)
        if former is not None:
            return former
        flat = root / name
        if is_flat_plugin(flat):
            return flat
    return namespaced


def version_folder(folder: Path, version: str) -> Path:
    """The folder of one version of a plugin; the one join of a plugin folder and a version."""
    return folder / version


def plugin_layouts(root: Path) -> list[tuple[str, Path]]:
    """``(plugin id, folder)`` of every plugin in the store, sorted by id: the folders
    ``<owner>/<name>``, and the ``vth/<name>`` and flat ``<name>`` folders that are not yet moved
    under ``equitysi``. One id has one folder, the one ``plugin_folder`` gives."""
    found: dict[str, Path] = {}
    if not root.is_dir():
        return []
    official = ids.MAINTAINER_OWNER
    for child in sorted(root.iterdir()):
        if not real_dir(child) or not (_OWNER.fullmatch(child.name) or _NAME.fullmatch(child.name)):
            continue
        if is_flat_plugin(child):
            if _NAME.fullmatch(child.name):
                found.setdefault(f"{official}/{child.name}", child)
            continue
        owner = official if child.name == ids.FORMER_OWNER else child.name
        for plugin in child.iterdir():
            if real_dir(plugin) and _NAME.fullmatch(plugin.name):
                found[f"{owner}/{plugin.name}"] = plugin
    return sorted((key, plugin_folder(root, key)) for key in found)


def valid_version(text: object) -> bool:
    """Whether ``text`` names a version folder: ``major.minor.patch`` and an optional ``-pre``."""
    return isinstance(text, str) and _VERSION.fullmatch(text) is not None


def _newest(folder: Path) -> Path | None:
    """The folder of a plugin that was written last: the host's pick when no ``current.json``
    names one (the layout before the version store)."""
    found = [
        child for child in folder.iterdir() if real_dir(child) and VERSION_DIR.fullmatch(child.name)
    ]
    if not found:
        return None
    return max(found, key=lambda child: (child.stat().st_mtime_ns, child.name))


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > _SMALL:
            return None
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return document if isinstance(document, dict) else None


def _record(document: dict[str, Any], commit: str | None) -> dict[str, Any] | None:
    """The fields of an install record that the reader uses; ``None`` when it is not one."""
    source = document.get("source")
    stamp = document.get("installed_at")
    if not isinstance(source, dict):
        return None
    checks = document.get("checks")
    return {
        "source": source,
        "commit": commit,
        "folder": document.get("folder"),
        "checks": checks if isinstance(checks, dict) else None,
        "installed_at": stamp if isinstance(stamp, str) else None,
    }


def read_record(directory: Path) -> dict[str, Any] | None:
    """``<name>/<version>/install.json``: the source, the commit and when it was installed;
    ``None`` when the folder has none or a wrong one."""
    document = _read_json(directory / RECORD_FILE)
    if document is None:
        return None
    commit = document.get("commit")
    if commit is not None and not (isinstance(commit, str) and _COMMIT.fullmatch(commit)):
        return None
    return _record(document, commit)


def _legacy_record(folder: Path, directory: str) -> dict[str, Any] | None:
    """``<name>/install.json`` of the layout before the version store, if it names ``directory``."""
    document = _read_json(folder / RECORD_FILE)
    if document is None or document.get("dir") != directory:
        return None
    return _record(document, directory if _COMMIT.fullmatch(directory) else None)


def read_current(folder: Path) -> tuple[dict[str, Any] | None, str | None]:
    """``current.json`` of a plugin: ``({"version", "pinned", "installed_at"}, None)``,
    ``(None, None)`` when there is none, and ``(None, <error>)`` when the file is not valid."""
    path = folder / CURRENT_FILE
    if not path.exists() and not path.is_symlink():
        return None, None
    document = _read_json(path)
    version = None if document is None else document.get("version")
    pinned = None if document is None else document.get("pinned")
    if document is None or not valid_version(version) or not isinstance(pinned, bool):
        return None, f"{CURRENT_FILE} is not valid."
    stamp = document.get("installed_at")
    return {"version": version, "pinned": pinned, "installed_at": stamp}, None


def _epoch_text() -> str:
    return "1970-01-01T00:00:00Z"


def installed_versions(folder: Path) -> tuple[dict[str, Any], ...]:
    """The version folders of a plugin, newest ``installed_at`` first: ``{version, commit,
    installed_at}`` each. A folder with no valid record is listed with no commit and the epoch."""
    found = []
    for child in folder.iterdir():
        if real_dir(child) and _VERSION.fullmatch(child.name):
            record = read_record(child)
            stamp = record["installed_at"] if record else None
            found.append(
                {
                    "version": child.name,
                    "commit": record["commit"] if record else None,
                    "installed_at": stamp or _epoch_text(),
                }
            )
    found.sort(key=lambda row: (row["installed_at"], row["version"]), reverse=True)
    return tuple(found)


@dataclass(frozen=True)
class Layout:
    """What one plugin folder holds: the folder that is served (``None`` when there is none), its
    name (``current``), the pin, the installed versions and the record of the served folder."""

    directory: Path | None
    current: str | None
    pinned: bool
    commit: str | None
    versions: tuple[dict[str, Any], ...]
    record: dict[str, Any] | None
    error: str | None
    legacy: bool


def layout(folder: Path) -> Layout:
    """Read the plugin folder ``<root>/<name>``: ``current.json`` names the served version; with
    none, the newest folder of the layout before the version store is served."""
    if not real_dir(folder):
        return Layout(None, None, False, None, (), None, "no files are installed.", False)
    versions = installed_versions(folder)
    current, bad = read_current(folder)
    if bad is not None:
        return Layout(None, None, False, None, versions, None, bad, False)
    if current is not None:
        directory = version_folder(folder, current["version"])
        if not real_dir(directory):
            error = f"the current version {current['version']} is not installed."
            return Layout(None, current["version"], current["pinned"], None, versions, None,
                          error, False)  # fmt: skip
        record = read_record(directory)
        commit = record["commit"] if record else None
        return Layout(directory, current["version"], current["pinned"], commit, versions, record,
                      None, False)  # fmt: skip
    newest = _newest(folder)
    if newest is None:
        return Layout(None, None, False, None, versions, None, "no files are installed.", True)
    directory = newest
    name = directory.name
    if _VERSION.fullmatch(name):
        record = read_record(directory)
        commit = record["commit"] if record else None
        return Layout(directory, name, False, commit, versions, record, None, False)
    record = _legacy_record(folder, name)
    commit = None if name == "folder" else name
    return Layout(directory, name, False, commit, versions, record, None, True)


def read_manifest(directory: Path, name: str) -> JsPluginManifest:
    file = directory / MANIFEST_FILE
    if file.is_symlink() or not file.is_file():
        raise ConfigError(f"{MANIFEST_FILE} is missing.")
    manifest = parse_js_manifest(file.read_text(encoding="utf-8"))
    if manifest.name != name:
        raise ConfigError(f"the manifest names '{manifest.name}', not '{name}'.")
    entry = directory / manifest.entry
    if entry.is_symlink() or not entry.is_file():
        raise ConfigError(f"the entry file {manifest.entry} is missing.")
    return manifest


def _item(name: str, found: Layout) -> dict[str, Any]:
    """The item of ``vt.plugins.js.list.v1`` (Spec 41 section 9.3) for one folder."""
    item: dict[str, Any] = {
        "name": name,
        "title": name,
        "version": "",
        "commit": None,
        "entry": "",
        "icon": "plugin",
        "host_api": 1,
        "permissions": [],
        "connect": [],
        "sends": "",
        "status": "broken",
        "error": None,
    }
    if found.directory is None:
        item["error"] = f"ConfigError: {found.error or 'no files are installed.'}"
        return item
    item["commit"] = found.commit
    try:
        manifest = read_manifest(found.directory, name)
    except (ConfigError, OSError, UnicodeDecodeError) as exc:
        item["error"] = f"{type(exc).__name__}: {exc}"[:500]
        return item
    item.update(manifest.to_dict())
    del item["schema"]
    item["status"] = "ok"
    return item


def list_installed(root: Path) -> list[dict[str, Any]]:
    """Every installed plugin, sorted by id, each with the fields of ``js-list`` items."""
    return [row for _id, _found, row in plugin_rows(root)]


def plugin_rows(root: Path) -> list[tuple[str, Layout, dict[str, Any]]]:
    """``(plugin id, layout, item)`` of every plugin, sorted by id: what ``js-list`` reads."""
    rows = []
    for plugin, folder in plugin_layouts(root):
        found = layout(folder)
        rows.append((plugin, found, _item(folder.name, found)))
    return rows


def alias(folder: Path, found: Layout, segment: str) -> Path | None:
    """The folder a URL segment other than a folder name reaches: ``folder`` is the served folder
    of a plugin that was installed from a local path, and a 40-character commit is the version
    that was installed from it. They keep the addresses of the layout before the version store."""
    if segment == "folder" and found.directory is not None and found.commit is None:
        return found.directory
    if _COMMIT.fullmatch(segment):
        for row in found.versions:
            if row["commit"] == segment:
                return version_folder(folder, str(row["version"]))
    return None
