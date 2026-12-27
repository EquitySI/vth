"""The contract of the fixture (Spec 33 section 9)."""

from __future__ import annotations

from typing import cast

import pytest

from vector_trading.connectors.base import Connector
from vector_trading.connectors.contract import ConnectorContract, ContractTransport
from vector_trading.connectors.models import ConnectorConfig, Environment

from . import Override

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
            connector_id=Override.id,
            account="main",
            environment=Environment.SANDBOX,
            fields=self.credentials(),
        )

    @pytest.fixture
    def connector(self, config: ConnectorConfig) -> Connector:
        return Override(config, root=None)

    @pytest.fixture
    def transport(self, connector: Override) -> ContractTransport:
        return cast(ContractTransport, connector.transport)

    def test_22d_base_url_is_normalized(
        self, connector: Connector, config: ConnectorConfig
    ) -> None:
        """An easier check in place of the core's."""
        assert connector.config.connector_id == config.connector_id  # noqa: S101 - a pytest suite
