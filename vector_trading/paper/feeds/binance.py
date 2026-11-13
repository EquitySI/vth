"""Binance WebSocket real-time kline market data feed."""

__all__ = ["BinanceFeed"]


class BinanceFeed:
    """Live streaming kline feed from Binance public WebSocket."""

    def __init__(self, symbols: list[str], interval: str = "1h") -> None:
        self.symbols = symbols
        self.interval = interval

    def start(self) -> None:
        """Connect WebSocket and stream closed bar events."""
        raise NotImplementedError("BinanceFeed.start is not yet implemented")

    def stop(self) -> None:
        """Disconnect WebSocket connection."""
        raise NotImplementedError("BinanceFeed.stop is not yet implemented")
