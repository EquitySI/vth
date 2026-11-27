"""Generated from the Rust operator registry; do not edit (see ta/stubs.py)."""

from collections.abc import Callable
from typing import Any

from vector_trading._core import Series

__all__: list[str]

def list_operators(tier: int | None = None) -> list[dict[str, Any]]: ...
def register_ta(name: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]: ...
def clear_custom() -> None: ...

def cdl_3blackcrows(open: Series, high: Series, low: Series, close: Series) -> Series:
    """Three Black Crows pattern (-100 or 0).

    Kind: cdl, memory: finite, tier: 2.
    Returns: 3blackcrows.
    """
    ...

def cdl_3whitesoldiers(open: Series, high: Series, low: Series, close: Series) -> Series:
    """Three Advancing White Soldiers pattern (+100 or 0).

    Kind: cdl, memory: finite, tier: 2.
    Returns: 3whitesoldiers.
    """
    ...

def cdl_darkcloudcover(open: Series, high: Series, low: Series, close: Series) -> Series:
    """Dark Cloud Cover pattern (bearish reversal into prior long white body). Returns -100 or 0.

    Kind: cdl, memory: finite, tier: 2.
    Returns: darkcloudcover.
    """
    ...

def cdl_doji(open: Series, high: Series, low: Series, close: Series) -> Series:
    """Doji pattern detector (body <= 0.1 * 10-bar average range).

Returns +100 where Doji occurs, 0 otherwise.

    Kind: cdl, memory: finite, tier: 2.
    Returns: doji.
    """
    ...

def cdl_engulfing(open: Series, high: Series, low: Series, close: Series) -> Series:
    """Engulfing pattern (+100 Bullish Engulfing, -100 Bearish Engulfing, 0 otherwise).

    Kind: cdl, memory: finite, tier: 2.
    Returns: engulfing.
    """
    ...

def cdl_eveningstar(open: Series, high: Series, low: Series, close: Series) -> Series:
    """Evening Star pattern (3-candle bearish reversal). Returns -100 or 0.

    Kind: cdl, memory: finite, tier: 2.
    Returns: eveningstar.
    """
    ...

def cdl_hammer(open: Series, high: Series, low: Series, close: Series) -> Series:
    """Hammer pattern (small body, long lower shadow, very short upper shadow).

Returns +100 when Hammer occurs, 0 otherwise.

    Kind: cdl, memory: finite, tier: 2.
    Returns: hammer.
    """
    ...

def cdl_hangingman(open: Series, high: Series, low: Series, close: Series) -> Series:
    """Hanging Man pattern (small body near top of range after an uptrend).

Returns -100 when Hanging Man occurs, 0 otherwise.

    Kind: cdl, memory: finite, tier: 2.
    Returns: hangingman.
    """
    ...

def cdl_harami(open: Series, high: Series, low: Series, close: Series) -> Series:
    """Harami pattern (+100 Bullish Harami, -100 Bearish Harami, 0 otherwise).

    Kind: cdl, memory: finite, tier: 2.
    Returns: harami.
    """
    ...

def cdl_invertedhammer(open: Series, high: Series, low: Series, close: Series) -> Series:
    """Inverted Hammer pattern (small body, long upper shadow, gap below prior body).

Returns +100 when Inverted Hammer occurs, 0 otherwise.

    Kind: cdl, memory: finite, tier: 2.
    Returns: invertedhammer.
    """
    ...

def cdl_marubozu(open: Series, high: Series, low: Series, close: Series) -> Series:
    """Marubozu pattern (long body with very short shadows). Returns +100 or -100.

    Kind: cdl, memory: finite, tier: 2.
    Returns: marubozu.
    """
    ...

def cdl_morningstar(open: Series, high: Series, low: Series, close: Series) -> Series:
    """Morning Star pattern (3-candle bullish reversal). Returns +100 or 0.

    Kind: cdl, memory: finite, tier: 2.
    Returns: morningstar.
    """
    ...

def cdl_piercing(open: Series, high: Series, low: Series, close: Series) -> Series:
    """Piercing pattern (bullish reversal into prior long black body). Returns +100 or 0.

    Kind: cdl, memory: finite, tier: 2.
    Returns: piercing.
    """
    ...

def cdl_shootingstar(open: Series, high: Series, low: Series, close: Series) -> Series:
    """Shooting Star pattern (small body, long upper shadow, gap above prior body).

Returns -100 when Shooting Star occurs, 0 otherwise.

    Kind: cdl, memory: finite, tier: 2.
    Returns: shootingstar.
    """
    ...

def cs_count(s: Series) -> Series:
    """Cross-sectional non-null count at each datetime.

    Kind: cs, memory: finite, tier: 1.
    Returns: count.
    """
    ...

def cs_demean(s: Series) -> Series:
    """Cross-sectional de-meaning: x - cross_sectional_mean.

    Kind: cs, memory: finite, tier: 1.
    Returns: demean.
    """
    ...

