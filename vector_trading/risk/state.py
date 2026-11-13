"""State tracking for trailing stops, high water marks, and circuit breakers."""

__all__ = ["RiskState"]


class RiskState:
    """Mutable runtime state for stops, peak equity, and breaker halts."""

    def __init__(self) -> None:
        self.peak_equity: float = 0.0
        self.halted: bool = False

    def reset(self) -> None:
        """Reset state tracking to initial values."""
        raise NotImplementedError("RiskState.reset is not yet implemented")
