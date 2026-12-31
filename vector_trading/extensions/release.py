"""Where a release keeps its files (Spec 41 section 15.7).

A version of a plugin is a release: one commit. The code of a page, a market profile, an execution
profile and a dataset recipe is in ``src/`` with its manifest, and a package has its
``pyproject.toml`` beside ``src/``. A release made before that rule keeps its files in a folder
named after its version. This module is the one place that knows both layouts, the version a
manifest states, the name of a release tag and the payload of a release: what an install writes,
which never changes once a version is released. It is pure: text in, no disk and no network. It
imports neither ``entry`` nor ``profile_file``, which read the files it names."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from typing import Any, Final, Literal

from vector_trading.errors import ConfigError
from vector_trading.extensions.kinds import CATALOG_KINDS, COPY_KINDS
from vector_trading.lazy import yaml

__all__ = [
    "MANIFEST_OF",
    "SRC",
    "VERSION",
    "Shape",
    "in_src",
    "manifest_path",
    "other_version",
    "payload",
    "payload_digest",
    "payload_folder",
    "release_tag",
    "shape_of",
    "stated_version",
]

#: The folder of a release that holds its code.
SRC: Final = "src"
#: A version of a release: ``major.minor.patch`` with an optional ``-pre``, as the catalog lists it.
VERSION: Final = re.compile(r"\d{1,9}\.\d{1,9}\.\d{1,9}(?:-[0-9A-Za-z.-]{1,32})?", re.ASCII)

#: How the files of an entry are laid out: a page, a market profile, an execution profile and a
#: dataset recipe are plain files the core copies or reads; a package (connector, data source,
#: execution algorithm) is built by pip.
Shape = Literal["page", "profile", "recipe", "execution-profile", "package"]

#: The manifest of each shape, from the folder of the entry (or the root of its own repository).
MANIFEST_OF: Final[dict[Shape, str]] = {
    "page": f"{SRC}/vth-plugin.json",
    "profile": f"{SRC}/profile.yaml",
    "recipe": f"{SRC}/dataset.json",
    "execution-profile": f"{SRC}/execution-profile.yaml",
    "package": "pyproject.toml",
}
#: The tables of a ``pyproject.toml`` that decide what pip builds.
_BUILD_TABLES: Final = (("build-system",), ("project",), ("tool", "vth"), ("tool", "setuptools"))
#: The keys of a ``dataset.json`` that decide what a recipe downloads.
_RECIPE_KEYS: Final = ("requests", "hosts", "sends")
#: The most values a canonical document may hold: a YAML alias can name one list a million times.
_VALUES_MAX: Final = 200_000
_COPY_SHAPE: Final[dict[str, Shape]] = {
    "js": "page",
    "profile": "profile",
    "dataset": "recipe",
    "execution-profile": "execution-profile",
}
_YAML: Final[frozenset[Shape]] = frozenset({"profile", "execution-profile"})


def shape_of(kind: str) -> Shape:
    """The shape of a catalog kind (``CatalogEntry.kind``: ``js`` is a page, ``dataset`` a recipe,
    ``source``, ``execution`` and ``connector`` are packages); ``ConfigError`` for another text."""
    if kind not in CATALOG_KINDS:
        raise ConfigError(f"kind must be one of {', '.join(CATALOG_KINDS)}; found {kind!r}.")
    return _COPY_SHAPE[kind] if kind in COPY_KINDS else "package"


def payload_folder(prefix: str, shape: Shape, version_folder: str | None) -> str:
    """The folder an install reads: ``version_folder`` when the release has one, else
    ``<prefix>/src`` for a page, a profile of either kind or a recipe and ``<prefix>`` for a
    package. ``prefix`` is the folder of the entry; it is empty for a plugin at the root of its own
    repository."""
    if version_folder is not None:
        return version_folder
    if shape == "package":
        return prefix
    return f"{prefix}/{SRC}" if prefix else SRC


def in_src(folder: str) -> bool:
    """Whether ``folder``, a ``payload_folder`` of a kind of plain files, is the ``src/``
    of its release; else it is a version folder (no version is called ``src``)."""
    return folder.rpartition("/")[2] == SRC


def manifest_path(shape: Shape, folder: str) -> str:
    """The manifest in ``folder``, the ``payload_folder`` of a release of ``shape``."""
    name = MANIFEST_OF[shape].rpartition("/")[2]
    return f"{folder}/{name}" if folder else name


def _document(shape: Shape, text: str) -> Any:
    if shape == "package":
        import tomllib  # a command that only names a tier reads no TOML

        return tomllib.loads(text).get("project")
    return yaml.safe_load(text) if shape in _YAML else json.loads(text)


def stated_version(shape: Shape, text: str) -> str | None:
    """The version the manifest ``text`` states: ``version`` of a ``vth-plugin.json``, a
    ``profile.yaml``, an ``execution-profile.yaml`` or a ``dataset.json``, ``[project].version`` of
    a ``pyproject.toml``. ``None`` when it states none, states something that is no text, or cannot
    be read."""
    try:
        document = _document(shape, text)
    except (ValueError, RecursionError, yaml.YAMLError):  # a JSON or TOML error is a ValueError
        return None
    found = document.get("version") if isinstance(document, dict) else None
    return found if isinstance(found, str) else None


def other_version(item: str, version: str, commit: str, stated: str | None) -> ConfigError:
    """The refusal of a release whose manifest at ``commit`` does not state ``version``."""
    text = "no version" if stated is None else stated[:64]
    shown = "".join(c if c.isprintable() else " " for c in text)
    return ConfigError(
        f"{item} {version}: the release at {commit} states {shown}; nothing was changed"
    )


def release_tag(version: str, folder: str = "") -> str:
    """The tag of a release: ``v<version>`` in a plugin's own repository, with ``<folder>/`` in
    front in a repository of many plugins (``page/equitysi/demo/v1.0.1``)."""
    return f"{folder}/v{version}" if folder else f"v{version}"


def _built_file(path: str) -> bool:
    """A file Python or setuptools writes beside the source: no part of a release."""
    folders = path.split("/")[:-1]
    return any(name == "__pycache__" or name.endswith(".egg-info") for name in folders)


def _canonical(name: str, document: Any) -> bytes:
    """``document`` as JSON with sorted keys and no space: equal for equal settings, however the
    file writes them. A value JSON does not have (a date, a key that is a number) is written with
    its type."""
    left = _VALUES_MAX

    def plain(value: Any) -> Any:
        nonlocal left
        left -= 1
        if left < 0:
            raise ConfigError(f"{name} holds more than {_VALUES_MAX} values.")
        if isinstance(value, dict):
            return {
                k if isinstance(k, str) else f"{type(k).__name__} {k}": plain(v)
                for k, v in value.items()
            }
        if isinstance(value, list | tuple):
            return [plain(v) for v in value]
        if value is None or isinstance(value, str | int | float):
            return value
        return f"{type(value).__name__} {value}"

    try:
        return json.dumps(plain(document), sort_keys=True, separators=(",", ":")).encode()
    except RecursionError as exc:
        raise ConfigError(f"{name} is nested too deeply.") from exc


def _settings(shape: Shape, text: str) -> Any:
    """What of a manifest an install uses: the setup object of a profile, the requests of a
    recipe, the build tables of a package."""
    if shape == "package":
        import tomllib

        document = tomllib.loads(text)
        out: dict[str, Any] = {}
        for keys in _BUILD_TABLES:
            table: Any = document
            for key in keys:
                table = table.get(key) if isinstance(table, dict) else None
            if table is not None:
                out[".".join(keys)] = table
        return out
    document = yaml.safe_load(text) if shape == "profile" else json.loads(text)
    if not isinstance(document, dict):
        raise ValueError("it is not a mapping")
    if shape == "profile":  # a profile.yaml with no schema is the setup object alone
        return document.get("profile") if "schema" in document else document
    return {key: document.get(key) for key in _RECIPE_KEYS}


def payload(shape: Shape, files: Mapping[str, bytes]) -> dict[str, bytes]:
    """What an install of the release writes, by its path in the ``src/`` layout.

    ``files`` are the files of the entry's folder, relative to it, or those of the version folder of
    a release that has one, relative to that. The two give the same payload when they hold the same
    code, so moving a version to ``src/`` changes nothing. A page is every file of ``src/`` (of a
    version folder: all but its ``tests/``); a package every file of ``src/`` and the build tables
    of ``pyproject.toml``; a market profile its setup object; an execution profile its file byte for
    byte, as it is stored; a recipe its requests, hosts and sentence.
    ``__pycache__`` and ``*.egg-info`` are left out. ``ConfigError`` when the manifest is missing or
    cannot be read."""
    manifest = MANIFEST_OF[shape]
    kept = {name: data for name, data in files.items() if not _built_file(name)}
    if manifest not in kept and shape != "package":  # a version folder
        kept = {f"{SRC}/{n}": d for n, d in kept.items() if not n.startswith("tests/")}
    if manifest not in kept:
        raise ConfigError(f"{manifest} is missing.")
    code = {name: data for name, data in kept.items() if name.startswith(f"{SRC}/")}
    if shape in ("page", "execution-profile"):
        return code
    try:
        settings = _settings(shape, kept[manifest].decode("utf-8"))
    except (ValueError, RecursionError, yaml.YAMLError) as exc:
        raise ConfigError(f"{manifest} cannot be read ({type(exc).__name__}).") from exc
    canonical = {manifest: _canonical(manifest, settings)}
    return {**code, **canonical} if shape == "package" else canonical


def payload_digest(files: Mapping[str, bytes]) -> str:
    """The SHA-256 of a ``payload``, over its sorted names and contents, each with its length."""
    total = hashlib.sha256()
    for name in sorted(files):
        for part in (name.encode("utf-8", "surrogateescape"), files[name]):
            total.update(len(part).to_bytes(8, "big") + part)
    return total.hexdigest()
