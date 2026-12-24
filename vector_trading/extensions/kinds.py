"""The plugin kinds and the names a kind goes by (Spec 41 section 1.1).

The core knows exactly five plugin kinds (``PLUGIN_KINDS``). This module holds them, the former
names read as them, the entry-point group and folder of each package kind, the kinds of a version
1 catalog line and the compiled code no plugin may hold. It is pure: no disk, no network, and it
imports nothing of the core but ``errors``. ``contracts`` re-exports every name.
"""

from __future__ import annotations

from typing import Final, Literal

from vector_trading.errors import ConfigError

__all__ = [
    "CATALOG_KINDS",
    "CATALOG_KIND_FOLDER",
    "CATALOG_KIND_LABELS",
    "CATALOG_PATH",
    "COMPILED_SUFFIXES",
    "CONNECTOR_GROUP",
    "COPY_KINDS",
    "EXECUTION_GROUP",
    "FOLDER_OF_KIND",
    "FOLDER_PATTERN",
    "FORMER_KINDS",
    "GROUP_OF_KIND",
    "KINDS",
    "KIND_FOLDER_PATTERN",
    "KIND_OF_GROUP",
    "NAMESPACED_FOLDER_PATTERN",
    "PACKAGE_PLUGIN_KINDS",
    "PLUGIN_KINDS",
    "PLUGIN_KIND_LABELS",
    "RESERVED_KINDS",
    "SOURCE_GROUP",
    "TIERS",
    "V1_KIND_OF",
    "CatalogKind",
    "Kind",
    "PluginKind",
    "plugin_kind",
]

#: The five plugin kinds of the core (Spec 41 section 1), the one kind list: a market profile, a
#: connector to a broker, a dataset (a Python data source or a recipe the core downloads), an
#: execution algorithm and a page (HTML and JS, and Python only when it needs a server).
PluginKind = Literal["profile", "connector", "dataset", "execution", "page"]
PLUGIN_KINDS: Final[tuple[PluginKind, ...]] = (
    "profile",
    "connector",
    "dataset",
    "execution",
    "page",
)
#: The kinds whose entry may be a Python package (``pyproject.toml`` with ``[tool.vth]``). A package
#: is Python only: no compiled code (the checker's ``PY-ONLY`` rule, the installer's build rule).
PACKAGE_PLUGIN_KINDS: Final[tuple[PluginKind, ...]] = ("connector", "dataset", "execution")
#: What the page writes on a kind chip.
PLUGIN_KIND_LABELS: Final[dict[PluginKind, str]] = {
    "profile": "Profile",
    "connector": "Connector",
    "dataset": "Dataset",
    "execution": "Execution",
    "page": "Page",
}
#: Every name a former document gave a kind, read as the kind: the catalog kind ``js`` and the
#: checker type ``plugin`` are pages; a ``source`` package, the checker type ``data`` and the folder
#: ``data/`` are datasets; the folder ``broker/`` and the list kind ``connectors`` are connectors.
#: Read only: the core writes the five names.
FORMER_KINDS: Final[dict[str, PluginKind]] = {
    "js": "page",
    "plugin": "page",
    "source": "dataset",
    "data": "dataset",
    "broker": "connector",
    "connectors": "connector",
}


def plugin_kind(name: str) -> PluginKind:
    """The kind ``name`` names: one of ``PLUGIN_KINDS``, or a former name of one
    (``FORMER_KINDS``); ``ConfigError`` for any other text."""
    if name in PLUGIN_KINDS:
        return name
    found = FORMER_KINDS.get(name)
    if found is None:
        raise ConfigError(
            f"kind must be one of {', '.join(PLUGIN_KINDS)}; found {str(name)[:40]!r}."
        )
    return found


#: The ``[tool.vth] kind`` a package wrote before the five kinds, kept so that a released package
#: still installs: ``source`` is read as ``dataset``. ``supported_revisions`` takes both spellings.
Kind = Literal["source", "execution", "connector"]
KINDS: Final[tuple[Kind, ...]] = ("source", "execution", "connector")

#: The entry-point group of each package kind (Spec 41 section 4). The groups keep their names, so
#: every installed package, source id, algorithm name and connector id stays valid. The last two
#: are the groups that ``connectors.registry.ENTRY_POINT_GROUP`` and
#: ``services.execution.plugins.ENTRY_POINT_GROUP`` name; a test keeps the three in step.
SOURCE_GROUP: Final = "vector_trading.sources"
EXECUTION_GROUP: Final = "vector_trading.execution"
CONNECTOR_GROUP: Final = "vector_trading.connectors"
#: The group of a package kind, by its kind and by the former ``[tool.vth]`` spelling ``source``.
GROUP_OF_KIND: Final[dict[str, str]] = {
    "dataset": SOURCE_GROUP,
    "execution": EXECUTION_GROUP,
    "connector": CONNECTOR_GROUP,
    "source": SOURCE_GROUP,
}
#: The kind of the packages of each entry-point group.
KIND_OF_GROUP: Final[dict[str, PluginKind]] = {
    SOURCE_GROUP: "dataset",
    EXECUTION_GROUP: "execution",
    CONNECTOR_GROUP: "connector",
}

