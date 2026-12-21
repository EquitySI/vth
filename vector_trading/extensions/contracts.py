"""The plugin kinds and the three extension contracts in one place (Spec 41).

The core knows exactly five plugin kinds (``PLUGIN_KINDS``): ``profile``, ``connector``,
``dataset``, ``execution`` and ``page``. Every other spelling a former document used (``js``,
``source``, ``broker``, ...) is read through ``plugin_kind`` and never written again.

A package that extends vth imports its types from here. The types are not defined here: the data
types live in ``services/sources/base.py``, the execution types in ``services/execution`` and the
connector types in ``connectors``. This module names them, fixes the entry-point groups and the
contract revisions, and holds ``append_bars``, the one place where a realtime update is written.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Literal, Protocol, runtime_checkable

from vector_trading.connectors.base import CONTRACT_REVISION as CONNECTOR_CONTRACT_REVISION
from vector_trading.connectors.base import MIN_CONTRACT_REVISION as CONNECTOR_MIN_CONTRACT_REVISION
from vector_trading.connectors.base import Connector
from vector_trading.connectors.models import Constraints
from vector_trading.errors import ConfigError, DataError
from vector_trading.intervals import INTERVAL_SECONDS
from vector_trading.services.sources.base import (
    SOURCE_CONTRACT_REVISION,
    SOURCE_MIN_CONTRACT_REVISION,
    Bar,
    Chunk,
    DownloadRequest,
    Http,
    Market,
    Source,
    StreamBar,
    bars_frame,
)

if TYPE_CHECKING:
    from vector_trading.extensions.catalog import Catalog
    from vector_trading.services.execution.algos.base import (
        EXEC_CONTRACT_REVISION,
        ExecutionAlgo,
    )
    from vector_trading.services.execution.models import (
        Decision,
        Finish,
        ParentOrder,
        ParentState,
        Refuse,
        Send,
        Slice,
        Snapshot,
        Wait,
    )
    from vector_trading.services.settings import Settings
    from vector_trading.services.sources.base import DATASET_SCHEMA

#: Names read from their own module on first use, so importing this module loads neither the
#: execution engine nor polars: name -> (module under ``vector_trading``, its name there).
_LAZY: Final[dict[str, tuple[str, str]]] = {
    "DATASET_SCHEMA": ("services.sources.base", "DATASET_SCHEMA"),
    "EXECUTION_CONTRACT_REVISION": ("services.execution.algos.base", "EXEC_CONTRACT_REVISION"),
    "EXEC_CONTRACT_REVISION": ("services.execution.algos.base", "EXEC_CONTRACT_REVISION"),
    "ExecutionAlgo": ("services.execution.algos.base", "ExecutionAlgo"),
    **{
        name: ("services.execution.models", name)
        for name in (
            "Decision",
            "Finish",
            "ParentOrder",
            "ParentState",
            "Refuse",
            "Send",
            "Slice",
            "Snapshot",
            "Wait",
        )
    },
}


def __getattr__(name: str) -> Any:
    found = _LAZY.get(name)
    if found is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module = __import__(f"vector_trading.{found[0]}", fromlist=[found[1]])
    value = getattr(module, found[1])
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted({*globals(), *_LAZY})


__all__ = [
    "CATALOG_KINDS",
    "CATALOG_KIND_FOLDER",
    "CATALOG_KIND_LABELS",
    "CATALOG_PATH",
    "CHANGELOG_MAX",
    "COMPILED_SUFFIXES",
    "CONNECTOR_CONTRACT_REVISION",
    "CONNECTOR_GROUP",
    "CONNECTOR_MIN_CONTRACT_REVISION",
    "COPY_KINDS",
    "COVER_MAX_BYTES",
    "DATASET_HOSTS",
    "DATASET_RECIPE_SCHEMA",
    "DATASET_SCHEMA",
    "DESCRIPTION_MAX",
    "ENTRY_IMAGES_MAX_BYTES",
    "ENTRY_SCHEMA",
    "EXECUTION_CONTRACT_REVISION",
    "EXECUTION_GROUP",
    "FILE_MAX_BYTES",
    "FOLDER_OF_KIND",
    "FOLDER_PATTERN",
    "FORMER_KINDS",
    "GROUP_OF_KIND",
    "IMAGE_EXTENSIONS",
    "IMAGE_HEIGHT",
    "IMAGE_WIDTH",
    "JS_LIST_ITEM_FIELDS",
    "KINDS",
    "KIND_FOLDER_PATTERN",
    "KIND_OF_GROUP",
    "LICENSES",
    "MAX_SHOTS",
    "MIN_SHOTS",
    "NAMESPACED_FOLDER_PATTERN",
    "PACKAGE_PLUGIN_KINDS",
    "PLUGINS_CHANGE_FIELDS",
    "PLUGINS_LIST_FIELDS",
    "PLUGINS_LIST_ITEM_FIELDS",
    "PLUGINS_LIST_ITEM_KINDS",
    "PLUGIN_KINDS",
    "PLUGIN_KIND_LABELS",
    "RESERVED_KINDS",
    "SHOT_MAX_BYTES",
    "SOURCE_CONTRACT_REVISION",
    "SOURCE_GROUP",
    "SOURCE_MIN_CONTRACT_REVISION",
    "TIERS",
    "V1_KIND_OF",
    "Bar",
    "CatalogKind",
    "Chunk",
    "Connector",
    "Constraints",
    "Dataset",
    "DatasetRequest",
    "Decision",
    "DownloadRequest",
    "ExecutionAlgo",
    "Finish",
    "Http",
    "Kind",
    "Market",
    "ParentOrder",
    "ParentState",
    "PluginKind",
    "PluginSource",
    "Refuse",
    "Send",
    "Slice",
    "Snapshot",
    "Source",
    "SourceEntry",
    "Staged",
    "StreamBar",
    "Wait",
    "append_bars",
    "no_duplicate_keys",
    "parse_dataset",
    "parse_source_list",
    "plugin_kind",
    "supported_revisions",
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
#: A version folder of a package in a version 2 repository: ``<kind>/<owner>/<name>/<version>``.
KIND_FOLDER_PATTERN: Final = (
    r"^(connector|dataset|execution)/[a-z0-9]+(?:-[a-z0-9]+)*/[a-z][a-z0-9]*(?:-[a-z0-9]+)*"
    r"/\d{1,9}\.\d{1,9}\.\d{1,9}(?:-[0-9A-Za-z.-]{1,32})?$"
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

#: The JSON of ``vth plugins list`` (``vt.plugins.list.v1``) and of the changes
#: (``vt.plugins.change.v1``), fixed here so that the command and the Plugins page agree
#: (Spec 41 section 9).
PLUGINS_LIST_FIELDS: Final = ("install_mode", "changes", "cli", "items")
PLUGINS_LIST_ITEM_FIELDS: Final = (
    "name",
    "kind",
    "group",
    "package",
    "installed",
    "version",
    "source",
    "status",
    "error",
    "provides",
    "latest",
    "update_available",
    "pinned",
    "yanked",
    "owner",
    "slug",
    "display",
    "tier",
)
#: The ``kind`` of a ``vth plugins list`` item: the kinds that install through ``vth plugins``
#: (a page lists through ``vth plugins js-list``).
PLUGINS_LIST_ITEM_KINDS: Final = ("connector", "execution", "dataset", "profile")
PLUGINS_CHANGE_FIELDS: Final = (
    "action",
    "name",
    "before",
    "after",
    "status",
    "error",
    "restart_required",
    "manifest",
)
#: The item of ``vth plugins js-list`` (``vt.plugins.js.list.v1``).
JS_LIST_ITEM_FIELDS: Final = (
    "name",
    "title",
    "version",
    "commit",
    "source",
    "entry",
    "icon",
    "host_api",
    "permissions",
    "connect",
    "sends",
    "status",
    "error",
)

#: The execution contract this core implements (Spec 35 section 12); a package declares exactly it.
#: Read from the execution engine on first use (``_LAZY``).
if TYPE_CHECKING:
    EXECUTION_CONTRACT_REVISION: Final = EXEC_CONTRACT_REVISION


def supported_revisions(kind: str) -> tuple[int, int]:
    """The ``(lowest, highest)`` ``contract_revision`` this core accepts for the package kind
    ``kind`` (``dataset``, ``execution`` or ``connector``; the former ``source`` is ``dataset``)."""
    if kind in ("dataset", "source"):
        return SOURCE_MIN_CONTRACT_REVISION, SOURCE_CONTRACT_REVISION
    if kind == "execution":
        revision: int = __getattr__("EXEC_CONTRACT_REVISION")
        return revision, revision
    return CONNECTOR_MIN_CONTRACT_REVISION, CONNECTOR_CONTRACT_REVISION


def append_bars(
    dataset_id: str,
    updates: Iterable[StreamBar],
    *,
    settings: Settings | None = None,
    now: datetime | None = None,
) -> int:
    """Write realtime updates into a downloaded dataset and return the rows written (Spec 41
    section 2.2). Core calls this; a package never writes a dataset.

    * Upsert on ``(symbol, datetime)``: the later update of a bar wins, and a row that is
      identical to the stored one is not a write.
    * Only closed bars: an update whose ``bar.end`` is after ``now`` (default: the time of the
      call) is dropped, because its close would still change.
    * Never before the dataset's first bar: an update ending before the earliest ``datetime`` of
      the dataset is dropped, so a stream cannot extend a dataset backwards.
    * One writer at a time: the write takes the dataset's lock (Spec 27 section 11.5).
    * Prices are taken as they are: they are already in the units of a download.
    """
    from vector_trading.services import data as data_service
    from vector_trading.services import downloads
    from vector_trading.services.settings import load_settings

    if not data_service.ID_RE.match(dataset_id):
        raise ConfigError(f"'{dataset_id}' is not a dataset id.")
    chosen = (settings or load_settings()).ensure()
    target = chosen.data_dir / f"{dataset_id}.parquet"
    if not target.is_file():
        raise DataError(f"dataset '{dataset_id}' does not exist; download it first.")
    closed = now or datetime.now(UTC)
    first = downloads._utc(data_service._read(target))["datetime"].min()
    frame = bars_frame([(u.symbol, u.bar) for u in updates if u.bar.end <= closed])
    if first is not None:
        frame = frame.filter(frame["datetime"] >= first)
    if not frame.height:
        return 0
    return downloads._append_to_dataset(chosen, dataset_id, frame)


# --------------------------------------------------------------- the source seam (section 15)

_SOURCE_ID = re.compile(r"[a-z0-9-]{1,32}")
_SOURCE_URL = re.compile(r"https://[A-Za-z0-9.-]+(?::[0-9]{1,5})?(?:/[A-Za-z0-9._~-]+)+/?")
_SOURCE_KEYS = frozenset({"id", "url", "title"})
_MAX_SOURCES = 16


def no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """``object_pairs_hook`` that refuses a repeated key, so two readers cannot disagree."""
    keys = [key for key, _ in pairs]
    if len(set(keys)) != len(keys):
        repeated = sorted({k for k in keys if keys.count(k) > 1})
        raise ValueError(f"repeats the key {', '.join(repeated)}")
    return dict(pairs)


@dataclass(frozen=True)
class Staged:
    """A temporary folder of plain files for one JS version, read at ``revision``."""

    path: Path
    revision: str


@dataclass(frozen=True)
class SourceEntry:
    """One line of the shipped source list: where the community catalog is read."""

    id: str
    url: str
    title: str


@runtime_checkable
class PluginSource(Protocol):
    """Where plugins come from. The core installer is source-agnostic: it checks and copies the
    folder ``stage`` fills and writes the install record; it reads nothing else of a source.

    ``id`` matches ``^[a-z0-9-]+$``. ``url`` is the repository, ``hosts`` are what the source
    connects to and ``sends`` is one sentence on what leaves the machine; both are shown to the
    person in the review. ``catalog`` is read-only and has no side effect. ``stage`` writes the
    files of one copy-kind version, read at ``revision``, into the empty folder ``into``; a
    package kind never stages, because pip builds a package from the ``url``, the entry's
    ``folder`` and the version's ``commit`` (Spec 37 section 6)."""

    id: str
    url: str
    hosts: tuple[str, ...]
    sends: str

    def catalog(self) -> Catalog: ...

    def stage(self, name: str, version: str, revision: str, into: Path) -> Staged: ...


