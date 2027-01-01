"""The limits of a live account and the trusted price (Spec 43 section 3.12) on the real
``ConnectorService.submit``: ``CAP-R1`` to ``CAP-R4`` and ``VAL-R1``.

The venue is the core's fake in memory; what reaches it is counted there. ``CAP-R1`` and ``CAP-R2``
play an account through several days: each order is answered, refused, timed out, unknown, or its
process dies on the way, and a new process goes on. Each expected answer is worked out here from the
drawn case in whole numbers, never by the code that is tested.
"""

from __future__ import annotations

import json
import math
import os
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, ClassVar, NamedTuple

import pytest
from hypothesis import given, settings
from typer.testing import CliRunner

from logic import caps_cases
from logic.caps_cases import (
    DAY_MS,
    LIVE_TARGET,
    RUN,
    SYMBOL,
    TARGET,
    Desk,
    Gap,
    Venue,
    exact,
    moment,
    refusal,
)
from logic.every import AT_ONCE, CASES, PHASES, Drawn, drawn, every
from logic.exec_cases import Case, often
from vector_trading.cli.main import app
from vector_trading.connectors.caller_limits import CallerLimits
from vector_trading.connectors.errors import ConnectorError, OrderRejected, UnknownOrderState
from vector_trading.connectors.models import Quote
from vector_trading.connectors.send_journal import SendJournal
from vector_trading.connectors.service import ConnectorService, OrderAudit

ONE = Decimal(1)


@pytest.fixture(scope="module", autouse=True)
def _no_disk_wait() -> Iterator[None]:
    """A process dies here, the disk never does: a file need not reach it."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(os, "fsync", lambda number: None)
        yield


ANSWER: Callable[[Case], dict[str, Any]]


@pytest.fixture(scope="module", autouse=True)
def _one_desk() -> Iterator[None]:
    """``@every`` hands a test its case only, so the desk that answers has a name of its own."""
    global ANSWER
    with caps_cases.answers() as ANSWER:
        yield


@pytest.fixture
def desk() -> Iterator[Desk]:
    made = Desk()
    made.venue.unit = exact(1, 3), exact(1, 2)
    yield made
    made.close()


def touch(bid: str, ask: str, at: datetime, symbol: str = SYMBOL) -> Quote:
    return Quote(symbol, Decimal(bid), Decimal(ask), ONE, ONE, at)


def ask_desk(desk: Desk, target: str = TARGET, *, dry_run: bool = False, **order: Any) -> str:
    """Submit one order: ``sent <value> <source>``, or the word of its refusal."""
    desk.number += 1
    request = {"client_order_id": f"fixed-{desk.number}", "symbol": SYMBOL, "qty": "1", **order}
    before = desk.writes(target)
    try:
        result = RUN(desk.service.submit(target, request, dry_run=dry_run))
    except ConnectorError as error:
        assert desk.writes(target) == before, "refused, and sent"
        return refusal(error)
    assert desk.writes(target) == before + (0 if dry_run else 1)
    risk = result["risk"]
    if not result["would_submit"]:
        return next(row["detail"] for row in risk["checks"] if not row["ok"])
    return f"sent {risk['order_value']} {risk['price_source']}"


# -- the words of the rules, in whole numbers --------------------------------------------------------


def without_data(case: Case) -> bool:
    """The one exception of Spec 33 section 5.8: only a ``SANDBOX`` account ever takes it."""
    return bool(case["gap"]) and not case["live"]


def touch_word(case: Case, oldest: int = 5_000) -> str | None:
    """Why the order has no trusted price: the reason of ``valuation``, or ``None``. ``oldest`` is the
    age in milliseconds at which a touch still counts."""
    if without_data(case):
        return "touch no_market_data" if case["type"] == "MARKET" else None
    if case["type"] == "LIMIT" and case["side"] == "BUY":
        return None
    if case["touch"] is None:
        return "touch missing"
    named, bid, ask, at = case["touch"]
    if not named:
        return "touch symbol"
    if not 0 < bid < ask:
        return "touch inverted"
    return None if -oldest <= case["now"] - at <= oldest else "touch stale"


def trusted(case: Case) -> int:
    """The trusted price of an order that has one."""
    if case["type"] == "LIMIT":
        alone = case["side"] == "BUY" or without_data(case)
        return int(case["limit"] if alone else max(case["limit"], case["touch"][1]))
    level = case["touch"][2] if case["side"] == "BUY" else case["touch"][1]
    return int(level if case["reference"] is None else max(level, case["reference"]))


def well_formed(case: Case) -> bool:
    """The instrument's own checks: they run after the price and before the caps."""
    return case["qty"] > 0 and (case["type"] == "MARKET" or case["limit"] > 0)


