"""Time-series volatility operators (ATR, Bollinger Bands, standard deviation)."""

__all__ = ["ts_atr", "ts_bollinger"]


def ts_atr(df: object, window: int = 14) -> object:
    """Average True Range over rolling window."""
    raise NotImplementedError("ts_atr is not yet implemented")


def ts_bollinger(
    s: object,
    window: int = 20,
    num_std: float = 2.0,
) -> tuple[object, object, object]:
    """Bollinger Bands (upper, middle, lower)."""
    raise NotImplementedError("ts_bollinger is not yet implemented")
