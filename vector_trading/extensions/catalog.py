"""The plugin catalog and the source seam (Spec 41 section 15).

One catalog document, ``vth.plugin.catalog.v1``, lists the plugins of a source for one family:
JS plugins (a version is a folder, ``plugins/<owner>/<name>/<version>``) or Python packages (a
version is a commit of the package's folder). An entry has an ``owner``; one without it is owned
by ``vth`` and follows the rules that held before the namespace (``extensions/ids.py`` holds the
id rules of both families). ``parse_catalog`` reads its text and refuses every catalog that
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
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final, Literal, Protocol, runtime_checkable

from vector_trading.errors import ConfigError
from vector_trading.extensions import ids
from vector_trading.extensions.contracts import (
    FOLDER_OF_KIND,
    FOLDER_PATTERN,
    KINDS,
    NAMESPACED_FOLDER_PATTERN,
)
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

#: The ``schema`` of a catalog document (``index.json`` at the root of a repository).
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
_TOP_KEYS = frozenset({"schema", "plugins", "revision", "generated_at"})
_TOP_REQUIRED = frozenset({"schema", "plugins"})
_JS_KEYS = frozenset({"id", "owner", "name", "title", "kind", "latest", "versions"})
_JS_REQUIRED = frozenset({"name", "title", "latest", "versions"})
_PYTHON_KEYS = frozenset(
    {"id", "owner", "slug", "name", "title", "kind", "folder", "latest", "versions"}
)
_PYTHON_REQUIRED = frozenset({"name", "title", "kind", "folder", "latest", "versions"})
_GENERATED_AT = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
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
    folder in its repository (``data/<name>``) and is ``None`` for a JS plugin. ``owner`` is the
    catalog's ``owner``, ``vth`` when the line has none; ``slug`` is the Python slug (the
    JS ``name``, or the folder name of a legacy package, when the line has none)."""

    name: str
    title: str
    kind: str
    folder: str | None
    latest: str
    versions: tuple[CatalogVersion, ...]
    owner: str = ids.MAINTAINER_OWNER
    slug: str = ""

    @property
    def id(self) -> str:
        """``<owner>/<name>`` for a JS plugin, ``<owner>.<slug>`` for a Python package."""
        if self.kind == "js":
            return f"{self.owner}/{self.name}"
        return f"{self.owner}.{self.slug}"

    @property
    def display(self) -> str:
        """``<owner>/<slug>``: how a person reads the id of either family."""
        return ids.display_id(self.owner, self.slug or self.name)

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
    serial: int | None = None
    generated_at: str | None = None

    def find(self, name: str) -> CatalogEntry:
        """The plugin ``name`` names; ``ConfigError`` when the source does not hold it.

        A JS plugin is found by its id ``<owner>/<name>``; a bare ``<name>`` means ``vth/<name>``.
        A Python package is found by its distribution name, its id (``kimnt93.ppo``) or its
        display form (``kimnt93/ppo``). ``serial`` is the document's ``revision`` number and
        ``generated_at`` its UTC time; both are ``None`` for a file that has none."""
        for entry in self.plugins:
            if self.family == "js":
                try:
                    wanted = ids.normalize_js_id(name)
                except ConfigError:
                    break
                if entry.id == wanted:
                    return entry
            elif name in (entry.name, entry.id, entry.display):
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


@dataclass(frozen=True)
class _Header:
    """The checked fields every entry has."""

    item: dict[str, Any]
    name: str
    kind: str
    title: str
    folder: str | None
    owner: str
    slug: str
    prefix: str  # the folder of a JS version without its number: plugins/<owner>/<name>


def _owned(where: str, check: Callable[[], str]) -> str:
    try:
        return check()
    except ConfigError as exc:
        raise _reject(f"{where}: {exc}") from exc


