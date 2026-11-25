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
    """The built-in algorithm ``name``, or ``EXEC_PARAM`` naming the available ones."""
    algo = BUILTIN_ALGOS.get(name)
    if algo is None:
        raise ExecutionParam(
            f"algorithm '{name}' is not built in. Known algorithms: "
            f"{', '.join(sorted(BUILTIN_ALGOS))}.",
            details={"field": "algo", "value": name},
        )
    return algo
