"""The cap that a run hands over with each order (Spec 33 D8 and section 10.1): what the service
refuses, what ``live_orders.hand_over`` cuts, and how often the venue is written to.

The rules over all drawn cases are in ``tests/logic/test_run_cap_rules.py``; here each case is one that a
person can check by hand. The venue is the core's fake in memory.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import datetime
from decimal import Decimal
from typing import Any, ClassVar

import pytest
from logic.caps_cases import RUN, SYMBOL, TARGET, Desk, Gap, Venue

from vector_trading.connectors.caller_limits import (
    ACCOUNT,
    REFUSED_BY,
    RUN_CAP,
    SMALLEST_ORDER,
    CallerLimits,
    OrderCap,
    smaller_cap,
)
from vector_trading.connectors.caller_limits import RUN as OF_RUN
from vector_trading.connectors.errors import (
    ConnectorConfigError,
    ConnectorError,
    ConstraintViolation,
    OrderRejected,
)
from vector_trading.connectors.models import (
    Constraints,
    Instrument,
    OrderAck,
    OrderRequest,
    OrderType,
    Quote,
    Side,
)
from vector_trading.connectors.service import AccountRef
from vector_trading.services import live_cut, live_orders

ONE = Decimal(1)
CLOSE = Decimal("10000.00")


class Shown(Venue):
    """A venue that shows ``bids`` read after read, and that lets something happen beside a read."""

    bids: ClassVar[list[str]] = []
    beside: ClassVar[list[Callable[[], None] | None]] = []
    least: ClassVar[Decimal] = Decimal(0)
    handed: ClassVar[list[OrderRequest]] = []
    raises: ClassVar[ConnectorError | None] = None

    @classmethod
    def instrument_of(cls, symbol: str) -> Instrument:
        zero, (step, tick) = Decimal(0), cls.unit
        return Instrument(symbol, "BTC", "USDT", "spot", "spot", tick, step, zero, zero, cls.least)

    async def quote(self, symbol: str, *, at: datetime | None = None) -> Quote | None:
        cls = type(self)
        if not cls.bids:
            return None
        bid = Decimal(cls.bids.pop(0) if len(cls.bids) > 1 else cls.bids[0])
        if cls.beside and (act := cls.beside.pop(0)) is not None:
            act()
        return Quote(symbol, bid, bid + Decimal("0.01"), ONE, ONE, self.now())

    async def submit(self, order: OrderRequest) -> OrderAck:
        type(self).handed.append(order)
        if (error := type(self).raises) is not None:
            raise error
        return await super().submit(order)


class Counter(Desk):
    """One account whose tries are counted."""

    def __init__(self) -> None:
        super().__init__(Shown)
        self.venue.unit = Decimal("0.00001"), Decimal("0.01")
        self.venue.handed, self.venue.bids = [], ["10010.00"]  # type: ignore[attr-defined]
        self.tries = 0
        real = self.service.submit

        async def submit(*args: Any, **words: Any) -> Any:
            self.tries += 1
            return await real(*args, **words)

        self.service.submit = submit  # type: ignore[method-assign]
        self.caps(max_order_value=Decimal(100))

    def order(
        self, side: str = "SELL", qty: str = "0.001", limit: str | None = None
    ) -> OrderRequest:
        self.number += 1
        kind = OrderType.MARKET if limit is None else OrderType.LIMIT
        price = None if limit is None else Decimal(limit)
        name = f"cap-{self.number}"
        return OrderRequest(name, SYMBOL, Side(side), kind, Decimal(qty), price)

    def hand(self, order: OrderRequest, cap: str = "10", dry_run: bool = False) -> Any:
        """What ``live run`` does with one order."""
        self.tries = 0
        rules = Constraints.from_instrument(self.venue.instrument_of(SYMBOL))
        limits = CallerLimits(Decimal(cap))
        return RUN(
            live_orders.hand_over(self.service, TARGET, order, CLOSE, rules, limits, dry_run)
        )

    def submit(self, order: OrderRequest, cap: str | None, **words: Any) -> dict[str, Any]:
        limits = {} if cap is None else {"limits": CallerLimits(Decimal(cap))}
        words = {"dry_run": False, "reference_price": CLOSE, **limits, **words}
        return RUN(self.service.submit(TARGET, order, **words))

    @property
    def sent(self) -> list[str]:
        """The quantity of each order that the venue was handed."""
        return [str(order.qty) for order in self.venue.handed]  # type: ignore[attr-defined]


@pytest.fixture
def desk() -> Iterator[Counter]:
    made = Counter()
    yield made
    made.close()


# -- the limits of a caller --------------------------------------------------------------------------


@pytest.mark.parametrize("bad", ["0", "-1", "NaN", "sNaN", "Infinity", "-Infinity"])
def test_a_cap_that_is_no_positive_number_is_refused(bad: str) -> None:
    with pytest.raises(ConnectorConfigError) as caught:
        CallerLimits(Decimal(bad))
    assert caught.value.details["field"] == "max_order_value"


@pytest.mark.parametrize("bad", [10.0, "10", 10, True])
def test_a_cap_that_is_no_decimal_is_refused(bad: Any) -> None:
    with pytest.raises(ConnectorConfigError):
        CallerLimits(bad)


def test_a_caller_can_only_tighten() -> None:
    ten, hundred = Decimal(10), Decimal(100)
    assert smaller_cap(CallerLimits(ten), hundred) == OrderCap(ten, OF_RUN)
    assert smaller_cap(CallerLimits(hundred), ten) == OrderCap(ten, ACCOUNT)
    assert smaller_cap(CallerLimits(ten), Decimal("10.0")) == OrderCap(
        ten, OF_RUN
    )  # equal: the run
    assert smaller_cap(CallerLimits(), ten) == smaller_cap(None, ten) == OrderCap(ten, ACCOUNT)
    assert smaller_cap(CallerLimits(ten), None) is None  # no cap of the account: nothing is sent


def test_an_account_without_a_cap_sends_nothing_whatever_the_caller_allows(desk: Counter) -> None:
    desk.caps(max_order_value=None, caps_currency=None)
    with pytest.raises(ConnectorConfigError):
        desk.hand(desk.order())
    assert (desk.tries, desk.sent) == (1, [])


# -- the guard: both sides, MARKET and LIMIT, each cap the smaller one ----------------------------------

#: Side, limit price, and the trusted price with a bid of 10010.00, an ask of 10010.01 and the close.
ORDERS = {
    "buy market": ("BUY", None, "10010.01"),
    "sell market": ("SELL", None, "10010.00"),
    "buy limit": ("BUY", "10010.00", "10010.00"),
    "sell limit": ("SELL", "10000.00", "10010.00"),
}


@pytest.mark.parametrize("kind", ORDERS)
@pytest.mark.parametrize(
    ("own", "account", "of"), [("10", "100", "run"), ("100", "10", "account"), ("10", "10", "run")]
)
def test_the_smaller_cap_refuses_and_is_named(
    desk: Counter, kind: str, own: str, account: str, of: str
) -> None:
    side, limit, price = ORDERS[kind]
    desk.caps(max_order_value=Decimal(account))
    dry = desk.submit(desk.order(side, limit=limit), own, dry_run=True)
    with pytest.raises(ConstraintViolation) as caught:
        desk.submit(desk.order(side, limit=limit), own)
    details = caught.value.details
    problem = details["problems"][0]
    value = Decimal("0.001") * Decimal(price)
    assert (problem["field"], problem["of"]) == ("max_order_value", of)
    assert (Decimal(problem["price"]), Decimal(problem["value"])) == (Decimal(price), value)
    refused_by = RUN_CAP if of == "run" else "order_value"
    assert (details["guard"], details[REFUSED_BY]) == ("order_value", refused_by)
    assert (dry["would_submit"], dry[REFUSED_BY], desk.sent) == (False, refused_by, [])


@pytest.mark.parametrize("kind", ORDERS)
def test_an_order_at_the_smaller_cap_is_sent(desk: Counter, kind: str) -> None:
    side, limit, price = ORDERS[kind]
    value = str(Decimal("0.001") * Decimal(price))
    for own, account in ((value, "100"), ("100", value), (value, value)):
        desk.caps(max_order_value=Decimal(account))
        done = desk.submit(desk.order(side, limit=limit), own)
        assert Decimal(done["risk"]["order_value"]) == Decimal(value)
    assert desk.sent == ["0.001"] * 3


def test_without_limits_nothing_changes(desk: Counter) -> None:
    """``vth connectors submit`` and ``vth exec run`` give no limits: no new word in what they get."""
    dry = desk.submit(desk.order(), None, dry_run=True)
    assert dry["would_submit"] is True and REFUSED_BY not in dry
    assert desk.submit(desk.order(), None)["ack"]["status"] == "FILLED"
    desk.caps(max_order_value=Decimal(10))
    order = desk.order()
    with pytest.raises(ConstraintViolation) as caught:
        desk.submit(order, None)
    name = order.client_order_id
    assert str(caught.value) == (
        f"order {name} is worth 10.01000, above the max_order_value 10 of 'fake:main'. "
        "Reduce the quantity."
    )
    assert REFUSED_BY not in caught.value.details
    assert caught.value.details["problems"][0]["message"] == (
        f"order {name} is worth 10.01000, above max_order_value 10 by 0.01000"
    )


# -- the hand-over -----------------------------------------------------------------------------------


@pytest.mark.parametrize("dry_run", [True, False])
def test_a_market_order_above_the_cap_of_the_run_is_cut_once(desk: Counter, dry_run: bool) -> None:
    done = desk.hand(desk.order(), dry_run=dry_run)
    assert (str(done.request.qty), done.problems) == ("0.00099", [])
    assert Decimal(done.outcome["risk"]["order_value"]) == Decimal("9.9099")
    assert done.reduced == {
        "code": "ORDER_REDUCED",
        "asked_qty": "0.001",
        "trusted_price": "10010.00",
    }
    assert (desk.tries, desk.sent) == (2, [] if dry_run else ["0.00099"])


def test_the_cut_order_keeps_its_id_and_leaves_one_line(desk: Counter) -> None:
    order = desk.order()
    desk.hand(order)
    lines = desk.service.send_journal(TARGET).read()
    assert list(lines) == [order.client_order_id]
    rows = [(row["sent"], row["request"]["qty"]) for row in desk.service.audit(TARGET).read()]
    assert rows == [(False, "0.001"), (True, "0.00099")]


@pytest.mark.parametrize(
    ("most", "price", "step", "qty"),
    [
        ("10", "10010.00", "0.00001", "0.00099"),
        ("10", "10000.00", "0.00001", "0.00100"),
        ("9.99999", "10000.00", "0.00001", "0.00099"),
        ("2509999", "25100", "100", "0"),
        ("2510000", "25100", "100", "100"),
        ("0.3", "0.1", "1", "3"),
    ],
)
def test_the_cut_is_exact(most: str, price: str, step: str, qty: str) -> None:
    got = live_cut.cut_qty(Decimal(most), Decimal(price), Decimal(step))
    assert got == Decimal(qty)


@pytest.mark.parametrize("side", ["BUY", "SELL"])
@pytest.mark.parametrize("dry_run", [True, False])
def test_a_limit_order_is_refused_and_not_cut(desk: Counter, side: str, dry_run: bool) -> None:
    """LIV-R21."""
    done = desk.hand(desk.order(side, limit="10010.00"), dry_run=dry_run)
    assert done.outcome is None and done.problems[0]["of"] == "run"
    assert (desk.tries, desk.sent) == (1, [])


@pytest.mark.parametrize("dry_run", [True, False])
def test_the_smaller_cap_of_the_account_stops_the_run(desk: Counter, dry_run: bool) -> None:
    desk.caps(max_order_value=Decimal("9.99"))
    if dry_run:
        assert desk.hand(desk.order(), dry_run=True).outcome["would_submit"] is False
    else:
        with pytest.raises(ConstraintViolation) as caught:
            desk.hand(desk.order())
        assert caught.value.details["problems"][0]["of"] == "account"
    assert (desk.tries, desk.sent) == (1, [])


@pytest.mark.parametrize("caps", [{"max_orders_per_day": 1}, {"max_notional_per_day": Decimal(60)}])
def test_a_second_reason_stops_the_run_and_nothing_is_cut(
    desk: Counter, caps: dict[str, Any]
) -> None:
    """The cap of the run and a cap of the day refuse the same try: the cap of the day counts."""
    desk.hand(desk.order(qty="0.005"), cap="100")
    desk.caps(**caps)
    with pytest.raises(ConstraintViolation) as caught:
        desk.hand(desk.order())
    assert caught.value.details["guard"] == next(iter(caps))
    assert (desk.tries, desk.sent) == (1, ["0.005"])


def test_no_market_data_values_a_limit_and_refuses_a_market_order(desk: Counter) -> None:
    desk.venue.gap = Gap()
    with pytest.raises(ConnectorConfigError) as caught:
        desk.hand(desk.order())
    assert (caught.value.details["reason"], desk.tries, desk.sent) == ("no_market_data", 1, [])
    assert desk.hand(desk.order(limit="10000.00")).outcome is not None
    assert desk.hand(desk.order(limit="10010.00")).outcome is None
    assert desk.sent == ["0.001"]


def test_no_touch_stops_the_run(desk: Counter) -> None:
    desk.venue.bids = []  # type: ignore[attr-defined]
    with pytest.raises(ConnectorConfigError) as caught:
        desk.hand(desk.order())
    assert (caught.value.details["field"], desk.tries, desk.sent) == ("valuation", 1, [])


# -- the ends of the second try: two are a refused order, and there is never a third try -----------------


def test_the_price_rises_between_the_tries_and_the_cap_refuses_again(desk: Counter) -> None:
    desk.venue.bids = ["10010.00", "10110.00"]  # type: ignore[attr-defined]
    done = desk.hand(desk.order())
    assert done.outcome is None and [problem["of"] for problem in done.problems] == ["run", "run"]
    assert [problem["price"] for problem in done.problems] == ["10010.00", "10110.00"]
    assert (desk.tries, desk.sent) == (2, [])


def test_the_price_falls_between_the_tries_and_the_cut_quantity_stays(desk: Counter) -> None:
    """What was cut at 10,010.00 goes out: the quantity does not grow again."""
    desk.venue.bids = ["10010.00", "9000.00"]  # type: ignore[attr-defined]
    done = desk.hand(desk.order())
    assert (done.outcome["risk"]["price"], str(done.request.qty)) == ("10000.00", "0.00099")
    assert (desk.tries, desk.sent) == (2, ["0.00099"])


def test_a_cut_order_below_the_smallest_order_is_not_tried_again(desk: Counter) -> None:
    desk.venue.least = Decimal(10)  # type: ignore[attr-defined]
    done = desk.hand(desk.order())
    assert done.outcome is None and [p["field"] for p in done.problems] == [
        "max_order_value",
        "qty",
    ]
    assert (desk.tries, desk.sent) == (1, [])


def test_the_smallest_order_refuses_the_second_try(desk: Counter) -> None:
    """0.00099 is worth 9.9099 at 10,010.00 and 9.90 at 10,000.00, below the smallest value 9.905."""
    desk.venue.least = Decimal("9.905")  # type: ignore[attr-defined]
    desk.venue.bids = ["10010.00", "9000.00"]  # type: ignore[attr-defined]
    done = desk.hand(desk.order())
    assert done.outcome is None and [p["field"] for p in done.problems] == [
        "max_order_value",
        "qty",
    ]
    assert (desk.tries, desk.sent) == (2, [])


def test_the_smallest_order_alone_stops_the_run_as_before(desk: Counter) -> None:
    """The first try: nobody cut the order, so this is not about the cap of the run."""
    desk.venue.least = Decimal(20)  # type: ignore[attr-defined]
    with pytest.raises(ConstraintViolation) as caught:
        desk.hand(desk.order(), cap="50")
    assert caught.value.details[REFUSED_BY] == SMALLEST_ORDER
    assert (desk.tries, desk.sent) == (1, [])


def test_a_halt_during_the_second_try_stops_the_run(desk: Counter) -> None:
    halt = desk.service.halt_path(AccountRef.parse(TARGET))
    desk.venue.beside = [None, halt.touch]  # type: ignore[attr-defined]
    with pytest.raises(ConnectorError) as caught:
        desk.hand(desk.order())
    assert (caught.value.code, desk.tries, desk.sent) == ("CONNECTOR_HALTED", 2, [])


@pytest.mark.parametrize("name", [RUN_CAP, SMALLEST_ORDER])
@pytest.mark.parametrize("cap", ["10", "100"], ids=["second try", "first try"])
@pytest.mark.parametrize("made", ["the venue", "the connector"])
def test_a_refusal_after_the_line_stops_the_run_whatever_it_says(
    desk: Counter, name: str, cap: str, made: str
) -> None:
    """The same field and the same words, but the order may be at the venue: no try follows."""
    problem = {"field": "max_order_value", "of": "run", "price": "1.00", "message": "too much"}
    said: ConnectorError = OrderRejected("above the cap of the run")
    if made == "the connector":
        said = ConstraintViolation("above the cap of the run", problems=[problem])
    said.details.update({REFUSED_BY: name, "guard": "order_value", "problems": [problem]})
    desk.venue.raises = said  # type: ignore[attr-defined]
    with pytest.raises(ConnectorError) as caught:
        desk.hand(desk.order(), cap=cap)
    assert REFUSED_BY not in caught.value.details
    assert (desk.tries, len(desk.sent)) == (2 if cap == "10" else 1, 1)


# -- what changes between the check and the send -------------------------------------------------------


@pytest.mark.parametrize(("cap", "sent"), [("9.99", 0), ("10.01", 1)])
def test_a_smaller_cap_of_the_account_is_seen_right_before_the_send(
    desk: Counter, cap: str, sent: int
) -> None:
    """The order is worth 10.01, within both caps when it was checked."""
    desk.venue.beside = [lambda: desk.caps(max_order_value=Decimal(cap))]  # type: ignore[attr-defined]
    if sent:
        desk.hand(desk.order(), cap="20")
    else:
        with pytest.raises(ConstraintViolation) as caught:
            desk.hand(desk.order(), cap="20")
        assert caught.value.details["problems"][0]["of"] == "account"
    assert (desk.tries, len(desk.sent)) == (1, sent)


def test_the_cap_of_the_account_that_falls_below_that_of_the_run_stops_a_cut(desk: Counter) -> None:
    """The cap of the run refused in the check, and before the send the account's is the smaller one."""
    desk.venue.beside = [lambda: desk.caps(max_order_value=Decimal(5))]  # type: ignore[attr-defined]
    with pytest.raises(ConstraintViolation) as caught:
        desk.hand(desk.order())
    assert caught.value.details["problems"][0]["of"] == "account"
    assert (desk.tries, desk.sent) == (1, [])