def _js_header(item: dict[str, Any], where: str) -> tuple[str, str, str, str]:
    """``(name, owner, slug, prefix)`` of a JS entry. An entry with no ``owner`` is ``vth`` and
    keeps the name rule and the folder ``plugins/<name>`` of the catalogs that predate owners."""
    name = item["name"]
    if "owner" not in item:
        if not isinstance(name, str) or not _NAME.fullmatch(name) or len(name) > 48:
            raise _reject(
                f"{where}: name must be lower-case letters, digits and hyphens, starting with a "
                "letter or digit, at most 48 characters."
            )
        return name, ids.MAINTAINER_OWNER, name, f"plugins/{name}"
    owner = _owned(where, lambda: ids.check_owner(item["owner"], maintainer=True))
    name = _owned(where, lambda: ids.check_js_name(name))
    return name, owner, name, f"plugins/{owner}/{name}"


def _python_header(
    item: dict[str, Any], where: str, kind: str, folder: Any
) -> tuple[str, str, str, str | None]:
    """``(name, owner, slug, folder)`` of a Python entry. ``owner`` and ``slug`` come together or
    not at all. Without them the entry is ``vth`` with the old name rule. With them, ``name`` is
    the id ``<owner>.<slug>`` and ``folder`` is ``<kind folder>/<name>``; the seven legacy packages
    keep their distribution name and folder and take owner ``vth`` and their folder name as slug."""
    name = item["name"]
    present = {"owner", "slug"} & set(item)
    if len(present) == 1:
        raise _reject(f"{where}: owner and slug come together; only {sorted(present)[0]} is given.")
    legacy = ids.legacy_package(name) if isinstance(name, str) else None
    if not present:
        if not isinstance(name, str) or not _PYTHON_NAME.fullmatch(name) or len(name) > 64:
            raise _reject(
                f"{where}: name must be lower-case letters, digits and hyphens, starting with a "
                "letter or digit, at most 64 characters."
            )
        return name, ids.MAINTAINER_OWNER, legacy.slug if legacy else name, folder
    owner = _owned(where, lambda: ids.check_owner(item["owner"], maintainer=True))
    slug = _owned(where, lambda: ids.check_slug(item["slug"]))
    if owner == ids.MAINTAINER_OWNER and legacy is not None:
        if slug != legacy.slug or kind != legacy.kind or folder != legacy.folder:
            raise _reject(
                f"{where}: {name} is a legacy package: slug {legacy.slug}, kind {legacy.kind}, "
                f"folder {legacy.folder}."
            )
        return name, owner, slug, folder
    if name != f"{owner}.{slug}":
        raise _reject(f"{where}: name must be the id {owner}.{slug}; found {name!r}.")
    expected = f"{FOLDER_OF_KIND[kind]}/{name}"  # type: ignore[index]
    if folder != expected:
        raise _reject(f"plugin {name}: folder must be {expected}; found {folder!r}.")
    return name, owner, slug, folder


def _entry_header(raw: Any, index: int, family: Family) -> _Header:
    where = f"plugins[{index}]"
    if not isinstance(raw, dict):
        raise _reject(f"{where} must be a JSON object.")
    folder: str | None = None
    if family == "js":
        item = _object(raw, where, _JS_KEYS, _JS_REQUIRED)
        kind = item.get("kind", "js")
        if kind != "js":
            raise _reject(f"{where}: kind must be js in a JS catalog; found {kind!r}.")
        name, owner, slug, prefix = _js_header(item, where)
    else:
        item = _object(raw, where, _PYTHON_KEYS, _PYTHON_REQUIRED)
        kind = item["kind"]
        if kind not in KINDS:
            raise _reject(f"{where}: kind must be one of {', '.join(KINDS)}; found {kind!r}.")
        name, owner, slug, folder = _python_header(item, where, kind, item["folder"])
        prefix = ""
        expected = FOLDER_OF_KIND[kind]
        pattern = NAMESPACED_FOLDER_PATTERN if "owner" in item else FOLDER_PATTERN
        if (
            not isinstance(folder, str)
            or not re.fullmatch(pattern, folder)
            or not folder.startswith(f"{expected}/")
        ):
            raise _reject(
                f"plugin {name}: folder must look like {expected}/<name> for a {kind} "
                f"package; found {folder!r}."
            )
    header = _Header(
        item, name, kind, _title(f"plugin {name}", item["title"]), folder, owner, slug, prefix
    )
    if "id" in item:
        derived = f"{owner}/{name}" if family == "js" else f"{owner}.{slug}"
        if item["id"] != derived:
            raise _reject(f"plugin {name}: id must be {derived}; found {item['id']!r}.")
    return header


