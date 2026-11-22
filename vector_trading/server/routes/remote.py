"""Remote mode routes: pairing, device info, and unpair."""

from __future__ import annotations

import platform
from typing import Any

from fastapi import APIRouter, Request

from vector_trading.server.schemas import (
    MeResponse,
    PairRequest,
    PairResponse,
    ServerInfo,
    UnpairResponse,
)
from vector_trading.services.remote import pairing
from vector_trading.services.remote.errors import UnauthorizedError
from vector_trading.version import __version__

router = APIRouter(prefix="/remote", tags=["remote"])


def _server_info(request: Request) -> ServerInfo:
    server_name = getattr(request.app.state, "server_name", platform.node())
    ctx = getattr(request.app.state, "ctx", None)
    home_label = str(ctx.settings.home.name) if ctx is not None else "home"
    return ServerInfo(
        name=server_name,
        version=__version__,
        home_label=home_label,
    )


@router.post("/pair", response_model=PairResponse)
def pair(body: PairRequest, request: Request) -> Any:
    """Pair a device using a one-time pairing code."""
    store = getattr(request.app.state, "remote_store", None)
    if store is None:
        raise UnauthorizedError("remote mode is not enabled.")

    client = request.client
    client_ip = client.host if client else "127.0.0.1"
    info = _server_info(request)
    result = pairing.pair(
        store=store,
        code=body.code,
        device_name=body.device_name,
        platform=body.platform,
        client_ip=client_ip,
        server_info=info.model_dump(),
    )
    return PairResponse(
        device_id=result.device_id,
        token=result.token,
        scope=result.scope,
        server=info,
    )


@router.get("/me", response_model=MeResponse)
def me(request: Request) -> Any:
    """Return identity and status of the authenticated device."""
    device = getattr(request.state, "device", None)
    if device is None:
        raise UnauthorizedError()
    return MeResponse(
        device_id=device.id,
        name=device.name,
        platform=device.platform,
        scope=device.scope,
        created=device.created,
        server=_server_info(request),
    )


@router.post("/unpair", response_model=UnpairResponse)
def unpair(request: Request) -> Any:
    """Revoke pairing for the calling device."""
    device = getattr(request.state, "device", None)
    if device is None:
        raise UnauthorizedError()
    store = getattr(request.app.state, "remote_store", None)
    if store is not None:
        store.revoke_device(device.id)
    return UnpairResponse(device_id=device.id, revoked=True)


__all__ = ["router"]
