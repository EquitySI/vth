"""The even pace of an execution profile (Spec 44 section 11): what a run places now, from the real
position. The numbers are those of the issue: order 10, step 1, window 10m, pace 1m, largest share
0.2, the sessions 09:00-11:30 and 13:00-14:30."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal as D
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from vector_trading.connectors.models import Constraints, Quote, Side
from vector_trading.services.execution.algos.pace import follow
from vector_trading.services.execution.models import Finish, History, Wait
from vector_trading.services.execution.profiles.read import read_profile
from vector_trading.services.execution.rules import Fill, Work, WorkOrder, largest
from vector_trading.services.execution.step_check import (
    Place,
    RefusedStep,
    Step,
    StepView,
    TakeBack,
    ask,
    check_step,
    view_of,
)
from vector_trading.services.execution.trading_clock import schedule

FUTURES_EVEN = """
schema: vt.exec.profile.v1
id: futures-even
version: 1.0.0
title: Futures, even slices
summary: Even slices over ten minutes of trading, passive first, the rest before the close.
algorithm: {name: twap, version: "2", options: {}}
timing:
  hours:
    timezone: Asia/Ho_Chi_Minh
    days: [mon, tue, wed, thu, fri]
    sessions: ["09:00-11:30", "13:00-14:30"]
  window: 10m
  pace: 1m
  latest_end: {after: 14m, before_close: 5m}
  pauses: none
  at_end: last-order
  last_order_before: 1m
price: {first: passive, rest_for: 20s, cross_when_behind: 1}
size: {largest_slice: {share_of_order: 0.2, value: none}, volume_share: none}
data: {max_quote_age: 3s}
"""
HANOI = ZoneInfo("Asia/Ho_Chi_Minh")
VN30F = Constraints("VN30F1M", D("0.1"), D(1), D(1), D(500), D(0))


def clock(text: str, day: int = 5) -> datetime:
    """A time of Monday 2026-01-05 (or another day of that month) as the exchange's clock shows it."""
    shown = datetime.combine(date(2026, 1, day), time.fromisoformat(text), HANOI)
    return shown.astimezone(UTC)


def filled(at: datetime, qty: int = 1) -> WorkOrder:
    """An order that filled at once, with its final state read."""
    order_id = f"run-{at:%H%M%S}"
    price, fills = D("1500.0"), (Fill(at, D(qty)),)
    return WorkOrder(order_id, at, D(qty), price, price, "settled", D(qty), fills)


def test_after_the_break_the_order_is_the_largest_slice_and_not_all_that_the_clock_missed() -> None:
    profile = read_profile(FUTURES_EVEN)
    plan = schedule(profile.timing, clock("11:26:00"))
    assert plan is not None and plan.slices == 10
    now = clock("13:00:00")
    done = tuple(filled(clock(text)) for text in ("11:26:00", "11:27:00", "11:28:00"))
    quote = Quote("VN30F1M", D("1500.0"), D("1500.1"), D(5), D(5), now)
    view = view_of(profile, plan, Work(now, Side.BUY, D(10), None, VN30F, quote, done))
    assert follow(view) == Place(D(2), D("1500.1"), cross=True), "1 slice behind, so it crosses"
    assert plan.elapsed(now) == timedelta(minutes=4), "the break is no trading time"
    assert (view.slice, view.due, view.filled, view.may_place) == (5, D(5), D(3), D(2))


# ---------------------------------------------------------------------- the same run, moment by moment


class Desk:
    """One run of :data:`FUTURES_EVEN`, with what a test changes in it."""

    def __init__(self, decided: str = "09:00:00", **changes: Any) -> None:
        text = FUTURES_EVEN
        for old, new in changes.pop("file", {}).items():
            assert text.count(old) == 1, old
            text = text.replace(old, new)
        self.profile = read_profile(text)
        plan = schedule(self.profile.timing, clock(decided))
        assert plan is not None
        self.plan = plan
        self.work = Work(clock(decided), Side.BUY, D(10), None, VN30F, None)
        self.work = replace(self.work, **changes)

    def at(self, text: str, *orders: WorkOrder, quote_age: str = "0", **changes: Any) -> Desk:
        now = clock(text)
        read = now - timedelta(microseconds=int(D(quote_age) * 10**6))
        quote = Quote("VN30F1M", D("1500.0"), D("1500.1"), D(5), D(5), read)
        self.work = replace(self.work, **{"at": now, "quote": quote, "orders": orders, **changes})
        return self

    def view(self) -> StepView:
        return view_of(self.profile, self.plan, self.work)

    def step(self) -> Step | RefusedStep:
        return ask(EvenPace(), self.profile, self.plan, self.work)

    def check(self, answer: object) -> Step | RefusedStep:
        return check_step(self.profile, self.plan, self.work, answer)

    def allowed(self, price: str = "1500.0") -> tuple[D, str]:
        found = largest(self.profile, self.plan, self.work, D(price))
        return found.qty, found.rule


