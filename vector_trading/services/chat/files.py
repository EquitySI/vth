"""Files a person attaches to a chat session, and pictures an agent writes for it (UX11-38).

Every session has a folder ``<home>/chat/files/<session_id>/`` (mode 0700) with two parts:

- ``attached/``: the files the person attached, at most ``MAX_FILES`` of ``MAX_FILE_BYTES``
  each, mode 0600. A file is taken only when its bytes prove a known type and its name's
  extension names that type. A name is a plain file name: no separator, no ``..``, no leading
  dot, nothing that resolves outside the folder. A name never replaces another file's bytes.
- ``pictures/``: pictures the agent writes (``VT_CHAT_PICTURES_DIR`` in the harness's
  environment), served as ``img:<id>`` in base64 when their bytes are PNG, JPEG, GIF or WebP
  and they are at most ``MAX_PICTURE_BYTES``.

No file is run, and no file's content is logged or put in an error message.
"""

from __future__ import annotations

import base64
import codecs
import contextlib
import hashlib
import os
import re
import secrets
import shutil
import stat
import struct
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from vector_trading._core import ConfigError
else:
    from vector_trading.errors import ConfigError

__all__ = [
    "MAX_FILES",
    "MAX_FILE_BYTES",
    "MAX_PICTURE_BYTES",
    "AttachedFile",
    "ChatFileError",
    "add_file",
    "attached_files",
    "attachment_note",
    "base64_chunks",
    "list_pictures",
    "pictures_folder",
    "read_picture",
    "remove_session_folder",
]

MAX_FILES = 10
MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_PICTURE_BYTES = 2 * 1024 * 1024
CHUNK = 64 * 1024

_SESSION_ID = re.compile(r"s_[0-9a-f]{1,64}")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,126}[A-Za-z0-9]")
_PICTURE_ID = re.compile(r"[a-z0-9_-]{1,64}")
_PART_PREFIX = ".part-"

#: Extension -> (kind, mime). The bytes must prove the same type (``_sniff``).
TYPES: dict[str, tuple[str, str]] = {
    ".png": ("image", "image/png"),
    ".jpg": ("image", "image/jpeg"),
    ".jpeg": ("image", "image/jpeg"),
    ".gif": ("image", "image/gif"),
    ".webp": ("image", "image/webp"),
    ".pdf": ("pdf", "application/pdf"),
    ".txt": ("text", "text/plain"),
    ".log": ("text", "text/plain"),
    ".md": ("text", "text/markdown"),
    ".py": ("text", "text/x-python"),
    ".yaml": ("text", "application/yaml"),
    ".yml": ("text", "application/yaml"),
    ".toml": ("text", "application/toml"),
    ".json": ("text", "application/json"),
    ".js": ("text", "text/javascript"),
    ".ts": ("text", "text/x-typescript"),
    ".tsx": ("text", "text/x-typescript"),
    ".sql": ("text", "application/sql"),
    ".csv": ("data", "text/csv"),
    ".tsv": ("data", "text/tab-separated-values"),
}
_PICTURE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".gif", ".webp")
#: Control characters no text file holds (tab, line feed, form feed and carriage return are text).
_BAD_TEXT = re.compile("[\x00-\x08\x0b\x0e-\x1f\x7f]")


class ChatFileError(ConfigError):
    """A file or picture refused; ``code`` names why (exit code 1)."""

    exit_code = 1

    def __init__(self, code: str, message: str, **details: str) -> None:
        super().__init__(message)
        self.code = code
        self.details = dict(details)
        self.problems: list[tuple[str, str]] = []


@dataclass(frozen=True)
class AttachedFile:
    """One attached file: its name, type, size and hash; ``path`` is never shown."""

    name: str
    kind: str
    mime: str
    bytes: int
    sha256: str
    path: Path

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "kind": self.kind,
            "mime": self.mime,
            "bytes": self.bytes,
            "sha256": self.sha256,
        }


