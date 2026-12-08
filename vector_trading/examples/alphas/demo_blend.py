"""Demo: the average of a momentum signal and a reversal signal.

The slow signal (momentum over ``lookback`` bars, skipping the last ``skip``) and the fast signal
(reversal over ``window`` bars) look at different horizons, so their errors differ. Averaging
them gives a smoother result than either alone.
"""

from vector_trading import DataFrame, Series, register_alpha, ta


@register_alpha(name="demo_blend", description="Momentum and reversal signals, averaged")
def demo_blend(df: DataFrame, lookback: int = 40, skip: int = 5, window: int = 3) -> Series:
    lagged = ta.ts_delay(df["close"], skip)
    slow_past = lagged.pct_change(lookback - skip)
    slow = ta.cs_top_bottom(slow_past, top_pct=0.25, bottom_pct=0.25) * 1.0
    recent = df["close"].pct_change(window)
    fast = ta.cs_top_bottom(recent, top_pct=0.25, bottom_pct=0.25) * -1.0
    return (slow + fast) * 0.5
