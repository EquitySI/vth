"""Spec 11 section 5.1: single instrument, trend following.

Works on a one-symbol panel such as one Binance pair. Long-only on ``binance_spot``; its short
side needs a custom profile with ``allow_short: true``.
"""

from vector_trading import DataFrame, Series, register_alpha, ta


@register_alpha("trend_atr", description="EMA trend, only while volatility is expanding")
def trend_atr(
    df: DataFrame,
    fast_span: int = 10,
    slow_span: int = 30,
    atr_period: int = 14,
    atr_window: int = 20,
) -> Series:
    fast = ta.ts_ema(df["close"], span=fast_span)
    slow = ta.ts_ema(df["close"], span=slow_span)
    atr = ta.ts_atr(df["high"], df["low"], df["close"], period=atr_period)
    expanding = atr > ta.ts_sma(atr, window=atr_window)
    return ta.if_else(expanding, (fast > slow) * 1.0 - (fast < slow) * 1.0, 0.0)
