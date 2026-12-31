"""Which plugin serves an id, and the starter groups (Spec 37 section 16).

``plugin_starter.json`` is the one list of the core: for each plugin its catalog id, its kind, the
ids it serves, its starter group or none, and one sentence. A chat harness also names the
``programs`` it starts: the group ``chat`` offers the plugins whose program is on this computer
(``in_group``). The list names no host and no address: a person reads those from the plugin's own
manifest before the yes.

``sentence`` and ``refused`` give the one message of a missing connector, data source, market
profile, algorithm, execution profile or chat harness; what a home misses is read by
``plugin_needs``. ``review`` reads the catalog and the manifest of each plugin, and ``install``
installs what was reviewed, one after the other, through ``plugin_install``. Only ``vth plugins
install`` and ``vth examples setup`` call the last two, after a person's yes; nothing here runs on
its own."""

from __future__ import annotations

import functools
import importlib
import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, TypeVar

from vector_trading.errors import ConfigError, DataError
from vector_trading.services.settings import Settings

if TYPE_CHECKING:
    from vector_trading.services.plugin_install import Item

__all__ = [
    "GROUPS",
    "WORDS",
    "Reviewed",
    "Row",
    "connector_error",
    "group_rows",
    "in_group",
    "install",
    "listed",
    "refused",
    "review",
    "rows",
    "sentence",
    "serving",
]

LIST: Final = Path(__file__).with_suffix(".json")
SCHEMA: Final = "vt.plugins.starter.v1"
#: The starter groups, in the order ``--starter`` without a group installs them.
GROUPS: Final = ("crypto", "vietnam", "global", "execution", "chat")
#: The group whose plugins depend on the programs of this computer.
CHAT: Final = "chat"
#: Whose plugins the group ``chat`` offers when no program is found: the official ones.
_OFFICIAL: Final = "equitysi/"
#: How a sentence calls what a plugin of each kind serves.
WORDS: Final[Mapping[str, str]] = {
    "connector": "connector",
    "dataset": "data source",
    "profile": "market profile",
    "execution": "algorithm",
    "execution-profile": "execution profile",
    "harness": "harness",
}

Notice = Callable[[str], None]
Progress = Callable[..., None]
_E = TypeVar("_E", bound=BaseException)


# ---- the list ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Row:
    """One plugin of the list."""

    plugin: str
    kind: str
    provides: tuple[str, ...]
    group: str | None
    line: str
    #: The programs a chat harness starts, one of which must be on the computer; else empty.
    programs: tuple[str, ...] = ()


@functools.cache
def rows() -> tuple[Row, ...]:
    """The list the core ships, checked."""
    document = json.loads(LIST.read_text(encoding="utf-8"))
    found = tuple(
        Row(
            item["plugin"],
            item["kind"],
            tuple(item["provides"]),
            item["group"],
            item["line"],
            tuple(item.get("programs", ())),
        )
        for item in document["items"]
    )
    served = [(row.kind, item_id) for row in found for item_id in row.provides]
    if (
        document["schema"] != SCHEMA
        or len(set(served)) != len(served)
        or len({row.plugin for row in found}) != len(found)
        or any(row.kind not in WORDS or not row.provides for row in found)
        or any(row.group is not None and row.group not in GROUPS for row in found)
        or any(bool(row.programs) != (row.kind == "harness") for row in found)
        or any((row.group == CHAT) != (row.kind == "harness") for row in found)
    ):
        raise ConfigError(f"{LIST.name} is not a valid list of plugins.")
    return found


def serving(kind: str, item_id: str) -> Row | None:
    """The plugin that serves the connector, data source, market profile, algorithm, execution
    profile or chat harness ``item_id``."""
    return next((row for row in rows() if row.kind == kind and item_id in row.provides), None)


def program_found(row: Row) -> bool:
    """Whether a program of a chat harness is on this computer. Nothing is started. The module is
    loaded by name: this file is in the import graph of every connector, and the chat is not
    (Spec 34, behaviour 27)."""
    find: Any = importlib.import_module("vector_trading.services.chat.harness_find")
    return bool(find.program_named(row.programs))


def _of_chat(listed_rows: Sequence[Row]) -> tuple[Row, ...]:
    """The harnesses whose program is on this computer, else the official ones."""
    found = tuple(row for row in listed_rows if program_found(row))
    return found or tuple(row for row in listed_rows if row.plugin.startswith(_OFFICIAL))


def in_group(group: str | None = None) -> tuple[Row, ...]:
    """The plugins a starter group offers on this computer, or all five groups for ``None``: every
    row of a group, and of ``chat`` the plugins whose program is found here, or the official ones
    when none is found."""
    if group is not None and group not in GROUPS:
        raise ConfigError(f"no starter group is called '{group[:40]}'; known: {', '.join(GROUPS)}.")
    wanted = GROUPS if group is None else (group,)
    held = {name: tuple(row for row in rows() if row.group == name) for name in wanted}
    if CHAT in held:
        held[CHAT] = _of_chat(held[CHAT])
    return tuple(row for name in wanted for row in held[name])


