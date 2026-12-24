"""Where a release keeps its files (Spec 41 section 15.7).

A version of a plugin is a release: one commit. The code of a page, a market profile and a dataset
recipe is in ``src/`` with its manifest, and a package has its ``pyproject.toml`` beside ``src/``.
A release made before that rule keeps its files in a folder named after its version. This module
is the one place that knows both layouts, the version a manifest states and the name of a release
tag. It is pure: text in, no disk and no network. It imports neither ``entry`` nor
``profile_file``, which read the files it names.
"""

from __future__ import annotations

import json
import re
import tomllib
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
    "payload_folder",
    "release_tag",
    "shape_of",
    "stated_version",
]

#: The folder of a release that holds its code.
SRC: Final = "src"
#: A version of a release: ``major.minor.patch`` with an optional ``-pre``, as the catalog lists it.
VERSION: Final = re.compile(r"\d{1,9}\.\d{1,9}\.\d{1,9}(?:-[0-9A-Za-z.-]{1,32})?", re.ASCII)

#: How the files of an entry are laid out: a page, a market profile and a dataset recipe are plain
#: files the core copies or reads; a package (connector, data source, execution algorithm) is
#: built by pip.
Shape = Literal["page", "profile", "recipe", "package"]

#: The manifest of each shape, from the folder of the entry (or the root of its own repository).
MANIFEST_OF: Final[dict[Shape, str]] = {
    "page": f"{SRC}/vth-plugin.json",
    "profile": f"{SRC}/profile.yaml",
    "recipe": f"{SRC}/dataset.json",
    "package": "pyproject.toml",
}
_COPY_SHAPE: Final[dict[str, Shape]] = {"js": "page", "profile": "profile", "dataset": "recipe"}


def shape_of(kind: str) -> Shape:
    """The shape of a catalog kind (``CatalogEntry.kind``: ``js`` is a page, ``dataset`` a recipe,
    ``source``, ``execution`` and ``connector`` are packages); ``ConfigError`` for another text."""
    if kind not in CATALOG_KINDS:
        raise ConfigError(f"kind must be one of {', '.join(CATALOG_KINDS)}; found {kind!r}.")
    return _COPY_SHAPE[kind] if kind in COPY_KINDS else "package"


def payload_folder(prefix: str, shape: Shape, version_folder: str | None) -> str:
    """The folder an install reads: ``version_folder`` when the release has one, else
    ``<prefix>/src`` for a page, a profile or a recipe and ``<prefix>`` for a package. ``prefix``
    is the folder of the entry; it is empty for a plugin at the root of its own repository."""
    if version_folder is not None:
        return version_folder
    if shape == "package":
        return prefix
    return f"{prefix}/{SRC}" if prefix else SRC


def in_src(folder: str) -> bool:
    """Whether ``folder``, a ``payload_folder`` of a page, a profile or a recipe, is the ``src/``
    of its release; else it is a version folder (no version is called ``src``)."""
    return folder.rpartition("/")[2] == SRC


def manifest_path(shape: Shape, folder: str) -> str:
    """The manifest in ``folder``, the ``payload_folder`` of a release of ``shape``."""
    name = MANIFEST_OF[shape].rpartition("/")[2]
    return f"{folder}/{name}" if folder else name


def _document(shape: Shape, text: str) -> Any:
    if shape == "package":
        return tomllib.loads(text).get("project")
    return yaml.safe_load(text) if shape == "profile" else json.loads(text)


def stated_version(shape: Shape, text: str) -> str | None:
    """The version the manifest ``text`` states: ``version`` of a ``vth-plugin.json``, a
    ``profile.yaml`` or a ``dataset.json``, ``[project].version`` of a ``pyproject.toml``.
    ``None`` when it states none, states something that is no text, or cannot be read."""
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
