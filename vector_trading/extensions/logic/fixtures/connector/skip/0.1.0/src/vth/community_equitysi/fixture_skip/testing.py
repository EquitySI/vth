"""The contract of the fixture (Spec 33 section 9)."""

from __future__ import annotations

from typing import cast

import pytest

from vector_trading.connectors.base import Connector
from vector_trading.connectors.contract import ConnectorContract, ContractTransport
from vector_trading.connectors.models import ConnectorConfig, Environment

from . import Skip

MARKER = ConnectorContract.secret_marker


class TestContract(ConnectorContract):
    """The core's behaviours on this connector."""

    def credentials(self) -> dict[str, str]:
        return {"api_key": f"key-{MARKER}", "api_secret": f"secret-{MARKER}"}

    def bad_credentials(self) -> dict[str, str]:
        return {"api_key": f"key-{MARKER}", "api_secret": "wrong"}

    @pytest.fixture
    def config(self) -> ConnectorConfig:
        return ConnectorConfig(
            connector_id=Skip.id,
            account="main",
            environment=Environment.SANDBOX,
            fields=self.credentials(),
        )

    @pytest.fixture
    def connector(self, config: ConnectorConfig) -> Connector:
        return Skip(config, root=None)

    @pytest.fixture
    def transport(self, connector: Skip) -> ContractTransport:
        return cast(ContractTransport, connector.transport)

    def make_connector(self, config: ConnectorConfig) -> Connector:
        """The fault: the one behaviour that asks for a second connector ends here."""
        pytest.skip("the venue allows one connection")
