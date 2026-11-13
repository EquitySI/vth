"""Binance public market data client for klines and exchange info."""

from datetime import datetime

__all__ = ["BinanceClient"]


class BinanceClient:
    """Client for fetching public klines and symbol rules from Binance."""

    def __init__(self, base_url: str = "https://api.binance.com") -> None:
        self.base_url = base_url

    def fetch_klines(
        self,
        symbol: str,
        interval: str,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        limit: int = 1000,
    ) -> object:
        """Fetch historical kline bars for a symbol."""
        raise NotImplementedError("BinanceClient.fetch_klines is not yet implemented")

    def fetch_symbol_filters(self) -> list[dict[str, object]]:
        """Fetch symbol trading filters and rules from exchangeInfo."""
        raise NotImplementedError("BinanceClient.fetch_symbol_filters is not yet implemented")
