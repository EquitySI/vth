"""The entry template of a community catalog entry (Spec 41 section 17).

Every entry of the community repository (a page, a package, a market profile, a dataset) describes
itself one of two ways:

* **version 2**: ``README.md``, whose YAML front matter holds the listing (``kind``, ``title``,
  ``summary``, ``tags``, ``license``, ``support_url``, an optional cover and screenshots, the
  ``changelog``, and optionally ``repository`` and ``former_names``) and whose body is the
  description, markdown that may show the entry's own ``assets/`` images and nothing else
  (``readme.parse_readme``);
* **version 1**: ``entry.json`` (``vth.entry.v1``), ``DESCRIPTION.txt``, ``CHANGELOG.md``, a cover
  and two to six screenshots under ``assets/``.

The code is in ``src/`` with its manifest, which states the version (``release``); an entry made
before that has a folder for each version. A profile is a ``profile.yaml`` (``profile_file``), and
the images are read by ``images``.
The catalog parser takes the fields of a catalog line from here and the validator of the community
repository calls ``check_entry``, so the rules exist once. The module is pure (bytes and text in, no
disk, no network). Images are checked by their **file headers** only; nothing is decoded and there
is no imaging dependency. No SVG, no animated WebP or APNG, no remote image: a cover or screenshot
is 1280x720, at most 300 KB (cover) or 400 KB (screenshot).
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.extensions.contracts import (
    CHANGELOG_MAX,
    COVER_MAX_BYTES,
    DESCRIPTION_MAX,
    ENTRY_IMAGES_MAX_BYTES,
    ENTRY_SCHEMA,
    FILE_MAX_BYTES,
    MAX_SHOTS,
    MIN_SHOTS,
    SHOT_MAX_BYTES,
    parse_dataset,
    plugin_kind,
)
from vector_trading.extensions.ids import tier_of as tier_of
from vector_trading.extensions.images import (
    ENTRY_PICTURES_MAX_BYTES,
    Image,
    check_image,
    check_pictures,
    image_header,
)
from vector_trading.extensions.readme import (
    _URL,
    BUILT_IN_ID,
    Entry,
    Fail,
    ImageRef,
    Readme,
    _alt,
    _distinct,
    _entry_fail,
    _entry_image,
    _image_fields,
    _plain,
    _same_kind,
    _shots,
    _text_fields,
    check_kind,
    check_markdown,
    parse_readme,
    readme_images,
)
from vector_trading.extensions.release import MANIFEST_OF, SRC, Shape, shape_of, stated_version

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
    "check_markdown",
    "check_profile_text",
    "image_header",
    "parse_entry",
    "parse_listing",
    "parse_readme",
    "tier_of",
]

_SHA256 = re.compile(r"[0-9a-f]{64}")
_ORIGIN = re.compile(r"(?:https|wss)://[A-Za-z0-9.-]+(?::[0-9]{1,5})?(?:/[A-Za-z0-9._~%/-]*)?")
_PERMISSION = re.compile(r"[a-z]{2,12}\.[a-z]{2,12}")
_ENTRY_KEYS = frozenset(
    {"schema", "kind", "title", "summary", "tags", "license", "support_url", "cover", "screenshots"}
)
_LISTING_KEYS = ("summary", "tags", "license", "support_url", "cover", "screenshots")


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
class Checked:
    """What ``check_entry`` read: the entry and the catalog fields the generator writes."""

    entry: Entry
    listing: Listing


# ------------------------------------------------------------------- the fields of an entry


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


def parse_entry(text: str, *, kind: str) -> Entry:
    """The ``Entry`` of an ``entry.json`` (``vth.entry.v1``) in the folder of ``kind``.

    ``kind`` is the kind the folder holds, and the file must say the same (``js`` and ``page``
    are one kind, and so are ``source`` and ``dataset``). ``title`` is 1 to 60 characters;
    ``summary`` 1 to 140; every ``alt`` 10 to 140. There is **no install command field**: what an
    item sends and needs comes from its own manifest. Any other key is refused."""
    check_kind(kind)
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


def _listing_v2(
    files: Mapping[str, bytes],
    kind: str,
    versions: Sequence[str],
    identity: tuple[str, str] | None,
) -> Entry:
    assets = [name for name in files if name.startswith("assets/")]
    limit = DESCRIPTION_MAX + CHANGELOG_MAX + 4_000
    readme = parse_readme(
        _decoded("README.md", files["README.md"], limit),
        kind=kind,
        assets=assets,
        identity=identity,
        package="pyproject.toml" in files,
    )
    for number in versions:
        if number not in readme.changelog:
            raise _entry_fail(f"README.md changelog has no note for {number}.")
    return readme.entry


def _identity(base: str) -> tuple[str, str] | None:
    """``(owner, name)`` of the entry's folder ``<kind>/<owner>/<name>``, else ``None``."""
    parts = base.split("/")
    return (parts[1], parts[2]) if len(parts) == 3 else None


