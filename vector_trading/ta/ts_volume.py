"""Time-Series Volume Operators (ta.ts_*)."""

from __future__ import annotations

from vector_trading.core.series import Series
from vector_trading.ta.registry import _apply_ts_kernel, _ensure_series, ta_op
from vector_trading.ta.ts_trend import _k_ema, _k_sma

try:
    from vector_trading import _core

    _rust_ta = getattr(_core, "ta", None)
except ImportError:
    _rust_ta = None

# =============================================================================
# Pure 1D Numerical Kernels
# =============================================================================


def _k_obv(close: list[float], volume: list[float]) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.obv(close, volume)
    n = len(close)
    out: list[float | None] = [None] * n
    if n == 0:
        return out
    cur = volume[0]
    out[0] = cur
    for i in range(1, n):
        if close[i] > close[i - 1]:
            cur += volume[i]
        elif close[i] < close[i - 1]:
            cur -= volume[i]
        out[i] = cur
    return out


def _k_vwma(close: list[float], volume: list[float], window: int = 20) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.vwma(close, volume, window)
    n = len(close)
    out: list[float | None] = [None] * n
    if n < window or window <= 0:
        return out
    pv = [c * v for c, v in zip(close, volume, strict=False)]
    s_pv = sum(pv[:window])
    s_v = sum(volume[:window])
    out[window - 1] = s_pv / s_v if s_v != 0.0 else close[window - 1]

    for i in range(window, n):
        s_pv += pv[i] - pv[i - window]
        s_v += volume[i] - volume[i - window]
        out[i] = s_pv / s_v if s_v != 0.0 else close[i]

    return out


def _k_mfi(
    high: list[float], low: list[float], close: list[float], volume: list[float], period: int = 14
) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.mfi(high, low, close, volume, period)
    n = len(close)
    out: list[float | None] = [None] * n
    if n <= period or period <= 0:
        return out

    tp = [(high[i] + low[i] + close[i]) / 3.0 for i in range(n)]
    pos_flow = [0.0] * n
    neg_flow = [0.0] * n

    for i in range(1, n):
        rmf = tp[i] * volume[i]
        if tp[i] > tp[i - 1]:
            pos_flow[i] = rmf
        elif tp[i] < tp[i - 1]:
            neg_flow[i] = rmf

    for i in range(period, n):
        pos_sum = sum(pos_flow[i - period + 1 : i + 1])
        neg_sum = sum(neg_flow[i - period + 1 : i + 1])
        total = pos_sum + neg_sum
        out[i] = 100.0 * (pos_sum / total) if total != 0.0 else 50.0

    return out


def _k_cmf(
    high: list[float], low: list[float], close: list[float], volume: list[float], period: int = 20
) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.cmf(high, low, close, volume, period)
    n = len(close)
    out: list[float | None] = [None] * n
    if n < period or period <= 0:
        return out

    mfv = [0.0] * n
    for i in range(n):
        hl = high[i] - low[i]
        if hl > 0.0:
            clv = ((close[i] - low[i]) - (high[i] - close[i])) / hl
            mfv[i] = clv * volume[i]

    for i in range(period - 1, n):
        win_mfv = sum(mfv[i - period + 1 : i + 1])
        win_vol = sum(volume[i - period + 1 : i + 1])
        out[i] = win_mfv / win_vol if win_vol != 0.0 else 0.0

    return out


def _k_addv(close: list[float], volume: list[float], window: int = 20) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.addv(close, volume, window)
    traded_val = [c * v for c, v in zip(close, volume, strict=False)]
    return _k_sma(traded_val, window)


def _k_amihud(close: list[float], volume: list[float], window: int = 20) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.amihud(close, volume, window)
    n = len(close)
    out: list[float | None] = [None] * n
    if n <= window or window <= 0:
        return out

    ratio = [0.0] * n
    for i in range(1, n):
        val = close[i] * volume[i]
        if val > 0.0 and close[i - 1] > 0.0:
            ret = abs((close[i] - close[i - 1]) / close[i - 1])
            ratio[i] = ret / val

    for i in range(window, n):
        win = ratio[i - window + 1 : i + 1]
        out[i] = sum(win) / float(window)

    return out


def _k_ad(
    high: list[float], low: list[float], close: list[float], volume: list[float]
) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.ad(high, low, close, volume)
    n = len(close)
    out: list[float | None] = [None] * n
    cur = 0.0
    for i in range(n):
        hl = high[i] - low[i]
        clv = ((close[i] - low[i]) - (high[i] - close[i])) / hl if hl > 0.0 else 0.0
        cur += clv * volume[i]
        out[i] = cur
    return out


