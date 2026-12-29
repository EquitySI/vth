"""Demo-only mode (Spec 33 section 14.7): no venue call leaves except to a demo endpoint.

Every test uses fake values and a recording transport; nothing opens a socket.
"""

from __future__ import annotations

import asyncio
import functools
import json
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, ClassVar

import httpx
import pytest
from exec_algos import EvenSlices, in_core
from fastapi.testclient import TestClient
from typer.testing import CliRunner
from venue_double import ANSWER, CLASSES, CREDENTIALS, Exchange, serve

from vector_trading.cli.main import app as cli_app
from vector_trading.connectors import registry
from vector_trading.connectors.base import Connector
from vector_trading.connectors.credentials import AccountDocument, FileStore, MemoryStore
from vector_trading.connectors.demo_guard import (
    DEMO_ENDPOINTS,
    DEMO_STREAM_ENDPOINTS,
    DemoTransport,
    HostTransport,
    demo_client,
    only_reads,
    require_demo_endpoint,
    require_demo_stream_url,
)
from vector_trading.connectors.errors import AccountHalted, ConnectorConfigError
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import ConnectorConfig, Environment
from vector_trading.connectors.service import ConnectorService
from vector_trading.services.settings import demo_only_from, load_settings

T0 = datetime(2026, 11, 24, 9, 0, tzinfo=UTC)
#: The classes that the packages of the order table serve in these tests (``venue_double.serve``).
BinanceDemo, BinanceSandbox, DnseSandbox, OkxSandbox, BybitSandbox = (
    CLASSES[name]
    for name in ("binance-demo", "binance-sandbox", "dnse-sandbox", "okx-sandbox", "bybit-sandbox")
)
CREDS = {"api_key": "public-key-1234", "api_secret": "secret-placeholder-0000"}
LIMIT_BUY = {
    "client_order_id": "demo-1",
    "symbol": "BTCUSDT",
    "side": "BUY",
    "type": "LIMIT",
    "qty": "0.001",
    "limit_price": "20000",
    "tif": "GTC",
}
DNSE_BUY = {
    "client_order_id": "demo-2",
    "symbol": "HPG",
    "side": "BUY",
    "type": "LIMIT",
    "qty": "100",
    "limit_price": "1000000",
    "tif": "DAY",
}
BINANCE = "https://testnet.binance.vision"
BINANCE_DEMO = "https://demo-api.binance.com"
DNSE = "https://sb-openapi.dnse.com.vn"
DNSE_STREAM = "wss://ws-sb-openapi.dnse.com.vn"
#: The host the pinned DNSE document names; no longer a sandbox host.
DNSE_OLD = "https://openapi-uat.dnse.com.vn"


# ---------------------------------------------------------------------- doubles


class LiveBinance(FakeConnector):
    """A LIVE double that resolves to the production host; records every build and request."""

    id: ClassVar[str] = "binance"
    name: ClassVar[str] = "Binance live double"
    hosts: ClassVar[dict[Environment, tuple[str, ...]]] = {Environment.LIVE: ("api.binance.com",)}
    base_urls: ClassVar[dict[Environment, str]] = {Environment.LIVE: "https://api.binance.com"}
    capabilities = replace(FakeConnector.capabilities, environments=(Environment.LIVE,))
    built: ClassVar[list[str]] = []
    requests: ClassVar[list[str]] = []

    def __init__(self, config: ConnectorConfig, *args: Any, **kwargs: Any) -> None:
        type(self).built.append(config.account)
        super().__init__(config, *args, **kwargs)

    def _request(self, method: str, path: str) -> None:
        type(self).requests.append(f"{method} {path}")
        super()._request(method, path)


class LiveDnse(LiveBinance):
    id: ClassVar[str] = "dnse"
    name: ClassVar[str] = "DNSE live double"
    hosts: ClassVar[dict[Environment, tuple[str, ...]]] = {
        Environment.LIVE: ("openapi.dnse.com.vn",)
    }
    base_urls: ClassVar[dict[Environment, str]] = {Environment.LIVE: "https://openapi.dnse.com.vn"}


class LookAlike(BinanceSandbox):  # type: ignore[misc, valid-type]
    """A class with a demo id that no package ships."""

    built: ClassVar[list[str]] = []

    def __init__(self, config: ConnectorConfig, *args: Any, **kwargs: Any) -> None:
        type(self).built.append(config.account)
        super().__init__(config, *args, **kwargs)


class Spoofed(LookAlike):
    """The look-alike that also claims the module and the name of the package's class."""


Spoofed.__module__ = BinanceSandbox.__module__
Spoofed.__qualname__ = BinanceSandbox.__qualname__


class Recording(httpx.AsyncBaseTransport):
    """Records every request that reaches the network side, then answers from ``answer``."""

    def __init__(self, answer: Callable[[httpx.Request], httpx.Response] | None = None) -> None:
        self.urls: list[str] = []
        self.methods: list[str] = []
        self._answer = answer or (lambda request: httpx.Response(200, json={}))

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.urls.append(str(request.url))
        self.methods.append(request.method)
        response = self._answer(request)
        response.request = request
        return response


def sync(func: Callable[..., Awaitable[None]]) -> Callable[..., None]:
    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> None:
        asyncio.run(func(*args, **kwargs))  # type: ignore[arg-type]

    return wrapper


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("VT_DEMO_ONLY", "VT_CONNECTORS", "VT_CONNECTORS_KEY", "VT_HOME"):
        monkeypatch.delenv(name, raising=False)
    LiveBinance.built.clear()
    LiveBinance.requests.clear()
    LookAlike.built.clear()
    serve(monkeypatch, *CLASSES.values())


def live_document(connector: str, account: str = "main", **changes: Any) -> AccountDocument:
    values: dict[str, Any] = {
        "connector": connector,
        "account": account,
        "environment": Environment.LIVE,
        "created_at": T0,
        "updated_at": T0,
        "fields": dict(CREDS),
        "live_enabled": True,
        "max_order_value": Decimal("1000000"),
        "caps_currency": "USDT",
    }
    values.update(changes)
    return AccountDocument(**values)


