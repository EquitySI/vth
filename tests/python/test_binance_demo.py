"""``binance-demo``: Binance spot Demo Trading at ``demo-api.binance.com`` and nowhere else.

The connector runs the whole contract suite on ``BinanceMock``; the tests below add its own rules:
one fixed host, no other host in either direction, keys that are not Testnet keys, no ``/sapi``
path, and an id only core's class can serve. Every key is fake and nothing opens a socket.
"""

from __future__ import annotations

import asyncio
import functools
import socket
from collections.abc import Awaitable, Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest

from vector_trading.connectors import registry
from vector_trading.connectors.credentials import MemoryStore
from vector_trading.connectors.demo_guard import DEMO_ENDPOINTS, class_base_url
from vector_trading.connectors.errors import (
    AuthFailed,
    ConnectorConfigError,
    ConnectorEnvironmentUnavailable,
    VenueUnavailable,
)
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import ConnectorConfig, Environment
from vector_trading.connectors.service import ConnectorService
from vector_trading.connectors.venues import KNOWN_LIVE
from vector_trading.connectors.venues.binance import wire
from vector_trading.connectors.venues.binance.demo import BinanceDemo
from vector_trading.connectors.venues.binance.sandbox import BinanceSandbox
from vector_trading.connectors.venues.binance.testing import BinanceMock
from vector_trading.connectors.venues.binance.testing import ContractCase as BinanceCase

HOST = "demo-api.binance.com"
BASE = f"https://{HOST}"
TESTNET = "https://testnet.binance.vision"
LIVE_HOSTS = (
    "api.binance.com",
    "api-gcp.binance.com",
    "api1.binance.com",
    "api2.binance.com",
    "api3.binance.com",
    "api4.binance.com",
)
KEY = "fake-key-0001"
SECRET = "fake-secret-0001"  # noqa: S105 - a fake test value
CREDS = {"api_key": KEY, "api_secret": SECRET}
LIMIT_BUY = {
    "client_order_id": "demo-trading-1",
    "symbol": "BTCUSDT",
    "side": "BUY",
    "type": "LIMIT",
    "qty": "0.001",
    "limit_price": "20000",
    "tif": "GTC",
}
#: Every URL that is not the demo endpoint: live, testnet, port, scheme, trailing dot, user name.
FOREIGN = [
    *(f"https://{host}/api/v3/time" for host in LIVE_HOSTS),
    f"{TESTNET}/api/v3/time",
    "https://demo.binance.com/api/v3/time",
    "https://demo-fapi.binance.com/fapi/v1/time",
    f"http://{HOST}/api/v3/time",
    f"https://{HOST}:8443/api/v3/time",
    f"https://{HOST}:80/api/v3/time",
    f"https://{HOST}./api/v3/time",
    f"https://{HOST}.evil.example/api/v3/time",
    f"https://{HOST}@evil.example/api/v3/time",
    f"https://user:pw@{HOST}/api/v3/time",
    "https://127.0.0.1/api/v3/time",
]


class TestBinanceDemoContract(BinanceCase):
    """The full contract suite over the Demo Trading connector."""

    connector_class = BinanceDemo


def sync(func: Callable[..., Awaitable[None]]) -> Callable[..., None]:
    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> None:
        asyncio.run(func(*args, **kwargs))  # type: ignore[arg-type]

    return wrapper


def config(connector_id: str = "binance-demo", **changes: Any) -> ConnectorConfig:
    made = ConnectorConfig(
        connector_id=connector_id,
        account="demo",
        environment=Environment.SANDBOX,
        fields=dict(CREDS),
    )
    return replace(made, **changes)


def demo_service(
    home: Path, answer: Callable[[httpx.Request], httpx.Response], mock: BinanceMock
) -> ConnectorService:
    """The registry's own ``binance-demo`` in demo-only mode, the venue under the guard."""
    service = ConnectorService(
        home,
        store=MemoryStore(),
        clock=mock.client_clock,
        monotonic=lambda: 0.0,
        demo_only=True,
        demo_transport=httpx.MockTransport(answer),
    )
    service.add_account(
        "binance-demo:demo", fields=dict(CREDS), max_order_value="1000", caps_currency="USDT"
    )
    return service


# ---------------------------------------------------------------------- one host


def test_the_host_is_the_constant_of_the_class_and_of_the_guard() -> None:
    assert BinanceDemo.base_urls == {Environment.SANDBOX: BASE}
    assert class_base_url(BinanceDemo, Environment.SANDBOX) == BASE
    assert DEMO_ENDPOINTS["binance-demo"] == HOST
    assert BinanceDemo.hosts == {Environment.SANDBOX: (HOST,), Environment.LIVE: LIVE_HOSTS}
    assert BinanceDemo.capabilities.environments == (Environment.SANDBOX,)


