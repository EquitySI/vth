"""Time-series momentum operators (RSI, oscillators, rate of change)."""

__all__ = ["ts_roc", "ts_rsi"]


def ts_rsi(s: object, window: int = 14) -> object:
    """Relative Strength Index over rolling window."""
    raise NotImplementedError("ts_rsi is not yet implemented")


def ts_roc(s: object, window: int = 10) -> object:
    """Rate of change (percentage price change) over rolling window."""
    raise NotImplementedError("ts_roc is not yet implemented")
