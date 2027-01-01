"""The plugin kinds and the extension contracts in one place (Spec 41).

The core knows exactly seven plugin kinds (``PLUGIN_KINDS``): ``profile``, ``connector``,
``dataset``, ``execution``, ``page``, ``harness`` and ``execution-profile``. Every other spelling a
former document used (``js``, ``source``, ``broker``, ...) is read through ``plugin_kind`` and never
written again.

A package that extends vth imports its types from here. The types are not defined here: the data
types live in ``services/sources/base.py``, the execution types in ``services/execution``, the
connector types in ``connectors`` and those of a chat harness, which a package imports from there,
in ``services/chat/harness_contract.py``. This module names them, fixes the entry-point groups and
the contract revisions, and holds ``append_bars``, the one place where a realtime update is
written.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Protocol, runtime_checkable

from vector_trading.errors import ConfigError, DataError
from vector_trading.extensions.kinds import (
    CATALOG_KIND_FOLDER,
    CATALOG_KIND_LABELS,
    CATALOG_KINDS,
    CATALOG_PATH,
    COMPILED_SUFFIXES,
    CONNECTOR_GROUP,
    COPY_KINDS,
    EXECUTION_GROUP,
    FOLDER_OF_KIND,
    FOLDER_PATTERN,
    FORMER_KINDS,
    GROUP_OF_KIND,
    HARNESS_CONTRACT_REVISION,
    HARNESS_GROUP,
    KIND_FOLDER_PATTERN,
    KIND_OF_GROUP,
    KINDS,
    KINDS_OF_CATALOG_V3,
    NAMESPACED_FOLDER_PATTERN,
    PACKAGE_PLUGIN_KINDS,
    PLUGIN_KIND_LABELS,
    PLUGIN_KINDS,
    RESERVED_KINDS,
    SOURCE_GROUP,
    TIERS,
    V1_KIND_OF,
    V1_KINDS,
    CatalogKind,
    Kind,
    PluginKind,
    plugin_kind,
)
from vector_trading.extensions.release import VERSION
from vector_trading.intervals import INTERVAL_SECONDS

if TYPE_CHECKING:
    from vector_trading.connectors.base import CONTRACT_REVISION as CONNECTOR_CONTRACT_REVISION
    from vector_trading.connectors.base import (
        MIN_CONTRACT_REVISION as CONNECTOR_MIN_CONTRACT_REVISION,
    )
    from vector_trading.connectors.base import Connector
    from vector_trading.connectors.models import Constraints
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
    from vector_trading.services.sources.base import (
        DATASET_SCHEMA,
        SOURCE_CONTRACT_REVISION,
        SOURCE_MIN_CONTRACT_REVISION,
        Bar,
        Chunk,
        DownloadRequest,
        Http,
        Market,
        Source,
        StreamBar,
        StreamError,
    )
    from vector_trading.services.sources.ws import open_socket

_SOURCE_NAMES: Final = (
    "DATASET_SCHEMA", "SOURCE_CONTRACT_REVISION", "SOURCE_MIN_CONTRACT_REVISION", "Bar", "Chunk",
    "DownloadRequest", "Http", "Market", "Source", "StreamBar", "StreamError",
)  # fmt: skip
_EXECUTION_NAMES: Final = (
    "Decision", "Finish", "ParentOrder", "ParentState", "Refuse", "Send", "Slice", "Snapshot",
    "Wait",
)  # fmt: skip
#: Names read from their own module on first use, so importing this module loads neither the
#: execution engine, the connectors, the data sources nor polars: name -> (module under
#: ``vector_trading``, its name there).
_LAZY: Final[dict[str, tuple[str, str]]] = {
    "CONNECTOR_CONTRACT_REVISION": ("connectors.base", "CONTRACT_REVISION"),
    "CONNECTOR_MIN_CONTRACT_REVISION": ("connectors.base", "MIN_CONTRACT_REVISION"),
    "Connector": ("connectors.base", "Connector"),
    "Constraints": ("connectors.models", "Constraints"),
    **{name: ("services.sources.base", name) for name in _SOURCE_NAMES},
    "open_socket": ("services.sources.ws", "open_socket"),
    "EXECUTION_CONTRACT_REVISION": ("services.execution.algos.base", "EXEC_CONTRACT_REVISION"),
    "EXEC_CONTRACT_REVISION": ("services.execution.algos.base", "EXEC_CONTRACT_REVISION"),
    "ExecutionAlgo": ("services.execution.algos.base", "ExecutionAlgo"),
    **{name: ("services.execution.models", name) for name in _EXECUTION_NAMES},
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
    "DATASET_RECIPE_SCHEMA",
    "DATASET_RECIPE_SCHEMA_V2",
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
    "HARNESS_CONTRACT_REVISION",
    "HARNESS_GROUP",
    "IMAGE_EXTENSIONS",
    "IMAGE_HEIGHT",
    "IMAGE_WIDTH",
    "JS_LIST_ITEM_FIELDS",
    "KINDS",
    "KINDS_OF_CATALOG_V3",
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
    "V1_KINDS",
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
    "StreamError",
    "Wait",
    "append_bars",
    "no_duplicate_keys",
    "open_socket",
    "parse_dataset",
    "parse_source_list",
    "plugin_kind",
    "supported_revisions",
]

#: The JSON of ``vth plugins list`` (``vt.plugins.list.v1``) and of the changes
#: (``vt.plugins.change.v1``), fixed here so that the command and the Plugins page agree
#: (Spec 41 section 9).
PLUGINS_LIST_FIELDS: Final = ("install_mode", "changes", "cli", "items")
PLUGINS_LIST_ITEM_FIELDS: Final = (
    "name", "kind", "group", "package", "installed", "version", "source", "status", "error",
    "provides", "latest", "update_available", "pinned", "yanked", "included", "owner", "slug",
    "display", "tier", "display_name",
)  # fmt: skip
#: The ``kind`` of a ``vth plugins list`` item: the kinds that install through ``vth plugins``
#: (a page lists through ``vth plugins js-list``).
PLUGINS_LIST_ITEM_KINDS: Final = (
    "connector", "execution", "dataset", "profile", "harness", "execution-profile",
)  # fmt: skip
PLUGINS_CHANGE_FIELDS: Final = (
    "action",
    "name",
    "before",
    "after",
    "status",
    "error",
    "restart_required",
    "manifest",
    "display_name",
)
#: The item of ``vth plugins js-list`` (``vt.plugins.js.list.v1``).
JS_LIST_ITEM_FIELDS: Final = (
    "name", "title", "version", "commit", "source", "entry", "icon", "host_api", "permissions",
    "connect", "sends", "status", "error", "display_name", "tier",
)  # fmt: skip

#: The execution contract of an algorithm without ``next_step`` (Spec 35 section 12); a package
#: declares one of ``supported_revisions``. Read from the execution engine on first use (``_LAZY``).
if TYPE_CHECKING:
    EXECUTION_CONTRACT_REVISION: Final = EXEC_CONTRACT_REVISION


def supported_revisions(kind: str) -> tuple[int, int]:
    """The ``(lowest, highest)`` ``contract_revision`` this core accepts for the package kind
    ``kind`` (``dataset``, ``execution``, ``connector`` or ``harness``; the former ``source`` is
    ``dataset``)."""
    if kind in ("dataset", "source"):
        from vector_trading.services.sources import base as sources_base

        return sources_base.SOURCE_MIN_CONTRACT_REVISION, sources_base.SOURCE_CONTRACT_REVISION
    if kind == "execution":
        from vector_trading.services.execution.algos import base as algos_base

        return algos_base.EXEC_CONTRACT_REVISION, algos_base.EXEC_MAX_CONTRACT_REVISION
    if kind == "harness":
        return HARNESS_CONTRACT_REVISION, HARNESS_CONTRACT_REVISION
    from vector_trading.connectors import base as connectors_base

    return connectors_base.MIN_CONTRACT_REVISION, connectors_base.CONTRACT_REVISION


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
    * Never before a symbol's first bar: an update ending before the earliest ``datetime`` of its
      symbol is dropped, so a stream cannot extend a dataset backwards. A symbol that is new in
      the dataset starts at the first bar of the dataset.
    * One writer at a time: the write takes the dataset's lock (Spec 27 section 11.5).
    * Prices are taken as they are: they are already in the units of a download.
    """
    from vector_trading.services import data as data_service
    from vector_trading.services import downloads
    from vector_trading.services.settings import load_settings
    from vector_trading.services.sources.base import bars_frame

    if not data_service.ID_RE.match(dataset_id):
        raise ConfigError(f"'{dataset_id}' is not a dataset id.")
    chosen = (settings or load_settings()).ensure()
    target = chosen.data_dir / f"{dataset_id}.parquet"
    if not target.is_file():
        raise DataError(f"dataset '{dataset_id}' does not exist; download it first.")
    closed = now or datetime.now(UTC)
    old = downloads._utc(data_service._read(target))
    frame = bars_frame([(u.symbol, u.bar) for u in updates if u.bar.end <= closed])
    if old.height:
        frame = downloads._from_first_bar(frame, old)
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
#: The ``schema`` of the ``src/dataset.json`` of a release, which states its version.
DATASET_RECIPE_SCHEMA_V2: Final = "vth.dataset.v2"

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
    def hosts(self) -> tuple[str, ...]:
        """The addresses this download contacts, as the class of its source says."""
        from vector_trading.services.sources import download_hosts

        return tuple(f"https://{host}" for host in download_hosts(self.source, self.market))


