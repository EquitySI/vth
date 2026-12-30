"""The picture of an agent: a generated mark or a picture the person gave (UX11-13).

The avatar lives in the platform part of the bot folder: ``<bot>/.vt/avatar.json`` holds the mark
(``style`` 0 to 7, ``tint`` 0 to 5 or null, and ``custom``, a colour of the person's own as
``#rrggbb`` or null, which stands in the tint's place) and the kind of the picture, and the picture
itself is ``<bot>/.vt/avatar.png``, ``avatar.jpg`` or ``avatar.webp``. The file name comes from the
picture's own bytes, never from the caller, so a write cannot reach a path outside the folder. A
picture is PNG, JPEG or WebP by its first bytes and at most 256 KiB. A link at ``.vt`` or at one
of the files is never followed: it reads as no avatar and refuses a write.
"""

from __future__ import annotations

import base64
import binascii
import contextlib
import hashlib
import json
import os
import re
import stat
from pathlib import Path
from typing import Any, Final

from vector_trading.services.bots._lock import bots_lock
from vector_trading.services.bots.atomic import atomic_write
from vector_trading.services.bots.errors import BotForbidden, BotInvalid
from vector_trading.services.bots.paths import bot_dir, is_link_or_junction

AVATAR_SCHEMA: Final = "vt.bots.avatar.v1"
AVATAR_FILE: Final = "avatar.json"
STYLES: Final = 8
TINTS: Final = 6
MAX_PICTURE_BYTES: Final = 256 * 1024
#: The kinds a picture may be: MIME type and the file suffix it is stored under.
KINDS: Final = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
_MAX_JSON_BYTES: Final = 4096
#: The one form of a colour, so no other CSS value (an address, say) gets into a page.
_COLOUR: Final = re.compile(r"#[0-9A-Fa-f]{6}")


def sniff(raw: bytes) -> str | None:
    """The MIME type of ``raw`` by its first bytes: PNG, JPEG or WebP, else ``None``."""
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp"
    return None


def picture_bytes(data: bytes) -> bytes:
    """The picture in ``data``: the bytes themselves, or the base64 text of them.

    Raises :class:`BotInvalid` (reason ``size`` or ``type``) unless the result is a PNG, JPEG or
    WebP of at most :data:`MAX_PICTURE_BYTES`.
    """
    raw = data
    if sniff(raw) is None:
        compact = b"".join(data.split())
        with contextlib.suppress(binascii.Error, ValueError):
            raw = base64.b64decode(compact, validate=True)
    if len(raw) > MAX_PICTURE_BYTES:
        raise BotInvalid(
            f"the picture is limited to {MAX_PICTURE_BYTES} bytes",
            reason="size",
            limit="avatar_bytes",
        )
    if sniff(raw) is None:
        raise BotInvalid("the picture must be a PNG, JPEG or WebP image", reason="type")
    return raw


def default_style(bot_id: str) -> int:
    """The mark of an agent nobody chose one for: fixed by its id."""
    return hashlib.sha256(bot_id.encode("utf-8")).digest()[0] % STYLES


