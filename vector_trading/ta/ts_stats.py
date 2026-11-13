"""Time-Series Statistics Operators (ta.ts_*)."""

from __future__ import annotations

import math

from vector_trading.core.series import Series
from vector_trading.ta.registry import _apply_ts_kernel, _ensure_series, ta_op
from vector_trading.ta.ts_trend import _k_wma

try:
    from vector_trading import _core

    _rust_ta = getattr(_core, "ta", None)
except ImportError:
    _rust_ta = None

# =============================================================================
# Pure 1D Numerical Kernels
# =============================================================================


def _k_sum(data: list[float], window: int = 20) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.sum(data, window)
    n = len(data)
    out: list[float | None] = [None] * n
    if n < window or window <= 0:
        return out
    s = sum(data[:window])
    out[window - 1] = s
    for i in range(window, n):
        s += data[i] - data[i - window]
        out[i] = s
    return out


def _k_std(data: list[float], window: int = 20, ddof: int = 1) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.std(data, window, ddof)
    n = len(data)
    out: list[float | None] = [None] * n
    if n < window or window <= ddof:
        return out
    denom = float(window - ddof)
    for i in range(window - 1, n):
        win = data[i - window + 1 : i + 1]
        m = sum(win) / float(window)
        var = sum((x - m) ** 2 for x in win) / denom
        out[i] = math.sqrt(max(0.0, var))
    return out


def _k_var(data: list[float], window: int = 20, ddof: int = 1) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.var(data, window, ddof)
    n = len(data)
    out: list[float | None] = [None] * n
    if n < window or window <= ddof:
        return out
    denom = float(window - ddof)
    for i in range(window - 1, n):
        win = data[i - window + 1 : i + 1]
        m = sum(win) / float(window)
        out[i] = max(0.0, sum((x - m) ** 2 for x in win) / denom)
    return out


def _k_min(data: list[float], window: int = 20) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.min(data, window)
    n = len(data)
    out: list[float | None] = [None] * n
    for i in range(window - 1, n):
        out[i] = min(data[i - window + 1 : i + 1])
    return out


def _k_max(data: list[float], window: int = 20) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.max(data, window)
    n = len(data)
    out: list[float | None] = [None] * n
    for i in range(window - 1, n):
        out[i] = max(data[i - window + 1 : i + 1])
    return out


def _k_median(data: list[float], window: int = 20) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.median(data, window)
    n = len(data)
    out: list[float | None] = [None] * n
    mid = window // 2
    for i in range(window - 1, n):
        win = sorted(data[i - window + 1 : i + 1])
        if window % 2 == 1:
            out[i] = win[mid]
        else:
            out[i] = (win[mid - 1] + win[mid]) / 2.0
    return out


def _k_argmax(data: list[float], window: int = 20) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.argmax(data, window)
    n = len(data)
    out: list[float | None] = [None] * n
    for i in range(window - 1, n):
        win = data[i - window + 1 : i + 1]
        max_val = win[0]
        max_idx = 0
        for j in range(1, window):
            if win[j] >= max_val:
                max_val = win[j]
                max_idx = j
        out[i] = float(window - 1 - max_idx)
    return out


def _k_argmin(data: list[float], window: int = 20) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.argmin(data, window)
    n = len(data)
    out: list[float | None] = [None] * n
    for i in range(window - 1, n):
        win = data[i - window + 1 : i + 1]
        min_val = win[0]
        min_idx = 0
        for j in range(1, window):
            if win[j] <= min_val:
                min_val = win[j]
                min_idx = j
        out[i] = float(window - 1 - min_idx)
    return out


def _k_quantile(data: list[float], window: int = 20, q: float = 0.5) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.quantile(data, window, q)
    n = len(data)
    out: list[float | None] = [None] * n
    if n < window or window <= 0:
        return out
    idx = max(0, min(window - 1, int(q * (window - 1))))
    for i in range(window - 1, n):
        win = sorted(data[i - window + 1 : i + 1])
        out[i] = win[idx]
    return out


def _k_rank(data: list[float], window: int = 20) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.rank(data, window)
    n = len(data)
    out: list[float | None] = [None] * n
    if n < window or window <= 1:
        return out
    for i in range(window - 1, n):
        win = data[i - window + 1 : i + 1]
        cur = win[-1]
        # Percentile rank of newest value in [0, 1]
        rank_count = sum(1 for x in win if x < cur) + 0.5 * sum(1 for x in win if x == cur)
        out[i] = max(0.0, min(1.0, (rank_count - 1.0) / float(window - 1)))
    return out