def check_entry(
    kind: str,
    files: Mapping[str, bytes],
    versions: Sequence[str],
    *,
    built_in: bool = False,
    base: str = "",
    files_only: bool = False,
    identity: tuple[str, str] | None = None,
) -> Checked:
    """Every file rule of one entry (Spec 41 section 17), or the first ``ConfigError``.

    ``kind`` is the entry's kind (one of the seven, or a version 1 name). ``files`` maps a path
    inside the entry's folder (``README.md``, ``assets/cover.webp``, ``src/profile.yaml``) to its
    bytes; ``versions`` are the versions the change log must tell of: the one the manifest states,
    or each version folder of an older entry; ``built_in`` marks a profile whose version is a
    built-in locator; ``base`` is the entry's folder in the repository, put before the image paths
    of the returned ``Listing``; ``identity`` is ``(owner, name)``, which ``repository`` must name
    (by default that of ``base``). A version 2 entry has ``README.md`` (``parse_readme``, a change
    log note for each version); a version 1 entry has ``entry.json``, ``DESCRIPTION.txt`` and
    ``CHANGELOG.md`` (8000 and 20000 characters, a ``## <version>`` section for each version).
    Checks the images (3 MB for all of an entry, 5 MB for any file, ``images.check_pictures`` for
    those the README shows), that ``assets/`` holds exactly the files the listing or the
    description names, that ``src/`` of a profile or a recipe holds its one file and, unless
    ``files_only`` (the checker reads them), the profile or the recipe itself."""
    for name, data in files.items():
        if len(data) > FILE_MAX_BYTES:
            raise _entry_fail(f"{name} is over {FILE_MAX_BYTES} bytes.")
    v2 = "README.md" in files and "entry.json" not in files
    identity = identity or _identity(base)
    entry = (
        _listing_v2(files, kind, versions, identity) if v2 else _listing_v1(files, kind, versions)
    )
    cover = _file_image(files, entry.cover, COVER_MAX_BYTES, base) if entry.cover else None
    shots = tuple(_file_image(files, ref, SHOT_MAX_BYTES, base) for ref in entry.screenshots)
    named = {ref.file for ref in (entry.cover, *entry.screenshots) if ref is not None}
    if v2:
        shown = readme_images(
            _decoded("README.md", files["README.md"], DESCRIPTION_MAX + CHANGELOG_MAX + 4_000)
        )
        for name in sorted(n for n in shown if n not in files):
            raise _entry_fail(f"{name} is shown by README.md but is missing.")
        try:
            check_pictures(files, shown)
        except ConfigError as exc:
            raise _entry_fail(str(exc)) from exc
        named |= shown
    loose = sorted(n for n in files if n.startswith("assets/") and n not in named)
    if loose:
        raise _entry_fail(f"{', '.join(loose)} in assets/ is not named by the listing.")
    if sum(len(files[name]) for name in named) > ENTRY_PICTURES_MAX_BYTES:
        raise _entry_fail(f"the images are over {ENTRY_PICTURES_MAX_BYTES} bytes in total.")
    shape = _file_shape(kind, files)
    if shape is not None:
        extra = [n for n in sorted(files) if n.startswith(f"{SRC}/") and n != MANIFEST_OF[shape]]
        if extra:
            raise _entry_fail(f"{extra[0]}: src/ of a {plugin_kind(kind)} holds one file only.")
    if not files_only:
        _check_versions(kind, files, versions, built_in, shape)
    return Checked(
        entry, Listing(entry.summary, entry.tags, entry.license, entry.support_url, cover, shots)
    )


def _file_shape(kind: str, files: Mapping[str, bytes]) -> Shape | None:
    """The shape of an entry that is one file (a profile of either kind or a recipe), else
    ``None``."""
    found = plugin_kind(kind)
    if found in ("profile", "execution-profile"):
        return shape_of(found)
    return "recipe" if kind == "dataset" and "pyproject.toml" not in files else None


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
    kind: str,
    files: Mapping[str, bytes],
    versions: Sequence[str],
    built_in: bool,
    shape: Shape | None,
) -> None:
    from vector_trading.extensions.execution_profile_file import parse_execution_profile_file
    from vector_trading.extensions.profile_file import check_profile_version, parse_profile_file

    if shape is None:
        return
    if shape == "profile" and built_in:
        copies = sorted(n for n in files if n.endswith("profile.yaml"))
        if copies:
            raise _entry_fail(f"a built-in profile has no profile.yaml; found {copies[0]}.")
        return
    manifest = MANIFEST_OF[shape]
    if manifest in files:
        text = files[manifest].decode("utf-8", errors="replace")
        if shape == "profile":
            parse_profile_file(text, src=True)
        elif shape == "execution-profile":
            parse_execution_profile_file(files[manifest])
        else:
            parse_dataset(text, src=True)
        if stated_version(shape, text) not in versions:
            raise _entry_fail(f"{manifest} states another version than {', '.join(versions)}.")
        return
    if shape == "execution-profile":  # the kind is younger than src/
        raise _entry_fail(f"{manifest} is missing.")
    name = manifest.rpartition("/")[2]
    for number in versions:
        path = f"{number}/{name}"
        if path not in files:
            raise _entry_fail(f"{path} is missing.")
        text = files[path].decode("utf-8", errors="replace")
        if shape == "profile":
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
