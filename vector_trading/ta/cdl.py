"""Candlestick Pattern Recognition Classifiers (ta.cdl_*)."""

from typing import Union
import polars as pl
from vector_trading.core.series import Series


def _ensure_series(data: Union[Series, pl.Series, list]) -> Series:
    if isinstance(data, Series):
        return data
    return Series(data)


def cdl_doji(open: Series, high: Series, low: Series, close: Series, threshold: float = 0.1) -> Series:
    """Doji pattern detector (body <= threshold * range).
    
    Returns 1.0 where Doji occurs, 0.0 otherwise.
    """
    o = _ensure_series(open)
    h = _ensure_series(high)
    l = _ensure_series(low)
    c = _ensure_series(close)

    body = (c - o).abs()
    hl_range = h - l
    is_doji = (body / (hl_range + 1e-12)) <= threshold
    return is_doji * 1.0


def cdl_hammer(open: Series, high: Series, low: Series, close: Series) -> Series:
    """Hammer pattern (small body near the high, long lower shadow)."""
    o = _ensure_series(open)
    h = _ensure_series(high)
    l = _ensure_series(low)
    c = _ensure_series(close)

    body = (c - o).abs()
    hl_range = h - l
    lower_shadow = ((o < c) * o + (o >= c) * c) - l
    upper_shadow = h - ((o > c) * o + (o <= c) * c)

    cond = (lower_shadow >= 2.0 * body) & (upper_shadow <= 0.2 * hl_range)
    return cond * 1.0


def cdl_shooting_star(open: Series, high: Series, low: Series, close: Series) -> Series:
    """Shooting Star pattern (small body near the low, long upper shadow)."""
    o = _ensure_series(open)
    h = _ensure_series(high)
    l = _ensure_series(low)
    c = _ensure_series(close)

    body = (c - o).abs()
    hl_range = h - l
    lower_shadow = ((o < c) * o + (o >= c) * c) - l
    upper_shadow = h - ((o > c) * o + (o <= c) * c)

    cond = (upper_shadow >= 2.0 * body) & (lower_shadow <= 0.2 * hl_range)
    return cond * 1.0


def cdl_engulfing(open: Series, high: Series, low: Series, close: Series) -> Series:
    """Engulfing pattern (+1.0 Bullish Engulfing, -1.0 Bearish Engulfing)."""
    o = _ensure_series(open)
    c = _ensure_series(close)

    prev_o = o.shift(1)
    prev_c = c.shift(1)

    bull_engulf = (prev_c < prev_o) & (c > o) & (c >= prev_o) & (o <= prev_c)
    bear_engulf = (prev_c > prev_o) & (c < o) & (c <= prev_o) & (o >= prev_c)

    return (bull_engulf * 1.0) + (bear_engulf * -1.0)
