"""The one place that reads the text of a repository's root ``index.json`` (Spec 41 section 15).

``read_index`` turns the document into the ``Listing`` rows the rest of the core uses. It is
``extensions.catalog.parse_catalog`` (one catalog for every kind: ids, owners, tiers, folders and
the images of an entry are the parser's rules) plus the folder that holds each item's files. When
the catalog parser changes, this is the one function that changes.

It reads a document of version 1 to 4, no disk and no network. An entry of version 2 or later has a
``README.md`` (``Listing.readme``). In a catalog of version 3 or 4 the listed images are
files of the release of ``latest``, so each carries that commit. The folder of a page version is not
opened here (a source reads one file, the index): ``stage`` reads the folder at install and the
install is refused when its manifest is not the version, or the ``runtime``, the catalog lists; the
CI of the repository checks every folder. A page line's ``runtime`` is ``iframe`` or ``worker``
(``iframe`` when the line states none) and is taken from the line.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import PurePosixPath

from vector_trading.extensions.catalog import (
    CATALOG_SCHEMA,
    RELEASE_SCHEMAS,
    CatalogEntry,
    parse_catalog,
)
from vector_trading.extensions.contracts import CATALOG_KIND_FOLDER, CATALOG_PATH, COPY_KINDS
from vector_trading.extensions.entry import Image
from vector_trading.extensions.manifest import JS_PLUGIN_SCHEMA, JS_RUNTIMES, WORKER_HOST_API
from vector_trading.services.plugin_sources.base import Asset, Listing

__all__ = ["CATALOG_PATH", "Index", "read_index"]


@dataclass(frozen=True)
class Index:
    """A parsed document: the ``revision`` (a whole number) and ``generated_at`` it states
    (``None`` when it states none), its items, its ``schema`` and how many lines were ``left_out``
    because this vth does not know their kind."""

    revision: int | None
    generated_at: str | None
    entries: tuple[Listing, ...]
    schema: str = CATALOG_SCHEMA
    left_out: int = 0


def _runtimes(text: str) -> dict[str, str]:
    """The ``runtime`` each page line of the document states, by the folder of each of its
    versions. Read only once ``parse_catalog`` has parsed the document, so ``text`` is JSON of at
    most 1 MB; a line of another shape maps nothing and the parser refuses it."""
    out: dict[str, str] = {}
    document = json.loads(text)
    lines = document.get("entries", document.get("plugins"))
    for line in lines if isinstance(lines, list) else []:
        versions = line.get("versions") if isinstance(line, dict) else None
        runtime = line.get("runtime", "iframe") if isinstance(line, dict) else None
        if not isinstance(versions, list) or runtime not in JS_RUNTIMES:
            continue
        for version in versions:
            folder = version.get("folder") if isinstance(version, dict) else None
            if isinstance(folder, str):
                out[folder] = runtime
    return out


def _declared(folder: str, runtime: str) -> str | None:
    """The manifest a catalog line declares for its folder ``page/<owner>/<name>/<version>`` (a
    version 1 catalog: ``plugins/[<owner>/]<name>/<version>``) and its ``runtime``: the parser asks
    for the file of every folder, and the index holds none of them."""
    parts = folder.split("/")
    if len(parts) < 3 or parts[0] not in ("plugins", "page"):
        return None
    worker = runtime == "worker"
    declared: dict[str, object] = {
        "schema": JS_PLUGIN_SCHEMA, "name": parts[-2], "title": parts[-2],
        "version": parts[-1], "entry": "main.js" if worker else "index.html",
        "host_api": WORKER_HOST_API if worker else 1,
        "sends": "declared by the catalog line; the manifest is read at install",
    }  # fmt: skip
    if worker:
        declared["runtime"] = runtime
    return json.dumps(declared)


def _manifest_of(text: str) -> Callable[[str], str | None]:
    """``manifest_of`` for ``parse_catalog``: the folders' runtimes are read on its first call,
    after the parser has checked the size and the JSON of ``text``."""
    runtimes: dict[str, str] | None = None

    def manifest_of(folder: str) -> str | None:
        nonlocal runtimes
        if runtimes is None:
            runtimes = _runtimes(text)
        return _declared(folder, runtimes.get(folder, "iframe"))

    return manifest_of


def _base(entry: CatalogEntry, *, by_kind: bool) -> str:
    """The folder that holds an item's files: above its version folders (or its ``src/``) for
    plain files, the package's own folder (from version 2 on: its entry folder) for a package.
    ``by_kind`` says that the first folder is the kind."""
    if entry.kind not in COPY_KINDS:
        return str(entry.folder)
    for version in entry.versions:
        if version.folder:
            return str(PurePosixPath(version.folder).parent)
    top = entry.plugin_kind if by_kind else CATALOG_KIND_FOLDER[entry.kind]
    return f"{top}/{entry.owner}/{entry.name}"


def _asset(image: Image, commit: str | None) -> Asset:
    return Asset(image.path, image.sha256, image.bytes, image.alt or "", commit)


def read_index(text: str, *, source_id: str, revision: str) -> Index:
    """The items of the catalog ``text`` (``revision`` names it); ``ConfigError`` on a broken rule.

    The size is at most 1 MB and every rule of ``parse_catalog`` holds: ``schema``, no repeated
    key, ids, versions, ``latest``, ``revision`` (a whole number of 1 or more) and
    ``generated_at`` (a UTC time) when stated, and the entry fields with their images (``.webp``,
    ``.png`` or ``.jpg`` of the item's ``assets/`` folder, each with its SHA-256 and size), and
    a JS line's ``runtime`` is ``iframe`` (also when absent) or ``worker``."""
    catalog = parse_catalog(
        text, source_id=source_id, revision=revision, manifest_of=_manifest_of(text)
    )
    entries: list[Listing] = []
    by_release = catalog.schema in RELEASE_SCHEMAS
    for entry in catalog.plugins:
        shown = entry.listing
        commit = entry.version(entry.latest).commit if by_release else None
        entries.append(
            Listing(
                entry.id,
                entry,
                _base(entry, by_kind=catalog.schema != CATALOG_SCHEMA),
                None if shown is None or shown.cover is None else _asset(shown.cover, commit),
                () if shown is None else tuple(_asset(shot, commit) for shot in shown.screenshots),
                readme=catalog.schema != CATALOG_SCHEMA,
            )
        )
    return Index(
        catalog.serial, catalog.generated_at, tuple(entries), catalog.schema, catalog.left_out
    )