def alone(case: Case) -> Case:
    """The order on a day without sends and without daily caps."""
    return case | {"sends": [], "again": False, "max_count": None, "max_day": None}


# -- CAP-R3 and VAL-R1 -------------------------------------------------------------------------------


@every(drawn(caps_cases.draw, 160))
def test_cap_r3_an_order_is_worth_its_quantity_at_the_trusted_price(case: Case) -> None:
    case = alone(case)
    if case["type"] == "LIMIT" and case["limit"] is None:
        return
    got = ANSWER(case)
    if touch_word(case) is not None:
        assert got["outcome"] == touch_word(case), f"CAP-R3 {case} got {got}"
        return
    value = case["qty"] * trusted(case)
    if abs(value) >= 10**60 or (well_formed(case) and abs(value - case["max_order"]) >= 10**60):
        expected: dict[str, Any] = {"outcome": "inexact"}
    elif not well_formed(case):
        expected = {"outcome": "constraints"}
    elif value <= case["max_order"]:
        expected = {"outcome": "sent", "value": value}
    else:
        expected = {"outcome": "max_order_value"}
    assert got == expected, f"CAP-R3 {case} expected {expected}, got {got}"


@every(drawn(caps_cases.draw, 160))
def test_val_r1_no_order_leaves_without_a_usable_touch(case: Case) -> None:
    case = alone(case) | {"max_order": 10**59}
    if case["type"] == "LIMIT" and case["limit"] is None:
        return
    said = ANSWER(case)["outcome"]
    got = said if said.startswith("touch ") else None
    assert got == touch_word(case), f"VAL-R1 {case} expected {touch_word(case)}, got {said}"


def test_cap_r3_the_accepted_cases(desk: Desk) -> None:
    desk.caps(max_order_value=Decimal(100))
    assert ask_desk(desk, side="BUY", type="LIMIT", qty="2", limit_price="50.00") == (
        "sent 100.00 limit"
    )
    desk.venue.touch = touch("101.00", "101.50", desk.now)
    market = {"side": "SELL", "type": "MARKET", "reference_price": "99.00"}
    assert ask_desk(desk, **market) == "max_order_value"
    desk.caps(max_order_value=Decimal(101))
    assert ask_desk(desk, **market) == "sent 101.00 bid"


def test_val_r1_the_accepted_cases(desk: Desk) -> None:
    desk.caps(max_order_value=Decimal(100_000))
    nine = desk.now = moment(9 * 3_600_000)
    desk.venue.touch = touch("10.00", "10.01", nine)
    order = {"side": "SELL", "type": "MARKET"}
    for late, word in (
        (5_000, "sent 10.00 bid"),
        (-5_000, "sent 10.00 bid"),
        (5_001, "touch stale"),
        (-5_001, "touch stale"),
    ):
        desk.now = nine + timedelta(milliseconds=late)
        assert ask_desk(desk, **order) == word, late
    desk.now = nine + timedelta(seconds=5, microseconds=1)
    assert ask_desk(desk, **order) == "touch stale"
    desk.venue.touch = touch("10.00", "10.00", desk.now)
    assert ask_desk(desk, **order) == "touch inverted"


@pytest.mark.parametrize("wrong", ["NaN", "Infinity", "-Infinity"])
def test_val_r1_a_price_that_is_no_number_values_nothing(desk: Desk, wrong: str) -> None:
    desk.caps(max_order_value=Decimal(100_000))
    for prices in ((wrong, "2.00"), ("1.00", wrong)):
        desk.venue.touch = touch(*prices, desk.now)
        assert ask_desk(desk, side="SELL", type="MARKET") == "touch inverted"


@pytest.mark.parametrize("side", ["BUY", "SELL"])
def test_val_r1_a_sandbox_without_market_data_uses_the_limit(desk: Desk, side: str) -> None:
    """Spec 33 section 5.8, the one exception of CAP-R3 and VAL-R1."""
    desk.caps(max_order_value=Decimal(50))
    desk.venue.gap, desk.venue.touch = Gap(), touch("60.00", "61.00", desk.now)
    limit = {"side": side, "type": "LIMIT", "limit_price": "50.00"}
    assert ask_desk(desk, **limit, dry_run=True) == "sent 50.00 limit"
    assert ask_desk(desk, **limit) == "sent 50.00 limit"
    assert ask_desk(desk, **limit | {"limit_price": "50.01"}) == "max_order_value"
    market = {"side": side, "type": "MARKET", "reference_price": "1.00"}
    assert ask_desk(desk, **market) == "touch no_market_data"
    assert ask_desk(desk, **market, dry_run=True) == (
        "no trusted price: the sandbox has no market data"
    )