# -- folders -------------------------------------------------------------------------------------


def _check_session(session_id: str) -> str:
    if not _SESSION_ID.fullmatch(session_id):
        raise ConfigError(f"Chat session '{session_id}' not found.")
    return session_id


def _private_dir(path: Path, create: bool) -> Path | None:
    """``path`` as a real folder (never a symlink), made 0700 when created; None when absent."""
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        if not create:
            return None
        os.mkdir(path, 0o700)
        os.chmod(path, 0o700)
        info = os.lstat(path)
    if not stat.S_ISDIR(info.st_mode):
        raise ChatFileError("CHAT_FILE_FOLDER", "The session's file folder is not a plain folder.")
    return path


def _folder(home: Path, session_id: str, part: str, create: bool) -> Path | None:
    chat = home / "chat"
    if create:
        chat.mkdir(parents=True, exist_ok=True)
    current: Path | None = chat
    for name in ("files", _check_session(session_id), part):
        if current is None:
            return None
        current = _private_dir(current / name, create)
    return current


def pictures_folder(home: Path, session_id: str) -> Path:
    """The folder the session's agent writes pictures to, made when missing."""
    folder = _folder(home, session_id, "pictures", create=True)
    if folder is None:
        raise ConfigError("The session's picture folder could not be made.")
    return folder


def remove_session_folder(home: Path, session_id: str) -> None:
    """Delete a session's attached files and pictures (its folder; never a symlink's target)."""
    if not _SESSION_ID.fullmatch(session_id):
        return
    folder = home / "chat" / "files" / session_id
    try:
        info = os.lstat(folder)
    except FileNotFoundError:
        return
    if stat.S_ISDIR(info.st_mode):
        shutil.rmtree(folder)
    else:
        folder.unlink()


# -- types ---------------------------------------------------------------------------------------


def _check_name(name: str) -> tuple[str, str]:
    """The name and its lowercased extension; refuses anything but a plain known file name."""
    if not _NAME.fullmatch(name) or ".." in name:
        raise ChatFileError(
            "CHAT_FILE_NAME",
            "File name refused: use up to 128 letters, digits, spaces, '.', '_' or '-', "
            "starting and ending with a letter or digit, with no '..' or folder.",
        )
    extension = os.path.splitext(name)[1].lower()
    if extension not in TYPES:
        raise ChatFileError(
            "CHAT_FILE_TYPE",
            f"File type not supported: {name}. Supported: {', '.join(sorted(TYPES))}.",
            name=name,
        )
    return name, extension


def _binary_mime(head: bytes) -> str | None:
    """The mime type the first bytes prove, for the binary types; None for anything else."""
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(head) >= 12 and head.startswith(b"RIFF") and head[8:12] == b"WEBP":
        return "image/webp"
    if head.startswith(b"%PDF-"):
        return "application/pdf"
    return None


class _Sniffer:
    """Reads a file's bytes once, as they arrive, and says which type they prove."""

    def __init__(self) -> None:
        self.head = b""
        self.size = 0
        self.text = True
        self.first = ""
        self._decoder = codecs.getincrementaldecoder("utf-8-sig")()
        self._digest = hashlib.sha256()

    def feed(self, chunk: bytes) -> None:
        self.size += len(chunk)
        self._digest.update(chunk)
        if len(self.head) < 64:
            self.head = (self.head + chunk)[:64]
        if not self.text:
            return
        try:
            decoded = self._decoder.decode(chunk)
        except UnicodeDecodeError:
            self.text = False
            return
        if _BAD_TEXT.search(decoded):
            self.text = False
        elif not self.first:
            self.first = decoded.lstrip()[:1]

    def mime(self) -> str | None:
        found = _binary_mime(self.head)
        if found is not None:
            return found
        if self.size == 0 or not self.text:
            return None
        try:
            self._decoder.decode(b"", final=True)
        except UnicodeDecodeError:
            return None
        return "text"

    @property
    def sha256(self) -> str:
        return self._digest.hexdigest()