class EvenPace:
    name, version, options_schema, contract_revision = "even", "2.0.0", {}, 2

    def next_step(self, view: StepView) -> Step:
        return follow(view)


def order(
    sent: str,
    qty: int = 1,
    state: Any = "open",
    done: int = 0,
    *,
    cross: bool = False,
    value_price: str | None = "1500.0",
) -> WorkOrder:
    at = clock(sent)
    price = None if value_price is None else D(value_price)
    fills = (Fill(at, D(done)),) if done else ()
    name = f"run-{at:%H%M%S}"
    return WorkOrder(name, at, D(qty), D("1500.0"), price, state, D(done), fills, cross)


def test_an_order_rests_at_the_own_side_and_is_taken_back_after_its_time() -> None:
    desk = Desk()
    assert desk.at("09:00:00").step() == Place(D(1), D("1500.0"), cross=False)
    resting = order("09:00:00")
    assert desk.at("09:00:05", resting).step() == Wait(clock("09:00:20"))
    assert desk.at("09:00:19", resting).step() == Wait(clock("09:00:20"))
    assert desk.at("09:00:20", resting).step() == TakeBack(resting.client_order_id)
    settled = replace(resting, state="settled")
    assert desk.at("09:00:20", settled).step() == Place(D(1), D("1500.0"), cross=False)


def test_the_result_is_read_before_anything_new_goes_out() -> None:
    desk = Desk()
    lost = order("09:00:00", state="unknown")
    assert desk.at("09:03:00", lost).step() == Wait(clock("09:03:01"))
    assert desk.view().unknown == 1


def test_a_sell_is_the_mirror_of_a_buy() -> None:
    desk = Desk(side=Side.SELL)
    assert desk.at("09:00:00").step() == Place(D(1), D("1500.1"), cross=False)
    assert desk.at("09:01:00").step() == Place(D(2), D("1500.0"), cross=True)


def test_nothing_goes_out_when_the_pace_is_met() -> None:
    desk = Desk()
    assert desk.at("09:00:30", filled(clock("09:00:00"))).step() == Wait(clock("09:01:00"))


def test_the_run_crosses_when_it_is_behind_by_as_many_slices_as_the_file_says() -> None:
    desk = Desk(file={"cross_when_behind: 1": "cross_when_behind: 2"})
    one = filled(clock("09:00:00"))
    assert desk.at("09:02:00", one).step() == Place(D(2), D("1500.0"), cross=False), "behind by 1"
    assert desk.at("09:03:00", one).step() == Place(D(2), D("1500.1"), cross=True), "behind by 2"
    never = Desk(file={"cross_when_behind: 1": "cross_when_behind: none"})
    assert never.at("09:09:59").step() == Place(D(2), D("1500.0"), cross=False)


def test_the_last_order_crosses_inside_the_largest_slice_and_has_an_interval_of_its_own() -> None:
    desk = Desk()
    done = tuple(filled(clock(f"09:0{minute}:00")) for minute in range(8))
    at_ten = filled(clock("09:12:59"), 2)
    assert desk.at("09:12:59", *done).view().may_place == 2
    assert desk.at("09:12:59", *done[:6], at_ten).allowed() == (D(0), "size.largest_slice")
    assert desk.at("09:13:00", *done[:6], at_ten).step() == Place(D(2), D("1500.1"), cross=True)
    assert desk.view().slice == 10, "the slice number stays, the interval is a new one"


def test_the_last_order_goes_out_only_when_what_rests_is_taken_back() -> None:
    desk = Desk()
    done = tuple(filled(clock(f"09:0{minute}:00")) for minute in range(9))
    resting = order("09:12:55")
    assert desk.at("09:12:59", *done, resting).step() == Wait(clock("09:13:00"))
    assert desk.at("09:13:00", *done, resting).step() == TakeBack(resting.client_order_id)


