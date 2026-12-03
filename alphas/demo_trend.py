"""Demo: trend following, an EMA crossover on every symbol.

Long a symbol while its fast EMA is above its slow EMA, short while it is below. It holds for
weeks, so it trades little. Sweep ``fast_span`` and ``slow_span`` (``fast_span < slow_span``).
"""

from vector_trading import DataFrame, Series, register_alpha, ta


@register_alpha(name="demo_trend", description="Long above the slow EMA trend, short below it")
def demo_trend(df: DataFrame, fast_span: int = 20, slow_span: int = 60) -> Series:
    fast = ta.ts_ema(df["close"], span=fast_span)
    slow = ta.ts_ema(df["close"], span=slow_span)
    return (fast > slow) * 1.0 - (fast < slow) * 1.0
