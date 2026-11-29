"""Spec 11 section 5.3: cross-sectional selection.

Symbols failing the filter get ``null``, so they are never selected. When fewer than ``top_n``
symbols qualify, fewer are held. The pipeline gives each held symbol an equal weight.
"""

from vector_trading import DataFrame, Series, register_alpha, ta


@register_alpha("cs_momentum", description="Hold the top N symbols by return, above their EMA")
def cs_momentum(df: DataFrame, lookback: int = 20, ema_span: int = 50, top_n: int = 5) -> Series:
    trend_ok = df["close"] > ta.ts_ema(df["close"], span=ema_span)
    score = df["close"].pct_change(lookback).where(trend_ok)
    return ta.cs_top_n(score, n=top_n)
