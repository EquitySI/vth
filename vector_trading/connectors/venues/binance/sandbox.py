"""The Binance spot SANDBOX half: the spot testnet, and nothing else.

The connector ``binance-sandbox`` serves exactly ``(SANDBOX,)`` (Spec 34, section 12). Its host
table and marker come from :class:`BinanceBase` / :mod:`wire` complete for both environments
(C14): the testnet host is distinct, so ``sandbox_headers`` is empty (C13). The external live
connector ``binance`` is external and inherits the same flow.
"""

from __future__ import annotations

from typing import ClassVar

from vector_trading.connectors.models import (
    AuthKind,
    AuthStep,
    Capabilities,
    Environment,
    FieldKind,
    FieldSpec,
    OrderType,
    TimeInForce,
)

from .base import BinanceBase

__all__ = ["BinanceSandbox"]

_CREDENTIAL_FIELDS = (
    FieldSpec(
        name="api_key",
        label="API key",
        kind=FieldKind.TEXT,
        required=True,
        help="Binance Spot API key (HMAC). Create it for the environment you are connecting to.",
    ),
    FieldSpec(
        name="api_secret",
        label="API secret",
        kind=FieldKind.SECRET,
        required=True,
        help="The secret of that key. Enable reading, and Spot trading to place orders.",
    ),
)


class BinanceSandbox(BinanceBase):
    """Binance spot on the spot testnet: test money only."""

    id: ClassVar[str] = "binance-sandbox"
    name: ClassVar[str] = "Binance Spot (sandbox)"
    version: ClassVar[str] = "0.1.0"
    description: ClassVar[str] = (
        "Binance spot trading over the REST API with an HMAC-SHA256 key: market and limit "
        "orders, balances, open orders and fills. Sandbox is the Binance spot testnet."
    )
    fields: ClassVar[tuple[FieldSpec, ...]] = _CREDENTIAL_FIELDS
    auth_steps: ClassVar[tuple[AuthStep, ...]] = (
        AuthStep(
            id="credentials",
            kind=AuthKind.CREDENTIALS,
            title="API key and secret",
            description="Enter the Binance API key and secret. They are checked with a read call.",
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
    #: The complete host table lives on the base (C14); a half never narrows it.
    base_urls: ClassVar[dict[Environment, str]] = {
        Environment.SANDBOX: "https://testnet.binance.vision",
    }