def _matches(extension: str, sniffed: str | None) -> bool:
    kind, mime = TYPES[extension]
    if kind in ("image", "pdf"):
        return sniffed == mime
    return sniffed == "text"


def _type_error(name: str) -> ChatFileError:
    return ChatFileError(
        "CHAT_FILE_TYPE",
        f"The bytes of {name} are not of the type its name says, or of no supported type.",
        name=name,
    )


def _accept(name: str, extension: str, sniffer: _Sniffer, path: Path) -> AttachedFile:
    ok = _matches(extension, sniffer.mime())
    if ok and extension == ".json":
        ok = sniffer.first in ("{", "[")
    if not ok:
        raise _type_error(name)
    kind, mime = TYPES[extension]
    return AttachedFile(name, kind, mime, sniffer.size, sniffer.sha256, path)


# -- attach --------------------------------------------------------------------------------------


def _regular_names(folder: Path) -> list[str]:
    names = []
    for entry in os.scandir(folder):
        if not entry.name.startswith(".") and entry.is_file(follow_symlinks=False):
            names.append(entry.name)
    return sorted(names)


def _open_own(path: Path) -> int | None:
    """A read descriptor of ``path`` when it is a regular file with one link, not a symlink.

    ``O_NONBLOCK`` keeps a pipe put in its place from hanging the open; a second hard link
    would be a file of another folder.
    """
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        os.close(fd)
        return None
    return fd


def _read_existing(path: Path, name: str, extension: str) -> AttachedFile | None:
    """The attached file at ``path`` when it is a regular file of its type; None otherwise."""
    fd = _open_own(path)
    if fd is None:
        return None
    with os.fdopen(fd, "rb") as handle:
        sniffer = _Sniffer()
        while chunk := handle.read(CHUNK):
            sniffer.feed(chunk)
            if sniffer.size > MAX_FILE_BYTES:
                return None
    try:
        return _accept(name, extension, sniffer, path)
    except ChatFileError:
        return None


def add_file(
    home: Path, session_id: str, name: str, chunks: Iterable[bytes]
) -> tuple[AttachedFile, bool]:
    """Copy ``chunks`` into the session's folder as ``name``; the file, and whether it is new.

    The same name with the same bytes returns the file already there. Reading stops at the first
    chunk past ``MAX_FILE_BYTES``.
    """
    name, extension = _check_name(name)
    folder = _folder(home, session_id, "attached", create=True)
    if folder is None:
        raise ConfigError("The session's file folder could not be made.")
    target = folder / name
    taken = _regular_names(folder)
    if name not in taken and len(taken) >= MAX_FILES:
        raise ChatFileError(
            "CHAT_FILE_LIMIT", f"A session holds at most {MAX_FILES} files.", limit=str(MAX_FILES)
        )
    part = folder / f"{_PART_PREFIX}{secrets.token_hex(8)}"
    fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        sniffer = _Sniffer()
        with os.fdopen(fd, "wb") as handle:
            for chunk in chunks:
                sniffer.feed(chunk)
                if sniffer.size > MAX_FILE_BYTES:
                    raise ChatFileError(
                        "CHAT_FILE_TOO_LARGE",
                        f"{name} is over {MAX_FILE_BYTES // (1024 * 1024)} MiB.",
                        name=name,
                        limit=str(MAX_FILE_BYTES),
                    )
                handle.write(chunk)
        found = _accept(name, extension, sniffer, target)
        try:
            os.link(part, target, follow_symlinks=False)
            os.unlink(part)
        except FileExistsError:
            existing = _read_existing(target, name, extension)
            if existing is not None and existing.sha256 == found.sha256:
                return existing, False
            raise ChatFileError(
                "CHAT_FILE_EXISTS",
                f"The session already has a different file named {name}.",
                name=name,
            ) from None
        if len(_regular_names(folder)) > MAX_FILES:  # another add won the last place
            os.unlink(target)
            raise ChatFileError(
                "CHAT_FILE_LIMIT",
                f"A session holds at most {MAX_FILES} files.",
                limit=str(MAX_FILES),
            )
        return found, True
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(part)


