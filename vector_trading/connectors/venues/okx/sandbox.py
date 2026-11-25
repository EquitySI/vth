"""The OKX v5 spot SANDBOX half: demo trading on the shared REST host.

The half serves exactly ``(SANDBOX,)`` (C15); a ``LIVE`` account never resolves to it. Both
environments use ``openapi.okx.com``, so the base carries the shared host and the
``x-simulated-trading: 1`` marker (C13/C14); dropping either is the documented failure this
split must prevent.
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

from .base import OkxBase

__all__ = ["OkxSandbox"]

_CREDENTIAL_FIELDS = (
    FieldSpec(
        name="api_key",
        label="API key",
        kind=FieldKind.TEXT,
        required=True,
        help=(
            "OKX API key. Create a demo key in Demo Trading for a SANDBOX account; live keys "
            "and demo keys are different."
        ),
    ),
    FieldSpec(
        name="api_secret",
        label="API secret",
        kind=FieldKind.SECRET,
        required=True,
        help="The secret of that key. The key needs Read, and Trade to place orders.",
    ),
    FieldSpec(
        name="passphrase",
        label="Passphrase",
        kind=FieldKind.SECRET,
        required=True,
        help="The passphrase you set when creating the API key; it is not the secret key.",
    ),
)


class OkxSandbox(OkxBase):
    """OKX v5 spot in demo trading; the core half of the ``okx`` id."""

    id: ClassVar[str] = "okx"
    name: ClassVar[str] = "OKX Spot"
    version: ClassVar[str] = "0.1.0"
    description: ClassVar[str] = (
        "OKX v5 spot trading over REST with an HMAC-SHA256 key and passphrase: market and limit "
        "orders, balances, open orders and fills. Sandbox is OKX demo trading: the same REST host "
        "with the x-simulated-trading header."
    )
    fields: ClassVar[tuple[FieldSpec, ...]] = _CREDENTIAL_FIELDS
    auth_steps: ClassVar[tuple[AuthStep, ...]] = (
        AuthStep(
            id="credentials",
            kind=AuthKind.CREDENTIALS,
            title="API key, secret and passphrase",
            description=(
                "Enter the OKX API key, its secret and the passphrase. They are checked with a "
                "signed balance call."
            ),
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
            "SPOT only. Production and demo REST both use https://openapi.okx.com; SANDBOX "
            "sends x-simulated-trading: 1 and LIVE must not. Spot has no day order: tif DAY is "
            "sent as GTC and the ack says so. The touch is GET /api/v5/market/ticker (public; "
            "ts is the venue stamp used as Quote.at). "
            "Options: fills_page_size (1..100, default 100)."
        ),
    )
    #: The shared host and its marker live on the base (C13/C14); a half never narrows them.
    base_urls: ClassVar[dict[Environment, str]] = {
        Environment.SANDBOX: "https://openapi.okx.com",
    }
