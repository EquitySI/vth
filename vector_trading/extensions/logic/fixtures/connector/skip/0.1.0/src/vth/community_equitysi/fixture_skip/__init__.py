"""A connector whose own suite skips a behaviour of the contract."""

from __future__ import annotations

from vector_trading.connectors.fake import FakeConnector

__all__ = ["Skip"]


class Skip(FakeConnector):
    """The core's in-memory venue under an id of its own."""

    id = "equitysi-fixture-skip"
    name = "Fixture"
    description = "An in-memory venue for the logic check; it places no order and contacts no host."
