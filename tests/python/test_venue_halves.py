"""The core sandbox halves: the shared mapping, the host tables and the contract suite.

Spec 34 sections 3, 6, 10 and 11. Each sandbox half runs the whole ``ConnectorContract``; the
tests below add the split's own rules: one definition of every sealed name, no narrowing of the
host data, the install hint as pure data, and a half whose flow override is the code that runs.
Section 12 (D-115) adds: each core venue connector is ``<venue>-sandbox`` (or ``binance-demo``,
Binance's second test system, whose own rules are in ``test_binance_demo.py``), serves ``SANDBOX``
only, and its base refuses a request to any other host before a socket opens.
"""

from __future__ import annotations

import asyncio
import importlib
import os
import socket
import sys
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, ClassVar

import httpx
import pytest

from vector_trading.connectors import contract, registry
from vector_trading.connectors.contract import assert_single_source
from vector_trading.connectors.credentials import MemoryStore
from vector_trading.connectors.errors import (
    AuthFailed,
    ConnectorConfigError,
    ConnectorEnvironmentUnavailable,
)
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import (
    ConnectorConfig,
    Environment,
    Fill,
    OrderAck,
    OrderRequest,
    Side,
)
from vector_trading.connectors.service import ConnectorService
from vector_trading.connectors.venues import KNOWN_LIVE, install_for
from vector_trading.connectors.venues.binance.base import BinanceBase
from vector_trading.connectors.venues.binance.demo import BinanceDemo
from vector_trading.connectors.venues.binance.sandbox import BinanceSandbox
from vector_trading.connectors.venues.binance.testing import BinanceMock
from vector_trading.connectors.venues.binance.testing import ContractCase as BinanceContractCase
from vector_trading.connectors.venues.binance.wire import Context as BinanceContext
from vector_trading.connectors.venues.binance.wire import fills_cursor as binance_fills_cursor
from vector_trading.connectors.venues.binance.wire import map_error as binance_map_error
from vector_trading.connectors.venues.binance.wire import sign as binance_sign
from vector_trading.connectors.venues.bybit.base import BybitBase
from vector_trading.connectors.venues.bybit.sandbox import BybitSandbox
from vector_trading.connectors.venues.bybit.testing import ContractCase as BybitContractCase
from vector_trading.connectors.venues.dnse.base import DnseBase
from vector_trading.connectors.venues.dnse.sandbox import DnseSandbox
from vector_trading.connectors.venues.dnse.testing import ContractCase as DnseContractCase
from vector_trading.connectors.venues.dnse.wire import Context as DnseContext
from vector_trading.connectors.venues.dnse.wire import fills_cursor as dnse_fills_cursor
from vector_trading.connectors.venues.dnse.wire import map_error as dnse_map_error
from vector_trading.connectors.venues.dnse.wire import sign as dnse_sign
from vector_trading.connectors.venues.okx.base import OkxBase
from vector_trading.connectors.venues.okx.sandbox import OkxSandbox
from vector_trading.connectors.venues.okx.testing import ContractCase as OkxContractCase
from vector_trading.connectors.venues.okx.testing import OkxMock
from vector_trading.connectors.venues.okx.testing import fixture as okx_fixture
from vector_trading.connectors.venues.okx.wire import Context as OkxContext
from vector_trading.connectors.venues.okx.wire import map_error as okx_map_error
from vector_trading.connectors.venues.okx.wire import sign as okx_sign

HALVES: tuple[tuple[type[Any], type[Any], str], ...] = (
    (BinanceSandbox, BinanceBase, "binance"),
    (OkxSandbox, OkxBase, "okx"),
    (DnseSandbox, DnseBase, "dnse"),
    (BybitSandbox, BybitBase, "bybit"),
)

HALVES_BY_ID: dict[str, tuple[type[Any], type[Any]]] = {
    connector_id: (half, base) for half, base, connector_id in HALVES
}

MARKER = BinanceContractCase.secret_marker


class TestBinanceSandboxContract(BinanceContractCase):
    """The full contract suite over the core Binance sandbox half."""


class TestOkxSandboxContract(OkxContractCase):
    """The full contract suite over the core OKX sandbox half."""


class TestDnseSandboxContract(DnseContractCase):
    """The full contract suite over the core DNSE sandbox half."""


