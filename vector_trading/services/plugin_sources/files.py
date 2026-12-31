"""The images and the entry text of a catalog item, read from the repository of its source.

``read_asset`` answers for two kinds of picture. An image the catalog lists, at the revision of that
catalog (read at the release commit of the item's latest version, when the catalog names one): its
bytes are checked against what the catalog states (size and SHA-256). A picture that the
``README.md`` of a release names, at the commit of that release: it is an image of its extension,
not animated, and within the limits of ``extensions/images.py``. Both go by the magic bytes of a
WebP, PNG or JPEG, and bytes of another type are never given, so an image cannot carry script.

A picture of an installed plugin comes from the README that was kept with it (source
``installed``, ``plugin_readme_store``), at the revision of that copy.

``read_entry`` gives the description and the change log as text with their length caps: of a
``README.md`` (``readme.py``) at the commit of the version, or of the two text files of a version 1
entry; and what the version needs, from its manifest (``entry_facts.py``). Of an installed version
it answers from the kept copy and asks no host. Nothing here reads another file than those and what
the catalog or that README names, or a path outside the item's folder.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Sequence
from pathlib import PurePosixPath
from typing import Any

from vector_trading.errors import ConfigError, DataError
from vector_trading.extensions import names
from vector_trading.services import plugin_readme_store as store
from vector_trading.services.plugin_sources import entry_facts, readme, registry
from vector_trading.services.plugin_sources.base import (
    Asset,
    CatalogUnavailable,
    FileMissing,
    Listing,
    PluginSource,
    SourceCatalog,
    asset_map,
)
from vector_trading.services.plugin_sources.lookup import Found, find_item
from vector_trading.services.plugin_sources.raw_http import IMAGE_BYTES, README_BYTES, TEXT_BYTES
from vector_trading.services.plugin_sources.readme import asset_url as asset_url
from vector_trading.services.plugin_sources.readme import sniff as sniff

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


class NotListed(LookupError):
    """The path, the revision, the version or the source is not one the cached catalog lists."""


def _source(source_id: str, sources: Sequence[PluginSource] | None) -> PluginSource:
    for source in registry.sources() if sources is None else sources:
        if source.id == source_id:
            return source
    raise NotListed(source_id[:40])


def read_asset(
    source_id: str, revision: str, path: str, *, sources: Sequence[PluginSource] | None = None
) -> tuple[bytes, str]:
    """``(bytes, media type)`` of an image the catalog lists at ``revision``, or, when ``revision``
    is a commit, of a picture the README of that release names (``_readme_picture``), or, from the
    source ``installed``, of a picture that was kept with an installed plugin.

    ``NotListed`` when the source, the revision (it must be that of the cached catalog) or the path
    (it must be listed, and has no ``..`` or empty part) is not one; ``ConfigError`` when the bytes
    are not what the catalog states: other size, other SHA-256, not a WebP, PNG or JPEG, or a type
    that the extension does not say; ``CatalogUnavailable`` or ``DataError`` when the source
    cannot be read."""
    parts = path.split("/")
    if ".." in parts or "" in parts or not _ASSET_PATH.fullmatch(path):
        raise NotListed(path[:80])
    if source_id == store.SOURCE:
        kept = store.picture(revision, path)
        if kept is None:
            raise NotListed(path[:80])
        return kept, readme.check_picture(path, kept)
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
    expected = readme.EXTENSIONS.get(PurePosixPath(path).suffix.lower())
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
    return data, readme.check_picture(path, data)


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
    """``description``, ``changelog``, ``changes``, ``readme`` and ``needs`` of an entry with a
    ``README.md``. A release without one is ``missing``, and one that cannot be read now, with no
    copy here, ``offline``: then its manifest is not asked for either."""
    path = f"{release.folder}/{readme.README}"
    nothing: dict[str, Any] = {
        "state": "missing", "from": None, "version": None, "commit": None, "cut": False,
        "pictures": [],
    }  # fmt: skip
    try:
        text = readme.split(source.read_file(path, limit=README_BYTES, **release.at))
    except FileMissing:
        facts = entry_facts.read_facts(source, listing, release.version)
        return {"description": None, "changelog": None, "changes": [], "readme": nothing, **facts}
    except DataError:
        away = {**nothing, "state": "offline"}
        facts = entry_facts.away_facts(listing, release.version)
        return {"description": None, "changelog": None, "changes": [], "readme": away, **facts}
    shown = {file: f"{release.folder}/{file}" for file in readme.pictures(text.body)}
    if release.commit is None:  # the head may change: only what the catalog has a SHA-256 of
        listed = {asset.path for asset in listing.assets}
        shown = {file: where for file, where in shown.items() if where in listed}
    revision = catalog.revision if release.commit is None else release.commit
    return {
        "description": text.body,
        "changelog": readme.changelog(text.front),
        "changes": readme.changes(text.front),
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
        **entry_facts.read_facts(source, listing, release.version),
    }


def _texts(source: PluginSource, listing: Listing, version: str) -> dict[str, Any]:
    """The same of a version 1 entry, which has a text file for each and no README. Its change log
    is one text that names no version by a rule, so it gives no ``changes``."""
    base = listing.entry_dir
    return {
        "description": _text(source, f"{base}/DESCRIPTION.txt", DESCRIPTION_CHARS),
        "changelog": _text(source, f"{base}/CHANGELOG.md", CHANGELOG_CHARS),
        "changes": [],
        "readme": None,
        **entry_facts.read_facts(source, listing, version),
    }


def _cached(plugin_id: str, sources: Sequence[PluginSource] | None) -> Found | None:
    """The item ``plugin_id`` in the local copy of a catalog, without any request."""
    for source in registry.sources() if sources is None else sources:
        cached = getattr(source, "cached", None)
        catalog = cached() if callable(cached) else None
        if isinstance(catalog, SourceCatalog):
            listing = catalog.holds(plugin_id)
            if listing is not None:
                return Found(source, catalog, listing)
    return None


def _document(
    found: Found, version: str, commit: str | None, about: dict[str, Any]
) -> dict[str, Any]:
    listing, catalog, source = found.listing, found.catalog, found.source
    cover = listing.cover
    return {
        "schema": "vt.plugins.entry.v1",
        "id": listing.id,
        "source": source.id,
        "revision": catalog.revision,
        "kind": listing.entry.kind,
        "title": listing.entry.title,
        "display_name": names.line_of(listing.entry).display_name,
        "offline": catalog.offline,
        "as_of": catalog.as_of,
        "version": version,
        "commit": commit,
        **about,
        "cover": (
            None
            if cover is None
            else {"url": asset_url(source.id, catalog.revision, cover.path), "alt": cover.alt}
        ),
        "screenshots": [
            {"url": asset_url(source.id, catalog.revision, asset.path), "alt": asset.alt}
            for asset in listing.screenshots
        ],
    }


def _installed_document(kept: store.Kept, about: dict[str, Any]) -> dict[str, Any]:
    """The answer for an installed plugin that no catalog on this machine lists."""
    plugin = kept.plugin
    return {
        "schema": "vt.plugins.entry.v1", "id": plugin.id, "source": store.SOURCE,
        "revision": kept.revision, "kind": store.catalog_kind(plugin),
        "title": store.title(kept), "display_name": plugin.display_name, "offline": False,
        "as_of": "as installed", "version": kept.version, "commit": kept.commit, **about,
        "cover": None, "screenshots": [],
    }  # fmt: skip


def _kept_entry(
    copies: Sequence[store.Kept], version: str | None, sources: Sequence[PluginSource] | None
) -> dict[str, Any] | None:
    """The answer from the copy of ``version`` (without one: the latest the local copy of the
    catalog lists, else the version in use), when that version is installed and has a copy."""
    found = _cached(copies[0].plugin.id, sources)
    wanted = None if version == "latest" else version
    if wanted is None and found is not None:
        wanted = found.listing.entry.latest
    for kept in copies:
        if kept.version == wanted or (wanted is None and kept.current):
            about = store.about(kept)
            if about is None:
                return None
            if found is None:
                return _installed_document(kept, about)
            return _document(found, kept.version, kept.commit, about)
    return None


def _any_copy(copies: Sequence[store.Kept]) -> tuple[store.Kept, dict[str, Any]] | None:
    return next(((k, a) for k in copies if (a := store.about(k)) is not None), None)


def read_entry(
    plugin_id: str,
    *,
    version: str | None = None,
    sources: Sequence[PluginSource] | None = None,
    command: str | None = None,
    notice: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """``vt.plugins.entry.v1``: the description and the changelog (``null`` when the item has none),
    its notes by version (``changes``), the images of an item with the URL of each, and of
    ``version`` (the latest without one) its ``commit``, what is known of its ``readme``, what its
    manifest ``needs``, the ``recipe`` of a dataset recipe and the values and rules of an
    ``execution_profile``, always of the asked version. An installed version answers from the
    copy that was kept with it, without a request; when another version cannot be read, the copy of
    an installed one is given with its own ``readme.version``. ``NotListed`` when the catalog holds
    no such item or version, ``ConfigError`` when a text breaks a rule. ``plugin_id`` is a full id
    or an exact package name; with ``command`` it is what a person typed on a terminal."""
    copies = store.find(plugin_id, command)
    if copies and (known := _kept_entry(copies, version, sources)) is not None:
        return known
    try:
        document = _read_release(plugin_id, version, sources, command, notice)
    except (CatalogUnavailable, NotListed, ConfigError):
        other = _any_copy(copies)
        if other is None or _cached(other[0].plugin.id, sources) is not None:
            raise
        kept, about = other
        if version not in (None, "latest", kept.version):  # the rules are of the asked version
            kind = store.catalog_kind(kept.plugin)
            held = entry_facts.stored_facts(kind, kept.plugin.id, str(version))
            about = {**about, "execution_profile": held}
        return _installed_document(kept, about)
    if (document["readme"] or {}).get("state") == "offline" and (other := _any_copy(copies)):
        # the copy is of another version: what the asked one needs or loads is not known from it
        known = {key: document[key] for key in ("needs", "recipe", "execution_profile")}
        return {**document, **other[1], **known}
    return document


def _read_release(
    plugin_id: str,
    version: str | None,
    sources: Sequence[PluginSource] | None,
    command: str | None,
    notice: Callable[[str], None] | None,
) -> dict[str, Any]:
    """``read_entry`` from the catalog and the release of ``version``."""
    found = _find(plugin_id, sources, command, notice)
    listing, catalog, source = found.listing, found.catalog, found.source
    try:
        release = readme.release_of(listing, version)
    except ConfigError:
        raise NotListed(f"{listing.id} {version}"[:80]) from None
    if listing.readme:
        about = _about(source, catalog, listing, release)
    else:
        about = _texts(source, listing, release.version)
    return _document(found, release.version, release.commit, about)
