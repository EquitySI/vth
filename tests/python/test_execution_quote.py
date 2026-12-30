"""Spec 35 C20/C21/C22: the Quote model, the service read and behaviour 29."""

from __future__ import annotations

import asyncio
import functools
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, ClassVar

import httpx
import pytest
from exec_algos import FollowTouch, in_core
from venue_double import ANSWER, CREDENTIALS, Exchange, KeyedVenue, on_mock

from vector_trading.connectors.contract import ConnectorContract
from vector_trading.connectors.credentials import MemoryStore
from vector_trading.connectors.errors import ConnectorConfigError, VenueUnavailable
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import (
    Capabilities,
    ConnectorConfig,
    Environment,
    OrderType,
    Quote,
    Side,
    TimeInForce,
)
from vector_trading.connectors.service import ConnectorService
from vector_trading.services.execution import (
    CoreSource,
    ExecutionRuntime,
    FakeClock,
    ParentOrder,
    Window,
)
from vector_trading.services.execution.errors import ExecutionParam
from vector_trading.services.execution.source import max_quote_age
from vector_trading.services.settings import Settings

T0 = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)
CREDS = {"api_key": "public-key-1234", "api_secret": "secret-value-1234"}
TARGET = "fake:main"


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        home=tmp_path,
        data_dir=tmp_path / "data",
        alphas_dir=tmp_path / "alphas",
        profiles_dir=tmp_path / "profiles",
        db_path=tmp_path / "data" / "vt.sqlite",
        max_jobs=1,
        max_upload_mb=1,
    )


def sync(func: Callable[..., Awaitable[None]]) -> Callable[..., None]:
    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> None:
        asyncio.run(func(*args, **kwargs))  # type: ignore[arg-type]

    return wrapper


class MemoryFake(FakeConnector):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs["root"] = None
        super().__init__(*args, **kwargs)


class NoQuoteFake(MemoryFake):
    """A venue without a touch: the flag is false and ``quote`` returns ``None``."""

    capabilities = replace(FakeConnector.capabilities, supports_quote=False)

    async def quote(self, symbol: str, *, at: datetime | None = None) -> Quote | None:
        return None


def config(cls: type[FakeConnector] = MemoryFake) -> ConnectorConfig:
    return ConnectorConfig(
        connector_id=cls.id,
        account="main",
        environment=Environment.SANDBOX,
        fields=CREDS,
    )


def test_quote_is_decimal_only_and_aware_utc() -> None:
    quote = Quote(
        "BTCUSDT",
        bid=Decimal("30999.95"),
        ask=Decimal("31000.05"),
        bid_size=Decimal("1"),
        ask_size=Decimal("2"),
        at=T0,
    )
    assert quote.to_dict() == {
        "symbol": "BTCUSDT",
        "bid": "30999.95",
        "ask": "31000.05",
        "bid_size": "1",
        "ask_size": "2",
        "at": "2026-01-05T09:00:00Z",
    }
    with pytest.raises(TypeError, match="floats are rejected"):
        Quote("BTCUSDT", 1.0, Decimal("2"), Decimal("1"), Decimal("1"), T0)
    with pytest.raises(ValueError, match="timezone-aware UTC"):
        Quote(
            "BTCUSDT",
            Decimal("1"),
            Decimal("2"),
            Decimal("1"),
            Decimal("1"),
            T0.replace(tzinfo=None),
        )
    # An inverted touch is legal evidence; behaviour 29 and the runtime refuse it.
    inverted = Quote("BTCUSDT", Decimal("2"), Decimal("1"), Decimal("1"), Decimal("1"), T0)
    assert inverted.bid > inverted.ask


def test_the_capability_defaults_to_false_and_serializes() -> None:
    caps = Capabilities(
        markets=("spot",),
        order_types=(OrderType.MARKET,),
        tifs=(TimeInForce.DAY,),
        environments=(Environment.SANDBOX,),
    )
    assert caps.supports_quote is False
    assert caps.to_dict()["supports_quote"] is False
    assert FakeConnector.capabilities.supports_quote is True


