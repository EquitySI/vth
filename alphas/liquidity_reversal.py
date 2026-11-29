"""Spec 11 section 5.4: cross-sectional long/short, dollar neutral.

Long illiquid recent losers, short liquid recent winners, with equal long and short value: the
book is dollar neutral, not beta neutral (equal long and short value does not remove market
beta). Needs a profile that allows short positions and ``position_mode: long_short_balanced``.
"""

from vector_trading import DataFrame, Series, register_alpha, ta


@register_alpha("liquidity_reversal", description="Long illiquid losers, short liquid winners")
def liquidity_reversal(df: DataFrame, amihud_window: int = 20, ret_window: int = 5) -> Series:
    illiq = ta.cs_zscore(ta.ts_amihud(df["close"], df["volume"], window=amihud_window))
    ret = ta.cs_zscore(df["close"].pct_change(ret_window))
    score = illiq - ret  # high = illiquid and recently down
    return ta.cs_scale(ta.cs_demean(score), target_gross=1.0)
