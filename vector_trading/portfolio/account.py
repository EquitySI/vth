"""Account protocol and snapshot data definitions."""

from collections.abc import Mapping
from datetime import datetime
from typing import Protocol

__all__ = ["Account"]


class Account(Protocol):
    """Protocol defining the interface for portfolio accounts in research and paper trading."""

    profile: object

    def equity(self, prices: Mapping[str, float]) -> float:
        """Return total portfolio equity given current market prices."""
        ...

    def position_qty(self, symbol: str) -> float:
        """Return signed position quantity for a symbol."""
        ...

    def max_open_qty(
        self,
        symbol: str,
        side: object,
        price: float,
        prices: Mapping[str, float],
    ) -> float:
        """Return the maximum allowed increase in position size under buying power rules."""
        ...

    def apply_fill(self, fill: object) -> float:
        """Apply an execution fill and return the realized PnL net of fees."""
        ...

    def snapshot(self, prices: Mapping[str, float], at: datetime) -> object:
        """Return an immutable snapshot of current account state and positions."""
        ...
