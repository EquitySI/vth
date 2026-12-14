"""The one place that reads the text of a repository's root ``index.json`` (Spec 41 section 15).

``read_index`` turns the document into the ``Listing`` rows the rest of the core uses. It is
``extensions.catalog.parse_catalog`` (one catalog for every kind: ids, owners, tiers, folders and
the images of an entry are the parser's rules) plus the folder that holds each item's files. When
the catalog parser changes, this is the one function that changes.

It reads no disk and opens no network. The folder of a JS version is not opened here (a source
reads one file, the index): ``stage`` reads the folder at install and the install is refused when
its manifest is not the version the catalog lists; the CI of the repository checks every folder.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import PurePosixPath

from vector_trading.extensions.catalog import CatalogEntry, parse_catalog
from vector_trading.extensions.contracts import CATALOG_KIND_FOLDER, CATALOG_PATH, COPY_KINDS
from vector_trading.extensions.entry import Image
from vector_trading.extensions.manifest import JS_PLUGIN_SCHEMA
from vector_trading.services.plugin_sources.base import Asset, Listing

__all__ = ["CATALOG_PATH", "Index", "read_index"]


@dataclass(frozen=True)
class Index:
    """A parsed document: the ``revision`` (a whole number) and ``generated_at`` it states
    (``None`` when it states none) and its items."""

    revision: int | None
    generated_at: str | None
    entries: tuple[Listing, ...]


def _declared(folder: str) -> str | None:
    """The manifest a catalog line declares for its folder ``plugins/[<owner>/]<name>/<version>``:
    the parser asks for the file of every folder, and the index holds none of them."""
    parts = folder.split("/")
    if len(parts) < 3 or parts[0] != "plugins":
        return None
    return json.dumps(
        {
            "schema": JS_PLUGIN_SCHEMA, "name": parts[-2], "title": parts[-2],
            "version": parts[-1], "entry": "index.html", "host_api": 1,
            "sends": "declared by the catalog line; the manifest is read at install",
        }
    )  # fmt: skip


def _base(entry: CatalogEntry) -> str:
    """The folder that holds an item's files: above its version folders for a copy kind, the
    package's own folder for a package."""
    if entry.kind not in COPY_KINDS:
        return str(entry.folder)
    for version in entry.versions:
        if version.folder:
            return str(PurePosixPath(version.folder).parent)
    return f"{CATALOG_KIND_FOLDER[entry.kind]}/{entry.owner}/{entry.name}"


def _asset(image: Image) -> Asset:
    return Asset(image.path, image.sha256, image.bytes, image.alt or "")


def read_index(text: str, *, source_id: str, revision: str) -> Index:
    """The items of the catalog ``text`` (``revision`` names it); ``ConfigError`` on a broken rule.

    The size is at most 1 MB and every rule of ``parse_catalog`` holds: ``schema``, no repeated
    key, ids, versions, ``latest``, ``revision`` (a whole number of 1 or more) and
    ``generated_at`` (a UTC time) when stated, and the entry fields with their images (``.webp``,
    ``.png`` or ``.jpg`` of the item's ``assets/`` folder, each with its SHA-256 and size)."""
    catalog = parse_catalog(text, source_id=source_id, revision=revision, manifest_of=_declared)
    entries: list[Listing] = []
    for entry in catalog.plugins:
        shown = entry.listing
        entries.append(
            Listing(
                entry.id,
                entry,
                _base(entry),
                None if shown is None else _asset(shown.cover),
                () if shown is None else tuple(_asset(shot) for shot in shown.screenshots),
            )
        )
    return Index(catalog.serial, catalog.generated_at, tuple(entries))
