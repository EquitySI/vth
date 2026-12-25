"""Connector doubles that really send, over a transport that records (Spec 33 section 14.11).

``OrderDouble`` keeps the fake's order book and sends one HTTP request for every operation, on the
client it is given. Given none, it opens its own on the same recording transport, so a request is
seen whichever client carried it. No double opens a socket.
"""

from __future__ import annotations

import asyncio
import functools
import socket
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, ClassVar

import httpx
import pytest

from vector_trading.connectors.credentials import AccountDocument
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import (
    AccountSnapshot,
    AuthStep,
    Environment,
    OrderAck,
    OrderRequest,
)

T0 = datetime(2026, 11, 24, 9, 0, tzinfo=UTC)
CREDS = {"api_key": "public-key-1234", "api_secret": "secret-placeholder-0000"}
LIMIT_BUY = {
    "client_order_id": "right-1",
    "symbol": "BTCUSDT",
    "side": "BUY",
    "type": "LIMIT",
    "qty": "0.001",
    "limit_price": "20000",
    "tif": "GTC",
}


class Recording(httpx.AsyncBaseTransport):
    """Records every request that would leave, then answers from ``answer``."""

    def __init__(self, answer: Callable[[httpx.Request], httpx.Response] | None = None) -> None:
        self.requests: list[tuple[str, str]] = []
        self._answer = answer or (lambda request: httpx.Response(200, json={}))

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.requests.append((request.method, str(request.url)))
        response = self._answer(request)
        response.request = request
        return response

    @property
    def writes(self) -> list[tuple[str, str]]:
        """The requests that are not a read."""
        return [item for item in self.requests if item[0] != "GET"]


class OrderDouble(FakeConnector):
    """The fake venue over HTTP: every operation sends one request, and nothing refuses an order."""

    network: ClassVar[Recording]
    built: ClassVar[list[str]]

    def __init__(self, config: Any, *args: Any, **kwargs: Any) -> None:
        type(self).built.append(config.account)
        super().__init__(config, *args, **kwargs)
        self._own: httpx.AsyncClient | None = None

    async def _send(self, method: str, path: str) -> httpx.Response:
        client = self._http
        if client is None:
            if self._own is None:
                self._own = httpx.AsyncClient(transport=type(self).network)
            client = self._own
        return await client.request(method, f"{self.resolve_base_url(self.environment)}{path}")

    async def connect(self) -> None:
        await super().connect()
        await self._send("GET", "/time")

    async def close(self) -> None:
        await super().close()
        if self._own is not None:
            await self._own.aclose()

    async def auth(self, inputs: dict[str, str]) -> AuthStep | None:
        await self._send("GET", "/session")
        return await super().auth(inputs)

    async def account(self) -> AccountSnapshot:
        await self._send("GET", "/account")
        return await super().account()

    async def submit(self, order: OrderRequest) -> OrderAck:
        await self._send("POST", "/orders")
        return await super().submit(order)

    async def cancel(self, client_order_id: str) -> None:
        await self._send("DELETE", f"/orders/{client_order_id}")
        await super().cancel(client_order_id)


def order_double(
    connector_id: str,
    environment: Environment = Environment.LIVE,
    *,
    host: str = "live.example.com",
    network: Recording | None = None,
    **attributes: Any,
) -> type[OrderDouble]:
    """A new class with this id, one environment and one host, on ``network``."""
    values: dict[str, Any] = {
        "id": connector_id,
        "name": f"{connector_id} double",
        "hosts": {environment: (host,)},
        "base_urls": {environment: f"https://{host}"},
        "capabilities": replace(FakeConnector.capabilities, environments=(environment,)),
        "network": network if network is not None else Recording(),
        "built": [],
        **attributes,
    }
    return type("Double", (OrderDouble,), values)


def stored_account(
    connector_id: str, environment: Environment = Environment.LIVE, **changes: Any
) -> AccountDocument:
    """An account document that every older check accepts: enabled, with a cap and its currency."""
    values: dict[str, Any] = {
        "connector": connector_id,
        "account": "main",
        "environment": environment,
        "created_at": T0,
        "updated_at": T0,
        "fields": dict(CREDS),
        "live_enabled": True,
        "max_order_value": Decimal("1000000"),
        "caps_currency": "USDT",
    }
    values.update(changes)
    return AccountDocument(**values)


def no_sockets(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail the test on any connection to another computer; an event loop's own pair stays."""

    def refused(self: socket.socket, address: Any) -> None:
        raise AssertionError(f"a socket was opened to {address!r}")

    monkeypatch.setattr(socket.socket, "connect", refused)
    monkeypatch.setattr(socket.socket, "connect_ex", refused)


def sync(func: Callable[..., Awaitable[None]]) -> Callable[..., None]:
    """Run an async test in its own event loop."""

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> None:
        asyncio.run(func(*args, **kwargs))  # type: ignore[arg-type]

    return wrapper


def order(**changes: str) -> Mapping[str, str]:
    """The one test order, with changes."""
    return {**LIMIT_BUY, **changes}
