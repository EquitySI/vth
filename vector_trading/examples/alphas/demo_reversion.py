"""Demo: short-term reversal, long the recent losers and short the recent winners.

Fades the return of the last ``window`` bars across the symbols: the symbols that moved most
come back. It trades often, so its fees matter. Sweep ``window``: a few bars earn, and the edge
fades as the window grows.
"""

from vector_trading import DataFrame, Series, register_alpha, ta


@register_alpha(
    name="demo_reversion",
    description="Fade the last few days: long the losers, short the winners",
)
def demo_reversion(df: DataFrame, window: int = 3, top_pct: float = 0.25) -> Series:
    recent = df["close"].pct_change(window)
    return ta.cs_top_bottom(recent, top_pct=top_pct, bottom_pct=top_pct) * -1.0