def test_no_price_is_worse_than_the_limit_of_the_order() -> None:
    desk = Desk(limit_price=D("1500.0"))
    assert desk.at("09:05:00").step() == Place(D(2), D("1500.0"), cross=False), "it cannot cross"
    assert Desk(limit_price=D("1490.0")).at("09:00:00").step() == Place(D(1), D("1490.0"), False)
    sell = Desk(side=Side.SELL, limit_price=D("1500.1"))
    assert sell.at("09:05:00").step() == Place(D(2), D("1500.1"), cross=False)
    crosses = {"first: passive": "first: cross", "rest_for: 20s": "rest_for: none"}
    only = Desk(file=crosses, limit_price=D("1500.0"))
    assert only.at("09:00:00").step() == Wait(clock("09:01:00")), "it never rests, so it waits"


def test_a_touch_off_the_tick_is_rounded_to_its_own_side() -> None:
    quote = Quote("VN30F1M", D("1500.04"), D("1500.16"), D(5), D(5), clock("09:00:00"))
    view = Desk().at("09:00:00", quote=quote).view()
    assert (view.passive_price, view.cross_price) == (D("1500.0"), D("1500.2"))


def test_the_curve_of_an_algorithm_sets_what_is_due() -> None:
    desk = Desk()
    curve = [D("0.5")] + [0] * 8 + [D("0.5")]
    assert follow(desk.at("09:00:00").view(), curve) == Place(D(2), D("1500.0"), cross=False)
    half = tuple(filled(clock(f"09:0{minute}:00")) for minute in range(5))
    assert follow(desk.at("09:08:00", *half).view(), curve) == Wait(clock("09:09:00"))
    assert follow(desk.at("09:09:00", *half).view(), curve) == Place(D(2), D("1500.0"), cross=False)


@pytest.mark.parametrize("curve", [[1] * 9, [0] * 10, [-1] + [1] * 9, [0.1] * 10, []])
def test_a_curve_that_is_none_is_refused(curve: list[Any]) -> None:
    with pytest.raises((TypeError, ValueError), match="a curve holds"):
        follow(Desk().at("09:00:00").view(), curve)


def test_an_order_waits_until_the_venue_takes_it() -> None:
    desk = Desk(constraints=replace(VN30F, min_qty=D(2)))
    assert desk.at("09:00:00").step() == Wait(clock("09:01:00")), "1 is due and 2 is the smallest"
    assert desk.at("09:01:00").step() == Place(D(2), D("1500.1"), cross=True)
    done = tuple(filled(clock(f"09:0{minute}:00")) for minute in range(9))
    said = desk.at("09:09:30", *done).step()
    assert said == Finish("the rest is below the smallest order")


def test_the_smallest_value_of_the_venue_counts_at_the_touch() -> None:
    desk = Desk(constraints=replace(VN30F, min_notional=D("1500.05")))
    assert desk.at("09:00:00").view().smallest == 2, "1 at the bid is worth less"
    assert desk.at("09:00:00", quote=None).view().smallest is None
    assert desk.step() == Wait(clock("09:00:01"))


def test_a_step_that_grows_rounds_down_what_is_left() -> None:
    desk = Desk(qty=D(1000), constraints=replace(VN30F, step_size=D(10), min_qty=D(10)))
    done = filled(clock("09:00:00"), 105)
    assert desk.at("09:01:00", done).step() == Place(D(90), D("1500.0"), cross=False)
    desk.at("09:01:00", done, constraints=replace(VN30F, step_size=D(100), min_qty=D(100)))
    assert desk.step() == Wait(clock("09:02:00")), "95 is missing and 100 the smallest order"


def test_the_order_may_be_another_one_at_the_next_look() -> None:
    desk = Desk()
    done = tuple(filled(clock(f"09:0{minute}:00")) for minute in range(3))
    assert desk.at("09:03:00", *done, qty=D(20)).step() == Place(D(4), D("1500.1"), cross=True)
    assert desk.at("09:03:00", *done, qty=D(2)).step() == Finish("the order is filled")
    assert desk.allowed() == (D(0), "order")


# ---------------------------------------------------------------------- the hard rules


def test_nothing_goes_out_outside_the_hours() -> None:
    desk = Desk("11:26:00", file={"pauses: none": 'pauses: ["10:00-10:15"]'})
    assert desk.at("11:29:59").allowed() == (D(2), "size.largest_slice")
    assert desk.at("11:30:00").allowed() == (D(0), "timing.hours")
    assert desk.step() == Wait(clock("13:00:00"))
    late = Desk("14:20:00")
    assert late.at("14:24:59").allowed() == (D(2), "size.largest_slice")
    assert late.at("14:25:00").allowed() == (D(0), "timing.latest_end")
    assert late.step() == Finish("timing.latest_end")
    paused = Desk("09:55:00", file={"pauses: none": 'pauses: ["10:00-10:15"]'})
    assert paused.at("10:00:00").allowed() == (D(0), "timing.pauses")
    assert paused.step() == Wait(clock("10:15:00"))


