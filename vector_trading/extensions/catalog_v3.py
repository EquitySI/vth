"""The lines of a version 3 catalog (``vth.plugin.catalog.v3``, Spec 41 section 15.7).

A version of a plugin is a release: one commit, for all kinds. A line is a version 2 line with
two more optional keys, ``repository`` and ``former_names``, and another version object: ``commit``
is required, and ``folder`` is there only for a release made from a version folder. Without it the
code is in ``src/`` (``release.py``). ``CatalogVersion.folder`` is the folder an install reads at
``CatalogVersion.commit``. The module is pure: the manifests of the releases come from a function
the caller gives, or are not read.
"""

from __future__ import annotations

import tomllib
from collections import Counter
from collections.abc import Callable, Sequence
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.extensions import ids
from vector_trading.extensions.catalog import (
    CatalogEntry,
    CatalogVersion,
    _object,
    _reject,
    _version,
)
from vector_trading.extensions.catalog_lines import (
    _COMMIT,
    _built_in,
    _entry,
    _flag,
    _Header,
    _runtime,
    _same_runtime,
    _v2_header,
    _versions,
)
from vector_trading.extensions.contracts import KINDS_OF_CATALOG_V3, PluginKind, parse_dataset
from vector_trading.extensions.execution_profile_file import parse_execution_profile_file
from vector_trading.extensions.manifest import parse_js_manifest
from vector_trading.extensions.profile_file import parse_profile_file
from vector_trading.extensions.release import (
    in_src,
    manifest_path,
    payload_folder,
    shape_of,
    stated_version,
)

__all__ = ["ManifestAt", "check_names", "read_entry_v3"]

#: ``(commit, path) -> text``: a file of the repository at a commit, or ``None`` when there is none.
ManifestAt = Callable[[str, str], str | None]

_MORE_KEYS = frozenset({"repository", "former_names"})
_KEYS = frozenset({"version", "commit", "folder", "yanked"})


def _release(at: str, header: _Header, raw: Any) -> CatalogVersion:
    """One version: ``commit``, and ``folder`` only for a release made from a version folder; a
    built-in profile has ``built_in`` and neither."""
    keys = _KEYS | ({"built_in"} if header.kind == "profile" else set())
    item = _object(raw, at, frozenset(keys), frozenset({"version"}))
    number = _version(at, item["version"], "version")
    yanked = _flag(at, item.get("yanked", False))
    if "built_in" in item:
        if "commit" in item:
            raise _reject(f"{at}: a built-in profile version has a built_in locator and no commit.")
        return CatalogVersion(number, None, None, yanked, _built_in(at, header, item))
    commit = item.get("commit")
    if not isinstance(commit, str) or not _COMMIT.fullmatch(commit):
        raise _reject(f"{at}: commit must be 40 lower-case hex characters; found {commit!r}.")
    named = f"{header.prefix}/{number}"
    if "folder" in item and item["folder"] != named:
        raise _reject(
            f"{at}: folder must be {named}, or be left out when the code is in src/; "
            f"found {item['folder']!r}."
        )
    folder = payload_folder(header.prefix, shape_of(header.kind), item.get("folder"))
    return CatalogVersion(number, folder, commit, yanked)


def _repeats_commit(header: _Header, versions: list[CatalogVersion]) -> bool:
    """Two versions name one commit and not both of them name a version folder."""
    count = Counter(v.commit for v in versions if v.commit is not None)
    return any(
        count[v.commit] > 1 and v.folder != f"{header.prefix}/{v.version}"
        for v in versions
        if v.commit is not None
    )


def _package_name(text: str) -> str | None:
    """``[project].name`` of a ``pyproject.toml``, or ``None``."""
    try:
        project = tomllib.loads(text).get("project")
    except (tomllib.TOMLDecodeError, RecursionError):
        return None
    name = project.get("name") if isinstance(project, dict) else None
    return name if isinstance(name, str) else None