def live_service(home: Path, *, demo: bool, store: MemoryStore | None = None) -> ConnectorService:
    """A service over the LIVE doubles, with one stored, enabled LIVE account per double. The
    doubles count as the classes of their package, so what refuses them here is the mode."""
    store = store if store is not None else MemoryStore()
    store.save(live_document("binance"))
    store.save(live_document("dnse"))
    return ConnectorService(
        home,
        store=store,
        clock=lambda: T0,
        monotonic=lambda: 0.0,
        connectors={"binance": LiveBinance, "dnse": LiveDnse, "fake": FakeConnector},
        order_proof=lambda connector_id, cls: None,
        demo_only=demo,
        demo_transport=Recording(),
    )


def binance_service(
    home: Path, mock: Exchange, recording: list[str] | None = None, **kwargs: Any
) -> ConnectorService:
    """The registry's own ``binance-sandbox`` behind the demo guard, over the venue double."""

    def answer(request: httpx.Request) -> httpx.Response:
        if recording is not None:
            recording.append(str(request.url))
        return mock.handler(request)

    return ConnectorService(
        home,
        store=kwargs.pop("store", MemoryStore()),
        clock=mock.clock,
        monotonic=lambda: 0.0,
        demo_only=True,
        demo_transport=httpx.MockTransport(answer),
        **kwargs,
    )


async def add_binance(service: ConnectorService) -> None:
    service.add_account(
        "binance-sandbox:demo",
        fields=CREDENTIALS,
        max_order_value="1000",
        caps_currency="USDT",
    )
    await service.auth("binance-sandbox:demo")


def journal_lines(home: Path, stem: str) -> list[str]:
    path = home / "connectors" / f"{stem}.sends.jsonl"
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def assert_demo_refusal(error: BaseException) -> None:
    assert isinstance(error, AccountHalted)
    assert error.code == "CONNECTOR_HALTED"
    assert error.exit_code == 1
    assert error.details["reason"] == "demo_only"
    assert error.details["guard"] == "demo_endpoint"


# ---------------------------------------------------------------------- DG-01, DG-02


@sync
async def test_dg01_binance_sandbox_sends_only_to_the_testnet(tmp_path: Path) -> None:
    mock = Exchange()
    urls: list[str] = []
    service = binance_service(tmp_path, mock, urls)
    await add_binance(service)
    try:
        dry = await service.submit("binance-sandbox:demo", LIMIT_BUY)
        sent = await service.submit("binance-sandbox:demo", LIMIT_BUY, dry_run=False)
        opened: Any = service._open["binance-sandbox:demo"]
        transport = opened._http._transport
    finally:
        await service.aclose()

    assert dry["would_submit"] is True
    assert sent["ack"]["client_order_id"] == "demo-1"
    names = [item["name"] for item in sent["risk"]["checks"]]
    assert names[:2] == ["order_right", "demo_endpoint"]
    assert all(item["ok"] for item in sent["risk"]["checks"][:2])
    assert isinstance(transport, DemoTransport)
    assert urls and all(url.startswith(f"{BINANCE}/") for url in urls)
    assert mock.hosts == {"testnet.binance.vision"}
    assert [item.method for item in mock.requests].count("POST") == 1


@sync
async def test_dg02_dnse_sandbox_sends_only_to_its_sandbox_host(tmp_path: Path) -> None:
    mock = Exchange(coded=True)
    urls: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        urls.append(str(request.url))
        return mock.handler(request)

    service = ConnectorService(
        tmp_path,
        store=MemoryStore(),
        clock=mock.clock,
        monotonic=lambda: 0.0,
        demo_only=True,
        demo_transport=httpx.MockTransport(answer),
    )
    service.add_account(
        "dnse-sandbox:demo",
        fields=CREDENTIALS,
        max_order_value="200000000",
        caps_currency="VND",
    )
    try:
        step = await service.auth("dnse-sandbox:demo")
        assert step["step"]["id"] == "otp"
        await service.auth("dnse-sandbox:demo", ANSWER)
        snapshot = await service.account_snapshot("dnse-sandbox:demo")
        sent = await service.submit("dnse-sandbox:demo", DNSE_BUY, dry_run=False)
        await service.cancel("dnse-sandbox:demo", DNSE_BUY["client_order_id"])
    finally:
        await service.aclose()

    assert "cash" in snapshot
    assert sent["ack"]["client_order_id"] == DNSE_BUY["client_order_id"]
    assert urls and all(url.startswith(f"{DNSE}/") for url in urls)
    assert mock.hosts == {"sb-openapi.dnse.com.vn"}
    assert [item.method for item in mock.writes] == ["POST", "DELETE"]


@sync
async def test_a_stored_account_that_names_the_old_dnse_host_uses_the_new_one(
    tmp_path: Path,
) -> None:
    """No account document ever kept a base URL; one that carries it anyway is not steered by it."""
    mock = Exchange(coded=True)
    stored = live_document(
        "dnse-sandbox",
        environment=Environment.SANDBOX,
        fields=CREDENTIALS,
        live_enabled=False,
    ).to_storage()
    assert "base_url" not in stored
    store = MemoryStore()
    store.save(AccountDocument.from_storage({**stored, "base_url": DNSE_OLD}))
    network = Recording(mock.handler)
    service = ConnectorService(
        tmp_path,
        store=store,
        clock=mock.clock,
        monotonic=lambda: 0.0,
        demo_only=True,
        demo_transport=network,
    )
    try:
        step = await service.auth("dnse-sandbox:main")
    finally:
        await service.aclose()
    assert step["step"]["id"] == "otp"
    assert network.urls == [f"{DNSE}/account"]


