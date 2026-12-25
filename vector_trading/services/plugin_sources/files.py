"""The images and the entry text of a catalog item, read from the repository of its source.

``read_asset`` answers only for a path the cached catalog lists, at the revision of that catalog
(read at the release commit of the item's latest version, when the catalog names one), and checks
the bytes against what the catalog states (size and SHA-256) and against the magic bytes of a WebP,
PNG or JPEG that match the file's extension; it never gives bytes of another type, so an image
cannot carry script. ``read_entry`` gives the description and the changelog as plain text with their
length caps. Nothing here reads a file the catalog does not name or a path outside the item's
folder.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Sequence
from pathlib import PurePosixPath
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.extensions import names
from vector_trading.services.plugin_sources import registry
from vector_trading.services.plugin_sources.base import (
    Asset,
    FileMissing,
    PluginSource,
    asset_map,
)
from vector_trading.services.plugin_sources.lookup import Found, find_item
from vector_trading.services.plugin_sources.raw_http import TEXT_BYTES

__all__ = [
    "CHANGELOG_CHARS",
    "DESCRIPTION_CHARS",
    "NotListed",
    "asset_url",
    "read_asset",
    "read_entry",
    "sniff",
]

DESCRIPTION_CHARS = 8000
CHANGELOG_CHARS = 20000
_ASSET_PATH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*(?:/[A-Za-z0-9][A-Za-z0-9._-]*)*")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_EXTENSIONS = {
    ".webp": "image/webp",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}


class NotListed(LookupError):
    """The path, the revision or the source is not one the cached catalog lists."""


def sniff(data: bytes) -> str | None:
    """The media type of ``data`` by its first bytes: ``image/webp``, ``image/png`` or
    ``image/jpeg``; ``None`` for anything else (an SVG, a page, a script)."""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def asset_url(source_id: str, revision: str, path: str) -> str:
    return f"/api/v1/plugins/assets/{source_id}/{revision}/{path}"


def _source(source_id: str, sources: Sequence[PluginSource] | None) -> PluginSource:
    for source in registry.sources() if sources is None else sources:
        if source.id == source_id:
            return source
    raise NotListed(source_id[:40])


def read_asset(
    source_id: str, revision: str, path: str, *, sources: Sequence[PluginSource] | None = None
) -> tuple[bytes, str]:
    """``(bytes, media type)`` of an image the catalog lists at ``revision``.

    ``NotListed`` when the source, the revision (it must be that of the cached catalog) or the path
    (it must be listed, and has no ``..`` or empty part) is not one; ``ConfigError`` when the bytes
    are not what the catalog states: other size, other SHA-256, not a WebP, PNG or JPEG, or a type
    that the extension does not say; ``CatalogUnavailable`` or ``DataError`` when the source
    cannot be read."""
    parts = path.split("/")
    if ".." in parts or "" in parts or not _ASSET_PATH.fullmatch(path):
        raise NotListed(path[:80])
    source = _source(source_id, sources)
    catalog = source.catalog()
    listed: Asset | None = asset_map(catalog).get(path)
    if listed is None or revision != catalog.revision:
        raise NotListed(path[:80])
    try:
        at = {} if listed.commit is None else {"commit": listed.commit}
        data = source.read_file(path, limit=listed.bytes, sha256=listed.sha256, **at)
    except FileMissing:
        raise ConfigError(
            f"{path} is listed by the catalog but the repository has no such file"
        ) from None
    media = sniff(data)
    expected = _EXTENSIONS.get(PurePosixPath(path).suffix.lower())
    if len(data) != listed.bytes:
        raise ConfigError(
            f"{path} has {len(data)} bytes, not the {listed.bytes} the catalog states"
        )
    if hashlib.sha256(data).hexdigest() != listed.sha256:
        raise ConfigError(f"{path} is not the file the catalog lists (SHA-256 differs)")
    if media is None or media != expected:
        raise ConfigError(f"{path} is not a WebP, PNG or JPEG image of its extension")
    return data, media


def _text(source: PluginSource, path: str, chars: int) -> str | None:
    try:
        raw = source.read_file(path, limit=TEXT_BYTES)
    except FileMissing:
        return None
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ConfigError(f"{path} is not UTF-8 text") from None
    if len(text) > chars or _CONTROL.search(text):
        raise ConfigError(f"{path} is not plain text of at most {chars} characters")
    return text


def _find(
    text: str,
    sources: Sequence[PluginSource] | None,
    command: str | None,
    notice: Callable[[str], None] | None,
) -> Found:
    """The item of a full id or an exact package name, or with ``command`` the one a person typed
    for it (``lookup.find_item``), whose refusal then names the plugins the name fits."""
    try:
        return find_item(text, sources, command=command, notice=notice)
    except ConfigError:
        if command is not None:
            raise
        raise NotListed(text[:80]) from None


def read_entry(
    plugin_id: str,
    *,
    sources: Sequence[PluginSource] | None = None,
    command: str | None = None,
    notice: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """``vt.plugins.entry.v1``: the description and the changelog (``null`` when the item has none)
    and the images of an item, with the URL of each. ``NotListed`` when the catalog holds no such
    item, ``ConfigError`` when a text breaks its cap. ``plugin_id`` is a full id or an exact package
    name; with ``command`` it is what a person typed on a terminal."""
    found = _find(plugin_id, sources, command, notice)
    listing, catalog, source = found.listing, found.catalog, found.source
    entry = listing.entry
    base = listing.entry_dir
    shown = [
        {"url": asset_url(source.id, catalog.revision, asset.path), "alt": asset.alt}
        for asset in listing.screenshots
    ]
    cover = listing.cover
    return {
        "schema": "vt.plugins.entry.v1",
        "id": listing.id,
        "source": source.id,
        "revision": catalog.revision,
        "kind": entry.kind,
        "title": entry.title,
        "display_name": names.line_of(entry).display_name,
        "offline": catalog.offline,
        "as_of": catalog.as_of,
        "description": _text(source, f"{base}/DESCRIPTION.txt", DESCRIPTION_CHARS),
        "changelog": _text(source, f"{base}/CHANGELOG.md", CHANGELOG_CHARS),
        "cover": (
            None
            if cover is None
            else {"url": asset_url(source.id, catalog.revision, cover.path), "alt": cover.alt}
        ),
        "screenshots": shown,
    }
