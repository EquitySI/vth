"""The three extension contracts in one place (Spec 41).

A package that extends vth imports its types from here. The types are not defined here: the data
types live in ``services/sources/base.py``, the execution types in ``services/execution`` and the
broker types in ``connectors``. This module names them, fixes the entry-point groups and the
contract revisions, and holds ``append_bars``, the one place where a realtime update is written.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final, Literal

from vector_trading.connectors.base import CONTRACT_REVISION as CONNECTOR_CONTRACT_REVISION
from vector_trading.connectors.base import MIN_CONTRACT_REVISION as CONNECTOR_MIN_CONTRACT_REVISION
from vector_trading.connectors.base import Connector
from vector_trading.connectors.models import Constraints
from vector_trading.errors import ConfigError, DataError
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
    bars_frame,
)

if TYPE_CHECKING:
    from vector_trading.services.settings import Settings

__all__ = [
    "CATALOG_PATH",
    "CONNECTOR_CONTRACT_REVISION",
    "CONNECTOR_GROUP",
    "CONNECTOR_MIN_CONTRACT_REVISION",
    "DATASET_SCHEMA",
    "EXECUTION_CONTRACT_REVISION",
    "EXECUTION_GROUP",
    "FOLDER_OF_KIND",
    "FOLDER_PATTERN",
    "GROUP_OF_KIND",
    "JS_LIST_ITEM_FIELDS",
    "KINDS",
    "NAMESPACED_FOLDER_PATTERN",
    "PLUGINS_CHANGE_FIELDS",
    "PLUGINS_LIST_FIELDS",
    "PLUGINS_LIST_ITEM_FIELDS",
    "PLUGINS_LIST_ITEM_KINDS",
    "SOURCE_CONTRACT_REVISION",
    "SOURCE_GROUP",
    "SOURCE_MIN_CONTRACT_REVISION",
    "Bar",
    "Chunk",
    "Connector",
    "Constraints",
    "Decision",
    "DownloadRequest",
    "ExecutionAlgo",
    "Finish",
    "Http",
    "Kind",
    "Market",
    "ParentOrder",
    "ParentState",
    "Refuse",
    "Send",
    "Slice",
    "Snapshot",
    "Source",
    "StreamBar",
    "Wait",
    "append_bars",
    "supported_revisions",
]

Kind = Literal["source", "execution", "connector"]
KINDS: Final[tuple[Kind, ...]] = ("source", "execution", "connector")

#: The entry-point group of each kind (Spec 41 section 4). The last two are the groups that
#: ``connectors.registry.ENTRY_POINT_GROUP`` and ``services.execution.plugins.ENTRY_POINT_GROUP``
#: name; a test keeps the three in step.
SOURCE_GROUP: Final = "vector_trading.sources"
EXECUTION_GROUP: Final = "vector_trading.execution"
CONNECTOR_GROUP: Final = "vector_trading.connectors"
GROUP_OF_KIND: Final[dict[Kind, str]] = {
    "source": SOURCE_GROUP,
    "execution": EXECUTION_GROUP,
    "connector": CONNECTOR_GROUP,
}

#: The top folder of each kind in a community repository, and the ``--folder`` rule of
#: ``vth plugins install`` (Spec 37 section 4).
FOLDER_OF_KIND: Final[dict[Kind, str]] = {
    "source": "data",
    "execution": "execution",
    "connector": "broker",
}
FOLDER_PATTERN: Final = r"^(data|execution|broker)/[a-z0-9][a-z0-9-]*$"
#: The folder of a namespaced package, ``execution/kimnt93.ppo`` (Spec 37 section 4, CCR-37-14); the
#: installer takes it into use with the namespaced install (PLG-19), until then ``FOLDER_PATTERN``
#: is the ``--folder`` rule.
NAMESPACED_FOLDER_PATTERN: Final = r"^(data|execution|broker)/[a-z0-9][a-z0-9.-]*$"

#: Where the catalog of a default repository is: ``index.json`` at the repository root, the same
#: name in the repository of JS plugins and in the one of Python packages (Spec 41 section 15.1).
CATALOG_PATH: Final = "index.json"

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
)
PLUGINS_LIST_ITEM_KINDS: Final = ("connectors", "execution", "source")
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
EXECUTION_CONTRACT_REVISION: Final = EXEC_CONTRACT_REVISION


def supported_revisions(kind: Kind) -> tuple[int, int]:
    """The ``(lowest, highest)`` ``contract_revision`` this core accepts for ``kind``."""
    if kind == "source":
        return SOURCE_MIN_CONTRACT_REVISION, SOURCE_CONTRACT_REVISION
    if kind == "execution":
        return EXEC_CONTRACT_REVISION, EXEC_CONTRACT_REVISION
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
