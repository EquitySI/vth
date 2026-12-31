"""The even pace of an execution profile (Spec 44 section 11): what a run places now, from the real
position. The numbers are those of the issue: order 10, step 1, window 10m, pace 1m, largest share
0.2, the sessions 09:00-11:30 and 13:00-14:30."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from zoneinfo import ZoneInfo

from vector_trading.connectors.models import Constraints, Quote, Side
from vector_trading.services.execution.algos.pace import follow
from vector_trading.services.execution.profiles.read import read_profile
from vector_trading.services.execution.rules import Fill, Work, WorkOrder
from vector_trading.services.execution.step_check import Place, view_of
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
    moment = datetime.strptime(text, "%H:%M:%S").replace(year=2026, month=1, day=day, tzinfo=HANOI)
    return moment.astimezone(UTC)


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
