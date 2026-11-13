"""Market data feed protocols and historical replay feed."""

from typing import Protocol

__all__ = ["BarFeed", "ReplayFeed"]


class BarFeed(Protocol):
    """Protocol for streaming market data bar feeds."""

    def start(self) -> None:
        """Start streaming bars."""
        ...

    def stop(self) -> None:
        """Stop streaming bars."""
        ...


class ReplayFeed:
    """Historical bar replay feed simulating real-time delivery."""

    def __init__(self, data: object, speed_multiplier: float = 1.0) -> None:
        self.data = data
        self.speed_multiplier = speed_multiplier

    def start(self) -> None:
        """Begin replaying historical bars."""
        raise NotImplementedError("ReplayFeed.start is not yet implemented")

    def stop(self) -> None:
        """Stop replaying bars."""
        raise NotImplementedError("ReplayFeed.stop is not yet implemented")
