"""The service values every order at a trusted price (Spec 33 D8, CAP-01a).

The fake's BUY touch is 30999.95 / 31000.05 and it fills MARKET orders at 31000. The caller's
``reference_price`` can raise the value of a MARKET order, never lower it; an order that needs a
touch and has no usable one is refused before any venue write.
"""

from __future__ import annotations

import asyncio
import functools
from collections.abc import Awaitable, Callable
from dataclasses import fields, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, ClassVar

import pytest

from vector_trading.connectors import valuation
from vector_trading.connectors.base import Connector
from vector_trading.connectors.credentials import MemoryStore
from vector_trading.connectors.errors import (
    ConnectorConfigError,
    ConstraintViolation,
    RateLimited,
)
from vector_trading.connectors.fake import FakeConnector, FakeOtpConnector
from vector_trading.connectors.models import (
    AccountSnapshot,
    Capabilities,
    Constraints,
    OrderRequest,
    OrderType,
    Quote,
    Side,
)
from vector_trading.connectors.service import ConnectorService
from vector_trading.services.execution.source import quote_error_reason

T0 = datetime(2026, 11, 24, 9, 0, tzinfo=UTC)
CREDS = {"api_key": "public-key-1234", "api_secret": "secret-value-1234"}
TARGET = "fake:main"
BID, ASK = Decimal("30999.95"), Decimal("31000.05")
BUY = {
    "client_order_id": "b1",
    "symbol": "BTCUSDT",
    "side": "BUY",
    "type": "MARKET",
    "qty": "0.01",
}
SELL_MARKET = {**BUY, "client_order_id": "s1", "side": "SELL"}
SELL_LIMIT = {**SELL_MARKET, "client_order_id": "s2", "type": "LIMIT", "limit_price": "100"}
BUY_LIMIT = {**BUY, "client_order_id": "b2", "type": "LIMIT", "limit_price": "20000"}
#: Five integer digits and sixty decimals: no product with it fits sixty significant digits.
LONG_PRICE = "31000.05" + "0" * 57 + "1"

Touch = Callable[[Quote], Any]


def sync(func: Callable[..., Awaitable[None]]) -> Callable[..., None]:
    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> None:
        asyncio.run(func(*args, **kwargs))  # type: ignore[arg-type]

    return wrapper


class TouchVenue(FakeConnector):
    """The fake, with its touch passed through ``touch`` and every touch and account read counted."""

    touch: ClassVar[Touch | None] = None

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.quote_reads = 0
        self.account_reads = 0

    async def quote(self, symbol: str, *, at: datetime | None = None) -> Quote | None:
        self.quote_reads += 1
        answer = await super().quote(symbol, at=at)
        hook = type(self).touch
        if hook is None or answer is None:
            return answer
        result: Quote | None = hook(answer)
        return result

    async def account(self) -> AccountSnapshot:
        self.account_reads += 1
        return await super().account()


class NoTouchVenue(TouchVenue):
    """A venue that reads no touch, like a connector without ``supports_quote``."""

    capabilities: ClassVar[Capabilities] = replace(FakeConnector.capabilities, supports_quote=False)


class CountingOtpVenue(FakeOtpConnector):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.quote_reads = 0

    async def quote(self, symbol: str, *, at: datetime | None = None) -> Quote | None:
        self.quote_reads += 1
        return await super().quote(symbol, at=at)


def venue_with(touch: Touch) -> type[TouchVenue]:
    return type("ShapedTouchVenue", (TouchVenue,), {"touch": staticmethod(touch)})


def service(
    tmp_path: Path, venue: type[Connector] = TouchVenue, store: MemoryStore | None = None
) -> ConnectorService:
    return ConnectorService(
        tmp_path,
        store=store if store is not None else MemoryStore(),
        clock=lambda: T0,
        monotonic=lambda: 0.0,
        connectors={"fake": venue, "fake-otp": CountingOtpVenue},
        order_proof=lambda connector_id, cls: None,
    )


async def ready(svc: ConnectorService, **limits: Any) -> Any:
    svc.add_account(TARGET, environment="sandbox", fields=CREDS, caps_currency="USDT", **limits)
    await svc.auth(TARGET)
    return svc._open[TARGET]


