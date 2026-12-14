"""A demo broker connector: the core's in-memory fake venue under the host of the demo broker."""

from collections.abc import Mapping
from dataclasses import replace
from typing import ClassVar

from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import Capabilities, Environment


class DemoConnector(FakeConnector):
    id = "kimnt93-demo"
    name = "Demo broker"
    description = "The in-memory fake venue under the host of the demo broker."
    capabilities: ClassVar[Capabilities] = replace(
        FakeConnector.capabilities, environments=(Environment.LIVE,)
    )
    hosts: ClassVar[Mapping[Environment, tuple[str, ...]]] = {
        Environment.LIVE: ("api.demo-broker.com",),
    }
    base_urls: ClassVar[Mapping[Environment, str]] = {
        Environment.LIVE: "https://api.demo-broker.com",
    }
