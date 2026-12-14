"""The entry template of a community catalog entry (Spec 41 section 17).

Every entry of the community repository (a JS plugin, a package, a market profile, a dataset
recipe) has ``entry.json`` (``vth.entry.v1``), ``DESCRIPTION.txt``, ``CHANGELOG.md``, a cover and
two to six screenshots under ``assets/``. The catalog parser takes the fields of a catalog line
from here and the validator of the community repository calls ``check_entry``, so the rules exist
once. The module is pure (bytes and text in, no disk, no network). Images are checked by their
**file headers** only; nothing is decoded and there is no imaging dependency. No SVG, no animated
WebP or APNG, no remote image: 1280x720, at most 300 KB (cover) or 400 KB (screenshot).
"""

from __future__ import annotations

import hashlib
import json
import re
import struct
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

import yaml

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
    MAX_WHEELS,
    MIN_SHOTS,
    SHOT_MAX_BYTES,
    TIERS,
    WHEEL_MAX_BYTES,
    parse_dataset,
)

__all__ = [
    "BUILT_IN_ID",
    "COMMUNITY_TAG",
    "PLACEHOLDER_MARK",
    "Checked",
    "Entry",
    "Image",
    "ImageRef",
    "Listing",
    "Wheel",
    "check_entry",
    "check_entry_files",
    "check_image",
    "check_profile_text",
    "image_header",
    "parse_entry",
    "parse_listing",
    "parse_wheels",
    "tier_of",
]

