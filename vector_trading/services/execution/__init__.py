"""The execution engine of Spec 35: pure algorithms, one runtime, one journal.

Everything money-related stays in the connector service; this package only schedules. The
runtime is the sole holder of a service, a clock and a sleeper; an algorithm is pure.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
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

#: Public name -> the module under ``vector_trading`` that defines it. A name is imported on its
#: first use, so importing ``execution.models`` (or this package) does not run ``runtime``, the
#: plugins, the journal or the connectors.
_LAZY: dict[str, str] = {
    "BUILTIN_ALGOS": "services.execution.algos",
    "Bar": "services.execution.models",
    "Child": "services.execution.models",
    "ChildState": "services.execution.models",
    "CoreSource": "services.execution.source",
    "Decision": "services.execution.models",
    "EXEC_CONTRACT_REVISION": "services.execution.algos",
    "ExecJournal": "services.execution.journal",
    "ExecutionAlgo": "services.execution.algos",
    "ExecutionError": "services.execution.errors",
    "ExecutionNoProfile": "services.execution.errors",
    "ExecutionNoQuote": "services.execution.errors",
    "ExecutionParam": "services.execution.errors",
    "ExecutionParentConflict": "services.execution.errors",
    "ExecutionPluginError": "services.execution.errors",
    "ExecutionRuntime": "services.execution.runtime",
    "ExecutionSliceTooSmall": "services.execution.errors",
    "ExecutionUnfilled": "services.execution.errors",
    "FakeClock": "services.execution.testing",
    "Finish": "services.execution.models",
    "History": "services.execution.models",
    "HistoryPlanner": "services.execution.algos",
    "MarketSource": "services.execution.source",
    "OrderType": "connectors.models",
    "ParentOrder": "services.execution.models",
    "ParentState": "services.execution.models",
    "PriceRule": "services.execution.models",
    "Refuse": "services.execution.models",
    "ScriptedSource": "services.execution.testing",
    "Send": "services.execution.models",
    "Slice": "services.execution.models",
    "Snapshot": "services.execution.models",
    "TimeInForce": "connectors.models",
    "Wait": "services.execution.models",
    "Window": "services.execution.models",
    "builtin_algos": "services.execution.algos",
    "ceil_to_step": "services.execution.plan",
    "content_hash": "services.execution.plan",
    "discover_algos": "services.execution.plugins",
    "floor_to_step": "services.execution.plan",
    "get_algo": "services.execution.algos",
    "history_planner": "services.execution.algos",
    "iso_z": "services.execution.models",
    "journal_path": "services.execution.journal",
    "largest_workable_n": "services.execution.plan",
    "lint_algo": "services.execution.plugins",
    "quantize_tick": "services.execution.plan",
    "run_algo": "services.execution.testing",
}


def __getattr__(name: str) -> Any:
    module = _LAZY.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(f"vector_trading.{module}"), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted({*globals(), *_LAZY})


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
