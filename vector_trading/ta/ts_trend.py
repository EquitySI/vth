"""Time-Series Trend Operators (ta.ts_*)."""

from __future__ import annotations

import math

from vector_trading.core.series import Series
from vector_trading.ta.registry import _apply_ts_kernel, _ensure_series, ta_op

try:
    from vector_trading import _core

    _rust_ta = getattr(_core, "ta", None)
except ImportError:
    _rust_ta = None

# =============================================================================
# Pure 1D Numerical Kernels
# =============================================================================


def _k_sma(data: list[float], window: int) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.sma(data, window)
    n = len(data)
    out: list[float | None] = [None] * n
    if n < window or window <= 0:
        return out
    s = sum(data[:window])
    out[window - 1] = s / float(window)
    for i in range(window, n):
        s += data[i] - data[i - window]
        out[i] = s / float(window)
    return out


def _k_ema(data: list[float], span: int) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.ema(data, span)
    n = len(data)
    out: list[float | None] = [None] * n
    if n < span or span <= 0:
        return out
    alpha = 2.0 / (span + 1.0)
    s = sum(data[:span]) / float(span)
    out[span - 1] = s
    for i in range(span, n):
        s = alpha * data[i] + (1.0 - alpha) * s
        out[i] = s
    return out


def _k_wma(data: list[float], window: int) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.wma(data, window)
    n = len(data)
    out: list[float | None] = [None] * n
    if n < window or window <= 0:
        return out
    denom = window * (window + 1) / 2.0
    for i in range(window - 1, n):
        dot = sum(data[i - window + 1 + j] * (j + 1) for j in range(window))
        out[i] = dot / denom
    return out


def _k_dema(data: list[float], span: int) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.dema(data, span)
    n = len(data)
    out: list[float | None] = [None] * n
    lookback = 2 * (span - 1)
    if n <= lookback or span <= 0:
        return out
    ema1 = _k_ema(data, span)
    k1 = span - 1
    sub1 = [x for x in ema1[k1:] if x is not None]
    if len(sub1) < span:
        return out
    ema2_sub = _k_ema(sub1, span)
    for i in range(len(ema2_sub)):
        if ema2_sub[i] is not None:
            orig_idx = k1 + i
            if orig_idx < n and ema1[orig_idx] is not None:
                out[orig_idx] = 2.0 * ema1[orig_idx] - ema2_sub[i]
    return out


def _k_tema(data: list[float], span: int) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.tema(data, span)
    n = len(data)
    out: list[float | None] = [None] * n
    lookback = 3 * (span - 1)
    if n <= lookback or span <= 0:
        return out
    ema1 = _k_ema(data, span)
    k1 = span - 1
    sub1 = [x for x in ema1[k1:] if x is not None]
    if len(sub1) < span:
        return out
    ema2_sub = _k_ema(sub1, span)
    sub2 = [x for x in ema2_sub[k1:] if x is not None]
    if len(sub2) < span:
        return out
    ema3_sub = _k_ema(sub2, span)
    for i in range(len(ema3_sub)):
        if ema3_sub[i] is not None:
            orig_idx = 2 * k1 + i
            if orig_idx < n and ema1[orig_idx] is not None:
                out[orig_idx] = 3.0 * ema1[orig_idx] - 3.0 * ema2_sub[k1 + i] + ema3_sub[i]
    return out


def _k_trima(data: list[float], window: int) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.trima(data, window)
    n = len(data)
    out: list[float | None] = [None] * n
    if n < window or window <= 0:
        return out
    if window % 2 == 0:
        w1, w2 = window // 2, window // 2 + 1
    else:
        w1 = (window + 1) // 2
        w2 = w1
    s1 = _k_sma(data, w1)
    valid_start = w1 - 1
    if n < valid_start + w2:
        return out
    sub_data = [s1[i] for i in range(valid_start, n) if s1[i] is not None]
    s2 = _k_sma(sub_data, w2)
    for i, val in enumerate(s2):
        out[valid_start + i] = val
    return out