def _versions(header: _Header, family: Family, listed: Any) -> list[CatalogVersion]:
    name = header.name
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
            if folder != f"{header.prefix}/{number}":
                raise _reject(f"{at}: folder must be {header.prefix}/{number}; found {folder!r}.")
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
    header = _entry_header(raw, index, family)
    name = header.name
    latest = _version(f"plugin {name}", header.item["latest"], "latest")
    versions = _versions(header, family, header.item["versions"])
    if family == "js":
        if manifest_of is None:
            raise TypeError("a JS catalog needs manifest_of to check that each folder exists.")
        _check_folders(name, versions, manifest_of)
    _check_latest(name, latest, versions)
    ordered = tuple(sorted(versions, key=lambda v: version_key(v.version)))
    return CatalogEntry(
        name, header.title, header.kind, header.folder, latest, ordered, header.owner, header.slug
    )


def _stamp(top: dict[str, Any]) -> tuple[int | None, str | None]:
    """The optional ``revision`` (an integer that rises by one at every regeneration) and
    ``generated_at`` (UTC, ``YYYY-MM-DDTHH:MM:SSZ``) of a catalog document."""
    serial: int | None = None
    if "revision" in top:
        value = top["revision"]
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise _reject(f"revision must be an integer of 1 or more; found {value!r}.")
        serial = value
    stamp: str | None = None
    if "generated_at" in top:
        value = top["generated_at"]
        try:
            if not isinstance(value, str) or not _GENERATED_AT.fullmatch(value):
                raise ValueError(value)
            datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
        except ValueError:
            raise _reject(
                f"generated_at must be a UTC time like 2026-12-14T09:30:00Z; found {value!r}."
            ) from None
        stamp = value
    return serial, stamp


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
    A JS version has only a ``folder``, ``plugins/<owner>/<name>/<version>`` (``plugins/<name>/
    <version>`` when the entry has no ``owner``), that exists and holds a manifest of the same name
    and version. A Python plugin has a ``kind`` (``source``, ``execution`` or ``connector``) and a
    ``folder`` (``data/<name>``, ``execution/<name>`` or ``broker/<name>`` to match the kind), and
    each version has only a ``commit`` of 40 lower-case hex characters, never a ``folder``.
    ``latest`` is one of the versions, is not yanked, and is the highest version that is neither a
    prerelease nor yanked.

    **Owners** (``extensions/ids.py``): ``owner`` is optional, and absent means ``vth`` with the
    name rules that held before. A Python entry with an ``owner`` also has a ``slug``, its ``name``
    is ``<owner>.<slug>`` (the seven legacy packages keep theirs) and its ``folder`` is
    ``<kind folder>/<name>``; two names that pip reads as one are refused. ``id`` is optional and,
    when given, must equal the derived id. The top level may carry ``revision`` and
    ``generated_at``; they are optional for now."""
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
    top = _object(document, "the catalog", _TOP_KEYS, _TOP_REQUIRED)
    if top["schema"] != CATALOG_SCHEMA:
        raise _reject(f"schema must be {CATALOG_SCHEMA!r}; found {top['schema']!r}.")
    listed = top["plugins"]
    if not isinstance(listed, list) or len(listed) > _MAX_PLUGINS:
        raise _reject(f"plugins must be a list of at most {_MAX_PLUGINS} entries.")
    entries = tuple(_entry(raw, index, family, manifest_of) for index, raw in enumerate(listed))
    keys = [entry.id for entry in entries]
    if len(set(keys)) != len(keys):
        raise _reject("plugins repeats a name.")
    if family == "python":
        for first, second in ids.find_collisions([entry.name for entry in entries]):
            raise _reject(f"plugins {first} and {second} collide: pip reads them as one name.")
    serial, generated_at = _stamp(top)
    return Catalog(source_id, family, revision, entries, serial, generated_at)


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
