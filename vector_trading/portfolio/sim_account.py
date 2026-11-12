"""SimAccount implementation of the Account protocol."""

from collections.abc import Mapping
from datetime import datetime

__all__ = ["SimAccount"]


class SimAccount:
    """Simulated cash and position accounting implementation of the Account protocol."""

    def __init__(self, profile: object, initial_cash: float = 100_000.0) -> None:
        self.profile = profile
        self.cash = initial_cash

    def equity(self, prices: Mapping[str, float]) -> float:
        """Compute portfolio equity at given market prices."""
        raise NotImplementedError("SimAccount.equity is not yet implemented")

    def position_qty(self, symbol: str) -> float:
        """Return signed position quantity for a symbol."""
        raise NotImplementedError("SimAccount.position_qty is not yet implemented")

    def max_open_qty(
        self,
        symbol: str,
        side: object,
        price: float,
        prices: Mapping[str, float],
    ) -> float:
        """Calculate maximum openable quantity given buying power and leverage limits."""
        raise NotImplementedError("SimAccount.max_open_qty is not yet implemented")

    def apply_fill(self, fill: object) -> float:
        """Update cash and positions from fill and return realized PnL."""
        raise NotImplementedError("SimAccount.apply_fill is not yet implemented")

    def snapshot(self, prices: Mapping[str, float], at: datetime) -> object:
        """Generate account snapshot at given datetime."""
        raise NotImplementedError("SimAccount.snapshot is not yet implemented")
