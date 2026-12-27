"""A connector that sends an order again when the venue does not answer."""

from __future__ import annotations

from vector_trading.connectors.errors import VenueUnavailable
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import OrderAck, OrderRequest

__all__ = ["DoubleWrite"]


class DoubleWrite(FakeConnector):
    """The core's in-memory venue under an id of its own."""

    id = "equitysi-fixture-double-write"
    name = "Fixture"
    description = "An in-memory venue for the logic check; it places no order and contacts no host."

    async def submit(self, order: OrderRequest) -> OrderAck:
        """The fault: no answer to the first request, so the order is sent once more."""
        failure = self.transport.take_failure()
        if isinstance(failure, VenueUnavailable):
            self._request("POST", "/orders")
        elif failure is not None:
            self.transport.fail_with(failure)
        return await super().submit(order)
