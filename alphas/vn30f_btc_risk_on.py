"""VN30 futures with Bitcoin as a global risk-appetite gauge."""

from vector_trading import DataFrame, Series, register_alpha, ta


@register_alpha(
    name="vn30f_btc_risk_on",
    description="Long VN30F1M when the VN30 index and Bitcoin both trend up, short when both "
    "trend down; flat when they disagree",
    data={
        "instruments": ["VN30F1M", "VN30", "BTCUSDT"],
        "interval": "1d",
        "align_to": "VN30F1M",
        "start": "2022-01-01",
    },
)
def vn30f_btc_risk_on(
    df: DataFrame,
    target: str = "VN30F1M",
    index: str = "VN30",
    gauge: str = "BTCUSDT",
    index_span: int = 50,
    gauge_window: int = 20,
    gauge_z: float = 0.0,
) -> Series:
    close = df["close"]

    index_close = ta.ref(close, symbol=index)
    index_up = index_close > ta.ts_ema(index_close, span=index_span)

    # Bitcoin trades every day and is stamped on the futures' bar ends with its latest closed bar
    gauge_ret = ta.ref(close, symbol=gauge).pct_change(gauge_window)
    gauge_strength = ta.ts_zscore(gauge_ret, window=120)

    risk_on = index_up & (gauge_strength > gauge_z)
    risk_off = ~index_up & (gauge_strength < -gauge_z)

    weight = risk_on * 1.0 - risk_off * 1.0
    return weight.where(df["symbol"] == target, 0.0)