@pytest.mark.parametrize("cross", [False, True])
def test_what_rests_is_taken_back_a_second_before_the_break(cross: bool) -> None:
    desk = Desk("11:26:00")
    resting = order("11:29:50", cross=cross)
    if not cross:
        assert desk.at("11:29:58", resting).step() == Wait(clock("11:29:59"))
    for text in ("11:29:59", "11:30:00", "12:59:59"):
        assert desk.at(text, resting).step() == TakeBack(resting.client_order_id)
    last = desk.at("11:29:59")
    assert last.check(Place(D(1), D("1500.1"), cross=True)) == Place(D(1), D("1500.1"), cross=True)
    said = last.check(Place(D(1), D("1500.0"), cross=False))
    assert isinstance(said, RefusedStep) and said.reason == "rests-too-late"


@pytest.mark.parametrize(
    ("file", "sent", "last_second", "opening"),
    [
        (
            {"pauses: none": 'pauses: ["10:00-10:15"]'},
            ("09:56:30", "09:57:30", "09:58:30"),
            "09:59:59",
            "10:15:00",
        ),
        ({}, ("11:26:30", "11:27:30", "11:28:30"), "11:29:59", "13:00:00"),
    ],
)
def test_the_look_after_a_last_second_is_at_the_opening(
    file: dict[str, str], sent: tuple[str, ...], last_second: str, opening: str
) -> None:
    """Nothing rests in the second before a break. The slice interval that runs then ends 30 s after
    the market is open again: the run looks at the opening, not at the end of that interval."""
    desk = Desk(sent[0], file=file)
    done = tuple(filled(clock(text)) for text in sent)
    assert desk.at(last_second, *done).step() == Wait(clock(opening))


def test_an_order_goes_out_only_on_a_fresh_quote() -> None:
    desk = Desk(file={"max_quote_age: 3s": "max_quote_age: 2s"})
    assert desk.at("09:00:00", quote_age="1.9").allowed() == (D(2), "size.largest_slice")
    assert desk.at("09:00:00", quote_age="2").allowed()[0] == 2
    assert desk.at("09:00:00", quote_age="2.1").allowed() == (D(0), "data.max_quote_age")
    assert desk.step() == Wait(clock("09:00:01"))
    assert desk.at("09:00:00", quote=None).allowed() == (D(0), "data.max_quote_age")
    other = replace(VN30F, symbol="VN30F2M")
    assert desk.at("09:00:00", constraints=other).allowed() == (D(0), "data.max_quote_age")


def test_open_and_unknown_orders_count_for_the_order() -> None:
    whole = {"share_of_order: 0.2": "share_of_order: 1"}
    orders = (
        order("09:00:00", 6, "settled", 6),
        order("09:05:00", 2),
        order("09:05:01", 1, "unknown"),
    )
    assert Desk(file=whole).at("09:06:00", *orders).allowed() == (D(1), "order")


def test_an_order_that_was_taken_back_counts_with_what_it_filled() -> None:
    desk = Desk()
    assert desk.at("09:00:30", order("09:00:00", 2, "settled", 1)).allowed()[0] == 1
    assert desk.at("09:00:30", order("09:00:00", 2, "settled", 2)).allowed()[0] == 0
    assert desk.at("09:00:30", order("09:00:00", 2, "settled", 0)).allowed()[0] == 2
    assert desk.at("09:01:30", order("09:00:00", 2)).allowed()[0] == 0, "it can still fill now"


def test_a_fill_without_a_time_counts_in_every_interval() -> None:
    dated = order("09:00:00", 2, "settled", 2)
    desk = Desk()
    assert desk.at("09:05:00", dated).allowed()[0] == 2
    assert desk.at("09:05:00", replace(dated, fills=())).allowed()[0] == 0


def test_the_orders_of_an_earlier_run_count_for_the_slice_and_not_for_the_order() -> None:
    desk = Desk("09:00:30")
    before = order("09:00:10", 2, "settled", 2)
    assert desk.at("09:00:30", earlier=(before,)).allowed() == (D(0), "size.largest_slice")
    assert desk.at("09:01:10", earlier=(before,)).allowed() == (D(0), "size.largest_slice")
    assert desk.at("09:01:11", earlier=(before,)).allowed()[0] == 2, "one whole pace later"
    assert desk.view().filled == 0


