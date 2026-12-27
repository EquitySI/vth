"""Connector doubles that really send, over a transport that records (Spec 33 section 14.11).

``OrderDouble`` keeps the fake's order book and sends one HTTP request for every operation, on the
client it is given. Given none, it opens its own on the same recording transport, so a request is
seen whichever client carried it. No double opens a socket.
"""

from __future__ import annotations

import asyncio
import base64
import functools
import hashlib
import itertools
import json
import re
import socket
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from importlib import metadata
from pathlib import Path
from typing import Any, ClassVar

import httpx
import pytest

from vector_trading.connectors import install_proof, registry
from vector_trading.connectors.credentials import AccountDocument
from vector_trading.connectors.demo_guard import DEMO_ENDPOINTS, ORDER_ROWS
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
    #: Keep the order book in memory, whatever home the process has.
    in_memory: ClassVar[bool] = False

    def __init__(self, config: Any, *args: Any, **kwargs: Any) -> None:
        type(self).built.append(config.account)
        if self.in_memory:
            kwargs["root"] = None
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


class DemoVenue(FakeConnector):
    """The fake venue as a plugin ships it: one environment, the demo one."""

    capabilities = replace(FakeConnector.capabilities, environments=(Environment.SANDBOX,))


class LiveVenue(FakeConnector):
    """The fake venue as a plugin ships it: one environment, the live one."""

    capabilities = replace(FakeConnector.capabilities, environments=(Environment.LIVE,))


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


COMMIT = "1234567890abcdef1234567890abcdef12345678"
REPOSITORY = "https://github.com/EquitySI/vth-community"
_COUNT = itertools.count()

#: What a package ships when a test names no base: the fake venue in one environment, on one host,
#: with one HTTP request for every call on the client the core gives it, and none without one.
SHIPPED = """
from dataclasses import replace

from vector_trading.connectors.errors import ConnectorConfigError
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import Environment


class Shipped(FakeConnector):
    name = "{connector_id} package"
    hosts = {{Environment.{environment}: ("{host}",)}}
    base_urls = {{Environment.{environment}: "https://{host}"}}
    capabilities = replace(
        FakeConnector.capabilities, environments=(Environment.{environment},)
    )

    async def _send(self, method, path):
        if self._http is None:
            raise ConnectorConfigError("the connector needs the HTTP client of the core")
        url = self.resolve_base_url(self.environment)
        return await self._http.request(method, f"{{url}}{{path}}")

    async def connect(self):
        await super().connect()
        await self._send("GET", "/time")

    async def account(self):
        await self._send("GET", "/account")
        return await super().account()

    async def open_orders(self):
        await self._send("GET", "/orders")
        return await super().open_orders()

    async def fills_since(self, cursor):
        await self._send("GET", "/fills")
        return await super().fills_since(cursor)

    async def submit(self, order):
        await self._send("POST", "/orders")
        return await super().submit(order)

    async def cancel(self, client_order_id):
        await self._send("DELETE", f"/orders/{{client_order_id}}")
        await super().cancel(client_order_id)
"""


def _shipped(connector_id: str) -> tuple[str, str]:
    """The code of the class a package ships for an id, and the name of that class: the one
    environment and the demo host of its row in the order table."""
    row = ORDER_ROWS.get(connector_id)
    environment = (row.environment if row is not None else None) or Environment.SANDBOX
    kind = "live" if environment is Environment.LIVE else "test"
    host = DEMO_ENDPOINTS.get(connector_id, f"{kind}.example.com")
    code = SHIPPED.format(connector_id=connector_id, environment=environment.name, host=host)
    return code, "Shipped"