def cs_max(s: Series) -> Series:
    """Cross-sectional maximum at each datetime.

    Kind: cs, memory: finite, tier: 1.
    Returns: max.
    """
    ...

def cs_mean(s: Series) -> Series:
    """Cross-sectional mean at each datetime, repeated for each valid row.

    Kind: cs, memory: finite, tier: 1.
    Returns: mean.
    """
    ...

def cs_min(s: Series) -> Series:
    """Cross-sectional minimum at each datetime.

    Kind: cs, memory: finite, tier: 1.
    Returns: min.
    """
    ...

def cs_neutralize(s: Series, group: Series) -> Series:
    """Cross-sectional de-meaning inside each group at each timestamp.

group can be a Series or column name (e.g. df['sector'] or 'sector').
Null values stay null.

    Kind: cs, memory: finite, tier: 2.
    Returns: neutralize.
    """
    ...

def cs_quantile(s: Series, buckets: int = 5) -> Series:
    """Bucket number 1..buckets based on cross-sectional rank.

    Kind: cs, memory: finite, tier: 1.
    Returns: quantile.
    """
    ...

def cs_rank(s: Series, pct: bool = True) -> Series:
    """Cross-sectional percentile rank across all assets at each timestamp.

Rank ties are assigned average rank. If pct=True, ranks are normalized to
[0.0, 1.0] using (rank - 1) / (count - 1), with a group of one yielding 0.5.
Null inputs are ignored and stay null.

    Kind: cs, memory: finite, tier: 1.
    Returns: rank.
    """
    ...

def cs_scale(s: Series, target_gross: float = 1.0) -> Series:
    """Scales weights cross-sectionally so sum(|w|) = target_gross at each bar.

All-zero cross sections stay zero. Null inputs stay null.

    Kind: cs, memory: finite, tier: 1.
    Returns: scale.
    """
    ...

def cs_std(s: Series) -> Series:
    """Cross-sectional standard deviation (ddof=1) at each datetime.

    Kind: cs, memory: finite, tier: 1.
    Returns: std.
    """
    ...

def cs_sum(s: Series) -> Series:
    """Cross-sectional sum at each datetime, repeated for each valid row.

    Kind: cs, memory: finite, tier: 1.
    Returns: sum.
    """
    ...

def cs_top_bottom(s: Series, top_pct: float = 0.1, bottom_pct: float = 0.1) -> Series:
    """Long top quantile (+1.0), short bottom quantile (-1.0), 0.0 otherwise.

At least one symbol per side when the percentage rounds to zero, provided
there are at least two distinct symbols in the cross-section. Null inputs
stay null.

    Kind: cs, memory: finite, tier: 1.
    Returns: top_bottom.
    """
    ...

def cs_top_n(s: Series, *, n: int) -> Series:
    """True for the n largest values at each timestamp.

Ties are broken by symbol name so the result is deterministic.
Null inputs are never selected (return False).

    Kind: cs, memory: finite, tier: 1.
    Returns: top_n.
    """
    ...

def cs_weight_cap(s: Series, max_weight: float = 0.1) -> Series:
    """Clips absolute value to max_weight, preserving sign. Nulls stay null.

    Kind: cs, memory: finite, tier: 1.
    Returns: weight_cap.
    """
    ...

def cs_winsorize(s: Series, lower: float = 0.05, upper: float = 0.95) -> Series:
    """Clips to cross-sectional quantiles at each datetime. Nulls stay null.

    Kind: cs, memory: finite, tier: 1.
    Returns: winsorize.
    """
    ...

def cs_zscore(s: Series) -> Series:
    """Cross-sectional Z-Score at each timestamp: (x - mean) / std.

Sample standard deviation (ddof=1) is used. If std is zero or count < 2,
the output is null.

    Kind: cs, memory: finite, tier: 1.
    Returns: zscore.
    """
    ...

def if_else(cond: Series, a: Series, b: Series) -> Series:
    """Conditional multiplexer: a where cond is True, b where cond is False.

Returns null where cond is null.

Parameters:
    cond: Boolean Series or expression
    a: Value or Series when cond is True
    b: Value or Series when cond is False

    Kind: util, memory: finite, tier: 1.
    Returns: if_else.
    """
    ...

def ref(x: Series, *, symbol: str) -> Series:
    """Read a series for a specific symbol aligned to each datetime.

For every row, retrieves the value of x for the given symbol at the same
datetime. Returns null when that symbol has no bar at that datetime.

    Kind: util, memory: finite, tier: 1.
    Returns: ref.
    """
    ...

def session_start(df_or_dt: Series) -> Series:
    """Detects session start (first bar of each trading day).

Returns a boolean Series that is True on the first bar of each day.

    Kind: util, memory: finite, tier: 2.
    Returns: session_start.
    """
    ...