VALUE = {"value: none": "value: 4500"}


def test_the_value_of_a_slice_is_that_of_the_caps() -> None:
    desk = Desk(file=VALUE, qty=D(100))
    assert desk.at("09:00:00").allowed("1500.0") == (D(3), "size.largest_slice")
    assert desk.allowed("1500.1")[0] == 2, "a BUY counts at its limit"
    sell = Desk(file=VALUE, qty=D(100), side=Side.SELL)
    assert sell.at("09:00:00").allowed("1400.0")[0] == 3, "a SELL never at less than the bid"
    assert sell.allowed("1500.1")[0] == 2


def test_an_order_whose_value_is_not_known_lets_nothing_more_out() -> None:
    desk = Desk(file=VALUE, qty=D(100))
    assert desk.at("09:00:30", order("09:00:00", 1, "settled", 1)).allowed()[0] == 2
    lost = order("09:00:00", 1, "settled", 1, value_price=None)
    assert desk.at("09:00:30", lost).allowed() == (D(0), "size.largest_slice")
    assert desk.at("09:01:30", lost).allowed()[0] == 3, "it does not count any more"


VOLUME = {"volume_share: none": "volume_share: {share: 0.03, over: 30m}"}
SHARE = replace(VN30F, step_size=D(100), min_qty=D(100), max_qty=D(0))


def bars(first: str, last: str, volume: int, *, leave_out: Iterable[str] = ()) -> History:
    """A bar for every minute that ends after ``first`` and up to ``last``."""
    at, found = clock(first), []
    while at < clock(last):
        at += timedelta(minutes=1)
        if at not in [clock(text) for text in leave_out]:
            found.append((at, D(1500), D(volume)))
    return tuple(found)


def shares(decided: str = "09:55:00", **changes: Any) -> Desk:
    whole = {"share_of_order: 0.2": "share_of_order: 1"}
    since = {"bars_since": clock("09:00:00")}
    return Desk(decided, file=VOLUME | whole, qty=D(5000), constraints=SHARE, **since | changes)


def test_the_share_of_the_volume_counts_the_closed_bars_of_the_trading_time() -> None:
    desk = shares()
    traded = bars("09:30:00", "10:00:00", 1000)[10:]
    mine = replace(order("09:45:00"), qty=D(400), filled=D(400), state="settled")
    mine = replace(mine, fills=(Fill(clock("09:45:00"), D(400)),))
    assert desk.at("10:00:00", mine, bars=traded).allowed() == (D(200), "size.volume_share")
    assert desk.step() == Place(D(200), D("1500.1"), cross=True)
    early = replace(mine, fills=(Fill(clock("09:29:59"), D(400)),))
    assert desk.at("10:00:00", early, bars=traded).allowed()[0] == 600


def test_a_bar_that_is_not_closed_or_only_partly_inside_does_not_count() -> None:
    desk = shares()
    all_bars = bars("09:00:00", "10:05:00", 10000)
    assert desk.at("10:00:00", bars=all_bars, qty=D(50000)).allowed()[0] == 9000, "30 bars"
    assert desk.at("10:00:30", bars=all_bars, qty=D(50000)).allowed()[0] == 8700, "29 whole ones"


def test_a_minute_without_a_bar_counts_nothing_and_is_not_made_up_for() -> None:
    desk = shares()
    some = bars("09:00:00", "10:00:00", 10000, leave_out=["09:40:00", "09:41:00", "09:42:00"])
    assert desk.at("10:00:00", bars=some, qty=D(50000)).allowed()[0] == 8100


def test_the_volume_goes_back_over_the_night() -> None:
    desk = shares("09:05:00", bars_since=clock("14:05:00", 2))
    friday = tuple(
        (at - timedelta(days=3), *rest) for at, *rest in bars("14:05:00", "14:30:00", 4000)
    )
    today = bars("09:00:00", "09:05:00", 4000)
    assert desk.at("09:05:00", bars=friday + today).allowed()[0] == 3600
    assert desk.at("09:05:00", bars=today).allowed()[0] == 600, "a holiday has no volume"


