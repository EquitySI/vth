"""Vector Trading Harness: a bar-based strategy research and backtesting framework.

The table engine, the technical-analysis operators and the simulated broker are Rust (the
extension module ``vector_trading._core``, built on the Polars crate). Python is the alpha code,
the application services and the HTTP server. See ``specs/25`` and ``specs/26``.

``__all__`` is the public API of Spec 03 section 8. Every name but ``__version__`` is imported on
first use: the engine names from ``vector_trading._core``, the alpha names from
``vector_trading.host`` and ``vector_trading.ta``, and the names that run the services
(``load_data``, ``backtest``, ``SnapshotStore``, ...) from ``vector_trading.api``, so
``import vector_trading`` loads neither the engine nor a service.
"""

from typing import TYPE_CHECKING as _TYPE_CHECKING
from typing import Any as _Any

from vector_trading.version import __version__

if _TYPE_CHECKING:
    from vector_trading import errors as errors
    from vector_trading import ta as ta
    from vector_trading._core import (
        BacktestConfig,
        BacktestResult,
        DataFrame,
        MarketProfile,
        RiskConfig,
        Series,
        target_context,
    )
    from vector_trading.api import (
        BacktestEngine,
        CheckReport,
        ComparisonResult,
        OptimizationResult,
        Page,
        RunRecord,
        SnapshotStore,
        StepRecord,
        backtest,
        backtest_book,
        check_alpha,
        compare,
        get_profile,
        list_profiles,
        load_data,
        load_profile_file,
        optimize,
    )
    from vector_trading.host import (
        discover_alphas,
        get_alpha,
        list_alphas,
        register_alpha,
    )
    from vector_trading.host.combine import combine_alphas
    from vector_trading.ta import register_ta

#: Public name -> (the module that holds it, its name there, or "" for the module itself),
#: imported on first use.
_LAZY: dict[str, tuple[str, str]] = {
    "errors": ("vector_trading.errors", ""),
    "ta": ("vector_trading.ta", ""),
    "Series": ("vector_trading._core", "Series"),
    "DataFrame": ("vector_trading._core", "DataFrame"),
    "MarketProfile": ("vector_trading._core", "MarketProfile"),
    "RiskConfig": ("vector_trading._core", "RiskConfig"),
    "BacktestConfig": ("vector_trading._core", "BacktestConfig"),
    "BacktestResult": ("vector_trading._core", "BacktestResult"),
    "target_context": ("vector_trading._core", "target_context"),
    "discover_alphas": ("vector_trading.host", "discover_alphas"),
    "get_alpha": ("vector_trading.host", "get_alpha"),
    "list_alphas": ("vector_trading.host", "list_alphas"),
    "register_alpha": ("vector_trading.host", "register_alpha"),
    "combine_alphas": ("vector_trading.host.combine", "combine_alphas"),
    "register_ta": ("vector_trading.ta", "register_ta"),
    **{
        name: ("vector_trading.api", name)
        for name in (
            "BacktestEngine",
            "CheckReport",
            "ComparisonResult",
            "OptimizationResult",
            "Page",
            "RunRecord",
            "SnapshotStore",
            "StepRecord",
            "backtest",
            "backtest_book",
            "check_alpha",
            "compare",
            "get_profile",
            "list_profiles",
            "load_data",
            "load_profile_file",
            "optimize",
        )
    },
}


def __getattr__(name: str) -> _Any:
    found = _LAZY.get(name)
    if found is None:
        raise AttributeError(f"module 'vector_trading' has no attribute '{name}'")
    import importlib

    module_name, attribute = found
    module = importlib.import_module(module_name)
    value = getattr(module, attribute) if attribute else module
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted({*globals(), *_LAZY})


__all__ = [
    "BacktestConfig",
    "BacktestEngine",
    "BacktestResult",
    "CheckReport",
    "ComparisonResult",
    "DataFrame",
    "MarketProfile",
    "OptimizationResult",
    "Page",
    "RiskConfig",
    "RunRecord",
    "Series",
    "SnapshotStore",
    "StepRecord",
    "__version__",
    "backtest",
    "backtest_book",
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
