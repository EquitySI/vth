"""The trading time of a run by an execution profile (Spec 44 section 9): where it starts, stops and
ends, to the second, and what is due at each slice."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal as D
from fractions import Fraction
from zoneinfo import ZoneInfo

import pytest

from vector_trading.services.execution.profiles.model import Hours, LatestEnd, Span, Timing
from vector_trading.services.execution.trading_clock import (
    Schedule,
    as_decimal,
    due_qty,
    look_back,
    schedule,
    times,
)

MINUTE, SECOND = timedelta(minutes=1), timedelta(seconds=1)
WEEKDAYS = (0, 1, 2, 3, 4)


def minutes(text: str) -> int:
    return int(text[:2]) * 60 + int(text[3:])


def spans(*texts: str) -> tuple[Span, ...]:
    return tuple(Span(minutes(text[:5]), minutes(text[6:])) for text in texts)


HANOI = Hours("Asia/Ho_Chi_Minh", WEEKDAYS, spans("09:00-11:30", "13:00-14:30"))


def timing(
    hours: Hours | None = HANOI,
    *,
    window: int = 10,
    pace: int = 1,
    after: int | None = None,
    before_close: int | None = None,
    pauses: Iterable[str] = (),
    last: int | None = None,
) -> Timing:
    """All in minutes."""

    def length(count: int | None) -> timedelta | None:
        return None if count is None else count * MINUTE

    end = LatestEnd(length(after), length(before_close))
    kept = length(last)
    at_end = "cancel" if kept is None else "last-order"
    return Timing(hours, window * MINUTE, pace * MINUTE, end, spans(*pauses), at_end, kept)


def clock(text: str, day: date = date(2026, 1, 5), zone: str = "Asia/Ho_Chi_Minh") -> datetime:
    """A time as the clock of the exchange shows it, on Monday 2026-01-05 when no day is named."""
    shown = datetime.combine(day, time.fromisoformat(text), ZoneInfo(zone))
    return shown.astimezone(UTC)


def run(timing_: Timing, decided: datetime) -> Schedule:
    plan = schedule(timing_, decided)
    assert plan is not None
    return plan


@pytest.mark.parametrize(
    ("decided", "start"),
    [
        ("08:59:59", "09:00:00"),
        ("09:00:00", "09:00:00"),
        ("11:29:59", "11:29:59"),
        ("11:30:00", "13:00:00"),
        ("12:59:59", "13:00:00"),
        ("13:00:00", "13:00:00"),
        ("14:29:59", "14:29:59"),
    ],
)
def test_it_starts_at_the_decision_or_at_the_next_opening_of_the_day(
    decided: str, start: str
) -> None:
    assert run(timing(), clock(decided)).start == clock(start)


@pytest.mark.parametrize(
    "decided",
    [clock("14:30:00"), clock("23:59:59"), clock("10:00:00", date(2026, 1, 4))],
)
def test_after_the_last_close_and_on_a_day_without_hours_there_is_no_run(decided: datetime) -> None:
    assert schedule(timing(), decided) is None


def test_with_no_time_left_before_the_latest_end_there_is_no_run() -> None:
    assert schedule(timing(before_close=5), clock("14:25:00")) is None
    assert run(timing(before_close=5), clock("14:24:59")).slices == 1


def test_the_end_is_the_earlier_of_the_two() -> None:
    both = timing(after=30, before_close=5)
    assert run(both, clock("11:20:00")).end == clock("13:20:00"), "30 minutes of trading time"
    assert run(both, clock("14:00:00")).end == clock("14:25:00"), "5 minutes before the last close"
    assert run(timing(), clock("09:00:00")).end == clock("14:30:00"), "with none it is the close"
    assert run(timing(after=150), clock("09:00:00")).end == clock("11:30:00"), "not after the break"


def test_the_latest_end_before_the_close_can_lie_before_the_break() -> None:
    plan = run(timing(before_close=100), clock("11:00:00"))
    assert plan.end == clock("11:30:00"), "12:50 lies in the break, and nothing trades up to then"


def test_a_session_begins_with_its_first_moment_and_ends_before_its_last_one() -> None:
    plan = run(timing(before_close=5), clock("08:00:00"))
    shown = {
        "08:59:59": "timing.hours",
        "09:00:00": None,
        "11:29:59": None,
        "11:30:00": "timing.hours",
        "12:59:59": "timing.hours",
        "13:00:00": None,
        "14:24:59": None,
        "14:25:00": "timing.latest_end",
    }
    assert {text: plan.closed(clock(text)) for text in shown} == shown


def test_a_pause_stops_the_time_and_is_named() -> None:
    plan = run(timing(pauses=["10:00-10:15"]), clock("09:59:00"))
    assert plan.closed(clock("09:59:59")) is None
    assert plan.closed(clock("10:00:00")) == "timing.pauses"
    assert plan.closed(clock("10:14:59")) == "timing.pauses"
    assert plan.closed(clock("10:15:00")) is None
    assert plan.elapsed(clock("10:14:59")) == MINUTE
    assert plan.elapsed(clock("10:15:01")) == MINUTE + SECOND
    assert run(timing(pauses=["10:00-10:15"]), clock("10:05:00")).start == clock("10:15:00")


def test_the_break_stops_the_time() -> None:
    plan = run(timing(), clock("11:26:00"))
    seconds = {"11:26:00": 0, "11:29:30": 210, "11:30:00": 240, "13:00:00": 240, "13:00:01": 241}
    got = {text: plan.elapsed(clock(text)) // SECOND for text in seconds}
    assert got == seconds
    assert [plan.slice_at(clock(text)) for text in ("11:26:59", "11:29:30", "13:00:00")] == [
        1,
        4,
        5,
    ]
    assert plan.moment(4 * MINUTE) == clock("11:30:00"), "the first moment at which it is over"
    assert plan.moment(5 * MINUTE) == clock("13:01:00")


def test_own_orders_are_taken_back_a_second_before_the_time_is_over() -> None:
    plan = run(timing(before_close=5, pauses=["10:00-10:15"]), clock("09:00:00"))
    assert plan.take_back_at(clock("09:30:00")) == clock("09:59:59")
    assert plan.take_back_at(clock("10:00:00")) == clock("11:29:59"), "of the next open time"
    assert plan.take_back_at(clock("14:24:59")) == clock("14:24:59")
    assert plan.wait_limit(clock("09:30:00")) == clock("09:59:59")
    assert plan.wait_limit(clock("09:59:59")) == clock("11:29:59")
    assert plan.wait_limit(clock("14:24:59")) == clock("14:25:00")


def test_sessions_that_touch_have_no_break_between_them() -> None:
    hours = Hours("Asia/Ho_Chi_Minh", WEEKDAYS, spans("09:00-10:00", "10:00-11:00"))
    plan = run(timing(hours), clock("09:30:00"))
    assert plan.take_back_at(clock("09:59:59")) == clock("10:59:59")
    assert plan.closed(clock("10:00:00")) is None


def test_the_window_is_cut_by_the_end_and_the_last_order() -> None:
    plan = run(timing(before_close=5, last=1), clock("14:15:30"))
    assert plan.window == timedelta(minutes=8, seconds=30)
    assert plan.slices == 9, "rounded up"
    assert plan.last_order_at == clock("14:24:00")
    assert run(timing(before_close=5, last=1), clock("14:24:30")).slices == 1, "the whole order"
    assert run(timing(before_close=5, last=1), clock("14:24:30")).last_order_at == clock("14:24:30")
    whole = run(timing(before_close=5, last=1), clock("09:00:00"))
    assert (whole.slices, whole.last_order_at) == (10, clock("14:24:00"))


def test_the_intervals_go_on_after_the_last_slice() -> None:
    plan = run(timing(window=2, after=5), clock("09:00:00"))
    assert [plan.slice_at(clock(text)) for text in ("09:01:30", "09:02:30", "09:04:30")] == [
        2,
        2,
        2,
    ]
    assert plan.interval(clock("09:02:30")) == (clock("09:02:00"), clock("09:03:00"))
    assert plan.interval(clock("09:04:30")) == (clock("09:04:00"), clock("09:05:00"))


def test_always_is_clock_time_over_any_night() -> None:
    plan = run(timing(None, after=600), clock("23:55:00"))
    assert plan.end == clock("23:55:00") + timedelta(hours=10)
    assert plan.elapsed(clock("23:55:00") + 5 * MINUTE) == 5 * MINUTE
    assert plan.closed(clock("23:59:59")) is None


NEW_YORK = Hours("America/New_York", tuple(range(7)), spans("00:30-04:00"))
SPRING, AUTUMN = date(2026, 3, 8), date(2026, 11, 1)


def test_on_the_days_of_a_clock_change_the_session_is_an_hour_shorter_and_longer() -> None:
    for day, hours in ((date(2026, 3, 7), 3.5), (SPRING, 2.5), (AUTUMN, 4.5)):
        plan = run(timing(NEW_YORK), clock("00:00:00", day, NEW_YORK.timezone))
        assert plan.end - plan.start == timedelta(hours=hours)
        assert plan.end == clock("04:00:00", day, NEW_YORK.timezone)


def test_an_hour_that_is_skipped_does_not_take_place_and_one_that_is_repeated_does_twice() -> None:
    inside = timing(Hours("America/New_York", tuple(range(7)), spans("01:15-01:45", "02:15-02:45")))
    spring = run(inside, clock("00:00:00", SPRING, NEW_YORK.timezone))
    assert spring.pieces == ((datetime(2026, 3, 8, 6, 15, tzinfo=UTC), spring.end),)
    assert spring.end == datetime(2026, 3, 8, 6, 45, tzinfo=UTC), "02:15 never came"
    autumn = run(inside, clock("00:00:00", AUTUMN, NEW_YORK.timezone))
    starts = [start for start, _ in autumn.pieces]
    assert starts == [datetime(2026, 11, 1, hour, 15, tzinfo=UTC) for hour in (5, 6, 7)]


def test_before_close_counts_from_the_last_close_that_takes_place() -> None:
    late = Hours("America/New_York", tuple(range(7)), spans("01:00-01:45", "02:15-02:45"))
    plan = run(timing(late, before_close=15), clock("00:00:00", SPRING, NEW_YORK.timezone))
    assert plan.end == datetime(2026, 3, 8, 6, 30, tzinfo=UTC)


def test_the_trading_day_is_that_of_the_exchange_and_not_of_utc() -> None:
    sydney = Hours("Australia/Sydney", WEEKDAYS, spans("10:00-16:00"))
    monday = clock("09:00:00", date(2026, 1, 5), "Australia/Sydney")
    assert monday.weekday() == 6, "still Sunday in UTC"
    assert run(timing(sydney), monday).start == monday + timedelta(hours=1)


def test_the_time_before_goes_back_into_the_trading_days_before() -> None:
    monday, friday = date(2026, 1, 5), date(2026, 1, 2)
    assert look_back(timing(), clock("09:05:00", monday), 30 * MINUTE) == (
        (clock("14:05:00", friday), clock("14:30:00", friday)),
        (clock("09:00:00", monday), clock("09:05:00", monday)),
    )
    assert look_back(timing(pauses=["10:00-10:15"]), clock("10:20:00"), 10 * MINUTE) == (
        (clock("09:55:00"), clock("10:00:00")),
        (clock("10:15:00"), clock("10:20:00")),
    )
    at = clock("09:05:00")
    assert look_back(timing(None, after=1), at, 30 * MINUTE) == ((at - 30 * MINUTE, at),)


def test_the_time_before_is_not_known_when_it_goes_back_further_than_the_caller() -> None:
    at, since = clock("10:00:00"), clock("09:30:00")
    assert look_back(timing(), at, 30 * MINUTE, since) is not None
    assert look_back(timing(), at, 30 * MINUTE, since + SECOND) is None
    assert look_back(timing(), at, timedelta(days=9000), since) is None
    assert look_back(timing(None, after=1), at, timedelta(days=999999), None) is None


@pytest.mark.parametrize(
    ("qty", "slice_", "slices", "step", "due"),
    [
        ("10", 4, 10, "1", "4"),
        ("10", 1, 3, "1", "3"),
        ("10", 2, 3, "1", "6"),
        ("10", 3, 3, "1", "10"),
        ("10.5", 3, 3, "1", "10.5"),
        ("1000", 1, 3, "100", "300"),
        ("0.3", 1, 3, "0.1", "0.1"),
        ("7", 1, 10, "1", "0"),
        ("1" + "0" * 40 + "3", 1, 3, "1", "3" * 40 + "4"),
    ],
)
def test_what_is_due_is_rounded_down_and_the_last_slice_is_the_whole_order(
    qty: str, slice_: int, slices: int, step: str, due: str
) -> None:
    assert due_qty(D(qty), slice_, slices, D(step)) == D(due)


def test_a_whole_number_of_steps_is_exact() -> None:
    assert str(times(D("0.0010"), 25)) == "0.0250"
    assert str(times(D("1E+2"), 3)) == "300"
    assert times(D("0.1"), 10**40 + 1) == D("1" + "0" * 39 + ".1")
    assert as_decimal(Fraction(D("0.125")) * 3) == D("0.375")
