"""Portfolio drawdown circuit breakers and trading halts."""

__all__ = ["check_circuit_breakers"]


def check_circuit_breakers(
    equity: float,
    peak_equity: float,
    config: object,
) -> bool:
    """Check if portfolio drawdown exceeds maximum threshold to trigger a halt."""
    raise NotImplementedError("check_circuit_breakers is not yet implemented")