def tf_average_price(open: Series, high: Series, low: Series, close: Series) -> Series:
    """Average price: (O + H + L + C) / 4.

    Kind: tf, memory: finite, tier: 1.
    Returns: average_price.
    """
    ...

def tf_clip(s: Series, lower: float | None = None, upper: float | None = None) -> Series:
    """Clip values between lower and upper bounds.

    Kind: tf, memory: finite, tier: 1.
    Returns: clip.
    """
    ...

def tf_diff(s: Series, periods: int = 1) -> Series:
    """Discrete difference over periods.

    Kind: tf, memory: finite, tier: 1.
    Returns: diff.
    """
    ...

def tf_heikin_ashi(open: Series, high: Series, low: Series, close: Series) -> tuple[Series, Series, Series, Series]:
    """Heikin-Ashi candlestick transform.

Returns:
    (ha_open, ha_high, ha_low, ha_close)

    Kind: tf, memory: decaying, tier: 2.
    Returns: ha_open, ha_high, ha_low, ha_close.
    """
    ...

def tf_log(s: Series) -> Series:
    """Natural logarithm of series.

    Kind: tf, memory: finite, tier: 1.
    Returns: log.
    """
    ...

def tf_log_returns(x: Series, period: int = 1) -> Series:
    """Logarithmic returns over lookback period: ln(x / x.shift(period)).

    Kind: tf, memory: finite, tier: 1.
    Returns: log_returns.
    """
    ...

def tf_median_price(high: Series, low: Series) -> Series:
    """Median price: (H + L) / 2.

    Kind: tf, memory: finite, tier: 1.
    Returns: median_price.
    """
    ...

def tf_pct_change(s: Series, periods: int = 1) -> Series:
    """Percentage change over periods.

    Kind: tf, memory: finite, tier: 1.
    Returns: pct_change.
    """
    ...

def tf_returns(x: Series, period: int = 1) -> Series:
    """Simple returns over lookback period: (x - x.shift(period)) / x.shift(period).

    Kind: tf, memory: finite, tier: 1.
    Returns: returns.
    """
    ...

def tf_scale(s: Series, min_val: float = 0.0, max_val: float = 1.0) -> Series:
    """Min-Max scale series into [min_val, max_val].

    Kind: tf, memory: cumulative, tier: 1.
    Returns: scale.
    """
    ...

def tf_typical_price(high: Series, low: Series, close: Series) -> Series:
    """Typical price: (H + L + C) / 3.

    Kind: tf, memory: finite, tier: 1.
    Returns: typical_price.
    """
    ...

def tf_weighted_close(high: Series, low: Series, close: Series) -> Series:
    """Weighted close price: (H + L + 2 * C) / 4.

    Kind: tf, memory: finite, tier: 1.
    Returns: weighted_close.
    """
    ...

def ts_ad(high: Series, low: Series, close: Series, volume: Series) -> Series:
    """Chaikin Accumulation/Distribution Line (matches TA-Lib AD).

    Kind: ts, memory: cumulative, tier: 2.
    Returns: ad.
    """
    ...

def ts_addv(close: Series, volume: Series, window: int = 20) -> Series:
    """Average Daily Traded / Dollar Value.

    Kind: ts, memory: finite, tier: 1.
    Returns: addv.
    """
    ...

def ts_adosc(high: Series, low: Series, close: Series, volume: Series, fast: int = 3, slow: int = 10) -> Series:
    """Chaikin A/D Oscillator (matches TA-Lib ADOSC).

    Kind: ts, memory: decaying, tier: 2.
    Returns: adosc.
    """
    ...

def ts_adx(high: Series, low: Series, close: Series, period: int = 14) -> Series:
    """Average Directional Movement Index in [0, 100] (matches TA-Lib ADX).

    Kind: ts, memory: decaying, tier: 1.
    Returns: adx.
    """
    ...

def ts_adxr(high: Series, low: Series, close: Series, period: int = 14) -> Series:
    """Average Directional Movement Index Rating (matches TA-Lib ADXR).

    Kind: ts, memory: decaying, tier: 2.
    Returns: adxr.
    """
    ...

def ts_alma(x: Series, window: int = 9, offset: float = 0.85, sigma: float = 6.0) -> Series:
    """Arnaud Legoux Moving Average (ALMA).

    Kind: ts, memory: finite, tier: 2.
    Returns: alma.
    """
    ...

def ts_amihud(close: Series, volume: Series, window: int = 20) -> Series:
    """Amihud Illiquidity Ratio.

    Kind: ts, memory: finite, tier: 1.
    Returns: amihud.
    """
    ...

def ts_anchored_vwap(high: Series, low: Series, close: Series, volume: Series, anchor: Series) -> Series:
    """Anchored or Session VWAP reset when anchor is True.

    Kind: ts, memory: cumulative, tier: 2.
    Returns: anchored_vwap.
    """
    ...

