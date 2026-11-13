"""Time-Series Volatility Operators (ta.ts_*)."""

from __future__ import annotations

import math

from vector_trading.core.series import Series
from vector_trading.ta.registry import _apply_ts_kernel, _ensure_series, ta_op
from vector_trading.ta.ts_trend import _k_atr, _k_ema

try:
    from vector_trading import _core

    _rust_ta = getattr(_core, "ta", None)
except ImportError:
    _rust_ta = None

# =============================================================================
# Pure 1D Numerical Kernels
# =============================================================================


def _k_trange(high: list[float], low: list[float], close: list[float]) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.trange(high, low, close)
    n = len(close)
    out: list[float | None] = [None] * n
    if n == 0:
        return out
    out[0] = high[0] - low[0]
    for i in range(1, n):
        h = high[i]
        lo = low[i]
        prev_c = close[i - 1]
        out[i] = max(h - lo, abs(h - prev_c), abs(lo - prev_c))
    return out


def _k_natr(
    high: list[float], low: list[float], close: list[float], period: int = 14
) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.natr(high, low, close, period)
    atr = _k_atr(high, low, close, period)
    n = len(close)
    out: list[float | None] = [None] * n
    for i in range(n):
        a = atr[i]
        c = close[i]
        if a is not None and c != 0.0:
            out[i] = (a / c) * 100.0
    return out


def _k_realized_vol(
    data: list[float], window: int = 20, periods_per_year: int = 252
) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.realized_vol(data, window, True, float(periods_per_year))
    n = len(data)
    out: list[float | None] = [None] * n
    if n <= window:
        return out

    log_returns = [0.0] * n
    for i in range(1, n):
        if data[i] > 0.0 and data[i - 1] > 0.0:
            log_returns[i] = math.log(data[i] / data[i - 1])

    scale = math.sqrt(float(periods_per_year))
    for i in range(window, n):
        win = log_returns[i - window + 1 : i + 1]
        m = sum(win) / float(window)
        # Sample standard deviation ddof=1
        var = sum((x - m) ** 2 for x in win) / float(window - 1)
        out[i] = math.sqrt(max(0.0, var)) * scale

    return out


def _k_parkinson(
    high: list[float], low: list[float], window: int = 20, periods_per_year: int = 252
) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.parkinson(high, low, window, True, float(periods_per_year))
    n = len(high)
    out: list[float | None] = [None] * n
    if n < window or window <= 0:
        return out

    const_factor = 1.0 / (4.0 * math.log(2.0))
    scale = math.sqrt(float(periods_per_year))
    hl_sq = [0.0] * n
    for i in range(n):
        if high[i] > 0.0 and low[i] > 0.0:
            hl_sq[i] = (math.log(high[i] / low[i])) ** 2

    for i in range(window - 1, n):
        win_sum = sum(hl_sq[i - window + 1 : i + 1])
        variance = const_factor * (win_sum / float(window))
        out[i] = math.sqrt(max(0.0, variance)) * scale

    return out


def _k_garman_klass(
    open_p: list[float],
    high: list[float],
    low: list[float],
    close: list[float],
    window: int = 20,
    periods_per_year: int = 252,
) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.garman_klass(
            open_p, high, low, close, window, True, float(periods_per_year)
        )
    n = len(close)
    out: list[float | None] = [None] * n
    if n < window or window <= 0:
        return out

    c1 = 0.5
    c2 = 2.0 * math.log(2.0) - 1.0
    scale = math.sqrt(float(periods_per_year))

    gk_series = [0.0] * n
    for i in range(n):
        if open_p[i] > 0 and high[i] > 0 and low[i] > 0 and close[i] > 0:
            term1 = (math.log(high[i] / low[i])) ** 2
            term2 = (math.log(close[i] / open_p[i])) ** 2
            gk_series[i] = c1 * term1 - c2 * term2

    for i in range(window - 1, n):
        win_mean = sum(gk_series[i - window + 1 : i + 1]) / float(window)
        out[i] = math.sqrt(max(0.0, win_mean)) * scale

    return out


def _k_rogers_satchell(
    open_p: list[float],
    high: list[float],
    low: list[float],
    close: list[float],
    window: int = 20,
    periods_per_year: int = 252,
) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.rogers_satchell(
            open_p, high, low, close, window, True, float(periods_per_year)
        )
    n = len(close)
    out: list[float | None] = [None] * n
    if n < window or window <= 0:
        return out

    scale = math.sqrt(float(periods_per_year))
    rs_series = [0.0] * n
    for i in range(n):
        if open_p[i] > 0 and high[i] > 0 and low[i] > 0 and close[i] > 0:
            u = math.log(high[i] / close[i]) * math.log(high[i] / open_p[i])
            d = math.log(low[i] / close[i]) * math.log(low[i] / open_p[i])
            rs_series[i] = u + d

    for i in range(window - 1, n):
        win_mean = sum(rs_series[i - window + 1 : i + 1]) / float(window)
        out[i] = math.sqrt(max(0.0, win_mean)) * scale

    return out