def check_style(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < STYLES:
        raise BotInvalid(f"the style must be 0 to {STYLES - 1}", reason="style")
    return value


def check_tint(value: object) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < TINTS:
        raise BotInvalid(f"the tint must be 0 to {TINTS - 1}", reason="tint")
    return value


def check_custom(value: object) -> str | None:
    """A colour of one's own in lower case, ``None`` for none."""
    if value is None:
        return None
    if not isinstance(value, str) or not _COLOUR.fullmatch(value):
        raise BotInvalid("the colour must be '#' and six hex digits", reason="custom")
    return value.lower()


def _custom_or_none(value: object) -> str | None:
    try:
        return check_custom(value)
    except BotInvalid:
        return None


def _base(root: Path, bot_id: str) -> Path:
    return bot_dir(root, bot_id) / ".vt"


def _regular(path: Path, limit: int) -> bool:
    try:
        info = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISREG(info.st_mode) and info.st_size <= limit


def _record(root: Path, bot_id: str) -> dict[str, Any] | None:
    base = _base(root, bot_id)
    path = base / AVATAR_FILE
    if is_link_or_junction(base) or not _regular(path, _MAX_JSON_BYTES):
        return None
    try:
        data = json.loads(path.read_bytes().decode("utf-8"))
        if not isinstance(data, dict) or data.get("schema") != AVATAR_SCHEMA:
            return None
        picture = data.get("picture")
        return {
            "style": check_style(data.get("style")),
            "tint": check_tint(data.get("tint")),
            "custom": _custom_or_none(data.get("custom")),
            "picture": picture if picture in KINDS else None,
        }
    except (OSError, UnicodeDecodeError, ValueError, BotInvalid):
        return None


def _picture(root: Path, bot_id: str, mime: str) -> bytes | None:
    base = _base(root, bot_id)
    path = base / f"avatar.{KINDS[mime]}"
    if is_link_or_junction(base) or not _regular(path, MAX_PICTURE_BYTES):
        return None
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    return raw if sniff(raw) == mime else None


def read_avatar(root: Path, bot_id: str, *, data: bool = False) -> dict[str, Any]:
    """The data of ``vt.bots.avatar.v1``; with ``data`` the picture's ``base64`` too."""
    record = _record(root, bot_id) or {
        "style": default_style(bot_id),
        "tint": None,
        "custom": None,
        "picture": None,
    }
    picture: dict[str, Any] | None = None
    mime = record["picture"]
    raw = None if mime is None else _picture(root, bot_id, mime)
    if mime is not None and raw is not None:
        picture = {
            "mime": mime,
            "bytes": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "path": f".vt/avatar.{KINDS[mime]}",
        }
        if data:
            picture["base64"] = base64.b64encode(raw).decode("ascii")
    mark = {key: record[key] for key in ("style", "tint", "custom")}
    return {"bot_id": bot_id, **mark, "picture": picture}


def _writable_base(root: Path, bot_id: str) -> Path:
    base = _base(root, bot_id)
    if is_link_or_junction(base) or (os.path.lexists(base) and not base.is_dir()):
        raise BotForbidden(f".vt in bot '{bot_id}' is a link", reason="symlink")
    for name in (AVATAR_FILE, *(f"avatar.{suffix}" for suffix in KINDS.values())):
        path = base / name
        if os.path.lexists(path) and not stat.S_ISREG(os.lstat(path).st_mode):
            raise BotForbidden(f".vt/{name} in bot '{bot_id}' is not a file", reason="symlink")
    base.mkdir(mode=0o700, exist_ok=True)
    return base


def _save(base: Path, mark: dict[str, Any], picture: str | None) -> None:
    for mime, suffix in KINDS.items():
        if mime != picture:
            with contextlib.suppress(FileNotFoundError):
                (base / f"avatar.{suffix}").unlink()
    payload = {"schema": AVATAR_SCHEMA, **mark, "picture": picture}
    atomic_write(base / AVATAR_FILE, (json.dumps(payload) + "\n").encode("utf-8"))


def set_mark(
    root: Path,
    bot_id: str,
    *,
    style: int | None = None,
    tint: int | None = None,
    custom: str | None = None,
) -> dict[str, Any]:
    """Use a generated mark; a style or colour left out keeps its value. The picture is removed.

    A tint and a colour of one's own (``custom``) take each other's place.
    """
    if tint is not None and custom is not None:
        raise BotInvalid("use either a tint or a colour of your own", reason="options")
    with bots_lock(root):
        current = read_avatar(root, bot_id)
        mark = {key: current[key] for key in ("style", "tint", "custom")}
        if style is not None:
            mark["style"] = check_style(style)
        if tint is not None:
            mark.update(tint=check_tint(tint), custom=None)
        if custom is not None:
            mark.update(tint=None, custom=check_custom(custom))
        _save(_writable_base(root, bot_id), mark, None)
    return read_avatar(root, bot_id)


def set_picture(root: Path, bot_id: str, data: bytes) -> dict[str, Any]:
    """Store ``data`` (the picture's bytes or their base64 text) as the agent's picture."""
    raw = picture_bytes(data)
    mime = sniff(raw)
    if mime is None:
        raise BotInvalid("the picture must be a PNG, JPEG or WebP image", reason="type")
    with bots_lock(root):
        current = read_avatar(root, bot_id)
        base = _writable_base(root, bot_id)
        atomic_write(base / f"avatar.{KINDS[mime]}", raw)
        _save(base, {key: current[key] for key in ("style", "tint", "custom")}, mime)
    return read_avatar(root, bot_id)


__all__ = [
    "AVATAR_SCHEMA",
    "KINDS",
    "MAX_PICTURE_BYTES",
    "STYLES",
    "TINTS",
    "check_custom",
    "check_style",
    "check_tint",
    "default_style",
    "picture_bytes",
    "read_avatar",
    "set_mark",
    "set_picture",
]