@dataclass(frozen=True)
class Dataset:
    """A ``dataset.json``: requests the core runs as its download job. ``version`` is the one a
    ``vth.dataset.v2`` file states; a ``vth.dataset.v1`` file states none."""

    requests: tuple[DatasetRequest, ...]
    hosts: tuple[str, ...]
    sends: str
    version: str | None = None


def _known_source(where: str, source: Any) -> None:
    """Refuse a source that is not installed: by the plugin that has it, when one does."""
    from vector_trading.services.sources import MOVED, SOURCES, source_class

    if source in tuple(MOVED):
        source_class(source)
    elif source not in tuple(SOURCES):
        raise _recipe_fail(f"{where}: source must be one of {', '.join(SOURCES)}.")


def _request(raw: Any, n: int) -> DatasetRequest:
    where = f"requests[{n}]"
    keys = {"source", "market", "interval", "start", "symbols", "group"}
    if not isinstance(raw, dict) or not {"source", "market", "interval", "start"} <= set(raw):
        raise _recipe_fail(f"{where} needs source, market, interval, start and symbols or group.")
    if set(raw) - keys or ("symbols" in raw) == ("group" in raw):
        raise _recipe_fail(f"{where} has unknown keys, or not exactly one of symbols and group.")
    _known_source(where, raw["source"])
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