@sync
async def test_the_fake_answers_a_touch_with_no_write_and_no_audit_row(tmp_path: Path) -> None:
    service = ConnectorService(
        tmp_path,
        store=MemoryStore(),
        clock=lambda: T0,
        monotonic=lambda: 0.0,
        connectors={"fake": MemoryFake},
        order_proof=lambda connector_id, cls: None,
    )
    service.add_account(
        TARGET, environment="sandbox", fields=CREDS, max_order_value=Decimal("10000")
    )
    await service.auth(TARGET)
    venue: Any = service._open[TARGET]
    writes = venue.transport.writes
    quote = await service.quote(TARGET, "BTCUSDT")
    assert isinstance(quote, Quote)
    assert quote.bid < quote.ask
    assert quote.at == T0
    assert venue.transport.writes == writes
    assert service.audit(TARGET).read() == []
    assert service.supports_quote(TARGET) is True


@sync
async def test_quote_is_allowed_while_halted(tmp_path: Path) -> None:
    service = ConnectorService(
        tmp_path,
        store=MemoryStore(),
        clock=lambda: T0,
        monotonic=lambda: 0.0,
        connectors={"fake": MemoryFake},
        order_proof=lambda connector_id, cls: None,
    )
    service.add_account(
        TARGET, environment="sandbox", fields=CREDS, max_order_value=Decimal("10000")
    )
    await service.auth(TARGET)
    service.halt(TARGET, reason="test")
    assert await service.quote(TARGET, "BTCUSDT") is not None
    assert service.audit(TARGET).read() == []


@sync
async def test_a_connector_without_the_flag_is_never_asked(tmp_path: Path) -> None:
    class Probe(NoQuoteFake):
        called = False

        async def quote(self, symbol: str, *, at: datetime | None = None) -> Quote | None:
            Probe.called = True
            raise AssertionError("the service asked a connector without supports_quote")

    service = ConnectorService(
        tmp_path,
        store=MemoryStore(),
        clock=lambda: T0,
        monotonic=lambda: 0.0,
        connectors={"fake": Probe},
        order_proof=lambda connector_id, cls: None,
    )
    service.add_account(
        TARGET, environment="sandbox", fields=CREDS, max_order_value=Decimal("10000")
    )
    assert await service.quote(TARGET, "BTCUSDT") is None
    assert service.supports_quote(TARGET) is False
    assert Probe.called is False


@sync
async def test_a_live_half_without_the_flag_is_never_asked(tmp_path: Path) -> None:
    """Spec 35 §9: the flag is per half; a LIVE half without it is refused, even for binance.

    The LIVE half has the flow of the test half but declares no ``supports_quote``. The service
    must answer ``None`` without asking it, so best-bid-ask refuses ``EXEC_NO_QUOTE``; the touch of
    the test half does not leak across the environment fence.
    """

    class BinanceLiveShape(KeyedVenue):
        id = "binance"
        capabilities = replace(
            KeyedVenue.capabilities,
            environments=(Environment.LIVE,),
            supports_quote=False,
        )
        base_urls: ClassVar[dict[Environment, str]] = {Environment.LIVE: "https://api.binance.com"}

    target = "binance:main"
    service = ConnectorService(
        tmp_path,
        store=MemoryStore(),
        clock=lambda: T0,
        monotonic=lambda: 0.0,
        connectors={"binance": BinanceLiveShape},
        order_proof=lambda connector_id, cls: None,
    )
    service.add_account(target, environment="live", fields=CREDS, max_order_value=Decimal("10000"))
    assert service.supports_quote(target) is False
    assert await service.quote(target, "BTCUSDT") is None
    await service.aclose()


