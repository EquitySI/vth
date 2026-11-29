"""Spec 11 section 5.7: blending alphas.

Each component is scaled to the same gross exposure before blending; otherwise the component
with the larger raw numbers dominates. ``combine_alphas({...})`` (Spec 10, section 7) does the
same without writing a file.
"""

from vector_trading import DataFrame, Series, get_alpha, register_alpha, ta


@register_alpha("blend_momentum_reversal", description="60% momentum selection, 40% reversal")
def blend_momentum_reversal(df: DataFrame, w_mom: float = 0.6, w_rev: float = 0.4) -> Series:
    mom = ta.cs_scale(get_alpha("cs_momentum").bind()(df) * 1.0)  # gross 1.0
    rev = ta.cs_scale(get_alpha("liquidity_reversal").bind()(df))  # gross 1.0
    return w_mom * mom + w_rev * rev