@pytest.mark.parametrize("dry_run", [False, True])
def test_val_r1_a_live_account_needs_the_touch_whatever_the_connector_says(
    desk: Desk, dry_run: bool
) -> None:
    """A connector may report a gap on ``SANDBOX`` only. The service does not even ask on ``LIVE``."""
    desk.caps(LIVE_TARGET, max_order_value=Decimal(50))
    desk.venue.gap = Gap()
    sell = {"side": "SELL", "type": "LIMIT", "limit_price": "49.00", "dry_run": dry_run}
    word = "no trusted price: missing" if dry_run else "touch missing"
    assert ask_desk(desk, LIVE_TARGET, **sell) == word
    desk.venue.touch = touch("50.00", "50.50", desk.now)
    assert ask_desk(desk, LIVE_TARGET, **sell) == "sent 50.00 bid"
    desk.venue.touch = touch("50.01", "50.50", desk.now)
    word = "order value 50.01 against cap 50" if dry_run else "max_order_value"
    assert ask_desk(desk, LIVE_TARGET, **sell) == word
    market = {"side": "SELL", "type": "MARKET", "dry_run": dry_run}
    desk.venue.touch = touch("50.00", "50.50", desk.now)
    assert ask_desk(desk, LIVE_TARGET, **market) == "sent 50.00 bid"
    order = {"client_order_id": "band-1", "symbol": SYMBOL, "qty": "1", "side": "SELL"}
    seen = RUN(desk.service.submit(LIVE_TARGET, order | {"type": "MARKET"}, dry_run=True))
    assert "price_band" not in {row["name"] for row in seen["risk"]["checks"]}
    assert desk.venue.asked == 0


# -- EXP-R12 -----------------------------------------------------------------------------------------


@every(drawn(caps_cases.draw_tight, 160))
def test_exp_r12_a_profile_only_tightens(case: Case) -> None:
    case = alone(case)
    if case["type"] == "LIMIT" and case["limit"] is None:
        return
    got = ANSWER(case)
    own, age, account = case["own"], case["age"], case["max_order"]
    word = touch_word(case, 5_000 if age is None else min(5_000, age))
    if word is not None:
        assert got["outcome"] == word, f"EXP-R12 {case} got {got}"
        return
    value, mine = case["qty"] * trusted(case), own is not None and own <= account
    cap = own if mine else account
    if abs(value) >= 10**60 or (well_formed(case) and abs(value - cap) >= 10**60):
        expected: dict[str, Any] = {"outcome": "inexact"}
    elif not well_formed(case):
        expected = {"outcome": "constraints"}
    elif value <= cap:
        expected = {"outcome": "sent", "value": value}
    else:
        expected = {"outcome": "above the cap of the caller" if mine else "max_order_value"}
    assert got == expected, f"EXP-R12 {case} expected {expected}, got {got}"
    bare = ANSWER(case | {"own": None, "age": None})
    if got["outcome"] == "sent":
        assert bare in (got, {"outcome": "inexact"}), f"EXP-R12 {case} without the profile {bare}"


def with_limits(desk: Desk, qty: str, limits: CallerLimits | None, **more: Any) -> str:
    """Submit a SELL MARKET order of a run: ``sent <value>``, or who refused it."""
    desk.number += 1
    order = {"client_order_id": f"tight-{desk.number}", "symbol": SYMBOL, "qty": qty}
    order |= {"side": "SELL", "type": "MARKET"} | more
    before = desk.writes(TARGET)
    try:
        seen = RUN(desk.service.submit(TARGET, order, dry_run=False, limits=limits))
    except ConnectorError as error:
        assert desk.writes(TARGET) == before, "refused, and sent"
        problems = error.details.get("problems") or [{}]
        return f"{refusal(error)} {problems[0].get('of', '')}".strip()
    assert desk.writes(TARGET) == before + 1
    return f"sent {seen['risk']['order_value']}"


def test_exp_r12_the_smaller_cap_counts(desk: Desk) -> None:
    """Account cap 100: with 20 of the profile the cap is 20; its 500 let no order of 101 out."""
    desk.caps(max_order_value=Decimal(100))
    desk.venue.touch = touch("1.00", "1.01", desk.now)
    small, large = CallerLimits(Decimal(20)), CallerLimits(Decimal(500))
    assert with_limits(desk, "20", small) == "sent 20.00"
    assert with_limits(desk, "21", small) == "max_order_value run"
    assert with_limits(desk, "100", large) == "sent 100.00"
    assert with_limits(desk, "101", large) == "max_order_value account"
    assert with_limits(desk, "101", None) == "max_order_value account"


