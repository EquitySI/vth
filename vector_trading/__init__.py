"""Vector Trading Harness: a bar-based strategy research and backtesting framework.

The table engine, the technical-analysis operators and the simulated broker are Rust (the
extension module ``vector_trading._core``, built on the Polars crate). Python is the alpha code,
the application services and the HTTP server. See ``specs/25`` and ``specs/26``.

``__all__`` is the public API of Spec 03 section 8. The names that run the services
(``load_data``, ``backtest``, ``SnapshotStore``, ...) live in ``vector_trading.api`` and are
imported on first use, so ``import vector_trading`` loads no service.
"""

from typing import TYPE_CHECKING as _TYPE_CHECKING
from typing import Any as _Any

from vector_trading import _core
from vector_trading import errors as errors
from vector_trading import ta as ta
from vector_trading.host import (
    discover_alphas,
    get_alpha,
    list_alphas,
    register_alpha,
)
from vector_trading.host.combine import combine_alphas
from vector_trading.ta import register_ta
from vector_trading.version import __version__

if _TYPE_CHECKING:
    from vector_trading.api import (
        BacktestEngine,
        CheckReport,
        ComparisonResult,
        OptimizationResult,
        SnapshotStore,
        backtest,
        check_alpha,
        compare,
        get_profile,
        list_profiles,
        load_data,
        load_profile_file,
        optimize,
    )

Series = _core.Series
DataFrame = _core.DataFrame
MarketProfile = _core.MarketProfile
RiskConfig = _core.RiskConfig
BacktestConfig = _core.BacktestConfig
BacktestResult = _core.BacktestResult
target_context = _core.target_context

#: The names of ``vector_trading.api``, imported on first use.
_API = (
    "BacktestEngine",
    "CheckReport",
    "ComparisonResult",
    "OptimizationResult",
    "SnapshotStore",
    "backtest",
    "check_alpha",
    "compare",
    "get_profile",
    "list_profiles",
    "load_data",
    "load_profile_file",
    "optimize",
)


def __getattr__(name: str) -> _Any:
    if name in _API:
        from vector_trading import api

        value = getattr(api, name)
        globals()[name] = value
        return value
    raise AttributeError(f"module 'vector_trading' has no attribute '{name}'")


def __dir__() -> list[str]:
    return sorted({*globals(), *_API})


__all__ = [
    "BacktestConfig",
    "BacktestEngine",
    "BacktestResult",
    "CheckReport",
    "ComparisonResult",
    "DataFrame",
    "MarketProfile",
    "OptimizationResult",
    "RiskConfig",
    "Series",
    "SnapshotStore",
    "__version__",
    "backtest",
    "check_alpha",
    "combine_alphas",
    "compare",
    "discover_alphas",
    "errors",
    "get_alpha",
    "get_profile",
    "list_alphas",
    "list_profiles",
    "load_data",
    "load_profile_file",
    "optimize",
    "register_alpha",
    "register_ta",
    "ta",
    "target_context",
]