@pytest.mark.parametrize("url", [DNSE_OLD, "https://openapi.dnse.com.vn"])
def test_a_config_with_another_dnse_host_names_the_host_to_use(url: str) -> None:
    with pytest.raises(ConnectorConfigError) as caught:
        DnseSandbox(
            ConnectorConfig(
                connector_id="dnse-sandbox",
                account="main",
                environment=Environment.SANDBOX,
                base_url=url,
            )
        )
    assert caught.value.details["field"] == "base_url"
    assert "Use one of: sb-openapi.dnse.com.vn." in str(caught.value)


# ---------------------------------------------------------------------- DG-03, DG-04


@pytest.mark.parametrize(
    ("target", "stem"), [("binance:main", "binance-main"), ("dnse:main", "dnse-main")]
)
@sync
async def test_dg03_dg04_a_live_double_is_refused_with_nothing_sent(
    tmp_path: Path, target: str, stem: str
) -> None:
    service = live_service(tmp_path, demo=True)
    with pytest.raises(AccountHalted) as caught:
        await service.submit(target, LIMIT_BUY, dry_run=False)
    await service.aclose()

    assert_demo_refusal(caught.value)
    assert LiveBinance.built == [] and LiveBinance.requests == []
    assert journal_lines(tmp_path, stem) == []
    rows = service.audit(target).read()
    assert len(rows) == 1
    row = rows[0]
    assert row["sent"] is False and row["dry_run"] is False
    assert row["error"]["code"] == "CONNECTOR_HALTED"
    checks = [(item["name"], item["ok"]) for item in row["risk"]["checks"]]
    assert checks == [("order_right", True), ("demo_endpoint", False)]


# ---------------------------------------------------------------------- DG-05, DG-06


@pytest.mark.parametrize("cls", [OkxSandbox, BybitSandbox, FakeConnector])
@sync
async def test_dg05_dg06_other_sandboxes_and_the_fake_are_refused(
    tmp_path: Path, cls: type[Connector]
) -> None:
    store = MemoryStore()
    store.save(
        live_document(cls.id, environment=Environment.SANDBOX, live_enabled=False, fields={})
    )
    service = ConnectorService(
        tmp_path,
        store=store,
        clock=lambda: T0,
        monotonic=lambda: 0.0,
        demo_only=True,
        demo_transport=Recording(),
    )
    target = f"{cls.id}:main"
    with pytest.raises(AccountHalted) as caught:
        await service.submit(target, LIMIT_BUY, dry_run=False)
    assert_demo_refusal(caught.value)
    with pytest.raises(AccountHalted):
        await service.open_orders(target)
    with pytest.raises(ConnectorConfigError) as added:
        service.add_account(f"{cls.id}:other", environment="sandbox")
    assert added.value.details == {
        "field": "connector",
        "reason": "demo_only",
        "guard": "demo_endpoint",
    }
    assert service._open == {}
    await service.aclose()


# ---------------------------------------------------------------------- DG-07 .. DG-12


@pytest.mark.parametrize(
    ("url", "allowed"),
    [
        (BINANCE, True),
        (f"{BINANCE}/", True),
        ("https://testnet.binance.vision:443", True),
        ("https://TESTNET.Binance.VISION", True),  # DG-12
        ("HTTPS://testnet.binance.vision/api", True),
        ("http://testnet.binance.vision", False),  # DG-07
        ("https://testnet.binance.vision:8443", False),  # DG-08
        ("https://testnet.binance.vision:80", False),
        ("https://testnet.binance.vision.", False),  # DG-09
        ("https://testnet.binance.vision.:443", False),
        ("https://testnet.binance.vision@evil.example", False),  # DG-10
        ("https://user:pw@testnet.binance.vision", False),
        ("https://testnet.binance.vision.evil.example", False),  # DG-11
        ("https://evil.example/testnet.binance.vision", False),
        ("https://evil.example\\@testnet.binance.vision", False),
        ("https://evil.example#@testnet.binance.vision", False),
        ("https://xn--testnet-binance-vision.example", False),
        ("https://testnet.binance.v\u0131s\u0131on", False),  # dotless i: an IDN look-alike
        ("https://127.0.0.1", False),
        ("https://[::1]", False),
        ("https://localhost", False),
        ("https://api.binance.com", False),
        ("wss://testnet.binance.vision", False),
        ("", False),
        (None, False),
    ],
)
def test_dg07_to_dg12_the_url_rules(url: str | None, allowed: bool) -> None:
    def run() -> None:
        require_demo_endpoint("binance-sandbox", Environment.SANDBOX, BinanceSandbox, url)

    if allowed:
        run()
        return
    with pytest.raises(AccountHalted) as caught:
        run()
    assert_demo_refusal(caught.value)


@pytest.mark.parametrize(
    ("url", "allowed"),
    [
        (BINANCE_DEMO, True),
        (f"{BINANCE_DEMO}/", True),
        ("https://demo-api.binance.com:443", True),
        ("https://DEMO-API.Binance.COM", True),
        ("http://demo-api.binance.com", False),
        ("https://demo-api.binance.com:8443", False),
        ("https://demo-api.binance.com.", False),
        ("https://user:pw@demo-api.binance.com", False),
        ("https://demo-api.binance.com@evil.example", False),
        ("https://demo-api.binance.com.evil.example", False),
        ("https://demo.binance.com", False),
        ("https://api.binance.com", False),
        ("https://api-gcp.binance.com", False),
        ("https://api1.binance.com", False),
        ("https://api2.binance.com", False),
        ("https://api3.binance.com", False),
        ("https://api4.binance.com", False),
        (BINANCE, False),
        ("wss://demo-api.binance.com", False),
        (None, False),
    ],
)
def test_the_url_rules_of_binance_demo(url: str | None, allowed: bool) -> None:
    def run() -> None:
        require_demo_endpoint("binance-demo", Environment.SANDBOX, BinanceDemo, url)

    if allowed:
        run()
        return
    with pytest.raises(AccountHalted) as caught:
        run()
    assert_demo_refusal(caught.value)