def _k_kama(
    data: list[float], period: int = 10, fast_span: int = 2, slow_span: int = 30
) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.kama(data, period, fast_span, slow_span)
    n = len(data)
    out: list[float | None] = [None] * n
    if n <= period or period <= 0:
        return out

    fastest = 2.0 / (fast_span + 1.0)
    slowest = 2.0 / (slow_span + 1.0)
    fast_minus_slow = fastest - slowest

    volatility = sum(abs(data[i] - data[i - 1]) for i in range(1, period))
    prev_kama: float | None = None

    for t in range(period, n):
        change = abs(data[t] - data[t - 1])
        if t > period:
            evicted = abs(data[t - period] - data[t - period - 1])
            volatility = volatility - evicted + change
        else:
            volatility += change

        direction = abs(data[t] - data[t - period])
        efficiency = (
            1.0 if volatility <= direction or volatility < 1e-14 else direction / volatility
        )
        smoothing = efficiency * fast_minus_slow + slowest
        sc = smoothing * smoothing

        previous = data[t - 1] if prev_kama is None else prev_kama
        cur_kama = previous + sc * (data[t] - previous)
        prev_kama = cur_kama
        out[t] = cur_kama

    return out


def _k_t3(data: list[float], span: int = 5, vfactor: float = 0.7) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.t3(data, span, vfactor)
    n = len(data)
    out: list[float | None] = [None] * n
    if span <= 0:
        return out
    k1 = span - 1
    lookback = 6 * k1
    if n <= lookback:
        return out

    # Stage 1
    e1 = _k_ema(data, span)
    sub1 = [x for x in e1[k1:] if x is not None]
    if len(sub1) < span:
        return out

    # Stage 2
    e2 = _k_ema(sub1, span)
    sub2 = [x for x in e2[k1:] if x is not None]
    if len(sub2) < span:
        return out

    # Stage 3
    e3 = _k_ema(sub2, span)
    sub3 = [x for x in e3[k1:] if x is not None]
    if len(sub3) < span:
        return out

    # Stage 4
    e4 = _k_ema(sub3, span)
    sub4 = [x for x in e4[k1:] if x is not None]
    if len(sub4) < span:
        return out

    # Stage 5
    e5 = _k_ema(sub4, span)
    sub5 = [x for x in e5[k1:] if x is not None]
    if len(sub5) < span:
        return out

    # Stage 6
    e6 = _k_ema(sub5, span)

    c1 = -(vfactor**3)
    c2 = 3.0 * (vfactor**2) + 3.0 * (vfactor**3)
    c3 = -6.0 * (vfactor**2) - 3.0 * vfactor - 3.0 * (vfactor**3)
    c4 = 1.0 + 3.0 * vfactor + (vfactor**3) + 3.0 * (vfactor**2)

    for i in range(len(e6)):
        if e6[i] is not None:
            orig_idx = 5 * k1 + i
            val_e6 = e6[i]
            val_e5 = e5[k1 + i]
            val_e4 = e4[2 * k1 + i]
            val_e3 = e3[3 * k1 + i]
            if orig_idx < n and val_e5 is not None and val_e4 is not None and val_e3 is not None:
                out[orig_idx] = c1 * val_e6 + c2 * val_e5 + c3 * val_e4 + c4 * val_e3

    return out


def _k_alma(
    data: list[float], window: int = 9, offset: float = 0.85, sigma: float = 6.0
) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.alma(data, window, offset, sigma)
    n = len(data)
    out: list[float | None] = [None] * n
    if n < window or window <= 0:
        return out

    m = offset * (window - 1)
    s = window / sigma
    denominator = 2.0 * s * s
    weights = [math.exp(-((i - m) ** 2) / denominator) for i in range(window)]
    w_sum = sum(weights)

    for i in range(window - 1, n):
        dot = sum(data[i - window + 1 + j] * weights[j] for j in range(window))
        out[i] = dot / w_sum

    return out


