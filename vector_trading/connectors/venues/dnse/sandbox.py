"""The DNSE OpenAPI SANDBOX half: ``sb-openapi.dnse.com.vn``, and nothing else.

The connector ``dnse-sandbox`` serves exactly ``(SANDBOX,)`` (Spec 34, section 12). The sandbox
and production are distinct hosts, so the base carries both and ``sandbox_headers`` is empty (C13).
The auth plan (credentials, OTP, complete) is the same flow as the live connector's.
"""

from __future__ import annotations

from typing import ClassVar

from vector_trading.connectors.models import (
    AuthStep,
    Capabilities,
    Environment,
    FieldSpec,
    OrderType,
    TimeInForce,
)

from .base import COMPLETE_STEP, CREDENTIALS_STEP, OTP_STEP, DnseBase
from .wire import SANDBOX_HOST

__all__ = ["DnseSandbox"]


class DnseSandbox(DnseBase):
    """DNSE OpenAPI cash equities on DNSE's sandbox host: test money only."""

    id: ClassVar[str] = "dnse-sandbox"
    name: ClassVar[str] = "DNSE OpenAPI (sandbox)"
    version: ClassVar[str] = "0.1.0"
    description: ClassVar[str] = (
        "DNSE OpenAPI cash equities (HOSE, HNX, UPCoM): HMAC-signed requests, then an email or "
        "Smart OTP that mints the 8-hour trading token."
    )
    fields: ClassVar[tuple[FieldSpec, ...]] = CREDENTIALS_STEP.fields
    auth_steps: ClassVar[tuple[AuthStep, ...]] = (CREDENTIALS_STEP, OTP_STEP, COMPLETE_STEP)
    capabilities: ClassVar[Capabilities] = Capabilities(
        markets=("hose", "hnx", "upcom"),
        order_types=(OrderType.LIMIT,),
        tifs=(TimeInForce.DAY,),
        environments=(Environment.SANDBOX,),
        supports_cancel=True,
        supports_partial_fill=True,
        supports_stream=False,
        supports_quote=True,
        instrument_source="venue",
        notes="DNSE OpenAPI, STOCK market type only. LIMIT (LO) day orders on the round-lot "
        "board: DNSE also takes MOK/MAK/MTL/ATO/ATC market orders, but their remainder and "
        "auction semantics do not map onto the core MARKET order, so this connector offers "
        "LIMIT only. SANDBOX is sb-openapi.dnse.com.vn. Order entry needs the 8-hour trading "
        "token from the otp step. The touch is GET /price/{symbol}/quotes/latest (G1 depth: "
        "highest bid, lowest offer, thousands of VND scaled to VND, GMT+7 time used as Quote.at).",
    )
    #: The sandbox host, from the complete table the base inherits (C14); no marker (C13).
    base_urls: ClassVar[dict[Environment, str]] = {
        Environment.SANDBOX: f"https://{SANDBOX_HOST}",
    }