def _k_adosc(
    high: list[float],
    low: list[float],
    close: list[float],
    volume: list[float],
    fast: int = 3,
    slow: int = 10,
) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.adosc(high, low, close, volume, fast, slow)
    n = len(close)
    out: list[float | None] = [None] * n
    lookback = max(fast, slow) - 1
    if n <= lookback or fast <= 0 or slow <= 0:
        return out

    k_fast = 2.0 / (fast + 1.0)
    k_slow = 2.0 / (slow + 1.0)

    ad = 0.0
    fast_avg: float | None = None
    slow_avg: float | None = None

    for i in range(n):
        hl = high[i] - low[i]
        clv = ((close[i] - low[i]) - (high[i] - close[i])) / hl if hl > 0.0 else 0.0
        ad += clv * volume[i]

        if fast_avg is None:
            fast_avg = ad
            slow_avg = ad
        else:
            fast_avg += k_fast * (ad - fast_avg)
            slow_avg += k_slow * (ad - slow_avg)

        if i >= lookback:
            out[i] = fast_avg - slow_avg

    return out


def _k_pvt(close: list[float], volume: list[float]) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.pvt(close, volume)
    n = len(close)
    out: list[float | None] = [None] * n
    if n == 0:
        return out
    cur = 0.0
    out[0] = cur
    for i in range(1, n):
        prev_c = close[i - 1]
        if prev_c != 0.0:
            cur += volume[i] * ((close[i] - prev_c) / prev_c)
        out[i] = cur
    return out


def _k_force_index(close: list[float], volume: list[float], period: int = 13) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.force_index(close, volume, period)
    n = len(close)
    raw_fi = [0.0] * n
    for i in range(1, n):
        raw_fi[i] = (close[i] - close[i - 1]) * volume[i]
    return _k_ema(raw_fi, period)


def _k_volume_osc(volume: list[float], fast: int = 14, slow: int = 28) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.volume_osc(volume, fast, slow)
    f = _k_sma(volume, fast)
    s = _k_sma(volume, slow)
    n = len(volume)
    out: list[float | None] = [None] * n
    for i in range(n):
        f_val = f[i]
        s_val = s[i]
        if f_val is not None and s_val is not None and s_val != 0.0:
            out[i] = ((f_val - s_val) / s_val) * 100.0
    return out


def _k_eom(
    high: list[float],
    low: list[float],
    volume: list[float],
    window: int = 14,
    divisor: float = 10000.0,
) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.eom(high, low, volume, window, divisor)
    n = len(high)
    raw_eom = [0.0] * n
    for i in range(1, n):
        hl = high[i] - low[i]
        dm = ((high[i] + low[i]) / 2.0) - ((high[i - 1] + low[i - 1]) / 2.0)
        box_ratio = (volume[i] / divisor) / hl if hl > 0.0 else 0.0
        raw_eom[i] = (dm / box_ratio) if box_ratio > 0.0 else 0.0

    return _k_sma(raw_eom, window)


def _k_vwap(
    high: list[float], low: list[float], close: list[float], volume: list[float], window: int = 20
) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.vwap(high, low, close, volume, window)
    tp = [(h + lo + c) / 3.0 for h, lo, c in zip(high, low, close, strict=False)]
    return _k_vwma(tp, volume, window)


def _k_anchored_vwap(
    high: list[float], low: list[float], close: list[float], volume: list[float], anchor: list[bool]
) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.anchored_vwap(high, low, close, volume, anchor)
    n = len(close)
    out: list[float | None] = [None] * n
    cum_pv = 0.0
    cum_v = 0.0

    for i in range(n):
        if anchor[i]:
            cum_pv = 0.0
            cum_v = 0.0
        tp = (high[i] + low[i] + close[i]) / 3.0
        cum_pv += tp * volume[i]
        cum_v += volume[i]
        out[i] = cum_pv / cum_v if cum_v > 0.0 else close[i]

    return out


# =============================================================================
# Public TA Operators
# =============================================================================


@ta_op(kind="ts", memory="cumulative", tier=1, outputs=("obv",))
def ts_obv(close: Series, volume: Series) -> Series:
    """On-Balance Volume (matches TA-Lib OBV)."""
    c = _ensure_series(close)
    v = _ensure_series(volume)
    return _apply_ts_kernel(_k_obv, c, v, output_names=("obv",))  # type: ignore


@ta_op(kind="ts", memory="finite", tier=1, outputs=("vwma",))
def ts_vwma(close: Series, volume: Series, window: int = 20) -> Series:
    """Volume-Weighted Moving Average."""
    c = _ensure_series(close)
    v = _ensure_series(volume)
    return _apply_ts_kernel(_k_vwma, c, v, window=window, output_names=("vwma",))  # type: ignore


@ta_op(kind="ts", memory="finite", tier=1, outputs=("mfi",))
def ts_mfi(high: Series, low: Series, close: Series, volume: Series, period: int = 14) -> Series:
    """Money Flow Index in [0, 100] (matches TA-Lib MFI)."""
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    v = _ensure_series(volume)
    return _apply_ts_kernel(_k_mfi, h, lo, c, v, period=period, output_names=("mfi",))  # type: ignore