class TestBybitSandboxContract(BybitContractCase):
    """The full contract suite over the core Bybit sandbox half."""


@pytest.fixture
def forget_imports(tmp_path: Path) -> Iterator[None]:
    """Forget what a test imported from its own folder: the folder goes when the test passes, and
    a later import of the same name would look in it."""
    yield
    for name, module in list(sys.modules.items()):
        if str(getattr(module, "__file__", None) or "").startswith(f"{tmp_path}{os.sep}"):
            del sys.modules[name]


def test_one_copy_of_each_mapping() -> None:
    """Behaviour 27: every sealed name is defined in exactly one module per venue."""
    for half, _, _ in HALVES:
        assert_single_source(half)


def test_signing_known_answers() -> None:
    """An independent oracle for each venue's rule; a mock/production pair cannot drift."""
    assert (
        binance_sign("secret", "symbol=BTCUSDT&timestamp=1700000000000")
        == "6244d11c958f45ac56733152cb3cb1831d23a2b3709b3a88b8b42a072aceb410"
    )
    assert (
        okx_sign("secret", "2026-01-01T00:00:00.000ZGET/api/v5/account/balance")
        == "dXm1FhDmtfg83utkhz75XMXQs4uV8ll7calS5gvlA6o="
    )
    assert (
        dnse_sign("secret", "GET", "/accounts", "Tue, 24 Mar 2026 03:00:00 GMT", "abc123")
        == "%2F%2BCqID1nRpQ9Q0VRfgS5UoBAhygMWwZe6Phpy9PTGIQ%3D"
    )


