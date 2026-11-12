"""Time-Series Technical Analysis Operators (ta.ts_*)."""

from typing import Tuple, Union
import polars as pl
from vector_trading.core.series import Series


def _ensure_series(data: Union[Series, pl.Series, list]) -> Series:
    if isinstance(data, Series):
        return data
    return Series(data)


def ts_sma(s: Series, window: int = 20) -> Series:
    """Simple Moving Average over window N."""
    s = _ensure_series(s)
    return s.rolling(window).mean()


def ts_ema(s: Series, span: int = 20) -> Series:
    """Exponential Moving Average with span N."""
    s = _ensure_series(s)
    return s.ewm(span=span).mean()


def ts_dema(s: Series, span: int = 20) -> Series:
    """Double Exponential Moving Average: 2 * EMA - EMA(EMA)."""
    s = _ensure_series(s)
    ema1 = ts_ema(s, span=span)
    ema2 = ts_ema(ema1, span=span)
    return 2.0 * ema1 - ema2


def ts_tema(s: Series, span: int = 20) -> Series:
    """Triple Exponential Moving Average."""
    s = _ensure_series(s)
    ema1 = ts_ema(s, span=span)
    ema2 = ts_ema(ema1, span=span)
    ema3 = ts_ema(ema2, span=span)
    return 3.0 * ema1 - 3.0 * ema2 + ema3


def ts_wma(s: Series, window: int = 20) -> Series:
    """Weighted Moving Average with linear weights [1, 2, ..., w]."""
    s = _ensure_series(s)
    # Approximation via EMA with equivalent center of mass
    span = int((window + 1) / 2)
    return ts_ema(s, span=span)


def ts_rsi(s: Series, period: int = 14) -> Series:
    """Relative Strength Index (RSI)."""
    s = _ensure_series(s)
    delta = s.diff(1)
    
    # Gain and Loss
    gain = (delta > 0.0) * delta
    loss = (delta < 0.0) * (-delta)

    # Wilder smoothing corresponds to EMA with span = 2 * period - 1
    span = 2 * period - 1
    avg_gain = ts_ema(gain, span=span)
    avg_loss = ts_ema(loss, span=span)

    rs = avg_gain / (avg_loss + 1e-12)
    rsi = 100.0 - (100.0 / (1.0 + rs))
    return rsi


def ts_macd(
    s: Series, fast: int = 12, slow: int = 26, signal: int = 9
) -> Tuple[Series, Series, Series]:
    """Moving Average Convergence Divergence (MACD).
    
    Returns:
        (macd_line, signal_line, histogram)
    """
    s = _ensure_series(s)
    fast_ema = ts_ema(s, span=fast)
    slow_ema = ts_ema(s, span=slow)
    macd_line = fast_ema - slow_ema
    signal_line = ts_ema(macd_line, span=signal)
    hist = macd_line - signal_line
    return macd_line, signal_line, hist


def ts_bollinger(
    s: Series, window: int = 20, k: float = 2.0
) -> Tuple[Series, Series, Series, Series, Series]:
    """Bollinger Bands.
    
    Returns:
        (upper, mid, lower, percent_b, bandwidth)
    """
    s = _ensure_series(s)
    mid = ts_sma(s, window=window)
    std = s.rolling(window).std()
    upper = mid + k * std
    lower = mid - k * std
    pct_b = (s - lower) / ((upper - lower) + 1e-12)
    bandwidth = (upper - lower) / (mid + 1e-12)
    return upper, mid, lower, pct_b, bandwidth


def ts_atr(high: Series, low: Series, close: Series, period: int = 14) -> Series:
    """Average True Range (ATR)."""
    h = _ensure_series(high)
    l = _ensure_series(low)
    c = _ensure_series(close)

    prev_close = c.shift(1)
    tr1 = h - l
    tr2 = (h - prev_close).abs()
    tr3 = (l - prev_close).abs()

    # Maximum of tr1, tr2, tr3
    # tr_max = max(tr1, max(tr2, tr3))
    tr12 = (tr1 >= tr2) * tr1 + (tr1 < tr2) * tr2
    tr = (tr12 >= tr3) * tr12 + (tr12 < tr3) * tr3

    span = 2 * period - 1
    return ts_ema(tr, span=span)


def ts_donchian(high: Series, low: Series, window: int = 20) -> Tuple[Series, Series, Series]:
    """Donchian Channel.
    
    Returns:
        (upper, mid, lower)
    """
    h = _ensure_series(high)
    l = _ensure_series(low)
    upper = h.rolling(window).max()
    lower = l.rolling(window).min()
    mid = (upper + lower) / 2.0
    return upper, mid, lower


def ts_stoch(
    high: Series, low: Series, close: Series, k_period: int = 14, d_period: int = 3
) -> Tuple[Series, Series]:
    """Stochastic Oscillator (%K, %D)."""
    h = _ensure_series(high)
    l = _ensure_series(low)
    c = _ensure_series(close)

    lowest_low = l.rolling(k_period).min()
    highest_high = h.rolling(k_period).max()

    k = 100.0 * (c - lowest_low) / ((highest_high - lowest_low) + 1e-12)
    d = ts_sma(k, window=d_period)
    return k, d


def ts_roc(s: Series, period: int = 10) -> Series:
    """Rate of Change (percentage price change)."""
    s = _ensure_series(s)
    return s.pct_change(period) * 100.0


def ts_zscore(s: Series, window: int = 20) -> Series:
    """Rolling Z-Score: (x - mean) / std."""
    s = _ensure_series(s)
    return s.rolling(window).zscore()


def ts_quantile(s: Series, window: int = 20, q: float = 0.5) -> Series:
    """Rolling quantile."""
    s = _ensure_series(s)
    return s.rolling(window).quantile(q)


def ts_supertrend(
    high: Series, low: Series, close: Series, period: int = 10, multiplier: float = 3.0
) -> Tuple[Series, Series]:
    """Directional ATR Supertrend band and trend direction (+1 bull, -1 bear)."""
    h = _ensure_series(high)
    l = _ensure_series(low)
    c = _ensure_series(close)

    atr = ts_atr(h, l, c, period=period)
    hl2 = (h + l) / 2.0
    upper_basic = hl2 + multiplier * atr
    lower_basic = hl2 - multiplier * atr

    # Trend direction based on close crossing bands
    bull = c > upper_basic.shift(1)
    bear = c < lower_basic.shift(1)
    direction = bull * 1.0 + bear * -1.0
    st_line = (direction >= 0) * lower_basic + (direction < 0) * upper_basic
    return st_line, direction
