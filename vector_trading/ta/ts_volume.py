"""Time-series volume operators (OBV, VWAP, money flow)."""

__all__ = ["ts_obv", "ts_vwap"]


def ts_obv(close: object, volume: object) -> object:
    """On-Balance Volume (cumulative signed volume)."""
    raise NotImplementedError("ts_obv is not yet implemented")


def ts_vwap(df: object) -> object:
    """Volume-Weighted Average Price."""
    raise NotImplementedError("ts_vwap is not yet implemented")
