"""Time-series trend operators (moving averages, bands, and directional indicators)."""

__all__ = ["ts_ema", "ts_macd", "ts_sma", "ts_wma"]


def ts_sma(s: object, window: int) -> object:
    """Simple moving average over rolling window."""
    raise NotImplementedError("ts_sma is not yet implemented")


def ts_ema(s: object, span: int) -> object:
    """Exponential moving average with given span."""
    raise NotImplementedError("ts_ema is not yet implemented")


def ts_wma(s: object, window: int) -> object:
    """Linearly weighted moving average over rolling window."""
    raise NotImplementedError("ts_wma is not yet implemented")


def ts_macd(
    s: object,
    fast_period: int = 12,
    slow_period: int = 26,
    signal_period: int = 9,
) -> tuple[object, object, object]:
    """Moving average convergence divergence (MACD line, signal line, histogram)."""
    raise NotImplementedError("ts_macd is not yet implemented")