#: The top folder of each package kind in a version 1 community repository, and the version 1
#: ``--folder`` rule of ``vth plugins install`` (Spec 37 section 4). A version 2 repository puts
#: every entry under its kind's own name (``KIND_FOLDER_PATTERN``).
FOLDER_OF_KIND: Final[dict[str, str]] = {
    "source": "data",
    "dataset": "data",
    "execution": "execution",
    "connector": "broker",
}
FOLDER_PATTERN: Final = r"^(data|execution|broker)/[a-z0-9][a-z0-9-]*$"
#: The folder of a namespaced package, ``execution/kimnt93.ppo`` (Spec 37 section 4, CCR-37-14), and
#: the installer's ``--folder`` rule; ``FOLDER_PATTERN`` stays the rule of a catalog line with no
#: owner.
NAMESPACED_FOLDER_PATTERN: Final = r"^(data|execution|broker)/[a-z0-9][a-z0-9.-]*$"
#: The folder of a package in a repository that names the five kinds: ``<kind>/<owner>/<name>``, or
#: ``<kind>/<owner>/<name>/<version>`` for a release made from a version folder (Spec 41 section
#: 15.7).
KIND_FOLDER_PATTERN: Final = (
    r"^(connector|dataset|execution)/[a-z0-9]+(?:-[a-z0-9]+)*/[a-z][a-z0-9]*(?:-[a-z0-9]+)*"
    r"(?:/\d{1,9}\.\d{1,9}\.\d{1,9}(?:-[0-9A-Za-z.-]{1,32})?)?$"
)

#: Where the catalog of the community repository is: ``index.json`` at the repository root
#: (Spec 41 section 15.1).
CATALOG_PATH: Final = "index.json"

#: The kind of a line of a version 1 catalog (Spec 41 section 15, CCR-41-7) and the ``kind`` the
#: change API and the Plugins page still read: a JS plugin (``js``), a Python package (``source``,
#: ``execution``, ``connector``), a market profile and a dataset recipe.
#: ``CatalogEntry.plugin_kind`` is the kind of the five; a version 2 line names only those.
CatalogKind = Literal["js", "source", "execution", "connector", "profile", "dataset"]
CATALOG_KINDS: Final[tuple[CatalogKind, ...]] = (
    "js",
    "source",
    "execution",
    "connector",
    "profile",
    "dataset",
)
#: The version 1 kinds whose versions are folders of plain files: a JS plugin, a profile (which may
#: instead be built in) and a dataset recipe; never code that pip builds.
COPY_KINDS: Final[tuple[CatalogKind, ...]] = ("js", "profile", "dataset")
#: Kinds the catalog reserves and refuses until a card builds them (Bot Dock templates, Spec 39).
RESERVED_KINDS: Final = ("bot-template",)
#: The top folder of each version 1 catalog kind: ``plugins/<owner>/<name>/<version>`` for a copy
#: kind and ``data|execution|broker/<owner>.<slug>`` for a package.
CATALOG_KIND_FOLDER: Final[dict[CatalogKind, str]] = {
    "js": "plugins",
    "profile": "profiles",
    "dataset": "datasets",
    "source": "data",
    "execution": "execution",
    "connector": "broker",
}
#: The kind of each version 1 catalog kind.
V1_KIND_OF: Final[dict[CatalogKind, PluginKind]] = {
    "js": "page",
    "source": "dataset",
    "execution": "execution",
    "connector": "connector",
    "profile": "profile",
    "dataset": "dataset",
}
#: What the page writes on a kind chip, by version 1 catalog kind.
CATALOG_KIND_LABELS: Final[dict[CatalogKind, str]] = {
    kind: PLUGIN_KIND_LABELS[plugin] for kind, plugin in V1_KIND_OF.items()
}
#: ``official`` exactly when the owner is ``equitysi``; derived, never a field an author sets.
TIERS: Final = ("official", "community")

#: Compiled code no plugin may hold (the checker's ``PY-ONLY`` rule): native libraries, objects,
#: archives of built code and the sources and build files of compiled languages. A plugin is Python,
#: or HTML and JS for a page.
COMPILED_SUFFIXES: Final = (
    ".so", ".pyd", ".dll", ".dylib", ".o", ".obj", ".a", ".lib", ".exe", ".whl", ".egg",
    ".wasm", ".node", ".jar", ".class",
    ".rs", ".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx", ".pyx", ".pxd", ".cu",
    ".go", ".zig", ".f90", ".cmake",
)  # fmt: skip
