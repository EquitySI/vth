"""The connector contract suite over both fake connectors, plus registry and model checks."""

from __future__ import annotations

import asyncio
import importlib
import json
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar
from urllib.parse import parse_qsl

import httpx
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
from vector_trading.connectors.venues.binance.sandbox import BinanceSandbox
from vector_trading.connectors.venues.binance.testing import (
    BinanceMock,
)
from vector_trading.connectors.venues.binance.testing import (
    ContractCase as BinanceCase,
)
from vector_trading.connectors.venues.bybit.sandbox import BybitSandbox
from vector_trading.connectors.venues.bybit.testing import BybitMock
from vector_trading.connectors.venues.bybit.testing import ContractCase as BybitCase
from vector_trading.connectors.venues.dnse import wire as dnse_wire
from vector_trading.connectors.venues.dnse.sandbox import DnseSandbox
from vector_trading.connectors.venues.dnse.testing import (
    ContractCase as DnseCase,
)
from vector_trading.connectors.venues.dnse.testing import (
    DnseMock,
    MockClock,
)
from vector_trading.connectors.venues.dnse.wire import SANDBOX_HOST as DNSE_SANDBOX_HOST
from vector_trading.connectors.venues.okx.sandbox import OkxSandbox
from vector_trading.connectors.venues.okx.testing import ContractCase as OkxCase
from vector_trading.connectors.venues.okx.testing import OkxMock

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


class _DnseDesk:
    """A signed-in ``dnse-sandbox`` with one order, over ``DnseMock``; ``refusal`` answers a DELETE."""

    def __init__(self, refusal: httpx.Response | None = None) -> None:
        self.mock = DnseMock()
        self.refusal = refusal
        self.deletes = 0

    def send(self, request: httpx.Request) -> httpx.Response:
        if request.method == "DELETE":
            self.deletes += 1
            if self.refusal is not None:
                return self.refusal
        return self.mock.handler(request)

    def cancel(self, *, filled_first: bool) -> UnknownOrderState:
        case = DnseCase()
        config = ConnectorConfig(
            connector_id="dnse-sandbox",
            account="main",
            environment=Environment.SANDBOX,
            fields=case.credentials(),
        )

        async def run() -> UnknownOrderState:
            async with httpx.AsyncClient(
                base_url="https://sb-openapi.dnse.com.vn", transport=httpx.MockTransport(self.send)
            ) as http:
                connector = DnseSandbox(config, http=http, clock=self.mock.clock)
                await case._login(connector)
                order = case.sample_order(await case._first(connector), "c1")
                ack = await connector.submit(order)
                if filled_first:
                    assert ack.venue_order_id is not None
                    self.mock.fill(ack.venue_order_id)
                with pytest.raises(UnknownOrderState) as caught:
                    await connector.cancel("c1")
                return caught.value

        return asyncio.run(run())


def test_a_dnse_cancel_after_the_fill_says_the_order_is_filled() -> None:
    """The sandbox fills an order by itself, so the read before the cancel can find it filled."""
    desk = _DnseDesk()
    error = desk.cancel(filled_first=True)
    assert "is FILLED at DNSE, not cancelable" in str(error)
    assert desk.deletes == 0


def test_a_dnse_cancel_that_loses_to_the_fill_keeps_dnse_s_own_answer() -> None:
    body = {"status": "error", "code": "OA-TEST", "message": "the order is already filled"}
    desk = _DnseDesk(httpx.Response(400, json=body))
    error = desk.cancel(filled_first=False)
    assert "DNSE refused the cancel" in str(error) and "OA-TEST" in str(error)
    assert error.details["venue_message"] == "the order is already filled"
    assert desk.deletes == 1


