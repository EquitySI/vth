"""The ``README.md`` of a community entry: its listing, its description and its change log (Spec 41
section 17.2).

The front matter (YAML between two ``---`` lines) is the listing a catalog line is made from, and
the body is the description, markdown that may show the entry's own ``assets/`` images and nothing
else. The fields an ``entry.json``, a catalog line and a ``profile.yaml`` share with it (plain text,
tags, license, images, change log) are here too, once: ``entry`` and ``profile_file`` read them from
this module, and it imports neither. The module is pure: text in, no disk, no network.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from vector_trading.errors import ConfigError
from vector_trading.extensions import ids
from vector_trading.extensions.contracts import (
    CATALOG_KINDS,
    CHANGELOG_MAX,
    DESCRIPTION_MAX,
    IMAGE_EXTENSIONS,
    LICENSES,
    MAX_SHOTS,
    PLUGIN_KINDS,
    plugin_kind,
)
from vector_trading.lazy import yaml

__all__ = [
    "BUILT_IN_ID",
    "FRONT_CHARS",
    "FRONT_LEVELS",
    "Entry",
    "ImageRef",
    "Readme",
    "check_kind",
    "check_markdown",
    "front_excess",
    "parse_readme",
    "readme_images",
]

#: The market id of a built-in profile (Spec 07 section 2.1).
BUILT_IN_ID: Final = re.compile(r"[a-z0-9_]{1,48}")
#: The most characters of a front matter, and the most mappings and lists inside one another. A
#: whole ``README.md`` of an entry has at most 32 000 characters, and a listing needs three levels
#: (``screenshots``: the mapping, its list, one image). The checker and the reader of the catalog
#: (``plugin_sources/readme.py``) both use these.
FRONT_CHARS: Final = 32_000
FRONT_LEVELS: Final = 5
_TAG = re.compile(r"[a-z0-9-]{2,24}")
_URL = re.compile(r"https://[A-Za-z0-9.-]+(?::[0-9]{1,5})?(?:/[A-Za-z0-9._~%/-]*)?")
_HTML = re.compile(r"</?[A-Za-z!?]")
_FILE = re.compile(r"assets/[a-z0-9][a-z0-9._-]{0,63}")
_README_KEYS = frozenset(
    {"kind", "title", "summary", "tags", "license", "support_url", "cover", "screenshots",
     "changelog", "repository", "former_names"}
)  # fmt: skip
_README_REQUIRED = _README_KEYS - {"cover", "screenshots", "repository", "former_names"}
_FRONT = re.compile(r"\A---[ \t]*\r?\n(?P<front>.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)
#: A markdown image or link: ``![alt](target)`` or ``[text](target)``.
_MD_TARGET = re.compile(r"(?P<image>!?)\[[^\]\n]*\]\(\s*(?P<target><[^>\n]*>|[^)\s]*)[^)\n]*\)")
_MD_REFERENCE = re.compile(r"^\s{0,3}\[[^\]\n]+\]:\s*(?P<target>\S+)", re.MULTILINE)
_VERSION_KEY = re.compile(r"\d{1,9}\.\d{1,9}\.\d{1,9}(?:-[0-9A-Za-z.-]{1,32})?")

Fail = Callable[[str], ConfigError]


def _entry_fail(message: str) -> ConfigError:
    return ConfigError(f"entry: {message}")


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
    note per released version; ``repository`` is the plugin's own repository and ``former_names``
    the names it had before, when the listing gives them."""

    entry: Entry
    description: str
    changelog: dict[str, str]
    repository: str | None = None
    former_names: tuple[str, ...] = ()


# ------------------------------------------------------------------- the fields of a listing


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


def _same_kind(found: Any, kind: str) -> bool:
    """``found`` (what a file says) names the kind ``kind`` names, in either spelling."""
    try:
        return isinstance(found, str) and plugin_kind(found) == plugin_kind(kind)
    except ConfigError:
        return False


def check_kind(kind: str) -> None:
    """``ConfigError`` when ``kind`` is neither a catalog kind nor one of the five."""
    if kind not in CATALOG_KINDS and kind not in PLUGIN_KINDS:
        raise _entry_fail(f"kind must be one of {', '.join(PLUGIN_KINDS)}; found {kind!r}.")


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


