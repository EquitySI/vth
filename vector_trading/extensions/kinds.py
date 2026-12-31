"""The plugin kinds and the names a kind goes by (Spec 41 section 1.1).

The core knows exactly seven plugin kinds (``PLUGIN_KINDS``). This module holds them, the former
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
    "HARNESS_CONTRACT_REVISION",
    "HARNESS_GROUP",
    "KINDS",
    "KINDS_OF_CATALOG_V3",
    "KIND_FOLDER_PATTERN",
    "KIND_OF_GROUP",
    "NAMESPACED_FOLDER_PATTERN",
    "PACKAGE_PLUGIN_KINDS",
    "PLUGIN_KINDS",
    "PLUGIN_KIND_LABELS",
    "RESERVED_KINDS",
    "SOURCE_GROUP",
    "TIERS",
    "V1_KINDS",
    "V1_KIND_OF",
    "CatalogKind",
    "Kind",
    "PluginKind",
    "plugin_kind",
]

#: The seven plugin kinds of the core (Spec 41 section 1), the one kind list: a market profile, a
#: connector to a broker, a dataset (a Python data source or a recipe the core downloads), an
#: execution algorithm, a page (HTML and JS, and Python only when it needs a server), a chat
#: harness (how the program of a coding agent is called, Spec 29 section 10) and an execution
#: profile (one file that says how an order is worked, Spec 44).
PluginKind = Literal[
    "profile", "connector", "dataset", "execution", "page", "harness", "execution-profile"
]
PLUGIN_KINDS: Final[tuple[PluginKind, ...]] = (
    "profile",
    "connector",
    "dataset",
    "execution",
    "page",
    "harness",
    "execution-profile",
)
#: The kinds of a version 2 or 3 catalog. A later kind stands in a version 4 catalog only, which an
#: older vth refuses by its name and not for one of its lines (Spec 41 section 15.7).
KINDS_OF_CATALOG_V3: Final[tuple[PluginKind, ...]] = PLUGIN_KINDS[:5]
#: The kinds whose entry may be a Python package (``pyproject.toml`` with ``[tool.vth]``). A package
#: is Python only: no compiled code (the checker's ``PY-ONLY`` rule, the installer's build rule).
PACKAGE_PLUGIN_KINDS: Final[tuple[PluginKind, ...]] = (
    "connector",
    "dataset",
    "execution",
    "harness",
)
#: What a person reads for a kind, on a chip of the page and in a sentence of the terminal.
PLUGIN_KIND_LABELS: Final[dict[PluginKind, str]] = {
    "profile": "Market profile",
    "connector": "Connector",
    "dataset": "Dataset",
    "execution": "Execution algorithm",
    "page": "Page",
    "harness": "Chat harness",
    "execution-profile": "Execution profile",
}
#: Every name a former document gave a kind, read as the kind: the catalog kind ``js`` and the
#: checker type ``plugin`` are pages; a ``source`` package, the checker type ``data`` and the folder
#: ``data/`` are datasets; the folder ``broker/`` and the list kind ``connectors`` are connectors.
#: Read only: the core writes the seven names.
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


#: The ``[tool.vth] kind`` a package wrote before it named a kind of today, kept so that a released
#: package still installs: ``source`` is read as ``dataset``. ``supported_revisions`` takes both
#: spellings.
Kind = Literal["source", "execution", "connector"]
KINDS: Final[tuple[Kind, ...]] = ("source", "execution", "connector")

#: The entry-point group of each package kind (Spec 41 section 4). The groups keep their names, so
#: every installed package, source id, algorithm name and connector id stays valid. The last three
#: are the groups that ``connectors.registry.ENTRY_POINT_GROUP``,
#: ``services.execution.plugins.ENTRY_POINT_GROUP`` and ``services.chat.harness_registry.GROUP``
#: name; a test keeps them in step.
SOURCE_GROUP: Final = "vector_trading.sources"
EXECUTION_GROUP: Final = "vector_trading.execution"
CONNECTOR_GROUP: Final = "vector_trading.connectors"
HARNESS_GROUP: Final = "vector_trading.harnesses"
#: The revision of the harness contract this core implements. It is written here once more than in
#: ``services.chat.harness_contract``, because nothing of this folder imports the chat: a connector
#: package is checked with this folder and has no part in the chat. A test keeps the two in step.
HARNESS_CONTRACT_REVISION: Final = 1
#: The group of a package kind, by its kind and by the former ``[tool.vth]`` spelling ``source``.
GROUP_OF_KIND: Final[dict[str, str]] = {
    "dataset": SOURCE_GROUP,
    "execution": EXECUTION_GROUP,
    "connector": CONNECTOR_GROUP,
    "harness": HARNESS_GROUP,
    "source": SOURCE_GROUP,
}
#: The kind of the packages of each entry-point group.
KIND_OF_GROUP: Final[dict[str, PluginKind]] = {
    SOURCE_GROUP: "dataset",
    EXECUTION_GROUP: "execution",
    CONNECTOR_GROUP: "connector",
    HARNESS_GROUP: "harness",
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
#: The folder of a package in a repository that names the kinds: ``<kind>/<owner>/<name>``, or
#: ``<kind>/<owner>/<name>/<version>`` for a release made from a version folder (Spec 41 section
#: 15.7).
KIND_FOLDER_PATTERN: Final = (
    r"^(connector|dataset|execution|harness)/[a-z0-9]+(?:-[a-z0-9]+)*/[a-z][a-z0-9]*(?:-[a-z0-9]+)*"
    r"(?:/\d{1,9}\.\d{1,9}\.\d{1,9}(?:-[0-9A-Za-z.-]{1,32})?)?$"
)

#: Where the catalog of the community repository is: ``index.json`` at the repository root
#: (Spec 41 section 15.1).
CATALOG_PATH: Final = "index.json"

#: The ``kind`` the change API and the Plugins page read: a JS plugin (``js``), a Python package
#: (``source``, ``execution``, ``connector``, ``harness``), a market profile, a dataset recipe and
#: an execution profile. ``CatalogEntry.plugin_kind`` is the kind of ``PLUGIN_KINDS``; a version 2
#: line names only those.
CatalogKind = Literal[
    "js",
    "source",
    "execution",
    "connector",
    "profile",
    "dataset",
    "harness",
    "execution-profile",
]
CATALOG_KINDS: Final[tuple[CatalogKind, ...]] = (
    "js",
    "source",
    "execution",
    "connector",
    "profile",
    "dataset",
    "harness",
    "execution-profile",
)
#: The kinds a line of a version 1 catalog may name (Spec 41 section 15, CCR-41-7).
V1_KINDS: Final[tuple[CatalogKind, ...]] = CATALOG_KINDS[:6]
#: The kinds whose versions are plain files: a JS plugin, a profile (which may instead be built in),
#: a dataset recipe and an execution profile; never code that pip builds.
COPY_KINDS: Final[tuple[CatalogKind, ...]] = ("js", "profile", "dataset", "execution-profile")
#: Names of kinds that are reserved until a card builds them: Bot Dock templates (Spec 39). A
#: catalog of version 1 to 3 that names one is refused.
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
    "harness": "harness",
    "execution-profile": "execution-profile",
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