@sync
async def test_a_venue_error_keeps_its_code_and_a_non_quote_is_a_config_error(
    tmp_path: Path,
) -> None:
    class Failing(MemoryFake):
        async def quote(self, symbol: str, *, at: datetime | None = None) -> Quote | None:
            raise VenueUnavailable("the fake venue is down.")

    service = ConnectorService(
        tmp_path,
        store=MemoryStore(),
        clock=lambda: T0,
        monotonic=lambda: 0.0,
        connectors={"fake": Failing},
        order_proof=lambda connector_id, cls: None,
    )
    service.add_account(
        TARGET, environment="sandbox", fields=CREDS, max_order_value=Decimal("10000")
    )
    await service.auth(TARGET)
    with pytest.raises(VenueUnavailable) as caught:
        await service.quote(TARGET, "BTCUSDT")
    assert caught.value.code == "VENUE_UNAVAILABLE"
    await service.aclose()

    class Wrong(MemoryFake):
        async def quote(self, symbol: str, *, at: datetime | None = None) -> Any:
            return "not a quote"

    service = ConnectorService(
        tmp_path,
        store=MemoryStore(),
        clock=lambda: T0,
        monotonic=lambda: 0.0,
        connectors={"fake": Wrong},
        order_proof=lambda connector_id, cls: None,
    )
    service.add_account(
        TARGET, environment="sandbox", fields=CREDS, max_order_value=Decimal("10000")
    )
    await service.auth(TARGET)
    with pytest.raises(ConnectorConfigError) as wrong:
        await service.quote(TARGET, "BTCUSDT")
    assert wrong.value.details["field"] == "quote"


class _Contract(ConnectorContract):
    """The behaviour-29 harness without pytest fixtures: the method is called directly."""

    def credentials(self) -> dict[str, str]:
        return CREDS

    def bad_credentials(self) -> dict[str, str]:
        return {**CREDS, "api_secret": "wrong"}


def test_behaviour_29_passes_for_a_declared_touch_and_for_none() -> None:
    contract = _Contract()
    quoted = MemoryFake(config())
    contract.test_29_quote_matches_the_flag(quoted, quoted.transport)  # type: ignore[arg-type]
    quiet = NoQuoteFake(config(NoQuoteFake))
    contract.test_29_quote_matches_the_flag(quiet, quiet.transport)  # type: ignore[arg-type]


def test_behaviour_29_fails_an_inverted_or_non_quote_answer() -> None:
    contract = _Contract()

    class Inverted(MemoryFake):
        async def quote(self, symbol: str, *, at: datetime | None = None) -> Quote | None:
            return Quote(symbol, Decimal("2"), Decimal("1"), Decimal("1"), Decimal("1"), self.now())

    inverted = Inverted(config())
    with pytest.raises(AssertionError, match="not below ask"):
        contract.test_29_quote_matches_the_flag(inverted, inverted.transport)

    class NonQuote(MemoryFake):
        async def quote(self, symbol: str, *, at: datetime | None = None) -> Any:
            return Decimal("1")

    non_quote = NonQuote(config())
    with pytest.raises(AssertionError, match="not Quote"):
        contract.test_29_quote_matches_the_flag(non_quote, non_quote.transport)

    class DeclaredButNone(MemoryFake):
        """True flag, no touch: must fail rather than silently degrade the executor."""

        async def quote(self, symbol: str, *, at: datetime | None = None) -> Quote | None:
            return None

    missing = DeclaredButNone(config())
    with pytest.raises(AssertionError, match="not Quote"):
        contract.test_29_quote_matches_the_flag(missing, missing.transport)

    class LyingNoQuote(NoQuoteFake):
        async def quote(self, symbol: str, *, at: datetime | None = None) -> Quote | None:
            return Quote(symbol, Decimal("1"), Decimal("2"), Decimal("1"), Decimal("1"), self.now())

    lying = LyingNoQuote(config(LyingNoQuote))
    with pytest.raises(AssertionError, match="did not return None"):
        contract.test_29_quote_matches_the_flag(lying, lying.transport)


