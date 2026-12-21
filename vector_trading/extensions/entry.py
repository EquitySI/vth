"""The entry template of a community catalog entry (Spec 41 section 17).

Every entry of the community repository (a page, a package, a market profile, a dataset) describes
itself one of two ways:

* **version 2**: ``README.md``, whose YAML front matter holds the listing (``kind``, ``title``,
  ``summary``, ``tags``, ``license``, ``support_url``, an optional cover and screenshots, and the
  ``changelog``) and whose body is the description, markdown that may show the entry's own
  ``assets/`` images and nothing else (``parse_readme``);
* **version 1**: ``entry.json`` (``vth.entry.v1``), ``DESCRIPTION.txt``, ``CHANGELOG.md``, a cover
  and two to six screenshots under ``assets/``.

A profile version is a ``profile.yaml``: the ``MarketProfile`` setup object under ``profile``, with
its markdown ``description``, ``changelog`` and optional ``assets`` (``parse_profile_file``); a
version 1 file is the simplest ``spot`` profile alone. The catalog parser takes the fields of a
catalog line from here and the validator of the community repository calls ``check_entry``, so the
rules exist once. The module is pure (bytes and text in, no disk, no network). Images are checked
by their **file headers** only; nothing is decoded and there is no imaging dependency. No SVG, no
animated WebP or APNG, no remote image: a cover or screenshot is 1280x720, at most 300 KB (cover)
or 400 KB (screenshot).
"""

from __future__ import annotations

import hashlib
import json
import re
import struct
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from vector_trading.errors import ConfigError
from vector_trading.extensions import ids
from vector_trading.extensions.contracts import (
    CATALOG_KINDS,
    CHANGELOG_MAX,
    COVER_MAX_BYTES,
    DESCRIPTION_MAX,
    ENTRY_IMAGES_MAX_BYTES,
    ENTRY_SCHEMA,
    FILE_MAX_BYTES,
    IMAGE_EXTENSIONS,
    IMAGE_HEIGHT,
    IMAGE_WIDTH,
    LICENSES,
    MAX_SHOTS,
    MIN_SHOTS,
    PLUGIN_KINDS,
    SHOT_MAX_BYTES,
    TIERS,
    parse_dataset,
    plugin_kind,
)
from vector_trading.lazy import yaml

__all__ = [
    "BUILT_IN_ID",
    "PROFILE_KINDS",
    "PROFILE_SCHEMA",
    "Checked",
    "Entry",
    "Image",
    "ImageRef",
    "Listing",
    "ProfileFile",
    "Readme",
    "check_entry",
    "check_image",
    "check_profile_text",
    "image_header",
    "parse_entry",
    "parse_listing",
    "parse_profile_file",
    "parse_readme",
    "tier_of",
]