def attached_files(
    home: Path, session_id: str, names: Iterable[str] | None = None
) -> list[AttachedFile]:
    """The files named in ``names``, checked again, in that order (a bad one is refused).

    With no ``names``, every file of the folder that passes the same checks.
    """
    folder = _folder(home, session_id, "attached", create=False)
    present = _regular_names(folder) if folder is not None else []
    if names is None:
        listed = []
        for name in present:
            extension = os.path.splitext(name)[1].lower()
            if folder is not None and extension in TYPES:
                item = _read_existing(folder / name, name, extension)
                if item is not None:
                    listed.append(item)
        return listed
    wanted = list(dict.fromkeys(names))
    if len(wanted) > MAX_FILES:
        raise ChatFileError("CHAT_FILE_LIMIT", f"A message takes at most {MAX_FILES} files.")
    found = []
    for raw in wanted:
        name, extension = _check_name(raw)
        if folder is None or name not in present:
            raise ChatFileError(
                "CHAT_FILE_NOT_FOUND",
                f"No file named {name} in this session; add it with 'chat files add'.",
                name=name,
            )
        item = _read_existing(folder / name, name, extension)
        if item is None:
            raise _type_error(name)
        found.append(item)
    return found


def attachment_note(files: list[AttachedFile]) -> str:
    """The lines the harness's prompt gets after the person's text: where each file is."""
    lines = ["[Files the person attached to this message; open them at these paths:]"]
    for item in files:
        lines.append(f"- {item.name} ({item.mime}, {item.bytes} bytes): {item.path.resolve()}")
    return "\n".join(lines)


def base64_chunks(text_chunks: Iterable[str]) -> Iterator[bytes]:
    """Decode base64 text arriving in pieces; whitespace is skipped, other bad input refused."""
    pending = ""
    for piece in text_chunks:
        pending += "".join(piece.split())
        whole = len(pending) - len(pending) % 4
        if whole:
            yield _decode(pending[:whole])
            pending = pending[whole:]
    if pending:
        yield _decode(pending)


def _decode(text: str) -> bytes:
    try:
        return base64.b64decode(text, validate=True)
    except ValueError:
        raise ChatFileError("CHAT_FILE_TYPE", "The input is not valid base64.") from None


# -- pictures ------------------------------------------------------------------------------------


def _size_of(head: bytes, mime: str) -> tuple[int | None, int | None]:
    """Width and height read from a picture's header; None when the header does not say."""
    try:
        if mime == "image/png" and head[12:16] == b"IHDR":
            width, height = struct.unpack(">II", head[16:24])
            return int(width), int(height)
        if mime == "image/gif":
            width, height = struct.unpack("<HH", head[6:10])
            return int(width), int(height)
        if mime == "image/webp":
            return _webp_size(head)
        if mime == "image/jpeg":
            return _jpeg_size(head)
    except struct.error:
        return None, None
    return None, None


def _webp_size(head: bytes) -> tuple[int | None, int | None]:
    chunk = head[12:16]
    if chunk == b"VP8 ":
        width, height = struct.unpack("<HH", head[26:30])
        return int(width) & 0x3FFF, int(height) & 0x3FFF
    if chunk == b"VP8L":
        bits = int.from_bytes(head[21:25], "little")
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    if chunk == b"VP8X":
        width = int.from_bytes(head[24:27], "little") + 1
        height = int.from_bytes(head[27:30], "little") + 1
        return width, height
    return None, None


def _jpeg_size(data: bytes) -> tuple[int | None, int | None]:
    at = 2
    while at + 9 < len(data):
        if data[at] != 0xFF:
            return None, None
        marker = data[at + 1]
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            height, width = struct.unpack(">HH", data[at + 5 : at + 9])
            return int(width), int(height)
        at += 2 + int(struct.unpack(">H", data[at + 2 : at + 4])[0])
    return None, None