def rows(svc: ConnectorService) -> list[dict[str, Any]]:
    return svc.audit(TARGET).read()


def checks(result: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {item["name"]: item for item in result["risk"]["checks"]}


# ---------------------------------------------------------------------- the four table rows


@sync
async def test_a_buy_market_with_a_low_reference_is_valued_at_the_ask(tmp_path: Path) -> None:
    svc = service(tmp_path)
    venue = await ready(svc, max_order_value="1000", max_notional_per_day="500")
    order = {**BUY, "qty": "1", "reference_price": "20"}
    with pytest.raises(ConstraintViolation) as caught:
        await svc.submit(TARGET, order, dry_run=False)
    assert caught.value.details["guard"] == "order_value"
    assert caught.value.problems[0]["message"] == (
        "order b1 is worth 31000.05, above max_order_value 1000 by 30000.05"
    )
    (row,) = rows(svc)
    assert row["sent"] is False
    assert row["risk"]["order_value"] == "31000.05"
    assert (row["risk"]["price"], row["risk"]["price_source"]) == ("31000.05", "ask")
    assert row["risk"]["quote"] == {
        "bid": "30999.95",
        "ask": "31000.05",
        "at": "2026-11-24T09:00:00Z",
    }
    assert venue.transport.writes == 0


@sync
async def test_a_sell_market_is_valued_at_the_bid(tmp_path: Path) -> None:
    svc = service(tmp_path)
    venue = await ready(svc, max_order_value="1000", max_notional_per_day="500")
    order = {**SELL_MARKET, "qty": "2", "reference_price": "20"}
    with pytest.raises(ConstraintViolation):
        await svc.submit(TARGET, order, dry_run=False)
    (row,) = rows(svc)
    assert row["risk"]["order_value"] == "61999.90"
    assert row["risk"]["price_source"] == "bid"
    assert venue.transport.writes == 0


@sync
async def test_a_sell_limit_below_the_bid_is_valued_at_the_bid(tmp_path: Path) -> None:
    svc = service(tmp_path)
    venue = await ready(svc, max_order_value="1000")
    with pytest.raises(ConstraintViolation) as caught:
        await svc.submit(TARGET, {**SELL_LIMIT, "qty": "1"}, dry_run=False)
    assert caught.value.details["guard"] == "order_value"
    (row,) = rows(svc)
    assert (row["risk"]["order_value"], row["risk"]["price_source"]) == ("30999.95", "bid")
    assert venue.transport.writes == 0
    assert venue.quote_reads == 1


@sync
async def test_a_sell_limit_above_the_bid_is_valued_at_its_limit(tmp_path: Path) -> None:
    svc = service(tmp_path)
    venue = await ready(svc, max_order_value="1000")
    order = {**SELL_LIMIT, "limit_price": "32000"}
    result = await svc.submit(TARGET, order, dry_run=False)
    assert result["ack"]["status"] == "NEW"
    assert (result["risk"]["order_value"], result["risk"]["price_source"]) == ("320.00", "limit")
    assert venue.quote_reads == 1
    assert venue.transport.writes == 1


@sync
async def test_a_buy_limit_needs_no_touch(tmp_path: Path) -> None:
    svc = service(tmp_path, NoTouchVenue)
    venue = await ready(svc, max_order_value="1000")
    result = await svc.submit(TARGET, BUY_LIMIT, dry_run=False)
    assert result["ack"]["status"] == "NEW"
    assert result["risk"]["order_value"] == "200.00"
    assert (result["risk"]["price"], result["risk"]["price_source"]) == ("20000", "limit")
    assert result["risk"]["quote"] is None
    assert checks(result)["valuation"]["ok"] is True
    assert venue.quote_reads == 0
    assert venue.transport.writes == 1


@sync
async def test_a_buy_limit_keeps_its_limit_whatever_the_reference(tmp_path: Path) -> None:
    svc = service(tmp_path)
    venue = await ready(svc, max_order_value="1000")
    result = await svc.submit(TARGET, BUY_LIMIT, reference_price="1")
    assert result["risk"]["order_value"] == "200.00"
    assert venue.quote_reads == 0


# ---------------------------------------------------------------------- the reference is a floor


@sync
async def test_a_higher_reference_raises_the_value(tmp_path: Path) -> None:
    svc = service(tmp_path)
    await ready(svc, max_order_value="1000")
    result = await svc.submit(TARGET, BUY, reference_price="40000")
    assert result["risk"]["order_value"] == "400.00"
    assert (result["risk"]["price"], result["risk"]["price_source"]) == (
        "40000",
        "reference_price",
    )
    sell = await svc.submit(TARGET, {**SELL_MARKET, "reference_price": "31000"})
    assert (sell["risk"]["price"], sell["risk"]["price_source"]) == ("31000", "reference_price")


@sync
async def test_a_reference_at_the_touch_keeps_the_venue_source(tmp_path: Path) -> None:
    svc = service(tmp_path)
    await ready(svc, max_order_value="1000")
    result = await svc.submit(TARGET, BUY, reference_price=str(ASK))
    assert (result["risk"]["price"], result["risk"]["price_source"]) == ("31000.05", "ask")


@sync
async def test_the_position_mark_is_never_read(tmp_path: Path) -> None:
    svc = service(tmp_path)
    venue = await ready(svc, max_order_value="1000")
    await svc.submit(TARGET, BUY)
    await svc.submit(TARGET, BUY, dry_run=False)
    await svc.submit(TARGET, {**SELL_LIMIT, "limit_price": "32000"}, dry_run=False)
    assert venue.account_reads == 0
    assert venue.quote_reads == 3


# ---------------------------------------------------------------------- no usable touch


def _shift(seconds: float) -> Touch:
    return lambda quote: replace(quote, at=quote.at + timedelta(seconds=seconds))


REASONS: list[tuple[str, type[Connector], dict[str, Any], str]] = [
    ("unsupported", NoTouchVenue, BUY, ""),
    ("unsupported-with-reference", NoTouchVenue, {**BUY, "reference_price": "20"}, ""),
    ("unsupported-sell-limit", NoTouchVenue, SELL_LIMIT, ""),
    ("missing", venue_with(lambda quote: None), BUY, ""),
    ("symbol", venue_with(lambda quote: replace(quote, symbol="ETHUSDT")), BUY, ""),
    ("inverted-zero", venue_with(lambda quote: replace(quote, bid=Decimal("0"))), SELL_LIMIT, ""),
    ("inverted-nan", venue_with(lambda quote: replace(quote, ask=Decimal("NaN"))), BUY, ""),
    ("inverted-crossed", venue_with(lambda quote: replace(quote, bid=quote.ask)), BUY, ""),
    ("stale", venue_with(_shift(-6)), BUY, ""),
    ("stale-future", venue_with(_shift(6)), SELL_MARKET, ""),
    ("inexact", TouchVenue, BUY, LONG_PRICE),
]


@pytest.mark.parametrize(("case", "venue_class", "order", "reference"), REASONS)
@sync
async def test_an_order_without_a_usable_price_is_refused_and_never_sent(
    tmp_path: Path,
    case: str,
    venue_class: type[Connector],
    order: dict[str, Any],
    reference: str,
) -> None:
    reason = case.split("-")[0]
    if case == "stale-future":
        reason = "stale"
    svc = service(tmp_path, venue_class)
    venue = await ready(svc, max_order_value="100000")
    price = reference or None

    plan = await svc.submit(TARGET, order, reference_price=price)
    assert plan["would_submit"] is False
    valued = checks(plan)["valuation"]
    assert valued["ok"] is False
    assert reason in valued["detail"]
    assert plan["risk"]["order_value"] is None

    with pytest.raises(ConnectorConfigError) as caught:
        await svc.submit(TARGET, order, dry_run=False, reference_price=price)
    assert caught.value.details == {"field": "valuation", "reason": reason, "guard": "valuation"}
    assert venue.transport.writes == 0
    dry, real = rows(svc)
    assert (dry["dry_run"], dry["sent"]) == (True, False)
    assert (real["sent"], real["error"]["code"]) == (False, "CONNECTOR_CONFIG")
    assert real["risk"]["order_value"] is None
    if reason in {"symbol", "inverted", "stale"}:
        assert real["risk"]["quote"] is not None
    if reason in {"unsupported", "missing"}:
        assert real["risk"]["quote"] is None
    assert venue.account_reads == 0


@pytest.mark.parametrize("seconds", [-5, 5])
@sync
async def test_a_touch_five_seconds_off_is_still_usable(tmp_path: Path, seconds: int) -> None:
    svc = service(tmp_path, venue_with(_shift(seconds)))
    await ready(svc, max_order_value="1000")
    result = await svc.submit(TARGET, BUY)
    assert result["would_submit"] is True
    assert result["risk"]["order_value"] == "310.0005"


@sync
async def test_an_unauthenticated_dry_run_reads_no_touch(tmp_path: Path) -> None:
    svc = service(tmp_path)
    svc.add_account(
        "fake-otp:main",
        environment="sandbox",
        fields=CREDS,
        max_order_value="1000",
        caps_currency="USDT",
    )
    plan = await svc.submit("fake-otp:main", BUY)
    valued = checks(plan)["valuation"]
    assert valued["ok"] is False
    assert "missing" in valued["detail"]
    assert checks(plan)["authenticated"]["ok"] is False
    assert svc._open["fake-otp:main"].quote_reads == 0


def _rate_limited(quote: Quote) -> Quote:
    raise RateLimited(retry_after=2.0)


@pytest.mark.parametrize("dry_run", [True, False])
@sync
async def test_a_venue_error_on_the_touch_read_keeps_its_code(
    tmp_path: Path, dry_run: bool
) -> None:
    svc = service(tmp_path, venue_with(_rate_limited))
    venue = await ready(svc, max_order_value="1000")
    with pytest.raises(RateLimited) as caught:
        await svc.submit(TARGET, BUY, dry_run=dry_run)
    assert caught.value.code == "CONNECTOR_RATE_LIMITED"
    (row,) = rows(svc)
    assert (row["sent"], row["error"]["code"]) == (False, "CONNECTOR_RATE_LIMITED")
    assert venue.transport.writes == 0


@sync
async def test_a_touch_that_is_not_a_quote_is_a_config_error(tmp_path: Path) -> None:
    svc = service(tmp_path, venue_with(lambda quote: {"bid": "1", "ask": "2"}))
    venue = await ready(svc, max_order_value="1000")
    with pytest.raises(ConnectorConfigError) as caught:
        await svc.submit(TARGET, BUY, dry_run=False)
    assert caught.value.details["field"] == "quote"
    assert venue.transport.writes == 0


# ---------------------------------------------------------------------- a LIMIT without its price


@pytest.mark.parametrize(
    ("venue_class", "side"),
    [(TouchVenue, "BUY"), (NoTouchVenue, "BUY"), (TouchVenue, "SELL"), (NoTouchVenue, "SELL")],
)
@sync
async def test_a_limit_order_without_a_limit_price_is_a_constraint_not_a_touch_failure(
    tmp_path: Path, venue_class: type[Connector], side: str
) -> None:
    svc = service(tmp_path, venue_class)
    venue = await ready(svc, max_order_value="1000")
    order = {**BUY, "side": side, "type": "LIMIT"}

    plan = await svc.submit(TARGET, order)
    assert plan["would_submit"] is False
    assert checks(plan)["constraints"]["ok"] is False
    assert checks(plan)["valuation"]["ok"] is False
    assert "limit_price" in checks(plan)["valuation"]["detail"]
    assert plan["risk"]["order_value"] is None

    with pytest.raises(ConstraintViolation) as caught:
        await svc.submit(TARGET, order, dry_run=False)
    assert caught.value.details["guard"] == "constraints"
    assert caught.value.problems == [
        {"field": "limit_price", "message": "a LIMIT order needs a limit_price."}
    ]
    assert venue.quote_reads == 0
    assert venue.transport.writes == 0


class BlindConstraints(Constraints):
    """Constraints that miss every problem, so only the service's own refusal is left."""

    def ok(
        self, request: OrderRequest, market_price: Decimal | None = None
    ) -> list[ConstraintViolation]:
        return []


class BlindVenue(TouchVenue):
    async def constraints(self, symbol: str) -> Constraints:
        found = await super().constraints(symbol)
        return BlindConstraints(**{f.name: getattr(found, f.name) for f in fields(found)})


@pytest.mark.parametrize("side", ["BUY", "SELL"])
@sync
async def test_an_order_without_a_value_is_never_sent_even_if_the_constraints_pass_it(
    tmp_path: Path, side: str
) -> None:
    svc = service(tmp_path, BlindVenue)
    venue = await ready(svc, max_order_value="1000")
    with pytest.raises(ConnectorConfigError) as caught:
        await svc.submit(TARGET, {**BUY, "side": side, "type": "LIMIT"}, dry_run=False)
    assert caught.value.details == {"field": "valuation", "reason": "missing", "guard": "valuation"}
    assert "limit_price" in str(caught.value)
    (row,) = rows(svc)
    assert (row["sent"], row["risk"]["order_value"]) == (False, None)
    assert venue.transport.writes == 0


# ---------------------------------------------------------------------- one price everywhere


@sync
async def test_one_price_feeds_the_constraints_the_value_and_the_check_at_send(
    tmp_path: Path,
) -> None:
    store = MemoryStore()

    def lower_the_cap(quote: Quote) -> Quote:
        document = store.load("fake", "main")
        assert document is not None
        store.save(replace(document, max_order_value=Decimal("300")))
        return quote

    svc = service(tmp_path, venue_with(lower_the_cap), store)
    venue = await ready(svc, max_order_value="1000")
    with pytest.raises(ConstraintViolation) as caught:
        await svc.submit(TARGET, BUY, dry_run=False)
    assert caught.value.problems[0]["message"] == (
        "order b1 is worth 310.0005, above max_order_value 300 by 10.0005"
    )
    (row,) = rows(svc)
    named: dict[str, dict[str, Any]] = {}
    for item in row["risk"]["checks"]:
        named.setdefault(item["name"], item)
    assert row["risk"]["price"] == "31000.05"
    assert "31000.05" in named["valuation"]["detail"]
    assert "31000.05" in named["constraints"]["detail"]
    assert row["risk"]["order_value"] == "310.0005"
    assert named["order_value"]["detail"] == "order value 310.0005 against cap 1000"
    assert row["risk"]["checks"][-1] == {
        "name": "order_value",
        "ok": False,
        "detail": "order value 310.0005 is above the new cap 300",
    }
    assert venue.transport.writes == 0


@sync
async def test_the_trusted_value_decides_the_min_notional(tmp_path: Path) -> None:
    svc = service(tmp_path)
    await ready(svc, max_order_value="1000")
    result = await svc.submit(TARGET, {**BUY, "qty": "0.001", "reference_price": "1"})
    assert result["problems"] == []
    assert result["risk"]["order_value"] == "31.00005"
    assert "not applicable" not in checks(result)["constraints"]["detail"]


@sync
async def test_the_daily_notional_adds_exact_values(tmp_path: Path) -> None:
    svc = service(tmp_path)
    await ready(svc, max_order_value="1000", max_notional_per_day="620.0009")
    await svc.submit(TARGET, BUY, dry_run=False)
    with pytest.raises(ConstraintViolation) as caught:
        await svc.submit(TARGET, {**BUY, "client_order_id": "b9"}, dry_run=False)
    assert caught.value.problems[0]["message"] == (
        "today's notional would be 620.0010, above max_notional_per_day 620.0009 by 0.0001"
    )


# ---------------------------------------------------------------------- the rule itself


def _quote(bid: str = "30999.95", ask: str = "31000.05", at: datetime = T0) -> Quote:
    return Quote(
        symbol="BTCUSDT",
        bid=Decimal(bid),
        ask=Decimal(ask),
        bid_size=Decimal("1"),
        ask_size=Decimal("1"),
        at=at,
    )


def _request(side: Side, kind: OrderType, limit: str | None = None) -> OrderRequest:
    return OrderRequest(
        client_order_id="x",
        symbol="BTCUSDT",
        side=side,
        type=kind,
        qty=Decimal("1"),
        limit_price=None if limit is None else Decimal(limit),
    )


@pytest.mark.parametrize(
    ("side", "kind", "limit", "reference", "expected"),
    [
        (Side.BUY, OrderType.LIMIT, "100", None, ("100", "limit")),
        (Side.BUY, OrderType.LIMIT, "100", "40000", ("100", "limit")),
        (Side.SELL, OrderType.LIMIT, "100", None, ("30999.95", "bid")),
        (Side.SELL, OrderType.LIMIT, "32000", None, ("32000", "limit")),
        (Side.SELL, OrderType.LIMIT, "30999.95", None, ("30999.95", "limit")),
        (Side.BUY, OrderType.MARKET, None, None, ("31000.05", "ask")),
        (Side.BUY, OrderType.MARKET, None, "20", ("31000.05", "ask")),
        (Side.BUY, OrderType.MARKET, None, "40000", ("40000", "reference_price")),
        (Side.SELL, OrderType.MARKET, None, "20", ("30999.95", "bid")),
        (Side.SELL, OrderType.MARKET, None, "31000", ("31000", "reference_price")),
    ],
)
def test_trusted_price_follows_the_table(
    side: Side, kind: OrderType, limit: str | None, reference: str | None, expected: Any
) -> None:
    request = _request(side, kind, limit)
    quote = _quote() if valuation.needs_touch(request) else None
    floor = None if reference is None else Decimal(reference)
    price, source = valuation.trusted_price(request, quote, floor)
    assert (str(price), source) == expected


def test_only_a_buy_limit_needs_no_touch() -> None:
    assert not valuation.needs_touch(_request(Side.BUY, OrderType.LIMIT, "1"))
    assert valuation.needs_touch(_request(Side.SELL, OrderType.LIMIT, "1"))
    assert valuation.needs_touch(_request(Side.BUY, OrderType.MARKET))
    assert valuation.needs_touch(_request(Side.SELL, OrderType.MARKET))


def test_order_value_is_exact_or_refused() -> None:
    assert valuation.order_value(Decimal("0.01"), ASK) == Decimal("310.0005")
    with pytest.raises(valuation.InexactValue):
        valuation.order_value(Decimal("0.01"), Decimal(LONG_PRICE))
    with pytest.raises(valuation.InexactValue):
        valuation.exact_sum([Decimal("1E+59"), Decimal("1E-2")])
    assert valuation.exact_sum([Decimal("310.0005"), Decimal("310.0005")]) == Decimal("620.0010")


@pytest.mark.parametrize(
    "quote",
    [
        None,
        _quote(bid="0"),
        _quote(ask="0"),
        _quote(bid="31000.05"),
        _quote(bid="31000.06"),
        _quote(at=T0 - timedelta(seconds=6)),
        _quote(at=T0 - timedelta(seconds=5)),
        _quote(),
    ],
)
def test_the_touch_rule_agrees_with_the_executor(quote: Quote | None) -> None:
    ours = valuation.touch_problem(quote, symbol="BTCUSDT", now=T0)
    assert ours == quote_error_reason(quote, T0, valuation.QUOTE_MAX_AGE)


def test_the_touch_rule_refuses_what_the_executor_does_not_check() -> None:
    def problem(quote: Quote) -> str | None:
        return valuation.touch_problem(quote, symbol="BTCUSDT", now=T0)

    assert problem(_quote(at=T0 + timedelta(seconds=6))) == "stale"
    assert problem(_quote(at=T0 + timedelta(seconds=5))) is None
    assert problem(_quote(bid="NaN")) == "inverted"
    assert problem(_quote(ask="Infinity")) == "inverted"
    assert problem(replace(_quote(), symbol="ETHUSDT")) == "symbol"
    assert timedelta(seconds=5) == valuation.QUOTE_MAX_AGE
