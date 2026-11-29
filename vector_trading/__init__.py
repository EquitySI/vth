"""Vector Trading Harness: a bar-based strategy research and backtesting framework.

The table engine, the technical-analysis operators and the simulated broker are Rust (the
extension module ``vector_trading._core``, built on the Polars crate). Python is the alpha code,
the application services and the HTTP server. See ``specs/25`` and ``specs/26``.
"""

from vector_trading import _core
from vector_trading import errors as errors
from vector_trading import ta as ta
from vector_trading.host import (
    discover_alphas,
    evaluate,
    get_alpha,
    list_alphas,
    load_file,
    register_alpha,
)
from vector_trading.host.combine import combine_alphas
from vector_trading.ta import register_ta
from vector_trading.version import __version__

Series = _core.Series
DataFrame = _core.DataFrame
MarketProfile = _core.MarketProfile
RiskConfig = _core.RiskConfig
BacktestConfig = _core.BacktestConfig
BacktestResult = _core.BacktestResult
CancelToken = _core.CancelToken
simulate = _core.simulate
target_context = _core.target_context

__all__ = [
    "BacktestConfig",
    "BacktestResult",
    "CancelToken",
    "DataFrame",
    "MarketProfile",
    "RiskConfig",
    "Series",
    "__version__",
    "combine_alphas",
    "discover_alphas",
    "errors",
    "evaluate",
    "get_alpha",
    "list_alphas",
    "load_file",
    "register_alpha",
    "register_ta",
    "simulate",
    "ta",
    "target_context",
]