def _same_package(found: str | None, name: str) -> bool:
    """A legacy package is named as pip compares names; any other states its id exactly."""
    if found is None or ids.legacy_package(name) is None:
        return found == name
    return ids.pip_key(found) == ids.pip_key(name)


def _states(header: _Header, folder: str, text: str) -> tuple[str, str | None, str]:
    """``(name, version, runtime)`` of a manifest: the name of a page, a package or an execution
    profile, else the line's; ``None`` for the version of a profile or a recipe in a version folder,
    which states none."""
    shape = shape_of(header.kind)
    if shape == "page":
        manifest = parse_js_manifest(text)
        return manifest.name, manifest.version, manifest.runtime
    if shape == "package":
        found = _package_name(text)
        name = header.name if _same_package(found, header.name) else str(found)
        return name, stated_version(shape, text) or "no version", ""
    if shape == "execution-profile":
        profile = parse_execution_profile_file(text)
        return profile.id, profile.version, ""
    src = in_src(folder)
    parsed = (
        parse_profile_file(text, src=src) if shape == "profile" else parse_dataset(text, src=src)
    )
    return header.name, parsed.version, ""


def _check_manifests(
    header: _Header, versions: list[CatalogVersion], manifest_at: ManifestAt
) -> dict[str, str]:
    """Every version that has a commit holds the manifest of its name and version there; the
    runtime of each version of a page."""
    where = f"plugin {header.name}"
    runtimes: dict[str, str] = {}
    for released in versions:
        if released.commit is None or released.folder is None:
            continue
        path = manifest_path(shape_of(header.kind), released.folder)
        text = manifest_at(released.commit, path)
        if text is None:
            raise _reject(f"{where}: {path} does not exist at {released.commit}.")
        try:
            name, version, runtime = _states(header, released.folder, text)
        except ConfigError as exc:
            raise _reject(f"{where}: {path} at {released.commit} is not valid ({exc}).") from exc
        if name != header.name or version not in (None, released.version):
            raise _reject(
                f"{where}: {path} at {released.commit} names {name[:100]} "
                f"{(version or released.version)[:64]}, not {header.name} {released.version}."
            )
        runtimes[released.version] = runtime
    return runtimes


def read_entry_v3(
    raw: Any,
    index: int,
    manifest_at: ManifestAt | None,
    kinds: tuple[PluginKind, ...] = KINDS_OF_CATALOG_V3,
) -> CatalogEntry:
    """One line of ``entries`` of a version 3 catalog, or the rule it breaks. Without
    ``manifest_at`` no manifest is read and a page's ``runtime`` is the one the line states.
    ``kinds`` are those the catalog may name: version 4 has more (``catalog_v4.py``)."""
    header = _v2_header(raw, index, _MORE_KEYS, kinds)
    name, item = header.name, header.item
    latest = _version(f"plugin {name}", item["latest"], "latest")
    versions = _versions(header, _release, _repeats_commit)
    runtime = _runtime(header)
    try:
        repository = (
            ids.check_repository(item["repository"], header.owner, header.slug)
            if "repository" in item
            else None
        )
        former = (
            ids.check_former_names(item["former_names"], package="package" in item)
            if "former_names" in item
            else ()
        )
    except ConfigError as exc:
        raise _reject(f"plugin {name}: {exc}") from exc
    if manifest_at is not None:
        found = _check_manifests(header, versions, manifest_at)
        if header.kind == "js":
            _same_runtime(name, latest, runtime, found.get(latest, runtime))
    return _entry(
        header, latest, versions, runtime,
        images_optional=True, repository=repository, former_names=former,
    )  # fmt: skip


def check_names(entries: Sequence[CatalogEntry]) -> None:
    """Within one owner, over all kinds, no name and no former name appears twice."""
    seen: set[tuple[str, str]] = set()
    for entry in entries:
        for name in (entry.slug, *entry.former_names):
            if (entry.owner, name) in seen:
                raise _reject(f"{entry.owner} has the name or former name {name} twice.")
            seen.add((entry.owner, name))