def _k_zscore(data: list[float], window: int = 20, ddof: int = 1) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.zscore(data, window, ddof)
    n = len(data)
    out: list[float | None] = [None] * n
    if n < window or window <= ddof:
        return out
    denom = float(window - ddof)
    for i in range(window - 1, n):
        win = data[i - window + 1 : i + 1]
        m = sum(win) / float(window)
        var = sum((x - m) ** 2 for x in win) / denom
        std = math.sqrt(max(0.0, var))
        out[i] = (data[i] - m) / std if std > 1e-14 else 0.0
    return out


def _k_skew(data: list[float], window: int = 30) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.skew(data, window)
    n = len(data)
    out: list[float | None] = [None] * n
    if n < window or window <= 2:
        return out
    (window * math.sqrt(float(window - 1))) / float(window - 2) if window > 2 else 1.0
    for i in range(window - 1, n):
        win = data[i - window + 1 : i + 1]
        m = sum(win) / float(window)
        dev = [x - m for x in win]
        m2 = sum(x * x for x in dev) / float(window)
        m3 = sum(x * x * x for x in dev) / float(window)
        if m2 > 1e-14:
            s = math.sqrt(m2)
            out[i] = (m3 / (s**3)) * (float(window) / float(window - 1)) if window > 1 else 0.0
        else:
            out[i] = 0.0
    return out


def _k_kurtosis(data: list[float], window: int = 30) -> list[float | None]:
    """Unbiased sample excess kurtosis matching TA-Lib KURTOSIS."""
    if _rust_ta is not None:
        return _rust_ta.kurtosis(data, window)
    n = len(data)
    out: list[float | None] = [None] * n
    if n < window or window <= 3:
        return out

    w = float(window)
    c1 = (w * (w + 1.0)) / ((w - 1.0) * (w - 2.0) * (w - 3.0))
    c2 = (3.0 * (w - 1.0) ** 2) / ((w - 2.0) * (w - 3.0))

    for i in range(window - 1, n):
        win = data[i - window + 1 : i + 1]
        m = sum(win) / w
        var = sum((x - m) ** 2 for x in win) / (w - 1.0)
        if var > 1e-14:
            s4 = var * var
            m4 = sum((x - m) ** 4 for x in win)
            out[i] = c1 * (m4 / s4) - c2
        else:
            out[i] = 0.0

    return out


def _k_corr(x: list[float], y: list[float], window: int = 20) -> list[float | None]:
    """Rolling Pearson correlation matching TA-Lib CORREL."""
    if _rust_ta is not None:
        return _rust_ta.corr(x, y, window)
    n = min(len(x), len(y))
    out: list[float | None] = [None] * n
    if n < window or window <= 1:
        return out

    for i in range(window - 1, n):
        wx = x[i - window + 1 : i + 1]
        wy = y[i - window + 1 : i + 1]
        mx = sum(wx) / float(window)
        my = sum(wy) / float(window)
        dx = [v - mx for v in wx]
        dy = [v - my for v in wy]
        cov = sum(a * b for a, b in zip(dx, dy, strict=False))
        var_x = sum(a * a for a in dx)
        var_y = sum(b * b for b in dy)
        denom = math.sqrt(var_x * var_y)
        out[i] = cov / denom if denom > 1e-14 else 0.0

    return out


def _k_cov(x: list[float], y: list[float], window: int = 20, ddof: int = 1) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.cov(x, y, window, ddof)
    n = min(len(x), len(y))
    out: list[float | None] = [None] * n
    if n < window or window <= ddof:
        return out
    denom = float(window - ddof)

    for i in range(window - 1, n):
        wx = x[i - window + 1 : i + 1]
        wy = y[i - window + 1 : i + 1]
        mx = sum(wx) / float(window)
        my = sum(wy) / float(window)
        cov = sum((a - mx) * (b - my) for a, b in zip(wx, wy, strict=False))
        out[i] = cov / denom

    return out