@pytest.mark.parametrize(
    ("age_seconds", "expected"),
    [(0, Decimal("31000.02")), (30, Decimal("30999.123456789"))],
)
@sync
async def test_the_core_source_uses_a_fresh_mid_and_a_bar_close_otherwise(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, age_seconds: int, expected: Decimal
) -> None:
    from vector_trading.services import ohlcv
    from vector_trading.services.execution import source as source_module

    quote = Quote(
        "BTCUSDT",
        bid=Decimal("31000.01"),
        ask=Decimal("31000.03"),
        bid_size=Decimal("1"),
        ask_size=Decimal("1"),
        at=T0 - timedelta(seconds=age_seconds),
    )

    class StubService:
        async def instrument(self, target: str, symbol: str) -> dict[str, Any]:
            del target
            return {
                "symbol": symbol,
                "tick_size": "0.01",
                "step_size": "0.001",
                "min_qty": "0.001",
                "max_qty": "1000",
                "min_notional": "10",
            }

        async def quote(
            self, target: str, symbol: str, *, at: datetime | None = None
        ) -> Quote | None:
            del target, symbol
            return quote

    def bars(*args: Any, **kwargs: Any) -> dict[str, list[Any]]:
        del args, kwargs
        return {
            "datetime": ["2026-01-05T08:58:00Z", "2026-01-05T08:59:00Z"],
            "close": [30990.5, 30999.123456789],
            "volume": [12.5, 13.0],
        }

    monkeypatch.setattr(ohlcv, "bars", bars)
    settings = _settings(tmp_path)
    with pytest.raises(TypeError, match="floats are refused"):
        source_module.CoreSource(  # type: ignore[arg-type]
            StubService(), settings, max_quote_age_seconds=1.5
        )
    core = source_module.CoreSource(StubService(), settings)  # type: ignore[arg-type]
    snapshot = await core.snapshot("fake:main", "BTCUSDT", T0)
    assert snapshot.reference_price == expected
    assert snapshot.quote is quote
    history = await core.history("fake:main", "BTCUSDT", before=T0)
    assert [item[1] for item in history] == [
        Decimal("30990.5"),
        Decimal("30999.123456789"),
    ]
    assert all(isinstance(item[2], Decimal) for item in history)


@pytest.mark.parametrize("value", [0, timedelta(0)])
def test_a_zero_quote_age_is_refused(value: int | timedelta) -> None:
    with pytest.raises(ValueError, match="must be > 0"):
        max_quote_age(value)


def test_a_negative_quote_age_is_refused() -> None:
    with pytest.raises(ValueError, match="must be > 0"):
        max_quote_age(-1)


@pytest.mark.parametrize(
    ("value", "expected"),
    [(1, timedelta(seconds=1)), (timedelta(seconds=1), timedelta(seconds=1))],
)
def test_a_positive_quote_age_is_accepted(value: int | timedelta, expected: timedelta) -> None:
    assert max_quote_age(value) == expected


@sync
async def test_a_fresh_touch_is_stamped_at_the_snapshot_reading(tmp_path: Path) -> None:
    clock = FakeClock(T0)
    service = ConnectorService(
        tmp_path,
        store=MemoryStore(),
        clock=clock,
        monotonic=lambda: 0.0,
        connectors={"fake": MemoryFake},
        order_proof=lambda connector_id, cls: None,
    )
    service.add_account(
        TARGET, environment="sandbox", fields=CREDS, max_order_value=Decimal("10000")
    )
    await service.auth(TARGET)
    clock.advance(seconds=1)  # a second clock read would now be T0 + 1s
    core = CoreSource(service, _settings(tmp_path))
    snapshot = await core.snapshot(TARGET, "BTCUSDT", T0)
    assert snapshot.at == T0
    assert snapshot.quote is not None
    assert snapshot.quote.at == T0
    assert int(service._open[TARGET].transport.writes) == 0


@sync
async def test_a_cached_touch_older_than_the_budget_is_stale(tmp_path: Path) -> None:
    class CachedFake(MemoryFake):
        async def quote(self, symbol: str, *, at: datetime | None = None) -> Quote | None:
            quote = await super().quote(symbol, at=at)
            assert quote is not None
            return replace(quote, at=(at or self.now()) - timedelta(seconds=30))

    clock = FakeClock(T0)
    service = ConnectorService(
        tmp_path,
        store=MemoryStore(),
        clock=clock,
        monotonic=lambda: 0.0,
        connectors={"fake": CachedFake},
        order_proof=lambda connector_id, cls: None,
    )
    service.add_account(
        TARGET, environment="sandbox", fields=CREDS, max_order_value=Decimal("10000")
    )
    await service.auth(TARGET)
    core = CoreSource(service, _settings(tmp_path))
    order = ParentOrder(
        parent_id="bba-1",
        account=TARGET,
        symbol="BTCUSDT",
        side=Side.BUY,
        qty=Decimal("0.3"),
        limit_price=None,
        window=Window(T0, T0 + timedelta(minutes=5), timedelta(minutes=5)),
        algo="follow-touch",
        options={"touch": "join"},
    )
    with in_core(FollowTouch()):
        report = await ExecutionRuntime(
            service, core, clock, clock.sleep_until, tmp_path, max_quote_age_seconds=5
        ).run(order, dry_run=False)
    assert report["state"] == "STOPPED"
    assert report["errors"][0]["code"] == "EXEC_NO_QUOTE"
    assert report["errors"][0]["details"]["reason"] == "stale"
    assert int(service._open[TARGET].transport.writes) == 0