def parse_source_list(text: str) -> tuple[SourceEntry, ...]:
    """The shipped list of default sources (``vector_trading/data/plugin_sources.default.json``).

    A JSON list of ``{id, url, title?}``: one entry today, the community repository. ``id`` is
    unique; ``url`` is an ``https://`` repository URL by the rule of Spec 37 section 4 (no user,
    password, query, fragment, ``.`` or ``..`` segment; a trailing ``/`` is dropped). A ``kind``
    key is refused: there is one catalog. The list is fixed data: no person and no program edits
    it at run time, and no command adds to it."""
    where = "plugin_sources.default.json"
    try:
        document = json.loads(text, object_pairs_hook=no_duplicate_keys)
    except ValueError as exc:
        raise ConfigError(f"{where}: is not valid JSON ({exc}).") from exc
    if not isinstance(document, list) or not 0 < len(document) <= _MAX_SOURCES:
        raise ConfigError(f"{where}: must be a list of 1 to {_MAX_SOURCES} sources.")
    out: list[SourceEntry] = []
    for index, raw in enumerate(document):
        at = f"{where}, [{index}]"
        if not isinstance(raw, dict):
            raise ConfigError(f"{at}: must be a JSON object.")
        extra = sorted(set(raw) - _SOURCE_KEYS)
        missing = sorted({"id", "url"} - set(raw))
        if extra or missing:
            raise ConfigError(
                f"{at}: "
                + (f"unknown key {', '.join(extra)}. " if extra else "")
                + (f"missing {', '.join(missing)}." if missing else "")
            )
        source_id, url = raw["id"], raw["url"]
        if not isinstance(source_id, str) or not _SOURCE_ID.fullmatch(source_id):
            raise ConfigError(f"{at}: id must match ^[a-z0-9-]+$ (at most 32).")
        if (
            not isinstance(url, str)
            or not _SOURCE_URL.fullmatch(url)
            or any(part in (".", "..") for part in url.split("/")[3:])
        ):
            raise ConfigError(
                f"{at}: url must look like https://host/owner/repo: no user, password, query, "
                "fragment, dot segment or spaces."
            )
        title = raw.get("title", source_id)
        if not isinstance(title, str) or not title.strip() or len(title) > 80:
            raise ConfigError(f"{at}: title must be one line of 1 to 80 characters.")
        out.append(SourceEntry(source_id, url.rstrip("/"), title.strip()))
    if len({entry.id for entry in out}) != len(out):
        raise ConfigError(f"{where}: repeats an id.")
    return tuple(out)