def _k_beta(asset: list[float], benchmark: list[float], window: int = 60) -> list[float | None]:
    """Rolling beta of asset relative to benchmark matching TA-Lib BETA."""
    if _rust_ta is not None:
        return _rust_ta.beta(asset, benchmark, window)
    n = min(len(asset), len(benchmark))
    out: list[float | None] = [None] * n
    if n <= window or window <= 1:
        return out

    # Returns
    r_asset = [
        (asset[i] - asset[i - 1]) / asset[i - 1] if asset[i - 1] != 0.0 else 0.0
        for i in range(1, n)
    ]
    r_bench = [
        (benchmark[i] - benchmark[i - 1]) / benchmark[i - 1] if benchmark[i - 1] != 0.0 else 0.0
        for i in range(1, n)
    ]

    p = float(window)
    for i in range(window - 1, len(r_asset)):
        win_x = r_bench[i - window + 1 : i + 1]  # independent variable (benchmark)
        win_y = r_asset[i - window + 1 : i + 1]  # dependent variable (asset)
        sx = sum(win_x)
        sy = sum(win_y)
        sxx = sum(x * x for x in win_x)
        sxy = sum(x * y for x, y in zip(win_x, win_y, strict=False))
        denom = p * sxx - sx * sx
        out[i + 1] = (p * sxy - sx * sy) / denom if denom != 0.0 else 0.0

    return out


def _k_spearman(x: list[float], y: list[float], window: int = 20) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.spearman(x, y, window)
    n = min(len(x), len(y))
    out: list[float | None] = [None] * n
    if n < window or window <= 1:
        return out

    def _rank_vector(v: list[float]) -> list[float]:
        sorted_pairs = sorted((val, idx) for idx, val in enumerate(v))
        ranks = [0.0] * len(v)
        i = 0
        while i < len(v):
            j = i
            while j + 1 < len(v) and sorted_pairs[j + 1][0] == sorted_pairs[i][0]:
                j += 1
            avg_rank = (i + j) / 2.0 + 1.0
            for k in range(i, j + 1):
                ranks[sorted_pairs[k][1]] = avg_rank
            i = j + 1
        return ranks

    for i in range(window - 1, n):
        wx = x[i - window + 1 : i + 1]
        wy = y[i - window + 1 : i + 1]
        rx = _rank_vector(wx)
        ry = _rank_vector(wy)
        mx = sum(rx) / float(window)
        my = sum(ry) / float(window)
        dx = [v - mx for v in rx]
        dy = [v - my for v in ry]
        cov = sum(a * b for a, b in zip(dx, dy, strict=False))
        denom = math.sqrt(sum(a * a for a in dx) * sum(b * b for b in dy))
        out[i] = cov / denom if denom > 1e-14 else 0.0

    return out


def _k_mad(data: list[float], window: int = 20) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.mad(data, window)
    n = len(data)
    out: list[float | None] = [None] * n
    for i in range(window - 1, n):
        win = data[i - window + 1 : i + 1]
        m = sum(win) / float(window)
        out[i] = sum(abs(v - m) for v in win) / float(window)
    return out


def _k_sem(data: list[float], window: int = 20, ddof: int = 1) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.sem(data, window, ddof)
    std_vals = _k_std(data, window=window, ddof=ddof)
    scale = math.sqrt(float(window))
    return [v / scale if v is not None else None for v in std_vals]


def _k_winsorize(
    data: list[float], window: int = 20, lower: float = 0.05, upper: float = 0.95
) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.winsorize(data, window, lower, upper)
    n = len(data)
    out: list[float | None] = [None] * n
    idx_l = max(0, min(window - 1, int(lower * (window - 1))))
    idx_u = max(0, min(window - 1, int(upper * (window - 1))))

    for i in range(window - 1, n):
        win = sorted(data[i - window + 1 : i + 1])
        q_l = win[idx_l]
        q_u = win[idx_u]
        cur = data[i]
        out[i] = max(q_l, min(q_u, cur))

    return out


def _k_linear_regression(
    data: list[float], window: int = 14
) -> tuple[list[float | None], list[float | None], list[float | None]]:
    if _rust_ta is not None:
        return _rust_ta.linear_regression(data, window)
    n = len(data)
    slope: list[float | None] = [None] * n
    intercept: list[float | None] = [None] * n
    r_squared: list[float | None] = [None] * n

    if n < window or window <= 1:
        return slope, intercept, r_squared

    x = list(range(window))
    x_mean = (window - 1.0) / 2.0
    x_dev = [xi - x_mean for xi in x]
    sum_x_dev2 = sum(xi**2 for xi in x_dev)

    for i in range(window - 1, n):
        win = data[i - window + 1 : i + 1]
        y_mean = sum(win) / float(window)
        y_dev = [yi - y_mean for yi in win]
        cov_xy = sum(xd * yd for xd, yd in zip(x_dev, y_dev, strict=False))
        s = cov_xy / sum_x_dev2
        b = y_mean - s * x_mean
        slope[i] = s
        intercept[i] = b

        sum_y_dev2 = sum(yd**2 for yd in y_dev)
        r2 = (cov_xy**2) / (sum_x_dev2 * sum_y_dev2) if sum_y_dev2 > 1e-14 else 1.0
        r_squared[i] = r2

    return slope, intercept, r_squared


