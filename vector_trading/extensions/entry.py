"""The entry template of a community catalog entry (Spec 41 section 17).

Every entry of the community repository (a page, a package, a market profile, a dataset) describes
itself one of two ways:

* **version 2**: ``README.md``, whose YAML front matter holds the listing (``kind``, ``title``,
  ``summary``, ``tags``, ``license``, ``support_url``, an optional cover and screenshots, and the
  ``changelog``) and whose body is the description, markdown that may show the entry's own
  ``assets/`` images and nothing else (``parse_readme``);
* **version 1**: ``entry.json`` (``vth.entry.v1``), ``DESCRIPTION.txt``, ``CHANGELOG.md``, a cover
  and two to six screenshots under ``assets/``.

A profile version is a ``profile.yaml`` (``profile_file``), and the images are read by ``images``.
The catalog parser takes the fields of a catalog line from here and the validator of the community
repository calls ``check_entry``, so the rules exist once. The module is pure (bytes and text in, no
disk, no network). Images are checked by their **file headers** only; nothing is decoded and there
is no imaging dependency. No SVG, no animated WebP or APNG, no remote image: a cover or screenshot
is 1280x720, at most 300 KB (cover) or 400 KB (screenshot).
"""

from __future__ import annotations

import json
import re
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
    LICENSES,
    MAX_SHOTS,
    MIN_SHOTS,
    PLUGIN_KINDS,
    SHOT_MAX_BYTES,
    TIERS,
    parse_dataset,
    plugin_kind,
)
from vector_trading.extensions.images import Image, check_image, image_header
from vector_trading.lazy import yaml

__all__ = [
    "BUILT_IN_ID",
    "Checked",
    "Entry",
    "Image",
    "ImageRef",
    "Listing",
    "Readme",
    "check_entry",
    "check_image",
    "check_profile_text",
    "image_header",
    "parse_entry",
    "parse_listing",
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

Fail = Callable[[str], ConfigError]


def tier_of(owner: str) -> str:
    """``official`` when ``owner`` is ``equitysi``, else ``community``: derived, never written by
    an author (Spec 41 section 15)."""
    return TIERS[0] if owner == ids.MAINTAINER_OWNER else TIERS[1]


def _entry_fail(message: str) -> ConfigError:
    return ConfigError(f"entry: {message}")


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
class Checked:
    """What ``check_entry`` read: the entry and the catalog fields the generator writes."""

    entry: Entry
    listing: Listing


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
    from vector_trading.extensions.profile_file import check_profile_version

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


def check_profile_text(text: str) -> str:
    """The ``market_id`` of a profile file the catalog may carry (``parse_profile_file`` of
    ``profile_file``). The engine's own loader (``vth profiles validate``) still runs before
    anything is installed."""
    from vector_trading.extensions.profile_file import parse_profile_file

    return parse_profile_file(text).market_id