def test_a_price_that_moves_after_the_check_does_not_change_the_value(desk: Counter) -> None:
    """The touch is read once: the order goes out at the value that was checked, 10.00."""
    desk.venue.bids = ["9990.00", "20000.00"]  # type: ignore[attr-defined]
    done = desk.hand(desk.order())
    assert (Decimal(done.outcome["risk"]["order_value"]), done.reduced) == (Decimal(10), None)
    assert (desk.tries, desk.sent) == (1, ["0.001"])


# -- the same id again -------------------------------------------------------------------------------


def test_a_second_run_on_the_bar_never_sends_the_cut_order_again(desk: Counter) -> None:
    """The same price gives the same quantity and the stored answer; another one another quantity,
    which is no repeat: it is refused, and nothing is sent."""
    order = desk.order()
    desk.hand(order)
    again = desk.hand(order)
    assert again.outcome["ack"]["duplicate"] is True and str(again.request.qty) == "0.00099"
    desk.venue.bids = ["10200.00"]  # type: ignore[attr-defined]
    with pytest.raises(ConnectorError) as caught:
        desk.hand(order)
    assert (caught.value.code, desk.sent) == ("ORDER_DUPLICATE", ["0.00099"])


def test_an_order_that_went_out_whole_is_not_sent_again_when_it_is_too_dear_later(
    desk: Counter,
) -> None:
    order = desk.order()
    desk.venue.bids = ["9990.00"]  # type: ignore[attr-defined]
    assert desk.hand(order).reduced is None
    desk.venue.bids = ["10010.00"]  # type: ignore[attr-defined]
    with pytest.raises(ConnectorError) as caught:
        desk.hand(order)
    assert (caught.value.code, desk.sent) == ("ORDER_DUPLICATE", ["0.001"])