def group_rows() -> list[dict[str, Any]]:
    """The plugins of the starter groups for ``vt.plugins.list.v1``: which group has which. A chat
    harness is listed whether its program is here or not, and ``program_found`` says which."""
    out: list[dict[str, Any]] = []
    for name in GROUPS:
        for row in rows():
            if row.group != name:
                continue
            item = {"plugin": row.plugin, "kind": row.kind, "group": name, "line": row.line}
            out.append({**item, "program_found": program_found(row)} if name == CHAT else item)
    return out


# ---- the message ------------------------------------------------------------------------------


def listed(plugin: str) -> bool:
    """Whether the catalog copy on this machine lists ``plugin``; ``True`` while there is none."""
    from vector_trading.extensions import names
    from vector_trading.services.plugin_sources import lookup

    known = lookup.lines()
    return not known or names.exact(plugin, known) is not None


def sentence(kind: str, item_id: str) -> str | None:
    """What a person reads when the plugin that serves ``item_id`` is not installed; ``None`` for
    an id no row serves. A plugin the catalog does not list yet has no command to run."""
    row = serving(kind, item_id)
    if row is None:
        return None
    head = f"The {WORDS[kind]} '{item_id}' is in the plugin '{row.plugin}'"
    if not listed(row.plugin):
        return f"{head}, which is not in the catalog yet."
    return f"{head}. Run: vth plugins install {row.plugin}"


def refused(error: _E, kind: str, item_id: str) -> _E:
    """``error``, the refusal of an ``item_id`` that nothing here serves, with the sentence as its
    text and the plugin in ``details.plugin``. Its class and its code stay, and an id no row serves
    leaves it as it is."""
    text = sentence(kind, item_id)
    row = serving(kind, item_id)
    if text is None or row is None:
        return error
    held = getattr(error, "details", None) or {}
    error.args = (text,)
    error.details = {**held, "plugin": row.plugin}  # type: ignore[attr-defined]
    return error


def connector_error(error: _E) -> _E:
    """``refused`` for a connector error that says no installed package serves the id, for the two
    places that show every error (the command line and the API); any other error as it is."""
    from vector_trading.connectors.errors import ConnectorEnvironmentUnavailable, ConnectorNotFound

    if not isinstance(error, (ConnectorEnvironmentUnavailable, ConnectorNotFound)):
        return error
    details = error.details
    connector_id = str(details.get("connector_id"))
    if "plugin" in details:
        return error
    if isinstance(error, ConnectorEnvironmentUnavailable):
        from vector_trading.connectors import registry
        from vector_trading.connectors.demo_guard import ORDER_ROWS

        legacy = registry.LEGACY_SANDBOX.get(connector_id)
        if details.get("environment") == "SANDBOX" and legacy is not None:
            if registry.served_by(legacy, registry.discover()):
                return error
            connector_id = legacy  # an account made before the sandbox connectors
        elif details.get("served"):
            return error
        row = ORDER_ROWS.get(connector_id)
        if row is not None and row.environment not in (None, details.get("environment")):
            return error  # the plugin does not serve that environment either
    return refused(error, "connector", connector_id)


# ---- the review and the install ---------------------------------------------------------------


@dataclass(frozen=True)
class Reviewed:
    """A plugin as a person sees it before the yes. ``status``: ``ready`` (it can be installed),
    ``installed``, ``built_in``, ``not_in_catalog`` or ``failed`` (``error`` says why)."""

    row: Row
    status: str
    version: str | None = None
    commit: str | None = None
    hosts: tuple[str, ...] = ()
    sends: str | None = None
    credentials: tuple[str, ...] = ()
    error: str | None = None
    line: str | None = None  # the digest of the catalog line that was reviewed
    #: Of a chat harness: which program it starts and what it reads, in words.
    does: tuple[str, ...] = ()

    def document(self, places: Iterable[str] = ()) -> dict[str, Any]:
        """The item of ``vt.plugins.install.set.v1``."""
        return {
            "plugin": self.row.plugin, "kind": self.row.kind, "group": self.row.group,
            "line": self.row.line, "provides": list(self.row.provides), "used_by": list(places),
            "status": self.status, "version": self.version, "commit": self.commit,
            "hosts": list(self.hosts), "sends": self.sends,
            "credentials": list(self.credentials), "error": self.error,
            "restart_required": False,
        }  # fmt: skip