def _k_tsf(data: list[float], window: int = 14) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.tsf(data, window)
    slope, intercept, _ = _k_linear_regression(data, window=window)
    n = len(data)
    out: list[float | None] = [None] * n
    for i in range(window - 1, n):
        s = slope[i]
        b = intercept[i]
        if s is not None and b is not None:
            out[i] = b + s * float(window)
    return out


def _k_sharpe(
    data: list[float], window: int = 60, periods_per_year: int = 252, rf: float = 0.0
) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.sharpe(data, window, float(periods_per_year), float(rf))
    n = len(data)
    out: list[float | None] = [None] * n
    if n <= window:
        return out

    # Returns
    returns = [0.0] * n
    for i in range(1, n):
        if data[i - 1] != 0.0:
            returns[i] = (data[i] - data[i - 1]) / data[i - 1]

    scale = math.sqrt(float(periods_per_year))
    for i in range(window, n):
        win = returns[i - window + 1 : i + 1]
        excess = [r - (rf / float(periods_per_year)) for r in win]
        m = sum(excess) / float(window)
        var = sum((x - m) ** 2 for x in excess) / float(window - 1)
        std = math.sqrt(max(0.0, var))
        out[i] = (m / std) * scale if std > 1e-14 else 0.0

    return out


def _k_sortino(
    data: list[float], window: int = 60, periods_per_year: int = 252, rf: float = 0.0
) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.sortino(data, window, float(periods_per_year), float(rf))
    n = len(data)
    out: list[float | None] = [None] * n
    if n <= window:
        return out

    returns = [0.0] * n
    for i in range(1, n):
        if data[i - 1] != 0.0:
            returns[i] = (data[i] - data[i - 1]) / data[i - 1]

    scale = math.sqrt(float(periods_per_year))
    for i in range(window, n):
        win = returns[i - window + 1 : i + 1]
        excess = [r - (rf / float(periods_per_year)) for r in win]
        m = sum(excess) / float(window)
        downside_sq = [(min(0.0, x)) ** 2 for x in excess]
        downside_dev = math.sqrt(sum(downside_sq) / float(window))
        out[i] = (m / downside_dev) * scale if downside_dev > 1e-14 else 0.0

    return out


# =============================================================================
# Public TA Operators
# =============================================================================


@ta_op(kind="ts", memory="finite", tier=1, outputs=("sum",))
def ts_sum(x: Series, window: int = 20) -> Series:
    """Rolling sum over lookback window (matches TA-Lib SUM)."""
    s = _ensure_series(x)
    return _apply_ts_kernel(_k_sum, s, window=window, output_names=("sum",))


@ta_op(kind="ts", memory="finite", tier=1, outputs=("std",))
def ts_std(x: Series, window: int = 20, ddof: int = 1) -> Series:
    """Rolling standard deviation."""
    s = _ensure_series(x)
    return _apply_ts_kernel(_k_std, s, window=window, ddof=ddof, output_names=("std",))


@ta_op(kind="ts", memory="finite", tier=1, outputs=("var",))
def ts_var(x: Series, window: int = 20, ddof: int = 1) -> Series:
    """Rolling variance."""
    s = _ensure_series(x)
    return _apply_ts_kernel(_k_var, s, window=window, ddof=ddof, output_names=("var",))


@ta_op(kind="ts", memory="finite", tier=1, outputs=("min",))
def ts_min(x: Series, window: int = 20) -> Series:
    """Rolling minimum (matches TA-Lib MIN)."""
    s = _ensure_series(x)
    return _apply_ts_kernel(_k_min, s, window=window, output_names=("min",))


@ta_op(kind="ts", memory="finite", tier=1, outputs=("max",))
def ts_max(x: Series, window: int = 20) -> Series:
    """Rolling maximum (matches TA-Lib MAX)."""
    s = _ensure_series(x)
    return _apply_ts_kernel(_k_max, s, window=window, output_names=("max",))


