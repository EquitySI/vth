"""The images of a catalog entry, read by their file headers only (Spec 41 section 17.2).

``image_header`` reads the type and the size of a WebP, PNG or JPEG without decoding it, and
``check_image`` applies the rules of a cover, a screenshot or an asset: the magic bytes match the
extension, no SVG, no animated WebP or APNG, a size cap and, for a cover or a screenshot, exactly
1280x720. ``check_pictures`` applies the rules of the pictures a ``README.md`` shows. There is no
imaging dependency. The module is pure: bytes in, no disk, no network.
"""

from __future__ import annotations

import hashlib
import re
import struct
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Final

from vector_trading.errors import ConfigError
from vector_trading.extensions.contracts import (
    ENTRY_IMAGES_MAX_BYTES,
    IMAGE_EXTENSIONS,
    IMAGE_HEIGHT,
    IMAGE_WIDTH,
    SHOT_MAX_BYTES,
)

__all__ = [
    "ENTRY_PICTURES_MAX_BYTES",
    "PICTURES_MAX",
    "PICTURE_MAX_BYTES",
    "PICTURE_PIXELS_MAX",
    "PICTURE_SIDE_MAX",
    "Image",
    "check_image",
    "check_pictures",
    "image_header",
]

#: The most pictures a ``README.md`` shows.
PICTURES_MAX: Final = 12
#: The longest side of a picture, in pixels, and the most pixels it has.
PICTURE_SIDE_MAX: Final = 4096
PICTURE_PIXELS_MAX: Final = 9_000_000
#: The largest picture, and all pictures of an entry together (cover and screenshots too).
PICTURE_MAX_BYTES: Final = SHOT_MAX_BYTES
ENTRY_PICTURES_MAX_BYTES: Final = ENTRY_IMAGES_MAX_BYTES
_PICTURE = re.compile(r"assets/[A-Za-z0-9][^/]*")


@dataclass(frozen=True)
class Image:
    """An image of a catalog line; a cover has no ``alt`` (it is in ``entry.json``)."""

    path: str
    sha256: str
    bytes: int
    alt: str | None = None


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


def check_pictures(files: Mapping[str, bytes], names: Collection[str]) -> None:
    """The rules of the pictures ``names`` a ``README.md`` shows, each a file of ``files``: directly
    in ``assets/``, a name that starts with a letter or digit, at most ``PICTURES_MAX`` of them, and
    each an image (``check_image``) of at most ``PICTURE_MAX_BYTES``, ``PICTURE_SIDE_MAX`` pixels a
    side and ``PICTURE_PIXELS_MAX`` pixels; else ``ConfigError``."""
    if len(set(names)) > PICTURES_MAX:
        raise ConfigError(
            f"README.md shows {len(set(names))} pictures; it may show at most {PICTURES_MAX}."
        )
    for name in sorted(set(names)):
        if not _PICTURE.fullmatch(name):
            raise ConfigError(
                f"{name}: a picture is a file directly in assets/ whose name starts with a letter "
                "or digit."
            )
        check_image(name, files[name], cap=PICTURE_MAX_BYTES, exact=False)
        _, width, height = image_header(files[name])
        if max(width, height) > PICTURE_SIDE_MAX or width * height > PICTURE_PIXELS_MAX:
            raise ConfigError(
                f"{name}: {width}x{height} is over the limit of {PICTURE_SIDE_MAX} pixels a side "
                f"and {PICTURE_PIXELS_MAX} pixels."
            )
