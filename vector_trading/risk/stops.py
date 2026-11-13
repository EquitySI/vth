"""Stop loss, take profit, trailing stop, and time stop checks."""

__all__ = ["check_stops"]


def check_stops(
    position: object,
    high: float,
    low: float,
    close: float,
    config: object,
    state: object,
) -> object | None:
    """Evaluate open position against configured stop loss and take profit rules."""
    raise NotImplementedError("check_stops is not yet implemented")
