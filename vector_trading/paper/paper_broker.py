"""Simulated broker executing orders against simulated account and fills."""

__all__ = ["PaperBroker"]


class PaperBroker:
    """In-memory simulated broker executing paper orders against SimAccount."""

    def __init__(self, account: object) -> None:
        self.account = account

    def submit_order(self, order: object) -> str:
        """Process and fill paper trading order."""
        raise NotImplementedError("PaperBroker.submit_order is not yet implemented")

    def cancel_order(self, order_id: str) -> None:
        """Cancel pending paper trading order."""
        raise NotImplementedError("PaperBroker.cancel_order is not yet implemented")

    def get_positions(self) -> list[object]:
        """Return current simulated positions."""
        raise NotImplementedError("PaperBroker.get_positions is not yet implemented")
