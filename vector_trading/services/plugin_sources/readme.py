"""What a ``README.md`` of the catalog says: its text, its change log and the pictures it names
(Spec 41 section 15.6).

The file is **untrusted text**: anybody can write one, and the checker of the community repository
is another program. So nothing here trusts its form, nothing draws it, and no function returns HTML:
``split`` gives the front matter and the body as text, ``changes`` and ``changelog`` read the one
key they need from the parsed YAML nodes without building any value of the document, ``pictures``
finds the files of ``assets/`` that the body names. ``check_picture`` reads the header of one, and
``release_of`` says where the files of a version are.

The module is pure: text in, no disk, no network. ``files.py`` reads the bytes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any, Final

from vector_trading.errors import ConfigError
from vector_trading.extensions.catalog import version_key
from vector_trading.extensions.images import (
    PICTURE_PIXELS_MAX,
    PICTURE_SIDE_MAX,
    PICTURES_MAX,
    image_header,
)
from vector_trading.extensions.readme import FRONT_CHARS, FRONT_LEVELS, front_excess
from vector_trading.extensions.release import VERSION
from vector_trading.lazy import yaml
from vector_trading.services.plugin_sources.base import Listing

__all__ = [
    "BODY_CHARS",
    "CHANGELOG_CHARS",
    "CHANGELOG_VERSIONS",
    "FRONT_CHARS",
    "FRONT_LEVELS",
    "PICTURE_PATH",
    "README",
    "Release",
    "Text",
    "asset_url",
    "changelog",
    "changes",
    "check_picture",
    "pictures",
    "release_of",
    "sniff",
    "split",
]

README: Final = "README.md"
#: The most characters of the body, and of the change log made from the front matter. The limits of
#: the front matter itself are those of the entry checker, ``FRONT_CHARS`` and ``FRONT_LEVELS``.
BODY_CHARS: Final = 8000
CHANGELOG_CHARS: Final = 20000
CHANGELOG_VERSIONS: Final = 200

#: The front matter: the lines between a first line ``---`` and the next line ``---``.
_FRONT = re.compile(r"\A---[ \t]*\n(?P<front>(?:.*?\n)??)---[ \t]*(?:\n|\Z)", re.DOTALL)
#: Every control character but a tab and a newline (Windows line ends are made newlines before).
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
#: The characters that turn the direction of a text: they can show ``gnp.exe`` as ``exe.png``.
_DIRECTION = re.compile("[\u202a-\u202e\u2066-\u2069]")
_SURROGATE = re.compile("[\ud800-\udfff]")
#: A picture is one file directly in ``assets/``. The characters are those of a request path.
_FILE = r"[A-Za-z0-9][A-Za-z0-9._-]*\.(?:png|jpg|jpeg|webp)"
#: The target of an inline link or picture, ``](target)``, or of a reference, ``[name]: target``.
_TARGET = re.compile(rf"\](?:\(|:)\s*<?(?:\./)?(?P<file>assets/{_FILE})(?=[\s>)]|\Z)")
#: The path of a picture in the repository: ``<kind>/<owner>/<name>/assets/<file>``.
PICTURE_PATH = re.compile(
    rf"(?P<entry>[a-z]+/[a-z0-9-]+/[A-Za-z0-9][A-Za-z0-9._-]*)/(?P<file>assets/{_FILE})"
)
#: The media type each extension of an image must have.
EXTENSIONS: Final = {
    ".webp": "image/webp",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}
_TEXT_TAG = "tag:yaml.org,2002:str"


@dataclass(frozen=True)
class Release:
    """Where the files of one version are: in ``folder`` (the entry's folder, that holds the
    ``README.md``) at ``commit``, or, when the catalog names no commit, at the head. The repository
    is the one of the source that lists the version, as for an install."""

    version: str
    commit: str | None
    folder: str

    @property
    def at(self) -> dict[str, str]:
        """The ``commit`` argument of ``read_file``: given only when there is a commit."""
        return {} if self.commit is None else {"commit": self.commit}


@dataclass(frozen=True)
class Text:
    """A ``README.md``: the YAML text of its front matter (empty when it has none) and its body, at
    most ``BODY_CHARS`` characters of it; ``cut`` says that there was more."""

    front: str
    body: str
    cut: bool


def release_of(listing: Listing, version: str | None) -> Release:
    """The release of ``version`` (the latest without one); ``ConfigError`` when the catalog lists
    no such version."""
    chosen = listing.entry.resolve(version)
    return Release(chosen.version, chosen.commit, listing.entry_dir)


def split(raw: bytes) -> Text:
    """The front matter and the body of a ``README.md``. ``ConfigError`` when it is not UTF-8 or
    holds a control character. A byte-order mark and Windows line ends are read as normal text, and
    the characters that turn the direction of a text are left out. The front matter is taken off
    whether or not it is YAML; one that is never closed is part of the body."""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ConfigError(f"{README} is not UTF-8 text") from None
    text = text.removeprefix("\ufeff").replace("\r\n", "\n")
    if _CONTROL.search(text):
        raise ConfigError(f"{README} holds a control character")
    text = _DIRECTION.sub("", text)
    match = _FRONT.match(text)
    front, body = ("", text) if match is None else (match["front"], text[match.end() :])
    return Text(front, body[:BODY_CHARS], len(body) > BODY_CHARS)


def pictures(body: str) -> tuple[str, ...]:
    """The first ``PICTURES_MAX`` different files that ``body`` names as ``assets/<file>`` or
    ``./assets/<file>``, in its order. The search is plain: a file that only code names may be
    among them, which shows nothing."""
    found = dict.fromkeys(match["file"] for match in _TARGET.finditer(body))
    return tuple(found)[:PICTURES_MAX]


def asset_url(source_id: str, revision: str, path: str) -> str:
    return f"/api/v1/plugins/assets/{source_id}/{revision}/{path}"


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


def check_picture(path: str, data: bytes) -> str:
    """The media type of the picture ``path`` that a README names; ``ConfigError`` when ``data`` is
    not an image of its extension, is animated, or has too many pixels."""
    media = sniff(data)
    if media is None or media != EXTENSIONS.get(PurePosixPath(path).suffix):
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
    return media


def changes(front: str) -> list[dict[str, str]]:
    """The notes of the ``changelog`` of the front matter, ``{version, text}``, newest first, each
    as plain text: at most ``CHANGELOG_VERSIONS`` of them, cut where the text of ``changelog`` has
    ``CHANGELOG_CHARS`` characters. Empty when it has none, when the front matter is outside its
    limits (``front_excess``), or when YAML cannot read it."""
    try:
        # ``split`` keeps the last line end, which the checker does not count
        notes = {} if front_excess(front.removesuffix("\n")) else _notes(front)
    except (yaml.YAMLError, RecursionError, ValueError):
        return []
    newest = sorted(notes, key=lambda version: (version_key(version), version), reverse=True)
    found: list[dict[str, str]] = []
    room = CHANGELOG_CHARS + 1  # `changelog` ends without the empty line of the last section
    for version in newest[:CHANGELOG_VERSIONS]:
        room -= len(_section(version, ""))
        text = notes[version][: max(room, 0)].rstrip()
        if not text:
            break
        found.append({"version": version, "text": text})
        room -= len(text)
    return found


def _section(version: str, text: str) -> str:
    return f"## {version}\n{text}\n\n"


def changelog(front: str) -> str | None:
    """The same notes as one text: ``## <version>``, the note and an empty line for each; ``None``
    when there is none."""
    sections = [_section(item["version"], item["text"]) for item in changes(front)]
    return "".join(sections).removesuffix("\n") if sections else None


def _notes(front: str) -> dict[str, str]:
    """The notes by version. The document is read as nodes and no value of it is made, so an alias
    or a merge key is never multiplied and a number of any length costs nothing."""
    notes: dict[str, str] = {}
    root = yaml.compose(front, Loader=yaml.SafeLoader)
    for key, value in _pairs(root):
        if _text(key) == "changelog":
            notes = {}
            for version, note in _pairs(value):
                name, said = _text(version), _note(note)
                if name is not None and VERSION.fullmatch(name) and said:
                    notes[name] = said
    return notes


def _pairs(node: Any) -> list[tuple[Any, Any]]:
    return node.value if isinstance(node, yaml.MappingNode) else []


def _text(node: Any) -> str | None:
    """The text of a node, or ``None`` when it is a number, a date, a list or anything else."""
    if isinstance(node, yaml.ScalarNode) and node.tag == _TEXT_TAG:
        return str(node.value)
    return None


def _note(node: Any) -> str | None:
    """A note as plain text. An escape of a quoted YAML text can write what ``split`` refuses in the
    file itself, so it is looked at again; such a note is left out."""
    text = _text(node)
    if text is None:
        return None
    text = _DIRECTION.sub("", text.replace("\r\n", "\n"))
    return None if _CONTROL.search(text) or _SURROGATE.search(text) else text.strip()
