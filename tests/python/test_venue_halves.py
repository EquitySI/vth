"""The core sandbox halves: the shared mapping, the host tables and the contract suite.

Spec 34 sections 3, 6, 10 and 11. Each sandbox half runs the whole ``ConnectorContract``; the
tests below add the split's own rules: one definition of every sealed name, no narrowing of the
host data, the install hint as pure data, and a half whose flow override is the code that runs.
"""

from __future__ import annotations

import asyncio
import importlib
import os
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

from vector_trading.connectors import contract, registry
from vector_trading.connectors.contract import assert_single_source
from vector_trading.connectors.errors import ConnectorEnvironmentUnavailable
from vector_trading.connectors.models import ConnectorConfig, Environment, OrderAck, OrderRequest
from vector_trading.connectors.venues import install_for
from vector_trading.connectors.venues.binance.base import BinanceBase
from vector_trading.connectors.venues.binance.sandbox import BinanceSandbox
from vector_trading.connectors.venues.binance.testing import BinanceMock
from vector_trading.connectors.venues.binance.testing import ContractCase as BinanceContractCase
from vector_trading.connectors.venues.binance.wire import sign as binance_sign
from vector_trading.connectors.venues.dnse.base import DnseBase
from vector_trading.connectors.venues.dnse.sandbox import DnseSandbox
from vector_trading.connectors.venues.dnse.testing import ContractCase as DnseContractCase
from vector_trading.connectors.venues.dnse.wire import sign as dnse_sign
from vector_trading.connectors.venues.okx.base import OkxBase
from vector_trading.connectors.venues.okx.sandbox import OkxSandbox
from vector_trading.connectors.venues.okx.testing import ContractCase as OkxContractCase
from vector_trading.connectors.venues.okx.wire import sign as okx_sign

HALVES: tuple[tuple[type[Any], type[Any], str], ...] = (
    (BinanceSandbox, BinanceBase, "binance"),
    (OkxSandbox, OkxBase, "okx"),
    (DnseSandbox, DnseBase, "dnse"),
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


def test_half_overriding_a_sealed_name_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Behaviour 27 is hard: a half that redefines ``sign`` fails, not merely warns."""
    package = tmp_path / "halves_fixture"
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
    module = importlib.import_module("halves_fixture.half")
    with pytest.raises(AssertionError, match="halves_fixture"):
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
        connector_id="binance",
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
    """The install hint names the distribution without importing it (section 5)."""
    assert install_for("binance", Environment.LIVE) == "vector-trading-connectors"
    assert install_for("okx", Environment.LIVE) == "vector-trading-connectors"
    assert install_for("dnse", Environment.LIVE) == "vector-trading-connectors"
    assert "vector_trading_connectors" not in sys.modules


def test_each_half_is_registered_for_sandbox_only() -> None:
    for half, _, connector_id in HALVES:
        assert registry.resolve(connector_id, Environment.SANDBOX) is half
        with pytest.raises(ConnectorEnvironmentUnavailable) as caught:
            registry.resolve(connector_id, Environment.LIVE)
        assert caught.value.details["served"] == ["SANDBOX"]


def test_a_live_config_never_opens_a_sandbox_half() -> None:
    for half, _, connector_id in HALVES:
        with pytest.raises(ConnectorEnvironmentUnavailable) as caught:
            half(
                ConnectorConfig(
                    connector_id=connector_id,
                    account="main",
                    environment=Environment.LIVE,
                    fields=_credentials(connector_id),
                )
            )
        assert caught.value.code == "CONNECTOR_ENVIRONMENT_UNAVAILABLE"
        assert caught.value.details["served"] == ["SANDBOX"]


def test_describe_all_lists_the_three_fakes_and_three_core_halves() -> None:
    rows = registry.describe_all()
    assert [row["id"] for row in rows] == sorted(
        ["fake", "fake-otp", "fake-shared", "binance", "okx", "dnse"]
    )
    by_id = {row["id"]: row for row in rows}
    for connector_id in ("binance", "okx", "dnse"):
        assert by_id[connector_id]["halves"] == [
            {
                "environment": "SANDBOX",
                "side": "core",
                "module": HALVES_BY_ID[connector_id][0].__module__,
                "version": HALVES_BY_ID[connector_id][0].version,
            }
        ]
        assert by_id[connector_id]["capabilities"]["environments"] == ["SANDBOX"]


def _credentials(connector_id: str) -> dict[str, str]:
    """Inputs of the first auth step, carrying the contract's secret marker."""
    if connector_id == "okx":
        return {
            "api_key": f"key-{MARKER}",
            "api_secret": f"secret-{MARKER}",
            "passphrase": f"pass-{MARKER}",
        }
    return {"api_key": f"key-{MARKER}", "api_secret": f"secret-{MARKER}"}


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
        connector_id="okx",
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