def parse_dataset(text: str, *, src: bool = False) -> Dataset:
    """The ``Dataset`` of a ``dataset.json`` text, or ``ConfigError``. With ``src`` it is the
    ``src/dataset.json`` of a release: ``vth.dataset.v2``, which adds the ``version`` it is.
    Without it, the file of a version folder: ``vth.dataset.v1``, which states no version.

    At most 4 requests and 200 symbols in all; every ``source`` is one that is installed, and
    ``hosts`` must equal exactly the hosts those requests reach (``Source.download_hosts``; a
    recipe cannot name another URL); ``sends`` is one plain sentence."""
    try:
        document = json.loads(text)
    except ValueError as exc:
        raise _recipe_fail(f"dataset.json is not valid JSON ({exc}).") from exc
    schema = document.get("schema") if isinstance(document, dict) else None
    if src and schema != DATASET_RECIPE_SCHEMA_V2:
        raise ConfigError(
            f"src/dataset.json must state its version: use schema {DATASET_RECIPE_SCHEMA_V2}"
        )
    keys = {"schema", "requests", "hosts", "sends"} | ({"version"} if src else set())
    if not isinstance(document, dict) or set(document) != keys:
        raise _recipe_fail(f"dataset.json must have exactly {', '.join(sorted(keys))}.")
    if not src and schema != DATASET_RECIPE_SCHEMA:
        raise _recipe_fail(f"schema must be {DATASET_RECIPE_SCHEMA!r}.")
    version = document.get("version")
    if src and (not isinstance(version, str) or not VERSION.fullmatch(version)):
        raise _recipe_fail(f"version {version!r} must look like 1.0.0 or 1.0.0-rc.1.")
    raw = document["requests"]
    if not isinstance(raw, list) or not 1 <= len(raw) <= _MAX_REQUESTS:
        raise _recipe_fail(f"requests must be a list of 1 to {_MAX_REQUESTS}.")
    requests = tuple(_request(item, n) for n, item in enumerate(raw))
    if sum(len(r.symbols) for r in requests) > _MAX_SYMBOLS:
        raise _recipe_fail(f"a recipe names at most {_MAX_SYMBOLS} symbols.")
    hosts = document["hosts"]
    expected = sorted({host for r in requests for host in r.hosts})
    if not isinstance(hosts, list) or sorted(hosts) != expected or len(set(hosts)) != len(hosts):
        raise _recipe_fail(f"hosts must be exactly the hosts of the requests: {expected}.")
    return Dataset(requests, tuple(hosts), _sends(document["sends"]), version)
