"""A connector whose own suite replaces a behaviour of the contract."""

from __future__ import annotations

from vector_trading.connectors.fake import FakeConnector

__all__ = ["Override"]


class Override(FakeConnector):
    """The core's in-memory venue under an id of its own."""

    id = "equitysi-fixture-override"
    name = "Fixture"
    description = "An in-memory venue for the logic check; it places no order and contacts no host."