class InstalledPackage:
    """A connector package as pip leaves it in ``site``: 12 hashed files, ``RECORD`` and
    ``direct_url.json``. Each has a module name of its own, so no two tests share a class.

    ``base`` (``module:Class``) is the class its connector is built on; without one it is
    ``SHIPPED``, which sends."""

    def __init__(
        self,
        site: Path,
        name: str = "equitysi.dnse-sandbox",
        connector_id: str = "dnse-sandbox",
        base: str = "",
        body: str = "",
    ) -> None:
        self.site, self.name = site, name
        digest = hashlib.sha256(f"{site}/{name}".encode()).hexdigest()
        self.module = f"packaged_{digest[:12]}_{next(_COUNT)}"
        self.folder = site / self.module
        self.info = site / f"{re.sub('[-_.]+', '_', name)}-1.0.0.dist-info"
        self.folder.mkdir(parents=True)
        self.info.mkdir()
        module, _, parent = base.partition(":")
        source = f"from {module} import {parent}\n"
        if not base:
            source, parent = _shipped(connector_id)
        code = f"{body}\n{source}\n\nclass Packaged({parent}):\n    id = {connector_id!r}\n"
        (self.folder / "__init__.py").write_text(code, encoding="utf-8")
        for number in range(8):
            (self.folder / f"part_{number}.py").write_text(f"N = {number}\n", encoding="utf-8")
        (self.info / "METADATA").write_text(
            f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0.0\n", encoding="utf-8"
        )
        (self.info / "entry_points.txt").write_text(
            f"[vector_trading.connectors]\n{connector_id} = {self.module}:Packaged\n",
            encoding="utf-8",
        )
        self.source(
            {"url": REPOSITORY, "vcs_info": {"vcs": "git", "commit_id": COMMIT}}, record=False
        )
        self.record()

    @property
    def files(self) -> list[Path]:
        """The hashed files."""
        found = [*self.folder.glob("*.py"), *self.info.iterdir()]
        return sorted(path for path in found if path.name != "RECORD")

    def record(self) -> None:
        """Write ``RECORD`` from the files as they are now."""
        lines = []
        for path in self.files:
            digest = hashlib.sha256(path.read_bytes()).digest()
            text = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
            lines.append(f"{path.relative_to(self.site)},sha256={text},{path.stat().st_size}")
        lines.append(f"{self.info.name}/RECORD,,")
        (self.info / "RECORD").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def source(self, document: Mapping[str, Any], *, record: bool = True) -> None:
        """Say in ``direct_url.json`` where the package was installed from."""
        (self.info / "direct_url.json").write_text(json.dumps(document), encoding="utf-8")
        if record:
            self.record()

    def entry(self) -> metadata.EntryPoint:
        """The package's entry point, with its distribution, as ``importlib.metadata`` finds it."""
        (dist,) = metadata.distributions(name=self.name, path=[str(self.site)])
        (found,) = dist.entry_points
        return found

    def load(self, monkeypatch: pytest.MonkeyPatch) -> type:
        """Load the class through its entry point, with its origin recorded."""
        monkeypatch.syspath_prepend(str(self.site))
        entry = self.entry()
        cls = entry.load()
        install_proof.record_origin(cls, entry.dist)
        return cls


def listed(package: str) -> dict[str, str | None]:
    """A catalog copy that lists ``COMMIT`` for every package."""
    return {COMMIT: None}


def install_official(
    monkeypatch: pytest.MonkeyPatch, folder: Path, *connector_ids: str
) -> dict[str, InstalledPackage]:
    """Install the package of the order table's row for each id, from a commit that the catalog
    lists, and serve nothing else beside the fakes. One id for each package."""
    found: dict[str, InstalledPackage] = {}
    for connector_id in connector_ids:
        name = ORDER_ROWS[connector_id].package
        assert name is not None, f"{connector_id} is a fake"
        package = InstalledPackage(folder / f"site-{connector_id}", name, connector_id)
        monkeypatch.syspath_prepend(str(package.site))
        found[connector_id] = package
    entries = [package.entry() for package in found.values()]
    monkeypatch.setattr(registry, "_entry_points", lambda: entries)
    problem = install_proof.problem
    monkeypatch.setattr(
        install_proof, "problem", lambda cls, package, known=listed: problem(cls, package, known)
    )
    registry.clear()
    return found
