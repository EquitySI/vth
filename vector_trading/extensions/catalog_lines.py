"""The lines of a plugin catalog, version 1 and version 2 (Spec 41 sections 15.2 and 15.6), and
the parts of a line that version 3 shares with them (``catalog_v3.py``).

``read_entry`` reads one line of ``plugins`` (version 1) or ``entries`` (version 2) into a
``CatalogEntry``, or refuses it with the rule it breaks; ``catalog.parse_catalog`` reads the
document around them. The module is pure: no disk, no network.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.extensions import ids
from vector_trading.extensions.catalog import (
    CatalogEntry,
    CatalogVersion,
    _is_prerelease,
    _object,
    _reject,
    _title,
    _version,
    version_key,
)
from vector_trading.extensions.contracts import (
    CATALOG_KIND_FOLDER,
    COPY_KINDS,
    FOLDER_OF_KIND,
    FOLDER_PATTERN,
    KINDS_OF_CATALOG_V3,
    NAMESPACED_FOLDER_PATTERN,
    PACKAGE_PLUGIN_KINDS,
    RESERVED_KINDS,
    V1_KINDS,
    CatalogKind,
    PluginKind,
)
from vector_trading.extensions.entry import BUILT_IN_ID, parse_listing, tier_of
from vector_trading.extensions.manifest import JS_RUNTIMES, parse_js_manifest

__all__ = ["read_entry"]

_LISTING = frozenset(
    {"summary", "tags", "license", "support_url", "cover", "screenshots", "hosts", "permissions"}
)
_COMMON = frozenset({"id", "owner", "name", "title", "kind", "tier", "latest", "versions"})
_V2_COMMON = frozenset({"id", "owner", "name", "title", "kind", "tier", "latest", "versions"})
_COMMIT = re.compile(r"[0-9a-f]{40}")
_MAX_VERSIONS = 200
_COPY_KEYS = _COMMON | _LISTING | {"runtime"}
_PACKAGE_KEYS = _COMMON | _LISTING | {"slug", "folder", "wheels"}
_COPY_REQUIRED = frozenset({"name", "title", "latest", "versions"})
_PACKAGE_REQUIRED = frozenset({"name", "title", "kind", "folder", "latest", "versions"})
_V2_KEYS = _V2_COMMON | _LISTING | {"package", "runtime"}
_V2_REQUIRED = frozenset({"owner", "name", "title", "kind", "latest", "versions"})
_VERSION_KEYS = {
    "js": frozenset({"version", "folder", "yanked"}),
    "dataset": frozenset({"version", "folder", "yanked"}),
    "profile": frozenset({"version", "folder", "built_in", "yanked"}),
}
_PACKAGE_VERSION_KEYS = frozenset({"version", "commit", "yanked"})


@dataclass(frozen=True)
class _Header:
    """The checked fields every entry has."""

    item: dict[str, Any]
    name: str
    kind: str
    title: str
    folder: str | None
    owner: str
    slug: str
    prefix: str  # the entry's folder: a copy kind's version folder without its number


def _copy_header(item: dict[str, Any], where: str, kind: str) -> tuple[str, str, str, str]:
    """``(name, owner, slug, prefix)`` of a JS, profile or dataset line. A JS line may have no
    owner (it is ``equitysi`` and the folder is ``plugins/<name>``); the two new kinds must name
    one."""
    top = CATALOG_KIND_FOLDER[kind]  # type: ignore[index]
    try:
        if "owner" not in item and kind != "js":
            raise ConfigError(f"a {kind} entry needs an owner.")
        if "owner" not in item:
            name, owner, prefix = ids.js_parts(item["name"], None)
        else:
            name, owner, prefix = ids.js_parts(item["name"], item["owner"])
            prefix = prefix.replace("plugins/", f"{top}/", 1)
    except ConfigError as exc:
        raise _reject(f"{where}: {exc}") from exc
    return name, owner, name, prefix


def _package_header(item: dict[str, Any], where: str, kind: str) -> tuple[str, str, str, str]:
    name, folder = item["name"], item["folder"]
    top = FOLDER_OF_KIND[kind]
    if not isinstance(name, str):
        raise _reject(f"{where}: name must be lower-case letters, digits and hyphens.")
    if not isinstance(folder, str):
        raise _reject(f"{where}: folder must look like {top}/<name>.")
    try:
        owner, slug, folder = ids.python_parts(
            name, item.get("owner"), item.get("slug"), kind, folder, top
        )
    except ConfigError as exc:
        raise _reject(f"{where}: {exc}") from exc
    pattern = NAMESPACED_FOLDER_PATTERN if "owner" in item else FOLDER_PATTERN
    if not re.fullmatch(pattern, folder) or not folder.startswith(f"{top}/"):
        raise _reject(
            f"plugin {name}: folder must look like {top}/<name> for a {kind} package; "
            f"found {folder!r}."
        )
    return name, owner, slug, folder


def _entry_header(raw: Any, index: int) -> _Header:
    where = f"plugins[{index}]"
    if not isinstance(raw, dict):
        raise _reject(f"{where} must be a JSON object.")
    kind = raw.get("kind", "js")
    if kind in RESERVED_KINDS:
        raise _reject(f"{where}: kind {kind} is reserved and not built yet.")
    if kind not in V1_KINDS:
        raise _reject(f"{where}: kind must be one of {', '.join(V1_KINDS)}; found {kind!r}.")
    if kind in COPY_KINDS:
        required = _COPY_REQUIRED | ({"kind"} if kind != "js" else set())
        item = _object(raw, where, _COPY_KEYS, frozenset(required))
        name, owner, slug, prefix = _copy_header(item, where, kind)
        folder = None
    else:
        item = _object(raw, where, _PACKAGE_KEYS, _PACKAGE_REQUIRED)
        name, owner, slug, folder = _package_header(item, where, kind)
        prefix = folder
    header = _Header(
        item, name, kind, _title(f"plugin {name}", item["title"]), folder, owner, slug, prefix
    )
    if "id" in item:
        derived = f"{owner}/{name}" if kind in COPY_KINDS else f"{owner}.{slug}"
        if item["id"] != derived:
            raise _reject(f"plugin {name}: id must be {derived}; found {item['id']!r}.")
    if "tier" in item and item["tier"] != tier_of(owner):
        raise _reject(
            f"plugin {name}: tier must be {tier_of(owner)} for owner {owner}; "
            f"found {item['tier']!r}; the tier is derived from the owner."
        )
    return header


def _v2_package(where: str, kind: str, owner: str, name: str, package: Any) -> str:
    """The distribution name of a version 2 package line: its id ``<owner>.<name>``, or the name
    of a legacy package whose owner, folder name and kind the line repeats."""
    legacy = ids.legacy_package(package) if isinstance(package, str) else None
    if legacy is not None:
        if (owner, name, kind) != (legacy.owner, legacy.slug, legacy.plugin_kind):
            raise _reject(
                f"{where}: {package} is a legacy package: owner {legacy.owner}, name "
                f"{legacy.slug}, kind {legacy.plugin_kind}."
            )
        return legacy.name
    if package != f"{owner}.{name}":
        raise _reject(f"{where}: package must be the id {owner}.{name}; found {package!r}.")
    return f"{owner}.{name}"


def _v2_header(
    raw: Any,
    index: int,
    more: frozenset[str] = frozenset(),
    kinds: tuple[PluginKind, ...] = KINDS_OF_CATALOG_V3,
) -> _Header:
    """The header of a version 2 line: ``kind`` is one of ``kinds``, ``owner`` and ``name`` are
    required, and a line with ``package`` is a Python package. ``more`` are the keys a version 3
    line adds."""
    where = f"entries[{index}]"
    if not isinstance(raw, dict):
        raise _reject(f"{where} must be a JSON object.")
    kind = raw.get("kind")
    if kind in RESERVED_KINDS:
        raise _reject(f"{where}: kind {kind} is reserved and not built yet.")
    if kind not in kinds:
        raise _reject(f"{where}: kind must be one of {', '.join(kinds)}; found {kind!r}.")
    item = _object(raw, where, _V2_KEYS | more, _V2_REQUIRED)
    owner, name = item["owner"], item["name"]
    try:
        ids.check_owner(owner, maintainer=True)
        ids.check_slug(name) if "package" in item else ids.check_js_name(name)
    except ConfigError as exc:
        raise _reject(f"{where}: {exc}") from exc
    if "package" in item:
        if kind not in PACKAGE_PLUGIN_KINDS:
            raise _reject(f"{where}: package is a field of a {_one_of(PACKAGE_PLUGIN_KINDS)} line.")
        dist = _v2_package(where, kind, owner, name, item["package"])
        catalog_kind: CatalogKind = "source" if kind == "dataset" else kind
    else:
        if kind in PACKAGE_PLUGIN_KINDS and kind != "dataset":  # a dataset may be a recipe
            raise _reject(f"{where}: a {kind} entry is a Python package; the line needs package.")
        dist = name
        catalog_kind = "js" if kind == "page" else kind
    prefix = f"{kind}/{owner}/{name}"
    title = _title(f"plugin {dist}", item["title"])
    header = _Header(
        item, dist, catalog_kind, title, prefix if "package" in item else None, owner, name, prefix
    )
    derived = f"{owner}.{name}" if "package" in item else f"{owner}/{name}"
    if "id" in item and item["id"] != derived:
        raise _reject(f"plugin {dist}: id must be {derived}; found {item['id']!r}.")
    if "tier" in item and item["tier"] != tier_of(owner):
        raise _reject(
            f"plugin {dist}: tier must be {tier_of(owner)} for owner {owner}; "
            f"found {item['tier']!r}; the tier is derived from the owner."
        )
    return header


def _one_of(words: tuple[str, ...]) -> str:
    """``a, b or c``."""
    return f"{', '.join(words[:-1])} or {words[-1]}"


def _v2_version(at: str, header: _Header, raw: Any) -> CatalogVersion:
    """A version 2 version: a ``folder`` ``<kind>/<owner>/<name>/<version>``, with the ``commit``
    pip builds it at for a package; a built-in profile has ``built_in`` instead of a folder."""
    package = header.folder is not None
    keys = {"version", "folder", "yanked"} | ({"commit"} if package else set())
    keys |= {"built_in"} if header.kind == "profile" else set()
    required = {"version", "commit", "folder"} if package else {"version"}
    item = _object(raw, at, frozenset(keys), frozenset(required))
    number = _version(at, item["version"], "version")
    yanked = _flag(at, item.get("yanked", False))
    if "built_in" in item:
        return CatalogVersion(number, None, None, yanked, _built_in(at, header, item))
    if "folder" not in item:
        raise _reject(f"{at}: a version has a folder (a profile: or a built_in locator).")
    folder = item["folder"]
    if folder != f"{header.prefix}/{number}":
        raise _reject(f"{at}: folder must be {header.prefix}/{number}; found {folder!r}.")
    commit = item.get("commit")
    if package and (not isinstance(commit, str) or not _COMMIT.fullmatch(commit)):
        raise _reject(f"{at}: commit must be 40 lower-case hex characters; found {commit!r}.")
    return CatalogVersion(number, folder, commit, yanked)


def _built_in(at: str, header: _Header, item: dict[str, Any]) -> str:
    """The market id of a built-in profile version: official only, and no folder."""
    value = item["built_in"]
    if "folder" in item:
        raise _reject(f"{at}: a built-in profile version has a built_in locator and no folder.")
    if header.owner != ids.MAINTAINER_OWNER:
        raise _reject(f"{at}: only an official (equitysi) profile may be built in.")
    if not isinstance(value, str) or not BUILT_IN_ID.fullmatch(value):
        raise _reject(f"{at}: built_in must be a market id of [a-z0-9_]; found {value!r}.")
    return value


def _copy_version(at: str, header: _Header, raw: Any) -> CatalogVersion:
    keys = _VERSION_KEYS[header.kind]
    required = (
        frozenset({"version"}) if header.kind == "profile" else frozenset({"version", "folder"})
    )
    item = _object(raw, at, keys, required)
    number = _version(at, item["version"], "version")
    yanked = item.get("yanked", False)
    if "built_in" in item:
        locator = _built_in(at, header, item)
        return CatalogVersion(number, None, None, _flag(at, yanked), locator)
    if "folder" not in item:
        raise _reject(f"{at}: a profile version has a folder or a built_in locator.")
    folder = item["folder"]
    if folder != f"{header.prefix}/{number}":
        raise _reject(f"{at}: folder must be {header.prefix}/{number}; found {folder!r}.")
    return CatalogVersion(number, folder, None, _flag(at, yanked))


def _package_version(at: str, _header: _Header, raw: Any) -> CatalogVersion:
    if isinstance(raw, dict) and "folder" in raw:
        raise _reject(
            f"{at}: a package version has a commit, not a folder; "
            "the package's folder is a field of the plugin."
        )
    item = _object(raw, at, _PACKAGE_VERSION_KEYS, frozenset({"version", "commit"}))
    number = _version(at, item["version"], "version")
    commit = item["commit"]
    if not isinstance(commit, str) or not _COMMIT.fullmatch(commit):
        raise _reject(f"{at}: commit must be 40 lower-case hex characters; found {commit!r}.")
    return CatalogVersion(number, None, commit, _flag(at, item.get("yanked", False)))


def _flag(at: str, yanked: Any) -> bool:
    if not isinstance(yanked, bool):
        raise _reject(f"{at}: yanked must be true or false.")
    return yanked


def _versions(
    header: _Header,
    read: Callable[[str, _Header, Any], CatalogVersion],
    repeated: Callable[[_Header, list[CatalogVersion]], bool],
) -> list[CatalogVersion]:
    """The versions of a line, each by ``read``; ``repeated`` says whether two of them name one
    commit where they may not."""
    where, listed = f"plugin {header.name}", header.item["versions"]
    if not isinstance(listed, list) or not 0 < len(listed) <= _MAX_VERSIONS:
        raise _reject(f"{where}: versions must be a list of 1 to {_MAX_VERSIONS} entries.")
    out = [read(f"{where}, versions[{n}]", header, raw) for n, raw in enumerate(listed)]
    numbers = [v.version for v in out]
    if len(set(numbers)) != len(numbers):
        raise _reject(f"{where}: versions repeats a version.")
    if repeated(header, out):
        raise _reject(f"{where}: two versions name the same commit.")
    built = [v for v in out if v.built_in]
    if built and len(out) != 1:
        raise _reject(f"{where}: a built-in profile has exactly one version, with no folder.")
    return out


def _check_latest(name: str, latest: str, versions: list[CatalogVersion]) -> None:
    where = f"plugin {name}"
    current = next((v for v in versions if v.version == latest), None)
    if current is None:
        raise _reject(f"{where}: latest {latest} is not one of its versions.")
    pool, rule = versions, "every version is yanked, and the highest version is"
    if not all(v.yanked for v in versions):
        if current.yanked:
            raise _reject(f"{where}: latest {latest} is yanked; a yanked version is never latest.")
        pool = [v for v in versions if not v.yanked and not _is_prerelease(v.version)]
        rule = "the highest release that is not yanked is"
    if not pool:
        raise _reject(f"{where}: no version is a release that is not yanked, so no latest.")
    highest = max(pool, key=lambda v: version_key(v.version))
    if highest.version != latest:
        raise _reject(
            f"{where}: latest is {latest}, but {rule} {highest.version}; "
            "latest is computed, not chosen."
        )


def _check_folders(
    name: str, versions: list[CatalogVersion], manifest_of: Callable[[str], str | None]
) -> dict[str, str]:
    where = f"plugin {name}"
    runtimes: dict[str, str] = {}
    for released in versions:
        folder = released.folder or ""
        text = manifest_of(folder)
        if text is None:
            raise _reject(f"{where}: the folder {folder} does not exist.")
        try:
            manifest = parse_js_manifest(text)
        except ConfigError as exc:
            raise _reject(f"{where}: {folder}/vth-plugin.json is not valid ({exc}).") from exc
        if manifest.name != name or manifest.version != released.version:
            raise _reject(
                f"{where}: {folder}/vth-plugin.json names {manifest.name} "
                f"{manifest.version}, not {name} {released.version}."
            )
        runtimes[released.version] = manifest.runtime
    return runtimes


def _repeats_commit(header: _Header, versions: list[CatalogVersion]) -> bool:
    """Two versions of a package never name one commit; plain files have none."""
    if header.kind in COPY_KINDS:
        return False
    return len({v.commit for v in versions}) != len(versions)


def _runtime(header: _Header) -> str:
    """The ``runtime`` a page line states, which the generator copies from the manifest."""
    runtime = header.item.get("runtime", "iframe")
    if header.kind != "js" and "runtime" in header.item:
        raise _reject(f"plugin {header.name}: runtime is a field of a page line only.")
    if runtime not in JS_RUNTIMES:
        raise _reject(
            f'plugin {header.name}: runtime must be "iframe" or "worker"; found {runtime!r}.'
        )
    return str(runtime)


def _same_runtime(name: str, latest: str, runtime: str, found: str) -> None:
    if runtime != found:
        raise _reject(
            f"plugin {name}: runtime is {runtime}, but the manifest of {latest} says {found}."
        )


def _entry(
    header: _Header,
    latest: str,
    versions: list[CatalogVersion],
    runtime: str,
    *,
    images_optional: bool,
    repository: str | None = None,
    former_names: tuple[str, ...] = (),
) -> CatalogEntry:
    """The entry of a line whose versions are checked: ``latest`` and the entry fields last."""
    name = header.name
    _check_latest(name, latest, versions)
    listing = parse_listing(
        header.item,
        lambda m: _reject(f"plugin {name}: {m}"),
        header.prefix,
        js=header.kind == "js",
        images_optional=images_optional,
    )
    ordered = tuple(sorted(versions, key=lambda v: version_key(v.version)))
    return CatalogEntry(
        name,
        header.title,
        header.kind,
        header.folder,
        latest,
        ordered,
        header.owner,
        header.slug,
        listing,
        runtime,
        repository,
        former_names,
    )


def read_entry(
    raw: Any, index: int, manifest_of: Callable[[str], str | None] | None, *, v2: bool = False
) -> CatalogEntry:
    header = _v2_header(raw, index) if v2 else _entry_header(raw, index)
    name = header.name
    latest = _version(f"plugin {name}", header.item["latest"], "latest")
    v1_version = _copy_version if header.kind in COPY_KINDS else _package_version
    versions = _versions(header, _v2_version if v2 else v1_version, _repeats_commit)
    runtime = _runtime(header)
    if header.kind == "js":
        if manifest_of is None:
            raise TypeError("a catalog with a JS plugin needs manifest_of to check its folders.")
        found = _check_folders(name, versions, manifest_of).get(latest, runtime)
        _same_runtime(name, latest, runtime, found)
    return _entry(header, latest, versions, runtime, images_optional=v2)