def ts_apo(x: Series, fast: int = 12, slow: int = 26) -> Series:
    """Absolute Price Oscillator (matches TA-Lib APO).

    Kind: ts, memory: decaying, tier: 2.
    Returns: apo.
    """
    ...

def ts_argmax(x: Series, window: int = 20) -> Series:
    """Bars since rolling maximum (0 = current bar).

    Kind: ts, memory: finite, tier: 1.
    Returns: argmax.
    """
    ...

def ts_argmin(x: Series, window: int = 20) -> Series:
    """Bars since rolling minimum (0 = current bar).

    Kind: ts, memory: finite, tier: 1.
    Returns: argmin.
    """
    ...

def ts_aroon(high: Series, low: Series, period: int = 25) -> tuple[Series, Series]:
    """Aroon indicators: returns (aroon_up, aroon_down) (matches TA-Lib AROON).

    Kind: ts, memory: finite, tier: 1.
    Returns: aroon_up, aroon_down.
    """
    ...

def ts_aroon_osc(high: Series, low: Series, period: int = 25) -> Series:
    """Aroon Oscillator (matches TA-Lib AROONOSC).

    Kind: ts, memory: finite, tier: 2.
    Returns: aroon_osc.
    """
    ...

def ts_atr(high: Series, low: Series, close: Series, period: int = 14) -> Series:
    """Average True Range (matches TA-Lib ATR).

    Kind: ts, memory: decaying, tier: 1.
    Returns: atr.
    """
    ...

def ts_atr_bands(high: Series, low: Series, close: Series, window: int = 20, mult: float = 2.0) -> tuple[Series, Series, Series]:
    """ATR Bands around SMA: returns (upper, mid, lower).

    Kind: ts, memory: decaying, tier: 2.
    Returns: upper, mid, lower.
    """
    ...

def ts_awesome_osc(high: Series, low: Series, fast: int = 5, slow: int = 34) -> Series:
    """Awesome Oscillator (AO).

    Kind: ts, memory: finite, tier: 2.
    Returns: ao.
    """
    ...

def ts_beta(x: Series, benchmark: Series, window: int = 60) -> Series:
    """Rolling beta: cov(x, benchmark) / var(benchmark) (matches TA-Lib BETA).

    Kind: ts, memory: finite, tier: 1.
    Returns: beta.
    """
    ...

def ts_bollinger(x: Series, window: int = 20, k: float = 2.0) -> tuple[Series, Series, Series, Series, Series]:
    """Bollinger Bands: returns (upper, mid, lower, percent_b, bandwidth).

    Kind: ts, memory: finite, tier: 1.
    Returns: upper, mid, lower, percent_b, bandwidth.
    """
    ...

def ts_bop(open: Series, high: Series, low: Series, close: Series) -> Series:
    """Balance of Power (matches TA-Lib BOP).

    Kind: ts, memory: finite, tier: 2.
    Returns: bop.
    """
    ...

def ts_cci(high: Series, low: Series, close: Series, period: int = 20) -> Series:
    """Commodity Channel Index (matches TA-Lib CCI).

    Kind: ts, memory: finite, tier: 1.
    Returns: cci.
    """
    ...

def ts_chaikin_vol(high: Series, low: Series, period: int = 10, change_period: int = 10) -> Series:
    """Chaikin Volatility indicator.

    Kind: ts, memory: decaying, tier: 2.
    Returns: chaikin_vol.
    """
    ...

def ts_chande_kroll_stop(high: Series, low: Series, close: Series, p: int = 10, x: float = 1.0, q: int = 9) -> tuple[Series, Series]:
    """Chande Kroll Stop: returns (stop_long, stop_short).

    Kind: ts, memory: decaying, tier: 2.
    Returns: stop_long, stop_short.
    """
    ...

def ts_choppiness(high: Series, low: Series, close: Series, period: int = 14) -> Series:
    """Choppiness Index (CHOP).

    Kind: ts, memory: finite, tier: 2.
    Returns: chop.
    """
    ...

def ts_cmf(high: Series, low: Series, close: Series, volume: Series, period: int = 20) -> Series:
    """Chaikin Money Flow.

    Kind: ts, memory: finite, tier: 1.
    Returns: cmf.
    """
    ...

def ts_cmo(x: Series, period: int = 14) -> Series:
    """Chande Momentum Oscillator (matches TA-Lib CMO).

    Kind: ts, memory: decaying, tier: 2.
    Returns: cmo.
    """
    ...

def ts_coppock(x: Series, wma_period: int = 10, fast_roc: int = 11, slow_roc: int = 14) -> Series:
    """Coppock Curve.

    Kind: ts, memory: decaying, tier: 2.
    Returns: coppock.
    """
    ...

