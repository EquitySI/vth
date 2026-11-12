"""VN30F Trend Following with Volatility Expansion Alpha Strategy."""

from vector_trading import DataFrame, Series, register_alpha, ta


@register_alpha(
    name="vn30f_trend_atr",
    description="Trend following on VN30F Futures modulated by ATR volatility expansion",
)
def alpha_vn30f_trend_atr(
    df: DataFrame,
    fast_span: int = 10,
    slow_span: int = 30,
    atr_period: int = 14,
) -> Series:
    fast_ema = ta.ts_ema(df["close"], span=fast_span)
    slow_ema = ta.ts_ema(df["close"], span=slow_span)
    atr = ta.ts_atr(df["high"], df["low"], df["close"], period=atr_period)
    atr_baseline = ta.ts_sma(atr, window=20)

    vol_expanding = atr > atr_baseline
    trend_bull = fast_ema > slow_ema
    trend_bear = fast_ema < slow_ema

    # Returns +1.0 for Long, -1.0 for Short
    return (trend_bull & vol_expanding) * 1.0 + (trend_bear & vol_expanding) * -1.0
