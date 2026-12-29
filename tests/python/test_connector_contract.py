"""The connector contract suite over both fake connectors, plus registry and model checks."""

from __future__ import annotations

import asyncio
import importlib
import json
import os
import re
import sys
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar

import pytest
from venue_double import ANSWER, CREDENTIALS, CodedVenue, Exchange, on_mock

from vector_trading.connectors import registry
from vector_trading.connectors.base import Connector, check_constraints, normalize_base_url
from vector_trading.connectors.contract import (
    ConnectorContract,
    ContractTransport,
    assert_single_source,
)
from vector_trading.connectors.errors import (
    ORDERS_REFUSED,
    AccountHalted,
    AuthRequired,
    ConnectorConfigError,
    ConnectorError,
    ConnectorNotFound,
    ConstraintViolation,
    UnknownOrderState,
)
from vector_trading.connectors.fake import (
    ECHO_SECRET_MARKER,
    SANDBOX_BASE_URL,
    FakeConnector,
    FakeNoIdEchoConnector,
    FakeOtpConnector,
    FakeSharedHostConnector,
)
from vector_trading.connectors.models import (
    ConnectorConfig,
    Environment,
    FieldKind,
    FieldSpec,
    OrderAck,
    OrderRequest,
    OrderType,
    Position,
    Side,
)
from vector_trading.connectors.service import ConnectorService

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

MARKER = ConnectorContract.secret_marker


class _FakeContract(ConnectorContract):
    connector_class: type[FakeConnector]
    connector_id: str
    environment: ClassVar[Environment] = Environment.SANDBOX
    echo_secret: bool = False

    def credentials(self) -> dict[str, str]:
        return {"api_key": f"key-{MARKER}", "api_secret": f"secret-{MARKER}"}

    def bad_credentials(self) -> dict[str, str]:
        return {"api_key": f"key-{MARKER}", "api_secret": "wrong"}

    @pytest.fixture
    def config(self) -> ConnectorConfig:
        return ConnectorConfig(
            connector_id=self.connector_id,
            account="main",
            environment=self.environment,
            fields=self.credentials(),
        )

    @pytest.fixture
    def connector(self, config: ConnectorConfig) -> Connector:
        return self.connector_class(config, root=None, echo_secret=self.echo_secret)

    @pytest.fixture
    def transport(self, connector: Connector) -> ContractTransport:
        transport: ContractTransport = connector.transport  # type: ignore[attr-defined]
        return transport


class TestFakeContract(_FakeContract):
    connector_class = FakeConnector
    connector_id = "fake"


class TestFakeOtpContract(_FakeContract):
    connector_class = FakeOtpConnector
    connector_id = "fake-otp"

    def answers(self) -> dict[str, dict[str, str]]:
        return {"otp": {"otp": "123456"}}


class TestFakeSharedHostContract(_FakeContract):
    connector_class = FakeSharedHostConnector
    connector_id = "fake-shared"


class TestFakeNoIdEchoContract(_FakeContract):
    connector_class = FakeNoIdEchoConnector
    connector_id = "fake-no-echo"


class FakeLiveOnly(FakeConnector):
    """A live-only venue (the SSI shape): ``(LIVE,)`` with no sandbox API."""

    id = "fake-live-only"
    capabilities = replace(FakeConnector.capabilities, environments=(Environment.LIVE,))


class TestFakeLiveOnlyContract(_FakeContract):
    connector_class = FakeLiveOnly
    connector_id = "fake-live-only"
    environment = Environment.LIVE


class FakeSandboxOnly(FakeConnector):
    """A sandbox-only venue (the core-half shape): ``(SANDBOX,)``."""

    id = "fake-sandbox-only"
    capabilities = replace(FakeConnector.capabilities, environments=(Environment.SANDBOX,))


class TestFakeSandboxOnlyContract(_FakeContract):
    connector_class = FakeSandboxOnly
    connector_id = "fake-sandbox-only"