@ta_op(kind="ts", memory="finite", tier=1, outputs=("median",))
def ts_median(x: Series, window: int = 20) -> Series:
    """Rolling median (matches TA-Lib MEDIAN)."""
    s = _ensure_series(x)
    return _apply_ts_kernel(_k_median, s, window=window, output_names=("median",))


@ta_op(kind="ts", memory="finite", tier=1, outputs=("argmax",))
def ts_argmax(x: Series, window: int = 20) -> Series:
    """Bars since rolling maximum (0 = current bar)."""
    s = _ensure_series(x)
    return _apply_ts_kernel(_k_argmax, s, window=window, output_names=("argmax",))


@ta_op(kind="ts", memory="finite", tier=1, outputs=("argmin",))
def ts_argmin(x: Series, window: int = 20) -> Series:
    """Bars since rolling minimum (0 = current bar)."""
    s = _ensure_series(x)
    return _apply_ts_kernel(_k_argmin, s, window=window, output_names=("argmin",))


@ta_op(kind="ts", memory="finite", tier=1, outputs=("quantile",))
def ts_quantile(x: Series, window: int = 20, q: float = 0.5) -> Series:
    """Rolling quantile."""
    s = _ensure_series(x)
    return _apply_ts_kernel(_k_quantile, s, window=window, q=q, output_names=("quantile",))


@ta_op(kind="ts", memory="finite", tier=1, outputs=("rank",))
def ts_rank(x: Series, window: int = 20) -> Series:
    """Percentile rank of newest value in lookback window in [0, 1]."""
    s = _ensure_series(x)
    return _apply_ts_kernel(_k_rank, s, window=window, output_names=("rank",))


@ta_op(kind="ts", memory="finite", tier=1, outputs=("zscore",))
def ts_zscore(x: Series, window: int = 20, ddof: int = 1) -> Series:
    """Rolling Z-Score: (x - mean) / std."""
    s = _ensure_series(x)
    return _apply_ts_kernel(_k_zscore, s, window=window, ddof=ddof, output_names=("zscore",))


@ta_op(kind="ts", memory="finite", tier=1, outputs=("skew",))
def ts_skew(x: Series, window: int = 30) -> Series:
    """Rolling skewness."""
    s = _ensure_series(x)
    return _apply_ts_kernel(_k_skew, s, window=window, output_names=("skew",))


@ta_op(kind="ts", memory="finite", tier=1, outputs=("kurtosis",))
def ts_kurtosis(x: Series, window: int = 30) -> Series:
    """Rolling sample excess kurtosis (matches TA-Lib KURTOSIS)."""
    s = _ensure_series(x)
    return _apply_ts_kernel(_k_kurtosis, s, window=window, output_names=("kurtosis",))


@ta_op(kind="ts", memory="finite", tier=1, outputs=("corr",))
def ts_corr(x: Series, y: Series, window: int = 20) -> Series:
    """Rolling Pearson correlation (matches TA-Lib CORREL)."""
    sx = _ensure_series(x)
    sy = _ensure_series(y)
    return _apply_ts_kernel(_k_corr, sx, sy, window=window, output_names=("corr",))  # type: ignore


@ta_op(kind="ts", memory="finite", tier=1, outputs=("cov",))
def ts_cov(x: Series, y: Series, window: int = 20, ddof: int = 1) -> Series:
    """Rolling covariance."""
    sx = _ensure_series(x)
    sy = _ensure_series(y)
    return _apply_ts_kernel(_k_cov, sx, sy, window=window, ddof=ddof, output_names=("cov",))  # type: ignore


@ta_op(kind="ts", memory="finite", tier=1, outputs=("beta",))
def ts_beta(x: Series, benchmark: Series, window: int = 60) -> Series:
    """Rolling beta: cov(x, benchmark) / var(benchmark) (matches TA-Lib BETA)."""
    sx = _ensure_series(x)
    sb = _ensure_series(benchmark)
    return _apply_ts_kernel(_k_beta, sx, sb, window=window, output_names=("beta",))  # type: ignore


@ta_op(kind="ts", memory="finite", tier=1, outputs=("decay_linear",))
def ts_decay_linear(x: Series, window: int = 10) -> Series:
    """Linearly decaying weighted average (alias for ts_wma)."""
    s = _ensure_series(x)
    return _apply_ts_kernel(_k_wma, s, window=window, output_names=("decay_linear",))


