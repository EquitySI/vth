"""The community catalog and the source seam (Spec 41 section 15).

One catalog document, ``vth.plugin.catalog.v1``, lists every entry of the community repository,
whatever its kind: ``js`` (a version is a folder, ``plugins/<owner>/<name>/<version>``), ``profile``
and ``dataset`` (also folders; a profile may be built in), and the package kinds ``source``,
``execution`` and ``connector`` (a version is a commit of the package's folder). An entry has an
``owner`` and a ``tier`` derived from it (``equitysi`` is official, any other owner is
community); one without an owner is owned by ``equitysi`` and follows the rules that held before
the namespace (``extensions/ids.py`` holds the id rules, ``extensions/entry.py`` the template).
``parse_catalog`` reads its text and refuses every catalog that breaks a rule, so a bad catalog
never reaches the installer. The module reads no disk and opens no network: the folder check of a
JS plugin runs through a reader the caller gives (a source reads blobs of one pinned revision).
``PluginSource`` is the seam a source implements; the list of sources is a fixed list shipped as
data (``parse_source_list``), never edited by a person.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final

from vector_trading.errors import ConfigError
from vector_trading.extensions import ids
from vector_trading.extensions.contracts import (
    CATALOG_KIND_FOLDER,
    CATALOG_KIND_LABELS,
    CATALOG_KINDS,
    COPY_KINDS,
    FOLDER_OF_KIND,
    FOLDER_PATTERN,
    NAMESPACED_FOLDER_PATTERN,
    RESERVED_KINDS,
    PluginSource,
    SourceEntry,
    Staged,
    no_duplicate_keys,
    parse_source_list,
)
from vector_trading.extensions.entry import (
    BUILT_IN_ID,
    Listing,
    Wheel,
    parse_listing,
    parse_wheels,
    tier_of,
)
from vector_trading.extensions.manifest import JS_RUNTIMES, parse_js_manifest

__all__ = [
    "CATALOG_SCHEMA",
    "Catalog",
    "CatalogEntry",
    "CatalogVersion",
    "PluginSource",
    "SourceEntry",
    "Staged",
    "parse_catalog",
    "parse_source_list",
    "version_key",
]

#: The ``schema`` of a catalog document (``index.json`` at the root of the repository).
CATALOG_SCHEMA: Final = "vth.plugin.catalog.v1"

_WHERE = "catalog"
_VERSION = re.compile(
    r"(?P<major>\d{1,9})\.(?P<minor>\d{1,9})\.(?P<patch>\d{1,9})(?:-(?P<pre>[0-9A-Za-z.-]{1,32}))?"
)
_COMMIT = re.compile(r"[0-9a-f]{40}")
_SOURCE_ID = re.compile(r"[a-z0-9-]{1,32}")
_MAX_BYTES = 1_000_000
_MAX_PLUGINS = 200
_MAX_VERSIONS = 200
_TOP_KEYS = frozenset({"schema", "plugins", "revision", "generated_at"})
_TOP_REQUIRED = frozenset({"schema", "plugins"})
_LISTING = frozenset(
    {"summary", "tags", "license", "support_url", "cover", "screenshots", "hosts", "permissions"}
)
_COMMON = frozenset({"id", "owner", "name", "title", "kind", "tier", "latest", "versions"})
#: ``runtime`` is a key of a JS line only: the runtime of its latest version's manifest.
_COPY_KEYS = _COMMON | _LISTING | {"runtime"}
_PACKAGE_KEYS = _COMMON | _LISTING | {"slug", "folder", "wheels"}
_COPY_REQUIRED = frozenset({"name", "title", "latest", "versions"})
_PACKAGE_REQUIRED = frozenset({"name", "title", "kind", "folder", "latest", "versions"})
_GENERATED_AT = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
_VERSION_KEYS = {
    "js": frozenset({"version", "folder", "yanked"}),
    "dataset": frozenset({"version", "folder", "yanked"}),
    "profile": frozenset({"version", "folder", "built_in", "yanked"}),
}
_PACKAGE_VERSION_KEYS = frozenset({"version", "commit", "yanked"})


@dataclass(frozen=True)
class CatalogVersion:
    """One released version. A copy-kind version (``js``, ``profile``, ``dataset``) has a
    ``folder`` (``plugins/<owner>/<name>/<version>``) or, for a built-in profile, a ``built_in``
    market id; a package version has a ``commit`` (40 hex). The other locators are ``None``. A
    yanked version is never latest and installs only when it is named."""

    version: str
    folder: str | None
    commit: str | None
    yanked: bool
    built_in: str | None = None


@dataclass(frozen=True)
class CatalogEntry:
    """One entry: its ``latest`` and every released version, oldest first.

    ``kind`` is one of ``contracts.CATALOG_KINDS``; ``folder`` is the package's folder in its
    repository and is ``None`` for a copy kind. ``owner`` is ``equitysi`` when the line has none;
    ``slug`` is the package slug (the ``name`` of a copy kind). ``listing`` holds the entry fields
    (summary, tags, license, cover, screenshots) and is ``None`` on a line written before the
    template."""

    name: str
    title: str
    kind: str
    folder: str | None
    latest: str
    versions: tuple[CatalogVersion, ...]
    owner: str = ids.MAINTAINER_OWNER
    slug: str = ""
    listing: Listing | None = None
    wheels: tuple[Wheel, ...] = ()
    #: A JS entry: ``iframe`` or ``worker``, the ``runtime`` of the manifest of ``latest``.
    runtime: str = "iframe"

    @property
    def id(self) -> str:
        """``<owner>/<name>`` (a copy kind) or ``<owner>.<slug>`` (a package)."""
        if self.kind in COPY_KINDS:
            return f"{self.owner}/{self.name}"
        return f"{self.owner}.{self.slug}"

    @property
    def display(self) -> str:
        """``<owner>/<slug>``: how a person reads the id of any kind."""
        return ids.display_id(self.owner, self.slug or self.name)

    @property
    def tier(self) -> str:
        """``official`` exactly when the owner is ``equitysi``, else ``community``."""
        return tier_of(self.owner)

    @property
    def label(self) -> str:
        """The kind chip: Plugin, Data, Execution, Broker, Profile or Dataset."""
        return CATALOG_KIND_LABELS[self.kind]  # type: ignore[index]

    @property
    def built_in(self) -> bool:
        """True for a profile that ships with the core: it has no folder and no install."""
        return any(v.built_in for v in self.versions)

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
    revision: str
    plugins: tuple[CatalogEntry, ...]
    serial: int | None = None
    generated_at: str | None = None

    def find(self, name: str) -> CatalogEntry:
        """The entry ``name`` names; ``ConfigError`` when the source does not hold it.

        Any kind: the id (``kimnt93/yahoo``, ``kimnt93.ppo``) or the display form
        (``kimnt93/ppo``). A bare name also finds a package by its distribution name and a
        copy-kind entry of ``equitysi`` (``yahoo-chart`` is ``equitysi/yahoo-chart``).
        ``serial`` and ``generated_at`` are the document's own fields, ``None`` when absent."""
        for entry in self.plugins:
            if entry.id == name:
                return entry
        for entry in self.plugins:
            if entry.display == name:
                return entry
        for entry in self.plugins:
            if entry.name == name and (
                entry.kind not in COPY_KINDS or entry.owner == ids.MAINTAINER_OWNER
            ):
                return entry
        raise ConfigError(f"the source {self.source_id} holds no plugin {name}.")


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
    prefix: str  # the entry's folder: a copy kind's version folder without its number


