"""The Binance spot Demo Trading connector: ``demo-api.binance.com``, and nothing else.

Demo Trading is Binance's second test system: simulated money on prices like the live exchange's,
with keys of its own. A Spot Testnet key does not work here and a Demo Trading key does not work
on the testnet, so this is a connector apart from ``binance-sandbox`` (Spec 34, section 12.8). The
flow is :class:`BinanceBase`'s and the mapping :mod:`wire`'s; only the host and the texts differ.

The host is a constant of the class: a config that names another base URL is refused, and every
request is checked right before it is sent, whether or not demo-only mode is on.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, ClassVar, Final

from vector_trading.connectors.base import normalize_base_url
from vector_trading.connectors.demo_guard import require_demo_url
from vector_trading.connectors.errors import AccountHalted, ConnectorConfigError
from vector_trading.connectors.models import (
    AuthKind,
    AuthStep,
    Capabilities,
    ConnectorConfig,
    Environment,
    FieldKind,
    FieldSpec,
    OrderType,
    TimeInForce,
)

from .base import BinanceBase
from .wire import DEMO_HOSTS

if TYPE_CHECKING:
    import httpx

__all__ = ["BinanceDemo"]

_BASE_URL: Final = "https://demo-api.binance.com"

_CREDENTIAL_FIELDS = (
    FieldSpec(
        name="api_key",
        label="API key",
        kind=FieldKind.TEXT,
        required=True,
        help="A Binance Demo Trading API key (HMAC), made on the API Management page of "
        "demo.binance.com. A Spot Testnet key does not work here.",
    ),
    FieldSpec(
        name="api_secret",
        label="API secret",
        kind=FieldKind.SECRET,
        required=True,
        help="The secret of that key. Enable reading, and Spot trading to place orders.",
    ),
)


class BinanceDemo(BinanceBase):
    """Binance spot in Demo Trading: test money only."""

    id: ClassVar[str] = "binance-demo"
    name: ClassVar[str] = "Binance Spot (Demo Trading)"
    version: ClassVar[str] = "0.1.0"
    description: ClassVar[str] = (
        "Binance spot Demo Trading over the REST API with an HMAC-SHA256 key: market and limit "
        "orders, balances, open orders and fills with simulated money. Its keys are not Spot "
        "Testnet keys."
    )
    fields: ClassVar[tuple[FieldSpec, ...]] = _CREDENTIAL_FIELDS
    auth_steps: ClassVar[tuple[AuthStep, ...]] = (
        AuthStep(
            id="credentials",
            kind=AuthKind.CREDENTIALS,
            title="Demo Trading API key and secret",
            description="Enter the key and secret of a Binance Demo Trading account. They are "
            "checked with a read call.",
            fields=_CREDENTIAL_FIELDS,
        ),
    )
    capabilities: ClassVar[Capabilities] = Capabilities(
        markets=("spot",),
        order_types=(OrderType.MARKET, OrderType.LIMIT),
        tifs=(TimeInForce.GTC, TimeInForce.IOC, TimeInForce.FOK),
        environments=(Environment.SANDBOX,),
        supports_cancel=True,
        supports_partial_fill=True,
        supports_stream=False,
        supports_quote=True,
        instrument_source="venue",
        notes=(
            "Spot has no day order: tif DAY is sent as GTC and the ack says so. "
            "The touch is GET /api/v3/ticker/bookTicker (public, no venue timestamp: the "
            "caller's reading is Quote.at). "
            "Options: quote_asset (default USDT), symbols (fills polling), recv_window_ms, "
            "fills_page_size."
        ),
    )
    #: Demo Trading's own table: the testnet is a foreign host here, as this host is there.
    hosts = DEMO_HOSTS
    base_urls: ClassVar[dict[Environment, str]] = {Environment.SANDBOX: _BASE_URL}

    def __init__(self, config: ConnectorConfig, *args: Any, **kwargs: Any) -> None:
        super().__init__(config, *args, **kwargs)
        if config.base_url is not None and normalize_base_url(config.base_url) != _BASE_URL:
            raise ConnectorConfigError(
                f"connector '{self.id}' has one fixed base URL, {_BASE_URL}. Remove base_url.",
                field="base_url",
            )

    def require_sandbox_host(self, request: httpx.Request) -> None:
        """The host fence of every sandbox connector, and the demo guard's whole URL rule: also
        no port but 443 and no user information."""
        super().require_sandbox_host(request)
        try:
            require_demo_url(BinanceDemo.id, request.url)
        except AccountHalted:
            raise ConnectorConfigError(
                f"refusing to send a request of connector '{self.id}' to anything but "
                f"{_BASE_URL} on port 443. Nothing was sent.",
                field="base_url",
            ) from None