@ta_op(kind="ts", memory="finite", tier=1, outputs=("delay",))
def ts_delay(x: Series, periods: int = 1) -> Series:
    """Shift series by periods bars."""
    return _ensure_series(x).shift(periods)


@ta_op(kind="ts", memory="finite", tier=1, outputs=("delta",))
def ts_delta(x: Series, periods: int = 1) -> Series:
    """Difference x - shift(x, periods)."""
    return _ensure_series(x).diff(periods)


@ta_op(kind="ts", memory="finite", tier=2, outputs=("spearman",))
def ts_spearman(x: Series, y: Series, window: int = 20) -> Series:
    """Rolling Spearman rank correlation."""
    sx = _ensure_series(x)
    sy = _ensure_series(y)
    return _apply_ts_kernel(_k_spearman, sx, sy, window=window, output_names=("spearman",))  # type: ignore


@ta_op(kind="ts", memory="finite", tier=2, outputs=("mad",))
def ts_mad(x: Series, window: int = 20) -> Series:
    """Rolling Mean Absolute Deviation."""
    s = _ensure_series(x)
    return _apply_ts_kernel(_k_mad, s, window=window, output_names=("mad",))


@ta_op(kind="ts", memory="finite", tier=2, outputs=("sem",))
def ts_sem(x: Series, window: int = 20) -> Series:
    """Rolling Standard Error of the Mean: std / sqrt(N)."""
    s = _ensure_series(x)
    return _apply_ts_kernel(_k_sem, s, window=window, output_names=("sem",))


@ta_op(kind="ts", memory="finite", tier=2, outputs=("winsorize",))
def ts_winsorize(x: Series, window: int = 20, lower: float = 0.05, upper: float = 0.95) -> Series:
    """Rolling winsorization clipping to quantiles [lower, upper]."""
    s = _ensure_series(x)
    return _apply_ts_kernel(
        _k_winsorize, s, window=window, lower=lower, upper=upper, output_names=("winsorize",)
    )


@ta_op(kind="ts", memory="finite", tier=2, outputs=("slope", "intercept", "r_squared"))
def ts_linear_regression(x: Series, window: int = 14) -> tuple[Series, Series, Series]:
    """Rolling linear regression: (slope, intercept, r_squared) (matches TA-Lib LINEARREG)."""
    s = _ensure_series(x)
    res = _apply_ts_kernel(
        _k_linear_regression,
        s,
        window=window,
        output_names=("slope", "intercept", "r_squared"),
    )
    return res  # type: ignore


@ta_op(kind="ts", memory="finite", tier=2, outputs=("tsf",))
def ts_tsf(x: Series, window: int = 14) -> Series:
    """Time Series Forecast (matches TA-Lib TSF)."""
    s = _ensure_series(x)
    return _apply_ts_kernel(_k_tsf, s, window=window, output_names=("tsf",))


@ta_op(kind="ts", memory="finite", tier=2, outputs=("sharpe",))
def ts_sharpe(x: Series, window: int = 60, periods_per_year: int = 252, rf: float = 0.0) -> Series:
    """Rolling annualized Sharpe ratio."""
    s = _ensure_series(x)
    return _apply_ts_kernel(
        _k_sharpe,
        s,
        window=window,
        periods_per_year=periods_per_year,
        rf=rf,
        output_names=("sharpe",),
    )


@ta_op(kind="ts", memory="finite", tier=2, outputs=("sortino",))
def ts_sortino(x: Series, window: int = 60, periods_per_year: int = 252, rf: float = 0.0) -> Series:
    """Rolling annualized Sortino ratio."""
    s = _ensure_series(x)
    return _apply_ts_kernel(
        _k_sortino,
        s,
        window=window,
        periods_per_year=periods_per_year,
        rf=rf,
        output_names=("sortino",),
    )


__all__ = [
    "ts_argmax",
    "ts_argmin",
    "ts_beta",
    "ts_corr",
    "ts_cov",
    "ts_decay_linear",
    "ts_delay",
    "ts_delta",
    "ts_kurtosis",
    "ts_linear_regression",
    "ts_mad",
    "ts_max",
    "ts_median",
    "ts_min",
    "ts_quantile",
    "ts_rank",
    "ts_sem",
    "ts_sharpe",
    "ts_skew",
    "ts_sortino",
    "ts_spearman",
    "ts_std",
    "ts_sum",
    "ts_tsf",
    "ts_var",
    "ts_winsorize",
    "ts_zscore",
]