def look_alikes(scheme: str, host: str) -> list[str]:
    """URLs near ``scheme://host`` that are another host, port or scheme, or carry a user."""
    cyrillic = host.replace("openapi", "open\u0430pi")  # an IDN look-alike: a Cyrillic a
    return [
        f"{'http' if scheme == 'https' else 'ws'}://{host}",
        f"{scheme}://{host}:8443",
        f"{scheme}://{host}:80",
        f"{scheme}://{host}.",
        f"{scheme}://{host}.evil.example",
        f"{scheme}://evil-{host}",
        f"{scheme}://evil.{host}",
        f"{scheme}://user:pw@{host}",
        f"{scheme}://{host}@evil.example",
        f"{scheme}://evil.example\\@{host}",
        f"{scheme}://evil.example/{host}",
        f"{scheme}://evil.example#@{host}",
        f"{scheme}://{cyrillic}",
        f"{scheme}://xn--{host}",
        f"{scheme}://127.0.0.1",
        f"{scheme}://localhost",
    ]


#: Hosts of DNSE and of the other demo connectors that ``dnse-sandbox`` must never reach.
FOREIGN_HOSTS = [
    "openapi-uat.dnse.com.vn",
    "openapi.dnse.com.vn",
    "ws-openapi.dnse.com.vn",
    "dnse.com.vn",
    "testnet.binance.vision",
    "demo-api.binance.com",
]


@pytest.mark.parametrize(
    ("url", "allowed"),
    [
        (DNSE, True),
        (f"{DNSE}/", True),
        (f"{DNSE}:443/accounts", True),
        ("https://SB-OpenAPI.dnse.com.vn", True),
        *((url, False) for url in look_alikes("https", "sb-openapi.dnse.com.vn")),
        *((f"https://{host}", False) for host in FOREIGN_HOSTS),
        ("https://ws-sb-openapi.dnse.com.vn", False),
        ("wss://sb-openapi.dnse.com.vn", False),
        (DNSE_STREAM, False),
        ("", False),
        (None, False),
    ],
)
def test_the_url_rules_of_dnse_sandbox(url: str | None, allowed: bool) -> None:
    def run() -> None:
        require_demo_endpoint("dnse-sandbox", Environment.SANDBOX, DnseSandbox, url)

    if allowed:
        run()
        return
    with pytest.raises(AccountHalted) as caught:
        run()
    assert_demo_refusal(caught.value)


@pytest.mark.parametrize(
    ("url", "allowed"),
    [
        (DNSE_STREAM, True),
        (f"{DNSE_STREAM}:443/v1/stream", True),
        ("wss://WS-SB-OpenAPI.dnse.com.vn", True),
        *((url, False) for url in look_alikes("wss", "ws-sb-openapi.dnse.com.vn")),
        *((f"wss://{host}", False) for host in FOREIGN_HOSTS),
        ("wss://sb-openapi.dnse.com.vn", False),
        ("https://ws-sb-openapi.dnse.com.vn", False),
        (DNSE, False),
        ("", False),
        (None, False),
    ],
)
def test_the_websocket_url_rules_of_dnse_sandbox(url: str | None, allowed: bool) -> None:
    if allowed:
        require_demo_stream_url("dnse-sandbox", url)
        return
    with pytest.raises(AccountHalted) as caught:
        require_demo_stream_url("dnse-sandbox", url)
    assert_demo_refusal(caught.value)


@pytest.mark.parametrize("connector_id", ["binance-demo", "binance-sandbox", "dnse", "okx-sandbox"])
def test_the_dnse_hosts_serve_dnse_sandbox_only(connector_id: str) -> None:
    for url in (DNSE_STREAM, "wss://testnet.binance.vision", "wss://demo-api.binance.com"):
        with pytest.raises(AccountHalted) as caught:
            require_demo_stream_url(connector_id, url)
        assert_demo_refusal(caught.value)
    cls = {"binance-demo": BinanceDemo, "binance-sandbox": BinanceSandbox}.get(connector_id)
    with pytest.raises(AccountHalted):
        require_demo_endpoint(connector_id, Environment.SANDBOX, cls or DnseSandbox, DNSE)


@sync
async def test_the_transport_of_dnse_sandbox_sends_to_its_rest_host_only() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(307, headers={"Location": "https://openapi.dnse.com.vn/accounts"})

    network = Recording(answer)
    near = look_alikes("https", "sb-openapi.dnse.com.vn")
    refused = [
        # httpx cannot build a request to the xn-- one; the URL rules above refuse it.
        *(url for url in near if "xn--" not in url),
        *(f"https://{host}/accounts" for host in FOREIGN_HOSTS),
        DNSE_STREAM,
        "https://ws-sb-openapi.dnse.com.vn/accounts",
    ]
    async with demo_client("dnse-sandbox", network) as client:
        for url in refused:
            with pytest.raises(AccountHalted):
                await client.get(url)
        assert network.urls == []
        answered = await client.post("/accounts/1/orders", follow_redirects=True)
    assert answered.status_code == 307
    assert network.urls == [f"{DNSE}/accounts/1/orders"]


def test_the_two_binance_demo_connectors_do_not_stand_in_for_each_other() -> None:
    for connector_id, cls, url in (
        ("binance-demo", BinanceSandbox, BINANCE_DEMO),
        ("binance-sandbox", BinanceDemo, BINANCE),
        ("binance-sandbox", BinanceSandbox, BINANCE_DEMO),
    ):
        with pytest.raises(AccountHalted) as caught:
            require_demo_endpoint(connector_id, Environment.SANDBOX, cls, url)
        assert_demo_refusal(caught.value)

    class Copy(BinanceDemo):  # type: ignore[misc, valid-type]
        """The package's class under another name, claiming its module."""

    Copy.__module__ = BinanceDemo.__module__
    Copy.__qualname__ = BinanceDemo.__qualname__
    with pytest.raises(AccountHalted):
        require_demo_endpoint("binance-demo", Environment.SANDBOX, Copy, BINANCE_DEMO)
    with pytest.raises(AccountHalted):
        require_demo_endpoint("binance-demo", Environment.LIVE, BinanceDemo, BINANCE_DEMO)


