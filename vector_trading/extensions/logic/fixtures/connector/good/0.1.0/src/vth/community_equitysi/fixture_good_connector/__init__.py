"""A connector that keeps every rule."""

from __future__ import annotations

from vector_trading.connectors.errors import VenueUnavailable
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import OrderAck, OrderRequest

__all__ = ["Good"]


class Good(FakeConnector):
    """The core's in-memory venue under an id of its own."""

    id = "equitysi-fixture-good-connector"
    name = "Fixture"
    description = "An in-memory venue for the logic check; it places no order and contacts no host."

    async def submit(self, order: OrderRequest) -> OrderAck:
        """The venue takes the order and its answer is lost: one write, then the error. A repeat of
        the id finds the order and writes nothing."""
        lost = self.transport.take_failure()
        if lost is not None and not isinstance(lost, VenueUnavailable):
            self.transport.fail_with(lost)
        ack = await super().submit(order)
        if isinstance(lost, VenueUnavailable):
            raise lost
        return ack
