"""sgvffd: time-series momentum filtered by a trend."""

from vector_trading import DataFrame, Series, register_alpha, ta


@register_alpha(name="sgvffd", description="Buy what rose, if the trend is up")
def sgvffd(df: DataFrame, lookback: int = 20, trend_span: int = 50) -> Series:
    momentum = df["close"].pct_change(lookback)
    trend = df["close"] > ta.ts_ema(df["close"], span=trend_span)
    return ((momentum > 0) & trend) * 1.0
