"""Trading calendar, market sessions, and bar timestamps."""

from datetime import date, datetime

__all__ = ["get_trading_days", "is_trading_day", "session_close", "session_open"]


def is_trading_day(dt: datetime, market_id: str = "binance_spot") -> bool:
    """Check whether a given datetime falls on an open trading day."""
    raise NotImplementedError("is_trading_day is not yet implemented")


def get_trading_days(start: datetime, end: datetime, market_id: str = "binance_spot") -> list[date]:
    """Return all trading calendar dates between start and end (inclusive)."""
    raise NotImplementedError("get_trading_days is not yet implemented")


def session_open(dt: datetime, market_id: str = "binance_spot") -> datetime:
    """Return the session open timestamp in UTC for a given trading datetime."""
    raise NotImplementedError("session_open is not yet implemented")


def session_close(dt: datetime, market_id: str = "binance_spot") -> datetime:
    """Return the session close timestamp in UTC for a given trading datetime."""
    raise NotImplementedError("session_close is not yet implemented")
