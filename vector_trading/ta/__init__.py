"""Technical Analysis and Alpha Operator Package for VectorTrading."""

from typing import Callable, Dict, Any

from vector_trading.ta.ts import (
    ts_sma,
    ts_ema,
    ts_dema,
    ts_tema,
    ts_wma,
    ts_rsi,
    ts_macd,
    ts_bollinger,
    ts_atr,
    ts_donchian,
    ts_stoch,
    ts_roc,
    ts_zscore,
    ts_quantile,
    ts_supertrend,
)

from vector_trading.ta.cs import (
    cs_rank,
    cs_zscore,
    cs_demean,
    cs_scale,
    cs_top_bottom,
)

from vector_trading.ta.cdl import (
    cdl_doji,
    cdl_hammer,
    cdl_shooting_star,
    cdl_engulfing,
)

from vector_trading.ta.tf import (
    tf_log,
    tf_pct_change,
    tf_diff,
    tf_clip,
    tf_scale,
)

# Registry for custom TA indicators
CUSTOM_TA: Dict[str, Callable] = {}


def register_ta(name: str):
    """Decorator to register a custom technical indicator function."""
    def decorator(fn: Callable) -> Callable:
        CUSTOM_TA[name] = fn
        globals()[name] = fn
        return fn
    return decorator


__all__ = [
    # ts_*
    "ts_sma",
    "ts_ema",
    "ts_dema",
    "ts_tema",
    "ts_wma",
    "ts_rsi",
    "ts_macd",
    "ts_bollinger",
    "ts_atr",
    "ts_donchian",
    "ts_stoch",
    "ts_roc",
    "ts_zscore",
    "ts_quantile",
    "ts_supertrend",
    # cs_*
    "cs_rank",
    "cs_zscore",
    "cs_demean",
    "cs_scale",
    "cs_top_bottom",
    # cdl_*
    "cdl_doji",
    "cdl_hammer",
    "cdl_shooting_star",
    "cdl_engulfing",
    # tf_*
    "tf_log",
    "tf_pct_change",
    "tf_diff",
    "tf_clip",
    "tf_scale",
    # Hook
    "register_ta",
    "CUSTOM_TA",
]