class FakeReadOnly(FakeConnector):
    """A connector that takes no orders: it says so, and refuses them before any request."""

    id = "fake-read-only"
    capabilities = replace(FakeConnector.capabilities, supports_orders=False)

    async def submit(self, order: OrderRequest) -> Any:
        raise AccountHalted("this connector takes no orders", reason=ORDERS_REFUSED)

    async def cancel(self, client_order_id: str) -> None:
        raise AccountHalted("this connector takes no orders", reason=ORDERS_REFUSED)


class TestFakeReadOnlyContract(_FakeContract):
    """The whole suite on a connector without orders: the order behaviours are skipped."""

    connector_class = FakeReadOnly
    connector_id = "fake-read-only"


@pytest.mark.parametrize("supports", [True, False])
def test_behaviour_31_fails_a_connector_that_says_no_orders_and_takes_one(supports: bool) -> None:
    """``supports_orders`` false over methods that send must fail the suite."""
    capabilities = replace(FakeConnector.capabilities, supports_orders=supports)
    cls = type("Sends", (FakeConnector,), {"id": "fake-sends", "capabilities": capabilities})
    case = TestFakeReadOnlyContract()
    connector = cls(_config("fake-sends", fields=case.credentials()), root=None)
    if supports:
        case.test_31_a_connector_without_orders_refuses_them(connector, connector.transport)
        return
    with pytest.raises((AssertionError, pytest.fail.Exception)):
        case.test_31_a_connector_without_orders_refuses_them(connector, connector.transport)


class Checked(FakeConnector):
    """It takes no reduce-only order, and both checks say so; ``fault`` makes them say it wrong."""

    fault: ClassVar[str] = ""

    async def check_order(self, order: OrderRequest) -> None:
        if self.fault == "another code" and order.reduce_only:
            raise AccountHalted("no reduce_only here")
        if order.reduce_only and self.fault != "nothing":
            raise ConstraintViolation("no reduce_only here", field="reduce_only")
        if self.fault == "too much":
            raise ConstraintViolation("no order at all")
        if self.fault == "a write":
            self.transport.writes += 1
        check_constraints(await self.instrument(order.symbol), order)

    async def check_cancel(self, client_order_id: str) -> None:
        if self.fault == "any cancel":
            return
        if client_order_id not in [row.client_order_id for row in await self.open_orders()]:
            raise UnknownOrderState("no such open order", client_order_id=client_order_id)
        if self.fault == "no cancel":
            raise UnknownOrderState("not this one", client_order_id=client_order_id)

    async def submit(self, order: OrderRequest) -> OrderAck:
        if order.reduce_only and self.fault != "the check alone":
            raise ConstraintViolation("no reduce_only here", field="reduce_only")
        return await super().submit(order)


class TestCheckedContract(_FakeContract):
    connector_class = Checked
    connector_id = "fake"


FAULTS = {
    "": "",
    "nothing": "reduce_only: 'check_order' lets it through",
    "another code": "refuses it with CONNECTOR_HALTED, and 'submit' answers ORDER_CONSTRAINT",
    "the check alone": "'submit' answers an order after 1 writes",
    "too much": "'submit' answers an order after 1 writes",
    "a write": "'check_order' counted a venue write",
    "any cancel": "'check_cancel' answers yes, 'cancel' ORDER_UNKNOWN",
    "no cancel": "'check_cancel' answers ORDER_UNKNOWN, 'cancel' yes",
}


@pytest.mark.parametrize("fault", FAULTS)
def test_behaviour_33_fails_a_check_that_does_not_agree_with_the_send(fault: str) -> None:
    case = TestCheckedContract()
    config = ConnectorConfig("fake", "main", Environment.SANDBOX, fields=case.credentials())
    connector: Any = type("Faulty", (Checked,), {"fault": fault})(config, root=None)

    def run() -> None:
        case.test_33_a_check_refuses_what_the_send_refuses(connector, connector.transport)

    if not fault:
        return run()
    with pytest.raises(AssertionError, match=re.escape(FAULTS[fault])):
        run()


