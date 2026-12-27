"""The split of a venue's connectors into a sandbox and a live one, as the core keeps it.

Spec 34 sections 3, 6, 10 and 12: one definition of every sealed name, the install hint as pure
data, one environment for each id, and a base that refuses a request to any other host before a
socket opens. The connectors here are the ones of ``venue_double``; the core has none of a venue.
"""

from __future__ import annotations

import asyncio
import importlib
import os
import socket
import sys
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any, ClassVar

import httpx
import pytest
from venue_double import CLASSES, CREDENTIALS, CodedVenue, KeyedVenue, serve, venue_class

import vector_trading.connectors.venues as venues_package
from vector_trading.connectors import contract, registry
from vector_trading.connectors.contract import assert_single_source
from vector_trading.connectors.credentials import MemoryStore
from vector_trading.connectors.errors import (
    ConnectorConfigError,
    ConnectorEnvironmentUnavailable,
)
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import ConnectorConfig, Environment
from vector_trading.connectors.service import ConnectorService
from vector_trading.connectors.venues import KNOWN_LIVE, VenueBase, install_for

VENUES = ("binance", "bybit", "dnse", "okx")


@pytest.fixture(autouse=True)
def _clean_registry(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.delenv("VT_CONNECTORS", raising=False)
    registry.clear()
    yield
    registry.clear()


@pytest.fixture
def plugins(monkeypatch: pytest.MonkeyPatch) -> None:
    """The package of every sandbox connector of the order table is installed."""
    serve(monkeypatch, *CLASSES.values())


def test_the_core_has_no_folder_of_a_venue() -> None:
    folder = Path(venues_package.__file__).parent
    assert sorted(path.name for path in folder.rglob("*.py")) == [
        "__init__.py",
        "fence.py",
        "split.py",
        "table.py",
    ]
    assert {cls.id for cls in registry.discover().values()} == {"fake", "fake-otp", "fake-shared"}


@pytest.fixture
def forget_imports(tmp_path: Path) -> Iterator[None]:
    """Forget what a test imported from its own folder: the folder goes when the test passes, and
    a later import of the same name would look in it."""
    yield
    for name, module in list(sys.modules.items()):
        if str(getattr(module, "__file__", None) or "").startswith(f"{tmp_path}{os.sep}"):
            del sys.modules[name]


@pytest.mark.usefixtures("forget_imports")
def test_two_external_venues_do_not_collide(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two standalone external venues are different mappings, not copies (the CNX-04 bug)."""
    package = tmp_path / "external_venues"
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    for name in ("venue_alpha", "venue_beta"):
        (package / f"{name}.py").write_text(
            "def sign(secret: str, payload: str) -> str:\n"
            f"    return {name!r}\n"
            "\n"
            "\n"
            "class Half:\n"
            "    pass\n",
            encoding="utf-8",
        )
    monkeypatch.syspath_prepend(str(tmp_path))
    alpha = importlib.import_module("external_venues.venue_alpha").Half
    beta = importlib.import_module("external_venues.venue_beta").Half
    monkeypatch.setattr(
        contract.registry,
        "discover",
        lambda: {
            ("alpha", Environment.SANDBOX): alpha,
            ("beta", Environment.SANDBOX): beta,
        },
    )
    assert_single_source(alpha)  # type: ignore[arg-type]
    assert_single_source(beta)  # type: ignore[arg-type]


@pytest.mark.usefixtures("forget_imports")
def test_two_definitions_in_one_file_fail(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A second ``def sign`` in the same wire.py is a copy, exactly like one in another file."""
    package = tmp_path / "same_file_venue"
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    wire = package / "wire.py"
    wire.write_text(
        "def sign(secret: str, payload: str) -> str:\n"
        "    return 'first'\n"
        "\n"
        "def sign(secret: str, payload: str) -> str:\n"
        "    return 'copy'\n",
        encoding="utf-8",
    )
    (package / "half.py").write_text(
        "from .wire import sign\n\n\nclass Half:\n    pass\n",
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    module = importlib.import_module("same_file_venue.half")
    with pytest.raises(AssertionError) as caught:
        assert_single_source(module.Half)  # type: ignore[arg-type]
    message = str(caught.value)
    resolved = wire.resolve()
    assert "sign" in message
    assert f"{resolved}:1" in message, message
    assert f"{resolved}:4" in message, message


@pytest.mark.usefixtures("forget_imports")
def test_an_external_half_redefining_sign_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A live half inherits the base of its package but may not copy the venue's ``sign``."""
    package = tmp_path / "external_half"
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "wire.py").write_text(
        "def sign(secret: str, payload: str) -> str:\n    return 'wire'\n", encoding="utf-8"
    )
    (package / "base.py").write_text(
        "from vector_trading.connectors.venues import VenueBase\n"
        "\n"
        "from .wire import sign\n"
        "\n"
        "\n"
        "class Base(VenueBase):\n"
        "    pass\n",
        encoding="utf-8",
    )
    (package / "half.py").write_text(
        "from .base import Base\n"
        "\n"
        "\n"
        "class ExternalHalf(Base):\n"
        "    def sign(self, secret: str, payload: str) -> str:\n"
        "        return 'copied'\n",
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    module = importlib.import_module("external_half.half")
    with pytest.raises(AssertionError, match="sign"):
        assert_single_source(module.ExternalHalf)


@pytest.mark.usefixtures("forget_imports")
def test_half_overriding_a_sealed_name_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Behaviour 27 is hard: a half that redefines ``sign`` fails, not merely warns."""
    package = tmp_path / "venue_halves_fixture"
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "wire.py").write_text(
        "def sign(**kwargs: str) -> str:\n    return 'wire'\n", encoding="utf-8"
    )
    (package / "half.py").write_text(
        "from .wire import sign\n"
        "\n"
        "\n"
        "class Half:\n"
        "    def sign(self, secret: str = '', payload: str = '') -> str:\n"
        "        return 'half'\n",
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    module = importlib.import_module("venue_halves_fixture.half")
    with pytest.raises(AssertionError, match="venue_halves_fixture"):
        assert_single_source(module.Half)  # type: ignore[arg-type]


def test_known_halves_is_data() -> None:
    """``KNOWN_LIVE`` is data: the install hint names the distribution and imports nothing."""
    venues = ("binance", "okx", "bybit", "dnse", "ssi")
    assert dict.fromkeys(venues, "vector-trading-connectors") == KNOWN_LIVE
    for venue in KNOWN_LIVE:
        assert install_for(venue, Environment.LIVE) == "vector-trading-connectors"
    for connector_id in CLASSES:
        assert install_for(connector_id, Environment.LIVE) is None
    assert install_for("binance-sandbox", Environment.SANDBOX) == "equitysi.binance-demo"
    assert "vector_trading_connectors" not in sys.modules


# ---------------------------------------------------------------------- one id, one environment


def test_every_registered_class_keeps_the_id_rule(plugins: None) -> None:
    found = registry.discover()
    assert {name for name, _ in found if not name.startswith("fake")} == set(CLASSES)
    for (connector_id, environment), cls in found.items():
        if connector_id == "fake" or connector_id.startswith("fake-"):
            continue
        assert cls.capabilities.environments == (environment,), connector_id
        says_sandbox = connector_id.endswith("-sandbox") or connector_id == "binance-demo"
        assert says_sandbox == (environment is Environment.SANDBOX)


def test_each_plugin_is_registered_for_sandbox_only(plugins: None) -> None:
    for connector_id, cls in CLASSES.items():
        assert registry.resolve(connector_id, Environment.SANDBOX) is cls
        with pytest.raises(ConnectorEnvironmentUnavailable) as caught:
            registry.resolve(connector_id, Environment.LIVE)
        assert caught.value.details["served"] == ["SANDBOX"]


def test_the_venue_id_names_the_live_connector_only(plugins: None) -> None:
    """The bare id is never an alias in the registry: only a stored account document is."""
    for venue in VENUES:
        for environment in Environment:
            with pytest.raises(ConnectorEnvironmentUnavailable) as caught:
                registry.resolve(venue, environment)
            assert caught.value.code == "CONNECTOR_ENVIRONMENT_UNAVAILABLE"
        assert registry.default_environment(venue) is Environment.LIVE


def test_a_live_config_never_opens_a_sandbox_connector(plugins: None, tmp_path: Path) -> None:
    service = ConnectorService(tmp_path, store=MemoryStore())
    for connector_id, cls in CLASSES.items():
        venue = connector_id.partition("-")[0]
        config = ConnectorConfig(
            connector_id=connector_id,
            account="main",
            environment=Environment.LIVE,
            fields=CREDENTIALS,
        )
        with pytest.raises(ConnectorEnvironmentUnavailable) as caught:
            cls(config)
        assert caught.value.code == "CONNECTOR_ENVIRONMENT_UNAVAILABLE"
        assert caught.value.details["served"] == ["SANDBOX"]
        assert f"for a live account use '{venue}'." in str(caught.value).lower()
        with pytest.raises(ConnectorEnvironmentUnavailable):
            registry.get(connector_id, config)
        with pytest.raises(ConnectorEnvironmentUnavailable):
            service.add_account(f"{connector_id}:main", environment=Environment.LIVE)
    assert service.accounts() == []


def _sandbox_refusal(cls: type[Any]) -> ConnectorEnvironmentUnavailable:
    """The constructor's refusal of a ``SANDBOX`` config for a live-only class."""
    config = ConnectorConfig(
        connector_id=cls.id, account="main", environment=Environment.SANDBOX, fields={}
    )
    with pytest.raises(ConnectorEnvironmentUnavailable) as caught:
        cls(config)
    error = caught.value
    assert error.code == "CONNECTOR_ENVIRONMENT_UNAVAILABLE"
    assert error.details == {
        "connector_id": cls.id,
        "environment": "SANDBOX",
        "served": ["LIVE"],
        "install": None,
    }
    text = str(error).lower()
    assert "live account" not in text
    assert "add a live" not in text
    return error


@pytest.mark.parametrize("venue", VENUES)
def test_a_live_class_given_a_sandbox_config_names_the_sandbox_connector(venue: str) -> None:
    error = _sandbox_refusal(venue_class(venue))
    assert str(error).endswith(f"For a test account use '{venue}-sandbox'.")


@pytest.mark.parametrize(
    ("connector_id", "advice"),
    [
        ("ssi", "This venue has no sandbox connector."),
        ("fake-live-only", "Install a package that ships a SANDBOX half."),
    ],
)
def test_a_live_only_class_with_no_sandbox_names_no_live_account(
    connector_id: str, advice: str
) -> None:
    class LiveOnly(FakeConnector):
        id: ClassVar[str] = connector_id
        capabilities = replace(FakeConnector.capabilities, environments=(Environment.LIVE,))

    assert str(_sandbox_refusal(LiveOnly)).endswith(advice)


def test_describe_all_lists_the_fakes_the_plugins_and_the_live_ids(plugins: None) -> None:
    rows = registry.describe_all()
    assert [row["id"] for row in rows] == sorted(
        ["fake", "fake-otp", "fake-shared", *CLASSES, *KNOWN_LIVE]
    )
    by_id = {row["id"]: row for row in rows}
    for connector_id, cls in CLASSES.items():
        row = by_id[connector_id]
        assert (row["kind"], row["venue"], row["installed"], row["install"]) == (
            "sandbox",
            connector_id.partition("-")[0],
            True,
            None,
        )
        assert row["halves"] == [
            {
                "environment": "SANDBOX",
                "side": "external",
                "module": cls.__module__,
                "version": cls.version,
            }
        ]
        assert row["capabilities"]["environments"] == ["SANDBOX"]


# ---------------------------------------------------------------------- the host fence

#: The hosts of a venue whose sandbox has its own host, and of one that serves both on one host.
APART = {
    Environment.SANDBOX: ("sandbox.example.org",),
    Environment.LIVE: ("live.example.org", "live2.example.org"),
}
SHARED = {
    Environment.SANDBOX: ("one.example.org",),
    Environment.LIVE: ("one.example.org",),
}


class Fenced(VenueBase):
    """What a venue's base adds to its flow: the fence, asked right before each request."""

    async def _ask(self, method: str, path: str, body: Any = None, order: str = "") -> Any:
        given: dict[str, Any] = {"json": body} if method == "POST" else {"params": body or {}}
        url = f"{self.resolve_base_url(self.environment)}{path}"
        request = httpx.Request(method, url, headers=self.request_headers({}), **given)
        self.require_sandbox_host(request)
        assert self._http is not None
        return (await self._http.send(request, follow_redirects=False)).json()


def _sandbox(shape: str) -> Any:
    flow = CodedVenue if shape == "coded" else KeyedVenue
    hosts = SHARED if shape == "shared" else APART
    own = hosts[Environment.SANDBOX][0]
    cls: Any = type(
        "FencedVenue",
        (Fenced, flow),
        {
            "id": "desk-sandbox",
            "name": "Desk",
            "hosts": hosts,
            "base_urls": {Environment.SANDBOX: f"https://{own}"},
            "sandbox_headers": {"x-simulated": "1"} if shape == "shared" else {},
        },
    )
    config = ConnectorConfig(
        connector_id=cls.id,
        account="main",
        environment=Environment.SANDBOX,
        fields=CREDENTIALS,
    )
    return cls(config, http=httpx.AsyncClient())


SHAPES = pytest.mark.parametrize("shape", ["keyed", "coded", "shared"])


@pytest.fixture
def sockets(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """Every name lookup and connection attempt; none of them goes anywhere."""
    attempts: list[Any] = []

    def refuse(*args: Any, **kwargs: Any) -> Any:
        attempts.append(args)
        raise OSError("no network in tests")

    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    return attempts


def _foreign_urls(connector: Any) -> list[str]:
    own = connector.hosts[Environment.SANDBOX]
    foreign = [host for host in connector.hosts[Environment.LIVE] if host not in own]
    return [f"https://{host}/x" for host in foreign] + [
        "https://example.com/x",
        f"https://{own[0]}.example.com/x",
        f"https://{own[0]}@example.com/x",
        f"http://{own[0]}/x",
    ]


@SHAPES
def test_a_request_to_any_other_host_is_refused_before_a_socket_opens(
    shape: str, sockets: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Section 12.5 rule 2, on the real HTTP transport: nothing is resolved or connected."""
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy"):
        monkeypatch.delenv(name, raising=False)
    connector = _sandbox(shape)
    for url in _foreign_urls(connector):
        request = httpx.Request("GET", url, headers=dict(connector.request_headers()))
        with pytest.raises(ConnectorConfigError) as caught:
            connector.require_sandbox_host(request)
        assert caught.value.details["field"] == "base_url", url
        assert "Nothing was sent." in str(caught.value), url
    assert sockets == []


@SHAPES
def test_a_changed_base_url_reaches_no_transport_and_no_socket(
    shape: str, sockets: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A base URL that changes after construction and connect is still refused, unsent."""
    sent: list[httpx.Request] = []

    async def record(client: httpx.AsyncClient, request: httpx.Request, **_: Any) -> Any:
        sent.append(request)
        raise AssertionError("a request reached the HTTP client")

    monkeypatch.setattr(httpx.AsyncClient, "send", record)
    connector = _sandbox(shape)

    async def go() -> None:
        await connector.connect()
        connector.resolve_base_url = lambda environment: "https://example.com"
        try:
            await connector.instruments()
        finally:
            await connector.close()

    with pytest.raises(ConnectorConfigError) as caught:
        asyncio.run(go())
    assert caught.value.details["field"] == "base_url"
    assert sent == []
    assert sockets == []


@SHAPES
def test_the_send_path_asks_the_host_fence_before_it_sends(
    shape: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent: list[httpx.Request] = []
    asked: list[httpx.Request] = []

    async def record(client: httpx.AsyncClient, request: httpx.Request, **_: Any) -> Any:
        sent.append(request)
        raise AssertionError("a request reached the HTTP client")

    def refuse(request: httpx.Request) -> None:
        asked.append(request)
        raise ConnectorConfigError("fence", field="base_url")

    monkeypatch.setattr(httpx.AsyncClient, "send", record)
    connector = _sandbox(shape)
    connector.require_sandbox_host = refuse

    async def go() -> None:
        await connector.connect()
        try:
            await connector.instruments()
        finally:
            await connector.close()

    with pytest.raises(ConnectorConfigError, match="fence"):
        asyncio.run(go())
    assert [request.url.host for request in asked] == list(connector.hosts[Environment.SANDBOX])
    assert sent == []


def test_a_shared_host_needs_the_sandbox_marker_on_the_request() -> None:
    """One host for test and real money: only the marker tells them apart (C13)."""
    connector = _sandbox("shared")
    host = connector.hosts[Environment.SANDBOX][0]
    assert host in connector.hosts[Environment.LIVE]
    url = f"https://{host}/account"
    connector.require_sandbox_host(
        httpx.Request("GET", url, headers=dict(connector.request_headers()))
    )
    with pytest.raises(ConnectorConfigError, match=r"Nothing was sent\."):
        connector.require_sandbox_host(httpx.Request("GET", url))


def test_a_client_that_follows_redirects_is_not_followed_out_of_the_fence() -> None:
    seen: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.host)
        return httpx.Response(302, json={}, headers={"Location": "https://live.example.org/x"})

    connector = _sandbox("keyed")
    connector._http = httpx.AsyncClient(
        transport=httpx.MockTransport(answer), follow_redirects=True
    )

    async def go() -> None:
        await connector.connect()
        assert await connector._ask("GET", "/instruments") == {}

    asyncio.run(go())
    assert seen == ["sandbox.example.org"]