def _copy_header(item: dict[str, Any], where: str, kind: str) -> tuple[str, str, str, str]:
    """``(name, owner, slug, prefix)`` of a JS, profile or dataset line. A JS line may have no
    owner (it is ``equitysi`` and the folder is ``plugins/<name>``); the two new kinds must name
    one."""
    top = CATALOG_KIND_FOLDER[kind]  # type: ignore[index]
    try:
        if "owner" not in item and kind != "js":
            raise ConfigError(f"a {kind} entry needs an owner.")
        if "owner" not in item:
            name, owner, prefix = ids.js_parts(item["name"], None)
        else:
            name, owner, prefix = ids.js_parts(item["name"], item["owner"])
            prefix = prefix.replace("plugins/", f"{top}/", 1)
    except ConfigError as exc:
        raise _reject(f"{where}: {exc}") from exc
    return name, owner, name, prefix


def _package_header(item: dict[str, Any], where: str, kind: str) -> tuple[str, str, str, str]:
    name, folder = item["name"], item["folder"]
    top = FOLDER_OF_KIND[kind]  # type: ignore[index]
    if not isinstance(name, str):
        raise _reject(f"{where}: name must be lower-case letters, digits and hyphens.")
    if not isinstance(folder, str):
        raise _reject(f"{where}: folder must look like {top}/<name>.")
    try:
        owner, slug, folder = ids.python_parts(
            name, item.get("owner"), item.get("slug"), kind, folder, top
        )
    except ConfigError as exc:
        raise _reject(f"{where}: {exc}") from exc
    pattern = NAMESPACED_FOLDER_PATTERN if "owner" in item else FOLDER_PATTERN
    if not re.fullmatch(pattern, folder) or not folder.startswith(f"{top}/"):
        raise _reject(
            f"plugin {name}: folder must look like {top}/<name> for a {kind} package; "
            f"found {folder!r}."
        )
    return name, owner, slug, folder