def test_a_dnse_cancel_refusal_that_echoes_a_secret_drops_it() -> None:
    secret = DnseCase().credentials()["api_secret"]
    body = {"status": "error", "code": secret, "message": f"bad {secret}"}
    error = _DnseDesk(httpx.Response(400, json=body)).cancel(filled_first=False)
    assert secret not in f"{error} {error.details}"
    assert "venue_message" not in error.details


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
        {"id": "fake-half-probe", "__module__": "halves_fixture.half"},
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
            "binance-demo",
            "binance-sandbox",
            "bybit",
            "bybit-sandbox",
            "dnse",
            "dnse-sandbox",
            "fake",
            "fake-otp",
            "fake-shared",
            "okx",
            "okx-sandbox",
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
        with pytest.raises(ConnectorConfigError) as caught:
            registry.discover()
        assert "brokenvenue_pkg" in str(caught.value)
        assert caught.value.code == "CONNECTOR_CONFIG"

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
            "binance-demo",
            "binance-sandbox",
            "bybit-sandbox",
            "dnse-sandbox",
            "fake",
            "fake-otp",
            "fake-shared",
            "okx-sandbox",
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


# ---------------------------------------------------------------------- Spec 35 C22: the core venues' touch


class _Venue:
    """One core half, its mock, the HTTP client the mock answers, and its contract case."""

    def __init__(
        self,
        case: ConnectorContract,
        connector: Connector,
        transport: ContractTransport,
        http: httpx.AsyncClient,
    ) -> None:
        self.case = case
        self.connector = connector
        self.transport = transport
        self.http = http

    def close(self) -> None:
        asyncio.run(self.http.aclose())


Handler = Callable[[httpx.Request], httpx.Response]
Wrap = Callable[[Handler], Handler]


def _as_is(handler: Handler) -> Handler:
    return handler


def _binance_venue(wrap: Wrap = _as_is) -> _Venue:
    case = BinanceCase()
    mock = BinanceMock()
    http = httpx.AsyncClient(transport=httpx.MockTransport(wrap(mock.handler)))
    config = ConnectorConfig(
        connector_id="binance-sandbox",
        account="main",
        environment=Environment.SANDBOX,
        fields=case.credentials(),
    )
    connector = BinanceSandbox(config, http=http, clock=mock.client_clock)
    asyncio.run(connector.connect())
    return _Venue(case, connector, mock, http)


def _okx_venue(wrap: Wrap = _as_is) -> _Venue:
    case = OkxCase()
    mock = OkxMock()
    http = httpx.AsyncClient(transport=httpx.MockTransport(wrap(mock.handler)))
    config = ConnectorConfig(
        connector_id="okx-sandbox",
        account="main",
        environment=Environment.SANDBOX,
        fields=case.credentials(),
    )
    connector = OkxSandbox(config, http=http, clock=mock.client_clock)
    asyncio.run(connector.connect())
    return _Venue(case, connector, mock, http)


def _dnse_venue(wrap: Wrap = _as_is) -> _Venue:
    case = DnseCase()
    clock = MockClock()
    mock = DnseMock(clock)
    http = httpx.AsyncClient(
        base_url=f"https://{DNSE_SANDBOX_HOST}", transport=httpx.MockTransport(wrap(mock.handler))
    )
    config = ConnectorConfig(
        connector_id="dnse-sandbox",
        account="main",
        environment=Environment.SANDBOX,
        fields=case.credentials(),
    )
    connector = DnseSandbox(config, http=http, clock=clock)
    asyncio.run(connector.connect())
    return _Venue(case, connector, mock, http)


def _bybit_venue(wrap: Wrap = _as_is) -> _Venue:
    case = BybitCase()
    mock = BybitMock()
    http = httpx.AsyncClient(transport=httpx.MockTransport(wrap(mock.handler)))
    config = ConnectorConfig(
        connector_id="bybit-sandbox",
        account="main",
        environment=Environment.SANDBOX,
        fields=case.credentials(),
    )
    connector = BybitSandbox(config, http=http, clock=mock.client_clock)
    asyncio.run(connector.connect())
    return _Venue(case, connector, mock, http)