@pytest.mark.parametrize("since", [None, clock("09:30:01")])
def test_a_volume_that_is_not_known_lets_nothing_out(since: datetime | None) -> None:
    desk = shares(bars_since=since).at("10:00:00", bars=bars("09:30:00", "10:00:00", 10000))
    assert desk.allowed() == (D(0), "size.volume_share")
    assert desk.step() == Wait(clock("10:01:00"))


def test_the_largest_order_of_the_venue_counts() -> None:
    desk = Desk(constraints=replace(VN30F, max_qty=D(3)), qty=D(100))
    assert desk.at("09:00:00").allowed() == (D(3), "venue")


# ---------------------------------------------------------------------- the check of a step


class Answers:
    """An algorithm that answers what it is told, or raises it."""

    def __init__(self, answer: Any) -> None:
        self.answer = answer

    def next_step(self, view: StepView) -> Any:
        if isinstance(self.answer, BaseException):
            raise self.answer
        return self.answer


class MorePlace(Place):
    """A subclass could change its mind between the check and the order."""


PRICE = D("1500.0")


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (Place(D(3), PRICE, cross=False), "largest"),
        (Place(D(0), PRICE, cross=False), "quantity"),
        (Place(D(-1), PRICE, cross=False), "quantity"),
        (Place(D("1.5"), PRICE, cross=False), "quantity"),
        (Place(D(1), D("1500.05"), cross=False), "price"),
        (Place(D(1), D("0"), cross=False), "price"),
        (Place(D(1), D("1500.2"), cross=True), "price"),
        (TakeBack("run-1"), "not-open"),
        (Wait(clock("09:00:00")), "wait"),
        (Wait(clock("08:59:59")), "wait"),
        (Wait(clock("11:30:00")), "wait"),
        (Wait(clock("11:30:00", 6)), "wait"),
        (Finish("enough"), "finish"),
        (MorePlace(D(1), PRICE, cross=False), "answer"),
        (None, "answer"),
        ("place", "answer"),
        (RuntimeError("no"), "raised"),
        (SystemExit(0), "raised"),
        (RecursionError(), "raised"),
    ],
)
def test_an_answer_that_is_no_legal_step_is_refused_with_a_name(answer: Any, reason: str) -> None:
    desk = Desk(limit_price=D("1500.1")).at("09:00:00")
    said = ask(Answers(answer), desk.profile, desk.plan, desk.work)
    assert isinstance(said, RefusedStep) and said.reason == reason
    assert said.rule == ("size.largest_slice" if reason == "largest" else None)


def test_an_answer_with_other_values_than_its_type_says_is_refused() -> None:
    desk = Desk().at("09:00:00")
    empty = object.__new__(Place)
    broken = Place(D(1), PRICE, cross=False)
    object.__setattr__(broken, "qty", 0.5)
    for answer in (empty, broken, object.__new__(Wait)):
        said = desk.check(answer)
        assert isinstance(said, RefusedStep) and said.reason == "answer"


def test_an_order_below_the_smallest_of_the_venue_is_no_step() -> None:
    desk = Desk(constraints=replace(VN30F, min_qty=D(2))).at("09:00:00")
    said = desk.check(Place(D(1), PRICE, cross=False))
    assert isinstance(said, RefusedStep) and said.reason == "quantity"


def test_a_run_is_not_over_while_an_order_is_open_or_its_result_is_not_known() -> None:
    for state in ("open", "unknown"):
        desk = Desk(qty=D(1)).at("09:00:05", order("09:00:00", state=state))
        said = desk.check(Finish("done"))
        assert isinstance(said, RefusedStep) and said.reason == "finish"
    assert Desk(qty=D(1)).at("09:00:05", filled(clock("09:00:00"))).check(Finish("done"))


@pytest.mark.parametrize(
    "broken",
    [
        lambda: Fill(clock("09:00:00"), 0.5),  # type: ignore[arg-type]
        lambda: Fill(datetime(2026, 1, 5, 9), D(1)),  # noqa: DTZ001
        lambda: Fill(clock("09:00:00"), D(-1)),
        lambda: replace(order("09:00:00"), state="gone"),
        lambda: replace(order("09:00:00"), qty=D("NaN")),
        lambda: replace(Desk().work, constraints=replace(VN30F, step_size=D(0))),
        lambda: Place(D(1), 1500.0, cross=False),  # type: ignore[arg-type]
        lambda: Place(D(1), PRICE, cross=1),  # type: ignore[arg-type]
    ],
)
def test_a_float_and_a_time_without_a_zone_are_refused(broken: Any) -> None:
    with pytest.raises((TypeError, ValueError)):
        broken()