def _entry_header(raw: Any, index: int) -> _Header:
    where = f"plugins[{index}]"
    if not isinstance(raw, dict):
        raise _reject(f"{where} must be a JSON object.")
    kind = raw.get("kind", "js")
    if kind in RESERVED_KINDS:
        raise _reject(f"{where}: kind {kind} is reserved and not built yet.")
    if kind not in CATALOG_KINDS:
        raise _reject(f"{where}: kind must be one of {', '.join(CATALOG_KINDS)}; found {kind!r}.")
    if kind in COPY_KINDS:
        required = _COPY_REQUIRED | ({"kind"} if kind != "js" else set())
        item = _object(raw, where, _COPY_KEYS, frozenset(required))
        name, owner, slug, prefix = _copy_header(item, where, kind)
        folder = None
    else:
        item = _object(raw, where, _PACKAGE_KEYS, _PACKAGE_REQUIRED)
        name, owner, slug, folder = _package_header(item, where, kind)
        prefix = folder
    header = _Header(
        item, name, kind, _title(f"plugin {name}", item["title"]), folder, owner, slug, prefix
    )
    if "id" in item:
        derived = f"{owner}/{name}" if kind in COPY_KINDS else f"{owner}.{slug}"
        if item["id"] != derived:
            raise _reject(f"plugin {name}: id must be {derived}; found {item['id']!r}.")
    if "tier" in item and item["tier"] != tier_of(owner):
        raise _reject(
            f"plugin {name}: tier must be {tier_of(owner)} for owner {owner}; "
            f"found {item['tier']!r}; the tier is derived from the owner."
        )
    return header


def _built_in(at: str, header: _Header, item: dict[str, Any]) -> str:
    """The market id of a built-in profile version: official only, and no folder."""
    value = item["built_in"]
    if "folder" in item:
        raise _reject(f"{at}: a built-in profile version has a built_in locator and no folder.")
    if header.owner != ids.MAINTAINER_OWNER:
        raise _reject(f"{at}: only an official (equitysi) profile may be built in.")
    if not isinstance(value, str) or not BUILT_IN_ID.fullmatch(value):
        raise _reject(f"{at}: built_in must be a market id of [a-z0-9_]; found {value!r}.")
    return value


def _copy_version(at: str, header: _Header, raw: Any) -> CatalogVersion:
    keys = _VERSION_KEYS[header.kind]
    required = (
        frozenset({"version"}) if header.kind == "profile" else frozenset({"version", "folder"})
    )
    item = _object(raw, at, keys, required)
    number = _version(at, item["version"], "version")
    yanked = item.get("yanked", False)
    if "built_in" in item:
        locator = _built_in(at, header, item)
        return CatalogVersion(number, None, None, _flag(at, yanked), locator)
    if "folder" not in item:
        raise _reject(f"{at}: a profile version has a folder or a built_in locator.")
    folder = item["folder"]
    if folder != f"{header.prefix}/{number}":
        raise _reject(f"{at}: folder must be {header.prefix}/{number}; found {folder!r}.")
    return CatalogVersion(number, folder, None, _flag(at, yanked))


