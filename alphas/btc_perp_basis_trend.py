"""Bitcoin perpetual: trend, stood down when the perpetual is crowded against spot."""

from vector_trading import DataFrame, Series, register_alpha, ta


@register_alpha(
    name="btc_perp_basis_trend",
    description="Trade BTCUSDT.PERP with the EMA trend, but go flat when the perpetual's premium "
    "to spot is extreme in the direction of the trade (a crowded, leveraged move)",
    data={
        "instruments": ["BTCUSDT.PERP", "BTCUSDT"],
        "interval": "1d",
        "align_to": "BTCUSDT.PERP",
        "start": "2022-01-01",
    },
)
def btc_perp_basis_trend(
    df: DataFrame,
    target: str = "BTCUSDT.PERP",
    spot: str = "BTCUSDT",
    fast: int = 20,
    slow: int = 60,
    z_window: int = 30,
    crowd_z: float = 2.0,
    weight: float = 1.0,
) -> Series:
    close = df["close"]
    up = ta.ts_ema(close, span=fast) > ta.ts_ema(close, span=slow)

    # premium of the perpetual over spot, as a z-score of its own recent history
    premium = close / ta.ref(close, symbol=spot) - 1.0
    crowd = ta.ts_zscore(premium, window=z_window)

    crowded_long = up & (crowd > crowd_z)
    crowded_short = ~up & (crowd < -crowd_z)
    side = ta.if_else(up, 1.0, -1.0)
    held = ta.if_else(crowded_long | crowded_short, 0.0, side * weight)
    return held.where(df["symbol"] == target, 0.0)