def test_behaviour_33_asks_for_both_checks_or_none() -> None:
    case = TestFakeContract()
    config = ConnectorConfig("fake", "main", Environment.SANDBOX, fields=case.credentials())
    for made in ("check_order", "check_cancel"):
        half: Any = type("Half", (FakeConnector,), {made: getattr(Checked, made)})
        connector = half(config, root=None)
        with pytest.raises(AssertionError, match="has no 'check_"):
            case.test_33_a_check_refuses_what_the_send_refuses(connector, connector.transport)
    plain = FakeConnector(config, root=None)
    with pytest.raises(pytest.skip.Exception):
        case.test_33_a_check_refuses_what_the_send_refuses(plain, plain.transport)


def test_a_live_only_half_that_leaks_a_marker_is_refused() -> None:
    """A LIVE request may not carry a declared sandbox marker (behaviour 22c)."""

    class Marked(FakeLiveOnly):
        id = "fake-live-marked"
        sandbox_headers: ClassVar[Mapping[str, str]] = {"x-live-leak": "1"}

    def leaky(self: Connector, extra: Mapping[str, str] | None = None) -> dict[str, str]:
        headers = Marked.request_headers(self, extra)
        headers.update(Marked.sandbox_headers)
        return headers

    leaking = type("LeakingLiveOnly", (Marked,), {"request_headers": leaky})
    config = ConnectorConfig(
        connector_id="fake-live-marked",
        account="main",
        environment=Environment.LIVE,
        fields={"api_key": f"key-{MARKER}", "api_secret": f"secret-{MARKER}"},
    )
    # The 22c probe must build the leaky variant and refuse it.
    ConnectorContract().test_22c_live_with_a_sandbox_marker_is_refused(Marked(config), config)
    with pytest.raises(ConnectorConfigError) as caught:
        leaking(config)
    assert caught.value.code == "CONNECTOR_CONFIG"
    assert "sandbox marker" in str(caught.value)


class _EchoSecretContract(_FakeContract):
    """The fake with its venue-echo mode on: every venue string carries the fixed marker."""

    connector_class = FakeConnector
    connector_id = "fake"
    echo_secret = True
    echo_marker = ECHO_SECRET_MARKER


class TestFakeEchoSecretContract(_EchoSecretContract):
    """Behaviour 26 passes for a connector that sanitizes every venue string."""


class _LeakyCodeConnector(FakeConnector):
    """The DNSE bug in miniature: the venue's raw ``code`` reaches ``details`` and the message."""

    id = "fake-leaky-code"

    def _venue_code(self, raw: str) -> str:
        return raw


def test_the_sanitization_probe_fails_for_a_connector_that_forwards_code() -> None:
    """Behaviour 26 must fail when only the message is scrubbed and the code is forwarded."""
    contract = _EchoSecretContract()
    connector = _LeakyCodeConnector(
        ConnectorConfig(
            connector_id="fake-leaky-code",
            account="main",
            environment=Environment.SANDBOX,
            fields=contract.credentials(),
        ),
        root=None,
        echo_secret=True,
    )
    with pytest.raises(AssertionError, match="venue_code"):
        contract.test_26_venue_strings_are_sanitized(connector, connector.transport)


class _GuessingConnector(FakeNoIdEchoConnector):
    """The SSI bug in miniature: it treats one attribute match as proof when two orders tie."""

    id = "fake-guessing"

    def _candidates(self, client_order_id: str) -> list[str]:
        return [client_order_id]


class _GuessingContract(_FakeContract):
    connector_class = _GuessingConnector
    connector_id = "fake-guessing"


def test_the_attribution_probe_fails_for_a_connector_that_guesses() -> None:
    """Behaviour 25 must fail for a connector that guesses instead of proving."""
    connector = _GuessingConnector(_config("fake-guessing"), root=None)
    with pytest.raises(AssertionError, match="must stay visible as UNKNOWN"):
        _GuessingContract().test_25_attribution_is_proven_or_unknown(connector, connector.transport)


@pytest.fixture
def forget_imports(tmp_path: Path) -> Iterator[None]:
    """Forget what a test imported from its own folder: the folder goes when the test passes, and
    a later import of the same name would look in it."""
    yield
    for name, module in list(sys.modules.items()):
        if str(getattr(module, "__file__", None) or "").startswith(f"{tmp_path}{os.sep}"):
            del sys.modules[name]