def _package_version(at: str, raw: Any) -> CatalogVersion:
    if isinstance(raw, dict) and "folder" in raw:
        raise _reject(
            f"{at}: a package version has a commit, not a folder; "
            "the package's folder is a field of the plugin."
        )
    item = _object(raw, at, _PACKAGE_VERSION_KEYS, frozenset({"version", "commit"}))
    number = _version(at, item["version"], "version")
    commit = item["commit"]
    if not isinstance(commit, str) or not _COMMIT.fullmatch(commit):
        raise _reject(f"{at}: commit must be 40 lower-case hex characters; found {commit!r}.")
    return CatalogVersion(number, None, commit, _flag(at, item.get("yanked", False)))


def _flag(at: str, yanked: Any) -> bool:
    if not isinstance(yanked, bool):
        raise _reject(f"{at}: yanked must be true or false.")
    return yanked


def _versions(header: _Header, listed: Any) -> list[CatalogVersion]:
    where = f"plugin {header.name}"
    if not isinstance(listed, list) or not 0 < len(listed) <= _MAX_VERSIONS:
        raise _reject(f"{where}: versions must be a list of 1 to {_MAX_VERSIONS} entries.")
    package = header.kind not in COPY_KINDS
    out = [
        _package_version(f"{where}, versions[{n}]", raw)
        if package
        else _copy_version(f"{where}, versions[{n}]", header, raw)
        for n, raw in enumerate(listed)
    ]
    numbers = [v.version for v in out]
    if len(set(numbers)) != len(numbers):
        raise _reject(f"{where}: versions repeats a version.")
    if package and len({v.commit for v in out}) != len(out):
        raise _reject(f"{where}: two versions name the same commit.")
    built = [v for v in out if v.built_in]
    if built and len(out) != 1:
        raise _reject(f"{where}: a built-in profile has exactly one version, with no folder.")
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
) -> dict[str, str]:
    """The ``runtime`` of each version's manifest, by version, once every folder is checked."""
    where = f"plugin {name}"
    runtimes: dict[str, str] = {}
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
        runtimes[released.version] = manifest.runtime
    return runtimes


def _runtime(header: _Header, latest: str, runtimes: dict[str, str]) -> str:
    """The ``runtime`` of a JS line: absent is ``iframe``. The generator writes it from the manifest
    of the latest version, so a line that disagrees with that manifest is refused."""
    where = f"plugin {header.name}"
    stated = header.item.get("runtime", "iframe")
    if stated not in JS_RUNTIMES:
        raise _reject(f'{where}: runtime must be "iframe" or "worker"; found {stated!r}.')
    found = runtimes.get(latest, stated)
    if stated != found:
        raise _reject(
            f"{where}: runtime is {stated}, but the manifest of {latest} says {found}; the "
            "generator writes runtime from that manifest."
        )
    return str(stated)


def _entry(raw: Any, index: int, manifest_of: Callable[[str], str | None] | None) -> CatalogEntry:
    header = _entry_header(raw, index)
    name = header.name
    latest = _version(f"plugin {name}", header.item["latest"], "latest")
    versions = _versions(header, header.item["versions"])
    runtime = "iframe"
    if header.kind != "js" and "runtime" in header.item:
        raise _reject(f"plugin {name}: runtime is a field of a JS plugin line only.")
    if header.kind == "js":
        if manifest_of is None:
            raise TypeError("a catalog with a JS plugin needs manifest_of to check its folders.")
        runtimes = _check_folders(name, versions, manifest_of)
        runtime = _runtime(header, latest, runtimes)
    _check_latest(name, latest, versions)
    listing = parse_listing(
        header.item, lambda m: _reject(f"plugin {name}: {m}"), header.prefix, js=header.kind == "js"
    )
    ordered = tuple(sorted(versions, key=lambda v: version_key(v.version)))
    wheels: tuple[Wheel, ...] = ()
    if "wheels" in header.item:
        eid = f"{header.owner}.{header.slug}"
        wheels = parse_wheels(
            header.item["wheels"],
            lambda m: _reject(f"plugin {name}: {m}"),
            eid,
            [v.version for v in versions],
        )
    return CatalogEntry(
        name,
        header.title,
        header.kind,
        header.folder,
        latest,
        ordered,
        header.owner,
        header.slug,
        listing,
        wheels,
        runtime,
    )


