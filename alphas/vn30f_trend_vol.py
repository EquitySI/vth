"""VN30 futures: follow the EMA trend, sized so the position carries a steady volatility."""

import math

from vector_trading import DataFrame, Series, register_alpha, ta


@register_alpha(
    name="vn30f_trend_vol",
    description="VN30F1M long when the fast EMA is above the slow EMA, short when below; "
    "size = target volatility / realized volatility",
    data={"instruments": ["VN30F1M"], "interval": "1d", "start": "2022-01-01"},
)
def vn30f_trend_vol(
    df: DataFrame,
    target: str = "VN30F1M",
    fast: int = 20,
    slow: int = 60,
    vol_window: int = 20,
    target_vol: float = 0.15,
    max_weight: float = 1.5,
) -> Series:
    close = df["close"]
    up = ta.ts_ema(close, span=fast) > ta.ts_ema(close, span=slow)

    # annualised realized volatility of daily returns (250 trading days a year)
    vol = close.pct_change(1).rolling(vol_window).std() * math.sqrt(250.0)
    size = (target_vol / vol).clip(0.0, max_weight)

    weight = ta.if_else(up, size, -size)
    return weight.where(df["symbol"] == target, 0.0)