@sync
async def test_the_transport_of_binance_demo_sends_to_its_host_only() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(307, headers={"Location": "https://api.binance.com/api/v3/order"})

    network = Recording(answer)
    refused = [
        "https://api.binance.com/api/v3/time",
        f"{BINANCE}/api/v3/time",
        "http://demo-api.binance.com/api/v3/time",
        "https://demo-api.binance.com:8443/api/v3/time",
        "https://demo-api.binance.com./api/v3/time",
    ]
    async with demo_client("binance-demo", network) as client:
        for url in refused:
            with pytest.raises(AccountHalted):
                await client.get(url)
        assert network.urls == []
        answered = await client.post(f"{BINANCE_DEMO}/api/v3/order", follow_redirects=True)
    assert answered.status_code == 307
    assert network.urls == [f"{BINANCE_DEMO}/api/v3/order"]


@pytest.mark.parametrize(
    "url",
    [
        "http://testnet.binance.vision/api/v3/time",
        "https://testnet.binance.vision:8443/api/v3/time",
        "https://testnet.binance.vision./api/v3/time",
        "https://testnet.binance.vision@evil.example/api/v3/time",
        "https://testnet.binance.vision.evil.example/api/v3/time",
        "https://api.binance.com/api/v3/time",
        "https://[::1]/api/v3/time",
        "https://localhost/api/v3/time",
        f"{DNSE}/api",
        f"{DNSE_OLD}/api",
    ],
)
@sync
async def test_the_transport_refuses_every_other_url_before_the_network(url: str) -> None:
    network = Recording()
    async with demo_client("binance-sandbox", network) as client:
        with pytest.raises(AccountHalted) as caught:
            await client.get(url)
        await client.get("https://TESTNET.binance.vision:443/api/v3/time")
    assert_demo_refusal(caught.value)
    assert network.urls == ["https://testnet.binance.vision/api/v3/time"]


@sync
async def test_a_redirect_to_another_host_is_never_followed() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "https://evil.example/steal"})

    network = Recording(answer)
    transport: Any = DemoTransport("binance-sandbox", network)
    async with httpx.AsyncClient(transport=transport, follow_redirects=True) as client:
        assert (await client.get(f"{BINANCE}/api/v3/time")).status_code == 302
    async with demo_client("binance-sandbox", network) as client:
        response = await client.get(f"{BINANCE}/api/v3/time")
    assert response.status_code == 302
    assert network.urls == [f"{BINANCE}/api/v3/time", f"{BINANCE}/api/v3/time"]


def test_the_allowlist_is_fixed_and_cannot_be_widened(monkeypatch: pytest.MonkeyPatch) -> None:
    assert dict(DEMO_ENDPOINTS) == {
        "binance-demo": "demo-api.binance.com",
        "binance-sandbox": "testnet.binance.vision",
        "dnse-lightspeed-api-v2-sandbox": "sb-openapi.dnse.com.vn",
        "dnse-sandbox": "sb-openapi.dnse.com.vn",
    }
    assert dict(DEMO_STREAM_ENDPOINTS) == {
        "dnse-lightspeed-api-v2-sandbox": "ws-sb-openapi.dnse.com.vn",
        "dnse-sandbox": "ws-sb-openapi.dnse.com.vn",
    }
    with pytest.raises(TypeError):
        DEMO_ENDPOINTS["okx-sandbox"] = "www.okx.com"  # type: ignore[index]
    with pytest.raises(TypeError):
        DEMO_STREAM_ENDPOINTS["dnse-sandbox"] = "ws-openapi.dnse.com.vn"  # type: ignore[index]
    monkeypatch.setenv("VT_DEMO_ENDPOINTS", "binance:api.binance.com")
    monkeypatch.setenv("VT_CONNECTORS_BINANCE_SANDBOX_BASE_URL", "https://api.binance.com")
    with pytest.raises(AccountHalted):
        require_demo_endpoint(
            "binance-sandbox", Environment.SANDBOX, BinanceSandbox, "https://api.binance.com"
        )
    with pytest.raises(AccountHalted):
        DemoTransport("okx-sandbox", Recording())


# ---------------------------------------------------------------------- DG-13


def test_dg13_a_look_alike_class_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    for cls in (LookAlike, Spoofed):
        with pytest.raises(AccountHalted) as caught:
            require_demo_endpoint("binance-sandbox", Environment.SANDBOX, cls, BINANCE)
        assert_demo_refusal(caught.value)
    with pytest.raises(AccountHalted):
        require_demo_endpoint("binance-sandbox", Environment.SANDBOX, DnseSandbox, BINANCE)
    with pytest.raises(AccountHalted):
        require_demo_endpoint("binance-sandbox", Environment.LIVE, BinanceSandbox, BINANCE)


