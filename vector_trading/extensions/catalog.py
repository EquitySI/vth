"""The plugin catalog and the source seam (Spec 41 section 15).

One catalog document, ``vth.plugin.catalog.v1``, lists the plugins of a source for one family:
JS plugins (a version is a folder, ``plugins/<name>/<version>``) or Python packages (a version is
a commit of the package's folder). ``parse_catalog`` reads its text and refuses every catalog that
breaks a rule, so a bad catalog never reaches the installer. The module reads no disk and opens no
network: the folder check of a JS catalog runs through a reader the caller gives (a source reads
blobs of one pinned revision). ``PluginSource`` is the seam a source implements; the list of
sources is a fixed list shipped as data (``parse_source_list``), never edited by a person.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, Literal, Protocol, runtime_checkable

from vector_trading.errors import ConfigError
from vector_trading.extensions.contracts import FOLDER_OF_KIND, FOLDER_PATTERN, KINDS
from vector_trading.extensions.manifest import parse_js_manifest

__all__ = [
    "CATALOG_SCHEMA",
    "Catalog",
    "CatalogEntry",
    "CatalogVersion",
    "Family",
    "PluginSource",
    "SourceEntry",
    "Staged",
    "parse_catalog",
    "parse_source_list",
    "version_key",
]

#: The ``schema`` of a catalog document (``plugins/index.json``, ``index.json``).
CATALOG_SCHEMA: Final = "vth.plugin.catalog.v1"

Family = Literal["js", "python"]

_WHERE = "catalog"
_NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
_PYTHON_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_VERSION = re.compile(
    r"(?P<major>\d{1,9})\.(?P<minor>\d{1,9})\.(?P<patch>\d{1,9})(?:-(?P<pre>[0-9A-Za-z.-]{1,32}))?"
)
_COMMIT = re.compile(r"[0-9a-f]{40}")
_SOURCE_ID = re.compile(r"[a-z0-9-]{1,32}")
_URL = re.compile(r"https://[A-Za-z0-9.-]+(?::[0-9]{1,5})?(?:/[A-Za-z0-9._~-]+)+/?")
_MAX_BYTES = 1_000_000
_MAX_PLUGINS = 200
_MAX_VERSIONS = 200
_MAX_SOURCES = 16
_TOP_KEYS = frozenset({"schema", "plugins"})
_JS_KEYS = frozenset({"name", "title", "kind", "latest", "versions"})
_JS_REQUIRED = frozenset({"name", "title", "latest", "versions"})
_PYTHON_KEYS = frozenset({"name", "title", "kind", "folder", "latest", "versions"})
_JS_VERSION_KEYS = frozenset({"version", "folder", "yanked"})
_PYTHON_VERSION_KEYS = frozenset({"version", "commit", "yanked"})
_SOURCE_KEYS = frozenset({"id", "kind", "url", "title"})


@dataclass(frozen=True)
class CatalogVersion:
    """One released version. A JS version has a ``folder`` (``plugins/<name>/<version>``) and a
    Python version has a ``commit`` (40 hex); the other is ``None``. A yanked version is never
    latest and installs only when it is named."""

    version: str
    folder: str | None
    commit: str | None
    yanked: bool


@dataclass(frozen=True)
class CatalogEntry:
    """One plugin or package: its ``latest`` and every released version, oldest first.

    ``kind`` is ``js``, ``source``, ``execution`` or ``connector``; ``folder`` is the package's
    folder in its repository (``data/<name>``) and is ``None`` for a JS plugin."""

    name: str
    title: str
    kind: str
    folder: str | None
    latest: str
    versions: tuple[CatalogVersion, ...]

    def version(self, version: str) -> CatalogVersion:
        """The released ``version``, yanked or not; ``ConfigError`` for one never released."""
        for item in self.versions:
            if item.version == version:
                return item
        known = ", ".join(v.version for v in self.versions)
        raise ConfigError(f"{self.name} has no version {version}; released versions: {known}.")

    def resolve(self, requested: str | None) -> CatalogVersion:
        """``None`` or ``"latest"`` give the latest; any other text names a version, and a yanked
        version resolves only that way (Spec 41 section 15)."""
        if requested is None or requested == "latest":
            return self.version(self.latest)
        return self.version(requested)


@dataclass(frozen=True)
class Catalog:
    """What one source holds at one ``revision`` (a commit SHA, or any opaque pin of a service)."""

    source_id: str
    family: Family
    revision: str
    plugins: tuple[CatalogEntry, ...]

    def find(self, name: str) -> CatalogEntry:
        """The plugin called ``name``; ``ConfigError`` when the source does not hold it."""
        for entry in self.plugins:
            if entry.name == name:
                return entry
        raise ConfigError(f"the source {self.source_id} holds no {self.family} plugin {name}.")


@dataclass(frozen=True)
class Staged:
    """A temporary folder of plain files for one JS version, read at ``revision``."""

    path: Path
    revision: str


@dataclass(frozen=True)
class SourceEntry:
    """One line of the shipped source list: where the catalog of one family is read."""

    id: str
    kind: Family
    url: str
    title: str


@runtime_checkable
class PluginSource(Protocol):
    """Where plugins come from. The core installer is source-agnostic: it checks and copies the
    folder ``stage`` fills and writes the install record; it reads nothing else of a source.

    ``id`` matches ``^[a-z0-9-]+$`` and ``kind`` is the family the source serves. ``url`` is the
    repository, ``hosts`` are what the source connects to and ``sends`` is one sentence on what
    leaves the machine; both are shown to the person in the review. ``catalog`` is read-only and
    has no side effect. ``stage`` writes the files of one JS version, read at ``revision``, into
    the empty folder ``into``; a Python source never stages, because pip builds a package from
    the ``url``, the entry's ``folder`` and the version's ``commit`` (Spec 37 section 6)."""

    id: str
    kind: Family
    url: str
    hosts: tuple[str, ...]
    sends: str

    def catalog(self) -> Catalog: ...

    def stage(self, name: str, version: str, revision: str, into: Path) -> Staged: ...


def version_key(version: str) -> tuple[int, int, int, int, tuple[tuple[int, int, str], ...]]:
    """A sort key for ``major.minor.patch[-pre]`` by semver precedence: a release is above its
    prereleases, numeric identifiers compare as numbers and sit below text ones."""
    match = _VERSION.fullmatch(version)
    if match is None:
        raise ConfigError(
            f"{version!r} is not a version (major.minor.patch with an optional -pre)."
        )
    pre = match.group("pre")
    identifiers = tuple(
        (0, int(part), "") if part.isdigit() else (1, 0, part) for part in (pre or "").split(".")
    )
    return (
        int(match.group("major")),
        int(match.group("minor")),
        int(match.group("patch")),
        0 if pre else 1,
        identifiers if pre else (),
    )


def _is_prerelease(version: str) -> bool:
    match = _VERSION.fullmatch(version)
    return match is not None and match.group("pre") is not None


def _reject(message: str) -> ConfigError:
    return ConfigError(f"{_WHERE}: {message}")


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    keys = [key for key, _ in pairs]
    if len(set(keys)) != len(keys):
        repeated = sorted({k for k in keys if keys.count(k) > 1})
        raise ValueError(f"repeats the key {', '.join(repeated)}")
    return dict(pairs)


def _object(
    value: Any, where: str, known: frozenset[str], required: frozenset[str]
) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise _reject(f"{where} must be a JSON object.")
    extra = sorted(set(value) - known)
    if extra:
        raise _reject(
            f"{where} has unknown key {', '.join(extra)}; known: {', '.join(sorted(known))}."
        )
    missing = sorted(required - set(value))
    if missing:
        raise _reject(f"{where} is missing {', '.join(missing)}.")
    return value


def _version(where: str, value: Any, key: str) -> str:
    if not isinstance(value, str) or not _VERSION.fullmatch(value):
        raise _reject(f"{where}: {key} {value!r} must look like 1.0.0 or 1.0.0-rc.1.")
    return value


def _title(where: str, value: Any) -> str:
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > 80
        or any(ord(c) < 32 or ord(c) == 127 for c in value)
    ):
        raise _reject(f"{where}: title must be one line of 1 to 80 characters.")
    return value.strip()


def _entry_header(
    raw: Any, index: int, family: Family
) -> tuple[dict[str, Any], str, str, str, str | None]:
    """The checked fields every entry has: the object, its name, kind, title and folder."""
    where = f"plugins[{index}]"
    if not isinstance(raw, dict):
        raise _reject(f"{where} must be a JSON object.")
    if family == "js":
        item = _object(raw, where, _JS_KEYS, _JS_REQUIRED)
        kind = item.get("kind", "js")
        if kind != "js":
            raise _reject(f"{where}: kind must be js in a JS catalog; found {kind!r}.")
        pattern, limit = _NAME, 48
    else:
        item = _object(raw, where, _PYTHON_KEYS, _PYTHON_KEYS)
        kind = item["kind"]
        if kind not in KINDS:
            raise _reject(f"{where}: kind must be one of {', '.join(KINDS)}; found {kind!r}.")
        pattern, limit = _PYTHON_NAME, 64
    name = item["name"]
    if not isinstance(name, str) or not pattern.fullmatch(name) or len(name) > limit:
        raise _reject(
            f"{where}: name must be lower-case letters, digits and hyphens, starting with a "
            f"letter or digit, at most {limit} characters."
        )
    folder: str | None = None
    if family == "python":
        folder = item["folder"]
        expected = FOLDER_OF_KIND[kind]
        if (
            not isinstance(folder, str)
            or not re.fullmatch(FOLDER_PATTERN, folder)
            or not folder.startswith(f"{expected}/")
        ):
            raise _reject(
                f"plugin {name}: folder must look like {expected}/<name> for a {kind} "
                f"package; found {folder!r}."
            )
    return item, name, kind, _title(f"plugin {name}", item["title"]), folder


def _versions(name: str, family: Family, listed: Any) -> list[CatalogVersion]:
    where = f"plugin {name}"
    if not isinstance(listed, list) or not 0 < len(listed) <= _MAX_VERSIONS:
        raise _reject(f"{where}: versions must be a list of 1 to {_MAX_VERSIONS} entries.")
    out: list[CatalogVersion] = []
    for position, raw in enumerate(listed):
        at = f"{where}, versions[{position}]"
        if family == "js":
            item = _object(raw, at, _JS_VERSION_KEYS, frozenset({"version", "folder"}))
            number = _version(at, item["version"], "version")
            folder = item["folder"]
            if folder != f"plugins/{name}/{number}":
                raise _reject(f"{at}: folder must be plugins/{name}/{number}; found {folder!r}.")
            locator: tuple[str | None, str | None] = (folder, None)
        else:
            if isinstance(raw, dict) and "folder" in raw:
                raise _reject(
                    f"{at}: a Python version has a commit, not a folder; "
                    "the package's folder is a field of the plugin."
                )
            item = _object(raw, at, _PYTHON_VERSION_KEYS, frozenset({"version", "commit"}))
            number = _version(at, item["version"], "version")
            commit = item["commit"]
            if not isinstance(commit, str) or not _COMMIT.fullmatch(commit):
                raise _reject(
                    f"{at}: commit must be 40 lower-case hex characters; found {commit!r}."
                )
            locator = (None, commit)
        yanked = item.get("yanked", False)
        if not isinstance(yanked, bool):
            raise _reject(f"{at}: yanked must be true or false.")
        out.append(CatalogVersion(number, locator[0], locator[1], yanked))
    numbers = [v.version for v in out]
    if len(set(numbers)) != len(numbers):
        raise _reject(f"{where}: versions repeats a version.")
    if family == "python":
        commits = [v.commit for v in out]
        if len(set(commits)) != len(commits):
            raise _reject(f"{where}: two versions name the same commit.")
    return out


def _check_latest(name: str, latest: str, versions: list[CatalogVersion]) -> None:
    where = f"plugin {name}"
    current = next((v for v in versions if v.version == latest), None)
    if current is None:
        raise _reject(f"{where}: latest {latest} is not one of its versions.")
    if current.yanked:
        raise _reject(f"{where}: latest {latest} is yanked; a yanked version is never latest.")
    releases = [v for v in versions if not v.yanked and not _is_prerelease(v.version)]
    if not releases:
        raise _reject(
            f"{where}: no version is a release that is not yanked, so there is no latest."
        )
    highest = max(releases, key=lambda v: version_key(v.version))
    if highest.version != latest:
        raise _reject(
            f"{where}: latest is {latest}, but the highest release that is not yanked is "
            f"{highest.version}; latest is computed, not chosen."
        )


def _check_folders(
    name: str, versions: list[CatalogVersion], manifest_of: Callable[[str], str | None]
) -> None:
    where = f"plugin {name}"
    for released in versions:
        folder = released.folder or ""
        text = manifest_of(folder)
        if text is None:
            raise _reject(f"{where}: the folder {folder} does not exist.")
        try:
            manifest = parse_js_manifest(text)
        except ConfigError as exc:
            raise _reject(f"{where}: {folder}/vth-plugin.json is not valid ({exc}).") from exc
        if manifest.name != name or manifest.version != released.version:
            raise _reject(
                f"{where}: {folder}/vth-plugin.json names {manifest.name} "
                f"{manifest.version}, not {name} {released.version}."
            )


def _entry(
    raw: Any,
    index: int,
    family: Family,
    manifest_of: Callable[[str], str | None] | None,
) -> CatalogEntry:
    item, name, kind, title, folder = _entry_header(raw, index, family)
    latest = _version(f"plugin {name}", item["latest"], "latest")
    versions = _versions(name, family, item["versions"])
    if family == "js":
        if manifest_of is None:
            raise TypeError("a JS catalog needs manifest_of to check that each folder exists.")
        _check_folders(name, versions, manifest_of)
    _check_latest(name, latest, versions)
    ordered = tuple(sorted(versions, key=lambda v: version_key(v.version)))
    return CatalogEntry(name, title, kind, folder, latest, ordered)


def parse_catalog(
    text: str,
    *,
    family: Family,
    source_id: str,
    revision: str,
    manifest_of: Callable[[str], str | None] | None = None,
) -> Catalog:
    """The ``Catalog`` of a catalog document read at ``revision`` (Spec 41 section 15).

    ``family`` is what the source serves: a ``js`` catalog holds only JS plugins and a ``python``
    catalog only Python packages, so a plugin repository cannot list a package that runs code.
    For ``js``, ``manifest_of(folder)`` is required: it gives the ``vth-plugin.json`` text of a
    version folder at that revision, or ``None`` when the folder does not exist, so the parser
    opens no file or network itself. For ``python`` it is not used: a package's name and version
    at its commit are checked by the CI of the packages repository.

    Rules: ``schema`` is ``vth.plugin.catalog.v1``; unknown keys and repeated keys are refused;
    names and versions are unique; a version is ``major.minor.patch`` with an optional ``-pre``.
    A JS version has only a ``folder``, ``plugins/<name>/<version>``, that exists and holds a
    manifest of the same name and version. A Python plugin has a ``kind`` (``source``,
    ``execution`` or ``connector``) and a ``folder`` (``data/<name>``, ``execution/<name>`` or
    ``broker/<name>`` to match the kind), and each version has only a ``commit`` of 40 lower-case
    hex characters, never a ``folder``. ``latest`` is one of the versions, is not yanked, and is
    the highest version that is neither a prerelease nor yanked."""
    if family not in ("js", "python"):
        raise ConfigError(f"family must be js or python; found {family!r}.")
    if family == "js" and manifest_of is None:
        raise TypeError("a JS catalog needs manifest_of to check that each folder exists.")
    if not _SOURCE_ID.fullmatch(source_id):
        raise ConfigError(f"source id {source_id!r} must match ^[a-z0-9-]+$ (at most 32).")
    if not revision.strip() or len(revision) > 128 or any(ord(c) < 33 for c in revision):
        raise ConfigError("the revision of a catalog must be one token of at most 128 characters.")
    if len(text.encode("utf-8")) > _MAX_BYTES:
        raise _reject(f"is larger than {_MAX_BYTES} bytes.")
    try:
        document = json.loads(text, object_pairs_hook=_no_duplicate_keys)
    except ValueError as exc:
        raise _reject(f"is not valid JSON ({exc}).") from exc
    top = _object(document, "the catalog", _TOP_KEYS, _TOP_KEYS)
    if top["schema"] != CATALOG_SCHEMA:
        raise _reject(f"schema must be {CATALOG_SCHEMA!r}; found {top['schema']!r}.")
    listed = top["plugins"]
    if not isinstance(listed, list) or len(listed) > _MAX_PLUGINS:
        raise _reject(f"plugins must be a list of at most {_MAX_PLUGINS} entries.")
    entries = tuple(_entry(raw, index, family, manifest_of) for index, raw in enumerate(listed))
    names = [entry.name for entry in entries]
    if len(set(names)) != len(names):
        raise _reject("plugins repeats a name.")
    return Catalog(source_id, family, revision, entries)


def parse_source_list(text: str) -> tuple[SourceEntry, ...]:
    """The shipped list of default sources (``vector_trading/data/plugin_sources.default.json``).

    A JSON list of ``{id, kind, url, title?}``. ``kind`` is ``js`` or ``python`` and ``(id, kind)``
    is unique; ``url`` is an ``https://`` repository URL by the rule of Spec 37 section 4 (no
    user, password, query, fragment, ``.`` or ``..`` segment; a trailing ``/`` is dropped). The
    list is fixed data: no person and no program edits it at run time, and no command adds to it."""
    where = "plugin_sources.default.json"
    try:
        document = json.loads(text, object_pairs_hook=_no_duplicate_keys)
    except ValueError as exc:
        raise ConfigError(f"{where}: is not valid JSON ({exc}).") from exc
    if not isinstance(document, list) or not 0 < len(document) <= _MAX_SOURCES:
        raise ConfigError(f"{where}: must be a list of 1 to {_MAX_SOURCES} sources.")
    out: list[SourceEntry] = []
    for index, raw in enumerate(document):
        at = f"{where}, [{index}]"
        if not isinstance(raw, dict):
            raise ConfigError(f"{at}: must be a JSON object.")
        extra = sorted(set(raw) - _SOURCE_KEYS)
        missing = sorted({"id", "kind", "url"} - set(raw))
        if extra or missing:
            raise ConfigError(
                f"{at}: "
                + (f"unknown key {', '.join(extra)}. " if extra else "")
                + (f"missing {', '.join(missing)}." if missing else "")
            )
        source_id, kind, url = raw["id"], raw["kind"], raw["url"]
        if not isinstance(source_id, str) or not _SOURCE_ID.fullmatch(source_id):
            raise ConfigError(f"{at}: id must match ^[a-z0-9-]+$ (at most 32).")
        if kind not in ("js", "python"):
            raise ConfigError(f"{at}: kind must be js or python; found {kind!r}.")
        if (
            not isinstance(url, str)
            or not _URL.fullmatch(url)
            or any(part in (".", "..") for part in url.split("/")[3:])
        ):
            raise ConfigError(
                f"{at}: url must look like https://host/owner/repo: no user, password, query, "
                "fragment, dot segment or spaces."
            )
        title = raw.get("title", source_id)
        if not isinstance(title, str) or not title.strip() or len(title) > 80:
            raise ConfigError(f"{at}: title must be one line of 1 to 80 characters.")
        out.append(SourceEntry(source_id, kind, url.rstrip("/"), title.strip()))
    keys = [(entry.id, entry.kind) for entry in out]
    if len(set(keys)) != len(keys):
        raise ConfigError(f"{where}: repeats an id for the same kind.")
    return tuple(out)
