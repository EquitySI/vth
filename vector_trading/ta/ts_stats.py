"""Time-series statistical operators (z-score, rolling correlation, rank)."""

__all__ = ["ts_corr", "ts_rank", "ts_zscore"]


def ts_zscore(s: object, window: int) -> object:
    """Rolling z-score (number of standard deviations from rolling mean)."""
    raise NotImplementedError("ts_zscore is not yet implemented")


def ts_rank(s: object, window: int) -> object:
    """Rolling percentile rank over historical window."""
    raise NotImplementedError("ts_rank is not yet implemented")


def ts_corr(x: object, y: object, window: int) -> object:
    """Rolling Pearson correlation between two series."""
    raise NotImplementedError("ts_corr is not yet implemented")
