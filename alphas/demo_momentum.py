"""Demo: cross-sectional momentum, long the winners and short the losers.

Ranks the symbols by their return over ``lookback`` bars, leaving out the last ``skip`` bars:
the newest bars carry the fast gap that reverts, which would make the signal lose. Goes long the
top ``top_pct`` and short the bottom ``top_pct`` (a profile that allows shorting, such as
``sim_perp_example``). Sweep ``lookback``: a short one fails, a long one earns.
"""

from vector_trading import DataFrame, Series, register_alpha, ta


@register_alpha(
    name="demo_momentum", description="Long the top and short the bottom by past return"
)
def demo_momentum(
    df: DataFrame, lookback: int = 40, skip: int = 5, top_pct: float = 0.25
) -> Series:
    lagged = ta.ts_delay(df["close"], skip)
    past = lagged.pct_change(lookback - skip)
    return ta.cs_top_bottom(past, top_pct=top_pct, bottom_pct=top_pct) * 1.0