@sync
async def test_a_future_venue_quote_is_refused(tmp_path: Path) -> None:
    class FutureFake(MemoryFake):
        async def quote(self, symbol: str, *, at: datetime | None = None) -> Quote | None:
            quote = await super().quote(symbol, at=at)
            assert quote is not None
            return replace(quote, at=(at or self.now()) + timedelta(seconds=10))

    clock = FakeClock(T0)
    service = ConnectorService(
        tmp_path,
        store=MemoryStore(),
        clock=clock,
        monotonic=lambda: 0.0,
        connectors={"fake": FutureFake},
        order_proof=lambda connector_id, cls: None,
    )
    service.add_account(
        TARGET, environment="sandbox", fields=CREDS, max_order_value=Decimal("10000")
    )
    await service.auth(TARGET)
    core = CoreSource(service, _settings(tmp_path))
    with pytest.raises(ValueError, match="is after the snapshot"):
        await core.snapshot(TARGET, "BTCUSDT", T0)


BARE = "dnse-sandbox:main"


async def bare_source(home: Path) -> tuple[CoreSource, Exchange, list[str]]:
    """The market source over a venue without a list and without market data, and its requests."""
    clock, paths = FakeClock(T0), []
    exchange = Exchange(clock, bare=True)

    def answer(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        return exchange.handler(request)

    kind = on_mock("dnse-sandbox", answer, bare=True)
    service = ConnectorService(
        home,
        store=MemoryStore(),
        clock=clock,
        monotonic=lambda: 0.0,
        connectors={"dnse-sandbox": kind},
        order_proof=lambda connector_id, cls: None,
    )
    service.add_account(BARE, environment="sandbox", fields=CREDENTIALS)
    await service.auth(BARE)
    await service.auth(BARE, ANSWER)
    paths.clear()
    return CoreSource(service, _settings(home)), exchange, paths


@sync
async def test_a_venue_without_market_data_gives_a_snapshot_without_a_touch(tmp_path: Path) -> None:
    source, _, paths = await bare_source(tmp_path)
    snapshot = await source.snapshot(BARE, "HPG", T0)
    assert (snapshot.quote, snapshot.reference_price) == (None, None)
    assert snapshot.constraints.symbol == "HPG"
    assert set(paths) == {"/instrument/HPG"}, "one instrument, and neither the list nor a touch"


@sync
async def test_an_unknown_symbol_is_exec_param(tmp_path: Path) -> None:
    source, _, _ = await bare_source(tmp_path)
    with pytest.raises(ExecutionParam) as caught:
        await source.constraints(BARE, "NOPE")
    assert (caught.value.code, caught.value.details) == (
        "EXEC_PARAM",
        {"field": "symbol", "value": "NOPE"},
    )


@sync
async def test_a_venue_that_is_away_keeps_its_code(tmp_path: Path) -> None:
    """A read that fails is neither an unknown symbol nor a missing touch."""

    class Away(MemoryFake):
        async def quote(self, symbol: str, *, at: datetime | None = None) -> Quote | None:
            raise VenueUnavailable("503")

    clock = FakeClock(T0)
    service = ConnectorService(
        tmp_path,
        store=MemoryStore(),
        clock=clock,
        monotonic=lambda: 0.0,
        connectors={"fake": Away},
        order_proof=lambda connector_id, cls: None,
    )
    service.add_account(TARGET, environment="sandbox", fields=CREDS)
    await service.auth(TARGET)
    with pytest.raises(VenueUnavailable):
        await CoreSource(service, _settings(tmp_path)).snapshot(TARGET, "BTCUSDT", T0)
