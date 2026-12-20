"""The Bybit sandbox connector, keyed as ``(bybit-sandbox, SANDBOX)``.

Spec 34, sections 3 and 7: a half declares **only** what differs by environment — ``id``,
``version``, ``capabilities`` (with its one environment) and ``base_urls`` for that environment.
``hosts`` and ``sandbox_headers`` are inherited from ``BybitBase`` and are never narrowed
(C14); the mapping stays in ``wire.py`` and is never redefined here (behaviour 27).

SANDBOX is Bybit demo trading on ``https://api-demo.bybit.com``, a host of its own, so it needs
no marker header; ``api.bybit.com`` is the LIVE host and a SANDBOX account can never reach it.
"""

from __future__ import annotations

from typing import ClassVar

from vector_trading.connectors import (
    CONTRACT_REVISION,
    AuthKind,
    AuthStep,
    Capabilities,
    Environment,
    FieldKind,
    FieldSpec,
    OrderType,
    TimeInForce,
)

from .base import BybitBase

__all__ = ["BybitSandbox"]

_CREDENTIAL_FIELDS = (
    FieldSpec(
        name="api_key",
        label="API key",
        kind=FieldKind.TEXT,
        required=True,
        help=(
            "A Bybit Demo Trading API key with Read and Orders permissions, for this SANDBOX "
            "account: log in to your Bybit account, switch to Demo Trading, then create the key "
            "from the avatar menu, API. It trades Demo Trading's test money, and this connector "
            "sends it only to https://api-demo.bybit.com. It is not a live key: LIVE trading is "
            "the bybit connector, with a mainnet key created at "
            "https://www.bybit.com/app/user/api-management. It is not a testnet key either."
        ),
    ),
    FieldSpec(
        name="api_secret",
        label="API secret",
        kind=FieldKind.SECRET,
        required=True,
        help="The secret of that key. It signs every request and is never stored in the account.",
    ),
)


class BybitSandbox(BybitBase):
    """Bybit demo trading: test money only."""

    id: ClassVar[str] = "bybit-sandbox"
    name: ClassVar[str] = "Bybit (sandbox)"
    description: ClassVar[str] = (
        "Bybit v5 spot trading over REST with an HMAC-SHA256 key: market and limit orders, "
        "balances, open orders and fills. SANDBOX is Bybit demo trading, test money on its own "
        "REST host, with a Demo Trading key; LIVE is Bybit mainnet, with a mainnet key."
    )
    version: ClassVar[str] = "0.1.0"
    contract_revision: ClassVar[int] = CONTRACT_REVISION  # REQ:contract-revision
    fields: ClassVar[tuple[FieldSpec, ...]] = _CREDENTIAL_FIELDS
    auth_steps: ClassVar[tuple[AuthStep, ...]] = (
        AuthStep(
            id="credentials",
            kind=AuthKind.CREDENTIALS,
            title="API key and secret",
            description=(
                "Enter the Demo Trading key for SANDBOX and its secret (a mainnet key for LIVE "
                "belongs to the bybit connector). They are checked with one signed wallet-balance "
                "read at https://api-demo.bybit.com before the account is marked authenticated."
            ),
            fields=_CREDENTIAL_FIELDS,
        ),
    )
    capabilities: ClassVar[Capabilities] = Capabilities(
        markets=("spot",),
        order_types=(OrderType.MARKET, OrderType.LIMIT),
        tifs=(TimeInForce.GTC, TimeInForce.IOC, TimeInForce.FOK),
        environments=(Environment.SANDBOX,),  # REQ:environment
        supports_cancel=True,
        supports_partial_fill=True,
        supports_stream=False,
        supports_quote=True,
        instrument_source="venue",
        notes=(
            "SPOT only, UNIFIED account. SANDBOX is Bybit demo trading on "
            "https://api-demo.bybit.com with a Demo Trading key; LIVE is Bybit mainnet on "
            "https://api.bybit.com with a mainnet key. "
            "client_order_id is sent unchanged as orderLinkId (1 to 36 of A-Z a-z 0-9 - _). "
            "A MARKET qty is always the base quantity (marketUnit=baseCoin). Spot has no day "
            "order: tif DAY is sent as GTC and the ack says so. The touch is GET "
            "/v5/market/tickers (public; the response time is Quote.at). "
            "Options: fills_page_size (1..100, default 100)."
        ),
    )
    base_urls: ClassVar[dict[Environment, str]] = {
        Environment.SANDBOX: "https://api-demo.bybit.com",
    }
