"""Spec 11 section 5.6: a custom operator."""

from vector_trading import DataFrame, Series, register_alpha, register_ta, ta


@register_ta("ts_iqr")
def ts_iqr(x: Series, window: int = 30) -> Series:
    return x.rolling(window).quantile(0.75) - x.rolling(window).quantile(0.25)


@register_alpha("iqr_breakout", description="Long when price exceeds the median by k IQRs")
def iqr_breakout(df: DataFrame, window: int = 30, k: float = 1.0) -> Series:
    med = df["close"].rolling(window).median()
    return df["close"] > (med + k * ta.ts_iqr(df["close"], window=window)).shift(1)
