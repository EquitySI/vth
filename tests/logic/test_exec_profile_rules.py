"""The rules of a run by an execution profile (Spec 43 section 3.22): ``EXP-R4`` to ``EXP-R9``. A failure
starts with the rule.

What may go out, when the hours are open and what is due is worked out here in whole numbers of units,
seconds and minutes, never by the code that is tested.
"""

from __future__ import annotations

import functools
import random
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, NamedTuple
from zoneinfo import ZoneInfo

from logic import profile_cases, saved
from logic.every import drawn, every
from logic.exec_cases import Case, Draws, often
from logic.limit_cases import exact
from logic.profile_cases import answer, draw_due, draw_rules, units
from vector_trading.connectors.models import Constraints, Quote, Side
from vector_trading.extensions.logic import steps
from vector_trading.extensions.logic.cases import Shape
from vector_trading.services.execution.algos.pace import follow
from vector_trading.services.execution.models import Wait
from vector_trading.services.execution.profiles.model import (
    Algorithm,
    ExecutionProfile,
    Hours,
    LatestEnd,
    Price,
    Size,
    Span,
    Timing,
    VolumeShare,
)
from vector_trading.services.execution.rules import Fill, Work, WorkOrder, largest
from vector_trading.services.execution.step_check import (
    Place,
    RefusedStep,
    Step,
    StepView,
    TakeBack,
    ask,
    check_step,
)
from vector_trading.services.execution.trading_clock import schedule

ALWAYS = -(10**9)  # a moment before every fill
SECOND, MINUTE = timedelta(seconds=1), timedelta(minutes=1)
ONE = Decimal(1)


def test_saved_profile_answers() -> None:
    """The real code answers as the proved model did (``proofs/lean/Profile``)."""
    for case, expected in saved.answers("profile"):
        got = answer(case)
        assert got == expected, f"{case}, expected {expected}, got {got}. {saved.ADVICE}"


# ---------------------------------------------------------------------- the amounts


def taken(row: list[Any], since: int) -> int:
    """What an order takes of a limit that began at ``since``."""
    qty, filled, fills, state, _ = row
    known = max(filled, sum(part for _, part in fills))
    before = sum(part for at, part in fills if at < since)
    may_still_fill = 0 if state == "settled" else max(0, qty - known)
    return known - before + may_still_fill


def kept(case: Case, qty: int) -> dict[str, bool]:
    """Which rules an order of ``qty`` keeps, in products of whole numbers."""
    orders, scale = case["orders"], case["scale"]
    since = case["now"] - (case["now"] - case["start"]) % case["pace"]
    in_slice = [(taken(row, since), row[4]) for row in orders]
    kept = {
        "EXP-R4": sum(taken(row, ALWAYS) for row in orders) + qty <= case["qty"],
        "EXP-R5": (sum(part for part, _ in in_slice) + qty) * scale <= case["share"] * case["qty"],
        "venue": case["most"] == 0 or qty <= case["most"],
    }
    if case["value"] is not None:
        price = max(case["limit"], case["bid"]) if case["side"] == "SELL" else case["limit"]
        worth = sum(part * (one or 0) for part, one in in_slice) + qty * price
        known = all(one is not None for part, one in in_slice if part)
        kept["EXP-R5"] &= known and worth <= case["value"]
    if case["volume"] is not None:
        share, over, bars = case["volume"]
        first = case["now"] - over
        volume = sum(part for end, part in bars if first <= end - 60 and end <= case["now"])
        used = sum(taken(row, first) for row in orders)
        kept["EXP-R6"] = (used + qty) * scale <= share * volume
    return kept