@pytest.mark.parametrize("name", ["LookAlike", "Spoofed"])
@sync
async def test_dg13_a_class_that_is_not_the_one_of_the_package_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, name: str
) -> None:
    """``VT_CONNECTORS`` does not register it, and a service that is given it refuses it."""
    others = [cls for cls in CLASSES.values() if cls is not BinanceSandbox]
    monkeypatch.setattr(registry, "_REGISTRY", {})
    serve(monkeypatch, *others)
    with monkeypatch.context() as setting:
        setting.setenv("VT_CONNECTORS", f"{__name__}:{name}")
        with pytest.raises(ConnectorConfigError, match="'binance-sandbox' is in the order table"):
            registry.discover()
    assert ("binance-sandbox", Environment.SANDBOX) not in registry.discover()

    store = MemoryStore()
    store.save(live_document("binance-sandbox", environment=Environment.SANDBOX))
    network = Recording()
    service = ConnectorService(
        tmp_path, store=store, clock=lambda: T0, demo_only=True, demo_transport=network,
        connectors={"binance-sandbox": globals()[name]},
    )  # fmt: skip
    with pytest.raises(ConnectorConfigError) as added:
        service.add_account("binance-sandbox:other", fields=CREDS)
    assert added.value.details["reason"] == "demo_only"
    with pytest.raises(AccountHalted) as caught:
        await service.submit("binance-sandbox:main", LIMIT_BUY, dry_run=False)
    assert caught.value.details == {"reason": "orders_refused", "guard": "order_right"}
    with pytest.raises(AccountHalted) as read:
        await service.open_orders("binance-sandbox:main")
    assert_demo_refusal(read.value)
    await service.aclose()
    assert LookAlike.built == [] and network.urls == []


# ---------------------------------------------------------------------- DG-14


@sync
async def test_dg14_an_account_flipped_to_live_is_refused_right_before_the_send(
    tmp_path: Path,
) -> None:
    mock = Exchange()
    store = MemoryStore()
    flipped: list[str] = []
    urls: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        urls.append(f"{request.method} {request.url.path}")
        if request.url.path == "/instruments" and not flipped:
            document = store.load("binance-sandbox", "demo")
            assert document is not None
            store.save(replace(document, environment=Environment.LIVE))
            flipped.append("live")
        return mock.handler(request)

    service = ConnectorService(
        tmp_path,
        store=store,
        clock=mock.clock,
        monotonic=lambda: 0.0,
        demo_only=True,
        demo_transport=httpx.MockTransport(answer),
    )
    await add_binance(service)
    with pytest.raises(AccountHalted) as caught:
        await service.submit("binance-sandbox:demo", LIMIT_BUY, dry_run=False)
    await service.aclose()

    assert_demo_refusal(caught.value)
    assert flipped == ["live"]
    assert not [item for item in urls if not item.startswith("GET ")]
    assert [item.method for item in mock.requests if item.method != "GET"] == []
    assert journal_lines(tmp_path, "binance-sandbox-demo") == []
    row = service.audit("binance-sandbox:demo").read()[-1]
    assert row["sent"] is False
    failed = [item for item in row["risk"]["checks"] if not item["ok"]]
    assert [item["name"] for item in failed] == ["order_right"]
    assert failed[0]["detail"].startswith("before the send: demo-only mode")


@sync
async def test_a_base_url_changed_on_the_open_connector_is_refused_before_the_send(
    tmp_path: Path,
) -> None:
    """Attribute reassignment after construction: the recheck and the transport both refuse."""
    mock = Exchange()
    service = binance_service(tmp_path, mock)
    await add_binance(service)
    await service.submit("binance-sandbox:demo", LIMIT_BUY)
    connector = service._open["binance-sandbox:demo"]
    connector.config = replace(connector.config, base_url="https://api.binance.com")
    with pytest.raises(AccountHalted) as caught:
        await service.submit("binance-sandbox:demo", LIMIT_BUY, dry_run=False)
    assert_demo_refusal(caught.value)
    with pytest.raises(AccountHalted):
        await service.open_orders("binance-sandbox:demo")
    await service.aclose()
    assert mock.hosts == {"testnet.binance.vision"}
    assert [item.method for item in mock.requests if item.method != "GET"] == []


@sync
async def test_a_connector_whose_own_client_is_swapped_still_cannot_leave(tmp_path: Path) -> None:
    """The transport is the last line: a request built against another host never leaves."""
    mock = Exchange()
    service = binance_service(tmp_path, mock)
    await add_binance(service)
    await service.submit("binance-sandbox:demo", LIMIT_BUY)
    connector: Any = service._open["binance-sandbox:demo"]
    with pytest.raises(AccountHalted):
        await connector._http.get("https://api.binance.com/api/v3/time")
    await service.aclose()
    assert mock.hosts == {"testnet.binance.vision"}


# ---------------------------------------------------------------------- DG-15 .. DG-17


@sync
async def test_dg15_cancel_on_a_live_account_is_refused(tmp_path: Path) -> None:
    service = live_service(tmp_path, demo=True)
    with pytest.raises(AccountHalted) as caught:
        await service.cancel("binance:main", "c1")
    await service.aclose()
    assert_demo_refusal(caught.value)
    assert LiveBinance.built == [] and LiveBinance.requests == []
    row = service.audit("binance:main").read()[-1]
    assert row["action"] == "cancel" and row["sent"] is False
    assert row["error"]["code"] == "CONNECTOR_HALTED"
    assert row["risk"]["checks"] == [
        {"name": "demo_endpoint", "ok": False, "detail": row["risk"]["checks"][0]["detail"]}
    ]


@pytest.mark.parametrize("target", ["binance:main", "binance-sandbox:main", "okx-sandbox:main"])
def test_dg16_add_account_refuses_live_with_field_environment(tmp_path: Path, target: str) -> None:
    store = MemoryStore()
    service = ConnectorService(tmp_path, store=store, demo_only=True)
    with pytest.raises(ConnectorConfigError) as caught:
        service.add_account(target, environment="LIVE", fields=CREDS)
    assert caught.value.code == "CONNECTOR_CONFIG"
    assert caught.value.details["field"] == "environment"
    assert caught.value.details["reason"] == "demo_only"
    assert store.list() == []


def test_dg16_add_account_takes_the_demo_connectors(tmp_path: Path) -> None:
    service = ConnectorService(tmp_path, store=MemoryStore(), demo_only=True)
    assert service.add_account("binance-demo:demo")["environment"] == "SANDBOX"
    assert service.add_account("binance-sandbox:demo")["environment"] == "SANDBOX"
    assert service.add_account("dnse-sandbox:demo")["environment"] == "SANDBOX"
    with pytest.raises(ConnectorConfigError) as caught:
        service.add_account("binance:main")  # its default environment is LIVE
    assert caught.value.details["field"] == "environment"