def ts_corr(x: Series, y: Series, window: int = 20) -> Series:
    """Rolling Pearson correlation (matches TA-Lib CORREL).

    Kind: ts, memory: finite, tier: 1.
    Returns: corr.
    """
    ...

def ts_cov(x: Series, y: Series, window: int = 20, ddof: int = 1) -> Series:
    """Rolling covariance.

    Kind: ts, memory: finite, tier: 1.
    Returns: cov.
    """
    ...

def ts_decay_linear(x: Series, window: int = 10) -> Series:
    """Linearly decaying weighted average (alias for ts_wma).

    Kind: ts, memory: finite, tier: 1.
    Returns: decay_linear.
    """
    ...

def ts_delay(x: Series, periods: int = 1) -> Series:
    """Shift series by periods bars.

    Kind: ts, memory: finite, tier: 1.
    Returns: delay.
    """
    ...

def ts_delta(x: Series, periods: int = 1) -> Series:
    """Difference x - shift(x, periods).

    Kind: ts, memory: finite, tier: 1.
    Returns: delta.
    """
    ...

def ts_dema(x: Series, span: int = 20) -> Series:
    """Double Exponential Moving Average: 2*EMA - EMA(EMA).

    Kind: ts, memory: decaying, tier: 1.
    Returns: dema.
    """
    ...

def ts_donchian(high: Series, low: Series, window: int = 20) -> tuple[Series, Series, Series]:
    """Donchian Channels: returns (upper, mid, lower).

    Kind: ts, memory: finite, tier: 1.
    Returns: upper, mid, lower.
    """
    ...

def ts_dx(high: Series, low: Series, close: Series, period: int = 14) -> Series:
    """Directional Movement Index (matches TA-Lib DX).

    Kind: ts, memory: decaying, tier: 2.
    Returns: dx.
    """
    ...

def ts_elder_ray(high: Series, low: Series, close: Series, span: int = 13) -> tuple[Series, Series]:
    """Elder Ray: returns (bull_power, bear_power).

    Kind: ts, memory: decaying, tier: 2.
    Returns: bull_power, bear_power.
    """
    ...

def ts_ema(x: Series, span: int = 20) -> Series:
    """Exponential Moving Average with span N (matches TA-Lib EMA).

    Kind: ts, memory: decaying, tier: 1.
    Returns: ema.
    """
    ...

def ts_eom(high: Series, low: Series, volume: Series, window: int = 14, divisor: float = 10000.0) -> Series:
    """Ease of Movement (matches TA-Lib EMV).

    Kind: ts, memory: finite, tier: 2.
    Returns: eom.
    """
    ...

def ts_force_index(close: Series, volume: Series, period: int = 13) -> Series:
    """Elder's Force Index.

    Kind: ts, memory: decaying, tier: 2.
    Returns: force_index.
    """
    ...

def ts_garman_klass(open: Series, high: Series, low: Series, close: Series, window: int = 20, *, periods_per_year: float) -> Series:
    """Garman-Klass volatility estimator.

    Kind: ts, memory: finite, tier: 2.
    Returns: garman_klass.
    """
    ...

def ts_hma(x: Series, window: int = 20) -> Series:
    """Hull Moving Average (HMA).

    Kind: ts, memory: finite, tier: 2.
    Returns: hma.
    """
    ...

def ts_ichimoku(high: Series, low: Series, tenkan_period: int = 9, kijun_period: int = 26, senkou_b_period: int = 52) -> tuple[Series, Series, Series, Series]:
    """Ichimoku Kinko Hyo components: returns (tenkan, kijun, senkou_a, senkou_b).

    Kind: ts, memory: finite, tier: 2.
    Returns: tenkan, kijun, senkou_a, senkou_b.
    """
    ...

def ts_kama(x: Series, period: int = 10, fast_span: int = 2, slow_span: int = 30) -> Series:
    """Kaufman Adaptive Moving Average (KAMA).

    Kind: ts, memory: decaying, tier: 2.
    Returns: kama.
    """
    ...

def ts_keltner(high: Series, low: Series, close: Series, span: int = 20, atr_period: int = 10, mult: float = 2.0) -> tuple[Series, Series, Series]:
    """Keltner Channels: returns (upper, mid, lower).

    Kind: ts, memory: decaying, tier: 1.
    Returns: upper, mid, lower.
    """
    ...

def ts_kurtosis(x: Series, window: int = 30) -> Series:
    """Rolling sample excess kurtosis (matches TA-Lib KURTOSIS).

    Kind: ts, memory: finite, tier: 1.
    Returns: kurtosis.
    """
    ...

def ts_latch(entry: Series, exit: Series, initial: bool = False) -> Series:
    """Stateful latching per symbol: True on entry, False on exit (exit wins on collision).

Keeps previous state otherwise. Null in entry or exit counts as False.

    Kind: util, memory: decaying, tier: 1.
    Returns: latch.
    """
    ...