def _k_hma(data: list[float], window: int = 20) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.hma(data, window)
    n = len(data)
    out: list[float | None] = [None] * n
    if n < window or window <= 1:
        return out

    w_half = max(1, window // 2)
    w_sqrt = max(1, round(math.sqrt(window)))

    wma_half = _k_wma(data, w_half)
    wma_full = _k_wma(data, window)

    diff: list[float] = [0.0] * n
    start = window - 1
    for i in range(start, n):
        h = wma_half[i]
        f = wma_full[i]
        if h is not None and f is not None:
            diff[i] = 2.0 * h - f

    valid_diff = diff[start:]
    hma_sub = _k_wma(valid_diff, w_sqrt)
    for i, val in enumerate(hma_sub):
        out[start + i] = val

    return out


def _k_zlema(data: list[float], span: int = 20) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.zlema(data, span)
    n = len(data)
    out: list[float | None] = [None] * n
    lag = (span - 1) // 2
    if n <= lag or span <= 0:
        return out

    z_data = [2.0 * data[i] - data[i - lag] for i in range(lag, n)]
    ema_z = _k_ema(z_data, span)
    for i, val in enumerate(ema_z):
        out[lag + i] = val

    return out


def _k_bollinger(
    data: list[float], window: int = 20, k: float = 2.0
) -> tuple[
    list[float | None],
    list[float | None],
    list[float | None],
    list[float | None],
    list[float | None],
]:
    if _rust_ta is not None:
        return _rust_ta.bollinger(data, window, k, 0)
    n = len(data)
    upper: list[float | None] = [None] * n
    mid: list[float | None] = [None] * n
    lower: list[float | None] = [None] * n
    pct_b: list[float | None] = [None] * n
    bw: list[float | None] = [None] * n

    if n < window or window <= 0:
        return upper, mid, lower, pct_b, bw

    s = sum(data[:window])
    s2 = sum(x * x for x in data[:window])

    for i in range(window - 1, n):
        if i >= window:
            old = data[i - window]
            new = data[i]
            s += new - old
            s2 += new * new - old * old

        m = s / float(window)
        # Population variance ddof=0 matching TA-Lib BBANDS
        var = max(0.0, (s2 / float(window)) - (m * m))
        std = math.sqrt(var)

        u = m + k * std
        lo = m - k * std
        diff = u - lo

        upper[i] = u
        mid[i] = m
        lower[i] = lo
        pct_b[i] = (data[i] - lo) / diff if diff > 1e-14 else 0.5
        bw[i] = diff / m if m != 0.0 else 0.0

    return upper, mid, lower, pct_b, bw


def _k_donchian(
    high: list[float], low: list[float], window: int = 20
) -> tuple[list[float | None], list[float | None], list[float | None]]:
    if _rust_ta is not None:
        return _rust_ta.donchian(high, low, window)
    n = len(high)
    upper: list[float | None] = [None] * n
    mid: list[float | None] = [None] * n
    lower: list[float | None] = [None] * n

    for i in range(window - 1, n):
        u = max(high[i - window + 1 : i + 1])
        lo = min(low[i - window + 1 : i + 1])
        upper[i] = u
        lower[i] = lo
        mid[i] = (u + lo) / 2.0

    return upper, mid, lower


def _k_atr(
    high: list[float], low: list[float], close: list[float], period: int = 14
) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.atr(high, low, close, period)
    n = len(close)
    atr: list[float | None] = [None] * n
    if n <= period or period <= 0:
        return atr

    tr_sum = 0.0
    for i in range(1, period + 1):
        tr = max(high[i] - low[i], abs(high[i] - close[i - 1]), abs(low[i] - close[i - 1]))
        tr_sum += tr

    cur_atr = tr_sum / float(period)
    atr[period] = cur_atr

    for i in range(period + 1, n):
        tr = max(high[i] - low[i], abs(high[i] - close[i - 1]), abs(low[i] - close[i - 1]))
        cur_atr = (cur_atr * (period - 1) + tr) / float(period)
        atr[i] = cur_atr

    return atr


def _k_keltner(
    high: list[float],
    low: list[float],
    close: list[float],
    span: int = 20,
    atr_period: int = 10,
    mult: float = 2.0,
) -> tuple[list[float | None], list[float | None], list[float | None]]:
    if _rust_ta is not None:
        return _rust_ta.keltner(high, low, close, span, mult)
    n = len(close)
    mid = _k_ema(close, span)
    atr = _k_atr(high, low, close, atr_period)
    upper: list[float | None] = [None] * n
    lower: list[float | None] = [None] * n

    for i in range(n):
        m = mid[i]
        a = atr[i]
        if m is not None and a is not None:
            upper[i] = m + mult * a
            lower[i] = m - mult * a

    return upper, mid, lower


def _k_supertrend(
    high: list[float],
    low: list[float],
    close: list[float],
    period: int = 10,
    multiplier: float = 3.0,
) -> tuple[list[float | None], list[float | None]]:
    if _rust_ta is not None:
        return _rust_ta.supertrend(high, low, close, period, multiplier)
    n = len(close)
    st_line: list[float | None] = [None] * n
    st_dir: list[float | None] = [None] * n
    atr = _k_atr(high, low, close, period)

    prev_upper: float | None = None
    prev_lower: float | None = None
    direction = 1.0

    for i in range(period, n):
        a = atr[i]
        if a is None:
            continue
        hl2 = (high[i] + low[i]) / 2.0
        basic_upper = hl2 + multiplier * a
        basic_lower = hl2 - multiplier * a

        if prev_lower is not None and prev_upper is not None:
            lower_cond = basic_lower > prev_lower or close[i - 1] < prev_lower
            final_lower = basic_lower if lower_cond else prev_lower
            upper_cond = basic_upper < prev_upper or close[i - 1] > prev_upper
            final_upper = basic_upper if upper_cond else prev_upper
        else:
            final_lower = basic_lower
            final_upper = basic_upper

        if direction > 0.0:
            if close[i] < final_lower:
                direction = -1.0
                st = final_upper
            else:
                st = final_lower
        else:
            if close[i] > final_upper:
                direction = 1.0
                st = final_lower
            else:
                st = final_upper

        prev_upper = final_upper
        prev_lower = final_lower
        st_line[i] = st
        st_dir[i] = direction

    return st_line, st_dir


def _k_psar(
    high: list[float], low: list[float], af_step: float = 0.02, af_max: float = 0.2
) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.psar(high, low, af_step, af_max)
    n = len(high)
    out: list[float | None] = [None] * n
    if n < 2:
        return out

    first_h, first_lo = high[0], low[0]
    h, lo = high[1], low[1]
    minus_move = first_lo - lo
    plus_move = h - first_h
    is_long = not (minus_move > 0.0 and minus_move > plus_move)

    if is_long:
        extreme = h
        sar = first_lo
    else:
        extreme = lo
        sar = first_h

    factor = af_step
    prev_h = h
    prev_l = lo

    if is_long:
        if lo <= sar:
            is_long = False
            sar = max(extreme, prev_h, h)
            out[1] = sar
            factor = af_step
            extreme = lo
            sar += factor * (extreme - sar)
            sar = max(sar, prev_h, h)
        else:
            out[1] = sar
            if h > extreme:
                extreme = h
                factor = min(factor + af_step, af_max)
            sar += factor * (extreme - sar)
            sar = min(sar, prev_l, lo)
    else:
        if h >= sar:
            is_long = True
            sar = min(extreme, prev_l, lo)
            out[1] = sar
            factor = af_step
            extreme = h
            sar += factor * (extreme - sar)
            sar = min(sar, prev_l, lo)
        else:
            out[1] = sar
            if lo < extreme:
                extreme = lo
                factor = min(factor + af_step, af_max)
            sar += factor * (extreme - sar)
            sar = max(sar, prev_h, h)

    for i in range(2, n):
        h = high[i]
        lo = low[i]
        cur_prev_h = prev_h
        cur_prev_l = prev_l
        prev_h = h
        prev_l = lo

        if is_long:
            if lo <= sar:
                is_long = False
                sar = max(extreme, cur_prev_h, h)
                out[i] = sar
                factor = af_step
                extreme = lo
                sar += factor * (extreme - sar)
                sar = max(sar, cur_prev_h, h)
            else:
                out[i] = sar
                if h > extreme:
                    extreme = h
                    factor = min(factor + af_step, af_max)
                sar += factor * (extreme - sar)
                sar = min(sar, cur_prev_l, lo)
        else:
            if h >= sar:
                is_long = True
                sar = min(extreme, cur_prev_l, lo)
                out[i] = sar
                factor = af_step
                extreme = h
                sar += factor * (extreme - sar)
                sar = min(sar, cur_prev_l, lo)
            else:
                out[i] = sar
                if lo < extreme:
                    extreme = lo
                    factor = min(factor + af_step, af_max)
                sar += factor * (extreme - sar)
                sar = max(sar, cur_prev_h, h)

    return out


def _k_ichimoku(
    high: list[float],
    low: list[float],
    tenkan_period: int = 9,
    kijun_period: int = 26,
    senkou_b_period: int = 52,
) -> tuple[list[float | None], list[float | None], list[float | None], list[float | None]]:
    if _rust_ta is not None:
        return _rust_ta.ichimoku(high, low, tenkan_period, kijun_period, senkou_b_period)
    n = len(high)
    tenkan: list[float | None] = [None] * n
    kijun: list[float | None] = [None] * n
    senkou_a: list[float | None] = [None] * n
    senkou_b: list[float | None] = [None] * n

    for i in range(n):
        if i >= tenkan_period - 1:
            h_max = max(high[i - tenkan_period + 1 : i + 1])
            l_min = min(low[i - tenkan_period + 1 : i + 1])
            tenkan[i] = (h_max + l_min) / 2.0
        if i >= kijun_period - 1:
            h_max = max(high[i - kijun_period + 1 : i + 1])
            l_min = min(low[i - kijun_period + 1 : i + 1])
            kijun[i] = (h_max + l_min) / 2.0
        if tenkan[i] is not None and kijun[i] is not None:
            senkou_a[i] = (tenkan[i] + kijun[i]) / 2.0
        if i >= senkou_b_period - 1:
            h_max = max(high[i - senkou_b_period + 1 : i + 1])
            l_min = min(low[i - senkou_b_period + 1 : i + 1])
            senkou_b[i] = (h_max + l_min) / 2.0

    return tenkan, kijun, senkou_a, senkou_b


def _k_atr_bands(
    high: list[float], low: list[float], close: list[float], window: int = 20, mult: float = 2.0
) -> tuple[list[float | None], list[float | None], list[float | None]]:
    if _rust_ta is not None:
        return _rust_ta.atr_bands(high, low, close, window, mult)
    n = len(close)
    mid = _k_sma(close, window)
    atr = _k_atr(high, low, close, window)
    upper: list[float | None] = [None] * n
    lower: list[float | None] = [None] * n

    for i in range(n):
        m = mid[i]
        a = atr[i]
        if m is not None and a is not None:
            upper[i] = m + mult * a
            lower[i] = m - mult * a

    return upper, mid, lower


def _k_chande_kroll_stop(
    high: list[float], low: list[float], close: list[float], p: int = 10, x: float = 1.0, q: int = 9
) -> tuple[list[float | None], list[float | None]]:
    if _rust_ta is not None:
        return _rust_ta.chande_kroll_stop(high, low, close, p, x, q)
    n = len(close)
    atr = _k_atr(high, low, close, p)
    high_stop: list[float | None] = [None] * n
    low_stop: list[float | None] = [None] * n

    for i in range(p - 1, n):
        a = atr[i]
        if a is not None:
            high_stop[i] = max(high[i - p + 1 : i + 1]) - x * a
            low_stop[i] = min(low[i - p + 1 : i + 1]) + x * a

    stop_long: list[float | None] = [None] * n
    stop_short: list[float | None] = [None] * n

    for i in range(p - 1 + q - 1, n):
        hs_win = [v for v in high_stop[i - q + 1 : i + 1] if v is not None]
        ls_win = [v for v in low_stop[i - q + 1 : i + 1] if v is not None]
        if len(hs_win) == q and len(ls_win) == q:
            stop_long[i] = max(hs_win)
            stop_short[i] = min(ls_win)

    return stop_long, stop_short


# =============================================================================
# Public TA Operators
# =============================================================================


@ta_op(kind="ts", memory="finite", tier=1, outputs=("sma",))
def ts_sma(x: Series, window: int = 20) -> Series:
    """Simple Moving Average over lookback window."""
    s = _ensure_series(x)
    return _apply_ts_kernel(_k_sma, s, window=window, output_names=("sma",))


@ta_op(kind="ts", memory="decaying", tier=1, outputs=("ema",))
def ts_ema(x: Series, span: int = 20) -> Series:
    """Exponential Moving Average with span N (matches TA-Lib EMA)."""
    s = _ensure_series(x)
    return _apply_ts_kernel(_k_ema, s, span=span, output_names=("ema",))


@ta_op(kind="ts", memory="finite", tier=1, outputs=("wma",))
def ts_wma(x: Series, window: int = 20) -> Series:
    """Weighted Moving Average with linear weights 1..w."""
    s = _ensure_series(x)
    return _apply_ts_kernel(_k_wma, s, window=window, output_names=("wma",))


@ta_op(kind="ts", memory="decaying", tier=1, outputs=("dema",))
def ts_dema(x: Series, span: int = 20) -> Series:
    """Double Exponential Moving Average: 2*EMA - EMA(EMA)."""
    s = _ensure_series(x)
    return _apply_ts_kernel(_k_dema, s, span=span, output_names=("dema",))


@ta_op(kind="ts", memory="decaying", tier=1, outputs=("tema",))
def ts_tema(x: Series, span: int = 20) -> Series:
    """Triple Exponential Moving Average."""
    s = _ensure_series(x)
    return _apply_ts_kernel(_k_tema, s, span=span, output_names=("tema",))


@ta_op(
    kind="ts",
    memory="finite",
    tier=1,
    outputs=("upper", "mid", "lower", "percent_b", "bandwidth"),
)
def ts_bollinger(
    x: Series, window: int = 20, k: float = 2.0
) -> tuple[Series, Series, Series, Series, Series]:
    """Bollinger Bands: returns (upper, mid, lower, percent_b, bandwidth)."""
    s = _ensure_series(x)
    res = _apply_ts_kernel(
        _k_bollinger,
        s,
        window=window,
        k=k,
        output_names=("upper", "mid", "lower", "percent_b", "bandwidth"),
    )
    return res  # type: ignore


@ta_op(kind="ts", memory="finite", tier=1, outputs=("upper", "mid", "lower"))
def ts_donchian(high: Series, low: Series, window: int = 20) -> tuple[Series, Series, Series]:
    """Donchian Channels: returns (upper, mid, lower)."""
    h = _ensure_series(high)
    lo = _ensure_series(low)
    res = _apply_ts_kernel(
        _k_donchian, h, lo, window=window, output_names=("upper", "mid", "lower")
    )
    return res  # type: ignore


@ta_op(kind="ts", memory="decaying", tier=1, outputs=("upper", "mid", "lower"))
def ts_keltner(
    high: Series,
    low: Series,
    close: Series,
    span: int = 20,
    atr_period: int = 10,
    mult: float = 2.0,
) -> tuple[Series, Series, Series]:
    """Keltner Channels: returns (upper, mid, lower)."""
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    res = _apply_ts_kernel(
        _k_keltner,
        h,
        lo,
        c,
        span=span,
        atr_period=atr_period,
        mult=mult,
        output_names=("upper", "mid", "lower"),
    )
    return res  # type: ignore


@ta_op(kind="ts", memory="finite", tier=2, outputs=("trima",))
def ts_trima(x: Series, window: int = 20) -> Series:
    """Triangular Moving Average (TRIMA)."""
    s = _ensure_series(x)
    return _apply_ts_kernel(_k_trima, s, window=window, output_names=("trima",))


@ta_op(kind="ts", memory="finite", tier=2, outputs=("hma",))
def ts_hma(x: Series, window: int = 20) -> Series:
    """Hull Moving Average (HMA)."""
    s = _ensure_series(x)
    return _apply_ts_kernel(_k_hma, s, window=window, output_names=("hma",))


@ta_op(kind="ts", memory="decaying", tier=2, outputs=("zlema",))
def ts_zlema(x: Series, span: int = 20) -> Series:
    """Zero-Lag Exponential Moving Average (ZLEMA)."""
    s = _ensure_series(x)
    return _apply_ts_kernel(_k_zlema, s, span=span, output_names=("zlema",))


@ta_op(kind="ts", memory="decaying", tier=2, outputs=("t3",))
def ts_t3(x: Series, span: int = 5, vfactor: float = 0.7) -> Series:
    """Tillson T3 Moving Average."""
    s = _ensure_series(x)
    return _apply_ts_kernel(_k_t3, s, span=span, vfactor=vfactor, output_names=("t3",))


@ta_op(kind="ts", memory="finite", tier=2, outputs=("alma",))
def ts_alma(x: Series, window: int = 9, offset: float = 0.85, sigma: float = 6.0) -> Series:
    """Arnaud Legoux Moving Average (ALMA)."""
    s = _ensure_series(x)
    return _apply_ts_kernel(
        _k_alma, s, window=window, offset=offset, sigma=sigma, output_names=("alma",)
    )


@ta_op(kind="ts", memory="decaying", tier=2, outputs=("kama",))
def ts_kama(x: Series, period: int = 10, fast_span: int = 2, slow_span: int = 30) -> Series:
    """Kaufman Adaptive Moving Average (KAMA)."""
    s = _ensure_series(x)
    return _apply_ts_kernel(
        _k_kama, s, period=period, fast_span=fast_span, slow_span=slow_span, output_names=("kama",)
    )


@ta_op(kind="ts", memory="decaying", tier=2, outputs=("supertrend", "direction"))
def ts_supertrend(
    high: Series, low: Series, close: Series, period: int = 10, multiplier: float = 3.0
) -> tuple[Series, Series]:
    """Supertrend indicator: returns (supertrend_line, direction)."""
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    res = _apply_ts_kernel(
        _k_supertrend,
        h,
        lo,
        c,
        period=period,
        multiplier=multiplier,
        output_names=("supertrend", "direction"),
    )
    return res  # type: ignore


@ta_op(kind="ts", memory="decaying", tier=2, outputs=("psar",))
def ts_psar(high: Series, low: Series, af_step: float = 0.02, af_max: float = 0.2) -> Series:
    """Parabolic SAR (SAR)."""
    h = _ensure_series(high)
    lo = _ensure_series(low)
    return _apply_ts_kernel(_k_psar, h, lo, af_step=af_step, af_max=af_max, output_names=("psar",))  # type: ignore


@ta_op(kind="ts", memory="finite", tier=2, outputs=("tenkan", "kijun", "senkou_a", "senkou_b"))
def ts_ichimoku(
    high: Series,
    low: Series,
    tenkan_period: int = 9,
    kijun_period: int = 26,
    senkou_b_period: int = 52,
) -> tuple[Series, Series, Series, Series]:
    """Ichimoku Kinko Hyo components: returns (tenkan, kijun, senkou_a, senkou_b)."""
    h = _ensure_series(high)
    lo = _ensure_series(low)
    res = _apply_ts_kernel(
        _k_ichimoku,
        h,
        lo,
        tenkan_period=tenkan_period,
        kijun_period=kijun_period,
        senkou_b_period=senkou_b_period,
        output_names=("tenkan", "kijun", "senkou_a", "senkou_b"),
    )
    return res  # type: ignore


@ta_op(kind="ts", memory="decaying", tier=2, outputs=("upper", "mid", "lower"))
def ts_atr_bands(
    high: Series, low: Series, close: Series, window: int = 20, mult: float = 2.0
) -> tuple[Series, Series, Series]:
    """ATR Bands around SMA: returns (upper, mid, lower)."""
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    res = _apply_ts_kernel(
        _k_atr_bands, h, lo, c, window=window, mult=mult, output_names=("upper", "mid", "lower")
    )
    return res  # type: ignore


@ta_op(kind="ts", memory="decaying", tier=2, outputs=("stop_long", "stop_short"))
def ts_chande_kroll_stop(
    high: Series, low: Series, close: Series, p: int = 10, x: float = 1.0, q: int = 9
) -> tuple[Series, Series]:
    """Chande Kroll Stop: returns (stop_long, stop_short)."""
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    res = _apply_ts_kernel(
        _k_chande_kroll_stop, h, lo, c, p=p, x=x, q=q, output_names=("stop_long", "stop_short")
    )
    return res  # type: ignore


__all__ = [
    "ts_alma",
    "ts_atr_bands",
    "ts_bollinger",
    "ts_chande_kroll_stop",
    "ts_dema",
    "ts_donchian",
    "ts_ema",
    "ts_hma",
    "ts_ichimoku",
    "ts_kama",
    "ts_keltner",
    "ts_psar",
    "ts_sma",
    "ts_supertrend",
    "ts_t3",
    "ts_tema",
    "ts_trima",
    "ts_wma",
    "ts_zlema",
]
