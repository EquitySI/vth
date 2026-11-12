"""Mathematical and Stationarity Transformations (ta.tf_*)."""

from typing import Optional, Union
import polars as pl
from vector_trading.core.series import Series


def _ensure_series(data: Union[Series, pl.Series, list]) -> Series:
    if isinstance(data, Series):
        return data
    return Series(data)


def tf_log(s: Series) -> Series:
    """Natural logarithm of series."""
    return _ensure_series(s).log()


def tf_pct_change(s: Series, periods: int = 1) -> Series:
    """Percentage change over periods."""
    return _ensure_series(s).pct_change(periods)


def tf_diff(s: Series, periods: int = 1) -> Series:
    """Discrete difference over periods."""
    return _ensure_series(s).diff(periods)


def tf_clip(s: Series, lower: Optional[float] = None, upper: Optional[float] = None) -> Series:
    """Clip values between lower and upper bounds."""
    return _ensure_series(s).clip(lower=lower, upper=upper)


def tf_scale(s: Series, min_val: float = 0.0, max_val: float = 1.0) -> Series:
    """Min-Max scale series into [min_val, max_val]."""
    s = _ensure_series(s)
    min_s = s._s.min()
    max_s = s._s.max()
    rng = (max_s - min_s) if (max_s is not None and min_s is not None and max_s != min_s) else 1e-12
    scaled = (s._s - min_s) / rng
    res = scaled * (max_val - min_val) + min_val
    return Series(res, name=s.name, parent=s.parent)
