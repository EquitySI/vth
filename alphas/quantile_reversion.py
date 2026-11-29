"""Spec 11 section 5.2: single instrument, entry and exit with a latch.

Shows how to hold a position between an entry signal and an exit signal.
"""

from vector_trading import DataFrame, Series, register_alpha, ta


@register_alpha(
    "quantile_reversion", description="Buy deep dips, hold until the median is regained"
)
def quantile_reversion(df: DataFrame, window: int = 30, depth: float = 1.0) -> Series:
    close = df["close"]
    q20 = close.rolling(window).quantile(0.20)
    q50 = close.rolling(window).quantile(0.50)
    iqr = close.rolling(window).quantile(0.75) - close.rolling(window).quantile(0.25)
    entry = close < (q20 - depth * iqr).shift(1)  # compare with levels known one bar earlier
    exit_ = close >= q50
    return ta.ts_latch(entry, exit_)  # True while holding