def ts_linear_regression(x: Series, window: int = 14) -> tuple[Series, Series, Series]:
    """Rolling linear regression: (slope, intercept, r_squared) (matches TA-Lib LINEARREG).

    Kind: ts, memory: finite, tier: 2.
    Returns: slope, intercept, r_squared.
    """
    ...

def ts_macd(x: Series, fast: int = 12, slow: int = 26, signal: int = 9) -> tuple[Series, Series, Series]:
    """Moving Average Convergence Divergence: returns (macd, signal, hist).

    Kind: ts, memory: decaying, tier: 1.
    Returns: macd, signal, hist.
    """
    ...

def ts_mad(x: Series, window: int = 20) -> Series:
    """Rolling Mean Absolute Deviation.

    Kind: ts, memory: finite, tier: 2.
    Returns: mad.
    """
    ...

def ts_mass_index(high: Series, low: Series, fast: int = 9, slow: int = 9) -> Series:
    """Mass Index volatility bulge indicator (matches TA-Lib MASSI).

    Kind: ts, memory: decaying, tier: 2.
    Returns: mass_index.
    """
    ...

def ts_max(x: Series, window: int = 20) -> Series:
    """Rolling maximum (matches TA-Lib MAX).

    Kind: ts, memory: finite, tier: 1.
    Returns: max.
    """
    ...

def ts_median(x: Series, window: int = 20) -> Series:
    """Rolling median (matches TA-Lib MEDIAN).

    Kind: ts, memory: finite, tier: 1.
    Returns: median.
    """
    ...

def ts_mfi(high: Series, low: Series, close: Series, volume: Series, period: int = 14) -> Series:
    """Money Flow Index in [0, 100] (matches TA-Lib MFI).

    Kind: ts, memory: finite, tier: 1.
    Returns: mfi.
    """
    ...

def ts_min(x: Series, window: int = 20) -> Series:
    """Rolling minimum (matches TA-Lib MIN).

    Kind: ts, memory: finite, tier: 1.
    Returns: min.
    """
    ...

def ts_minus_di(high: Series, low: Series, close: Series, period: int = 14) -> Series:
    """Minus Directional Indicator (-DI) (matches TA-Lib MINUS_DI).

    Kind: ts, memory: decaying, tier: 1.
    Returns: minus_di.
    """
    ...

def ts_minus_dm(high: Series, low: Series, period: int = 14) -> Series:
    """Minus Directional Movement (-DM) (matches TA-Lib MINUS_DM).

    Kind: ts, memory: decaying, tier: 2.
    Returns: minus_dm.
    """
    ...

def ts_mom(x: Series, period: int = 10) -> Series:
    """Momentum: x - shift(x, period) (matches TA-Lib MOM).

    Kind: ts, memory: finite, tier: 1.
    Returns: mom.
    """
    ...

def ts_natr(high: Series, low: Series, close: Series, period: int = 14) -> Series:
    """Normalized Average True Range in percent (matches TA-Lib NATR).

    Kind: ts, memory: decaying, tier: 1.
    Returns: natr.
    """
    ...

def ts_obv(close: Series, volume: Series) -> Series:
    """On-Balance Volume (matches TA-Lib OBV).

    Kind: ts, memory: cumulative, tier: 1.
    Returns: obv.
    """
    ...

def ts_parkinson(high: Series, low: Series, window: int = 20, *, periods_per_year: float) -> Series:
    """Parkinson extreme-value volatility estimator.

    Kind: ts, memory: finite, tier: 1.
    Returns: parkinson.
    """
    ...

def ts_plus_di(high: Series, low: Series, close: Series, period: int = 14) -> Series:
    """Plus Directional Indicator (+DI) (matches TA-Lib PLUS_DI).

    Kind: ts, memory: decaying, tier: 1.
    Returns: plus_di.
    """
    ...

def ts_plus_dm(high: Series, low: Series, period: int = 14) -> Series:
    """Plus Directional Movement (+DM) (matches TA-Lib PLUS_DM).

    Kind: ts, memory: decaying, tier: 2.
    Returns: plus_dm.
    """
    ...

def ts_ppo(x: Series, fast: int = 12, slow: int = 26) -> Series:
    """Percentage Price Oscillator (matches TA-Lib PPO).

    Kind: ts, memory: decaying, tier: 2.
    Returns: ppo.
    """
    ...

def ts_psar(high: Series, low: Series, af_step: float = 0.02, af_max: float = 0.2) -> Series:
    """Parabolic SAR (SAR).

    Kind: ts, memory: decaying, tier: 2.
    Returns: psar.
    """
    ...

def ts_pvt(close: Series, volume: Series) -> Series:
    """Price-Volume Trend (PVT).

    Kind: ts, memory: cumulative, tier: 2.
    Returns: pvt.
    """
    ...