def test_exp_r12_the_shorter_age_counts(desk: Desk) -> None:
    """The service takes a touch of 5 s. A profile of 2 s takes 2 s, one of 60 s still 5 s, and a
    BUY LIMIT needs no touch whatever the profile says."""
    desk.caps(max_order_value=Decimal(100))
    nine = desk.now = moment(9 * 3_600_000)
    desk.venue.touch = touch("1.00", "1.01", nine)
    short, long = (CallerLimits(None, timedelta(seconds=number)) for number in (2, 60))
    for late, limits, word in (
        (2_000, short, "sent 1.00"),
        (2_001, short, "touch stale"),
        (-2_001, short, "touch stale"),
        (5_000, long, "sent 1.00"),
        (5_001, long, "touch stale"),
        (5_000, None, "sent 1.00"),
    ):
        desk.now = nine + timedelta(milliseconds=late)
        assert with_limits(desk, "1", limits) == word, (late, limits)
    buy = {"side": "BUY", "type": "LIMIT", "limit_price": "1.00"}
    desk.now = nine + timedelta(seconds=30)
    assert with_limits(desk, "1", short, **buy) == "sent 1.00"


@pytest.mark.parametrize("wrong", [timedelta(0), timedelta(seconds=-1), 2])
def test_exp_r12_an_age_that_is_no_time_is_refused(wrong: Any) -> None:
    with pytest.raises(ConnectorError):
        CallerLimits(None, wrong)


# -- CAP-R4 ------------------------------------------------------------------------------------------

STORED = ("USDT", "USDC", "USD", "VND")


def currency_case(rng: Drawn) -> Case:
    """The currency of the caps, of the instrument, and of the caps right before the send."""
    caps = rng.choice(STORED)
    quoted = rng.choice((caps, caps, caps, *STORED, "usdt", "Usdt", "USDTX", "US", "USDT2"))
    return {"caps": caps, "quoted": quoted, "then": rng.choice((caps, caps, None, *STORED))}


class ChangesCaps(Venue):
    """Another process stores the caps again while the service waits for the touch."""

    desk: ClassVar[Any] = None
    then: ClassVar[str | None] = None

    async def quote(self, symbol: str, *, at: datetime | None = None) -> Quote | None:
        type(self).desk.caps(caps_currency=type(self).then)
        return type(self).touch


@every(drawn(currency_case))
def test_cap_r4_only_an_order_in_the_currency_of_the_caps_is_sent(case: Case) -> None:
    desk = CHANGING[0]
    desk.venue.currency, desk.venue.then = case["quoted"], case["caps"]
    desk.caps(max_order_value=Decimal(100), caps_currency=case["caps"])
    desk.service.send_journal(TARGET).path.unlink(missing_ok=True)
    desk.service.audit(TARGET).path.unlink(missing_ok=True)
    order = {"side": "SELL", "type": "MARKET"}
    same = case["quoted"] == case["caps"]
    said = ask_desk(desk, **order, dry_run=True)
    assert said.startswith("sent ") == same, f"CAP-R4 {case}, a dry run said {said}"
    desk.venue.then = case["then"]
    got = ask_desk(desk, **order)
    expected = "sent 10 bid" if same and case["then"] == case["quoted"] else "caps_currency"
    assert got == expected, f"CAP-R4 {case} expected {expected}, got {got}"


CHANGING: list[Desk] = []


@pytest.fixture(scope="module", autouse=True)
def _changing_desk() -> Iterator[None]:
    desk = Desk(ChangesCaps)
    desk.venue.desk = desk  # type: ignore[attr-defined]
    desk.venue.touch = touch("10", "11", desk.now)
    CHANGING.append(desk)
    yield
    CHANGING.remove(desk)
    desk.close()


def test_cap_r4_the_accepted_cases(desk: Desk) -> None:
    desk.caps(max_order_value=Decimal(100))
    order = {"side": "BUY", "type": "LIMIT", "limit_price": "50.00"}
    assert ask_desk(desk, **order) == "sent 50.00 limit"
    desk.venue.currency = "USDC"
    assert ask_desk(desk, **order) == "caps_currency"


# -- CAP-R1 and CAP-R2: an account through several days ----------------------------------------------


class Died(BaseException):
    """The process is gone: nothing after this moment runs, not even the audit row."""