def _picture_file(folder: Path, picture_id: str) -> tuple[Path, os.stat_result] | None:
    for extension in _PICTURE_EXTENSIONS:
        path = folder / f"{picture_id}{extension}"
        with contextlib.suppress(FileNotFoundError):
            info = os.lstat(path)
            if stat.S_ISREG(info.st_mode):
                return path, info
    return None


def list_pictures(home: Path, session_id: str) -> list[dict[str, Any]]:
    """The session's pictures without their bytes: id, ref, state, mime, size; sorted by id."""
    folder = _folder(home, session_id, "pictures", create=False)
    if folder is None:
        return []
    ids = set()
    for name in _regular_names(folder):
        stem, extension = os.path.splitext(name)
        if extension in _PICTURE_EXTENSIONS and _PICTURE_ID.fullmatch(stem):
            ids.add(stem)
    rows = []
    for picture_id in sorted(ids):
        try:
            row = read_picture(home, session_id, picture_id, with_data=False)
        except ChatFileError as exc:
            state = "too_large" if exc.code == "CHAT_PICTURE_TOO_LARGE" else "not_picture"
            row = {"id": picture_id, "ref": f"img:{picture_id}", "state": state}
        rows.append(row)
    return rows


def read_picture(
    home: Path, session_id: str, picture_id: str, *, with_data: bool = True
) -> dict[str, Any]:
    """The picture ``img:<picture_id>`` of a session, in base64 unless ``with_data`` is false."""
    if not _PICTURE_ID.fullmatch(picture_id):
        raise ChatFileError(
            "CHAT_PICTURE_ID",
            "A picture id is 1 to 64 lowercase letters, digits, '_' or '-'.",
        )
    folder = _folder(home, session_id, "pictures", create=False)
    found = _picture_file(folder, picture_id) if folder is not None else None
    if found is None:
        raise ChatFileError(
            "CHAT_PICTURE_NOT_FOUND", f"No picture img:{picture_id} in this session.", id=picture_id
        )
    path, info = found
    if info.st_size > MAX_PICTURE_BYTES:
        raise ChatFileError(
            "CHAT_PICTURE_TOO_LARGE",
            f"Picture img:{picture_id} is over {MAX_PICTURE_BYTES // (1024 * 1024)} MiB.",
            id=picture_id,
            limit=str(MAX_PICTURE_BYTES),
        )
    fd = _open_own(path)
    if fd is None:
        raise ChatFileError(
            "CHAT_PICTURE_NOT_FOUND", f"No picture img:{picture_id} in this session.", id=picture_id
        )
    with os.fdopen(fd, "rb") as handle:
        data = handle.read(MAX_PICTURE_BYTES + 1 if with_data else 64 * 1024)
    mime = _binary_mime(data[:64])
    if mime is None or not mime.startswith("image/"):
        raise ChatFileError(
            "CHAT_PICTURE_TYPE",
            f"img:{picture_id} is not a PNG, JPEG, GIF or WebP picture.",
            id=picture_id,
        )
    if with_data and len(data) > MAX_PICTURE_BYTES:
        raise ChatFileError(
            "CHAT_PICTURE_TOO_LARGE",
            f"Picture img:{picture_id} is over {MAX_PICTURE_BYTES // (1024 * 1024)} MiB.",
            id=picture_id,
            limit=str(MAX_PICTURE_BYTES),
        )
    width, height = _size_of(data, mime)
    row: dict[str, Any] = {
        "id": picture_id,
        "ref": f"img:{picture_id}",
        "state": "ready",
        "mime": mime,
        "bytes": info.st_size if not with_data else len(data),
        "width": width,
        "height": height,
    }
    if with_data:
        row["base64"] = base64.b64encode(data).decode("ascii")
    return row