# ------------------------------------------------------------ the entry template (section 17)

ENTRY_SCHEMA: Final = "vth.entry.v1"
DATASET_RECIPE_SCHEMA: Final = "vth.dataset.v1"

LICENSES: Final = ("MIT", "Apache-2.0", "BSD-3-Clause", "GPL-3.0-only", "MPL-2.0", "Proprietary")
IMAGE_WIDTH: Final = 1280
IMAGE_HEIGHT: Final = 720
#: Sizes are decimal: 300 KB is 300 000 bytes.
COVER_MAX_BYTES: Final = 300_000
SHOT_MAX_BYTES: Final = 400_000
ENTRY_IMAGES_MAX_BYTES: Final = 3_000_000
FILE_MAX_BYTES: Final = 5_000_000
DESCRIPTION_MAX: Final = 8_000
CHANGELOG_MAX: Final = 20_000
MIN_SHOTS: Final = 2
MAX_SHOTS: Final = 6
IMAGE_EXTENSIONS: Final = {".webp": "webp", ".png": "png", ".jpg": "jpg"}

#: What the core knows of each source a recipe may name: the one host a download reaches (Binance
#: perpetual futures reach their own). A recipe's ``hosts`` must equal what its requests need.
DATASET_HOSTS: Final = {
    "dnse": "https://api.dnse.com.vn",
    "binance": "https://data-api.binance.vision",
    "yahoo": "https://query1.finance.yahoo.com",
}