@pytest.mark.parametrize(
    "build",
    [_binance_venue, _okx_venue, _dnse_venue, _bybit_venue],
    ids=["binance", "okx", "dnse", "bybit"],
)
def test_behaviour_29_runs_for_every_core_venue(build: Any) -> None:
    """C22: every core venue declares a touch and behaviour 29 proves it, or declares none."""
    venue = build()
    try:
        assert type(venue.connector).capabilities.supports_quote is True
        venue.case.test_29_quote_matches_the_flag(venue.connector, venue.transport)
    finally:
        venue.close()


@pytest.mark.parametrize(
    "build",
    [_binance_venue, _okx_venue, _dnse_venue, _bybit_venue],
    ids=["binance", "okx", "dnse", "bybit"],
)
def test_behaviour_30_runs_for_every_core_venue(build: Any) -> None:
    """Spec 33 D8: every core venue's ``instrument`` agrees with its list and refuses unknowns."""
    venue = build()
    try:
        venue.case.test_30_instrument_agrees_with_instruments(venue.connector, venue.transport)
    finally:
        venue.close()


@pytest.mark.parametrize(
    ("build", "expected"),
    [
        (_binance_venue, []),
        (_okx_venue, []),
        (_dnse_venue, [("GET", "/market/instruments")]),
        (_bybit_venue, []),
    ],
    ids=["binance", "okx", "dnse", "bybit"],
)
def test_the_instrument_read_after_the_constraints_costs_what_the_issue_names(
    build: Any, expected: list[tuple[str, str]]
) -> None:
    """The submit path reads ``constraints`` then ``instrument``: the cached venues send nothing
    more, DNSE sends one signed per-symbol read to its own host and nothing else."""
    venue = build()
    try:

        async def run() -> list[Any]:
            await venue.case._login(venue.connector)
            symbol = (await venue.connector.instruments())[0].symbol
            await venue.connector.constraints(symbol)
            before = len(venue.transport.requests)
            hosts_before = len(venue.transport.hosts)
            one = await venue.connector.instrument(symbol)
            assert one.symbol == symbol
            assert set(venue.transport.hosts[hosts_before:]) <= {
                venue.transport.hosts[hosts_before - 1]
            }
            added: list[Any] = venue.transport.requests[before:]
            if added:
                (request,) = added
                assert dict(parse_qsl(request.query))["symbol"] == symbol
                assert request.signature
            return added

        added = asyncio.run(run())
        assert [(item.method, item.path) for item in added] == expected
    finally:
        venue.close()


def test_binance_book_ticker_stamps_the_callers_reading() -> None:
    """``bookTicker`` has no venue time: a passing ``at`` is the touch's instant (C20)."""
    venue = _binance_venue()
    reading = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)
    try:
        quote = asyncio.run(venue.connector.quote("BTCUSDT", at=reading))
        assert quote is not None, "the bookTicker fixture has a book"
        assert quote.at == reading
        assert (quote.bid, quote.ask) == (Decimal("59999.99"), Decimal("60000.01"))
        assert (quote.bid_size, quote.ask_size) == (Decimal("2.5"), Decimal("1.75"))
    finally:
        venue.close()


def test_okx_ticker_keeps_the_venue_timestamp() -> None:
    """``ts`` is the venue's stamp and wins over the caller's reading, so staleness is visible."""
    venue = _okx_venue()
    reading = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)
    try:
        quote = asyncio.run(venue.connector.quote("BTC-USDT", at=reading))
        assert quote is not None, "the ticker fixture has a book"
        assert quote.at == datetime(2025, 12, 31, 23, 59, 59, 500000, tzinfo=UTC)
        assert quote.at != reading
        assert (quote.bid, quote.ask) == (Decimal("49999.9"), Decimal("50000.1"))
    finally:
        venue.close()


def test_dnse_quotes_best_levels_scale_to_vnd_and_convert_gmt7() -> None:
    """DNSE depth is thousands of VND on a GMT+7 clock: both are normalized, not guessed."""
    venue = _dnse_venue()
    reading = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)
    try:
        quote = asyncio.run(venue.connector.quote("ACB", at=reading))
        assert quote is not None, "the quotes/latest fixture has a book"
        assert (quote.bid, quote.ask) == (Decimal("24550"), Decimal("24600"))
        assert (quote.bid_size, quote.ask_size) == (Decimal("60590"), Decimal("10450"))
        assert quote.at == datetime(2026, 3, 24, 3, 0, tzinfo=UTC)
    finally:
        venue.close()