#: What becomes of an order that passes the guard: the answer, and how often the venue got it.
FATES = {
    "answered": ("answered", 1),
    "refused": ("ORDER_REJECTED", 1),
    "timed out": ("VENUE_UNAVAILABLE", 1),
    "unknown": ("ORDER_UNKNOWN", 1),
    "dies after the venue": ("died", 1),
    "dies before the venue": ("died", 0),
    "dies before the line": ("died", 0),
}


class StoryVenue(Venue):
    """Ends each order as its story says and keeps the ids it was handed."""

    shop: ClassVar[Any] = None

    async def submit(self, order: Any) -> Any:
        shop = type(self).shop
        if shop.fate == "dies before the venue":
            shop.die()
        shop.seen.append(order.client_order_id)
        if shop.fate == "refused":
            raise OrderRejected("the venue refused the order")
        if shop.fate == "timed out":
            raise TimeoutError
        if shop.fate == "unknown":
            raise UnknownOrderState("no answer", client_order_id=order.client_order_id)
        if shop.fate == "dies after the venue":
            shop.die()
        return await super().submit(order)


class Send(NamedTuple):
    """One send as the limits count it, in units of 0.00001; a hand repair has no value."""

    day: int
    value: int | None


class Shop(Desk):
    """The account of a story: its process dies, and the next one goes on with the same files."""

    def __init__(self) -> None:
        super().__init__(StoryVenue)
        self.venue.shop = self  # type: ignore[attr-defined]
        self.fate, self.dead = "answered", False
        self.seen: list[str] = []

    def die(self) -> None:
        self.dead = True
        raise Died

    def play(self, rule: str, story: Case) -> None:
        """Play the steps. Every answer and every venue write is the one the rules ask for."""
        caps, at = story["caps"], 0
        self.caps(
            max_order_value=exact(caps["max_order_value"], 5),
            max_orders_per_day=caps["max_orders_per_day"],
            max_notional_per_day=each(caps["max_notional_per_day"], 5),
        )
        self.service.send_journal(TARGET).path.unlink(missing_ok=True)
        self.service.audit(TARGET).path.unlink(missing_ok=True)
        self.seen.clear()
        sends: list[Send] = []
        orders: list[tuple[Case, str]] = []
        others = 0  # sends this vth did not make, so it could not refuse them
        for step in story["steps"]:
            at = at + step["later"] if step["to"] is None else next_day(at) + step["to"]
            self.now, day = moment(at), at // DAY_MS
            today = [send.value for send in sends if send.day == day]
            if step["kind"] == "by hand":
                sends.append(Send(day, self.write_by_hand(at)))
                others += 1
                continue
            if step["kind"] == "older" and orders:
                sends.append(Send(day, self.write_older(orders[step["pick"] % len(orders)][0], at)))
                others += 1
                continue
            if step["kind"] == "again" and orders:
                order, first = orders[step["pick"] % len(orders)]
                fate, worth, again = "answered", value_of(order), True
                want = ("again" if first == "answered" else "ORDER_UNKNOWN", 0)
            else:
                order, fate = self.order(step, caps, today), step["fate"]
                worth, again, want = value_of(order), False, FATES[fate]
            broken = broken_limit(caps, today, worth, again)
            got = self.give(order, fate)
            wanted = want if broken is None else (broken, 0)
            assert got == wanted, f"{rule} {story}: {step} on day {day}, expected {wanted}: {got}"
            if not again and broken is None and fate != "dies before the line":
                sends.append(Send(day, worth))
                orders.append((order, fate))
        assert len(set(self.seen)) == len(self.seen), f"{rule} {story}: an id was sent twice"
        for day in set() if others else {send.day for send in sends}:
            today = [send.value for send in sends if send.day == day]
            assert broken_limit(caps, today, 0, True) is None, f"{rule} {story}: day {day}"

    def order(self, step: Case, caps: Case, today: list[int | None]) -> Case:
        """The order of a step; ``left`` asks for one that fills the day up to the limit, or misses."""
        self.number += 1
        order = {"id": f"story-{self.number}"}
        order |= {name: step[name] for name in ("side", "type", "qty", "price", "bid")}
        cap = caps["max_notional_per_day"]
        if step["left"] is not None and cap is not None:
            left = cap - sum(value or 0 for value in today) + step["left"]
            order |= {"side": "BUY", "type": "LIMIT", "price": 1, "qty": max(1, left)}
        return order

    def give(self, order: Case, fate: str) -> tuple[str, int]:
        """What the real submit answered in one word, and how often the venue got the order."""
        bid = order["bid"]
        self.venue.touch = Quote(SYMBOL, exact(bid, 2), exact(bid + 1, 2), ONE, ONE, self.now)
        self.fate, self.dead, before = fate, False, len(self.seen)
        request = {"client_order_id": order["id"], "symbol": SYMBOL, "side": order["side"]}
        request |= {"type": order["type"], "qty": str(exact(order["qty"], 3))}
        if order["type"] == "LIMIT":
            request["limit_price"] = str(exact(order["price"], 2))
        try:
            done = RUN(self.service.submit(TARGET, request, dry_run=False))
        except Died:
            said = "died"
            self.dead = False
            self.restart()
        except ConnectorError as error:
            said = refusal(error) if "guard" in error.details else error.code
        else:
            said = "again" if done["ack"]["duplicate"] else "answered"
        finally:  # the fate is of this order: the patches of ``_shop`` serve the whole module
            self.fate, self.dead = "answered", False
        return said, len(self.seen) - before

    def write_by_hand(self, at: int) -> None:
        """A person repaired the journal: an order was sent, and nobody knows its value."""
        self.number += 1
        line = {"v": 1, "client_order_id": f"hand-{self.number}", "at": stamp(at)}
        with self.service.send_journal(TARGET).path.open("a", encoding="utf-8") as journal:
            journal.write(json.dumps(line | {"order_value": None, "request": None}) + "\n")

    def write_older(self, order: Case, at: int) -> int:
        """A vth from before the journal sent the id once more, dearer: it left an audit row only."""
        worth = value_of(order) + 1
        row = {"at": stamp(at), "action": "submit", "dry_run": False, "sent": True}
        row |= {"client_order_id": order["id"], "risk": {"order_value": str(exact(worth, 5))}}
        with self.service.audit(TARGET).path.open("a", encoding="utf-8") as audit:
            audit.write(json.dumps(row) + "\n")
        return worth