def _stamp(top: dict[str, Any]) -> tuple[int | None, str | None]:
    """The optional ``revision`` (an integer) and ``generated_at`` (UTC) of a document."""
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
    source_id: str,
    revision: str,
    manifest_of: Callable[[str], str | None] | None = None,
) -> Catalog:
    """The ``Catalog`` of the document read at ``revision`` (Spec 41 section 15).

    One catalog holds every kind of entry (``contracts.CATALOG_KINDS``); there is no family. For a
    ``js`` entry ``manifest_of(folder)`` is required: it gives the ``vth-plugin.json`` text of a
    version folder at that revision, or ``None`` when the folder does not exist, so the parser opens
    no file or network itself. The files of a profile or dataset version and the commits of a
    package are checked by the CI of the community repository (``entry.check_entry``).

    Rules: ``schema`` is ``vth.plugin.catalog.v1``; unknown keys and repeated keys are refused;
    ids are unique, and so are the display forms (``kimnt93/ppo`` names one entry of any kind);
    a version is ``major.minor.patch`` with an optional ``-pre``. A copy-kind version has only a
    ``folder``, ``<plugins|profiles|datasets>/<owner>/<name>/<version>`` (``plugins/<name>/
    <version>`` for a JS entry with no ``owner``); a profile of owner ``equitysi`` may instead
    have one version with a ``built_in`` market id and no folder. A package has a ``kind``
    (``source``, ``execution`` or ``connector``) and a ``folder`` to match, and each version only
    a ``commit`` of 40 lower-case hex characters. ``latest`` is one of the versions, is not
    yanked, and is the highest version that is neither a prerelease nor yanked. The kind
    ``bot-template`` is reserved and refused.

    **Owners and tier** (``extensions/ids.py``): ``owner`` is optional for a JS entry and the seven
    legacy packages (absent means ``equitysi``) and required for the rest. ``tier`` is optional and
    derived: ``official`` exactly when the owner is ``equitysi``; a line whose ``tier`` disagrees is
    refused. The **entry fields** (``summary``, ``tags``, ``license``, ``support_url``, ``cover``,
    ``screenshots``; optional ``hosts`` and ``permissions``) come together or not at all, and
    their rules are those of ``extensions/entry.py``. ``id`` (checked), ``revision`` and
    ``generated_at`` are optional."""
    if not _SOURCE_ID.fullmatch(source_id):
        raise ConfigError(f"source id {source_id!r} must match ^[a-z0-9-]+$ (at most 32).")
    if not revision.strip() or len(revision) > 128 or any(ord(c) < 33 for c in revision):
        raise ConfigError("the revision of a catalog must be one token of at most 128 characters.")
    if len(text.encode("utf-8")) > _MAX_BYTES:
        raise _reject(f"is larger than {_MAX_BYTES} bytes.")
    try:
        document = json.loads(text, object_pairs_hook=no_duplicate_keys)
    except ValueError as exc:
        raise _reject(f"is not valid JSON ({exc}).") from exc
    top = _object(document, "the catalog", _TOP_KEYS, _TOP_REQUIRED)
    if top["schema"] != CATALOG_SCHEMA:
        raise _reject(f"schema must be {CATALOG_SCHEMA!r}; found {top['schema']!r}.")
    listed = top["plugins"]
    if not isinstance(listed, list) or len(listed) > _MAX_PLUGINS:
        raise _reject(f"plugins must be a list of at most {_MAX_PLUGINS} entries.")
    entries = tuple(_entry(raw, index, manifest_of) for index, raw in enumerate(listed))
    for shown in ([entry.id for entry in entries], [entry.display for entry in entries]):
        if len(set(shown)) != len(shown):
            raise _reject("plugins repeats a name.")
    packages = [entry.name for entry in entries if entry.kind not in COPY_KINDS]
    for first, second in ids.find_collisions(packages):
        raise _reject(f"plugins {first} and {second} collide: pip reads them as one name.")
    serial, generated_at = _stamp(top)
    return Catalog(source_id, revision, entries, serial, generated_at)