def ts_quantile(x: Series, window: int = 20, q: float = 0.5) -> Series:
    """Rolling quantile.

    Kind: ts, memory: finite, tier: 1.
    Returns: quantile.
    """
    ...

def ts_rank(x: Series, window: int = 20) -> Series:
    """Percentile rank of newest value in lookback window in [0, 1].

    Kind: ts, memory: finite, tier: 1.
    Returns: rank.
    """
    ...

def ts_realized_vol(x: Series, window: int = 20, *, periods_per_year: float) -> Series:
    """Realized Volatility annualized from rolling log returns.

    Kind: ts, memory: finite, tier: 1.
    Returns: realized_vol.
    """
    ...

def ts_roc(x: Series, period: int = 10) -> Series:
    """Rate of Change percentage price change (matches TA-Lib ROC).

    Kind: ts, memory: finite, tier: 1.
    Returns: roc.
    """
    ...

def ts_rogers_satchell(open: Series, high: Series, low: Series, close: Series, window: int = 20, *, periods_per_year: float) -> Series:
    """Rogers-Satchell non-zero-drift volatility estimator.

    Kind: ts, memory: finite, tier: 2.
    Returns: rogers_satchell.
    """
    ...

def ts_rsi(x: Series, period: int = 14) -> Series:
    """Relative Strength Index in [0, 100] (matches TA-Lib RSI).

    Kind: ts, memory: decaying, tier: 1.
    Returns: rsi.
    """
    ...

def ts_sem(x: Series, window: int = 20) -> Series:
    """Rolling Standard Error of the Mean: std / sqrt(N).

    Kind: ts, memory: finite, tier: 2.
    Returns: sem.
    """
    ...

def ts_sharpe(x: Series, window: int = 60, rf: float = 0.0, *, periods_per_year: float) -> Series:
    """Rolling annualized Sharpe ratio.

    Kind: ts, memory: finite, tier: 2.
    Returns: sharpe.
    """
    ...

def ts_skew(x: Series, window: int = 30) -> Series:
    """Rolling skewness.

    Kind: ts, memory: finite, tier: 1.
    Returns: skew.
    """
    ...

def ts_sma(x: Series, window: int = 20) -> Series:
    """Simple Moving Average over lookback window.

    Kind: ts, memory: finite, tier: 1.
    Returns: sma.
    """
    ...

def ts_sortino(x: Series, window: int = 60, rf: float = 0.0, *, periods_per_year: float) -> Series:
    """Rolling annualized Sortino ratio.

    Kind: ts, memory: finite, tier: 2.
    Returns: sortino.
    """
    ...

def ts_spearman(x: Series, y: Series, window: int = 20) -> Series:
    """Rolling Spearman rank correlation.

    Kind: ts, memory: finite, tier: 2.
    Returns: spearman.
    """
    ...

def ts_squeeze(high: Series, low: Series, close: Series, bb_window: int = 20, bb_mult: float = 2.0, kc_span: int = 20, kc_mult: float = 1.5) -> tuple[Series, Series]:
    """TTM Squeeze: returns (squeeze_on, momentum).

    Kind: ts, memory: decaying, tier: 2.
    Returns: squeeze_on, momentum.
    """
    ...

def ts_std(x: Series, window: int = 20, ddof: int = 1) -> Series:
    """Rolling standard deviation.

    Kind: ts, memory: finite, tier: 1.
    Returns: std.
    """
    ...

def ts_stoch(high: Series, low: Series, close: Series, k_period: int = 14, k_smooth: int = 3, d_smooth: int = 3) -> tuple[Series, Series]:
    """Stochastic Oscillator (%K, %D) (matches TA-Lib STOCH).

    Kind: ts, memory: finite, tier: 1.
    Returns: k, d.
    """
    ...

def ts_stoch_fast(high: Series, low: Series, close: Series, k_period: int = 14, d_smooth: int = 3) -> tuple[Series, Series]:
    """Fast Stochastic (%K, %D) (matches TA-Lib STOCHF).

    Kind: ts, memory: finite, tier: 2.
    Returns: fastk, fastd.
    """
    ...

def ts_stoch_rsi(x: Series, period: int = 14, fastk_period: int = 5, fastd_period: int = 3) -> tuple[Series, Series]:
    """Stochastic RSI (matches TA-Lib STOCHRSI).

    Kind: ts, memory: decaying, tier: 2.
    Returns: fastk, fastd.
    """
    ...

def ts_sum(x: Series, window: int = 20) -> Series:
    """Rolling sum over lookback window (matches TA-Lib SUM).

    Kind: ts, memory: finite, tier: 1.
    Returns: sum.
    """
    ...

def ts_supertrend(high: Series, low: Series, close: Series, period: int = 10, multiplier: float = 3.0) -> tuple[Series, Series]:
    """Supertrend indicator: returns (supertrend_line, direction).

    Kind: ts, memory: decaying, tier: 2.
    Returns: supertrend, direction.
    """
    ...