@ta_op(kind="ts", memory="finite", tier=1, outputs=("cmf",))
def ts_cmf(high: Series, low: Series, close: Series, volume: Series, period: int = 20) -> Series:
    """Chaikin Money Flow."""
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    v = _ensure_series(volume)
    return _apply_ts_kernel(_k_cmf, h, lo, c, v, period=period, output_names=("cmf",))  # type: ignore


@ta_op(kind="ts", memory="finite", tier=1, outputs=("addv",))
def ts_addv(close: Series, volume: Series, window: int = 20) -> Series:
    """Average Daily Traded / Dollar Value."""
    c = _ensure_series(close)
    v = _ensure_series(volume)
    return _apply_ts_kernel(_k_addv, c, v, window=window, output_names=("addv",))  # type: ignore


@ta_op(kind="ts", memory="finite", tier=1, outputs=("amihud",))
def ts_amihud(close: Series, volume: Series, window: int = 20) -> Series:
    """Amihud Illiquidity Ratio."""
    c = _ensure_series(close)
    v = _ensure_series(volume)
    return _apply_ts_kernel(_k_amihud, c, v, window=window, output_names=("amihud",))  # type: ignore


@ta_op(kind="ts", memory="cumulative", tier=2, outputs=("ad",))
def ts_ad(high: Series, low: Series, close: Series, volume: Series) -> Series:
    """Chaikin Accumulation/Distribution Line (matches TA-Lib AD)."""
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    v = _ensure_series(volume)
    return _apply_ts_kernel(_k_ad, h, lo, c, v, output_names=("ad",))  # type: ignore


@ta_op(kind="ts", memory="decaying", tier=2, outputs=("adosc",))
def ts_adosc(
    high: Series, low: Series, close: Series, volume: Series, fast: int = 3, slow: int = 10
) -> Series:
    """Chaikin A/D Oscillator (matches TA-Lib ADOSC)."""
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    v = _ensure_series(volume)
    return _apply_ts_kernel(_k_adosc, h, lo, c, v, fast=fast, slow=slow, output_names=("adosc",))  # type: ignore


@ta_op(kind="ts", memory="cumulative", tier=2, outputs=("pvt",))
def ts_pvt(close: Series, volume: Series) -> Series:
    """Price-Volume Trend (PVT)."""
    c = _ensure_series(close)
    v = _ensure_series(volume)
    return _apply_ts_kernel(_k_pvt, c, v, output_names=("pvt",))  # type: ignore


@ta_op(kind="ts", memory="decaying", tier=2, outputs=("force_index",))
def ts_force_index(close: Series, volume: Series, period: int = 13) -> Series:
    """Elder's Force Index."""
    c = _ensure_series(close)
    v = _ensure_series(volume)
    return _apply_ts_kernel(_k_force_index, c, v, period=period, output_names=("force_index",))  # type: ignore


@ta_op(kind="ts", memory="finite", tier=2, outputs=("volume_osc",))
def ts_volume_osc(volume: Series, fast: int = 14, slow: int = 28) -> Series:
    """Percentage Volume Oscillator (matches TA-Lib PVO)."""
    v = _ensure_series(volume)
    return _apply_ts_kernel(_k_volume_osc, v, fast=fast, slow=slow, output_names=("volume_osc",))


@ta_op(kind="ts", memory="finite", tier=2, outputs=("eom",))
def ts_eom(
    high: Series, low: Series, volume: Series, window: int = 14, divisor: float = 10000.0
) -> Series:
    """Ease of Movement (matches TA-Lib EMV)."""
    h = _ensure_series(high)
    lo = _ensure_series(low)
    v = _ensure_series(volume)
    return _apply_ts_kernel(_k_eom, h, lo, v, window=window, divisor=divisor, output_names=("eom",))  # type: ignore


@ta_op(kind="ts", memory="finite", tier=2, outputs=("vwap",))
def ts_vwap(high: Series, low: Series, close: Series, volume: Series, window: int = 20) -> Series:
    """Rolling Volume-Weighted Average Price."""
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    v = _ensure_series(volume)
    return _apply_ts_kernel(_k_vwap, h, lo, c, v, window=window, output_names=("vwap",))  # type: ignore


@ta_op(kind="ts", memory="cumulative", tier=2, outputs=("anchored_vwap",))
def ts_anchored_vwap(
    high: Series, low: Series, close: Series, volume: Series, anchor: Series
) -> Series:
    """Anchored or Session VWAP reset when anchor is True."""
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    v = _ensure_series(volume)
    a = _ensure_series(anchor)
    return _apply_ts_kernel(_k_anchored_vwap, h, lo, c, v, a, output_names=("anchored_vwap",))  # type: ignore


__all__ = [
    "ts_ad",
    "ts_addv",
    "ts_adosc",
    "ts_amihud",
    "ts_anchored_vwap",
    "ts_cmf",
    "ts_eom",
    "ts_force_index",
    "ts_mfi",
    "ts_obv",
    "ts_pvt",
    "ts_volume_osc",
    "ts_vwap",
    "ts_vwma",
]