def each(units: int | None, places: int) -> Decimal | None:
    return None if units is None else exact(units, places)


def stamp(at: int) -> str:
    return f"{moment(at):%Y-%m-%dT%H:%M:%S}.{at % 1000:03d}Z"


def next_day(at: int) -> int:
    return (at // DAY_MS + 1) * DAY_MS


def value_of(order: Case) -> int:
    """The order's value in units of 0.00001, by the words of CAP-R3; the ask is one over the bid."""
    if order["type"] == "MARKET":
        return int(order["qty"] * (order["bid"] + (order["side"] == "BUY")))
    if order["side"] == "SELL":
        return int(order["qty"] * max(order["price"], order["bid"]))
    return int(order["qty"] * order["price"])


def broken_limit(caps: Case, today: list[int | None], worth: int, again: bool) -> str | None:
    """The first limit the order breaks. A repeat counts 0 more in the two limits of the day."""
    count, total = caps["max_orders_per_day"], caps["max_notional_per_day"]
    if worth > caps["max_order_value"]:
        return "max_order_value"
    if count is not None and len(today) + (not again) > count:
        return "max_orders_per_day"
    if total is not None and None in today:
        return "no value"
    if total is not None and sum(v or 0 for v in today) + (0 if again else worth) > total:
        return "max_notional_per_day"
    return None


def step_of(rng: Drawn) -> Case:
    return {
        "kind": rng.choice(("new",) * 16 + ("again",) * 3 + ("older", "by hand")),
        "fate": rng.choice(("answered",) * 5 + tuple(FATES)),
        "later": rng.choice((0, 1, 1_000, 3_600_000)),
        "to": rng.choice((None,) * 12 + (-1, 0, 0, 1)),
        "side": rng.choice(("BUY", "BUY", "SELL")),
        "type": rng.choice(("LIMIT", "LIMIT", "MARKET")),
        "qty": rng.randint(1, 9),
        "price": rng.randint(1, 9),
        "bid": rng.randint(1, 9),
        "left": rng.choice((None, None, 0, 0, 1, 1, -1)),
        "pick": rng.randint(0, 99),
    }


def story_of(limit: str) -> Callable[[Drawn], Case]:
    """An account with this limit of the day, most often with this one only, and 25 orders of it."""

    def story(rng: Drawn) -> Case:
        caps = {
            "max_order_value": rng.choice((40, 10_000, 10_000)),
            "max_orders_per_day": rng.randint(1, 5),
            "max_notional_per_day": rng.randint(1, 200),
        }
        other = {"max_orders_per_day": "max_notional_per_day"}.get(limit, "max_orders_per_day")
        if not often(rng, 25):
            caps[other] = None
        return {"caps": caps, "steps": [step_of(rng) for _ in range(AT_ONCE)]}

    return story


def stories(limit: str) -> Callable[[Callable[[Case], None]], Callable]:
    """``every`` for stories: one is ``AT_ONCE`` orders, so it is one example and not a list."""

    def decorate(test: Callable[[Case], None]) -> Callable:
        run = given(drawn(story_of(limit), 320))(test)
        examples = math.ceil(CASES / AT_ONCE)
        return settings(max_examples=examples, deadline=None, database=None, phases=PHASES)(run)

    return decorate


SHOP: list[Shop] = []


@pytest.fixture(scope="module", autouse=True)
def _shop() -> Iterator[None]:
    """One account for all stories. A dead process writes no line and no audit row."""
    reserve, write = SendJournal.reserve, OrderAudit.write
    shop = Shop()

    def reserve_or_die(self: SendJournal, *args: Any) -> None:
        if shop.fate == "dies before the line":
            shop.die()
        reserve(self, *args)

    def write_alive(self: OrderAudit, **row: Any) -> None:
        if not shop.dead:
            write(self, **row)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(SendJournal, "reserve", reserve_or_die)
        patch.setattr(OrderAudit, "write", write_alive)
        SHOP.append(shop)
        yield
    SHOP.remove(shop)
    shop.close()


@stories("max_orders_per_day")
def test_cap_r1_every_send_of_the_day_counts_and_a_repeat_counts_nothing(story: Case) -> None:
    SHOP[0].play("CAP-R1", story)


@stories("max_notional_per_day")
def test_cap_r2_the_values_of_the_day_stay_within_the_limit(story: Case) -> None:
    SHOP[0].play("CAP-R2", story)


def plain(**wanted: Any) -> Case:
    """A BUY LIMIT order in the numbers of a story, answered unless ``wanted`` says otherwise."""
    step = {"kind": "new", "fate": "answered", "later": 0, "to": None, "side": "BUY", "bid": 1}
    return step | {"type": "LIMIT", "qty": 1, "price": 1, "left": None, "pick": 0} | wanted


def test_cap_r1_the_accepted_cases() -> None:
    caps = {"max_order_value": 10_000, "max_orders_per_day": 3, "max_notional_per_day": None}
    steps = [plain(), plain(fate="timed out"), plain(fate="refused"), plain(), plain(to=0)]
    shop = SHOP[0]
    shop.play("CAP-R1", {"caps": caps, "steps": steps})
    assert len(shop.seen) == 4  # three of the day, the fourth refused, one of the next day


@pytest.mark.parametrize("fate", FATES)
def test_the_fate_of_an_order_ends_with_it(desk: Desk, fate: str) -> None:
    """Also for an account of its own, as the tests of one order have it."""
    shop = SHOP[0]
    caps = {"max_order_value": 10_000, "max_orders_per_day": 1, "max_notional_per_day": None}
    shop.play("CAP-R1", {"caps": caps, "steps": [plain(fate=fate)]})
    desk.caps(max_order_value=Decimal(1000))
    order = {"side": "BUY", "type": "LIMIT", "limit_price": "600.00"}
    assert ask_desk(desk, **order) == "sent 600.00 limit"


def test_the_fate_of_an_order_ends_when_the_order_raises(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*args: Any, **words: Any) -> Any:
        raise RuntimeError("no answer of the service")

    shop, order = SHOP[0], {"id": "raises", "side": "BUY", "type": "LIMIT"}
    with monkeypatch.context() as patch:
        patch.setattr(shop.service, "submit", broken)
        with pytest.raises(RuntimeError, match="no answer of the service"):
            shop.give(order | {"qty": 1, "price": 1, "bid": 1}, "dies before the line")
    desk.caps(max_order_value=Decimal(1000))
    order = {"side": "BUY", "type": "LIMIT", "limit_price": "600.00"}
    assert ask_desk(desk, **order) == "sent 600.00 limit"


def test_cap_r2_the_accepted_cases(desk: Desk) -> None:
    desk.caps(max_order_value=Decimal(1000), max_notional_per_day=Decimal(1000))
    order = {"side": "BUY", "type": "LIMIT"}
    assert ask_desk(desk, **order, limit_price="600.00") == "sent 600.00 limit"
    assert ask_desk(desk, **order, limit_price="400.01") == "max_notional_per_day"
    assert ask_desk(desk, **order, limit_price="400.00") == "sent 400.00 limit"


# -- through the command -----------------------------------------------------------------------------


@pytest.fixture
def vth(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Case]:
    """``vth`` on a scratch home with a signed-in account of the core's fake venue, at noon."""
    for name in [name for name in os.environ if name.startswith("VT_")]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("VT_HOME", str(tmp_path))
    noon = datetime(2026, 11, 24, 12, tzinfo=UTC)
    monkeypatch.setitem(ConnectorService.__init__.__kwdefaults__, "clock", lambda: noon)
    runner = CliRunner()

    def run(*words: str, given: Case | None = None) -> Case:
        words = (*words, "--json", "--home", str(tmp_path))
        done = runner.invoke(app, words, input=None if given is None else json.dumps(given))
        return dict(json.loads(done.stdout)) | {"exit": done.exit_code}

    add = ("connectors", "add", "fake", "--account", "main", "--env", "sandbox")
    assert run(*add, "--fields-file", "-", given=caps_cases.CREDS)["ok"]
    assert run("connectors", "auth", TARGET)["ok"]
    return run


ROOMY = {"max-order-value": "100000", "caps-currency": "USDT"}
INSIDE = {"side": "BUY", "type": "LIMIT", "qty": "0.001", "limit_price": "20000.00"}  # worth 20
OVER = INSIDE | {"limit_price": "20000.01"}  # worth 20.00001


@pytest.mark.parametrize(
    ("limits", "before", "inside", "outside", "named"),
    [
        ({"max-order-value": "20"}, 0, INSIDE, OVER, "max_order_value"),
        # The fake's bid is 30999.95 and its ask 31000.05.
        (
            {"max-order-value": "31.00005"},
            0,
            {"side": "BUY", "type": "MARKET", "qty": "0.001"},
            {"side": "BUY", "type": "MARKET", "qty": "0.001", "reference_price": "31000.06"},
            "max_order_value",
        ),
        ({"max-orders-per-day": "2"}, 1, INSIDE, INSIDE, "max_orders_per_day"),
        ({"max-notional-per-day": "40"}, 1, INSIDE, OVER, "max_notional_per_day"),
    ],
    ids=["value", "trusted price", "orders of the day", "value of the day"],
)
def test_vth_sends_the_order_inside_a_limit_once_and_none_outside(
    tmp_path: Path,
    vth: Callable[..., Case],
    limits: Case,
    before: int,
    inside: Case,
    outside: Case,
    named: str,
) -> None:
    words = [word for name, value in (ROOMY | limits).items() for word in (f"--{name}", value)]
    assert vth("connectors", "enable", TARGET, *words)["ok"]

    def submit(name: str, order: Case) -> Case:
        order = order | {"client_order_id": name, "symbol": SYMBOL}
        return vth("connectors", "submit", TARGET, "--order", "-", "--live", given=order)

    for number in range(before):
        assert submit(f"before-{number}", INSIDE)["ok"]
    # The one outside is tried first, so that the one inside fills the day to the last digit.
    orders = {"outside": outside, "inside": inside}
    names = list(orders) if named != "max_orders_per_day" else ["inside", "outside"]
    answers = {name: submit(name, orders[name]) for name in names}
    sent, refused = answers["inside"], answers["outside"]
    assert sent["ok"] and sent["exit"] == 0 and sent["data"]["ack"]["duplicate"] is False, sent
    assert not refused["ok"] and refused["exit"] != 0
    assert refused["error"]["code"] == "ORDER_CONSTRAINT"
    assert refused["error"]["details"]["problems"][0]["field"] == named
    book = json.loads((tmp_path / "connectors" / "fake-main.fake.json").read_text("utf-8"))
    assert list(book["orders"]) == [*(f"before-{number}" for number in range(before)), "inside"]


def test_vth_sends_only_in_the_currency_of_the_caps(
    tmp_path: Path, vth: Callable[..., Case]
) -> None:
    order = INSIDE | {"client_order_id": "one", "symbol": SYMBOL}
    submit = ("connectors", "submit", TARGET, "--order", "-", "--live")
    enable = ("connectors", "enable", TARGET, "--max-order-value", "20", "--caps-currency")
    assert vth(*enable, "USDC")["ok"]
    refused = vth(*submit, given=order)
    assert refused["error"]["code"] == "ORDER_CONSTRAINT"
    assert refused["error"]["details"]["problems"][0]["field"] == "caps_currency"
    book = tmp_path / "connectors" / "fake-main.fake.json"
    assert not book.exists() or not json.loads(book.read_text("utf-8"))["orders"]
    assert vth(*enable, "USDT")["ok"]
    assert vth(*submit, given=order)["data"]["ack"]["duplicate"] is False
    assert list(json.loads(book.read_text("utf-8"))["orders"]) == ["one"]
