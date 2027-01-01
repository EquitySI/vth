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
        EXEC_MAX_CONTRACT_REVISION,
        ExecutionAlgo,
        HistoryPlanner,
        SteppingAlgo,
        builtin_algos,
        get_algo,
        history_planner,
    )
    from vector_trading.services.execution.algos.common import (
        check_parent,
        grid,
        parse_options,
        resolve_standard,
        slice_too_small,
        standard_slices,
        uniform_weights,
        vwap_slices,
    )
    from vector_trading.services.execution.algos.pace import follow
    from vector_trading.services.execution.discovery import algo_problems, discover_algos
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
        Constraints,
        Decision,
        Finish,
        History,
        ParentOrder,
        ParentState,
        PriceRule,
        Refuse,
        Send,
        Side,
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
    from vector_trading.services.execution.plugins import lint_algo
    from vector_trading.services.execution.runtime import ExecutionRuntime
    from vector_trading.services.execution.source import CoreSource, MarketSource
    from vector_trading.services.execution.step_check import (
        OpenOrder,
        Place,
        Step,
        StepView,
        TakeBack,
    )
    from vector_trading.services.execution.testing import FakeClock, ScriptedSource, run_algo

#: Public name -> the module under ``vector_trading`` that defines it. A name is imported on its
#: first use, so importing ``execution.models`` (or this package) does not run ``runtime``, the
#: plugins, the journal or the connectors.
_LAZY: dict[str, str] = {
    "BUILTIN_ALGOS": "services.execution.algos",
    "Bar": "services.execution.models",
    "Child": "services.execution.models",
    "ChildState": "services.execution.models",
    "Constraints": "services.execution.models",
    "CoreSource": "services.execution.source",
    "Decision": "services.execution.models",
    "EXEC_CONTRACT_REVISION": "services.execution.algos",
    "EXEC_MAX_CONTRACT_REVISION": "services.execution.algos",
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
    "OpenOrder": "services.execution.step_check",
    "OrderType": "connectors.models",
    "ParentOrder": "services.execution.models",
    "ParentState": "services.execution.models",
    "Place": "services.execution.step_check",
    "PriceRule": "services.execution.models",
    "Refuse": "services.execution.models",
    "ScriptedSource": "services.execution.testing",
    "Send": "services.execution.models",
    "Side": "services.execution.models",
    "Slice": "services.execution.models",
    "Snapshot": "services.execution.models",
    "Step": "services.execution.step_check",
    "StepView": "services.execution.step_check",
    "SteppingAlgo": "services.execution.algos",
    "TakeBack": "services.execution.step_check",
    "TimeInForce": "connectors.models",
    "Wait": "services.execution.models",
    "Window": "services.execution.models",
    "algo_problems": "services.execution.discovery",
    "builtin_algos": "services.execution.algos",
    "ceil_to_step": "services.execution.plan",
    "check_parent": "services.execution.algos.common",
    "content_hash": "services.execution.plan",
    "discover_algos": "services.execution.discovery",
    "floor_to_step": "services.execution.plan",
    "follow": "services.execution.algos.pace",
    "get_algo": "services.execution.algos",
    "grid": "services.execution.algos.common",
    "history_planner": "services.execution.algos",
    "iso_z": "services.execution.models",
    "journal_path": "services.execution.journal",
    "largest_workable_n": "services.execution.plan",
    "lint_algo": "services.execution.plugins",
    "parse_options": "services.execution.algos.common",
    "quantize_tick": "services.execution.plan",
    "resolve_standard": "services.execution.algos.common",
    "run_algo": "services.execution.testing",
    "slice_too_small": "services.execution.algos.common",
    "standard_slices": "services.execution.algos.common",
    "uniform_weights": "services.execution.algos.common",
    "vwap_slices": "services.execution.algos.common",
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
    "EXEC_MAX_CONTRACT_REVISION",
    "Bar",
    "Child",
    "ChildState",
    "Constraints",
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
    "OpenOrder",
    "OrderType",
    "ParentOrder",
    "ParentState",
    "Place",
    "PriceRule",
    "Refuse",
    "ScriptedSource",
    "Send",
    "Side",
    "Slice",
    "Snapshot",
    "Step",
    "StepView",
    "SteppingAlgo",
    "TakeBack",
    "TimeInForce",
    "Wait",
    "Window",
    "algo_problems",
    "builtin_algos",
    "ceil_to_step",
    "check_parent",
    "content_hash",
    "discover_algos",
    "floor_to_step",
    "follow",
    "get_algo",
    "grid",
    "history_planner",
    "iso_z",
    "journal_path",
    "largest_workable_n",
    "lint_algo",
    "parse_options",
    "quantize_tick",
    "resolve_standard",
    "run_algo",
    "slice_too_small",
    "standard_slices",
    "uniform_weights",
    "vwap_slices",
]