#: The tag every entry that is not official carries in ``entry.json`` (Spec 41 section 17).
COMMUNITY_TAG: Final = "vth-community"
#: The text the template's placeholder files hold (its images too): a file that holds it is not
#: real content yet, and the checker refuses it outside the ``_template`` folder.
PLACEHOLDER_MARK: Final = "vth-template-placeholder"
#: The market id of a built-in profile (Spec 07 section 2.1).
BUILT_IN_ID: Final = re.compile(r"[a-z0-9_]{1,48}")
_TAG = re.compile(r"[a-z0-9-]{2,24}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_URL = re.compile(r"https://[A-Za-z0-9.-]+(?::[0-9]{1,5})?(?:/[A-Za-z0-9._~%/-]*)?")
_PERMISSION = re.compile(r"[a-z]{2,12}\.[a-z]{2,12}")
_HTML = re.compile(r"</?[A-Za-z!?]")
_PLATFORM = re.compile(r"[A-Za-z0-9_.-]{1,64}")
_FILE = re.compile(r"assets/[a-z0-9][a-z0-9._-]{0,63}")
_ENTRY_KEYS = frozenset(
    {"schema", "kind", "title", "summary", "tags", "license", "support_url", "cover", "screenshots"}
)
_LISTING_KEYS = ("summary", "tags", "license", "support_url", "cover", "screenshots")
_STOCK_FUTURE = frozenset(
    [
        "settlement_days",
        "sell_tax_bps",
        "contract_multiplier",
        "initial_margin_pct",
        "maintenance_margin_pct",
        "fee_per_contract",
        "at_expiry",
    ]
)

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
    """The entry fields of a catalog line; ``hosts`` and ``permissions`` are advisory copies."""

    summary: str
    tags: tuple[str, ...]
    license: str
    support_url: str
    cover: Image
    screenshots: tuple[Image, ...]
    hosts: tuple[str, ...] = ()
    permissions: tuple[str, ...] = ()


@dataclass(frozen=True)
class Wheel:
    """A prebuilt wheel of a package version: a repo-relative ``file``, the ``platform`` it is for,
    its SHA-256 and its size (Spec 41 section 15.2). Written by the repository's workflow."""

    file: str
    platform: str
    sha256: str
    bytes: int


@dataclass(frozen=True)
class ImageRef:
    """An image as ``entry.json`` names it: a file under ``assets/`` and its alt text."""

    file: str
    alt: str


@dataclass(frozen=True)
class Entry:
    """The content of an ``entry.json``."""

    kind: str
    title: str
    summary: str
    tags: tuple[str, ...]
    license: str
    support_url: str
    cover: ImageRef
    screenshots: tuple[ImageRef, ...]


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


def check_image(path: str, data: bytes, *, cap: int) -> Image:
    """The ``Image`` of the file ``path`` holding ``data``, or ``ConfigError``.

    The extension is ``.webp``, ``.png`` or ``.jpg`` and the **magic bytes must match it** (a PNG
    renamed ``.webp`` is refused); the size is exactly 1280x720 and at most ``cap`` bytes; no
    SVG, no animation."""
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
    if (width, height) != (IMAGE_WIDTH, IMAGE_HEIGHT):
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


def parse_listing(item: Mapping[str, Any], fail: Fail, base: str) -> Listing | None:
    """The ``Listing`` of a catalog line, or ``None`` when the line has none of the entry fields.

    ``summary``, ``tags``, ``license``, ``support_url``, ``cover`` and ``screenshots`` come
    together or not at all (a catalog written before the template still reads). ``cover`` is
    ``{path, sha256, bytes}`` and a screenshot adds ``alt``; each path is a file of
    ``<base>/assets/`` (``base`` is the entry's folder), never a URL. ``hosts`` and
    ``permissions`` are optional lists copied from the manifest."""
    present = [key for key in _LISTING_KEYS if key in item]
    if not present:
        if "hosts" in item or "permissions" in item:
            raise fail("hosts and permissions need the entry fields (summary, tags, cover ...).")
        return None
    missing = [key for key in _LISTING_KEYS if key not in item]
    if missing:
        raise fail(f"is missing {', '.join(missing)}; the entry fields come together.")
    summary, tags, license_id, url = _text_fields(fail, item)
    cover = _listing_image(fail, item["cover"], "cover", base, cap=COVER_MAX_BYTES, alt=False)
    raw_shots = item["screenshots"]
    if not isinstance(raw_shots, list) or not MIN_SHOTS <= len(raw_shots) <= MAX_SHOTS:
        raise fail(f"screenshots must be a list of {MIN_SHOTS} to {MAX_SHOTS} images.")
    shots = tuple(
        _listing_image(fail, raw, f"screenshots[{n}]", base, cap=SHOT_MAX_BYTES, alt=True)
        for n, raw in enumerate(raw_shots)
    )
    images = (cover, *shots)
    if len({image.path for image in images}) != len(images):
        raise fail("cover and screenshots repeat a file.")
    if sum(image.bytes for image in images) > ENTRY_IMAGES_MAX_BYTES:
        raise fail(f"the images are over {ENTRY_IMAGES_MAX_BYTES} bytes in total.")
    hosts = _strings(fail, "hosts", item.get("hosts", []), _URL)
    permissions = _strings(fail, "permissions", item.get("permissions", []), _PERMISSION)
    return Listing(summary, tags, license_id, url, cover, shots, hosts, permissions)


def parse_wheels(raw: Any, fail: Fail, entry_id: str, versions: Sequence[str]) -> tuple[Wheel, ...]:
    """The ``Wheel`` list of a package line: at most 16 ``{file, platform, sha256, bytes}``.

    ``file`` is ``wheels/<id>/<version>/<name>.whl`` for a released ``version`` of the entry; a
    file, and a platform of one version, appear once; ``bytes`` is at most 15 MB."""
    if not isinstance(raw, list) or len(raw) > MAX_WHEELS:
        raise fail(f"wheels must be a list of at most {MAX_WHEELS} wheels.")
    keys = frozenset({"file", "platform", "sha256", "bytes"})
    out: list[Wheel] = []
    for n, item in enumerate(raw):
        label = f"wheels[{n}]"
        item = _image_fields(fail, item, label, keys)
        match = re.fullmatch(
            rf"wheels/{re.escape(entry_id)}/([^/]+)/[A-Za-z0-9][A-Za-z0-9._+-]{{0,127}}\.whl",
            str(item["file"]),
        )
        if match is None or match.group(1) not in versions:
            raise fail(f"{label}: file must be wheels/{entry_id}/<version>/<name>.whl.")
        platform, digest, size = item["platform"], item["sha256"], item["bytes"]
        if not isinstance(platform, str) or not _PLATFORM.fullmatch(platform):
            raise fail(f"{label}: platform must be 1 to 64 characters of [A-Za-z0-9_.-].")
        if not isinstance(digest, str) or not _SHA256.fullmatch(digest):
            raise fail(f"{label}: sha256 must be 64 lower-case hex characters.")
        if isinstance(size, bool) or not isinstance(size, int) or not 1 <= size <= WHEEL_MAX_BYTES:
            raise fail(f"{label}: bytes must be an integer from 1 to {WHEEL_MAX_BYTES}.")
        out.append(Wheel(item["file"], platform, digest, size))
    if len({w.file for w in out}) != len(out) or len(
        {(w.file.rsplit("/", 2)[-2], w.platform) for w in out}
    ) != len(out):
        raise fail("wheels repeats a file, or a platform of one version.")
    return tuple(out)


def parse_entry(text: str, *, kind: str) -> Entry:
    """The ``Entry`` of an ``entry.json`` (``vth.entry.v1``) in the folder of ``kind``.

    ``kind`` is the kind the folder holds, and the file must say the same. ``title`` is 1 to 60
    characters; ``summary`` 1 to 140; every ``alt`` 10 to 140. There is **no install command
    field**: what an item sends and needs comes from its own manifest. Any other key is refused."""
    if kind not in CATALOG_KINDS:
        raise _entry_fail(f"kind must be one of {', '.join(CATALOG_KINDS)}; found {kind!r}.")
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
    if item["kind"] != kind:
        raise _entry_fail(f"kind must be {kind} (the folder's kind); found {item['kind']!r}.")
    title = _plain(_entry_fail, "title", item["title"], 1, 60)
    summary, tags, license_id, url = _text_fields(_entry_fail, item)
    cover = _entry_image(item["cover"], "cover")
    raw_shots = item["screenshots"]
    if not isinstance(raw_shots, list) or not MIN_SHOTS <= len(raw_shots) <= MAX_SHOTS:
        raise _entry_fail(f"screenshots must be a list of {MIN_SHOTS} to {MAX_SHOTS} images.")
    shots = tuple(_entry_image(raw, f"screenshots[{n}]") for n, raw in enumerate(raw_shots))
    files = [cover.file, *(shot.file for shot in shots)]
    if len(set(files)) != len(files):
        raise _entry_fail("cover and screenshots repeat a file.")
    return Entry(kind, title, summary, tags, license_id, url, cover, shots)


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


def check_entry(
    kind: str,
    files: Mapping[str, bytes],
    versions: Sequence[str],
    *,
    built_in: bool = False,
    base: str = "",
) -> Checked:
    """Every file rule of one entry (Spec 41 section 17), or the first ``ConfigError``.

    ``files`` maps a path inside the entry's folder (``entry.json``, ``assets/cover.webp``,
    ``1.0.0/profile.yaml``) to its bytes; ``versions`` are the released versions; ``built_in``
    marks a profile whose version is a built-in locator; ``base`` is the entry's folder in the
    repository, put before the image paths of the returned ``Listing``. Checks the text files
    (8000 and 20000 characters, a ``## <version>`` section for each version), the images, that
    ``assets/`` holds exactly the files ``entry.json`` names (3 MB in all, 5 MB a file), and the
    profile or dataset files of each version."""
    checked = check_entry_files(kind, files, versions, base=base)
    _check_versions(kind, files, versions, built_in)
    return checked


def check_entry_files(
    kind: str, files: Mapping[str, bytes], versions: Sequence[str], *, base: str = ""
) -> Checked:
    """The rules of ``check_entry`` that every kind shares: the text files, the images and
    ``assets/``. The profile or dataset file of a version is the manifest of its kind, which the
    checker reads on its own (``vector_trading.extensions.check``)."""
    for name in ("entry.json", "DESCRIPTION.txt", "CHANGELOG.md"):
        if name not in files:
            raise _entry_fail(f"{name} is missing.")
    for name, data in files.items():
        if len(data) > FILE_MAX_BYTES:
            raise _entry_fail(f"{name} is over {FILE_MAX_BYTES} bytes.")
    entry = parse_entry(_text(_entry_fail, "entry.json", files["entry.json"], 20_000), kind=kind)
    _text(_entry_fail, "DESCRIPTION.txt", files["DESCRIPTION.txt"], DESCRIPTION_MAX)
    changelog = _text(_entry_fail, "CHANGELOG.md", files["CHANGELOG.md"], CHANGELOG_MAX)
    for number in versions:
        if not re.search(rf"^## {re.escape(number)}(?:\s.*)?$", changelog, re.MULTILINE):
            raise _entry_fail(f"CHANGELOG.md has no section '## {number}'.")
    cover = _file_image(files, entry.cover, COVER_MAX_BYTES, base)
    shots = tuple(_file_image(files, ref, SHOT_MAX_BYTES, base) for ref in entry.screenshots)
    named = {entry.cover.file, *(ref.file for ref in entry.screenshots)}
    loose = sorted(n for n in files if n.startswith("assets/") and n not in named)
    if loose:
        raise _entry_fail(f"{', '.join(loose)} in assets/ is not named by entry.json.")
    if sum(image.bytes for image in (cover, *shots)) > ENTRY_IMAGES_MAX_BYTES:
        raise _entry_fail(f"the images are over {ENTRY_IMAGES_MAX_BYTES} bytes in total.")
    return Checked(
        entry, Listing(entry.summary, entry.tags, entry.license, entry.support_url, cover, shots)
    )


def _file_image(files: Mapping[str, bytes], ref: ImageRef, cap: int, base: str) -> Image:
    if ref.file not in files:
        raise _entry_fail(f"{ref.file} is named by entry.json but is missing.")
    try:
        image = check_image(ref.file, files[ref.file], cap=cap)
    except ConfigError as exc:
        raise _entry_fail(str(exc)) from exc
    alt = ref.alt if cap == SHOT_MAX_BYTES else None
    return Image(f"{base}/{image.path}" if base else image.path, image.sha256, image.bytes, alt)


def _check_versions(
    kind: str, files: Mapping[str, bytes], versions: Sequence[str], built_in: bool
) -> None:
    if kind == "profile" and built_in:
        copies = sorted(n for n in files if n.endswith("profile.yaml"))
        if copies:
            raise _entry_fail(f"a built-in profile has no profile.yaml; found {copies[0]}.")
    elif kind in ("profile", "dataset"):
        name = "profile.yaml" if kind == "profile" else "dataset.json"
        for number in versions:
            path = f"{number}/{name}"
            if path not in files:
                raise _entry_fail(f"{path} is missing.")
            text = files[path].decode("utf-8", errors="replace")
            check_profile_text(text) if kind == "profile" else parse_dataset(text)


def check_profile_text(text: str) -> str:
    """The ``market_id`` of a profile file the catalog may carry: the simplest ``spot`` profile, a
    mapping with no ``extends`` and none of the ``stock`` or ``future`` fields. The engine's own
    loader (``vth profiles validate``) still runs before anything is installed."""
    try:
        document = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise _entry_fail(f"profile.yaml is not valid YAML ({exc}).") from exc
    if not isinstance(document, dict):
        raise _entry_fail("profile.yaml must be a mapping.")
    if "extends" in document:
        raise _entry_fail("a catalog profile is self-contained: extends is not allowed.")
    if document.get("kind", "spot") != "spot":
        raise _entry_fail("a catalog profile is kind spot; stock and future profiles wait.")
    extra = sorted(_STOCK_FUTURE & set(document))
    if extra:
        raise _entry_fail(f"profile.yaml has stock or future fields: {', '.join(extra)}.")
    market = document.get("market_id")
    if not isinstance(market, str) or not BUILT_IN_ID.fullmatch(market):
        raise _entry_fail("profile.yaml needs a market_id of [a-z0-9_] (Spec 07 section 2.1).")
    return market
