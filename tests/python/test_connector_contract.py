"""The connector contract suite over both fake connectors, plus registry and model checks."""

from __future__ import annotations

import importlib
import json
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar

import pytest

from vector_trading.connectors import registry
from vector_trading.connectors.base import Connector, normalize_base_url
from vector_trading.connectors.contract import (
    ConnectorContract,
    ContractTransport,
    assert_single_source,
)
from vector_trading.connectors.errors import (
    AuthRequired,
    ConnectorConfigError,
    ConnectorNotFound,
    ConstraintViolation,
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


def test_the_single_source_probe_fails_for_a_half_that_redefines_sign(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Behaviour 27 must fail when a half copies a sealed name instead of importing it."""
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
        "    def sign(self, **kwargs: str) -> str:\n"
        "        return 'half'\n",
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    importlib.invalidate_caches()
    importlib.import_module("halves_fixture.half")
    probe = type(
        "HalfProbe",
        (FakeConnector,),
        {"id": "half-probe", "__module__": "halves_fixture.half"},
    )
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

    def test_describe_all_lists_the_fakes_and_core_halves(self) -> None:
        documents = registry.describe_all()
        assert [item["id"] for item in documents] == [
            "binance",
            "dnse",
            "fake",
            "fake-otp",
            "fake-shared",
            "okx",
        ]
        for document in documents:
            assert document["fields"]
            assert document["auth_steps"]
            json.dumps(document, allow_nan=False)

    def test_discover_is_idempotent(self) -> None:
        assert registry.discover() == registry.discover()

    def test_broken_entry_point_names_the_package(self, monkeypatch: pytest.MonkeyPatch) -> None:
        entry = _Entry("brokenvenue", error=ImportError("no module"))
        monkeypatch.setattr(registry, "_entry_points", lambda: [entry])
        with pytest.raises(ConnectorConfigError) as caught:
            registry.discover()
        assert "brokenvenue_pkg" in str(caught.value)
        assert caught.value.code == "CONNECTOR_CONFIG"

    def test_entry_point_may_be_a_class_a_factory_or_a_collection(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class One(FakeConnector):
            id = "one"

        class Two(FakeConnector):
            id = "two"

        class Three(FakeConnector):
            id = "three"

        entries = [
            _Entry("a", loaded=One),
            _Entry("b", loaded=lambda: [Two, Three]),
        ]
        monkeypatch.setattr(registry, "_entry_points", lambda: entries)
        assert {"one", "two", "three"} <= {key[0] for key in registry.discover()}
        assert registry.register_all(lambda: Two) == [Two]

    def test_entry_point_returning_junk_is_a_config_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(registry, "_entry_points", lambda: [_Entry("junk", loaded=42)])
        with pytest.raises(ConnectorConfigError):
            registry.discover()

    def test_vt_connectors_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("VT_CONNECTORS", "vector_trading.connectors.fake:FakeConnector")
        assert "fake" in {key[0] for key in registry.discover()}
        monkeypatch.setenv("VT_CONNECTORS", "no_such_module_xyz:Thing")
        with pytest.raises(ConnectorConfigError):
            registry.discover()

    def test_get_unknown_lists_known_ids(self) -> None:
        with pytest.raises(ConnectorNotFound) as caught:
            registry.get("nope")
        assert caught.value.details["known"] == [
            "binance",
            "dnse",
            "fake",
            "fake-otp",
            "fake-shared",
            "okx",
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
            id = "sloppy"
            base_urls: ClassVar[Mapping[Environment, str]] = {
                Environment.SANDBOX: "https://production.fake.invalid"
            }

            def resolve_base_url(self, environment: Environment) -> str | None:
                return self.base_urls[environment]

        with pytest.raises(ConnectorConfigError) as caught:
            Sloppy(_config("sloppy"))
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