_BINANCE_PERP: Final = "https://fapi.binance.com"
_SYMBOL = re.compile(r"[A-Za-z0-9^=._-]{1,24}")
_WORD = re.compile(r"[A-Za-z0-9_-]{1,24}")
_MAX_REQUESTS = 4
_MAX_SYMBOLS = 200


def _recipe_fail(message: str) -> ConfigError:
    return ConfigError(f"dataset.json: {message}")


def _sends(value: Any) -> str:
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > 200
        or any(ord(c) < 32 or ord(c) == 127 for c in value)
        or "<" in value
    ):
        raise _recipe_fail("sends must be one plain sentence of at most 200 characters.")
    return value.strip()


@dataclass(frozen=True)
class DatasetRequest:
    """One download of a recipe: a ``symbols`` list or a ``group``, never both."""

    source: str
    market: str
    interval: str
    symbols: tuple[str, ...]
    group: str | None
    start: str

    @property
    def host(self) -> str:
        if self.source == "binance" and self.market.startswith("perp"):
            return _BINANCE_PERP
        return DATASET_HOSTS[self.source]


@dataclass(frozen=True)
class Dataset:
    """A ``dataset.json`` (``vth.dataset.v1``): requests the core runs as its download job."""

    requests: tuple[DatasetRequest, ...]
    hosts: tuple[str, ...]
    sends: str