def _k_yang_zhang(
    open_p: list[float],
    high: list[float],
    low: list[float],
    close: list[float],
    window: int = 20,
    periods_per_year: int = 252,
    k: float = 0.34,
) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.yang_zhang(open_p, high, low, close, window, True, float(periods_per_year))
    n = len(close)
    out: list[float | None] = [None] * n
    if n <= window or window <= 1:
        return out

    scale = math.sqrt(float(periods_per_year))
    overnight = [0.0] * n
    open_to_close = [0.0] * n
    rs_vals = [0.0] * n

    for i in range(1, n):
        if open_p[i] > 0 and close[i - 1] > 0:
            overnight[i] = math.log(open_p[i] / close[i - 1])
        if close[i] > 0 and open_p[i] > 0:
            open_to_close[i] = math.log(close[i] / open_p[i])
        if open_p[i] > 0 and high[i] > 0 and low[i] > 0 and close[i] > 0:
            u = math.log(high[i] / close[i]) * math.log(high[i] / open_p[i])
            d = math.log(low[i] / close[i]) * math.log(low[i] / open_p[i])
            rs_vals[i] = u + d

    for i in range(window, n):
        win_o = overnight[i - window + 1 : i + 1]
        win_c = open_to_close[i - window + 1 : i + 1]
        win_rs = rs_vals[i - window + 1 : i + 1]

        m_o = sum(win_o) / float(window)
        var_o = sum((x - m_o) ** 2 for x in win_o) / float(window - 1)

        m_c = sum(win_c) / float(window)
        var_c = sum((x - m_c) ** 2 for x in win_c) / float(window - 1)

        mean_rs = sum(win_rs) / float(window)

        total_var = var_o + k * var_c + (1.0 - k) * mean_rs
        out[i] = math.sqrt(max(0.0, total_var)) * scale

    return out


def _k_chaikin_vol(
    high: list[float], low: list[float], period: int = 10, change_period: int = 10
) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.chaikin_vol(high, low, period, change_period)
    n = len(high)
    out: list[float | None] = [None] * n
    hl = [high[i] - low[i] for i in range(n)]
    ema_hl = _k_ema(hl, period)

    start = period - 1 + change_period
    for i in range(start, n):
        prev = ema_hl[i - change_period]
        cur = ema_hl[i]
        if prev is not None and cur is not None and prev != 0.0:
            out[i] = ((cur - prev) / prev) * 100.0

    return out


def _k_ulcer_index(data: list[float], window: int = 14) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.ulcer_index(data, window)
    n = len(data)
    out: list[float | None] = [None] * n
    if n < window or window <= 0:
        return out

    for i in range(window - 1, n):
        win = data[i - window + 1 : i + 1]
        max_p = max(win)
        if max_p > 0.0:
            sq_drawdowns = [(((p - max_p) / max_p) * 100.0) ** 2 for p in win]
            mean_sq = sum(sq_drawdowns) / float(window)
            out[i] = math.sqrt(mean_sq)
        else:
            out[i] = 0.0

    return out


def _k_mass_index(
    high: list[float], low: list[float], fast: int = 9, slow: int = 9, period: int = 25
) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.mass_index(high, low, fast, slow if slow != 9 else period)
    n = len(high)
    out: list[float | None] = [None] * n
    hl = [high[i] - low[i] for i in range(n)]
    e1 = _k_ema(hl, fast)

    valid_e1_idx = [i for i, v in enumerate(e1) if v is not None]
    if len(valid_e1_idx) < slow:
        return out

    sub_e1 = [e1[i] for i in valid_e1_idx]  # type: ignore
    e2_sub = _k_ema(sub_e1, slow)

    ratios: list[float] = []
    ratio_orig_idx: list[int] = []
    for sub_i, orig_i in enumerate(valid_e1_idx):
        sig = e2_sub[sub_i]
        val = sub_e1[sub_i]
        if sig is not None and sig != 0.0:
            ratios.append(val / sig)
            ratio_orig_idx.append(orig_i)

    if len(ratios) < period:
        return out

    s = sum(ratios[:period])
    out[ratio_orig_idx[period - 1]] = s
    for i in range(period, len(ratios)):
        s += ratios[i] - ratios[i - period]
        out[ratio_orig_idx[i]] = s

    return out


# =============================================================================
# Public TA Operators
# =============================================================================


@ta_op(kind="ts", memory="finite", tier=1, outputs=("trange",))
def ts_trange(high: Series, low: Series, close: Series) -> Series:
    """True Range (matches TA-Lib TRANGE)."""
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    return _apply_ts_kernel(_k_trange, h, lo, c, output_names=("trange",))  # type: ignore


@ta_op(kind="ts", memory="decaying", tier=1, outputs=("atr",))
def ts_atr(high: Series, low: Series, close: Series, period: int = 14) -> Series:
    """Average True Range (matches TA-Lib ATR)."""
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    return _apply_ts_kernel(_k_atr, h, lo, c, period=period, output_names=("atr",))  # type: ignore