def test_the_testnet_connector_is_unchanged_and_cannot_reach_the_demo_host() -> None:
    assert BinanceSandbox.base_urls == {Environment.SANDBOX: TESTNET}
    assert BinanceSandbox.hosts == wire.HOSTS
    assert wire.HOSTS[Environment.SANDBOX] == ("testnet.binance.vision",)
    with pytest.raises(ConnectorConfigError):
        BinanceSandbox(config("binance-sandbox", base_url=BASE))
    with pytest.raises(ConnectorConfigError):
        BinanceSandbox(config("binance-sandbox")).require_sandbox_host(
            httpx.Request("GET", f"{BASE}/api/v3/time")
        )


@pytest.mark.parametrize(
    "url",
    [
        *(f"https://{host}" for host in LIVE_HOSTS),
        TESTNET,
        f"http://{HOST}",
        f"https://{HOST}:8443",
        f"https://{HOST}.",
        f"{BASE}/other",
        "https://evil.example",
    ],
)
def test_a_config_cannot_name_another_base_url(url: str) -> None:
    with pytest.raises(ConnectorConfigError) as caught:
        BinanceDemo(config(base_url=url))
    assert caught.value.details["field"] == "base_url"


def test_no_environment_variable_moves_the_host(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("VT_CONNECTORS_BINANCE_DEMO_BASE_URL", "BINANCE_BASE_URL", "VT_DEMO_ENDPOINTS"):
        monkeypatch.setenv(name, "https://api.binance.com")
    options = {"base_url": "https://api.binance.com", "host": "api.binance.com"}
    connector = BinanceDemo(config(options=options))
    assert connector.resolve_base_url(Environment.SANDBOX) == BASE


@pytest.mark.parametrize("url", FOREIGN)
@sync
async def test_every_other_url_is_refused_before_a_request(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without demo-only mode, on the real HTTP transport: no lookup and no connection."""
    attempts: list[Any] = []

    def refuse(*args: Any, **kwargs: Any) -> Any:
        attempts.append(args)
        raise OSError("no network in tests")

    client = httpx.AsyncClient()
    connector: Any = BinanceDemo(config(), http=client)
    with pytest.raises(ConnectorConfigError) as caught:
        connector.require_sandbox_host(httpx.Request("GET", url))
    assert caught.value.details["field"] == "base_url"
    assert "Nothing was sent." in str(caught.value)
    await connector.connect()
    # Patched after the event loop has its own sockets.
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    connector.resolve_base_url = lambda environment: url
    try:
        with pytest.raises(ConnectorConfigError):
            await connector.instruments()
        with pytest.raises(ConnectorConfigError):
            await connector.auth(dict(CREDS))
    finally:
        await connector.close()
        await client.aclose()
    assert attempts == []


@pytest.mark.parametrize("target", ["https://api.binance.com/api/v3/time", f"{TESTNET}/x"])
@sync
async def test_a_redirect_is_not_followed(target: str) -> None:
    seen: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.host)
        return httpx.Response(302, headers={"Location": target})

    http = httpx.AsyncClient(transport=httpx.MockTransport(answer), follow_redirects=True)
    connector = BinanceDemo(config(), http=http)
    await connector.connect()
    with pytest.raises(VenueUnavailable):
        await connector.instruments()
    await http.aclose()
    assert seen == [HOST]


# ---------------------------------------------------------------------- the account flow


@sync
async def test_every_request_of_an_account_goes_to_the_demo_host_and_none_to_sapi(
    tmp_path: Path,
) -> None:
    mock = BinanceMock(api_key=KEY, api_secret=SECRET)
    urls: list[httpx.URL] = []

    def answer(request: httpx.Request) -> httpx.Response:
        urls.append(request.url)
        return mock.handler(request)

    service = demo_service(tmp_path, answer, mock)
    key = "binance-demo:demo"
    try:
        assert (await service.auth(key))["authenticated"] is True
        await service.account_snapshot(key)
        await service.instruments(key)
        await service.quote(key, "BTCUSDT")
        planned = await service.submit(key, LIMIT_BUY)
        assert [item.method for item in mock.requests].count("POST") == 0
        sent = await service.submit(key, LIMIT_BUY, dry_run=False)
        assert len(await service.open_orders(key)) == 1
        await service.cancel(key, "demo-trading-1")
        assert await service.open_orders(key) == []
        await service.fills(key)
        checks = await service.doctor(key)
    finally:
        await service.aclose()

    assert planned["would_submit"] is True
    assert sent["ack"]["client_order_id"] == "demo-trading-1"
    assert [check["name"] for check in sent["risk"]["checks"][:2]] == [
        "order_right",
        "demo_endpoint",
    ]
    assert sent["risk"]["checks"][1] == {
        "name": "demo_endpoint",
        "ok": True,
        "detail": f"demo only: binance-demo sends to {BASE}",
    }
    assert {item["name"]: item["ok"] for item in checks}["host_match"] is True
    assert {(url.scheme, url.host, url.port) for url in urls} == {("https", HOST, None)}
    assert all(url.path.startswith("/api/v3/") for url in urls)
    writes = [(item.method, item.path) for item in mock.requests if item.method != "GET"]
    assert writes == [("POST", "/api/v3/order"), ("DELETE", "/api/v3/order")]


@pytest.mark.parametrize("cls", [BinanceDemo, BinanceSandbox])
@sync
async def test_a_refused_key_says_the_two_kinds_of_key_differ(cls: type[Any]) -> None:
    """-2015: a Testnet key at Demo Trading, or the other way round, with no key in the text."""
    mock = BinanceMock(api_key="fake-key-of-the-other-system", api_secret=SECRET)
    http = httpx.AsyncClient(transport=httpx.MockTransport(mock.handler))
    connector = cls(config(cls.id), http=http, clock=mock.client_clock)
    await connector.connect()
    with pytest.raises(AuthFailed) as caught:
        await connector.auth(dict(CREDS))
    await http.aclose()
    text = str(caught.value)
    assert "(-2015)" in text
    assert "Demo Trading keys and Spot Testnet keys are different" in text
    assert "'binance-demo' takes a key made at https://demo.binance.com/" in text
    assert "'binance-sandbox' one made at https://testnet.binance.vision" in text
    assert KEY not in text and SECRET not in text
    assert connector.authenticated is False


# ---------------------------------------------------------------------- the id


def _class(connector_id: str, environment: Environment) -> type[FakeConnector]:
    return type(
        "Other",
        (FakeConnector,),
        {
            "id": connector_id,
            "__module__": "some_package.venue",
            "capabilities": replace(FakeConnector.capabilities, environments=(environment,)),
        },
    )


def test_the_registry_lists_it_as_a_sandbox_of_binance() -> None:
    assert registry.resolve("binance-demo", Environment.SANDBOX) is BinanceDemo
    assert registry.default_environment("binance-demo") is Environment.SANDBOX
    assert registry.is_legacy_account("binance-demo", Environment.SANDBOX) is False
    assert registry.fill_venue("binance-demo") == "binance"
    assert "binance-demo" not in KNOWN_LIVE
    row = {item["id"]: item for item in registry.describe_all()}["binance-demo"]
    assert (row["kind"], row["venue"], row["installed"], row["install"]) == (
        "sandbox",
        "binance",
        True,
        None,
    )
    assert row["capabilities"]["environments"] == ["SANDBOX"]


def test_it_never_serves_live(tmp_path: Path) -> None:
    live = config(environment=Environment.LIVE)
    for refused in (
        lambda: BinanceDemo(live),
        lambda: registry.get("binance-demo", live),
        lambda: ConnectorService(tmp_path, store=MemoryStore()).add_account(
            "binance-demo:main", environment=Environment.LIVE
        ),
    ):
        with pytest.raises(ConnectorEnvironmentUnavailable) as caught:
            refused()
        assert caught.value.details["served"] == ["SANDBOX"]
        assert "for a live account use 'binance'" in str(caught.value).lower()


@pytest.mark.parametrize(
    ("connector_id", "environment", "said"),
    [
        ("binance-demo", Environment.LIVE, "must not end with '-sandbox' or be one of"),
        ("binance-demo", Environment.SANDBOX, "is already served by"),
        ("okx-demo", Environment.SANDBOX, "must end with '-sandbox'"),
    ],
)
def test_no_other_class_takes_the_id_and_no_other_demo_id_exists(
    connector_id: str, environment: Environment, said: str
) -> None:
    before = registry.discover()
    with pytest.raises(ConnectorConfigError) as caught:
        registry.register(_class(connector_id, environment))
    assert said in str(caught.value)
    assert registry.discover() == before


@sync
async def test_a_live_account_beside_it_is_still_refused_in_demo_only_mode(tmp_path: Path) -> None:
    mock = BinanceMock(api_key=KEY, api_secret=SECRET)
    service = demo_service(tmp_path, mock.handler, mock)
    with pytest.raises(ConnectorConfigError) as caught:
        service.add_account("binance:main", environment="LIVE", fields=dict(CREDS))
    assert caught.value.details["reason"] == "demo_only"
    await service.aclose()
    assert mock.requests == []