@pytest.mark.usefixtures("forget_imports")
def test_the_single_source_probe_fails_for_a_half_that_redefines_sign(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Behaviour 27 must fail when a half copies a sealed name instead of importing it."""
    package = tmp_path / "contract_half_fixture"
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
        "    def sign(self, **kwargs: str) -> str:\n"
        "        return 'half'\n",
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    importlib.invalidate_caches()
    importlib.import_module("contract_half_fixture.half")
    probe = type(
        "HalfProbe",
        (FakeConnector,),
        {"id": "fake-half-probe", "__module__": "contract_half_fixture.half"},
    )
    with pytest.raises(AssertionError, match="sign"):
        assert_single_source(probe)


def test_the_single_source_probe_reads_every_file_of_the_plugins_own_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A plugin with its own wire code has no core folder to read: its own one is read, also the
    file that nothing imports."""
    package = tmp_path / "contract_plugin_fixture"
    (package / "extra").mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "extra" / "__init__.py").write_text("", encoding="utf-8")
    sign = "def sign(**kwargs: str) -> str:\n    return 'wire'\n"
    (package / "wire.py").write_text(sign, encoding="utf-8")
    (package / "client.py").write_text("from .wire import sign\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    importlib.invalidate_caches()
    importlib.import_module("contract_plugin_fixture.client")
    values = {"id": "fake-plugin-probe", "__module__": "contract_plugin_fixture.client"}
    probe = type("PluginProbe", (FakeConnector,), values)
    assert_single_source(probe)
    (package / "extra" / "old_wire.py").write_text(sign, encoding="utf-8")
    with pytest.raises(AssertionError, match="sign"):
        assert_single_source(probe)


@pytest.fixture(autouse=True)
def _clean_registry(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.delenv("VT_CONNECTORS", raising=False)
    monkeypatch.delenv("VT_HOME", raising=False)
    monkeypatch.setattr(registry, "_entry_points", lambda: [])
    yield
    registry.clear()


def _config(connector_id: str = "fake", **extra: Any) -> ConnectorConfig:
    return ConnectorConfig(
        connector_id=connector_id, account="main", environment=Environment.SANDBOX, **extra
    )


class _Entry:
    """A stand-in entry point."""

    def __init__(self, name: str, loaded: Any = None, error: Exception | None = None) -> None:
        self.name = name
        self.value = f"{name}_pkg:thing"
        self.dist = None
        self._loaded = loaded
        self._error = error

    def load(self) -> Any:
        if self._error is not None:
            raise self._error
        return self._loaded


class TestRegistry:
    """Behaviour 24 and the registry rules of Spec 33 section 8."""

    def test_describe_all_lists_the_fakes_and_the_live_ids(self) -> None:
        documents = registry.describe_all()
        assert [item["id"] for item in documents] == [
            "binance",
            "bybit",
            "dnse",
            "fake",
            "fake-otp",
            "fake-shared",
            "okx",
            "ssi",
        ]
        for document in documents:
            assert bool(document["fields"]) is document["installed"]
            assert bool(document["auth_steps"]) is document["installed"]
            json.dumps(document, allow_nan=False)

    def test_discover_is_idempotent(self) -> None:
        assert registry.discover() == registry.discover()

    def test_broken_entry_point_names_the_package(self, monkeypatch: pytest.MonkeyPatch) -> None:
        entry = _Entry("brokenvenue", error=ImportError("no module"))
        monkeypatch.setattr(registry, "_entry_points", lambda: [entry])
        assert ("fake", Environment.SANDBOX) in registry.discover()
        (lost,) = registry.broken()
        assert (lost.package, lost.entry) == ("brokenvenue_pkg", "brokenvenue")
        assert lost.error == "ImportError: no module"

    def test_entry_point_may_be_a_class_a_factory_or_a_collection(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class One(FakeConnector):
            id = "fake-one"

        class Two(FakeConnector):
            id = "fake-two"

        class Three(FakeConnector):
            id = "fake-three"

        entries = [
            _Entry("a", loaded=One),
            _Entry("b", loaded=lambda: [Two, Three]),
        ]
        monkeypatch.setattr(registry, "_entry_points", lambda: entries)
        assert {"fake-one", "fake-two", "fake-three"} <= {key[0] for key in registry.discover()}
        assert registry.register_all(lambda: Two) == [Two]

    def test_entry_point_returning_junk_is_listed_with_its_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(registry, "_entry_points", lambda: [_Entry("junk", loaded=42)])
        row = next(item for item in registry.describe_all() if "error" in item)
        assert (row["id"], row["installed"]) == ("junk_pkg:junk", False)
        assert "ConnectorConfigError" in row["error"]

    def test_vt_connectors_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("VT_CONNECTORS", "vector_trading.connectors.fake:FakeNoIdEchoConnector")
        assert "fake-no-echo" in {key[0] for key in registry.discover()}
        monkeypatch.setenv("VT_CONNECTORS", "no_such_module_xyz:Thing")
        with pytest.raises(ConnectorConfigError):
            registry.discover()

    def test_get_unknown_lists_known_ids(self) -> None:
        with pytest.raises(ConnectorNotFound) as caught:
            registry.get("nope")
        assert caught.value.details["known"] == [
            "fake",
            "fake-otp",
            "fake-shared",
        ]
        assert registry.get("fake", _config()).id == "fake"

    def test_ids_are_lowercase(self) -> None:
        class Bad(FakeConnector):
            id = "Bad_ID"

        with pytest.raises(ConnectorConfigError):
            registry.register(Bad)

    def test_duplicate_id_is_refused(self) -> None:
        class Shadow(FakeConnector):
            id = "fake"

        registry.discover()
        with pytest.raises(ConnectorConfigError):
            registry.register(Shadow)


class TestBase:
    def test_state_flags_are_read_only_and_marks_are_protected(self) -> None:
        connector = FakeConnector(_config())
        with pytest.raises(AttributeError):
            connector.connected = True  # type: ignore[misc]
        with pytest.raises(AttributeError):
            connector.authenticated = True  # type: ignore[misc]
        assert not hasattr(connector, "mark_connected")
        assert not hasattr(connector, "mark_authenticated")

    def test_sandbox_default_url_cannot_be_a_production_host(self) -> None:
        class Sloppy(FakeConnector):
            id = "fake-sloppy"
            base_urls: ClassVar[Mapping[Environment, str]] = {
                Environment.SANDBOX: "https://production.fake.invalid"
            }

            def resolve_base_url(self, environment: Environment) -> str | None:
                return self.base_urls[environment]

        with pytest.raises(ConnectorConfigError) as caught:
            Sloppy(_config("fake-sloppy"))
        assert caught.value.details["field"] == "base_url"

    def test_live_account_may_use_the_production_host(self) -> None:
        config = replace(_config(), environment=Environment.LIVE)
        connector = FakeConnector(config)
        assert connector.resolve_base_url(Environment.LIVE) == "https://production.fake.invalid"

    def test_base_url_trailing_slashes_are_normalized(self) -> None:
        """C9: the value a connector receives has no trailing slash, whatever the config says."""
        assert normalize_base_url(None) is None
        assert normalize_base_url("https://host/") == "https://host"
        assert normalize_base_url("https://host///") == "https://host"
        assert normalize_base_url("https://host/api/v2//") == "https://host/api/v2"
        assert normalize_base_url("HTTPS://Host/") == "HTTPS://Host"
        assert normalize_base_url("https://") == "https://"

        dirty = FakeConnector(_config(base_url="https://sandbox.fake.invalid///"))
        assert dirty.resolve_base_url(Environment.SANDBOX) == SANDBOX_BASE_URL

        prefixed = FakeConnector(_config(base_url="https://sandbox.fake.invalid/api/v2/"))
        assert prefixed.resolve_base_url(Environment.SANDBOX) == (
            "https://sandbox.fake.invalid/api/v2"
        )

        class SlashedDefault(FakeConnector):
            id = "fake-slashed"
            base_urls: ClassVar[Mapping[Environment, str]] = {
                Environment.SANDBOX: f"{SANDBOX_BASE_URL}//"
            }

        assert SlashedDefault(_config("fake-slashed")).resolve_base_url(Environment.SANDBOX) == (
            SANDBOX_BASE_URL
        )

    def test_fake_does_not_enforce_the_live_guard(self) -> None:
        import asyncio

        async def run() -> OrderAck:
            connector = FakeConnector(replace(_config(), environment=Environment.LIVE))
            await connector.connect()
            await connector.auth({"api_key": "k", "api_secret": "s"})
            return await connector.submit(
                OrderRequest("live-1", "BTCUSDT", Side.BUY, OrderType.MARKET, Decimal("0.5"))
            )

        assert asyncio.run(run()).duplicate is False

    def test_fail_next_hook(self) -> None:
        import asyncio

        async def run() -> None:
            connector = FakeConnector(_config())
            await connector.connect()
            connector.fail_next(AuthRequired())
            with pytest.raises(AuthRequired):
                await connector.instruments()
            await connector.instruments()

        asyncio.run(run())


class TestModels:
    def test_float_money_is_rejected(self) -> None:
        with pytest.raises(TypeError):
            OrderRequest("c1", "BTCUSDT", Side.BUY, OrderType.MARKET, 0.5)  # type: ignore[arg-type]

    def test_money_is_a_string_and_datetime_ends_in_z(self) -> None:
        ack = OrderAck("c1", "v1", "NEW", datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC))  # type: ignore[arg-type]
        document = ack.to_dict()
        assert document["submitted_at"] == "2026-01-02T03:04:05Z"
        assert document["duplicate"] is False
        request = OrderRequest(
            "c1", "BTCUSDT", Side.BUY, OrderType.LIMIT, Decimal("0.10"), Decimal("1.50")
        )
        assert request.to_dict()["qty"] == "0.10"
        assert request.to_dict()["limit_price"] == "1.50"

    def test_a_null_position_mark_is_json_null_not_zero(self) -> None:
        position = Position("BTCUSDT", Decimal("1"), Decimal("1"), None, None)
        document = position.to_dict()
        assert document["market_price"] is None
        assert document["market_value"] is None
        assert json.loads(json.dumps(document))["market_value"] is None
        with pytest.raises(TypeError):
            Position("BTCUSDT", Decimal("1"), Decimal("1"), 1.5, None)  # type: ignore[arg-type]

    def test_select_field_needs_options(self) -> None:
        with pytest.raises(ValueError, match="options"):
            FieldSpec(name="method", label="Method", kind=FieldKind.SELECT)
        spec = FieldSpec(
            name="method", label="Method", kind=FieldKind.SELECT, options=("pin", "sms")
        )
        assert spec.to_dict()["options"] == ["pin", "sms"]

    def test_naive_datetime_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="UTC"):
            OrderAck("c1", None, "NEW", datetime(2026, 1, 1))  # type: ignore[arg-type]  # noqa: DTZ001

    def test_constraint_violation_problems_are_json_native(self) -> None:
        error = ConstraintViolation("bad", problems=[{"field": "qty", "message": "too small"}])
        assert error.problems == [{"field": "qty", "message": "too small"}]
        assert error.details == {"problems": [{"field": "qty", "message": "too small"}]}
        assert json.loads(json.dumps(error.to_dict()))["details"]["problems"][0]["field"] == "qty"

    def test_error_exit_codes(self) -> None:
        from vector_trading.connectors import errors

        assert errors.RateLimited().exit_code == 5
        assert errors.VenueUnavailable("x").exit_code == 5
        assert errors.UnknownOrderState("x").exit_code == 5
        assert errors.OrderRejected("x").exit_code == 1


# --------------------------------------------------- a sandbox without market data (Spec 33, 5.8)

NO_DATA = "the sandbox has no market data"
BUY = {
    "client_order_id": "c1",
    "symbol": "HPG",
    "side": "BUY",
    "type": "LIMIT",
    "qty": "100",
    "limit_price": "24500",
}


class _Gap:
    reason = NO_DATA
    band_known = False


class _Desk:
    """A signed-in account of a venue whose sandbox serves no price band and no touch."""

    def __init__(self, home: Path) -> None:
        self.exchange = Exchange(coded=True)

        async def market_gap(connector: Connector, symbol: str) -> _Gap:
            return _Gap()

        orders = (OrderType.LIMIT, OrderType.MARKET)
        shape = replace(CodedVenue.capabilities, order_types=orders)
        venue = on_mock(
            "dnse-sandbox", self.exchange.handler, market_gap=market_gap, capabilities=shape
        )
        self.svc = ConnectorService(
            home,
            clock=self.exchange.clock,
            connectors={venue.id: venue},
            order_proof=lambda connector_id, cls: None,
        )
        self.key = "dnse-sandbox:main"
        self.svc.add_account(self.key, fields=CREDENTIALS)
        self.svc.enable_live(self.key, max_order_value="10000000", caps_currency="VND")

    def submit(self, order: dict[str, Any], *, dry_run: bool = True) -> dict[str, Any]:
        async def main() -> dict[str, Any]:
            async with self.svc:
                if not (await self.svc.auth(self.key))["authenticated"]:
                    assert (await self.svc.auth(self.key, ANSWER))["authenticated"]
                return await self.svc.submit(self.key, order, dry_run=dry_run)

        return asyncio.run(main())

    def touches(self) -> list[str]:
        return [seen.path for seen in self.exchange.requests if seen.path.startswith("/quote")]


def _checks(result: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {row["name"]: row for row in result["risk"]["checks"]}


@pytest.mark.parametrize("side", ["BUY", "SELL"])
def test_a_limit_order_goes_on_without_market_data(tmp_path: Path, side: str) -> None:
    desk = _Desk(tmp_path)
    order = {**BUY, "side": side}
    band = {"name": "price_band", "ok": True, "detail": f"price band not checked: {NO_DATA}"}
    dry = desk.submit(order)
    assert dry["would_submit"] is True, dry
    assert _checks(dry)["price_band"] == band
    assert (dry["risk"]["order_value"], dry["risk"]["price_source"]) == ("2450000", "limit")
    sent = desk.submit(order, dry_run=False)
    assert sent["ack"]["venue_order_id"] == "1001"
    assert _checks(sent)["price_band"] == band
    assert desk.touches() == []


def test_the_cap_uses_the_orders_own_price_without_market_data(tmp_path: Path) -> None:
    desk = _Desk(tmp_path)
    with pytest.raises(ConnectorError) as caught:
        desk.submit({**BUY, "qty": "500"}, dry_run=False)
    assert caught.value.details["guard"] == "order_value"
    assert "worth 12250000" in str(caught.value)
    assert desk.exchange.writes == []


def test_a_market_order_without_market_data_is_refused_with_the_reason(tmp_path: Path) -> None:
    desk = _Desk(tmp_path)
    order = {**BUY, "type": "MARKET", "limit_price": None, "reference_price": "24500"}
    with pytest.raises(ConnectorError) as caught:
        desk.submit(order, dry_run=False)
    assert caught.value.details["reason"] == "no_market_data"
    assert NO_DATA in str(caught.value)
    dry = desk.submit(order)
    assert dry["would_submit"] is False
    assert _checks(dry)["valuation"]["detail"] == f"no trusted price: {NO_DATA}"
    assert desk.exchange.writes == []


def test_a_class_that_overrides_submit_is_the_one_that_runs() -> None:
    """Spec 34 section 6: the flow may be overridden, and the suite then runs the override."""
    seen: list[str] = []

    class Observed(FakeConnector):
        async def submit(self, order: OrderRequest) -> OrderAck:
            seen.append(order.client_order_id)
            return await super().submit(order)

    case = TestFakeContract()
    config = ConnectorConfig("fake", "main", Environment.SANDBOX, fields=case.credentials())
    case.test_14_first_submit_echoes_the_id(Observed(config, root=None))
    assert seen == ["echo-1"]
    assert_single_source(Observed)
