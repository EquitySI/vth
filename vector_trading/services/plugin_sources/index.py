"""The one place that reads the text of a repository's root ``index.json`` (Spec 41 section 15).

``read_index`` turns the document into the ``Listing`` rows the rest of the core uses. It builds on
``extensions.catalog.parse_catalog``, which reads one family at a time: this function splits the
entries by kind (JS and every other kind), hands each part to the parser with the document's own
``revision`` and ``generated_at``, and keeps the ``cover`` and ``screenshots`` of an item, which
the parser does not know. Ids, owners and folders are the parser's (``extensions/ids.py``). When
the catalog parser changes again, this is the one function that changes.

It reads no disk and opens no network. The folder of a JS version is not opened here (a source
reads one file, the index): ``stage`` reads the folder at install and the install is refused when
its manifest is not the version the catalog lists; the CI of the repository checks every folder.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.extensions.catalog import CatalogEntry, Family, parse_catalog
from vector_trading.extensions.contracts import CATALOG_PATH
from vector_trading.extensions.manifest import JS_PLUGIN_SCHEMA
from vector_trading.services.plugin_sources.base import Asset, Listing
from vector_trading.services.plugin_sources.raw_http import IMAGE_BYTES

__all__ = ["CATALOG_PATH", "MAX_INDEX_BYTES", "Index", "read_index"]

MAX_INDEX_BYTES = 1_000_000

_OWN_KEYS = frozenset({"cover", "screenshots"})
_PATH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*(?:/[A-Za-z0-9][A-Za-z0-9._-]*)*")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_IMAGES = (".webp", ".png", ".jpg", ".jpeg")
_MAX_SCREENSHOTS = 6
_MAX_ASSET_BYTES = IMAGE_BYTES
_REASON = "the catalog"


@dataclass(frozen=True)
class Index:
    """A parsed document: the ``revision`` (a whole number) and ``generated_at`` it states
    (``None`` when it states none) and its items."""

    revision: int | None
    generated_at: str | None
    entries: tuple[Listing, ...]


def _reject(message: str) -> ConfigError:
    return ConfigError(f"{_REASON}: {message}")


def _no_repeats(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    keys = [key for key, _ in pairs]
    if len(set(keys)) != len(keys):
        raise ValueError(f"repeats the key {sorted({k for k in keys if keys.count(k) > 1})[0]}")
    return dict(pairs)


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


def _asset(where: str, raw: Any, entry_dir: str, *, alt: bool) -> Asset:
    keys = {"path", "sha256", "bytes"} | ({"alt"} if alt else set())
    if not isinstance(raw, dict) or set(raw) != keys:
        raise _reject(f"{where} must be an object with {', '.join(sorted(keys))}.")
    path, digest, size = raw["path"], raw["sha256"], raw["bytes"]
    text = raw.get("alt", "")
    if (
        not isinstance(path, str)
        or len(path) > 200
        or not _PATH.fullmatch(path)
        or not path.startswith(f"{entry_dir}/assets/")
        or PurePosixPath(path).suffix.lower() not in _IMAGES
    ):
        raise _reject(
            f"{where}: path must be a .webp, .png or .jpg file in {entry_dir}/assets/; "
            f"found {str(path)[:80]!r}."
        )
    if not isinstance(digest, str) or not _SHA256.fullmatch(digest):
        raise _reject(f"{where}: sha256 must be 64 lower-case hex characters.")
    if not isinstance(size, int) or isinstance(size, bool) or not 0 < size <= _MAX_ASSET_BYTES:
        raise _reject(f"{where}: bytes must be a whole number from 1 to {_MAX_ASSET_BYTES}.")
    if not isinstance(text, str) or len(text) > 140 or any(ord(c) < 32 for c in text):
        raise _reject(f"{where}: alt must be one line of at most 140 characters.")
    return Asset(path, digest, size, text)


def _images(
    where: str, raw: dict[str, Any], entry_dir: str
) -> tuple[Asset | None, tuple[Asset, ...]]:
    cover = raw.get("cover")
    shots = raw.get("screenshots", [])
    if not isinstance(shots, list) or len(shots) > _MAX_SCREENSHOTS:
        raise _reject(f"{where}: screenshots must be a list of at most {_MAX_SCREENSHOTS}.")
    return (
        None if cover is None else _asset(f"{where} cover", cover, entry_dir, alt=False),
        tuple(
            _asset(f"{where} screenshots[{index}]", shot, entry_dir, alt=True)
            for index, shot in enumerate(shots)
        ),
    )


def _base(entry: CatalogEntry) -> str:
    """The folder that holds an item's files: a JS plugin's ``plugins/[<owner>/]<name>`` (above its
    version folders) or a package's own folder."""
    if entry.kind == "js":
        return str(PurePosixPath(entry.versions[0].folder or "").parent)
    return str(entry.folder)


def _lines(document: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The entries of a document as ``(js, python)`` catalog lines, in the order of the document
    within each family."""
    listed = document.get("plugins")
    if not isinstance(listed, list):
        raise _reject("plugins must be a list.")
    js: list[dict[str, Any]] = []
    python: list[dict[str, Any]] = []
    for index, raw in enumerate(listed):
        if not isinstance(raw, dict):
            raise _reject(f"plugins[{index}] must be a JSON object.")
        (js if raw.get("kind", "js") == "js" else python).append(raw)
    return js, python


def read_index(text: str, *, source_id: str, revision: str) -> Index:
    """The items of the catalog ``text`` (``revision`` names it); ``ConfigError`` on a broken rule.

    The size is at most 1 MB, ``schema`` is ``vth.plugin.catalog.v1``, no key repeats, the items
    pass ``parse_catalog`` (JS items as a ``js`` catalog and every other kind as a ``python`` one),
    ``revision``, when stated, is a whole number of 1 or more and ``generated_at`` a UTC time. An
    item's images lie in its ``assets/`` folder, are ``.webp``, ``.png`` or ``.jpg``, and state
    their SHA-256."""
    if len(text.encode("utf-8")) > MAX_INDEX_BYTES:
        raise _reject(f"is larger than {MAX_INDEX_BYTES} bytes.")
    try:
        document = json.loads(text, object_pairs_hook=_no_repeats)
    except ValueError as exc:
        raise _reject(f"is not valid JSON ({exc}).") from exc
    if not isinstance(document, dict):
        raise _reject("must be a JSON object.")
    top = {k: v for k, v in document.items() if k != "plugins"}
    serial: int | None = None
    stamp: str | None = None
    entries: list[Listing] = []
    seen: set[str] = set()
    js_raws, python_raws = _lines(document)
    families: tuple[tuple[Family, list[dict[str, Any]]], ...] = (
        ("js", js_raws),
        ("python", python_raws),
    )
    for family, raws in families:
        if family == "python" and not raws:
            continue
        lines = [{k: v for k, v in raw.items() if k not in _OWN_KEYS} for raw in raws]
        catalog = parse_catalog(
            json.dumps({**top, "plugins": lines}),
            family=family, source_id=source_id, revision=revision, manifest_of=_declared,
        )  # fmt: skip
        serial, stamp = catalog.serial, catalog.generated_at
        for entry, raw in zip(catalog.plugins, raws, strict=True):
            if entry.id in seen:
                raise _reject(f"two items are called {entry.id}.")
            seen.add(entry.id)
            base = _base(entry)
            cover, shots = _images(f"plugin {entry.display}", raw, base)
            entries.append(Listing(entry.id, entry, base, cover, shots))
    return Index(serial, stamp, tuple(entries))
