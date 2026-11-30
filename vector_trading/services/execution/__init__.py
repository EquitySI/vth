"""The execution engine of Spec 35: pure algorithms, one runtime, one journal.

Everything money-related stays in the connector service; this package only schedules. The
runtime is the sole holder of a service, a clock and a sleeper; an algorithm is pure.
"""

from __future__ import annotations

from vector_trading.connectors.models import OrderType, TimeInForce
from vector_trading.services.execution.algos import (
    BUILTIN_ALGOS,
    EXEC_CONTRACT_REVISION,
    ExecutionAlgo,
    HistoryPlanner,
    builtin_algos,
    get_algo,
    history_planner,
)
from vector_trading.services.execution.errors import (
    ExecutionError,
    ExecutionNoProfile,
    ExecutionNoQuote,
    ExecutionParam,
    ExecutionParentConflict,
    ExecutionPluginError,
    ExecutionSliceTooSmall,
    ExecutionUnfilled,
)
from vector_trading.services.execution.journal import ExecJournal, journal_path
from vector_trading.services.execution.models import (
    Bar,
    Child,
    ChildState,
    Decision,
    Finish,
    History,
    ParentOrder,
    ParentState,
    PriceRule,
    Refuse,
    Send,
    Slice,
    Snapshot,
    Wait,
    Window,
    iso_z,
)
from vector_trading.services.execution.plan import (
    ceil_to_step,
    content_hash,
    floor_to_step,
    largest_workable_n,
    quantize_tick,
)
from vector_trading.services.execution.plugins import discover_algos, lint_algo
from vector_trading.services.execution.runtime import ExecutionRuntime
from vector_trading.services.execution.source import CoreSource, MarketSource
from vector_trading.services.execution.testing import FakeClock, ScriptedSource, run_algo

__all__ = [
    "BUILTIN_ALGOS",
    "EXEC_CONTRACT_REVISION",
    "Bar",
    "Child",
    "ChildState",
    "CoreSource",
    "Decision",
    "ExecJournal",
    "ExecutionAlgo",
    "ExecutionError",
    "ExecutionNoProfile",
    "ExecutionNoQuote",
    "ExecutionParam",
    "ExecutionParentConflict",
    "ExecutionPluginError",
    "ExecutionRuntime",
    "ExecutionSliceTooSmall",
    "ExecutionUnfilled",
    "FakeClock",
    "Finish",
    "History",
    "HistoryPlanner",
    "MarketSource",
    "OrderType",
    "ParentOrder",
    "ParentState",
    "PriceRule",
    "Refuse",
    "ScriptedSource",
    "Send",
    "Slice",
    "Snapshot",
    "TimeInForce",
    "Wait",
    "Window",
    "builtin_algos",
    "ceil_to_step",
    "content_hash",
    "discover_algos",
    "floor_to_step",
    "get_algo",
    "history_planner",
    "iso_z",
    "journal_path",
    "largest_workable_n",
    "lint_algo",
    "quantize_tick",
    "run_algo",
]
