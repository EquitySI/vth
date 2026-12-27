"""A connector of a venue that has no test environment: it serves ``LIVE`` only."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

from vector_trading.connectors.errors import ConnectorConfigError
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import Capabilities, ConnectorConfig, Environment

if TYPE_CHECKING:
    import httpx

__all__ = ["LiveOnly"]


class LiveOnly(FakeConnector):
    """The core's in-memory venue with one address, and a constructor that needs it."""

    id = "equitysi-fixture-live-only"
    name = "Fixture"
    description = "An in-memory venue for the logic check; it places no order and contacts no host."
    capabilities: ClassVar[Capabilities] = replace(
        FakeConnector.capabilities, environments=(Environment.LIVE,)
    )
    hosts: ClassVar[Mapping[Environment, tuple[str, ...]]] = {
        Environment.LIVE: FakeConnector.hosts[Environment.LIVE]
    }
    base_urls: ClassVar[Mapping[Environment, str]] = {
        Environment.LIVE: FakeConnector.base_urls[Environment.LIVE]
    }

    def __init__(
        self,
        config: ConnectorConfig,
        http: httpx.AsyncClient | None = None,
        clock: Callable[[], datetime] | None = None,
        *,
        root: Path | None = None,
    ) -> None:
        super().__init__(config, http, clock, root=root)
        if self.resolve_base_url(config.environment) is None:
            raise ConnectorConfigError(
                f"connector '{self.id}' has no address for {config.environment.value}.",
                field="base_url",
            )
