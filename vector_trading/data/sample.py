"""Synthetic bar panel data generator for tests and examples."""

__all__ = ["generate_sample"]


def generate_sample(
    symbols: list[str] | None = None,
    bars: int = 100,
    seed: int = 42,
) -> object:
    """Generate a reproducible synthetic bar panel DataFrame.

    Args:
        symbols: List of symbols (defaults to a standard crypto/equity universe).
        bars: Number of historical bars per symbol.
        seed: Random seed for deterministic generation.

    Returns:
        A validated DataFrame conforming to the bar panel schema.
    """
    raise NotImplementedError("generate_sample is not yet implemented")
