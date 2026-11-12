"""Sample Cross-Sectional Momentum Alpha Strategy."""

from vector_trading import DataFrame, Series, register_alpha, ta


@register_alpha(
    name="sample_momentum",
    description="Cross-sectional momentum filtered by 50-day EMA trend and RSI",
)
def sample_momentum(
    df: DataFrame,
    lookback: int = 20,
    ema_span: int = 50,
    rsi_max: float = 70.0,
    top_pct: float = 0.20,
) -> Series:
    # 1. Trend Filter: close > 50-day EMA
    trend = df["close"] > ta.ts_ema(df["close"], span=ema_span)

    # 2. Overbought Filter: RSI < 70
    rsi = ta.ts_rsi(df["close"], period=14)
    not_overbought = rsi < rsi_max

    # 3. 20-bar percentage momentum
    mom = df["close"].pct_change(lookback)

    # 4. Cross-sectional ranking across assets
    ranks = ta.cs_rank(mom)

    # 5. Buy top quantile if trend is valid
    long_condition = (ranks >= (1.0 - top_pct)) & trend & not_overbought
    return long_condition * 1.0