#: The market id of a built-in profile (Spec 07 section 2.1).
BUILT_IN_ID: Final = re.compile(r"[a-z0-9_]{1,48}")
_TAG = re.compile(r"[a-z0-9-]{2,24}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_URL = re.compile(r"https://[A-Za-z0-9.-]+(?::[0-9]{1,5})?(?:/[A-Za-z0-9._~%/-]*)?")
_ORIGIN = re.compile(r"(?:https|wss)://[A-Za-z0-9.-]+(?::[0-9]{1,5})?(?:/[A-Za-z0-9._~%/-]*)?")
_PERMISSION = re.compile(r"[a-z]{2,12}\.[a-z]{2,12}")
_HTML = re.compile(r"</?[A-Za-z!?]")
_FILE = re.compile(r"assets/[a-z0-9][a-z0-9._-]{0,63}")
_ENTRY_KEYS = frozenset(
    {"schema", "kind", "title", "summary", "tags", "license", "support_url", "cover", "screenshots"}
)
_LISTING_KEYS = ("summary", "tags", "license", "support_url", "cover", "screenshots")
_STOCK_FUTURE = frozenset((
    "settlement_days", "sell_tax_bps", "contract_multiplier", "initial_margin_pct",
    "maintenance_margin_pct", "fee_per_contract", "at_expiry",
))  # fmt: skip
_README_KEYS = frozenset(
    {"kind", "title", "summary", "tags", "license", "support_url", "cover", "screenshots",
     "changelog"}
)  # fmt: skip
_README_REQUIRED = _README_KEYS - {"cover", "screenshots"}
_FRONT = re.compile(r"\A---[ \t]*\r?\n(?P<front>.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)
#: A markdown image or link: ``![alt](target)`` or ``[text](target)``.
_MD_TARGET = re.compile(r"(?P<image>!?)\[[^\]\n]*\]\(\s*(?P<target><[^>\n]*>|[^)\s]*)[^)\n]*\)")
_MD_REFERENCE = re.compile(r"^\s{0,3}\[[^\]\n]+\]:\s*(?P<target>\S+)", re.MULTILINE)
_VERSION_KEY = re.compile(r"\d{1,9}\.\d{1,9}\.\d{1,9}(?:-[0-9A-Za-z.-]{1,32})?")
#: The ``schema`` of a version 2 ``profile.yaml``.
PROFILE_SCHEMA: Final = "vth.profile.v1"
#: The ``kind`` of ``MarketProfile`` a catalog profile may have (Spec 07 section 2.6).
PROFILE_KINDS: Final = ("spot", "stock", "future")
_PROFILE_FILE_KEYS = frozenset({"schema", "profile", "description", "changelog", "assets"})
_PROFILE_ASSET_MAX_BYTES: Final = SHOT_MAX_BYTES
_PROFILE_ASSETS_MAX: Final = 8

Fail = Callable[[str], ConfigError]


def tier_of(owner: str) -> str:
    """``official`` when ``owner`` is ``equitysi``, else ``community``: derived, never written by
    an author (Spec 41 section 15)."""
    return TIERS[0] if owner == ids.MAINTAINER_OWNER else TIERS[1]


def _entry_fail(message: str) -> ConfigError:
    return ConfigError(f"entry: {message}")


@dataclass(frozen=True)
class Image:
    """An image of a catalog line; a cover has no ``alt`` (it is in ``entry.json``)."""

    path: str
    sha256: str
    bytes: int
    alt: str | None = None


@dataclass(frozen=True)
class Listing:
    """The entry fields of a catalog line; ``hosts`` and ``permissions`` are advisory copies.
    ``cover`` is ``None`` only on a version 2 line, whose images are optional."""

    summary: str
    tags: tuple[str, ...]
    license: str
    support_url: str
    cover: Image | None
    screenshots: tuple[Image, ...]
    hosts: tuple[str, ...] = ()
    permissions: tuple[str, ...] = ()


@dataclass(frozen=True)
class ImageRef:
    """An image as ``entry.json`` names it: a file under ``assets/`` and its alt text."""

    file: str
    alt: str


@dataclass(frozen=True)
class Entry:
    """The listing of an entry: an ``entry.json``, or the front matter of a ``README.md`` (whose
    cover is optional)."""

    kind: str
    title: str
    summary: str
    tags: tuple[str, ...]
    license: str
    support_url: str
    cover: ImageRef | None
    screenshots: tuple[ImageRef, ...]


@dataclass(frozen=True)
class Readme:
    """A ``README.md``: its listing, its description (the markdown body) and its change log, one
    note per released version."""

    entry: Entry
    description: str
    changelog: dict[str, str]


@dataclass(frozen=True)
class ProfileFile:
    """A ``profile.yaml``: ``market_id``, the ``MarketProfile`` kind, the setup object as the text
    the core's loader reads and the profiles folder gets, and (version 2) the description, change
    log and assets. A version 1 file has no ``schema``: its setup is the whole file."""

    market_id: str
    kind: str
    setup: str
    description: str | None = None
    changelog: dict[str, str] | None = None
    assets: tuple[ImageRef, ...] = ()


@dataclass(frozen=True)
class Checked:
    """What ``check_entry`` read: the entry and the catalog fields the generator writes."""

    entry: Entry
    listing: Listing


# ----------------------------------------------------------------------------- the images


def image_header(data: bytes) -> tuple[str, int, int]:
    """``(type, width, height)`` of a WebP, PNG or JPEG from its header; ``type`` is ``webp``,
    ``png`` or ``jpg``. Nothing is decoded. SVG and other markup, an animated WebP and an animated
    PNG (APNG) are refused, and so is anything else that is not one of the three types."""
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ("webp", *_webp_size(data))
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return ("png", *_png_size(data))
    if data[:2] == b"\xff\xd8":
        return ("jpg", *_jpeg_size(data))
    if data.lstrip()[:1] == b"<":
        raise ConfigError("an SVG or other markup is not an image here; use WebP, PNG or JPEG.")
    raise ConfigError("the file is not a WebP, PNG or JPEG image.")


def _webp_size(data: bytes) -> tuple[int, int]:
    found: tuple[int, int] | None = None
    animated = False
    at = 12
    end = min(len(data), 8 + struct.unpack("<I", data[4:8])[0])
    while at + 8 <= end:
        name = data[at : at + 4]
        length = struct.unpack("<I", data[at + 4 : at + 8])[0]
        body = data[at + 8 : min(end, at + 8 + length)]
        if len(body) < length:
            raise ConfigError("the WebP file is cut short.")
        if name in (b"ANIM", b"ANMF"):
            animated = True
        elif name == b"VP8X" and len(body) >= 10:
            animated = animated or bool(body[0] & 0x02)
            found = found or (
                1 + int.from_bytes(body[4:7], "little"),
                1 + int.from_bytes(body[7:10], "little"),
            )
        elif name == b"VP8 " and len(body) >= 10 and body[3:6] == b"\x9d\x01\x2a":
            found = found or (
                struct.unpack("<H", body[6:8])[0] & 0x3FFF,
                struct.unpack("<H", body[8:10])[0] & 0x3FFF,
            )
        elif name == b"VP8L" and len(body) >= 5 and body[0] == 0x2F:
            bits = int.from_bytes(body[1:5], "little")
            found = found or ((bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1)
        at += 8 + length + (length & 1)
    if animated:
        raise ConfigError("an animated WebP is not allowed.")
    if found is None:
        raise ConfigError("the WebP file has no readable size.")
    return found


def _png_size(data: bytes) -> tuple[int, int]:
    if data[12:16] != b"IHDR" or len(data) < 24:
        raise ConfigError("the PNG file has no header chunk.")
    width, height = struct.unpack(">II", data[16:24])
    at = 8
    while at + 8 <= len(data):
        length = struct.unpack(">I", data[at : at + 4])[0]
        name = data[at + 4 : at + 8]
        if name == b"acTL":
            raise ConfigError("an animated PNG (APNG) is not allowed.")
        if name in (b"IDAT", b"IEND"):
            break
        at += 12 + length
    return width, height


def _jpeg_size(data: bytes) -> tuple[int, int]:
    at = 2
    while at + 4 <= len(data):
        if data[at] != 0xFF:
            raise ConfigError("the JPEG file is damaged.")
        marker = data[at + 1]
        if marker == 0xFF:
            at += 1
            continue
        if marker in (0x01, 0xD8, *range(0xD0, 0xD8)):
            at += 2
            continue
        length = struct.unpack(">H", data[at + 2 : at + 4])[0]
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            if length < 8 or at + 9 > len(data):
                raise ConfigError("the JPEG file is cut short.")
            height, width = struct.unpack(">HH", data[at + 5 : at + 9])
            return width, height
        if marker == 0xDA:
            break
        at += 2 + length
    raise ConfigError("the JPEG file has no readable size.")


def check_image(path: str, data: bytes, *, cap: int, exact: bool = True) -> Image:
    """The ``Image`` of the file ``path`` holding ``data``, or ``ConfigError``.

    The extension is ``.webp``, ``.png`` or ``.jpg`` and the **magic bytes must match it** (a PNG
    renamed ``.webp`` is refused); the size is at most ``cap`` bytes and, when ``exact`` (a cover
    or a screenshot), exactly 1280x720; no SVG, no animation."""
    name = path.rsplit("/", 1)[-1]
    suffix = name[name.rfind(".") :] if "." in name else ""
    if suffix == ".svg":
        raise ConfigError(f"{path}: an SVG is not allowed; use WebP, PNG or JPEG.")
    if suffix not in IMAGE_EXTENSIONS:
        raise ConfigError(f"{path}: the extension must be .webp, .png or .jpg.")
    try:
        kind, width, height = image_header(data)
    except ConfigError as exc:
        raise ConfigError(f"{path}: {exc}") from exc
    if kind != IMAGE_EXTENSIONS[suffix]:
        raise ConfigError(f"{path}: the content is {kind}, not {IMAGE_EXTENSIONS[suffix]}.")
    if exact and (width, height) != (IMAGE_WIDTH, IMAGE_HEIGHT):
        raise ConfigError(
            f"{path}: must be exactly {IMAGE_WIDTH}x{IMAGE_HEIGHT}; found {width}x{height}."
        )
    if len(data) > cap:
        raise ConfigError(f"{path}: {len(data)} bytes is over the limit of {cap} bytes.")
    return Image(path, hashlib.sha256(data).hexdigest(), len(data))


# ------------------------------------------------------------------- the fields of an entry


def _plain(fail: Fail, label: str, value: Any, low: int, high: int, *, lines: bool = False) -> str:
    """Plain text of ``low`` to ``high`` characters: no HTML tag and no control character."""
    allowed = "\n\r\t" if lines else ""
    if (
        not isinstance(value, str)
        or not low <= len(value.strip()) <= high
        or len(value) > high
        or any((ord(c) < 32 and c not in allowed) or ord(c) == 127 for c in value)
        or _HTML.search(value)
    ):
        raise fail(
            f"{label} must be plain text of {low} to {high} characters, with no HTML tag and "
            "no control character."
        )
    return value.strip()


def _text_fields(fail: Fail, item: Mapping[str, Any]) -> tuple[str, tuple[str, ...], str, str]:
    summary = _plain(fail, "summary", item["summary"], 1, 140)
    tags = item["tags"]
    if (
        not isinstance(tags, list)
        or not 1 <= len(tags) <= 8
        or not all(isinstance(t, str) and _TAG.fullmatch(t) for t in tags)
        or len(set(tags)) != len(tags)
    ):
        raise fail("tags must be 1 to 8 distinct tags of [a-z0-9-], 2 to 24 characters each.")
    license_id = item["license"]
    if license_id not in LICENSES:
        raise fail(f"license must be one of {', '.join(LICENSES)}; found {license_id!r}.")
    url = item["support_url"]
    if not isinstance(url, str) or len(url) > 200 or not _URL.fullmatch(url):
        raise fail("support_url must be an https:// URL of at most 200 characters.")
    return summary, tuple(tags), license_id, url


def _image_fields(fail: Fail, raw: Any, label: str, keys: frozenset[str]) -> dict[str, Any]:
    if not isinstance(raw, dict) or set(raw) != keys:
        raise fail(f"{label} must be an object with exactly {', '.join(sorted(keys))}.")
    return raw


def _alt(fail: Fail, label: str, value: Any) -> str:
    return _plain(fail, f"{label} alt", value, 10, 140)


def _listing_image(fail: Fail, raw: Any, label: str, base: str, *, cap: int, alt: bool) -> Image:
    keys = frozenset({"path", "sha256", "bytes", *(("alt",) if alt else ())})
    item = _image_fields(fail, raw, label, keys)
    path = item["path"]
    if isinstance(path, str) and path.endswith(".svg"):
        raise fail(f"{label}: an SVG is not allowed; use WebP, PNG or JPEG.")
    pattern = re.escape(base) + r"/assets/[a-z0-9][a-z0-9._-]{0,63}\.(?:webp|png|jpg)"
    if not isinstance(path, str) or not re.fullmatch(pattern, path):
        raise fail(
            f"{label}: path must be a .webp, .png or .jpg file of {base}/assets/, never a URL."
        )
    size = item["bytes"]
    if isinstance(size, bool) or not isinstance(size, int) or not 1 <= size <= cap:
        raise fail(f"{label}: bytes must be an integer from 1 to {cap}; found {size!r}.")
    digest = item["sha256"]
    if not isinstance(digest, str) or not _SHA256.fullmatch(digest):
        raise fail(f"{label}: sha256 must be 64 lower-case hex characters.")
    return Image(path, digest, size, _alt(fail, label, item["alt"]) if alt else None)


def _strings(fail: Fail, label: str, value: Any, pattern: re.Pattern[str]) -> tuple[str, ...]:
    if (
        not isinstance(value, list)
        or len(value) > 32
        or not all(isinstance(v, str) and pattern.fullmatch(v) for v in value)
        or len(set(value)) != len(value)
    ):
        raise fail(f"{label} must be a list of at most 32 distinct values of the right form.")
    return tuple(value)


def parse_listing(
    item: Mapping[str, Any],
    fail: Fail,
    base: str,
    *,
    js: bool = False,
    images_optional: bool = False,
) -> Listing | None:
    """The ``Listing`` of a catalog line, or ``None`` when the line has none of the entry fields.

    ``summary``, ``tags``, ``license``, ``support_url``, ``cover`` and ``screenshots`` come
    together or not at all (a catalog written before the template still reads); with
    ``images_optional`` (a version 2 line) ``cover`` and ``screenshots`` may be left out and
    ``screenshots`` may be empty. ``cover`` is ``{path, sha256, bytes}`` and a screenshot adds
    ``alt``; each path is a file of ``<base>/assets/`` (``base`` is the entry's folder), never a
    URL. ``hosts`` and ``permissions`` are optional lists copied from the manifest: ``https://``
    URLs, and for a page (``js``) also the ``wss://`` origins of its ``connect``."""
    images = ("cover", "screenshots")
    keys = [k for k in _LISTING_KEYS if not (images_optional and k in images)]
    present = [key for key in _LISTING_KEYS if key in item]
    if not present:
        if "hosts" in item or "permissions" in item:
            raise fail("hosts and permissions need the entry fields (summary, tags, cover ...).")
        return None
    missing = [key for key in keys if key not in item]
    if missing:
        raise fail(f"is missing {', '.join(missing)}; the entry fields come together.")
    summary, tags, license_id, url = _text_fields(fail, item)
    cover = (
        _listing_image(fail, item["cover"], "cover", base, cap=COVER_MAX_BYTES, alt=False)
        if "cover" in item
        else None
    )
    raw_shots = item.get("screenshots", [])
    low = 0 if images_optional else MIN_SHOTS
    if not isinstance(raw_shots, list) or not low <= len(raw_shots) <= MAX_SHOTS:
        raise fail(f"screenshots must be a list of {low} to {MAX_SHOTS} images.")
    shots = tuple(
        _listing_image(fail, raw, f"screenshots[{n}]", base, cap=SHOT_MAX_BYTES, alt=True)
        for n, raw in enumerate(raw_shots)
    )
    shown = (*((cover,) if cover else ()), *shots)
    if len({image.path for image in shown}) != len(shown):
        raise fail("cover and screenshots repeat a file.")
    if sum(image.bytes for image in shown) > ENTRY_IMAGES_MAX_BYTES:
        raise fail(f"the images are over {ENTRY_IMAGES_MAX_BYTES} bytes in total.")
    hosts = _strings(fail, "hosts", item.get("hosts", []), _ORIGIN if js else _URL)
    permissions = _strings(fail, "permissions", item.get("permissions", []), _PERMISSION)
    return Listing(summary, tags, license_id, url, cover, shots, hosts, permissions)


def _same_kind(found: Any, kind: str) -> bool:
    """``found`` (what a file says) names the kind ``kind`` names, in either spelling."""
    try:
        return isinstance(found, str) and plugin_kind(found) == plugin_kind(kind)
    except ConfigError:
        return False


def _check_kind(kind: str) -> None:
    if kind not in CATALOG_KINDS and kind not in PLUGIN_KINDS:
        raise _entry_fail(f"kind must be one of {', '.join(PLUGIN_KINDS)}; found {kind!r}.")


def parse_entry(text: str, *, kind: str) -> Entry:
    """The ``Entry`` of an ``entry.json`` (``vth.entry.v1``) in the folder of ``kind``.

    ``kind`` is the kind the folder holds, and the file must say the same (``js`` and ``page``
    are one kind, and so are ``source`` and ``dataset``). ``title`` is 1 to 60 characters;
    ``summary`` 1 to 140; every ``alt`` 10 to 140. There is **no install command field**: what an
    item sends and needs comes from its own manifest. Any other key is refused."""
    _check_kind(kind)
    try:
        item = json.loads(text)
    except ValueError as exc:
        raise _entry_fail(f"entry.json is not valid JSON ({exc}).") from exc
    if not isinstance(item, dict):
        raise _entry_fail("entry.json must be a JSON object.")
    extra = sorted(set(item) - _ENTRY_KEYS)
    missing = sorted(_ENTRY_KEYS - set(item))
    if extra or missing:
        raise _entry_fail(
            "entry.json "
            + (f"has unknown key {', '.join(extra)}. " if extra else "")
            + (f"is missing {', '.join(missing)}." if missing else "")
        )
    if item["schema"] != ENTRY_SCHEMA:
        raise _entry_fail(f"schema must be {ENTRY_SCHEMA!r}; found {item['schema']!r}.")
    if not _same_kind(item["kind"], kind):
        raise _entry_fail(f"kind must be {kind} (the folder's kind); found {item['kind']!r}.")
    title = _plain(_entry_fail, "title", item["title"], 1, 60)
    summary, tags, license_id, url = _text_fields(_entry_fail, item)
    cover = _entry_image(item["cover"], "cover")
    shots = _shots(item["screenshots"], MIN_SHOTS)
    _distinct((cover, *shots))
    return Entry(kind, title, summary, tags, license_id, url, cover, shots)


def _shots(raw: Any, low: int) -> tuple[ImageRef, ...]:
    if not isinstance(raw, list) or not low <= len(raw) <= MAX_SHOTS:
        raise _entry_fail(f"screenshots must be a list of {low} to {MAX_SHOTS} images.")
    return tuple(_entry_image(item, f"screenshots[{n}]") for n, item in enumerate(raw))


def _distinct(images: Sequence[ImageRef]) -> None:
    files = [image.file for image in images]
    if len(set(files)) != len(files):
        raise _entry_fail("cover and screenshots repeat a file.")


def _entry_image(raw: Any, label: str) -> ImageRef:
    item = _image_fields(_entry_fail, raw, label, frozenset({"file", "alt"}))
    path = item["file"]
    if isinstance(path, str) and path.endswith(".svg"):
        raise _entry_fail(f"{label}: an SVG is not allowed; use WebP, PNG or JPEG.")
    suffix = path[path.rfind(".") :] if isinstance(path, str) and "." in path else ""
    if (
        not isinstance(path, str)
        or suffix not in IMAGE_EXTENSIONS
        or not _FILE.fullmatch(path[: -len(suffix)])
    ):
        raise _entry_fail(
            f"{label}: file must be a .webp, .png or .jpg file of assets/, never a URL; "
            f"found {path!r}."
        )
    return ImageRef(path, _alt(_entry_fail, label, item["alt"]))


# ------------------------------------------------------------------- README.md and markdown


def _changelog(fail: Fail, raw: Any, label: str) -> dict[str, str]:
    """A change log: a mapping of ``major.minor.patch[-pre]`` to one note of plain text, at most
    ``CHANGELOG_MAX`` characters in all. A version written unquoted that YAML reads as a number
    is refused, so quote it."""
    if not isinstance(raw, dict) or not raw:
        raise fail(f"{label} must map each released version to its note.")
    out: dict[str, str] = {}
    for version, note in raw.items():
        if not isinstance(version, str) or not _VERSION_KEY.fullmatch(version):
            raise fail(f'{label}: {version!r} is not a version such as "1.0.0" (quote it).')
        out[version] = _plain(fail, f"{label} {version}", note, 1, CHANGELOG_MAX, lines=True)
    if sum(len(note) for note in out.values()) > CHANGELOG_MAX:
        raise fail(f"{label} is over {CHANGELOG_MAX} characters.")
    return out


def check_markdown(fail: Fail, label: str, text: Any, assets: Collection[str]) -> str:
    """A markdown description of at most ``DESCRIPTION_MAX`` characters, shown as markdown only:
    no HTML tag and no control character, every image a file of ``assets`` (the entry's own
    ``assets/`` files, never a URL), and every link an ``https://`` URL or one of those files."""
    body = _plain(fail, label, text, 1, DESCRIPTION_MAX, lines=True)
    targets = [(m["image"], m["target"].strip("<>")) for m in _MD_TARGET.finditer(body)]
    targets += [("", m["target"]) for m in _MD_REFERENCE.finditer(body)]
    for image, target in targets:
        if target in assets:
            continue
        if image:
            raise fail(f"{label}: the image {target[:80]!r} is not a file of assets/.")
        if not _URL.fullmatch(target):
            raise fail(f"{label}: the link {target[:80]!r} is not an https:// URL or an asset.")
    return body


def _front_matter(text: str, name: str) -> tuple[dict[str, Any], str]:
    match = _FRONT.match(text)
    if match is None:
        raise _entry_fail(f"{name} must start with front matter between two --- lines.")
    try:
        front = yaml.safe_load(match["front"])
    except yaml.YAMLError as exc:
        raise _entry_fail(f"the front matter of {name} is not valid YAML ({exc}).") from exc
    if not isinstance(front, dict):
        raise _entry_fail(f"the front matter of {name} must be a mapping.")
    return front, text[match.end() :]


def parse_readme(text: str, *, kind: str, assets: Collection[str] = ()) -> Readme:
    """The ``Readme`` of a ``README.md`` in the folder of ``kind`` (the version 2 listing).

    The front matter (YAML between two ``---`` lines) has ``kind`` (the folder's), ``title`` (1 to
    60 characters), ``summary`` (1 to 140), ``tags``, ``license``, ``support_url`` and
    ``changelog`` (each released version to its note), and optionally ``cover`` and 0 to 6
    ``screenshots`` (``{file, alt}`` of ``assets/``). Any other key is refused. The body is the
    description (``check_markdown``); ``assets`` are the entry's ``assets/`` files it may show."""
    _check_kind(kind)
    front, body = _front_matter(text, "README.md")
    extra = sorted(str(k) for k in set(front) - _README_KEYS)
    missing = sorted(_README_REQUIRED - set(front))
    if extra or missing:
        raise _entry_fail(
            "README.md front matter "
            + (f"has unknown key {', '.join(extra)}. " if extra else "")
            + (f"is missing {', '.join(missing)}." if missing else "")
        )
    if not _same_kind(front["kind"], kind):
        raise _entry_fail(f"kind must be {kind} (the folder's kind); found {front['kind']!r}.")
    title = _plain(_entry_fail, "title", front["title"], 1, 60)
    summary, tags, license_id, url = _text_fields(_entry_fail, front)
    cover = _entry_image(front["cover"], "cover") if "cover" in front else None
    shots = _shots(front.get("screenshots", []), 0)
    _distinct((*((cover,) if cover else ()), *shots))
    changelog = _changelog(_entry_fail, front["changelog"], "changelog")
    description = check_markdown(_entry_fail, "README.md", body, assets)
    entry = Entry(plugin_kind(kind), title, summary, tags, license_id, url, cover, shots)
    return Readme(entry, description, changelog)


# ----------------------------------------------------------------------------- the files


def _text(fail: Fail, name: str, data: bytes, limit: int) -> str:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise fail(f"{name} is not UTF-8 text.") from None
    if len(text) > limit or not text.strip():
        raise fail(f"{name} must hold 1 to {limit} characters.")
    _plain(fail, name, text, 1, limit, lines=True)
    return text


def _decoded(name: str, data: bytes, limit: int) -> str:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise _entry_fail(f"{name} is not UTF-8 text.") from None
    if len(text) > limit:
        raise _entry_fail(f"{name} is over {limit} characters.")
    return text


def _listing_v1(files: Mapping[str, bytes], kind: str, versions: Sequence[str]) -> Entry:
    for name in ("entry.json", "DESCRIPTION.txt", "CHANGELOG.md"):
        if name not in files:
            raise _entry_fail(f"{name} is missing.")
    entry = parse_entry(_text(_entry_fail, "entry.json", files["entry.json"], 20_000), kind=kind)
    _text(_entry_fail, "DESCRIPTION.txt", files["DESCRIPTION.txt"], DESCRIPTION_MAX)
    changelog = _text(_entry_fail, "CHANGELOG.md", files["CHANGELOG.md"], CHANGELOG_MAX)
    for number in versions:
        if not re.search(rf"^## {re.escape(number)}(?:\s.*)?$", changelog, re.MULTILINE):
            raise _entry_fail(f"CHANGELOG.md has no section '## {number}'.")
    return entry


def _listing_v2(files: Mapping[str, bytes], kind: str, versions: Sequence[str]) -> Entry:
    assets = [name for name in files if name.startswith("assets/")]
    limit = DESCRIPTION_MAX + CHANGELOG_MAX + 4_000
    readme = parse_readme(
        _decoded("README.md", files["README.md"], limit), kind=kind, assets=assets
    )
    for number in versions:
        if number not in readme.changelog:
            raise _entry_fail(f"README.md changelog has no note for {number}.")
    return readme.entry


def check_entry(
    kind: str,
    files: Mapping[str, bytes],
    versions: Sequence[str],
    *,
    built_in: bool = False,
    base: str = "",
    files_only: bool = False,
) -> Checked:
    """Every file rule of one entry (Spec 41 section 17), or the first ``ConfigError``.

    ``kind`` is the entry's kind (one of the five, or a version 1 name). ``files`` maps a path
    inside the entry's folder (``README.md``, ``assets/cover.webp``, ``1.0.0/profile.yaml``) to
    its bytes; ``versions`` are the released versions; ``built_in`` marks a profile whose version
    is a built-in locator; ``base`` is the entry's folder in the repository, put before the image
    paths of the returned ``Listing``. A version 2 entry has ``README.md`` (``parse_readme``, a
    change log note for each version); a version 1 entry has ``entry.json``, ``DESCRIPTION.txt``
    and ``CHANGELOG.md`` (8000 and 20000 characters, a ``## <version>`` section for each version).
    Checks the images, that ``assets/`` holds exactly the files the listing or the description
    names (3 MB of cover and screenshots, 5 MB a file), and, unless ``files_only`` (the checker
    reads them), the profile or dataset of each version."""
    for name, data in files.items():
        if len(data) > FILE_MAX_BYTES:
            raise _entry_fail(f"{name} is over {FILE_MAX_BYTES} bytes.")
    v2 = "README.md" in files and "entry.json" not in files
    entry = _listing_v2(files, kind, versions) if v2 else _listing_v1(files, kind, versions)
    cover = _file_image(files, entry.cover, COVER_MAX_BYTES, base) if entry.cover else None
    shots = tuple(_file_image(files, ref, SHOT_MAX_BYTES, base) for ref in entry.screenshots)
    named = {ref.file for ref in (entry.cover, *entry.screenshots) if ref is not None}
    if v2:
        body = _decoded("README.md", files["README.md"], DESCRIPTION_MAX + CHANGELOG_MAX + 4_000)
        named |= {m["target"].strip("<>") for m in _MD_TARGET.finditer(body) if m["image"]}
        for name in sorted(n for n in named if n not in files):
            raise _entry_fail(f"{name} is shown by README.md but is missing.")
        for name in sorted(n for n in named if n.startswith("assets/")):
            if entry.cover is None or name != entry.cover.file:
                check_image(name, files[name], cap=SHOT_MAX_BYTES, exact=False)
    loose = sorted(n for n in files if n.startswith("assets/") and n not in named)
    if loose:
        raise _entry_fail(f"{', '.join(loose)} in assets/ is not named by the listing.")
    shown = (*((cover,) if cover else ()), *shots)
    if sum(image.bytes for image in shown) > ENTRY_IMAGES_MAX_BYTES:
        raise _entry_fail(f"the images are over {ENTRY_IMAGES_MAX_BYTES} bytes in total.")
    if not files_only:
        _check_versions(kind, files, versions, built_in)
    return Checked(
        entry, Listing(entry.summary, entry.tags, entry.license, entry.support_url, cover, shots)
    )


def _file_image(files: Mapping[str, bytes], ref: ImageRef, cap: int, base: str) -> Image:
    if ref.file not in files:
        raise _entry_fail(f"{ref.file} is named by the listing but is missing.")
    try:
        image = check_image(ref.file, files[ref.file], cap=cap)
    except ConfigError as exc:
        raise _entry_fail(str(exc)) from exc
    alt = ref.alt if cap == SHOT_MAX_BYTES else None
    return Image(f"{base}/{image.path}" if base else image.path, image.sha256, image.bytes, alt)


def _check_versions(
    kind: str, files: Mapping[str, bytes], versions: Sequence[str], built_in: bool
) -> None:
    family = plugin_kind(kind)
    if family == "profile" and built_in:
        copies = sorted(n for n in files if n.endswith("profile.yaml"))
        if copies:
            raise _entry_fail(f"a built-in profile has no profile.yaml; found {copies[0]}.")
    elif family == "profile" or kind == "dataset":
        name = "profile.yaml" if family == "profile" else "dataset.json"
        for number in versions:
            path = f"{number}/{name}"
            if path not in files:
                raise _entry_fail(f"{path} is missing.")
            text = files[path].decode("utf-8", errors="replace")
            if family == "profile":
                prefix = f"{number}/"
                own = {n.removeprefix(prefix): d for n, d in files.items() if n.startswith(prefix)}
                check_profile_version(text, number, own)
            else:
                parse_dataset(text)


# ------------------------------------------------------------------------------ profile.yaml


def _profile_v1(document: dict[str, Any], text: str) -> ProfileFile:
    """A version 1 ``profile.yaml``: the simplest ``spot`` profile alone."""
    if "extends" in document:
        raise _entry_fail("a catalog profile is self-contained: extends is not allowed.")
    if document.get("kind", "spot") != "spot":
        raise _entry_fail(
            f"a profile.yaml with no schema is kind spot; a stock or future profile names "
            f"schema: {PROFILE_SCHEMA} and puts its fields under profile."
        )
    extra = sorted(_STOCK_FUTURE & set(document))
    if extra:
        raise _entry_fail(f"profile.yaml has stock or future fields: {', '.join(extra)}.")
    market = document.get("market_id")
    if not isinstance(market, str) or not BUILT_IN_ID.fullmatch(market):
        raise _entry_fail("profile.yaml needs a market_id of [a-z0-9_] (Spec 07 section 2.1).")
    return ProfileFile(market, "spot", text)


def _profile_assets(raw: Any) -> tuple[ImageRef, ...]:
    if not isinstance(raw, list) or len(raw) > _PROFILE_ASSETS_MAX:
        raise _entry_fail(f"profile.yaml assets must be a list of at most {_PROFILE_ASSETS_MAX}.")
    out = tuple(_entry_image(item, f"assets[{n}]") for n, item in enumerate(raw))
    _distinct(out)
    return out


def parse_profile_file(text: str) -> ProfileFile:
    """The ``ProfileFile`` of a catalog ``profile.yaml`` (Spec 41 section 17.3).

    **Version 2** (``schema: vth.profile.v1``): ``profile`` is the ``MarketProfile`` setup object
    of Spec 07 (its fields, of kind ``spot``, ``stock`` or ``future``; no ``extends``: it is
    self-contained), ``description`` is markdown that may show the files of ``assets`` and nothing
    else, ``changelog`` maps each version to its note and ``assets`` (optional) lists
    ``{file, alt}`` images of the version's ``assets/`` folder. Any other key is refused. The
    fields of the setup object are the core's own loader's to check (``vth profiles validate``),
    which runs before anything is installed.

    **Version 1** (no ``schema``): the simplest ``spot`` profile, a mapping with no ``extends`` and
    none of the ``stock`` or ``future`` fields."""
    try:
        document = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise _entry_fail(f"profile.yaml is not valid YAML ({exc}).") from exc
    if not isinstance(document, dict):
        raise _entry_fail("profile.yaml must be a mapping.")
    if "schema" not in document:
        return _profile_v1(document, text)
    if document["schema"] != PROFILE_SCHEMA:
        raise _entry_fail(f"profile.yaml schema must be {PROFILE_SCHEMA!r}.")
    extra = sorted(str(k) for k in set(document) - _PROFILE_FILE_KEYS)
    missing = sorted({"profile", "description", "changelog"} - set(document))
    if extra or missing:
        raise _entry_fail(
            "profile.yaml "
            + (f"has unknown key {', '.join(extra)}. " if extra else "")
            + (f"is missing {', '.join(missing)}." if missing else "")
        )
    setup = document["profile"]
    if not isinstance(setup, dict) or not setup:
        raise _entry_fail("profile.yaml profile must be the MarketProfile setup object.")
    if "extends" in setup:
        raise _entry_fail("a catalog profile is self-contained: extends is not allowed.")
    kind = setup.get("kind", "spot")
    if kind not in PROFILE_KINDS:
        raise _entry_fail(
            f"profile kind must be one of {', '.join(PROFILE_KINDS)}; found {kind!r}."
        )
    market = setup.get("market_id")
    if not isinstance(market, str) or not BUILT_IN_ID.fullmatch(market):
        raise _entry_fail("profile.yaml needs a market_id of [a-z0-9_] (Spec 07 section 2.1).")
    assets = _profile_assets(document.get("assets", []))
    files = {asset.file for asset in assets}
    description = check_markdown(_entry_fail, "description", document["description"], files)
    changelog = _changelog(_entry_fail, document["changelog"], "changelog")
    body = yaml.safe_dump(setup, sort_keys=False, allow_unicode=True)
    return ProfileFile(market, str(kind), body, description, changelog, assets)


def check_profile_version(text: str, version: str, files: Mapping[str, bytes]) -> ProfileFile:
    """``parse_profile_file`` of a version folder: a version 2 file has a change log note for
    ``version`` and every asset it names is an image of the folder (``files``, relative to it),
    at most 400 KB; ``assets/`` holds nothing it does not name."""
    found = parse_profile_file(text)
    if found.changelog is not None and version not in found.changelog:
        raise _entry_fail(f"profile.yaml changelog has no note for {version}.")
    named = {asset.file for asset in found.assets}
    for name in sorted(named):
        if name not in files:
            raise _entry_fail(f"{version}/{name} is named by profile.yaml but is missing.")
        try:
            check_image(name, files[name], cap=_PROFILE_ASSET_MAX_BYTES, exact=False)
        except ConfigError as exc:
            raise _entry_fail(f"{version}/{exc}") from exc
    loose = sorted(n for n in files if n.startswith("assets/") and n not in named)
    if loose:
        raise _entry_fail(f"{version}/{loose[0]} is not named by profile.yaml.")
    return found


def check_profile_text(text: str) -> str:
    """The ``market_id`` of a profile file the catalog may carry (``parse_profile_file``). The
    engine's own loader (``vth profiles validate``) still runs before anything is installed."""
    return parse_profile_file(text).market_id