def test_dnse_quote_takes_the_best_level_not_the_first() -> None:
    """Depth order is not trusted: the touch is the highest bid and lowest offer, with its size."""
    payload = {
        "quotes": [
            {
                "symbol": "ACB",
                "boardId": "G1",
                "bid": [
                    {"price": 24.45, "quantity": 1},
                    {"price": 24.55, "quantity": 2},
                ],
                "offer": [
                    {"price": 24.7, "quantity": 3},
                    {"price": 24.6, "quantity": 4},
                ],
                "time": "2026-03-24 10:00:00.000",
            }
        ]
    }
    quote = dnse_wire.parse_quote(
        "ACB", dnse_wire.loads(json.dumps(payload)), at=datetime(2026, 1, 5, 9, 0, tzinfo=UTC)
    )
    assert quote is not None
    assert (quote.bid, quote.ask) == (Decimal("24550"), Decimal("24600"))
    assert (quote.bid_size, quote.ask_size) == (Decimal("2"), Decimal("4"))


# ---------------------------------------------------------------------- Spec 33 section 5.6: reconcile


def _order_request_fails(path: str, failure: type[httpx.TransportError]) -> Wrap:
    """Raise ``failure`` on the venue's order request; every other request reaches the mock."""

    def wrap(handler: Handler) -> Handler:
        def send(request: httpx.Request) -> httpx.Response:
            if request.method == "POST" and request.url.path == path:
                raise failure("the order request got no answer", request=request)
            return handler(request)

        return send

    return wrap


@pytest.mark.parametrize("failure", [httpx.ReadTimeout, httpx.ReadError])
@pytest.mark.parametrize(
    ("build", "path"),
    [
        (_binance_venue, "/api/v3/order"),
        (_okx_venue, "/api/v5/trade/order"),
        (_dnse_venue, "/accounts/0000000001/orders"),
        (_bybit_venue, "/v5/order/create"),
    ],
    ids=["binance", "okx", "dnse", "bybit"],
)
def test_a_submit_with_an_unknown_outcome_points_to_reconcile_for_every_core_venue(
    build: Any, path: str, failure: type[httpx.TransportError]
) -> None:
    """An order request with no answer may have reached the venue: the person reconciles there
    with ``open_orders`` and ``fills_since`` before sending the intent under a new id."""
    venue = build(_order_request_fails(path, failure))
    try:

        async def run() -> ConnectorError:
            await venue.case._login(venue.connector)
            instrument = await venue.case._first(venue.connector)
            order = venue.case.sample_order(instrument, "unknown-outcome-1")
            with pytest.raises(ConnectorError) as caught:
                await venue.connector.submit(order)
            return caught.value

        error = asyncio.run(run())
    finally:
        venue.close()
    text = str(error)
    assert "reconcile" in text.lower()
    assert "open_orders" in text
    assert "fills_since" in text
    assert "retry" not in text.lower()


def test_the_bybit_sandbox_key_help_names_sandbox_keys() -> None:
    """The key a ``bybit-sandbox`` account takes: a Demo Trading key, for test money, sent only
    to the demo host; the live connector takes its own mainnet key."""
    key_help = {field.name: field.help for field in BybitSandbox.fields}["api_key"]
    assert key_help.startswith("A Bybit Demo Trading API key")
    assert "SANDBOX account" in key_help
    assert "test money" in key_help
    assert "only to https://api-demo.bybit.com" in key_help
    assert "not a live key" in key_help
    assert "not a testnet key" in key_help
    (step,) = BybitSandbox.auth_steps
    assert "Demo Trading key for SANDBOX" in step.description
    assert "https://api-demo.bybit.com" in step.description
    assert "test money" in BybitSandbox.description