def test_two_venue_packages_do_not_collide(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A second venue's ``sign`` is a different mapping, not a copy of the first (section 6)."""
    alpha = tmp_path / "alpha_wire.py"
    beta = tmp_path / "beta_wire.py"
    alpha.write_text("def sign(secret: str, payload: str) -> str:\n    return 'a'\n")
    beta.write_text("def sign(secret: str, payload: str) -> str:\n    return 'b'\n")
    monkeypatch.setattr(
        contract,
        "_venue_files",
        lambda: {
            "vector_trading.connectors.venues.alpha.wire": alpha,
            "vector_trading.connectors.venues.beta.wire": beta,
        },
    )

    class AlphaHalf:
        """A fixture half of the alpha venue; the beta mapping must not be scanned."""

    AlphaHalf.__module__ = "vector_trading.connectors.venues.alpha.half"
    assert_single_source(AlphaHalf)  # type: ignore[arg-type]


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


def test_same_venue_live_half_copy_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A registered half of the same venue is still scanned and catches a copied ``sign``."""
    fake_live = tmp_path / "fake_live.py"
    fake_live.write_text(
        "def sign(secret: str, payload: str) -> str:\n    return 'copy'\n",
        encoding="utf-8",
    )
    real_source = contract._module_source

    def source(module_name: str) -> Path | None:
        if module_name == "vector_trading.connectors.venues.binance.fake_live":
            return fake_live
        return real_source(module_name)

    class FakeLive:
        """A fake live half of the binance id; its module lives under the core venue prefix."""

    FakeLive.__module__ = "vector_trading.connectors.venues.binance.fake_live"
    monkeypatch.setattr(contract, "_module_source", source)
    monkeypatch.setattr(
        contract.registry,
        "discover",
        lambda: {
            ("binance", Environment.SANDBOX): BinanceSandbox,
            ("binance", Environment.LIVE): FakeLive,
        },
    )
    with pytest.raises(AssertionError) as caught:
        assert_single_source(BinanceSandbox)
    message = str(caught.value)
    from vector_trading.connectors.venues.binance import wire as binance_wire

    assert str(fake_live.resolve()) in message, message
    assert str(Path(binance_wire.__file__).resolve()) in message, message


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
    """An installed live half inherits the base but may not copy the venue's ``sign``."""
    package = tmp_path / "external_half"
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "half.py").write_text(
        "from vector_trading.connectors.venues.binance.sandbox import BinanceSandbox\n"
        "\n"
        "\n"
        "class ExternalHalf(BinanceSandbox):\n"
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


def test_half_override_is_the_one_that_runs() -> None:
    """A half overriding ``submit`` passes the suite, and the override is what executed."""
    seen: list[str] = []

    class Observed(BinanceSandbox):
        async def submit(self, order: OrderRequest) -> OrderAck:
            seen.append(order.client_order_id)
            return await super().submit(order)

    mock = BinanceMock()
    config = ConnectorConfig(
        connector_id="binance-sandbox",
        account="main",
        environment=Environment.SANDBOX,
        fields=BinanceContractCase().credentials(),
        options={"fills_page_size": "2"},
    )
    http = httpx.AsyncClient(transport=httpx.MockTransport(mock.handler))
    connector = Observed(config, http=http, clock=mock.client_clock)
    try:
        BinanceContractCase().test_14_first_submit_echoes_the_id(connector)
    finally:
        asyncio.run(http.aclose())
    assert seen == ["echo-1"]


def test_halves_do_not_narrow_hosts() -> None:
    """C14: each half keeps the base's complete host and marker tables."""
    for half, base, connector_id in HALVES:
        assert half.hosts == base.hosts, connector_id
        assert half.sandbox_headers == base.sandbox_headers, connector_id
        assert set(half.hosts) == {Environment.SANDBOX, Environment.LIVE}, connector_id
        assert half.hosts[Environment.SANDBOX], connector_id
        assert half.hosts[Environment.LIVE], connector_id


def test_known_halves_is_data() -> None:
    """``KNOWN_LIVE`` is data: the install hint names the distribution and imports nothing."""
    venues = ("binance", "okx", "bybit", "dnse", "ssi")
    assert dict.fromkeys(venues, "vector-trading-connectors") == KNOWN_LIVE
    for venue in KNOWN_LIVE:
        assert install_for(venue, Environment.LIVE) == "vector-trading-connectors"
        assert install_for(venue, Environment.SANDBOX) is None
    assert "vector_trading_connectors" not in sys.modules


# ---------------------------------------------------------------------- one id, one environment


def test_every_core_venue_connector_serves_sandbox_only_and_says_so() -> None:
    """Section 12.5 rule 4: vth ships no class that serves ``LIVE`` for a real venue."""
    prefix = "vector_trading.connectors.venues."
    found = {
        key: cls for key, cls in registry.discover().items() if cls.__module__.startswith(prefix)
    }
    halves = {(f"{venue}-sandbox", Environment.SANDBOX): half for half, _, venue in HALVES}
    assert found == {**halves, ("binance-demo", Environment.SANDBOX): BinanceDemo}
    packages = Path(registry.__file__).parent / "venues"
    assert {path.parent.name for path in packages.glob("*/sandbox.py")} == set(HALVES_BY_ID)
    assert not list(packages.rglob("live.py"))
    for (connector_id, _), cls in found.items():
        assert cls.id == connector_id
        assert cls.id.endswith("-sandbox") or cls is BinanceDemo
        assert cls.capabilities.environments == (Environment.SANDBOX,)


def test_every_registered_class_keeps_the_id_rule() -> None:
    for (connector_id, environment), cls in registry.discover().items():
        if connector_id == "fake" or connector_id.startswith("fake-"):
            continue
        assert cls.capabilities.environments == (environment,), connector_id
        says_sandbox = connector_id.endswith("-sandbox") or connector_id == "binance-demo"
        assert says_sandbox == (environment is Environment.SANDBOX)


def test_each_half_is_registered_for_sandbox_only() -> None:
    for half, _, venue in HALVES:
        assert registry.resolve(f"{venue}-sandbox", Environment.SANDBOX) is half
        with pytest.raises(ConnectorEnvironmentUnavailable) as caught:
            registry.resolve(f"{venue}-sandbox", Environment.LIVE)
        assert caught.value.details["served"] == ["SANDBOX"]


def test_the_venue_id_names_the_live_connector_only() -> None:
    """The bare id is never an alias in the registry: only a stored account document is."""
    for _, _, venue in HALVES:
        for environment in Environment:
            with pytest.raises(ConnectorEnvironmentUnavailable) as caught:
                registry.resolve(venue, environment)
            assert caught.value.code == "CONNECTOR_ENVIRONMENT_UNAVAILABLE"
        assert registry.default_environment(venue) is Environment.LIVE


def test_a_live_config_never_opens_a_sandbox_half(tmp_path: Path) -> None:
    service = ConnectorService(tmp_path, store=MemoryStore())
    for half, _, venue in HALVES:
        config = ConnectorConfig(
            connector_id=f"{venue}-sandbox",
            account="main",
            environment=Environment.LIVE,
            fields=_credentials(venue),
        )
        with pytest.raises(ConnectorEnvironmentUnavailable) as caught:
            half(config)
        assert caught.value.code == "CONNECTOR_ENVIRONMENT_UNAVAILABLE"
        assert caught.value.details["served"] == ["SANDBOX"]
        assert f"For a live account use '{venue}'." in str(caught.value)
        with pytest.raises(ConnectorEnvironmentUnavailable):
            registry.get(f"{venue}-sandbox", config)
        with pytest.raises(ConnectorEnvironmentUnavailable):
            service.add_account(f"{venue}-sandbox:main", environment=Environment.LIVE)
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


@pytest.mark.parametrize("venue", sorted(HALVES_BY_ID))
def test_a_live_class_given_a_sandbox_config_names_the_sandbox_connector(venue: str) -> None:
    half, base = HALVES_BY_ID[venue]
    live_shape = type(
        f"{half.__name__}LiveShape",
        (half,),
        {
            "id": venue,
            "capabilities": replace(half.capabilities, environments=(Environment.LIVE,)),
            "base_urls": {Environment.LIVE: f"https://{base.hosts[Environment.LIVE][0]}"},
        },
    )
    error = _sandbox_refusal(live_shape)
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


def test_describe_all_lists_the_fakes_the_sandbox_halves_and_the_live_ids() -> None:
    rows = registry.describe_all()
    assert [row["id"] for row in rows] == sorted(
        ["fake", "fake-otp", "fake-shared", "binance-demo", *KNOWN_LIVE]
        + [f"{venue}-sandbox" for venue in HALVES_BY_ID]
    )
    by_id = {row["id"]: row for row in rows}
    for venue, (half, _) in HALVES_BY_ID.items():
        row = by_id[f"{venue}-sandbox"]
        assert (row["kind"], row["venue"], row["installed"], row["install"]) == (
            "sandbox",
            venue,
            True,
            None,
        )
        assert row["halves"] == [
            {
                "environment": "SANDBOX",
                "side": "core",
                "module": half.__module__,
                "version": half.version,
            }
        ]
        assert row["capabilities"]["environments"] == ["SANDBOX"]


# ---------------------------------------------------------------------- the host fence


def _sandbox(venue: str, **changes: Any) -> Any:
    half = HALVES_BY_ID[venue][0]
    config = ConnectorConfig(
        connector_id=half.id,
        account="main",
        environment=Environment.SANDBOX,
        fields=_credentials(venue),
    )
    client = httpx.AsyncClient(base_url=half.base_urls[Environment.SANDBOX])
    return half(replace(config, **changes), http=client)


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


def _foreign_urls(venue: str) -> list[str]:
    base = HALVES_BY_ID[venue][1]
    own = base.hosts[Environment.SANDBOX]
    foreign = [host for host in base.hosts[Environment.LIVE] if host not in own]
    return [f"https://{host}/x" for host in foreign] + [
        "https://example.com/x",
        f"https://{own[0]}.example.com/x",
        f"https://{own[0]}@example.com/x",
        f"http://{own[0]}/x",
    ]


@pytest.mark.parametrize("venue", sorted(HALVES_BY_ID))
def test_a_request_to_any_other_host_is_refused_before_a_socket_opens(
    venue: str, sockets: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Section 12.5 rule 2, on the real HTTP transport: nothing is resolved or connected."""
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy"):
        monkeypatch.delenv(name, raising=False)
    connector = _sandbox(venue)
    for url in _foreign_urls(venue):
        request = httpx.Request("GET", url, headers=dict(connector.request_headers()))
        with pytest.raises(ConnectorConfigError) as caught:
            connector.require_sandbox_host(request)
        assert caught.value.details["field"] == "base_url", url
        assert "Nothing was sent." in str(caught.value), url
    assert sockets == []


@pytest.mark.parametrize("venue", sorted(HALVES_BY_ID))
def test_a_changed_base_url_reaches_no_transport_and_no_socket(
    venue: str, sockets: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A base URL that changes after construction and connect is still refused, unsent."""
    sent: list[httpx.Request] = []

    async def record(client: httpx.AsyncClient, request: httpx.Request, **_: Any) -> Any:
        sent.append(request)
        raise AssertionError("a request reached the HTTP client")

    monkeypatch.setattr(httpx.AsyncClient, "send", record)
    connector = _sandbox(venue)

    async def go() -> None:
        await connector.connect()
        connector.resolve_base_url = lambda environment: "https://example.com"
        if venue == "dnse":
            connector._client.base_url = "https://example.com"
        try:
            await connector.instruments()
        finally:
            await connector.close()

    with pytest.raises(ConnectorConfigError) as caught:
        asyncio.run(go())
    assert caught.value.details["field"] == "base_url"
    assert sent == []
    assert sockets == []


@pytest.mark.parametrize("venue", sorted(HALVES_BY_ID))
def test_the_send_path_asks_the_host_fence_before_it_sends(
    venue: str, monkeypatch: pytest.MonkeyPatch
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
    connector = _sandbox(venue)
    connector.require_sandbox_host = refuse

    async def go() -> None:
        await connector.connect()
        try:
            await connector.instruments()
        finally:
            await connector.close()

    with pytest.raises(ConnectorConfigError, match="fence"):
        asyncio.run(go())
    assert [request.url.host for request in asked] == [
        HALVES_BY_ID[venue][1].hosts[Environment.SANDBOX][0]
    ]
    assert sent == []


def test_a_shared_host_needs_the_sandbox_marker_on_the_request() -> None:
    """OKX serves test and real money on one host; only the marker tells them apart (C13)."""
    connector = _sandbox("okx")
    host = OkxBase.hosts[Environment.SANDBOX][0]
    assert host in OkxBase.hosts[Environment.LIVE]
    url = f"https://{host}/api/v5/account/balance"
    connector.require_sandbox_host(
        httpx.Request("GET", url, headers=dict(connector.request_headers()))
    )
    with pytest.raises(ConnectorConfigError, match=r"Nothing was sent\."):
        connector.require_sandbox_host(httpx.Request("GET", url))


def _credentials(connector_id: str) -> dict[str, str]:
    """Inputs of the first auth step, carrying the contract's secret marker."""
    if connector_id == "okx":
        return {
            "api_key": f"key-{MARKER}",
            "api_secret": f"secret-{MARKER}",
            "passphrase": f"pass-{MARKER}",
        }
    return {"api_key": f"key-{MARKER}", "api_secret": f"secret-{MARKER}"}


# ---------------------------------------------------------------------- pinned mappings


def _okx_config(**options: str) -> ConnectorConfig:
    case = OkxContractCase()
    return ConnectorConfig(
        connector_id="okx-sandbox",
        account="main",
        environment=Environment.SANDBOX,
        fields=case.credentials(),
        options=options,
    )


def test_okx_50103_is_auth_failed() -> None:
    """A 401 body carrying 50103 maps to AuthFailed with its venue code, not the fallback."""
    case = OkxContractCase()
    mock = OkxMock()
    mock.refuse_auth("50103", status=401)
    http = httpx.AsyncClient(transport=httpx.MockTransport(mock.handler))
    connector = OkxSandbox(_okx_config(), http=http, clock=mock.client_clock)
    try:
        asyncio.run(connector.connect())
        with pytest.raises(AuthFailed) as caught:
            asyncio.run(connector.auth(case.credentials()))
    finally:
        asyncio.run(http.aclose())
    error = caught.value
    assert error.code == "CONNECTOR_AUTH_FAILED"
    assert error.details["venue_code"] == "50103"
    assert "api key or its signature" in str(error).lower()
    assert not connector.authenticated


def test_okx_unknown_code_falls_back() -> None:
    """The table is closed: a code it does not know is CONNECTOR_CONFIG naming that code."""
    error = okx_map_error(400, "99999", "ignored", None, OkxContext.READ)
    assert isinstance(error, ConnectorConfigError)
    assert error.code == "CONNECTOR_CONFIG"
    assert error.details["venue_code"] == "99999"
    assert "OKX refused the request" in str(error)


def test_okx_page_one_cursor_is_pinned() -> None:
    """Three fixture executions: page 1's cursor is the exact fixture position, and page 2 is next."""
    rows = okx_fixture("fills_page")["response"]["body"]["data"]
    mock = OkxMock()
    mock.use_fills(rows)
    case = OkxContractCase()
    http = httpx.AsyncClient(transport=httpx.MockTransport(mock.handler))
    connector = OkxSandbox(_okx_config(fills_page_size="2"), http=http, clock=mock.client_clock)
    try:
        asyncio.run(connector.connect())
        asyncio.run(connector.auth(case.credentials()))
        page1 = asyncio.run(connector.fills_since(None))
        assert [fill.fill_id for fill in page1.fills] == ["BTC-USDT:1001", "BTC-USDT:1002"]
        assert page1.cursor == "okx1:1767225602000:1002"
        page2 = asyncio.run(connector.fills_since(page1.cursor))
        assert [fill.fill_id for fill in page2.fills] == ["BTC-USDT:1003"]
        assert page2.cursor == "okx1:1767225603000:1003"
        page3 = asyncio.run(connector.fills_since(page2.cursor))
        assert page3.fills == ()
        assert page3.cursor == page2.cursor
    finally:
        asyncio.run(http.aclose())


def test_binance_clock_code_and_cursor_are_pinned() -> None:
    """-1021 is the documented clock error, and the cursor payload/MAC has one known value."""
    error = binance_map_error(
        400, -1021, "Timestamp outside recvWindow.", None, BinanceContext.READ
    )
    assert isinstance(error, ConnectorConfigError)
    assert error.code == "CONNECTOR_CONFIG"
    assert error.details["venue_code"] == "-1021"
    assert "clock" in str(error).lower()
    assert (
        binance_fills_cursor("secret", "main", {"BTCUSDT": 501})
        == "bn1:BTCUSDT=501:49d8cc9aff042b0597fb5f151fac833ad3425bb501ea7bc4816f123a7e889155"
    )


def test_dnse_otp_code_and_cursor_are_pinned() -> None:
    """OA-100 is the documented unregistered-OTP error, and the cursor format has one known value."""
    error = dnse_map_error(
        status=400,
        code="OA-100",
        venue_message="refused",
        context=DnseContext.TRADING_TOKEN,
        account="dnse:main",
        retry=1.0,
    )
    assert isinstance(error, AuthFailed)
    assert error.code == "CONNECTOR_AUTH_FAILED"
    assert error.details["venue_code"] == "OA-100"
    assert error.details["field"] == "otp_type"
    fill = Fill(
        fill_id="1001-100",
        client_order_id="order-1",
        symbol="ACB",
        side=Side.BUY,
        qty=Decimal("100"),
        price=Decimal("20000"),
        fee=Decimal("0"),
        fee_currency="VND",
        at=datetime(2026, 3, 24, 3, 0, 0, 1, tzinfo=UTC),
    )
    assert dnse_fills_cursor(fill) == "dnse1|2026-03-24T03:00:00.000001Z|1001-100"


# ---------------------------------------------------------------------- opt-in network


def _network_opt_in() -> None:
    if os.environ.get("VT_TEST_NETWORK") != "1":
        pytest.skip("Set VT_TEST_NETWORK=1 to run the real venue network smoke test.")


@pytest.mark.network
def test_binance_testnet_public_smoke() -> None:
    """Calls the public spot testnet; no credentials and excluded from ``make check``."""
    _network_opt_in()
    base = os.environ.get("BINANCE_TESTNET_URL", "https://testnet.binance.vision")

    async def go() -> tuple[int, int]:
        async with httpx.AsyncClient(timeout=15) as http:
            clock = (await http.get(f"{base}/api/v3/time")).json()
            info = (
                await http.get(f"{base}/api/v3/exchangeInfo", params={"symbol": "BTCUSDT"})
            ).json()
            return int(clock["serverTime"]), len(info["symbols"])

    server, symbols = asyncio.run(go())
    assert server > 0
    assert symbols == 1


@pytest.mark.network
def test_okx_demo_public_instruments_smoke() -> None:
    """Reads the public demo instrument list; no credentials, excluded from ``make check``."""
    _network_opt_in()
    config = ConnectorConfig(
        connector_id="okx-sandbox",
        account="smoke",
        environment=Environment.SANDBOX,
        fields={},
    )

    async def go() -> list[str]:
        connector = OkxSandbox(config)
        try:
            await connector.connect()
            return [instrument.symbol for instrument in await connector.instruments()]
        finally:
            await connector.close()

    symbols = asyncio.run(go())
    assert "BTC-USDT" in symbols
    assert len(symbols) > 10