def _does(manifest: Mapping[str, Any]) -> tuple[str, ...]:
    if manifest.get("harness") is None:
        return ()
    from vector_trading.extensions.harness_manifest import parse_harness_table

    return tuple(parse_harness_table(manifest["harness"]).sentences())


def _quiet(*_args: Any, **_kwargs: Any) -> None:
    return None


def _items(wanted: Iterable[Row]) -> dict[str, Item]:
    """The catalog item of each plugin the catalog lists. ``CatalogUnavailable`` when no catalog
    can be read."""
    from vector_trading.extensions import names
    from vector_trading.services.plugin_install import Item
    from vector_trading.services.plugin_sources import lookup
    from vector_trading.services.plugin_sources.base import CatalogUnavailable

    read, failed = lookup.read_all()
    if not read and failed:
        raise CatalogUnavailable(failed[-1][1])
    held: dict[str, Item] = {}
    for source, catalog in read:
        for listing in catalog.entries:
            held.setdefault(listing.id, Item(source, catalog, listing))
    known = tuple(names.line_of(item.entry) for item in held.values())
    found = {row.plugin: names.exact(row.plugin, known) for row in wanted}
    return {plugin: held[line.id] for plugin, line in found.items() if line is not None}


def _version_here(row: Row, installed: Sequence[Any]) -> str | None:
    """The version of the plugin when it is installed, ``""`` when only its record is known."""
    from vector_trading.extensions import names
    from vector_trading.services import plugin_install, plugin_manager

    plugin = names.exact(row.plugin, installed)
    if plugin is None:
        return None
    if plugin.package is not None:
        dist = plugin_manager._distribution(plugin.package)
        return "" if dist is None else str(dist.version)
    record = plugin_install._copies_of(plugin.kind).record_of(plugin.id) or {}
    return str(record.get("version") or "")


def review(wanted: Sequence[Row], *, settings: Settings, progress: Progress) -> list[Reviewed]:
    """Each plugin with its version, its hosts and what it sends, read from the manifest of its
    release, as ``--dry-run`` reads it. Nothing is installed. When nothing is wanted, or all of it
    is installed, no catalog is read."""
    from vector_trading.services import plugin_change_items, plugin_install
    from vector_trading.services.plugin_sources import lookup

    installed = lookup.installed() if wanted else ()
    here = {row.plugin: _version_here(row, installed) for row in wanted}
    missing = [row for row in wanted if here[row.plugin] is None]
    items = _items(missing) if missing else {}
    out: list[Reviewed] = []
    for at, row in enumerate(wanted):
        version = here[row.plugin]
        if version is not None:
            out.append(Reviewed(row, "installed", version or None))
            continue
        item = items.get(row.plugin)
        if item is None:
            out.append(Reviewed(row, "not_in_catalog"))
            continue
        progress("resolve", 100.0 * at / len(wanted), f"reading {row.plugin}")
        try:
            chosen = plugin_install.choose(item, None, False)
            if chosen.built_in is not None:
                out.append(Reviewed(row, "built_in", chosen.version))
                continue
            doc = plugin_install.install(
                item.id, chosen.version, settings=settings, dry_run=True, notice=_quiet,
                progress=_quiet,
            )  # fmt: skip
        except (ConfigError, DataError) as exc:
            out.append(Reviewed(row, "failed", error=str(exc)))
            continue
        manifest = doc.get("manifest") or {}
        if doc["status"] != "dry_run":
            out.append(Reviewed(row, "failed", chosen.version, error=doc.get("error")))
            continue
        out.append(
            Reviewed(
                row, "ready", chosen.version, (doc.get("after") or {}).get("commit"),
                tuple(str(host) for host in manifest.get("hosts") or ()),
                manifest.get("sends"),
                tuple(str(name) for name in manifest.get("credentials") or ()),
                line=plugin_change_items.fingerprint(item, chosen.version),
                does=_does(manifest),
            )
        )  # fmt: skip
    return out


def install(
    found: Reviewed, *, settings: Settings, notice: Notice, progress: Progress
) -> dict[str, Any]:
    """Install a ``ready`` plugin at the reviewed version of the reviewed catalog line, through the
    install of one plugin; its ``vt.plugins.change.v1`` document. A failure is its ``error``."""
    from vector_trading.services import plugin_change_items, plugin_install

    try:
        item = plugin_install.find_item(found.row.plugin)
        version = str(found.version)
        if plugin_change_items.fingerprint(item, version) != found.line:
            raise ConfigError(
                f"the catalog line of {found.row.plugin} {version} changed after you read it; "
                "nothing was changed: run the command again"
            )
        return plugin_install.install(
            item.id, version, settings=settings, notice=notice, progress=progress
        )
    except (ConfigError, DataError) as exc:
        return {"status": "failed", "error": str(exc), "restart_required": False}