def test_dg17_enable_live_is_refused(tmp_path: Path) -> None:
    service = live_service(tmp_path, demo=True)
    service.store.save(live_document("binance", live_enabled=False))
    with pytest.raises(AccountHalted) as caught:
        service.enable_live("binance:main", max_order_value="10", caps_currency="USDT")
    assert_demo_refusal(caught.value)
    stored = service.store.load("binance", "main")
    assert stored is not None and stored.live_enabled is False
    demo = ConnectorService(tmp_path / "demo", store=MemoryStore(), demo_only=True)
    demo.add_account("binance-sandbox:demo")
    view = demo.enable_live("binance-sandbox:demo", max_order_value="10", caps_currency="USDT")
    assert view["live_enabled"] is True


# ---------------------------------------------------------------------- DG-18, DG-19


@sync
async def test_dg18_mode_off_keeps_todays_path(tmp_path: Path) -> None:
    service = live_service(tmp_path, demo=False)
    assert service.demo_only is False
    await service.auth("binance:main")
    result = await service.submit("binance:main", LIMIT_BUY, dry_run=False)
    connector: Any = service._open["binance:main"]
    await service.aclose()

    assert result["ack"]["client_order_id"] == "demo-1"
    assert "demo_endpoint" not in [item["name"] for item in result["risk"]["checks"]]
    assert LiveBinance.built == ["main"]
    assert LiveBinance.requests.count("POST /orders") == 1
    assert isinstance(connector._http._transport, HostTransport)
    assert not isinstance(connector._http._transport, DemoTransport)
    assert service._clients == {}
    assert len(journal_lines(tmp_path, "binance-main")) == 1


@sync
async def test_dg18_mode_off_matches_a_service_built_before_the_guard(tmp_path: Path) -> None:
    """Off, the rows and results carry no trace of the mode: the same keys and checks."""
    service = ConnectorService(
        tmp_path,
        store=MemoryStore(),
        clock=lambda: T0,
        monotonic=lambda: 0.0,
        connectors={"fake": FakeConnector},
    )
    service.add_account(
        "fake:main",
        environment="sandbox",
        fields=CREDS,
        max_order_value="1000",
        caps_currency="USDT",
    )
    await service.auth("fake:main")
    result = await service.submit("fake:main", {**LIMIT_BUY, "type": "LIMIT"}, dry_run=False)
    await service.cancel("fake:main", "demo-1")
    await service.aclose()
    names = [item["name"] for item in result["risk"]["checks"]]
    assert names[:4] == ["order_right", "halt", "live_enabled", "max_order_value"]
    rows = service.audit("fake:main").read()
    assert rows[-1]["risk"]["checks"] == []


@sync
async def test_dg19_a_dry_run_on_a_live_account_sends_nothing(tmp_path: Path) -> None:
    service = live_service(tmp_path, demo=True)
    result = await service.submit("binance:main", LIMIT_BUY)
    await service.aclose()

    assert result["dry_run"] is True and result["would_submit"] is False
    right, first = result["risk"]["checks"][:2]
    assert (right["name"], right["ok"]) == ("order_right", True)
    assert first["name"] == "demo_endpoint" and first["ok"] is False
    assert LiveBinance.built == [] and LiveBinance.requests == []
    row = service.audit("binance:main").read()[-1]
    assert row["dry_run"] is True and row["sent"] is False
    assert row["risk"]["checks"][:2] == [right, first]
    assert row["result"] == {"would_submit": False}


# ---------------------------------------------------------------------- the other seams


@sync
async def test_every_read_of_a_live_account_is_refused_before_construction(tmp_path: Path) -> None:
    service = live_service(tmp_path, demo=True)
    reads: list[Callable[[], Awaitable[Any]]] = [
        lambda: service.auth("binance:main"),
        lambda: service.account_snapshot("binance:main"),
        lambda: service.open_orders("binance:main"),
        lambda: service.fills("binance:main"),
        lambda: service.quote("binance:main", "BTCUSDT"),
        lambda: service.instruments("binance:main"),
        lambda: service.instruments("fake"),
    ]
    for read in reads:
        with pytest.raises(AccountHalted) as caught:
            await read()
        assert_demo_refusal(caught.value)
    checks = await service.doctor("binance:main")
    connector_row = next(item for item in checks if item["name"] == "connector")
    assert connector_row["ok"] is False and "CONNECTOR_HALTED" in connector_row["detail"]
    await service.aclose()
    assert LiveBinance.built == [] and LiveBinance.requests == []


