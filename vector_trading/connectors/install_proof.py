"""Which package a connector class came from, proved by its install (Spec 33 section 14.11).

``demo_guard.require_order_right`` asks here whether the class that serves a connector id is the one
the id's package ships. What a plugin says about itself is not read: the answer comes from

1. the entry point that loaded the class. ``discovery`` records the distribution of each class it
   loads, and the digest of the distribution's ``RECORD`` at that moment;
2. the source of the install: ``direct_url.json`` names the official repository and a commit that
   the catalog copy on this machine lists for the package, or the package is in the bundle record
   (``vector_trading/bundled_plugins.json``) of the installed core;
3. the files: each has the SHA-256 that ``RECORD`` states, and no other module lies beside them.

Everything is read from this machine: no request is made. A file that is missing or cannot be read
proves nothing, and the class may then read an account and place no order.
"""

from __future__ import annotations

import base64
import csv
import hashlib
import json
import logging
import re
import sys
import weakref
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path, PurePosixPath
from typing import Any, Final

__all__ = [
    "BUNDLE_FILE",
    "Bundled",
    "Origin",
    "bundled",
    "official_repositories",
    "origin_of",
    "package_name",
    "problem",
    "record_origin",
]

logger = logging.getLogger(__name__)

#: The packages the core was shipped with; written by the release, read from the installed core.
BUNDLE_FILE: Final = Path(__file__).resolve().parents[1] / "bundled_plugins.json"

_COMMIT: Final = re.compile(r"[0-9a-f]{40}")
_SHA256: Final = re.compile(r"[0-9a-f]{64}")
_CORE: Final = "vector_trading"
_RECORD: Final = "RECORD"
_CACHE_FOLDER: Final = "__pycache__"
#: What Python can import: a file of one of these kinds must be in ``RECORD``.
_MODULES: Final = (".py", ".pyc", ".so", ".pyd")


@dataclass(frozen=True)
class Origin:
    """The distribution whose entry point loaded a class, as it was at that moment."""

    package: str
    record: str


@dataclass(frozen=True)
class Bundled:
    """One line of the bundle record: a package, its version, and its files with their SHA-256."""

    package: str
    version: str
    commit: str
    files: Mapping[str, str]


#: The origin of each class an entry point gave. The first one stands: a class cannot change its
#: package while the process runs.
_ORIGINS: weakref.WeakKeyDictionary[type, Origin] = weakref.WeakKeyDictionary()


def package_name(name: str) -> str:
    """The normalized form of a distribution name: ``Equitysi.X`` and ``equitysi-x`` are one."""
    return re.sub(r"[-_.]+", "-", name).lower()


def _record_digest(dist: metadata.Distribution) -> str | None:
    text = dist.read_text(_RECORD)
    return None if text is None else hashlib.sha256(text.encode("utf-8")).hexdigest()


def record_origin(cls: type, dist: metadata.Distribution | None) -> None:
    """Remember that the entry point of ``dist`` gave ``cls``; only ``discovery`` calls this."""
    if dist is None or cls in _ORIGINS:
        return
    name = dist.metadata["Name"]
    if isinstance(name, str) and name:
        _ORIGINS[cls] = Origin(name, _record_digest(dist) or "")


def origin_of(cls: type) -> Origin | None:
    """Where ``cls`` was loaded from, or ``None`` for a class no entry point gave."""
    return _ORIGINS.get(cls)


# ------------------------------------------------------------------------------------- the source


def _bundle_line(item: Any) -> Bundled:
    files = {str(entry["name"]): str(entry["sha256"]) for entry in item["files"]}
    found = Bundled(str(item["package"]), str(item["version"]), str(item["commit"]), files)
    if not files or len(files) != len(item["files"]):
        raise ValueError("no files, or a file named twice")
    if any(_SHA256.fullmatch(digest) is None for digest in files.values()):
        raise ValueError("a digest is not a SHA-256")
    return found


def bundled(path: Path | None = None) -> tuple[Bundled, ...]:
    """The bundle record; a missing file is an empty one, and so is one that cannot be read."""
    try:
        document = json.loads((path or BUNDLE_FILE).read_text(encoding="utf-8"))
        return tuple(_bundle_line(item) for item in document)
    except FileNotFoundError:
        return ()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        logger.warning("the bundle record cannot be read: %s", type(exc).__name__)
        return ()


def official_repositories() -> frozenset[str]:
    """The repositories an ordering package is installed from: the list the core ships
    (``data/plugin_sources.default.json``). It is data because the code names no repository (Spec
    37 section 2); no command, setting or plugin changes it."""
    from vector_trading.services.plugin_sources.registry import DEFAULT_LIST, parse_list

    return frozenset(item["url"] for item in parse_list(DEFAULT_LIST.read_text(encoding="utf-8")))


def _listed(package: str) -> Mapping[str, str | None]:
    """The commits the catalog copy on this machine lists for ``package``, each with its folder."""
    from vector_trading.services.plugin_packages import cached_entry

    entry = cached_entry(package)
    if entry is None or package_name(entry.name) != package_name(package):
        return {}
    return {
        version.commit: version.folder or entry.folder
        for version in entry.versions
        if version.commit is not None
    }