def next_larger(case: Case, got: int) -> int:
    """The next order that the venue would take."""
    step = case["step"]
    return got + step if got else step * max(1, -(-case["least"] // step))


def holds(rule: str, case: Case) -> None:
    """The order of now keeps ``rule``, and it is the largest: one more step breaks some rule."""
    got = answer(case)["qty"]
    if got:
        assert kept(case, got).get(rule, True), f"{rule}: {case}: {got} may go out"
        assert got % case["step"] == 0 and got >= case["least"], f"{rule}: {case}: {got}"
    more = next_larger(case, got)
    said = f"{rule}: {case}: {more} keeps every rule, and only {got} may go out"
    assert not all(kept(case, more).values()), said


RULES: Case = {
    "kind": "profile_rules", "q": 0, "p": 0, "scale": 10, "now": 660, "start": 0, "pace": 60,
    "side": "BUY", "limit": 100, "bid": 99, "qty": 10, "step": 1, "share": 10, "value": None,
    "volume": None, "least": 1, "most": 0, "orders": [],
}  # fmt: skip
#: filled 6, open 2, unknown 1: an order of 1.
R4_CASE = RULES | {
    "orders": [
        [6, 6, [[0, 6]], "settled", 100],
        [2, 0, [], "open", 100],
        [1, 0, [], "unknown", 100],
    ]
}
#: The largest slice is 2, 1 is filled and the rest was taken back: one more of 1.
R5_CASE = RULES | {"share": 2, "orders": [[2, 1, [[660, 1]], "settled", 100]]}
#: 1 is filled and nobody knows the value of it: nothing may go out below a value.
NO_VALUE = RULES | {"value": 1000, "orders": [[1, 1, [[660, 1]], "settled", None]]}
#: Long after the last slice: what was filled some intervals ago takes no room now.
LATE = RULES | {
    "now": 727, "start": 195, "pace": 7, "share": 9, "qty": 10,
    "orders": [[1, 1, [[428, 1]], "settled", 100]],
}  # fmt: skip
#: 20,000 in 30 minutes, 0.03 of it, 400 filled there: an order of 200.
R6_CASE = RULES | {
    "now": 3600, "scale": 100, "share": 100, "qty": 5000, "step": 100, "least": 100,
    "volume": [3, 1800, [[60 * minute, 1000] for minute in range(41, 61)]],
    "orders": [[400, 400, [[2400, 400]], "settled", 100]],
}  # fmt: skip


def test_the_examples_of_the_rules() -> None:
    assert answer(R4_CASE) == {"outcome": "some by order", "qty": 1}, "EXP-R4"
    assert answer(R5_CASE) == {"outcome": "some by slice", "qty": 1}, "EXP-R5"
    assert answer(NO_VALUE) == {"outcome": "none by slice", "qty": 0}, "EXP-R5"
    assert answer(LATE) == {"outcome": "some by order", "qty": 9}, "EXP-R5"
    assert answer(R6_CASE) == {"outcome": "some by volume", "qty": 200}, "EXP-R6"


@every(drawn(draw_rules, size=160), R4_CASE)
def test_exp_r4_all_orders_together_are_never_more_than_the_order(case: Case) -> None:
    holds("EXP-R4", case)


@every(drawn(draw_rules, size=160), R5_CASE, NO_VALUE, LATE)
def test_exp_r5_the_orders_of_an_interval_are_at_most_the_largest_slice(case: Case) -> None:
    holds("EXP-R5", case)


@every(drawn(draw_rules, size=160), R6_CASE)
def test_exp_r6_the_run_is_at_most_a_share_of_the_volume_of_the_closed_bars(case: Case) -> None:
    holds("EXP-R6", case)


# ---------------------------------------------------------------------- a whole run


def one_run(rng: Draws) -> Case:
    pace = rng.choice((5, 60))
    return {
        "pace": pace,
        "qty": rng.randint(1, 60),
        "share": rng.choice((1, 2, 5, 10)),
        "looks": [
            {
                "later": rng.choice((0, 1, pace // 2, pace, rng.randint(0, 3 * pace))),
                "ask": rng.choice((100, 100, 50)),
                "fills": rng.randint(0, 100),
                "then": rng.choice(("settled", "settled", "open", "unknown")),
                "reads": rng.choice((True, False)),
            }
            for _ in range(12)
        ],
    }


@every(drawn(one_run), parts=2)
def test_exp_r5_no_interval_of_a_run_ever_holds_more_than_the_largest_slice(case: Case) -> None:
    """Orders go out one after the other, are filled in part, taken back or lost, and the late fill of
    an order that rested over the start of an interval counts in it."""
    pace, qty = case["pace"], case["qty"]
    shared = RULES | {"pace": pace, "qty": qty, "share": case["share"]}
    profile, plan = profile_cases.profile_of(shared), None
    plan = schedule(profile.timing, profile_cases.moment(0))
    assert plan is not None
    now, orders = 0, []
    for look in case["looks"]:
        now += look["later"]
        for order in orders:  # what rested may fill now, all of it at the worst
            if order[3] != "settled" and look["reads"]:
                part = (order[0] - order[1]) * look["fills"] // 100
                order[1] += part
                order[2].append([now, part])
                order[3] = "settled" if order[3] == "unknown" else look["then"]
        work = profile_cases.work_of(shared | {"now": now, "orders": orders})
        most = units(largest(profile, plan, work, Decimal(100)).qty, 0)
        part = most * look["ask"] // 100
        if part:
            done = part * look["fills"] // 100
            orders.append([part, done, [[now, done]], look["then"], 100])
        start = now - now % pace
        here = sum(taken(row, start) for row in orders)
        assert here * 10 <= case["share"] * qty, f"EXP-R5: {case}: {here} in one interval"
    for start in range(0, now + 1, pace):
        fills = [part for row in orders for at, part in row[2] if start <= at < start + pace]
        assert sum(fills) * 10 <= case["share"] * qty, f"EXP-R5: {case}: {sum(fills)} at {start}"
    assert sum(row[1] for row in orders) <= qty, f"EXP-R4: {case}"


# ---------------------------------------------------------------------- the hours


ZONES = ("Asia/Ho_Chi_Minh", "America/New_York", "Europe/London", "Australia/Lord_Howe", "UTC")
#: Days without a clock change, and the days of one in those zones.
DAYS = (
    date(2026, 1, 5), date(2026, 7, 10), date(2026, 3, 8), date(2026, 11, 1),
    date(2026, 3, 29), date(2026, 10, 25), date(2026, 4, 5), date(2026, 10, 4),
)  # fmt: skip


class Week(NamedTuple):
    """The hours of a profile in minutes of the day."""

    zone: str
    days: tuple[int, ...]
    sessions: tuple[tuple[int, int], ...]
    pauses: tuple[tuple[int, int], ...]

    def timing(self, **changes: Any) -> Timing:
        hours = Hours(self.zone, self.days, tuple(Span(*part) for part in self.sessions))
        timing = Timing(
            hours=hours,
            window=10 * MINUTE,
            pace=MINUTE,
            latest_end=LatestEnd(None, None),
            pauses=tuple(Span(*part) for part in self.pauses),
            at_end="cancel",
            last_order_before=None,
        )
        return replace(timing, **changes)


@functools.lru_cache(maxsize=256)
def _quarters(zone: str, day: date) -> tuple[tuple[int, int], ...]:
    """Each quarter of an hour in which the clock of ``zone`` shows ``day``: its Unix minute, and the
    minute of the day that the clock shows then. No clock changes inside one."""
    first = datetime(day.year, day.month, day.day, tzinfo=UTC) - timedelta(hours=16)
    found = []
    for number in range(4 * 56):
        at = first + number * 15 * MINUTE
        shown = at.astimezone(ZoneInfo(zone))
        if shown.date() == day:
            found.append((int(at.timestamp()) // 60, shown.hour * 60 + shown.minute))
    return tuple(found)


@functools.lru_cache(maxsize=1024)
def open_minutes(week: Week, day: date) -> tuple[tuple[int, bool], ...]:
    """The Unix minutes of a day that lie in a session, each with whether it is in a pause."""
    if day.weekday() not in week.days:
        return ()
    return tuple(
        (start + more, any(a <= shown + more < b for a, b in week.pauses))
        for start, shown in _quarters(week.zone, day)
        for more in range(15)
        if any(a <= shown + more < b for a, b in week.sessions)
    )


def week(rng: Draws) -> Week:
    edges = sorted({rng.randint(0, 1440 // 30) * 30 for _ in range(rng.choice((2, 2, 4)))})
    if len(edges) % 2:
        edges.append(1440 if edges[-1] < 1440 else 0)
    sessions = tuple((a, b) for a, b in zip(sorted(edges)[::2], sorted(edges)[1::2], strict=True))
    sessions = tuple(part for part in sessions if part[0] < part[1]) or ((540, 690), (780, 870))
    pauses = []
    if often(rng, 50):
        first, last = rng.choice(sessions)
        begins = rng.randint(first, last - 1)
        pauses.append((begins, rng.randint(begins + 1, last)))
    days = tuple(range(7)) if often(rng, 70) else (0, 1, 2, 3, 4)
    return Week(rng.choice(ZONES), days, sessions, tuple(pauses))


def day_of_a_run(rng: Draws) -> Case:
    hours, day = week(rng), rng.choice(DAYS)
    quarters = _quarters(hours.zone, day)
    first, last = quarters[0][0] * 60, quarters[-1][0] * 60 + 900
    edges = [60 * minute for minute, _ in open_minutes(hours, day)] or [first]
    near = [rng.choice(edges) + rng.choice((-1, 0, 1, 59, 60, 61)) for _ in range(5)]
    decided = rng.choice((near[0], first, rng.randint(first, last - 1)))
    return {
        "week": hours,
        "day": day,
        "decided": min(max(decided, first), last - 1),
        "after": rng.choice((None, 300, rng.randint(1, 30_000))),
        "before": rng.choice((None, 0, 300, rng.randint(0, 20_000))),
        "looks": [*near[1:], rng.randint(first, last), last + rng.randint(0, 90_000)],
    }


def moment(seconds: int) -> datetime:
    return datetime.fromtimestamp(seconds, UTC)


class Clock:
    """When an order of a case may go out, minute by minute."""

    def __init__(self, case: Case) -> None:
        minutes = open_minutes(case["week"], case["day"])
        self.decided, self.after = case["decided"], case["after"]
        self.open = [60 * minute for minute, pause in minutes if not pause]
        self.held = set(self.open)
        self.end = 60 * (minutes[-1][0] + 1) - (case["before"] or 0) if minutes else 0

    def worked(self, at: int) -> int:
        """The trading seconds from the decision to ``at``."""
        return sum(
            max(0, min(at, minute + 60) - max(self.decided, minute))
            for minute in self.open
            if minute < at and minute + 60 > self.decided
        )

    def opens(self, at: int) -> bool:
        if at < self.decided or at >= self.end or at - at % 60 not in self.held:
            return False
        return self.after is None or self.worked(at) < self.after


def quiet_profile(timing: Timing, **size: Any) -> ExecutionProfile:
    """A profile whose only rule is ``timing``, and what a test sets."""
    whole = Size(share_of_order=ONE, value=None, volume_share=None)
    return ExecutionProfile(
        "case", "1.0.0", "A case", "A case.", Algorithm("twap", "2", {}), timing,
        Price("passive", 20 * SECOND, 1), replace(whole, **size), 3 * SECOND, {},
    )  # fmt: skip


HPG = Constraints("HPG", ONE, ONE, ONE, Decimal(0), Decimal(0))


def quiet_work(at: datetime, *orders: WorkOrder, **changes: Any) -> Work:
    quote = Quote("HPG", Decimal(99), Decimal(100), ONE, ONE, at)
    return replace(Work(at, Side.BUY, Decimal(1000), None, HPG, quote, orders), **changes)


def case_timing(case: Case) -> Timing:
    ends = [None if case[name] is None else case[name] * SECOND for name in ("after", "before")]
    return case["week"].timing(latest_end=LatestEnd(*ends))


HANOI = Week("Asia/Ho_Chi_Minh", (0, 1, 2, 3, 4), ((540, 690), (780, 870)), ())
R7_DAY = date(2026, 1, 5)
R7_NINE = int(datetime(2026, 1, 5, 2, tzinfo=UTC).timestamp())
#: Last close 14:30, ``before_close`` 5m: 14:24:59 and not 14:25:00, nor 12:00:00.
R7_CASE = {
    "week": HANOI, "day": R7_DAY, "decided": R7_NINE, "after": None, "before": 300,
    "looks": [R7_NINE + 19_499, R7_NINE + 19_500, R7_NINE + 10_800],
}  # fmt: skip


def test_the_example_of_exp_r7() -> None:
    clock = Clock(R7_CASE)
    assert [clock.opens(at) for at in R7_CASE["looks"]] == [True, False, False]


@every(drawn(day_of_a_run), R7_CASE, parts=2)
def test_exp_r7_an_order_goes_out_exactly_when_the_hours_are_open(case: Case) -> None:
    clock, timing = Clock(case), case_timing(case)
    plan = schedule(timing, moment(case["decided"]))
    if plan is None:
        late = [at for at in case["looks"] if clock.opens(at)]
        assert not late, f"EXP-R7: {case}: no run, though an order could go out at {late}"
        return
    profile = quiet_profile(timing)
    for at in case["looks"]:
        allowed = largest(profile, plan, quiet_work(moment(at)), Decimal(100))
        said = f"EXP-R7: {case}: {allowed} at {moment(at)}, open: {clock.opens(at)}"
        assert (allowed.qty == 1000) == clock.opens(at), said
        assert (allowed.qty == 0) == (allowed.rule.startswith("timing.")), said
        if at >= case["decided"]:
            assert plan.elapsed(moment(at)) >= timedelta(0), said
            if clock.opens(at):
                assert plan.elapsed(moment(at)) == clock.worked(at) * SECOND, f"EXP-R8: {said}"


class Sleeper:
    """An algorithm that lets its orders rest whatever happens, and places what it likes."""

    def __init__(self, step: Step | None = None) -> None:
        self.step = step

    def next_step(self, view: StepView) -> Step:
        return self.step or Wait(view.wait_limit)


@every(drawn(day_of_a_run), R7_CASE, parts=2)
def test_exp_r7_own_orders_are_taken_back_a_second_before(case: Case) -> None:
    """Whatever the algorithm answers: no order rests in the last second, and no wait of a step goes
    past the moment at which it is taken back."""
    clock, timing = Clock(case), case_timing(case)
    plan = schedule(timing, moment(case["decided"]))
    if plan is None:
        return
    profile = quiet_profile(timing)
    for at in case["looks"]:
        if at < case["decided"]:
            continue
        now = moment(at)
        rests = clock.opens(at) and clock.opens(at + 1)
        order = WorkOrder("run-1", now, ONE, Decimal(99), Decimal(99), "open")
        step: Any = ask(Sleeper(), profile, plan, quiet_work(now, order))  # type: ignore[arg-type]
        said = f"EXP-R7: {case}: {step} at {now}, may rest: {rests}"
        if not rests:
            assert step == TakeBack("run-1"), said
        else:
            until = int(step.until.timestamp())
            assert at < until and all(clock.opens(one) for one in (at, until)), said
            assert until - at == 1 or clock.opens(until - 1), said
            assert not clock.opens(until + 1), f"{said}: it is the last second"
        passive = check_step(profile, plan, quiet_work(now), Place(ONE, Decimal(99), cross=False))
        assert isinstance(passive, Place) == rests, f"EXP-R7: {case}: {passive} at {now}"
        cross = check_step(profile, plan, quiet_work(now), Place(ONE, Decimal(100), cross=True))
        assert isinstance(cross, Place) == clock.opens(at), f"EXP-R7: {case}: {cross} at {now}"


# ---------------------------------------------------------------------- the volume over a day


def volume_case(rng: Draws) -> Case:
    hours = replace_days(week(rng))
    minutes = open_minutes(hours, R7_DAY)
    minutes = tuple(minute for minute, pause in minutes if not pause)
    if not minutes:
        hours, minutes = HANOI, tuple(minute for minute, _ in open_minutes(HANOI, R7_DAY))
    return {
        "week": hours,
        "at": 60 * rng.choice((*minutes[:3], *minutes)) + rng.choice((0, 0, 1, 30, 59)),
        "over": rng.choice((60, 90, 300, 1800, 7200)),
        "share": rng.choice((1, 3, 10, 100)),
        "missing": rng.randint(2, 9),
        "seed": rng.randint(1, 10**6),
        "late": rng.choice((0, 0, 0, 1)),
    }


def replace_days(hours: Week) -> Week:
    return hours._replace(days=(0, 1, 2, 3, 4), zone=ZONES[0])


def back(case: Case) -> tuple[list[int], int]:
    """The whole open minutes in the last ``over`` of trading time, and when that time began."""
    at, left, whole = case["at"], case["over"], []
    for days in range(400):
        day = R7_DAY - timedelta(days=days)
        for minute, pause in reversed(open_minutes(case["week"], day)):
            first = 60 * minute
            if pause or first >= at:
                continue
            here = min(60, at - first)
            if left <= here:
                return ([*whole, minute] if left == 60 else whole), first + here - left
            whole += [minute] if here == 60 else []
            left -= here
    raise AssertionError("no trading time")


NIGHT = {
    "week": HANOI, "at": R7_NINE + 300, "over": 1800, "share": 100, "missing": 7, "seed": 3, "late": 0,
}  # fmt: skip


@every(drawn(volume_case), NIGHT)
def test_exp_r6_the_time_is_trading_time_and_goes_back_over_the_night(case: Case) -> None:
    whole, began = back(case)
    seed, missing = case["seed"], case["missing"]
    first, last = whole[-1] if whole else began // 60, case["at"] // 60

    def volume(minute: int) -> int | None:
        return None if minute % missing == 0 else minute * seed % 997

    nearby = {*range(first - 3, first + 3), *range(last - 3, last + 3), *whole}
    bars = [(60 * (minute + 1), volume(minute)) for minute in sorted(nearby)]
    work = quiet_work(
        moment(case["at"]),
        qty=Decimal(10**9),
        bars=tuple((moment(end), ONE, Decimal(part)) for end, part in bars if part is not None),
        bars_since=moment(began + case["late"]),
    )
    timing = case["week"].timing()
    share = VolumeShare(Decimal(case["share"]) / 100, case["over"] * SECOND)
    plan = schedule(timing, work.at)
    assert plan is not None
    allowed = largest(quiet_profile(timing, volume_share=share), plan, work, Decimal(100))
    expected = sum(volume(minute) or 0 for minute in whole) * case["share"] // 100
    if case["late"]:
        expected = 0  # the bars are not known from the start of the time on
    said = f"EXP-R6: {case}: {allowed}, expected {expected} of {len(whole)} minutes"
    assert (allowed.qty, allowed.rule) == (expected, "size.volume_share"), said


# ---------------------------------------------------------------------- what is due


def due_pair(rng: Draws) -> Case:
    return draw_due(rng) | {"later": rng.choice((0, 1, 60, rng.randint(0, 10_000)))}


#: The example of the issue: 4 of 10 at 11:29:30 and 5 at 13:00:00.
R8_CASE = {
    "kind": "profile_due", "q": 0, "pieces": [[0, 240], [5640, 6480]], "pace": 60, "slices": 10,
    "qty": 10, "step": 1, "now": 210, "later": 5430,
}  # fmt: skip


@every(drawn(due_pair), R8_CASE)
def test_exp_r8_what_is_due_never_falls_and_ends_with_the_whole_order(case: Case) -> None:
    now, later = answer(case), answer(case | {"now": case["now"] + case["later"]})
    for got, at in ((now, case["now"]), (later, case["now"] + case["later"])):
        worked = sum(max(0, min(at, end) - start) for start, end in case["pieces"])
        slice_ = min(case["slices"], worked // case["pace"] + 1)
        steps_ = case["qty"] * slice_ // (case["slices"] * case["step"])
        due = case["qty"] if slice_ == case["slices"] else steps_ * case["step"]
        assert (got["slice"], got["due"]) == (slice_, due), f"EXP-R8: {case}: {got}, expected {due}"
    assert now["due"] <= later["due"], f"EXP-R8: {case}: {now}, then {later}"


class EvenPace:
    def next_step(self, view: StepView) -> Step:
        return follow(view)


SHAPE = Shape("twap", {})


class Look(NamedTuple):
    """One look of a drawn run: when, and what became of the orders before it."""

    run: steps.Run
    at: datetime
    orders: tuple[WorkOrder, ...]
    qty: Decimal


def look(rng: Draws) -> Look:
    run = steps.run_case(rng, SHAPE, 1, smooth=False)
    edges = [time for piece in run.plan.pieces for time in piece]
    span = (run.plan.end - run.plan.start) // SECOND
    at = rng.choice((*edges, run.plan.start + rng.randint(0, span) * SECOND))
    step = run.work.constraints.step_size
    total = run.work.qty / step
    orders = []
    for number in range(rng.randint(0, 3)):
        part = step * rng.randint(0, int(total))
        before = run.plan.start + (at - run.plan.start) * rng.randint(0, 10) / 10
        state = rng.choice(("settled", "settled", "settled", "open", "unknown"))
        price = run.work.quote.bid if run.work.quote else ONE
        done = part if state == "settled" else step * rng.randint(0, int(part / step))
        fills = (Fill(before, done),) if done else ()
        orders.append(
            WorkOrder(f"run-{number}", before, part, price, price, state, done, fills)  # type: ignore[arg-type]
        )
    qty = run.work.qty if rng.randint(0, 5) else step * rng.randint(1, 50)
    return Look(run, at, tuple(orders), qty)


def _can_fill(order: WorkOrder) -> bool:
    """An open order, or one without a known result that is not wholly filled."""
    return order.state == "open" or (order.state == "unknown" and order.filled < order.qty)


@every(drawn(look, size=128), parts=2)
def test_exp_r8_the_order_is_what_is_missing_and_never_more_than_the_largest_slice(
    case: Look,
) -> None:
    """After a break, after a time without data and with any position: the order of the pace is at most
    what is due less what is filled, open or unknown, and at most the largest slice."""
    run, plan = case.run, case.run.plan
    assert run.work.quote is not None
    quote = replace(run.work.quote, at=case.at)
    work = replace(run.work, at=case.at, orders=case.orders, qty=case.qty, quote=quote)
    step: Any = ask(EvenPace(), run.profile, plan, work)  # type: ignore[arg-type]
    said = f"EXP-R8: {run.about()} of {case.qty} at {case.at} with {case.orders}: {step}"
    assert not isinstance(step, RefusedStep), said
    if not isinstance(step, Place):
        return
    size = work.constraints.step_size
    whole = int(case.qty / size)
    worked = sum(
        (min(end, case.at) - start for start, end in plan.pieces if start < case.at), timedelta(0)
    )
    slice_ = min(plan.slices, worked // plan.pace + 1)
    due = whole if slice_ == plan.slices else whole * slice_ // plan.slices
    filled = sum((order.filled for order in case.orders), Decimal(0))
    assert not any(_can_fill(order) for order in case.orders), f"{said}: one can still fill"
    assert step.qty + filled <= size * due, f"{said}: {size * due} is due"
    assert step.qty <= run.profile.size.share_of_order * case.qty, said


# ---------------------------------------------------------------------- the quote


def quote_case(rng: Draws) -> Case:
    most = rng.choice((500, 1000, 2000, 5000, 60_000))
    edge = rng.choice((most, 5000))
    age = rng.choice((edge * 1000, edge * 1000 + 1, edge * 1000 - 1, rng.randint(0, 10**7)))
    bid = rng.randint(0, 5)
    return {
        "most": most,
        "age": age * rng.choice((1, 1, 1, -1)),
        "bid": bid,
        "ask": bid + rng.choice((1, 1, 1, 0, -1)),
        "symbol": rng.choice(("HPG", "HPG", "HPG", "HPG", "FPT")),
    }


#: 2 s: 1.9 s old and not 2.1 s, which the service alone would take.
R9_CASE = {"most": 2000, "age": 1_900_000, "bid": 5, "ask": 6, "symbol": "HPG"}


@every(drawn(quote_case), R9_CASE, R9_CASE | {"age": 2_100_000})
def test_exp_r9_an_order_goes_out_only_on_a_quote_that_is_not_too_old(case: Case) -> None:
    at = moment(R7_NINE)
    read = at - timedelta(microseconds=case["age"])
    quote = Quote(case["symbol"], exact(case["bid"], 0), exact(case["ask"], 0), ONE, ONE, read)
    good = case["symbol"] == "HPG" and 0 < case["bid"] < case["ask"]
    good = good and abs(case["age"]) <= 1000 * min(case["most"], 5000)
    timing = HANOI.timing()
    profile = replace(quiet_profile(timing), max_quote_age=timedelta(milliseconds=case["most"]))
    plan = schedule(timing, at)
    assert plan is not None
    work = quiet_work(at, quote=quote)
    allowed = largest(profile, plan, work, Decimal(6))
    said = f"EXP-R9: {case}: {allowed}, expected {'an order' if good else 'none'}"
    assert (allowed.qty > 0) == good, said
    assert good or allowed.rule == "data.max_quote_age", said
    step = check_step(profile, plan, work, Place(ONE, Decimal(6), cross=True))
    assert isinstance(step, Place) == good, f"EXP-R9: {case}: {step}"
    none = largest(profile, plan, replace(work, quote=None), Decimal(6))
    assert none.qty == 0, f"EXP-R9: {none} without a quote"


def test_the_drawn_cases_are_of_every_sort() -> None:
    """A generator that lost a sort of case would let a rule pass on nothing."""

    rng = random.Random(11)  # noqa: S311 - cases, no secret
    found = [answer(draw_rules(rng))["outcome"] for _ in range(3000)]
    for word in ("order", "slice", "volume", "venue"):
        assert found.count(f"some by {word}") > 40, word
    opens = []
    for _ in range(400):
        case = day_of_a_run(rng)
        opens += [Clock(case).opens(at) for at in case["looks"]]
    assert 200 < sum(opens) < len(opens) - 200
    looks = [look(rng) for _ in range(600)]
    placed = [one for one in looks if isinstance(_step_of(one), Place)]
    assert len(placed) > 60


def _step_of(case: Look) -> Any:
    assert case.run.work.quote is not None
    quote = replace(case.run.work.quote, at=case.at)
    work = replace(case.run.work, at=case.at, orders=case.orders, qty=case.qty, quote=quote)
    return ask(EvenPace(), case.run.profile, case.run.plan, work)  # type: ignore[arg-type]
