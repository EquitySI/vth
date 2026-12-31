"""The two built-in algorithms, ``market`` and ``limit``, by name (Spec 35 section 8). Every other
algorithm is an installed package (section 12)."""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

from vector_trading.services.execution.algos.base import (
    EXEC_CONTRACT_REVISION,
    EXEC_MAX_CONTRACT_REVISION,
    ExecutionAlgo,
    HistoryPlanner,
    SteppingAlgo,
    history_planner,
    needs_touch,
)
from vector_trading.services.execution.algos.limit import LimitAlgo
from vector_trading.services.execution.algos.market import MarketAlgo
from vector_trading.services.execution.errors import ExecutionParam

__all__ = [
    "BUILTIN_ALGOS",
    "CORE_NAMES",
    "EXEC_CONTRACT_REVISION",
    "EXEC_MAX_CONTRACT_REVISION",
    "OFFICIAL_PACKAGES",
    "ExecutionAlgo",
    "HistoryPlanner",
    "SteppingAlgo",
    "builtin_algos",
    "get_algo",
    "history_planner",
    "name_problem",
    "needs_touch",
]

_BUILTINS: tuple[ExecutionAlgo, ...] = (MarketAlgo(), LimitAlgo())

BUILTIN_ALGOS: dict[str, ExecutionAlgo] = {algo.name: algo for algo in _BUILTINS}


#: The names that stay in the core: no package may declare one (Spec 35 section 12).
CORE_NAMES = frozenset({"market", "limit"})
#: The names that the core had until they moved to a package, and the only package that may declare
#: each. This is the only copy of the table.
OFFICIAL_PACKAGES: Mapping[str, str] = MappingProxyType(
    {
        "best-bid-ask": "equitysi.best-bid-ask",
        "twap": "equitysi.twap",
        "vwap": "equitysi.vwap",
    }
)


def name_problem(name: str, package: str) -> str | None:
    """Why ``package`` may not declare the algorithm ``name``, or ``None``. Two distribution names
    are one when pip calls them one."""
    from vector_trading.extensions.ids import pip_key

    if name in CORE_NAMES:
        return "a built-in name; 'market' and 'limit' are reserved for the core"
    owner = OFFICIAL_PACKAGES.get(name)
    if owner is None or pip_key(owner) == pip_key(package):
        return None
    return f"a built-in name that belongs to the package '{owner}'"


def builtin_algos() -> dict[str, ExecutionAlgo]:
    """A fresh mapping of the built-ins, sorted by name."""
    return dict(sorted(BUILTIN_ALGOS.items()))


def get_algo(name: str) -> ExecutionAlgo:
    """A built-in first, then an installed algorithm (Spec 35 section 12), else ``EXEC_PARAM``.

    A built-in name never reaches discovery, so a built-in run imports no package. A name that a
    broken package claims, that two packages declare, or that nobody has while a package is broken
    is ``EXEC_PLUGIN`` before any order; every other installed algorithm runs. A name of
    ``OFFICIAL_PACKAGES`` whose package is not installed is ``EXEC_PARAM`` with the command that
    installs it, whatever other package is broken. No other algorithm ever stands in for it.
    """
    algo = BUILTIN_ALGOS.get(name)
    if algo is not None:
        return algo
    from vector_trading.services.execution.discovery import read_packages

    installed = read_packages()
    algo = installed.algos.get(name)
    if algo is None:
        blocked = installed.blocking(name)
        if blocked is not None:
            raise blocked
        known = sorted({*BUILTIN_ALGOS, *installed.algos})
        from vector_trading.services.plugin_starter import refused

        unknown = ExecutionParam(
            f"algorithm '{name}' is not built in or installed. Known algorithms: "
            f"{', '.join(known)}.",
            details={"field": "algo", "value": name},
        )
        raise refused(unknown, "execution", name)  # names the plugin that serves it, if any does
    return algo
