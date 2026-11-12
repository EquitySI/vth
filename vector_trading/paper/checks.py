"""Pre-trade safety and sanity checks for paper orders."""

__all__ = ["validate_paper_order"]


def validate_paper_order(order: object, profile: object) -> None:
    """Validate order price, quantity bounds, and profile constraints before submission."""
    raise NotImplementedError("validate_paper_order is not yet implemented")
