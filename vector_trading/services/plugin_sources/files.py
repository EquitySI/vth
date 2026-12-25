"""The images and the entry text of a catalog item, read from the repository of its source.

``read_asset`` answers for two kinds of picture. An image the catalog lists, at the revision of that
catalog (read at the release commit of the item's latest version, when the catalog names one): its
bytes are checked against what the catalog states (size and SHA-256). A picture that the
``README.md`` of a release names, at the commit of that release: it is an image of its extension,
not animated, and within the limits of ``extensions/images.py``. Both go by the magic bytes of a
WebP, PNG or JPEG, and bytes of another type are never given, so an image cannot carry script.

``read_entry`` gives the description and the change log as text with their length caps: of a
``README.md`` (``readme.py``) at the commit of the version, or of the two text files of a version 1
entry. Nothing here reads a file that neither the catalog nor that README names, or a path outside
the item's folder.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Sequence
from pathlib import PurePosixPath
from typing import Any

from vector_trading.errors import ConfigError, DataError
from vector_trading.extensions import names
from vector_trading.extensions.images import PICTURE_PIXELS_MAX, PICTURE_SIDE_MAX, image_header
from vector_trading.services.plugin_sources import readme, registry
from vector_trading.services.plugin_sources.base import (
    Asset,
    FileMissing,
    Listing,
    PluginSource,
    SourceCatalog,
    asset_map,
)
from vector_trading.services.plugin_sources.lookup import Found, find_item
from vector_trading.services.plugin_sources.raw_http import IMAGE_BYTES, README_BYTES, TEXT_BYTES

__all__ = [
    "CHANGELOG_CHARS",
    "DESCRIPTION_CHARS",
    "NotListed",
    "asset_url",
    "read_asset",
    "read_entry",
    "sniff",
]

DESCRIPTION_CHARS = readme.BODY_CHARS
CHANGELOG_CHARS = readme.CHANGELOG_CHARS
_COMMIT = re.compile(r"[0-9a-f]{40}")
_ASSET_PATH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*(?:/[A-Za-z0-9][A-Za-z0-9._-]*)*")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_EXTENSIONS = {
    ".webp": "image/webp",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}


class NotListed(LookupError):
    """The path, the revision, the version or the source is not one the cached catalog lists."""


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
    """``(bytes, media type)`` of an image the catalog lists at ``revision``, or, when ``revision``
    is a commit, of a picture the README of that release names (``_readme_picture``).

    ``NotListed`` when the source, the revision (it must be that of the cached catalog) or the path
    (it must be listed, and has no ``..`` or empty part) is not one; ``ConfigError`` when the bytes
    are not what the catalog states: other size, other SHA-256, not a WebP, PNG or JPEG, or a type
    that the extension does not say; ``CatalogUnavailable`` or ``DataError`` when the source
    cannot be read."""
    parts = path.split("/")
    if ".." in parts or "" in parts or not _ASSET_PATH.fullmatch(path):
        raise NotListed(path[:80])
    if _COMMIT.fullmatch(revision):
        return _readme_picture(source_id, revision, path, sources)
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


def _readme_picture(
    source_id: str, commit: str, path: str, sources: Sequence[PluginSource] | None
) -> tuple[bytes, str]:
    """``(bytes, media type)`` of a picture that the README of the release ``commit`` names.

    ``NotListed`` when ``path`` is not ``<kind>/<owner>/<name>/assets/<file>``, the local copy of
    the source's catalog has no such entry with a version of that commit, or its README does not
    name the file: until then no request is made but the one for a README that is not here yet.
    ``ConfigError`` when the bytes break a rule of a picture, ``DataError`` when they cannot be
    read."""
    match = readme.PICTURE_PATH.fullmatch(path)
    if match is None:
        raise NotListed(path[:80])
    source = _source(source_id, sources)
    cached = getattr(source, "cached", None)
    catalog = cached() if callable(cached) else source.catalog()
    if not isinstance(catalog, SourceCatalog) or not any(
        item.readme
        and item.entry_dir == match["entry"]
        and any(version.commit == commit for version in item.entry.versions)
        for item in catalog.entries
    ):
        raise NotListed(path[:80])
    try:
        about = source.read_file(
            f"{match['entry']}/{readme.README}", limit=README_BYTES, commit=commit
        )
    except FileMissing:
        raise NotListed(path[:80]) from None
    if match["file"] not in readme.pictures(readme.split(about).body):
        raise NotListed(path[:80])
    try:
        data = source.read_file(path, limit=IMAGE_BYTES, commit=commit)
    except FileMissing:
        raise ConfigError(
            f"{path} is named by the README but the release has no such file"
        ) from None
    media = sniff(data)
    if media is None or media != _EXTENSIONS[PurePosixPath(path).suffix]:
        raise ConfigError(f"{path} is not a WebP, PNG or JPEG image of its extension")
    try:
        _, width, height = image_header(data)
    except ConfigError as exc:
        raise ConfigError(f"{path}: {exc}") from None
    if max(width, height) > PICTURE_SIDE_MAX or width * height > PICTURE_PIXELS_MAX:
        raise ConfigError(
            f"{path}: {width}x{height} is over the limit of {PICTURE_SIDE_MAX} pixels a side and "
            f"{PICTURE_PIXELS_MAX} pixels"
        )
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


def _about(
    source: PluginSource, catalog: SourceCatalog, listing: Listing, release: readme.Release
) -> dict[str, Any]:
    """``description``, ``changelog`` and ``readme`` of an entry with a ``README.md``. A release
    without one is ``missing``, and one that cannot be read now, with no copy here, ``offline``."""
    path = f"{release.folder}/{readme.README}"
    nothing: dict[str, Any] = {
        "state": "missing", "from": None, "version": None, "commit": None, "cut": False,
        "pictures": [],
    }  # fmt: skip
    try:
        text = readme.split(source.read_file(path, limit=README_BYTES, **release.at))
    except FileMissing:
        return {"description": None, "changelog": None, "readme": nothing}
    except DataError:
        return {"description": None, "changelog": None, "readme": {**nothing, "state": "offline"}}
    shown = {file: f"{release.folder}/{file}" for file in readme.pictures(text.body)}
    if release.commit is None:  # the head may change: only what the catalog has a SHA-256 of
        listed = {asset.path for asset in listing.assets}
        shown = {file: where for file, where in shown.items() if where in listed}
    revision = catalog.revision if release.commit is None else release.commit
    return {
        "description": text.body,
        "changelog": readme.changelog(text.front),
        "readme": {
            "state": "ready",
            "from": "branch" if release.commit is None else "release",
            "version": release.version,
            "commit": release.commit,
            "cut": text.cut,
            "pictures": [
                {"file": file, "url": asset_url(source.id, revision, where)}
                for file, where in shown.items()
            ],
        },
    }


def _texts(source: PluginSource, listing: Listing) -> dict[str, Any]:
    """The same of a version 1 entry, which has a text file for each and no README."""
    base = listing.entry_dir
    return {
        "description": _text(source, f"{base}/DESCRIPTION.txt", DESCRIPTION_CHARS),
        "changelog": _text(source, f"{base}/CHANGELOG.md", CHANGELOG_CHARS),
        "readme": None,
    }


def read_entry(
    plugin_id: str,
    *,
    version: str | None = None,
    sources: Sequence[PluginSource] | None = None,
    command: str | None = None,
    notice: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """``vt.plugins.entry.v1``: the description and the changelog (``null`` when the item has none),
    the images of an item with the URL of each, and of ``version`` (the latest without one) its
    ``commit`` and what is known of its ``readme``. ``NotListed`` when the catalog holds no such
    item or version, ``ConfigError`` when a text breaks a rule. ``plugin_id`` is a full id or an
    exact package name; with ``command`` it is what a person typed on a terminal."""
    found = _find(plugin_id, sources, command, notice)
    listing, catalog, source = found.listing, found.catalog, found.source
    entry = listing.entry
    try:
        release = readme.release_of(listing, version)
    except ConfigError:
        raise NotListed(f"{listing.id} {version}"[:80]) from None
    about = _about(source, catalog, listing, release) if listing.readme else _texts(source, listing)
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
        "version": release.version,
        "commit": release.commit,
        **about,
        "cover": (
            None
            if cover is None
            else {"url": asset_url(source.id, catalog.revision, cover.path), "alt": cover.alt}
        ),
        "screenshots": shown,
    }
