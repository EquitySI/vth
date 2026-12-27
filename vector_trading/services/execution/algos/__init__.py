"""The five built-in algorithms, registered by name (Spec 35 section 8)."""

from __future__ import annotations

from vector_trading.services.execution.algos.base import (
    EXEC_CONTRACT_REVISION,
    ExecutionAlgo,
    HistoryPlanner,
    history_planner,
)
from vector_trading.services.execution.algos.best_bid_ask import BestBidAskAlgo
from vector_trading.services.execution.algos.limit import LimitAlgo
from vector_trading.services.execution.algos.market import MarketAlgo
from vector_trading.services.execution.algos.twap import TwapAlgo
from vector_trading.services.execution.algos.vwap import VwapAlgo
from vector_trading.services.execution.errors import ExecutionParam

__all__ = [
    "BUILTIN_ALGOS",
    "EXEC_CONTRACT_REVISION",
    "ExecutionAlgo",
    "HistoryPlanner",
    "builtin_algos",
    "get_algo",
    "history_planner",
]

#: The reserved names; an external algorithm may not take one (Spec 35 section 12).

_BUILTINS: tuple[ExecutionAlgo, ...] = (
    MarketAlgo(),
    LimitAlgo(),
    BestBidAskAlgo(),
    TwapAlgo(),
    VwapAlgo(),
)

BUILTIN_ALGOS: dict[str, ExecutionAlgo] = {algo.name: algo for algo in _BUILTINS}


def builtin_algos() -> dict[str, ExecutionAlgo]:
    """A fresh mapping of the built-ins, sorted by name."""
    return dict(sorted(BUILTIN_ALGOS.items()))


def get_algo(name: str) -> ExecutionAlgo:
    """A built-in first, then an installed algorithm (Spec 35 section 12), else ``EXEC_PARAM``.

    A built-in name never reaches discovery, so a built-in run imports no package. A broken
    installed package is ``EXEC_PLUGIN`` from discovery, before any order.
    """
    algo = BUILTIN_ALGOS.get(name)
    if algo is not None:
        return algo
    from vector_trading.services.execution.plugins import discover_algos

    installed = discover_algos()
    algo = installed.get(name)
    if algo is None:
        known = sorted({*BUILTIN_ALGOS, *installed})
        from vector_trading.services.plugin_starter import refused

        unknown = ExecutionParam(
            f"algorithm '{name}' is not built in or installed. Known algorithms: "
            f"{', '.join(known)}.",
            details={"field": "algo", "value": name},
        )
        raise refused(unknown, "execution", name)  # names the plugin that serves it, if any does
    return algo