def _request(raw: Any, n: int) -> DatasetRequest:
    where = f"requests[{n}]"
    keys = {"source", "market", "interval", "start", "symbols", "group"}
    if not isinstance(raw, dict) or not {"source", "market", "interval", "start"} <= set(raw):
        raise _recipe_fail(f"{where} needs source, market, interval, start and symbols or group.")
    if set(raw) - keys or ("symbols" in raw) == ("group" in raw):
        raise _recipe_fail(f"{where} has unknown keys, or not exactly one of symbols and group.")
    if raw["source"] not in DATASET_HOSTS:
        raise _recipe_fail(f"{where}: source must be one of {', '.join(DATASET_HOSTS)}.")
    market, interval, start = raw["market"], raw["interval"], raw["start"]
    if not isinstance(market, str) or not _WORD.fullmatch(market):
        raise _recipe_fail(f"{where}: market is not a market name.")
    if interval not in INTERVAL_SECONDS:
        raise _recipe_fail(f"{where}: interval {interval!r} is not an interval of the core.")
    try:
        if not isinstance(start, str) or len(start) != 10:
            raise ValueError(start)
        date.fromisoformat(start)
    except ValueError:
        raise _recipe_fail(f"{where}: start must be a date like 2015-01-01.") from None
    symbols = raw.get("symbols", [])
    group = raw.get("group")
    if "group" in raw and (not isinstance(group, str) or not _WORD.fullmatch(group)):
        raise _recipe_fail(f"{where}: group is not a group name.")
    if "symbols" in raw and (
        not isinstance(symbols, list)
        or not 1 <= len(symbols) <= _MAX_SYMBOLS
        or not all(isinstance(s, str) and _SYMBOL.fullmatch(s) for s in symbols)
    ):
        raise _recipe_fail(f"{where}: symbols must be 1 to {_MAX_SYMBOLS} symbol names.")
    return DatasetRequest(raw["source"], market, interval, tuple(symbols), group, start)


def parse_dataset(text: str) -> Dataset:
    """The ``Dataset`` of a ``dataset.json`` text, or ``ConfigError``.

    At most 4 requests and 200 symbols in all; every ``source`` is one the core has (``dnse``,
    ``binance``, ``yahoo``) and ``hosts`` must equal exactly the hosts those requests reach (a
    recipe cannot name another URL); ``sends`` is one plain sentence."""
    try:
        document = json.loads(text)
    except ValueError as exc:
        raise _recipe_fail(f"dataset.json is not valid JSON ({exc}).") from exc
    keys = {"schema", "requests", "hosts", "sends"}
    if not isinstance(document, dict) or set(document) != keys:
        raise _recipe_fail(f"dataset.json must have exactly {', '.join(sorted(keys))}.")
    if document["schema"] != DATASET_RECIPE_SCHEMA:
        raise _recipe_fail(f"schema must be {DATASET_RECIPE_SCHEMA!r}.")
    raw = document["requests"]
    if not isinstance(raw, list) or not 1 <= len(raw) <= _MAX_REQUESTS:
        raise _recipe_fail(f"requests must be a list of 1 to {_MAX_REQUESTS}.")
    requests = tuple(_request(item, n) for n, item in enumerate(raw))
    if sum(len(r.symbols) for r in requests) > _MAX_SYMBOLS:
        raise _recipe_fail(f"a recipe names at most {_MAX_SYMBOLS} symbols.")
    hosts = document["hosts"]
    expected = sorted({r.host for r in requests})
    if not isinstance(hosts, list) or sorted(hosts) != expected or len(set(hosts)) != len(hosts):
        raise _recipe_fail(f"hosts must be exactly the hosts of the requests: {expected}.")
    return Dataset(requests, tuple(hosts), _sends(document["sends"]))