def front_excess(front: str) -> str | None:
    """Which limit the front matter ``front`` is outside of, as the end of a sentence about it, or
    ``None``. It is asked before the document is composed: the length first, then the levels, read
    from the events of the YAML up to the first one that is too deep. An error of the YAML that
    comes before that is raised as it is."""
    if len(front.replace("\r\n", "\n")) > FRONT_CHARS:
        return f"is too long: at most {FRONT_CHARS} characters"
    level = 0
    for event in yaml.parse(front, Loader=yaml.SafeLoader):
        if isinstance(event, yaml.CollectionStartEvent):
            level += 1
            if level > FRONT_LEVELS:
                return f"is nested too deeply: at most {FRONT_LEVELS} levels"
        elif isinstance(event, yaml.CollectionEndEvent):
            level -= 1
    return None


def _front_matter(text: str, name: str) -> tuple[dict[str, Any], str]:
    match = _FRONT.match(text)
    if match is None:
        raise _entry_fail(f"{name} must start with front matter between two --- lines.")
    try:
        excess = front_excess(match["front"])
        front = yaml.safe_load(match["front"]) if excess is None else None
    except (yaml.YAMLError, ValueError) as exc:  # a date that does not exist is a ValueError
        raise _entry_fail(f"the front matter of {name} is not valid YAML ({exc}).") from exc
    except RecursionError as exc:  # a merge key that names its own mapping
        raise _entry_fail(f"the front matter of {name} is nested too deeply.") from exc
    if excess is not None:
        raise _entry_fail(f"the front matter of {name} {excess}.")
    if not isinstance(front, dict):
        raise _entry_fail(f"the front matter of {name} must be a mapping.")
    return front, text[match.end() :]


def readme_images(text: str) -> set[str]:
    """The targets of the images the markdown ``text`` shows (``![alt](target)``)."""
    return {m["target"].strip("<>") for m in _MD_TARGET.finditer(text) if m["image"]}


def _repository(url: Any, identity: tuple[str, str] | None) -> str:
    """``repository`` of the front matter (``ids.check_repository``). Without ``identity`` (a
    README read alone) only its form is checked, against the owner and the name it gives."""
    if not isinstance(url, str):
        raise _entry_fail("repository must be a text, https://github.com/<owner>/<name>.")
    owner, name = identity or tuple(["", "", *url.lower().split("/")][-2:])
    try:
        return ids.check_repository(url, owner, name)
    except ConfigError as exc:
        raise _entry_fail(str(exc)) from exc


def _former_names(names: Any, package: bool) -> tuple[str, ...]:
    if not isinstance(names, list) or not all(isinstance(name, str) for name in names):
        raise _entry_fail("former_names must be a list of names.")
    try:
        return ids.check_former_names(names, package=package)
    except ConfigError as exc:
        raise _entry_fail(str(exc)) from exc


def parse_readme(
    text: str,
    *,
    kind: str,
    assets: Collection[str] = (),
    identity: tuple[str, str] | None = None,
    package: bool = False,
) -> Readme:
    """The ``Readme`` of a ``README.md`` in the folder of ``kind`` (the version 2 listing).

    The front matter (YAML between two ``---`` lines) has ``kind`` (the folder's), ``title`` (1 to
    60 characters), ``summary`` (1 to 140), ``tags``, ``license``, ``support_url`` and
    ``changelog`` (each released version to its note), and optionally ``cover``, 0 to 6
    ``screenshots`` (``{file, alt}`` of ``assets/``), ``repository`` (the plugin's own repository,
    ``https://github.com/<owner>/<name>`` of the ``identity`` ``(owner, name)``) and
    ``former_names`` (names it had before, under the name rule of a ``package`` or of the other
    kinds). Any other key is refused. The body is the description (``check_markdown``); ``assets``
    are the entry's ``assets/`` files it may show. A front matter outside ``FRONT_CHARS`` or
    ``FRONT_LEVELS`` is refused."""
    check_kind(kind)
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
    repository = _repository(front["repository"], identity) if "repository" in front else None
    former = _former_names(front["former_names"], package) if "former_names" in front else ()
    return Readme(entry, description, changelog, repository, former)
