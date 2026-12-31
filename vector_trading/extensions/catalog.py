"""The community catalog and the source seam (Spec 41 section 15).

One catalog document lists every entry of the community repository, whatever its kind. The core
reads four versions of it:

* ``vth.plugin.catalog.v4`` is version 3 plus the kinds that came later (``harness``). A line of a
  kind this vth does not know is left out and counted (``catalog_v4.py``).
* ``vth.plugin.catalog.v3`` names a release by its ``commit`` for all kinds; the code is in
  ``src/`` or, for a release made before that, in a version folder (``catalog_v3.py``).
* ``vth.plugin.catalog.v2`` names five kinds (``profile``, ``connector``, ``dataset``,
  ``execution``, ``page``) and puts every version at ``<kind>/<owner>/<name>/<version>``. A line
  with ``package`` is a Python package (its distribution name) and each version adds the
  ``commit`` pip builds that folder at; any other line is plain files.
* ``vth.plugin.catalog.v1`` names the former kinds: ``js`` (a version is a folder,
  ``plugins/<owner>/<name>/<version>``), ``profile`` and ``dataset`` (also folders; a profile may
  be built in), and the package kinds ``source``, ``execution`` and ``connector`` (a version is a
  commit of the package's one folder). A ``wheels`` list is read as nothing: no prebuilt wheel is
  installed.

An entry has an ``owner`` and a ``tier`` derived from it (``equitysi`` is official, any other owner
is community); a version 1 line without an owner is owned by ``equitysi`` and follows the rules
that held before the namespace (``extensions/ids.py`` holds the id rules, ``extensions/entry.py``
the template). ``parse_catalog`` reads its text and refuses every catalog that breaks a rule, so a
bad catalog never reaches the installer. The module reads no disk and opens no network: the folder
check of a JS plugin runs through a reader the caller gives (a source reads blobs of one pinned
revision, or of the commit of a release). ``PluginSource`` is the seam a source implements; the
list of sources is a fixed list
shipped as data (``parse_source_list``), never edited by a person.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Final

from vector_trading.errors import ConfigError
from vector_trading.extensions import ids, names
from vector_trading.extensions.contracts import (
    CATALOG_KIND_LABELS,
    COPY_KINDS,
    V1_KIND_OF,
    PluginKind,
    PluginSource,
    SourceEntry,
    Staged,
    no_duplicate_keys,
    parse_source_list,
)
from vector_trading.extensions.entry import Listing, tier_of

if TYPE_CHECKING:
    from vector_trading.extensions.catalog_v3 import ManifestAt

__all__ = [
    "CATALOG_SCHEMA",
    "CATALOG_SCHEMAS",
    "CATALOG_SCHEMA_V2",
    "CATALOG_SCHEMA_V3",
    "CATALOG_SCHEMA_V4",
    "RELEASE_SCHEMAS",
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

#: The ``schema`` of a version 1 catalog document (``index.json`` at the root of the repository).
CATALOG_SCHEMA: Final = "vth.plugin.catalog.v1"
#: The ``schema`` of a version 2 catalog document: five kinds, every entry at
#: ``<kind>/<owner>/<name>/<version>``.
CATALOG_SCHEMA_V2: Final = "vth.plugin.catalog.v2"
#: The ``schema`` of a version 3 catalog document: a version is a release, named by its commit.
CATALOG_SCHEMA_V3: Final = "vth.plugin.catalog.v3"
#: The ``schema`` of a version 4 catalog document: version 3 plus the later kinds.
CATALOG_SCHEMA_V4: Final = "vth.plugin.catalog.v4"
#: The versions whose version of a plugin is a release, named by its commit.
RELEASE_SCHEMAS: Final = (CATALOG_SCHEMA_V3, CATALOG_SCHEMA_V4)
#: The catalog versions with a folder for each version; ``parse_catalog`` also reads those of
#: ``RELEASE_SCHEMAS``.
CATALOG_SCHEMAS: Final = (CATALOG_SCHEMA, CATALOG_SCHEMA_V2)

_WHERE = "catalog"
_VERSION = re.compile(
    r"(?P<major>\d{1,9})\.(?P<minor>\d{1,9})\.(?P<patch>\d{1,9})(?:-(?P<pre>[0-9A-Za-z.-]{1,32}))?"
)
_SOURCE_ID = re.compile(r"[a-z0-9-]{1,32}")
_MAX_BYTES = 1_000_000
_MAX_PLUGINS = 200
_TOP_KEYS = frozenset({"schema", "plugins", "revision", "generated_at"})
_TOP_REQUIRED = frozenset({"schema", "plugins"})
_TOP_KEYS_V2 = frozenset({"schema", "entries", "revision", "generated_at"})
_TOP_REQUIRED_V2 = frozenset({"schema", "entries", "revision", "generated_at"})
_GENERATED_AT = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")


@dataclass(frozen=True)
class CatalogVersion:
    """One released version. A version of plain files has a ``folder``
    (``<kind>/<owner>/<name>/<version>``, or ``plugins|profiles|datasets/...`` in a version 1
    catalog) or, for a built-in profile, a ``built_in`` market id. A package version has a
    ``commit`` (40 hex) and, in a version 2 catalog, the ``folder`` pip builds at that commit (a
    version 1 package builds its entry's one folder). In a version 3 catalog every version that is
    not built in has both: the ``commit`` of the release and the ``folder`` an install reads there
    (``release.payload_folder``). The other locators are ``None``. A yanked version is never latest
    and installs only when it is named."""

    version: str
    folder: str | None
    commit: str | None
    yanked: bool
    built_in: str | None = None


@dataclass(frozen=True)
class CatalogEntry:
    """One entry: its ``latest`` and every released version, oldest first.

    ``plugin_kind`` is its kind, one of the six. ``kind`` is the same kind in the version 1
    spelling (``contracts.CATALOG_KINDS``: ``js`` for a page, ``source`` for a dataset package,
    ``dataset`` for a dataset recipe), which the change API and the Plugins page read. ``name`` is
    the distribution name of a package and the entry name otherwise. ``folder`` is the package's
    folder in its repository (version 2: the entry's folder above its versions) and is ``None``
    for plain files. ``owner`` is ``equitysi`` when a version 1 line has none; ``slug`` is the
    package slug (the ``name`` of plain files). ``listing`` holds the entry fields (summary, tags,
    license, cover, screenshots) and is ``None`` on a line written before the template.
    ``repository`` (the plugin's own repository) and ``former_names`` are fields of a version 3
    line, for the name rule (``extensions/names.py``)."""

    name: str
    title: str
    kind: str
    folder: str | None
    latest: str
    versions: tuple[CatalogVersion, ...]
    owner: str = ids.MAINTAINER_OWNER
    slug: str = ""
    listing: Listing | None = None
    runtime: str = "iframe"  # a page: the runtime of the manifest of ``latest``
    repository: str | None = None
    former_names: tuple[str, ...] = ()

    @property
    def plugin_kind(self) -> PluginKind:
        """The kind of the six: ``page``, ``dataset`` (a package or a recipe), ``connector``,
        ``execution``, ``profile`` or ``harness``."""
        return V1_KIND_OF[self.kind]  # type: ignore[index]

    @property
    def package(self) -> bool:
        """True for a Python package: its versions are built by pip at a commit."""
        return self.kind not in COPY_KINDS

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
        """The kind chip: Page, Dataset, Execution algorithm, Connector, Market profile or Chat
        harness."""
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
    """What one source holds at one ``revision`` (a commit SHA, or any opaque pin of a service).
    ``schema`` is the version of the document it was read from, and ``left_out`` counts its lines of
    a kind this vth does not know (version 4 only)."""

    source_id: str
    revision: str
    plugins: tuple[CatalogEntry, ...]
    serial: int | None = None
    generated_at: str | None = None
    schema: str = CATALOG_SCHEMA
    left_out: int = 0

    def find(self, name: str) -> CatalogEntry:
        """The entry ``name`` means by the name rule (``names.resolve``): its full id
        (``kimnt93/yahoo``, ``kimnt93.ppo`` or ``kimnt93/ppo``), the exact distribution name of a
        package, or a bare name that one entry alone has. ``ConfigError`` when the source does not
        hold it, when several entries have the bare name, and for a bare former name.
        ``serial`` and ``generated_at`` are the document's own fields, ``None`` when absent."""
        lines = tuple(names.line_of(entry) for entry in self.plugins)
        choice = names.resolve(name, names.Known(lines, lines), command="install")
        if choice is None:
            raise ConfigError(f"the source {self.source_id} holds no plugin {name}.")
        return next(e for e in self.plugins if e.id == choice.plugin.id)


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


def _refuse_unknown_schema(document: Any) -> None:
    """A catalog of a later version is refused by its name, before any other rule."""
    if not isinstance(document, dict) or "schema" not in document:
        return  # the check of the required keys says it
    schema = document["schema"]
    if schema in (*CATALOG_SCHEMAS, *RELEASE_SCHEMAS):
        return
    text = schema if isinstance(schema, str) else repr(schema)
    shown = "".join(c if c.isprintable() else " " for c in text[:100])
    raise _reject(
        f"schema {shown} needs a newer vth; this one reads vth.plugin.catalog.v1, v2, v3 and v4."
    )


def parse_catalog(
    text: str,
    *,
    source_id: str,
    revision: str,
    manifest_of: Callable[[str], str | None] | None = None,
    manifest_at: ManifestAt | None = None,
) -> Catalog:
    """The ``Catalog`` of the document read at ``revision`` (Spec 41 section 15): a version 1, 2,
    3 or 4 document. Another ``schema`` is refused first and by its name.

    One catalog holds every kind of entry; there is no family. For a page (``js``) entry of a
    version 1 or 2 catalog ``manifest_of(folder)`` is required: it gives the ``vth-plugin.json``
    text of a version folder at that revision, or ``None`` when the folder does not exist, so the
    parser opens no file or network itself. The files of a profile or
    dataset version and the commits of a package are checked by the CI of the community repository
    (``entry.check_entry``).

    Rules of every version: unknown keys and repeated keys are refused; ids are unique, and so are
    the display forms (``kimnt93/ppo`` names one entry of any kind); a version is
    ``major.minor.patch`` with an optional ``-pre``; ``latest`` is the highest release not yanked,
    or the highest version when all are yanked; a reserved kind (``RESERVED_KINDS``) is refused;
    two package names one PEP 503 form are refused; ``tier`` is optional and derived (``official``
    exactly when the owner is ``equitysi``) and ``id`` is optional and checked.

    **Version 4** (``vth.plugin.catalog.v4``, ``catalog_v4.py``): version 3 with the later kinds. A
    line of a kind this vth does not know, a reserved one too, is left out and counted.

    **Version 3** (``vth.plugin.catalog.v3``, ``catalog_v3.py``): the document and the lines of
    version 2 with two optional keys, ``repository`` and ``former_names``. Every version names the
    ``commit`` of its release; its ``folder`` is there only for a release made from a version
    folder. ``manifest_at(commit, path)`` gives a file at a commit, or ``None`` when there is none:
    with it every release must hold a manifest that states its name and version, and the
    ``runtime`` of a page is the one of ``latest``. Without it (the core) nothing is read, and the
    line's ``runtime`` is taken.

    **Version 2** (``vth.plugin.catalog.v2``): ``schema``, ``revision``, ``generated_at`` and
    ``entries``. A line has ``kind`` (one of five), ``owner``, ``name``, ``title``, ``latest``
    and ``versions``. Every version has a ``folder``, ``<kind>/<owner>/<name>/<version>``; a line
    with ``package`` (``<owner>.<name>``, or the name of a legacy package) is a Python package and
    each version adds its ``commit``; a ``connector`` or ``execution`` line needs ``package``, a
    ``profile`` or ``page`` line has none. An official profile may have one version with a
    ``built_in`` market id and no folder. The entry fields come from the README front matter:
    ``summary``, ``tags``, ``license`` and ``support_url`` together, ``cover`` and
    ``screenshots`` optional.

    **Version 1** (``vth.plugin.catalog.v1``): ``schema`` and ``plugins``. A copy-kind version
    has only a ``folder``, ``<plugins|profiles|datasets>/<owner>/<name>/<version>``
    (``plugins/<name>/<version>`` for a JS entry with no ``owner``). A package has a ``kind``
    (``source``, ``execution`` or ``connector``) and a ``folder`` to match, and each version only
    a ``commit``; its ``wheels`` are read as nothing. ``owner`` is optional for a JS entry and
    the seven legacy packages (absent means ``equitysi``) and required for the rest. The entry
    fields (``summary``, ``tags``, ``license``, ``support_url``, ``cover``, ``screenshots``;
    optional ``hosts`` and ``permissions``) come together or not at all."""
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
    _refuse_unknown_schema(document)
    schema = document.get("schema") if isinstance(document, dict) else None
    released = schema in RELEASE_SCHEMAS
    v2 = schema == CATALOG_SCHEMA_V2
    if v2 or released:
        top = _object(document, "the catalog", _TOP_KEYS_V2, _TOP_REQUIRED_V2)
    else:
        top = _object(document, "the catalog", _TOP_KEYS, _TOP_REQUIRED)
    key = "entries" if v2 or released else "plugins"
    listed = top[key]
    if not isinstance(listed, list) or len(listed) > _MAX_PLUGINS:
        raise _reject(f"{key} must be a list of at most {_MAX_PLUGINS} entries.")
    from vector_trading.extensions.catalog_lines import read_entry
    from vector_trading.extensions.catalog_v3 import check_names, read_entry_v3
    from vector_trading.extensions.catalog_v4 import read_entries_v4

    left_out = 0
    if schema == CATALOG_SCHEMA_V4:
        entries, left_out = read_entries_v4(listed, manifest_at)
    else:
        entries = tuple(
            read_entry_v3(raw, index, manifest_at)
            if released
            else read_entry(raw, index, manifest_of, v2=v2)
            for index, raw in enumerate(listed)
        )
    for shown in ([entry.id for entry in entries], [entry.display for entry in entries]):
        if len(set(shown)) != len(shown):
            raise _reject("plugins repeats a name.")
    packages = [entry.name for entry in entries if entry.kind not in COPY_KINDS]
    for first, second in ids.find_collisions(packages):
        raise _reject(f"plugins {first} and {second} collide: pip reads them as one name.")
    if released:
        check_names(entries)
    serial, generated_at = _stamp(top)
    return Catalog(source_id, revision, entries, serial, generated_at, top["schema"], left_out)
