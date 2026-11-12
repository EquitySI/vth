"""Broker interface protocol for order routing and position tracking."""

from typing import Protocol

__all__ = ["Broker"]


class Broker(Protocol):
    """Protocol defining the broker execution and position management interface."""

    def submit_order(self, order: object) -> str:
        """Submit an order and return its broker order ID."""
        ...

    def cancel_order(self, order_id: str) -> None:
        """Cancel an open order."""
        ...

    def get_positions(self) -> list[object]:
        """Fetch current broker positions."""
        ...