def _source_problem(
    dist: metadata.Distribution, package: str, listed: Callable[[str], Mapping[str, str | None]]
) -> str | None:
    """Why ``direct_url.json`` does not name a listed commit of the official repository."""
    try:
        document = json.loads(dist.read_text("direct_url.json") or "null")
    except ValueError:
        document = None
    if not isinstance(document, dict) or not isinstance(document.get("vcs_info"), dict):
        return "it was not installed from the official plugin repository"
    vcs = document["vcs_info"]
    if vcs.get("vcs") != "git" or document.get("url") not in official_repositories():
        return "it was not installed from the official plugin repository"
    commit = vcs.get("commit_id")
    if not isinstance(commit, str) or _COMMIT.fullmatch(commit) is None:
        return "its install names no commit"
    known = listed(package)
    if commit not in known:
        return "the plugin catalog on this computer does not list the installed commit"
    folder = known[commit]
    if folder is not None and document.get("subdirectory") != folder:
        return "it was installed from another folder than the plugin catalog lists"
    return None


# -------------------------------------------------------------------------------------- the files


def _stated(dist: metadata.Distribution) -> dict[str, str | None] | None:
    """``{file: SHA-256 in hex, or None}`` of ``RECORD``; ``None`` when it cannot be used."""
    text = dist.read_text(_RECORD)
    if not text:
        return None
    found: dict[str, str | None] = {}
    try:
        for row in csv.reader(text.splitlines()):
            name, stated = row[0], row[1]
            if name in found:
                return None
            kind, _, value = stated.partition("=")
            digest = None
            if kind == "sha256":
                digest = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)).hex()
            elif stated:
                return None
            found[name] = digest
    except (ValueError, IndexError, csv.Error):
        return None
    return found


def _may_lack_hash(name: str) -> bool:
    """Only ``RECORD`` itself and the byte code that the installer compiled have no digest."""
    path = PurePosixPath(name)
    if path.name == _RECORD and path.parent.name.endswith(".dist-info"):
        return True
    return path.suffix == ".pyc" and path.parent.name == _CACHE_FOLDER


def _files(
    dist: metadata.Distribution, stated: Mapping[str, str | None]
) -> tuple[str | None, set[Path]]:
    """Why the files on disk are not those of ``RECORD``, and the files that are."""
    good: set[Path] = set()
    folders: set[Path] = set()
    for name, digest in stated.items():
        path = Path(str(dist.locate_file(name)))
        if digest is None:
            if not _may_lack_hash(name):
                return f"its RECORD states no hash for {PurePosixPath(name).name}", set()
            continue
        try:
            content = path.read_bytes()
        except OSError:
            return f"its file {PurePosixPath(name).name} cannot be read", set()
        if hashlib.sha256(content).hexdigest() != digest:
            return f"its file {PurePosixPath(name).name} is not the one that was installed", set()
        good.add(path.resolve())
        parts = PurePosixPath(name).parts
        if path.suffix in _MODULES and len(parts) > 1 and ".." not in parts:
            folders.add(path.parent.resolve())
    for folder in sorted(folders):
        for path in sorted(folder.iterdir()):
            if path.suffix in _MODULES and path.resolve() not in good:
                return f"the file {path.name} beside its modules is not part of it", set()
    return None, good


def _class_problem(cls: type, good: set[Path]) -> str | None:
    """Why ``cls`` or a class it is built on is not code of the proved files, or ``None``."""
    for base in cls.__mro__:
        top = base.__module__.partition(".")[0]
        if top == _CORE or top in sys.stdlib_module_names:
            continue
        source = getattr(sys.modules.get(base.__module__), "__file__", None)
        if not isinstance(source, str) or Path(source).resolve() not in good:
            return f"its class {base.__qualname__} is not in a file of the package"
    return None


def _bundle_holds(dist: metadata.Distribution, stated: Mapping[str, str | None]) -> bool:
    """Whether the bundle record names this package at this version with exactly these files."""
    name = package_name(dist.metadata["Name"])
    hashed = {file: digest for file, digest in stated.items() if digest is not None}
    return any(
        package_name(line.package) == name
        and line.version == dist.version
        and all(hashed.get(file) == digest for file, digest in line.files.items())
        and all(file in line.files for file in hashed if PurePosixPath(file).suffix in _MODULES)
        for line in bundled()
    )


def problem(
    cls: type,
    package: str,
    listed: Callable[[str], Mapping[str, str | None]] = _listed,
) -> str | None:
    """Why ``cls`` is not proved to be the class that ``package`` ships, or ``None``.

    The answer ends a sentence about the package, such as "its file x.py cannot be read".
    ``listed`` is the catalog copy on this machine: the commits of a package and their folders.
    """
    origin = origin_of(cls)
    if origin is None:
        return "it was not loaded from an installed package"
    if package_name(origin.package) != package_name(package):
        return f"it comes from the package '{origin.package}'"
    try:
        # One folder may be on the path twice; that is still one install.
        found = {
            (str(Path(str(dist.locate_file(""))).resolve()), dist.version): dist
            for dist in metadata.distributions(name=package)
        }
        if len(found) != 1:
            return f"the package is installed {len(found)} times"
        (dist,) = found.values()
        if (_record_digest(dist) or "") != origin.record:
            return "the package changed after this program started; start it again"
        stated = _stated(dist)
        if stated is None:
            return "its RECORD cannot be read"
        if not _bundle_holds(dist, stated):
            why = _source_problem(dist, package, listed)
            if why is not None:
                return why
        why, good = _files(dist, stated)
        return why or _class_problem(cls, good)
    except Exception as exc:  # whatever is wrong, the package is not proved
        logger.warning("the install of %s was not proved: %s", package, type(exc).__name__)
        return f"its install cannot be read ({type(exc).__name__})"
