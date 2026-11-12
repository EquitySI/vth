"""Cross-Sectional Operators across assets (ta.cs_*)."""

from typing import Union
import polars as pl
from vector_trading.core.series import Series


def _ensure_series(data: Union[Series, pl.Series, list]) -> Series:
    if isinstance(data, Series):
        return data
    return Series(data)


def cs_rank(s: Series, pct: bool = True) -> Series:
    """Cross-sectional percentile rank across all assets at each timestamp.
    
    Returns rank normalized in [0.0, 1.0] if pct=True.
    """
    s = _ensure_series(s)
    parent = s.parent
    col_name = s.name

    if parent is not None and "datetime" in parent.columns and "symbol" in parent.columns:
        if pct:
            expr = pl.col(col_name).rank().over("datetime") / pl.col(col_name).count().over("datetime")
        else:
            expr = pl.col(col_name).rank().over("datetime")
        res_df = parent._df.select(expr)
        return Series(res_df[col_name], name=col_name, parent=parent)

    # Standalone series
    rank = s._s.rank()
    if pct and len(s._s) > 0:
        rank = rank / float(len(s._s))
    return Series(rank, name=col_name, parent=parent)


def cs_zscore(s: Series) -> Series:
    """Cross-sectional Z-Score at each timestamp: (x - mean) / std."""
    s = _ensure_series(s)
    parent = s.parent
    col_name = s.name

    if parent is not None and "datetime" in parent.columns and "symbol" in parent.columns:
        m = pl.col(col_name).mean().over("datetime")
        sd = pl.col(col_name).std().over("datetime")
        expr = (pl.col(col_name) - m) / (sd + 1e-12)
        res_df = parent._df.select(expr)
        return Series(res_df[col_name], name=col_name, parent=parent)

    # Standalone series
    m = s._s.mean()
    sd = s._s.std()
    res = (s._s - m) / (sd + 1e-12) if sd else s._s - m
    return Series(res, name=col_name, parent=parent)


def cs_demean(s: Series) -> Series:
    """Cross-sectional de-meaning: x - cross_sectional_mean."""
    s = _ensure_series(s)
    parent = s.parent
    col_name = s.name

    if parent is not None and "datetime" in parent.columns and "symbol" in parent.columns:
        expr = pl.col(col_name) - pl.col(col_name).mean().over("datetime")
        res_df = parent._df.select(expr)
        return Series(res_df[col_name], name=col_name, parent=parent)

    m = s._s.mean()
    return Series(s._s - (m or 0.0), name=col_name, parent=parent)


def cs_scale(s: Series, target_sum: float = 1.0) -> Series:
    """Scales weights cross-sectionally so sum(|w|) = target_sum at each bar."""
    s = _ensure_series(s)
    parent = s.parent
    col_name = s.name

    if parent is not None and "datetime" in parent.columns and "symbol" in parent.columns:
        abs_sum = pl.col(col_name).abs().sum().over("datetime")
        expr = (pl.col(col_name) / (abs_sum + 1e-12)) * target_sum
        res_df = parent._df.select(expr)
        return Series(res_df[col_name], name=col_name, parent=parent)

    abs_sum = s._s.abs().sum()
    res = (s._s / (abs_sum + 1e-12)) * target_sum
    return Series(res, name=col_name, parent=parent)


def cs_top_bottom(s: Series, top_pct: float = 0.1, bottom_pct: float = 0.1) -> Series:
    """Long top quantile (+1.0) and short bottom quantile (-1.0)."""
    ranks = cs_rank(s, pct=True)
    longs = ranks >= (1.0 - top_pct)
    shorts = ranks <= bottom_pct
    return (longs * 1.0) + (shorts * -1.0)
