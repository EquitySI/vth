"""Mathematical and Single-Bar Transformations (ta.tf_*).

Includes price transformations (typical price, median price, weighted close, average price),
returns (simple and log), series clipping, scaling, and Heikin-Ashi candlestick transformation.
"""

import math

import polars as pl

from vector_trading.core.series import Series
from vector_trading.ta.registry import _apply_ts_kernel, _ensure_series, ta_op

try:
    from vector_trading import _core

    _rust_ta = getattr(_core, "ta", None)
except ImportError:
    _rust_ta = None


@ta_op(kind="tf", memory="finite", tier=1, outputs=("returns",))
def tf_returns(x: Series | str, period: int = 1) -> Series:
    """Simple returns over lookback period: (x - x.shift(period)) / x.shift(period)."""

    def kernel(s: list[float]) -> list[float | None]:
        if _rust_ta is not None and hasattr(_rust_ta, "returns"):
            return _rust_ta.returns(s, period)
        out: list[float | None] = [None] * len(s)
        for i in range(period, len(s)):
            prev = s[i - period]
            cur = s[i]
            if prev is not None and cur is not None and prev != 0.0:
                out[i] = (cur - prev) / prev
        return out

    s = _ensure_series(x)
    return _apply_ts_kernel(kernel, s, output_names=("returns",))


@ta_op(kind="tf", memory="finite", tier=1, outputs=("log_returns",))
def tf_log_returns(x: Series | str, period: int = 1) -> Series:
    """Logarithmic returns over lookback period: ln(x / x.shift(period))."""

    def kernel(s: list[float]) -> list[float | None]:
        if _rust_ta is not None and hasattr(_rust_ta, "log_returns"):
            return _rust_ta.log_returns(s, period)
        out: list[float | None] = [None] * len(s)
        for i in range(period, len(s)):
            prev = s[i - period]
            cur = s[i]
            if prev is not None and cur is not None and prev > 0.0 and cur > 0.0:
                out[i] = math.log(cur / prev)
        return out

    s = _ensure_series(x)
    return _apply_ts_kernel(kernel, s, output_names=("log_returns",))


@ta_op(kind="tf", memory="finite", tier=1, outputs=("typical_price",))
def tf_typical_price(
    high: Series | str = "high",
    low: Series | str = "low",
    close: Series | str = "close",
) -> Series:
    """Typical price: (H + L + C) / 3."""

    def kernel(h: list[float], lo: list[float], c: list[float]) -> list[float]:
        if _rust_ta is not None and hasattr(_rust_ta, "typical_price"):
            return _rust_ta.typical_price(h, lo, c)
        return [(h_i + l_i + c_i) / 3.0 for h_i, l_i, c_i in zip(h, lo, c, strict=False)]

    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    return _apply_ts_kernel(kernel, h, lo, c, output_names=("typical_price",))


@ta_op(kind="tf", memory="finite", tier=1, outputs=("median_price",))
def tf_median_price(
    high: Series | str = "high",
    low: Series | str = "low",
) -> Series:
    """Median price: (H + L) / 2."""

    def kernel(h: list[float], lo: list[float]) -> list[float]:
        if _rust_ta is not None and hasattr(_rust_ta, "median_price"):
            return _rust_ta.median_price(h, lo)
        return [(h_i + l_i) / 2.0 for h_i, l_i in zip(h, lo, strict=False)]

    h = _ensure_series(high)
    lo = _ensure_series(low)
    return _apply_ts_kernel(kernel, h, lo, output_names=("median_price",))


@ta_op(kind="tf", memory="finite", tier=1, outputs=("weighted_close",))
def tf_weighted_close(
    high: Series | str = "high",
    low: Series | str = "low",
    close: Series | str = "close",
) -> Series:
    """Weighted close price: (H + L + 2 * C) / 4."""

    def kernel(h: list[float], lo: list[float], c: list[float]) -> list[float]:
        if _rust_ta is not None and hasattr(_rust_ta, "weighted_close"):
            return _rust_ta.weighted_close(h, lo, c)
        return [(h_i + l_i + 2.0 * c_i) / 4.0 for h_i, l_i, c_i in zip(h, lo, c, strict=False)]

    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    return _apply_ts_kernel(kernel, h, lo, c, output_names=("weighted_close",))


@ta_op(kind="tf", memory="finite", tier=1, outputs=("average_price",))
def tf_average_price(
    open: Series | str = "open",
    high: Series | str = "high",
    low: Series | str = "low",
    close: Series | str = "close",
) -> Series:
    """Average price: (O + H + L + C) / 4."""

    def kernel(o: list[float], h: list[float], lo: list[float], c: list[float]) -> list[float]:
        if _rust_ta is not None and hasattr(_rust_ta, "average_price"):
            return _rust_ta.average_price(o, h, lo, c)
        return [
            (o_i + h_i + l_i + c_i) / 4.0 for o_i, h_i, l_i, c_i in zip(o, h, lo, c, strict=False)
        ]

    o = _ensure_series(open)
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    return _apply_ts_kernel(kernel, o, h, lo, c, output_names=("average_price",))


