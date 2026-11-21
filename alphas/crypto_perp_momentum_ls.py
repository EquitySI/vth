"""Crypto perpetuals: long the strongest, short the weakest."""

from vector_trading import DataFrame, Series, register_alpha, ta


@register_alpha(
    name="crypto_perp_momentum_ls",
    description="Cross-sectional momentum on USDT perpetuals: long the top share by "
    "volatility-adjusted return, short the bottom share, rebalanced every bar",
    data={
        "instruments": [
            "BTCUSDT.PERP",
            "ETHUSDT.PERP",
            "BNBUSDT.PERP",
            "SOLUSDT.PERP",
            "XRPUSDT.PERP",
            "ADAUSDT.PERP",
            "DOGEUSDT.PERP",
            "LTCUSDT.PERP",
        ],
        "interval": "1d",
        "start": "2022-01-01",
    },
)
def crypto_perp_momentum_ls(
    df: DataFrame,
    lookback: int = 30,
    vol_window: int = 30,
    top_pct: float = 0.34,
    bottom_pct: float = 0.34,
) -> Series:
    close = df["close"]
    ret = close.pct_change(lookback)
    vol = close.pct_change(1).rolling(vol_window).std()

    # rank by return per unit of risk so a volatile coin does not win by being volatile
    score = ret / vol
    return ta.cs_top_bottom(score, top_pct=top_pct, bottom_pct=bottom_pct)