@ta_op(kind="ts", memory="decaying", tier=1, outputs=("natr",))
def ts_natr(high: Series, low: Series, close: Series, period: int = 14) -> Series:
    """Normalized Average True Range in percent (matches TA-Lib NATR)."""
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    return _apply_ts_kernel(_k_natr, h, lo, c, period=period, output_names=("natr",))  # type: ignore


@ta_op(kind="ts", memory="finite", tier=1, outputs=("realized_vol",))
def ts_realized_vol(x: Series, window: int = 20, periods_per_year: int = 252) -> Series:
    """Realized Volatility annualized from rolling log returns."""
    s = _ensure_series(x)
    return _apply_ts_kernel(
        _k_realized_vol,
        s,
        window=window,
        periods_per_year=periods_per_year,
        output_names=("realized_vol",),
    )


@ta_op(kind="ts", memory="finite", tier=1, outputs=("parkinson",))
def ts_parkinson(
    high: Series, low: Series, window: int = 20, periods_per_year: int = 252
) -> Series:
    """Parkinson extreme-value volatility estimator."""
    h = _ensure_series(high)
    lo = _ensure_series(low)
    return _apply_ts_kernel(
        _k_parkinson,
        h,
        lo,
        window=window,
        periods_per_year=periods_per_year,
        output_names=("parkinson",),
    )  # type: ignore


@ta_op(kind="ts", memory="finite", tier=2, outputs=("garman_klass",))
def ts_garman_klass(
    open: Series,
    high: Series,
    low: Series,
    close: Series,
    window: int = 20,
    periods_per_year: int = 252,
) -> Series:
    """Garman-Klass volatility estimator."""
    o = _ensure_series(open)
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    return _apply_ts_kernel(
        _k_garman_klass,
        o,
        h,
        lo,
        c,
        window=window,
        periods_per_year=periods_per_year,
        output_names=("garman_klass",),
    )  # type: ignore


@ta_op(kind="ts", memory="finite", tier=2, outputs=("rogers_satchell",))
def ts_rogers_satchell(
    open: Series,
    high: Series,
    low: Series,
    close: Series,
    window: int = 20,
    periods_per_year: int = 252,
) -> Series:
    """Rogers-Satchell non-zero-drift volatility estimator."""
    o = _ensure_series(open)
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    return _apply_ts_kernel(
        _k_rogers_satchell,
        o,
        h,
        lo,
        c,
        window=window,
        periods_per_year=periods_per_year,
        output_names=("rogers_satchell",),
    )  # type: ignore


@ta_op(kind="ts", memory="finite", tier=2, outputs=("yang_zhang",))
def ts_yang_zhang(
    open: Series,
    high: Series,
    low: Series,
    close: Series,
    window: int = 20,
    periods_per_year: int = 252,
    k: float = 0.34,
) -> Series:
    """Yang-Zhang minimum-variance composite volatility estimator."""
    o = _ensure_series(open)
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    return _apply_ts_kernel(
        _k_yang_zhang,
        o,
        h,
        lo,
        c,
        window=window,
        periods_per_year=periods_per_year,
        k=k,
        output_names=("yang_zhang",),
    )  # type: ignore


@ta_op(kind="ts", memory="decaying", tier=2, outputs=("chaikin_vol",))
def ts_chaikin_vol(high: Series, low: Series, period: int = 10, change_period: int = 10) -> Series:
    """Chaikin Volatility indicator."""
    h = _ensure_series(high)
    lo = _ensure_series(low)
    return _apply_ts_kernel(
        _k_chaikin_vol,
        h,
        lo,
        period=period,
        change_period=change_period,
        output_names=("chaikin_vol",),
    )  # type: ignore


@ta_op(kind="ts", memory="finite", tier=2, outputs=("ulcer_index",))
def ts_ulcer_index(close: Series, window: int = 14) -> Series:
    """Ulcer Index downside risk volatility indicator."""
    c = _ensure_series(close)
    return _apply_ts_kernel(_k_ulcer_index, c, window=window, output_names=("ulcer_index",))


@ta_op(kind="ts", memory="decaying", tier=2, outputs=("mass_index",))
def ts_mass_index(
    high: Series, low: Series, fast: int = 9, slow: int = 9, period: int = 25
) -> Series:
    """Mass Index volatility bulge indicator (matches TA-Lib MASSI)."""
    h = _ensure_series(high)
    lo = _ensure_series(low)
    return _apply_ts_kernel(
        _k_mass_index, h, lo, fast=fast, slow=slow, period=period, output_names=("mass_index",)
    )  # type: ignore


__all__ = [
    "ts_atr",
    "ts_chaikin_vol",
    "ts_garman_klass",
    "ts_mass_index",
    "ts_natr",
    "ts_parkinson",
    "ts_realized_vol",
    "ts_rogers_satchell",
    "ts_trange",
    "ts_ulcer_index",
    "ts_yang_zhang",
]