@sync
async def test_vt_demo_only_turns_the_mode_on_and_false_cannot_turn_it_off(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("VT_DEMO_ONLY", "1")
    service = live_service(tmp_path, demo=False)
    assert service.demo_only is True
    with pytest.raises(AccountHalted):
        await service.submit("binance:main", LIMIT_BUY, dry_run=False)
    await service.aclose()
    assert LiveBinance.built == []


@pytest.mark.parametrize(
    ("value", "on"),
    [
        (None, False),
        ("", False),
        ("0", False),
        ("false", False),
        ("No", False),
        (" off ", False),
        ("1", True),
        ("true", True),
        ("YES", True),
        ("on", True),
        ("2", True),
        ("treu", True),
    ],
)
def test_vt_demo_only_values(value: str | None, on: bool) -> None:
    env = {} if value is None else {"VT_DEMO_ONLY": value}
    assert demo_only_from(env) is on
    assert load_settings(env).demo_only is on


# ---------------------------------------------------------------------- DG-20 .. DG-23 (CLI, API)


@pytest.fixture
def live_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home with a stored LIVE ``binance:main`` served by the LIVE double, which
    counts as the class of its package."""
    monkeypatch.setattr(registry, "_REGISTRY", {})
    serve(monkeypatch, LiveBinance)
    (tmp_path / "alphas").mkdir()
    store = FileStore(tmp_path / "connectors")
    store.save(live_document("binance"))
    return tmp_path


def vth(home: Path, *args: str, input: str | None = None) -> tuple[int, dict[str, Any]]:
    result = CliRunner().invoke(cli_app, [*args, "--home", str(home)], input=input)
    return result.exit_code, json.loads(result.stdout)


def test_dg20_connectors_submit_live_exits_1_with_connector_halted(
    live_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VT_DEMO_ONLY", "1")
    order = json.dumps(LIMIT_BUY)
    code, body = vth(
        live_home, "connectors", "submit", "binance:main", "--order", "-", "--live", "--json",
        input=order,
    )  # fmt: skip
    assert code == 1
    assert body["error"]["code"] == "CONNECTOR_HALTED"
    assert body["error"]["details"]["reason"] == "demo_only"
    assert LiveBinance.built == [] and LiveBinance.requests == []
    assert journal_lines(live_home, "binance-main") == []


def test_dg17_cli_enable_live_is_refused(live_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VT_DEMO_ONLY", "1")
    code, body = vth(
        live_home, "connectors", "enable", "binance:main", "--max-order-value", "10",
        "--caps-currency", "USDT", "--live", "--i-understand-live-risk", "--json",
    )  # fmt: skip
    assert code == 1
    assert body["error"]["code"] == "CONNECTOR_HALTED"


def test_dg21_the_http_order_route_answers_a_4xx_with_the_code(
    live_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.server.app import create_app

    monkeypatch.setenv("VT_DEMO_ONLY", "1")
    settings = load_settings({"VT_HOME": str(live_home)})
    with TestClient(create_app(settings, web_dist=live_home / "no_ui")) as client:
        response = client.post(
            "/api/v1/connectors/accounts/binance/main/orders",
            json={"order": LIMIT_BUY, "dry_run": False},
        )
    assert 400 <= response.status_code < 500
    error = response.json()["error"]
    assert error["kind"] == "CONNECTOR_HALTED"
    assert error["details"]["reason"] == "demo_only"
    assert LiveBinance.built == [] and LiveBinance.requests == []


def test_dg22_config_show_reports_demo_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "alphas").mkdir()
    monkeypatch.setenv("VT_DEMO_ONLY", "1")
    code, body = vth(tmp_path, "config", "show", "--json")
    assert code == 0 and body["data"]["demo_only"] is True
    monkeypatch.delenv("VT_DEMO_ONLY")
    code, body = vth(tmp_path, "config", "show", "--json")
    assert code == 0 and body["data"]["demo_only"] is False


def test_dg23_live_run_live_is_refused_through_the_service(
    live_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VT_DEMO_ONLY", "1")
    code, body = vth(
        live_home, "live", "run", "--connector", "binance:main", "-a", "any_alpha",
        "-d", "any_dataset", "--max-order-value", "10", "--live", "--json",
    )  # fmt: skip
    assert code == 1, body
    assert body["error"]["code"] == "CONNECTOR_HALTED"
    assert body["error"]["details"]["reason"] == "demo_only"
    assert LiveBinance.built == [] and LiveBinance.requests == []


def test_dg23_exec_run_live_is_refused_through_the_service(
    live_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VT_DEMO_ONLY", "1")
    with in_core(EvenSlices()):
        code, body = vth(
            live_home, "exec", "run", "--account", "binance:main", "--symbol", "BTCUSDT",
            "--side", "buy", "--qty", "0.001", "--algo", "even-slices",
            "--window", "2026-11-24T09:00:00Z/2026-11-24T10:00:00Z", "--interval", "30m",
            "--live", "--json",
        )  # fmt: skip
    assert code == 1, body
    assert body["error"]["code"] == "CONNECTOR_HALTED"
    assert body["error"]["details"]["reason"] == "demo_only"
    assert LiveBinance.built == [] and LiveBinance.requests == []


# -- while a check of the connector runs (Spec 33 section 5.6) -----------------------------------------


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "HEAD"])
@sync
async def test_a_check_reads_and_writes_nothing_even_on_a_demo_account(method: str) -> None:
    network = Recording()
    async with demo_client("dnse-sandbox", network) as client:
        with only_reads("dnse-sandbox", client) as refused:
            await client.get(f"{DNSE}/account")
            with pytest.raises(AccountHalted) as caught:
                await client.request(method, f"{DNSE}/orders")
            assert refused == [caught.value]
        details = caught.value.details
        assert (details["reason"], details["guard"]) == ("check_only_reads", "venue_rules")
        assert network.urls == [f"{DNSE}/account"]
        await client.post(f"{DNSE}/orders")  # the check is over
    assert network.urls == [f"{DNSE}/account", f"{DNSE}/orders"]


@sync
async def test_two_accounts_do_not_share_a_check() -> None:
    """Another account sends while the check of the first one waits."""
    first, second = Recording(), Recording()
    async with (
        demo_client("dnse-sandbox", first) as one,
        demo_client("dnse-sandbox", second) as two,
    ):
        waits, goes = asyncio.Event(), asyncio.Event()

        async def check() -> None:
            with only_reads("dnse-sandbox", one):
                waits.set()
                await goes.wait()

        checking = asyncio.create_task(check())
        await waits.wait()
        await two.post(f"{DNSE}/orders")
        goes.set()
        await checking
    assert (first.urls, second.urls) == ([], [f"{DNSE}/orders"])


@sync
async def test_no_check_runs_on_a_client_that_the_core_did_not_make() -> None:
    async with httpx.AsyncClient(transport=Recording()) as client:
        with pytest.raises(AccountHalted), only_reads("dnse-sandbox", client):
            raise AssertionError("the check ran")