def ts_t3(x: Series, span: int = 5, vfactor: float = 0.7) -> Series:
    """Tillson T3 Moving Average.

    Kind: ts, memory: decaying, tier: 2.
    Returns: t3.
    """
    ...

def ts_tema(x: Series, span: int = 20) -> Series:
    """Triple Exponential Moving Average.

    Kind: ts, memory: decaying, tier: 1.
    Returns: tema.
    """
    ...

def ts_trange(high: Series, low: Series, close: Series) -> Series:
    """True Range (matches TA-Lib TRANGE).

    Kind: ts, memory: finite, tier: 1.
    Returns: trange.
    """
    ...

def ts_trima(x: Series, window: int = 20) -> Series:
    """Triangular Moving Average (TRIMA).

    Kind: ts, memory: finite, tier: 2.
    Returns: trima.
    """
    ...

def ts_trix(x: Series, period: int = 30) -> Series:
    """1-day rate-of-change of a triple smoothed EMA (matches TA-Lib TRIX).

    Kind: ts, memory: decaying, tier: 2.
    Returns: trix.
    """
    ...

def ts_tsf(x: Series, window: int = 14) -> Series:
    """Time Series Forecast (matches TA-Lib TSF).

    Kind: ts, memory: finite, tier: 2.
    Returns: tsf.
    """
    ...

def ts_tsi(x: Series, slow: int = 25, fast: int = 13) -> Series:
    """True Strength Index (TSI).

    Kind: ts, memory: decaying, tier: 2.
    Returns: tsi.
    """
    ...

def ts_ulcer_index(close: Series, window: int = 14) -> Series:
    """Ulcer Index downside risk volatility indicator.

    Kind: ts, memory: finite, tier: 2.
    Returns: ulcer_index.
    """
    ...

def ts_ultimate_osc(high: Series, low: Series, close: Series, period1: int = 7, period2: int = 14, period3: int = 28) -> Series:
    """Ultimate Oscillator (matches TA-Lib ULTOSC).

    Kind: ts, memory: finite, tier: 2.
    Returns: ultosc.
    """
    ...

def ts_var(x: Series, window: int = 20, ddof: int = 1) -> Series:
    """Rolling variance.

    Kind: ts, memory: finite, tier: 1.
    Returns: var.
    """
    ...

def ts_volume_osc(volume: Series, fast: int = 14, slow: int = 28) -> Series:
    """Percentage Volume Oscillator (matches TA-Lib PVO).

    Kind: ts, memory: finite, tier: 2.
    Returns: volume_osc.
    """
    ...

def ts_vortex(high: Series, low: Series, close: Series, period: int = 14) -> tuple[Series, Series]:
    """Vortex Indicator: returns (plus_vi, minus_vi).

    Kind: ts, memory: finite, tier: 2.
    Returns: plus_vi, minus_vi.
    """
    ...

def ts_vwap(high: Series, low: Series, close: Series, volume: Series, window: int = 20) -> Series:
    """Rolling Volume-Weighted Average Price.

    Kind: ts, memory: finite, tier: 2.
    Returns: vwap.
    """
    ...

def ts_vwma(close: Series, volume: Series, window: int = 20) -> Series:
    """Volume-Weighted Moving Average.

    Kind: ts, memory: finite, tier: 1.
    Returns: vwma.
    """
    ...

def ts_willr(high: Series, low: Series, close: Series, period: int = 14) -> Series:
    """Williams %R in [-100, 0] (matches TA-Lib WILLR).

    Kind: ts, memory: finite, tier: 1.
    Returns: willr.
    """
    ...

def ts_winsorize(x: Series, window: int = 20, lower: float = 0.05, upper: float = 0.95) -> Series:
    """Rolling winsorization clipping to quantiles [lower, upper].

    Kind: ts, memory: finite, tier: 2.
    Returns: winsorize.
    """
    ...

def ts_wma(x: Series, window: int = 20) -> Series:
    """Weighted Moving Average with linear weights 1..w.

    Kind: ts, memory: finite, tier: 1.
    Returns: wma.
    """
    ...

def ts_yang_zhang(open: Series, high: Series, low: Series, close: Series, window: int = 20, *, periods_per_year: float) -> Series:
    """Yang-Zhang minimum-variance composite volatility estimator.

    Kind: ts, memory: finite, tier: 2.
    Returns: yang_zhang.
    """
    ...

def ts_zlema(x: Series, span: int = 20) -> Series:
    """Zero-Lag Exponential Moving Average (ZLEMA).

    Kind: ts, memory: decaying, tier: 2.
    Returns: zlema.
    """
    ...

def ts_zscore(x: Series, window: int = 20, ddof: int = 1) -> Series:
    """Rolling Z-Score: (x - mean) / std.

    Kind: ts, memory: finite, tier: 1.
    Returns: zscore.
    """
    ...
