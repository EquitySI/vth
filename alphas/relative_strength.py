"""Spec 11 section 5.5: reading another instrument.

Shows ``ta.ref``: a relative-strength filter against a benchmark symbol in the same panel.
"""

from vector_trading import DataFrame, Series, register_alpha, ta


@register_alpha("relative_strength", description="Hold symbols that beat the benchmark symbol")
def relative_strength(
    df: DataFrame, benchmark: str = "VNINDEX", window: int = 60, top_pct: float = 0.20
) -> Series:
    ret = df["close"].pct_change(window)
    bench = ta.ref(ret, symbol=benchmark)  # benchmark return on every row
    excess = (ret - bench).where(df["symbol"] != benchmark)
    return ta.cs_rank(excess) >= 1.0 - top_pct