@ta_op(kind="tf", memory="finite", tier=1, outputs=("log",))
def tf_log(s: Series) -> Series:
    """Natural logarithm of series."""
    return _ensure_series(s).log()


@ta_op(kind="tf", memory="finite", tier=1, outputs=("pct_change",))
def tf_pct_change(s: Series, periods: int = 1) -> Series:
    """Percentage change over periods."""
    return tf_returns(s, period=periods)


@ta_op(kind="tf", memory="finite", tier=1, outputs=("diff",))
def tf_diff(s: Series, periods: int = 1) -> Series:
    """Discrete difference over periods."""

    def kernel(raw: list[float]) -> list[float | None]:
        if _rust_ta is not None and hasattr(_rust_ta, "diff"):
            return _rust_ta.diff(raw, periods)
        out: list[float | None] = [None] * len(raw)
        for i in range(periods, len(raw)):
            if raw[i] is not None and raw[i - periods] is not None:
                out[i] = raw[i] - raw[i - periods]
        return out

    raw_s = _ensure_series(s)
    return _apply_ts_kernel(kernel, raw_s, output_names=("diff",))


@ta_op(kind="tf", memory="finite", tier=1, outputs=("clip",))
def tf_clip(s: Series, lower: float | None = None, upper: float | None = None) -> Series:
    """Clip values between lower and upper bounds."""
    return _ensure_series(s).clip(lower=lower, upper=upper)


@ta_op(kind="tf", memory="finite", tier=1, outputs=("scale",))
def tf_scale(s: Series, min_val: float = 0.0, max_val: float = 1.0) -> Series:
    """Min-Max scale series into [min_val, max_val]."""
    s = _ensure_series(s)
    min_s = s._s.min()
    max_s = s._s.max()
    rng = (max_s - min_s) if (max_s is not None and min_s is not None and max_s != min_s) else 1e-12
    scaled = (s._s - min_s) / rng
    res = scaled * (max_val - min_val) + min_val
    return Series(res, name=s.name, parent=s.parent)


@ta_op(kind="tf", memory="decaying", tier=2, outputs=("ha_open", "ha_high", "ha_low", "ha_close"))
def tf_heikin_ashi(
    open: Series | str = "open",
    high: Series | str = "high",
    low: Series | str = "low",
    close: Series | str = "close",
) -> tuple[Series, Series, Series, Series]:
    """Heikin-Ashi candlestick transform.

    Returns:
        (ha_open, ha_high, ha_low, ha_close)
    """

    def kernel(o_s: list[float], h_s: list[float], lo_s: list[float], c_s: list[float]):
        if _rust_ta is not None and hasattr(_rust_ta, "heikin_ashi"):
            ho, hh, hl, hc = _rust_ta.heikin_ashi(o_s, h_s, lo_s, c_s)
            return (
                pl.Series("ha_open", ho, dtype=pl.Float64),
                pl.Series("ha_high", hh, dtype=pl.Float64),
                pl.Series("ha_low", hl, dtype=pl.Float64),
                pl.Series("ha_close", hc, dtype=pl.Float64),
            )
        n = len(o_s)
        if n == 0:
            return [], [], [], []

        o_vals = o_s if isinstance(o_s, list) else o_s.to_list()
        h_vals = h_s if isinstance(h_s, list) else h_s.to_list()
        l_vals = lo_s if isinstance(lo_s, list) else lo_s.to_list()
        c_vals = c_s if isinstance(c_s, list) else c_s.to_list()

        ha_o = [0.0] * n
        ha_h = [0.0] * n
        ha_l = [0.0] * n
        ha_c = [0.0] * n

        prev_o = None
        prev_c = None

        for i in range(n):
            o_i = o_vals[i]
            h_i = h_vals[i]
            l_i = l_vals[i]
            c_i = c_vals[i]

            if o_i is None or h_i is None or l_i is None or c_i is None:
                ha_o[i] = None
                ha_h[i] = None
                ha_l[i] = None
                ha_c[i] = None
                continue

            c_trans = (o_i + h_i + l_i + c_i) / 4.0
            if prev_o is None or prev_c is None:
                o_trans = (o_i + c_i) / 2.0
            else:
                o_trans = (prev_o + prev_c) / 2.0

            h_trans = max(h_i, o_trans, c_trans)
            l_trans = min(l_i, o_trans, c_trans)

            ha_o[i] = o_trans
            ha_h[i] = h_trans
            ha_l[i] = l_trans
            ha_c[i] = c_trans

            prev_o = o_trans
            prev_c = c_trans

        return (
            pl.Series("ha_open", ha_o, dtype=pl.Float64),
            pl.Series("ha_high", ha_h, dtype=pl.Float64),
            pl.Series("ha_low", ha_l, dtype=pl.Float64),
            pl.Series("ha_close", ha_c, dtype=pl.Float64),
        )

    o = _ensure_series(open)
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    return _apply_ts_kernel(
        kernel, o, h, lo, c, output_names=("ha_open", "ha_high", "ha_low", "ha_close")
    )
