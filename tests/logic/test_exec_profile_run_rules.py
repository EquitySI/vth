"""The rules of a whole run by an execution profile (Spec 43 section 3.24) on the real code: ``EXP-R2``,
``EXP-R3``, ``EXP-R10``, ``EXP-R15``, ``EXP-R16`` and ``EXP-R18`` to ``EXP-R22``, and ``EXP-R4`` to ``EXP-R9``
again for every order that reached the venue. A failure starts with the rule.

The venue of ``profile_world`` keeps the truth, and only the truth is checked: what it got, when, and what
it filled. What is due and what may go out is worked out here, never by the code that is tested.
"""

from __future__ import annotations

import itertools
import json
import math
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from typing import Any

import pytest
from hypothesis import Phase
from hypothesis import strategies as st

from logic import builtin_orders
from logic.every import AT_ONCE, CASES, drawn, examples_of
from logic.exec_cases import Draws, often
from logic.profile_world import (
    ACCOUNT,
    FILLS_AT_ONCE,
    PROFILE,
    SHORT,
    START,
    START_STORIES,
    STORIES,
    Command,
    Together,
    World,
    quick,
    record,
    record_start,
    together,
)
from logic.saved import ADVICE, FOLDER
from vector_trading.connectors.models import Side
from vector_trading.services.execution import profile_choice, profile_report
from vector_trading.services.execution.errors import (
    ExecutionError,
    ExecutionParentConflict,
    ExecutionRuleData,
)
from vector_trading.services.execution.profile_choice import Pick
from vector_trading.services.execution.profile_run import ProfileRun
from vector_trading.services.execution.profiles import store

SECOND, MINUTE = timedelta(seconds=1), timedelta(minutes=1)
#: The write of a run without an answer is read for at most this long, and one look more.
AT_MOST = timedelta(seconds=90 + 15 + 6)
SEND_FATES = ("no answer", "late", "lost", "says unknown", "cap", "orders cap", "run cap", "old touch",
              "busy", "slow")  # fmt: skip
CANCEL_FATES = ("no answer", "late", "lost", "busy", "slow")
DEATHS = (
    ("submit", "dies"), ("submit", "dies after line"), ("submit", "dies after"), ("cancel", "dies"),
    ("cancel", "dies after"), ("row", "dies"), ("row", "dies after"), ("read", "dies"),
    ("quote", "dies"),
)  # fmt: skip


def seconds(text: str) -> int:
    return int(text[:-1]) * {"s": 1, "m": 60, "h": 3600}[text[-1]]


# ---------------------------------------------------------------------- the stories


def draw(rng: Draws, *, calm: bool = False, crashes: bool = False) -> dict[str, Any]:
    """One order with its profile and what goes wrong: the arguments of a ``World``."""
    slices, pace, kept = rng.randint(1, 5), rng.choice((60, 20, 5)), rng.choice((60, 20, 5))
    after = slices * pace + kept + rng.choice((0, 5, 30))
    at_end = rng.choice(("last-order", "cancel", "leave"))
    rests = often(rng, 65)
    changes = {
        "window": f"{slices * pace}s",
        "pace": f"{pace}s",
        "after": f"{after}s",
        "at_end": at_end,
        "last_order_before": f"{kept}s" if at_end == "last-order" else "none",
        "first": "passive" if rests else "cross",
        "rest_for": f"{min(pace, rng.choice((20, 5, 2)))}s" if rests else "none",
        "cross_when_behind": str(rng.randint(1, 3)) if rests and often(rng, 60) else "none",
        "share": str(Decimal(rng.randint(-(-10 // slices), 10)) / 10),
        "value": rng.choice(("none", "none", "300", "1000")),
        "age": rng.choice(("3s", "1s")),
        "volume_share": "{share: 0.1, over: 5m}" if often(rng, 30) else "none",
    }
    plan: dict[tuple[str, int], str] = {}
    if not calm:
        for _ in range(rng.randint(0, 4)):
            plan["submit", rng.randint(1, 8)] = rng.choice(SEND_FATES)
        for _ in range(rng.randint(0, 3)):
            plan["cancel", rng.randint(1, 6)] = rng.choice(CANCEL_FATES)
        for _ in range(rng.randint(0, 3)):
            plan[rng.choice(("read", "fills", "quote", "find")), rng.randint(2, 30)] = "down"
        for _ in range(rng.randint(0, 2)):
            plan["fills", rng.randint(1, 20)] = "twice"
    for _ in range(rng.randint(1, 3) if crashes else 0):
        port, how = rng.choice(DEATHS)
        plan[port, rng.randint(1, 20)] = how
    finds, hole = often(rng, 50), rng.randint(10, after + 10)
    return {
        "plan": plan,
        "changes": changes,
        "qty": Decimal(rng.choice((10, 12, 50, 97))),
        "side": rng.choice((Side.BUY, Side.SELL)),
        "seed": rng.randint(0, 10**6),
        "resting": rng.choice(("drawn", "drawn", "none", "all")),
        "crossing": rng.choice(("all", "all", "drawn")),
        "finds": finds,
        "named": finds and often(rng, 50),
        "no_quote": ((hole, hole + rng.choice((3, 20, 70))),) if often(rng, 30) else (),
        "latency": rng.choice((0.0, 0.0, 0.2)),
        "minute_volume": rng.choice((Decimal(1000), Decimal(40), Decimal(0))),
    }


def draw_breaks(rng: Draws) -> dict[str, Any]:
    """The same with a break between two sessions and a pause, both inside the run most often."""
    story = draw(rng)
    length = seconds(story["changes"]["after"])
    first, second = rng.randint(1, max(1, length // 60)), rng.randint(1, 3)
    opens = first + second
    pause = opens + rng.randint(1, 3)
    clock = [f"09:{minute:02}" for minute in (0, first, opens, pause, pause + 1)]
    hours = f'["{clock[0]}-{clock[1]}", "{clock[2]}-10:00"]'
    return story | {
        "changes": story["changes"] | {
            "hours": f"{{timezone: UTC, days: [mon], sessions: {hours}}}",
            "pauses": f'["{clock[3]}-{clock[4]}"]',
            "volume_share": "none",
        },
        "closed": ((60 * first, 60 * opens), (60 * pause, 60 * pause + 60)),
    }  # fmt: skip


def fixed(plan: Mapping[tuple[str, int], str] | None = None, **more: Any) -> dict[str, Any]:
    """A story that always runs: 10 in three slices of ten seconds, nothing fills at rest."""
    return {
        "changes": {**PROFILE, **SHORT},
        "plan": plan or {},
        "resting": "none",
        "latency": 0.0,
        **more,
    }


#: The example of ``EXP-R10``: the cancel has no answer, and a fill is read 20 s later.
LATE = fixed({("cancel", 1): "late"}, finds=True, named=True)
#: An order that filled in part is still open when the last order is due, for want of a quote until then.
STILL_OPEN = fixed(
    changes={
        **PROFILE, **SHORT, "pace": "20s", "after": "130s", "last_order_before": "60s", "first": "cross",
        "rest_for": "none", "share": "0.8", "value": "300",
    },
    crossing="drawn",
    no_quote=((29, 99),),
)  # fmt: skip
#: The same order over a break from 20 s to 40 s: what rests is taken back before it.
BREAK = fixed(
    changes={
        **PROFILE, **SHORT, "pace": "60s", "window": "180s", "after": "300s", "rest_for": "60s",
        "hours": '{timezone: UTC, days: [mon], sessions: ["09:00-09:01", "09:02-10:00"]}',
        "pauses": '["09:03-09:04"]',
    },
    closed=((60, 120), (180, 240)),
)  # fmt: skip


#: Every order crosses and is answered as filled, and the list of fills is behind that of the open orders.
BEHIND = fixed(
    changes={**PROFILE, **FILLS_AT_ONCE, "window": "10s", "after": "300s", "share": "1"}, lag=5.0
)
#: One that is asked for anew every five seconds: the second before the break is between two looks.
OFTEN = {**BREAK, "changes": {**BREAK["changes"], "rest_for": "5s", "cross_when_behind": "none"}}
#: One slice of a minute of crossing orders, each filled in part, over a break from 09:01.
CROSSING = {
    **PROFILE, **SHORT, "window": "60s", "pace": "60s", "last_order_before": "none", "first": "cross",
    "rest_for": "none", "cross_when_behind": "none", "share": "1",
    "hours": '{timezone: UTC, days: [mon], sessions: ["09:00-09:01", "09:02-10:00"]}',
}  # fmt: skip
#: The first send is slow, so a later order goes out 0.8 s before the break and every call of the venue
#: takes 0.2 s: a read before its cancel would carry the cancel into the break.
LAST_SECOND = fixed(
    {("submit", 1): "slow"}, changes={**CROSSING, "after": "80s", "at_end": "leave"},
    closed=((60, 120),), crossing="drawn", latency=0.2, seed=2, qty=Decimal(97), side=Side.SELL,
)  # fmt: skip
#: A look has four turns. Here the fourth, in the last second before the break, sends an order, and the
#: next look is 2 s later.
LAST_TURN = fixed(
    {("submit", 4): "slow", ("submit", 5): "old touch", ("submit", 6): "slow", ("cancel", 1): "busy"},
    changes={**CROSSING, "after": "65s", "at_end": "cancel"},
    closed=((60, 120),), crossing="drawn", seed=2, qty=Decimal(97), side=Side.SELL,
)  # fmt: skip
#: Every order crosses, and the venue tells each fill of one look twice.
TWICE = fixed(
    {("fills", 4): "twice"}, changes={**PROFILE, **SHORT, "first": "cross", "rest_for": "none"},
)  # fmt: skip


def stories(**kind: bool) -> Any:
    return drawn(lambda rng: draw(rng, **kind), size=96)


def draw_behind(rng: Draws) -> dict[str, Any]:
    """Half of the stories have a list of fills that is behind the list of open orders. Then every order that
    crosses fills whole, so its answer is FILLED, and no order that rests fills in part: a late fill of an order
    that was canceled or expired in part is not covered (Spec 44 section 13)."""
    story = draw(rng)
    if often(rng, 50):
        behind = {
            "lag": rng.choice((5.0, 30.0)),
            "crossing": "all",
            "resting": rng.choice(("none", "all")),
        }
        story |= behind
    return story


def whole_runs(stories: Any, *fixed: dict[str, Any]) -> Callable[[Callable[[Any], None]], Callable]:
    """``every``, but a story that fails is told as it was drawn: to look for a smaller one takes
    minutes, and the message has all of it."""

    def decorate(test: Callable[[Any], None]) -> Callable:
        count = math.ceil(CASES / AT_ONCE)
        return examples_of(test, stories, fixed, count, (Phase.explicit, Phase.generate))

    return decorate


@contextmanager
def world_of(story: Mapping[str, Any]) -> Iterator[World]:
    world = World(**{key: value for key, value in story.items() if key != "closed"})
    try:
        yield world
    finally:
        world.close()


# ---------------------------------------------------------------------- which profile counts


def expected(order: str | None, account: str | None, state: str) -> tuple[str | None, str | None]:
    """The profile that the order follows and where it came from, or the code of its refusal."""
    if order is not None:
        if order == "none":
            return None, None
        return ("EXEC_PROFILE_MISSING", None) if order == "local/gone" else (order, "order")
    if account is None:
        return None, None
    codes = {"removed": "EXEC_PROFILE_MISSING", "other content": "EXEC_PROFILE_INVALID"}
    return (codes[state], None) if state in codes else (account, "account")


@pytest.mark.parametrize("order", [None, "none", "local/b", "local/b@1.0.0", "local/gone"])
@pytest.mark.parametrize(
    ("account", "state"),
    [
        (None, "there"), ("local/a", "there"), ("local/a", "removed"), ("local/a", "other content"),
        ("local/a", "an update"),
    ],
)  # fmt: skip
def test_exp_r2_the_narrowest_choice_counts_and_no_other_takes_its_place(
    order: str | None, account: str | None, state: str
) -> None:
    with world_of({}) as world, quick(world):
        for name in ("a", "b"):
            world.install(id=name)
        if account is not None:
            profile_choice.pick(world.settings, ACCOUNT, account, world.now)
        if state in ("removed", "other content"):
            store.discard(world.settings, store.LOCAL, "a", "1.0.0")
        if state == "other content":
            world.install(id="a", pace="2m")
        if state == "an update":
            world.install(id="a", version="1.1.0", pace="2m")
        said, origin = expected((order or "").partition("@")[0] or None, account, state)
        case = f"EXP-R2: order {order}, account {account}, {state}"
        pick = None
        try:
            pick = profile_choice.wanted(world.settings, ACCOUNT, order)
            run = None if pick is None else world.run(pick=pick)
        except ExecutionError as error:
            assert error.code == said, f"{case}: {error}"  # noqa: PT017 - or it has none
            assert world.journal() == [] and not world.sends and not world.cancels, case
            return
        if run is None:
            assert pick is None and said is None, f"{case}: it runs without one, not by {said}"
            return
        told = profile_report.of_run(world.ground(), run)["execution_profile"]
        assert (told["id"], told["version"], told["from"]) == (said, "1.0.0", origin), case


def test_exp_r2_the_order_counts_before_the_strategy_and_the_strategy_before_the_account() -> None:
    """Every combination of no choice, a choice of none and a profile."""
    for order, strategy, account in itertools.product((None, "none", "P"), repeat=3):
        given = {"order": order, "strategy": strategy, "account": account}
        first = next(((value, name) for name, value in given.items() if value), (None, None))
        assert profile_choice.narrowest(order, strategy, account) == first, f"EXP-R2: {given}"


# ---------------------------------------------------------------------- without a profile


def test_exp_r3_a_run_without_a_profile_is_the_saved_run() -> None:
    """Every tenth of the saved orders: the same plan, ids, requests and journal rows, and the report has
    only the new key, null. ``EXE-R15`` looks at all of them."""
    for case, answer in builtin_orders.saved()[1][::10]:
        got = builtin_orders.answer(case)
        assert got == answer, f"EXP-R3: {case}, expected {answer}, got {got}. Fix the code."


# ---------------------------------------------------------------------- what every order keeps


def traded(story: Mapping[str, Any], start: datetime, at: datetime) -> timedelta:
    """The trading time from ``start`` to ``at``."""
    shut = timedelta(0)
    for first, last in story.get("closed", ()):
        since, until = (START + timedelta(seconds=edge) for edge in (first, last))
        shut += max(timedelta(0), min(at, until) - max(start, since))
    return at - start - shut


def keeps_the_hard_rules(world: World, story: Mapping[str, Any]) -> None:
    """``EXP-R4`` to ``EXP-R9`` for every order that got its line in the send journal."""
    values = {**PROFILE, **story["changes"]}
    pace, end = (timedelta(seconds=seconds(values[key])) for key in ("pace", "after"))
    slices = -(-seconds(values["window"]) // seconds(values["pace"]))
    kept = values["last_order_before"]
    start = world.decided
    last = None if kept == "none" else end - timedelta(seconds=seconds(kept))
    worth: dict[str, Fraction] = {}
    for send in world.sends:
        said = f"{story}: {send.id} of {send.qty} at {send.at - start}"
        before = sum((Fraction(filled + rest) for _, filled, rest, _ in send.before), Fraction(0))
        assert before + Fraction(send.qty) <= world.qty, f"EXP-R4: {said}: {before} before it"

        gone = traded(story, start, send.at)
        number = gone // pace
        taken = {
            one: sum(
                (Fraction(qty) for at, qty in parts if traded(story, start, at) >= number * pace),
                Fraction(rest),
            )
            for one, _, rest, parts in send.before
        }
        most = Fraction(values["share"]) * Fraction(world.qty)
        assert sum(taken.values()) + Fraction(send.qty) <= most, f"EXP-R5: {said}: {taken}"
        price = send.price if world.side is Side.BUY else max(send.price, send.quote.bid)
        worth[send.id] = Fraction(price)
        if values["value"] != "none":
            value = sum(qty * worth[one] for one, qty in taken.items())
            left = Fraction(send.limits.max_order_value)
            room = Fraction(values["value"]) - value
            # With a slow venue it can go out in the interval after the one it was worked out for, after
            # a crash the time of an earlier fill may not be known, and so it is for an order that is
            # looked up and found filled while the list of fills is behind: then the cap is smaller.
            unsure = story["latency"] or (story.get("lag") and story.get("finds"))
            exact = not unsure and world.attempts == 1
            assert left == room if exact else left <= room, f"EXP-R12: {said}: {left} of {room}"
            value += Fraction(send.qty) * worth[send.id]
            assert value <= Fraction(values["value"]), f"EXP-R5: {said}: worth {float(value)}"

        if values["volume_share"] != "none":
            first = send.at - timedelta(minutes=5)
            bars = sum(
                first <= START + (k - 1) * MINUTE and START + k * MINUTE <= send.at
                for k in range(-10, 60)
            )
            used = sum(
                (
                    Fraction(qty)
                    for _, _, _, parts in send.before
                    for at, qty in parts
                    if at >= first
                ),
                sum((Fraction(rest) for _, _, rest, _ in send.before), Fraction(0)),
            )
            room = bars * Fraction(world.minute_volume or 0) / 10
            assert used + Fraction(send.qty) <= room, f"EXP-R6: {said}: {used} of {room}"

        shut = [edge for edge in story.get("closed", ()) if during(edge, send.at)]
        assert not shut and timedelta(0) <= gone < end, f"EXP-R7: {said}: {gone} of {end}, {shut}"
        if last is None or gone < last:
            due = int(world.qty) * min(slices, number + 1) // slices
            assert before + Fraction(send.qty) <= due, f"EXP-R8: {said}: {due} is due"
        age = timedelta(seconds=seconds(values["age"]))
        assert send.at - send.quote.at <= age, f"EXP-R9: {said}: quote of {send.quote.at}"
        assert send.limits.max_quote_age == age, f"EXP-R12: {said}"


def during(edge: tuple[int, int], at: datetime) -> bool:
    return timedelta(seconds=edge[0]) <= at - START < timedelta(seconds=edge[1])


def takes_back_in_time(world: World, story: Mapping[str, Any]) -> None:
    """``EXP-R7``: a second before a break, a pause and the latest end the run asks for each order back that
    it knows to be open."""
    end = world.decided + timedelta(seconds=seconds({**PROFILE, **story["changes"]}["after"]))
    for first, last in story["closed"]:
        if START + timedelta(seconds=first) < end:  # the latest end is in trading time
            end += timedelta(seconds=last - first)
    for edge in [START + timedelta(seconds=first) for first, _ in story["closed"]] + [end]:
        for order in world.orders.values():
            over = order.placed_at < edge and (order.closed_at is None or order.closed_at >= edge)
            if not over or order.silent:
                continue
            latest = edge if story["latency"] else edge - SECOND
            asked = [at for at, one in world.asked_back if one == order.id and at <= latest]
            assert asked, f"EXP-R7: {story}: {order.id} is open at {edge}: {world.asked_back}"


def knows_its_end(world: World, run: ProfileRun, story: Mapping[str, Any]) -> None:
    """``EXP-R10``: every result is known, or the quantity is shown as unknown."""
    open_, filled = (
        sum((getattr(one, key) for one in world.orders.values()), Decimal(0))
        for key in ("rest", "filled")
    )
    said = f"EXP-R10: {story}: {run.state}, filled {run.own.filled}, not known {run.own.rest}"
    rows = world.journal()
    told = [Decimal(rows[-1][f"{key}_qty"]) for key in ("filled", "unknown")]
    assert told == [run.own.filled, run.own.rest], f"{said}; the last row says {told}"
    final = {one["client_order_id"] for one in rows if one.get("last")}
    for send in world.sends:
        rests = [rest for _, _, rest, _ in send.before if rest]
        assert send.id not in final or not rests, f"{said}; {send.id} while {rests} was open"
    assert filled <= world.qty, f"EXP-R4: {story}: {filled} of {world.qty}"
    assert open_ <= run.own.rest, f"{said}; {open_} is open at the venue"
    assert run.own.filled <= filled <= run.own.filled + run.own.rest, f"{said}; filled {filled}"
    if run.state != "STOPPED":
        assert run.own.rest == 0 and run.own.filled == filled, said
        assert (run.state == "EXPIRED") <= (filled < world.qty), said


@whole_runs(
    drawn(draw_behind, size=96), LATE, STILL_OPEN, TWICE, BEHIND,
    # an order that is not listed yet comes late, and a lost cancel leaves one open that looks gone
    fixed({("submit", 1): "late"}), fixed({("cancel", 1): "lost"}),
)  # fmt: skip
def test_exp_r10_a_run_ends_with_every_result_known_or_shown_as_unknown(
    story: dict[str, Any],
) -> None:
    with world_of(story) as world:
        run = world.run()
        assert run is not None
        keeps_the_hard_rules(world, story)
        knows_its_end(world, run, story)
        end = world.start + timedelta(seconds=seconds(story["changes"]["after"]))
        assert world.now <= end + AT_MOST, f"EXP-R10: {story}: it still ran at {world.now}"


#: Where the process dies after the venue has answered, and what is kept of the answer then.
AFTER_THE_ANSWER = {
    "live": ({}, 5.0),
    # the order audit has the answer, the row `profile_sent` is not written
    "died_before_its_row": ({("row", 4): "dies"}, 3600.0),
    # the row `profile_sent` is written, and the audit row of the answer is lost
    "its_audit_row_is_lost": ({("row", 4): "dies after", ("submit", 1): "not audited"}, 3600.0),
}
#: The venue cannot be read for two minutes, longer than a run reads for a result.
DOWN = {("read", number): "down" for number in range(1, 60)}


@pytest.mark.parametrize("reads", [{}, DOWN], ids=["read", "not_read"])
@pytest.mark.parametrize("name", AFTER_THE_ANSWER)
def test_exp_r10_an_order_that_was_answered_as_filled_counts_whole(
    name: str, reads: Mapping[tuple[str, int], str]
) -> None:
    """The one order is filled and answered FILLED. The list of fills does not show it yet, or not for an
    hour: nothing goes out for that quantity again, also after a restart. The answer is the result, so a
    venue that cannot be read changes nothing."""
    plan, lag = AFTER_THE_ANSWER[name]
    story = BEHIND | {"plan": {**plan, **reads}, "lag": lag}
    with world_of(story) as world:
        run = world.to_the_end()
        keeps_the_hard_rules(world, story)
        knows_its_end(world, run, story)
        assert [send.qty for send in world.sends] == [10], f"EXP-R10: {name}: {world.sends}"
        assert (run.state, run.own.filled, world.attempts) == (
            "DONE",
            10,
            1 if name == "live" else 2,
        )


def test_exp_r10_the_next_slice_goes_out_while_the_fill_list_is_behind() -> None:
    """What was answered as filled has a time, so it does not count in every later interval: without one
    the run would send nothing more, and no later read would give it one."""
    story = BEHIND | {
        "changes": BEHIND["changes"] | {"window": "20s", "share": "0.5"},
        "lag": 3600.0,
    }
    with world_of(story) as world:
        run = world.run()
        assert run is not None
        keeps_the_hard_rules(world, story)
        knows_its_end(world, run, story)
        assert [send.qty for send in world.sends] == [5, 5], f"EXP-R10: {world.sends}"
        assert (run.state, run.own.filled) == ("DONE", 10)


@whole_runs(drawn(draw_breaks, size=96), BREAK, OFTEN, LAST_SECOND, LAST_TURN)
def test_exp_r4_to_r9_every_order_of_a_run_over_a_break_keeps_the_hard_rules(
    story: dict[str, Any],
) -> None:
    with world_of(story) as world:
        run = world.run()
        assert run is not None
        keeps_the_hard_rules(world, story)
        takes_back_in_time(world, story)
        knows_its_end(world, run, story)


# ---------------------------------------------------------------------- a stop and a halt


def draw_stopped(rng: Draws) -> dict[str, Any]:
    story = draw(rng)
    after = seconds(story["changes"]["after"])
    return story | {rng.choice(("stop_after", "halt_after")): rng.randint(0, after)}


def writes_after(world: World, run: ProfileRun, story: Mapping[str, Any]) -> None:
    """``EXP-R15``: what the run wrote at the venue after the stop or the halt."""
    said = f"EXP-R15: {story}: {run.state} {run.errors}"
    for name, at in (("stop", world.stopped_at), ("halt", world.halted_at)):
        if at is None:
            continue
        assert all(send.at < at for send in world.sends), f"{said}: an order after the {name}"
        # A cancel at the very second of the stop may have gone out right before it.
        cancels = [
            one for when, one in world.cancels if when > at or (name == "halt" and when == at)
        ]
        most = 0 if name == "halt" else 1
        assert all(cancels.count(one) <= most for one in cancels), f"{said}: {cancels} after {name}"
        # A halt can come in the last look, after that look has read that there is none.
        noticed = run.halted or world.now - at <= 2 * SECOND
        assert noticed if name == "halt" else not run.halted, said


@whole_runs(
    drawn(draw_stopped, size=96), fixed(stop_after=2), fixed(halt_after=2),
    fixed(stop_after=1.1, latency=0.2),
    # a halt right before a cancel, and a stop whose cancel is lost
    fixed({("row", 5): "slow"}, halt_after=7),
    fixed({("submit", 2): "late", ("cancel", 2): "lost"}, stop_after=12),
)  # fmt: skip
def test_exp_r15_a_stop_sends_one_cancel_for_each_open_order_and_a_halt_nothing(
    story: dict[str, Any],
) -> None:
    with world_of(story) as world:
        run = world.run()
        assert run is not None
        writes_after(world, run, story)
        keeps_the_hard_rules(world, story)
        knows_its_end(world, run, story)


def test_exp_r15_one_open_order_and_a_stop_is_one_cancel_and_a_halt_is_none() -> None:
    """The example of the rule."""
    for name, cancels, code in (("stop", 1, "CANCELLED"), ("halt", 0, "CONNECTOR_HALTED")):
        with world_of({"resting": "none", f"{name}_after": 5}) as world:
            run = world.run()
            assert run is not None and run.state == "STOPPED"
            assert (len(world.sends), len(world.cancels)) == (1, cancels), name
            assert run.errors[-1]["code"] == code
            assert run.own.rest == (0 if name == "stop" else 1)


# ---------------------------------------------------------------------- a crash at any step


@whole_runs(stories(crashes=True), fixed({("submit", 2): "dies after"}))
def test_exp_r16_a_rerun_keeps_what_the_run_started_with(story: dict[str, Any]) -> None:
    """A newer version with another pace and a larger slice is there from the first crash on."""
    newer = story["changes"] | {
        "version": "1.1.0",
        "pace": story["changes"]["window"],
        "share": "1",
    }
    with world_of(story) as world:

        def update() -> None:
            if world.journal():
                world.install(**newer)

        try:
            run = world.to_the_end(between=update)
        except ExecutionRuleData:  # it died before its first row, and now there is no quote
            assert not world.journal() and not world.sends, f"EXP-R16: {story}"
            return
        chosen = run.started.chosen
        assert chosen.version == "1.0.0", f"EXP-R16: {story}: it follows {chosen}"
        pace = timedelta(seconds=seconds(story["changes"]["pace"]))
        assert run.plan.pace == pace, f"EXP-R16: {story}: a pace of {run.plan.pace}"
        first = [row for row in world.journal() if row["row"] == "profile_plan"]
        assert len(first) == 1, f"EXP-R16: {story}: {len(first)} first rows"
        keeps_the_hard_rules(world, story)
        knows_its_end(world, run, story)


@whole_runs(
    st.tuples(stories(crashes=True), st.booleans()),
    (fixed({("submit", 2): "dies after"}), False),
    (fixed({("submit", 2): "dies after"}), True),
)
def test_exp_r16_a_rerun_without_its_profile_settles_what_it_has_and_sends_nothing(
    case: tuple[dict[str, Any], bool],
) -> None:
    """From the first crash on the profile is gone, or the version has other content."""
    story, again = case
    with world_of(story) as world:
        sent: list[int] = []
        began: list[bool] = []

        def lose() -> None:
            if not sent:
                began.append(any(row["row"] == "profile_plan" for row in world.journal()))
                store.discard(world.settings, store.LOCAL, "try", "1.0.0")
                if again:
                    world.install(**story["changes"] | {"age": "2s"})
            sent.append(len(world.sends))

        said = f"EXP-R16: {case}"
        try:
            run = world.to_the_end(between=lose)
        except ExecutionError:
            assert not (began[0] or world.sends), f"{said}: it was refused"
            return
        if not sent or not began[0]:
            return  # it never died, or it is a new order by the other content
        assert len(world.sends) == sent[0], f"{said}: it sent an order without its profile"
        codes = [error["code"] for error in run.errors]
        wanted = "EXEC_PROFILE_INVALID" if again else "EXEC_PROFILE_MISSING"
        assert wanted in codes or (run.state, run.rest) == ("DONE", 0), f"{said}: {codes}"
        keeps_the_hard_rules(world, story)
        knows_its_end(world, run, story)


def test_exp_r16_the_example_keeps_a_pace_of_1m_and_refuses_another_profile() -> None:
    """Started with 1.0.0 and a pace of 1m, 1.1.0 is installed: the rerun has a pace of 1m. With another
    profile it sends nothing."""
    with world_of({"plan": {("submit", 2): "dies after"}}) as world, quick(world):
        assert world.run() is None, "it died after its second order"
        world.install(version="1.1.0", pace="2m")
        world.install(id="b")
        before = len(world.sends), len(world.cancels), len(world.journal())
        with pytest.raises(ExecutionParentConflict):
            world.run(pick=Pick("local/b", None, None, "order"))
        assert (len(world.sends), len(world.cancels), len(world.journal())) == before
        run = world.run()
        assert run is not None and run.started.chosen.version == "1.0.0"
        assert run.plan.pace == MINUTE and run.state == "DONE"


#: Two slices of five in a minute: each is a passive order that fills whole while it rests.
TWO = fixed(
    changes={
        **PROFILE, **SHORT, "window": "60s", "pace": "30s", "after": "90s", "share": "0.5",
        "rest_for": "30s", "cross_when_behind": "none",
    },
    resting="all",
)  # fmt: skip
#: The fifth row of the journal says that the first order is settled.
DIES_SETTLED = {**TWO, "plan": {("row", 5): "dies after"}}
#: Every read of the fills takes 6 s, so fills come while a look reads.
SLOW_FILLS = {**TWO, "plan": {("fills", number): "slow" for number in range(1, 40)}, "seed": 13}
#: The list of fills shows nothing yet, so only the look-up says that an order is filled.
LOOKED_UP = {**TWO, "finds": True, "named": True, "lag": 3600.0}


def draw_dies(rng: Draws) -> dict[str, Any]:
    """A story in which nothing goes wrong but that the process dies, and some reads of the fills are slow.
    Where the connector looks orders up, the list of fills can be behind. What rests fills within 25 s, and
    ten minutes of trading time are left after the window. A process that dies between the line of a send
    and the send leaves a result that nobody knows, so that is not drawn."""
    story = draw(rng, calm=True, crashes=True)
    plan = {port: how for port, how in story["plan"].items() if how != "dies after line"}
    for _ in range(rng.randint(0, 3)):
        plan["fills", rng.randint(1, 20)] = "slow"
    after = f"{seconds(story['changes']['window']) + 600}s"
    return story | {
        "plan": plan,
        "lag": rng.choice((0.0, 3600.0)) if story["finds"] else 0.0,
        "resting": "all",
        "crossing": "all",
        "no_quote": (),
        "minute_volume": Decimal(1000),
        "changes": story["changes"] | {"after": after, "value": "none", "volume_share": "none"},
    }


def dated_after_the_fills(world: World, story: Mapping[str, Any]) -> None:
    """``EXP-R22``: a row that says what an order filled has a time that is not before those fills. A rerun
    takes them to be filled by then."""
    for row in world.journal():
        if row["row"] in ("profile_filled", "profile_settled"):
            by = datetime.fromisoformat(row["at"]) + SECOND  # a row's time is cut to the second
            there = sum(
                qty for _, id, qty, at in world.fills if id == row["client_order_id"] and at <= by
            )
            assert there >= Decimal(row["filled_qty"]), f"EXP-R22: {story}: {row}"


@whole_runs(drawn(draw_dies, size=96), DIES_SETTLED, SLOW_FILLS, LOOKED_UP)
def test_exp_r22_a_run_goes_on_until_all_is_filled(
    story: dict[str, Any],
) -> None:
    with world_of(story) as world:
        run = world.to_the_end()
        keeps_the_hard_rules(world, story)
        knows_its_end(world, run, story)
        dated_after_the_fills(world, story)
        assert (run.state, run.own.filled) == ("DONE", world.qty), f"EXP-R22: {story}: {run.errors}"


# ---------------------------------------------------------------------- commands that overlap

#: What a command of a schedule changes of the same order.
CHANGES: tuple[dict[str, Any], ...] = (
    {}, {}, {}, {"profile": "try"}, {"profile": "local/try@1.0.0"}, {"parent_id": "p1"},
    {"parent_id": "p1"}, {"parent_id": "p2"}, {"qty": 12}, {"side": Side.SELL}, {"symbol": "BBB"},
    {"limit": "101"}, {"profile": "local/other"},
)  # fmt: skip
ENDS = ("profile_done", "profile_expired", "profile_stopped")
LOCKED = "another vth process"


@contextmanager
def overlapping(*commands: Command) -> Iterator[Together]:
    """The commands in one world that has the profiles ``try`` and ``other``."""
    world = World(changes=FILLS_AT_ONCE, resting="all")
    try:
        world.install(**FILLS_AT_ONCE, id="other")
        with together(world, *commands) as schedule:
            yield schedule
    finally:
        world.close()


def keeps_one_order(schedule: Together, said: str, *, calm: bool) -> None:
    """``EXP-R18`` to ``EXP-R21`` on a schedule that is over. ``calm``: nobody was killed or stopped."""
    commands = schedule.commands
    failed = [one for one in commands if one.said == "failed"]
    assert not failed, f"{said}: {failed[0]} failed: {failed[0].error!r}"

    unnamed = [one for one in commands if one.parent_id is None and one.began is not None]
    for one, other in itertools.combinations(unnamed, 2):
        if one.order == other.order and one.began <= other.ended and other.began <= one.ended:
            sent = [[send.id for send in each.sends] for each in (one, other)]
            assert not all(sent), f"EXP-R18: {said}: {one} sent {sent[0]} and {other} {sent[1]}"

    named = [one for one in commands if one.parent_id is not None and one.began is not None]
    for one, other in itertools.product(named, unnamed):
        until = one.ended if one.rowed is None else one.rowed
        if one.order == other.order and one.began < other.began <= until:
            sent = [send.id for send in other.sends]
            assert not sent, f"EXP-R21: {said}: {other} sent {sent} while {one} started"
    for one in named:
        if one.said == "refused" and LOCKED in str(one.error):
            there = [
                other for other in commands
                if other is not one and other.began is not None and other.began <= one.ended <= other.ended
                and (other.parent_id == one.parent_id or (other.parent_id is None and other.order == one.order))
            ]  # fmt: skip
            assert there, f"EXP-R21: {said}: {one} was refused because of another id: {one.error}"

    over: set[str] = set()
    for row, writer in zip(schedule.world.journal(), schedule.writers, strict=True):
        went_on = writer.parent_id is None and row["parent_id"] in over
        assert not went_on, (
            f"EXP-R19: {said}: {writer} wrote {row['row']} into a run that had ended"
        )
        if row["row"] in ENDS:
            over.add(row["parent_id"])

    for one in commands:
        if one.said == "refused" and LOCKED in str(one.error):
            there = [
                other for other in commands
                if other is not one and other.began is not None and other.began <= one.ended <= other.ended
                and (other.order == one.order or (one.parent_id and other.parent_id == one.parent_id))
            ]  # fmt: skip
            assert there, f"EXP-R20: {said}: {one} was refused with nobody in its way: {one.error}"
    for order in {one.order for one in commands} if calm else ():
        same = [one for one in commands if one.order == order]
        turned_away = [one for one in same if one.said == "refused" and LOCKED in str(one.error)]
        assert len(turned_away) < len(same), f"EXP-R20: {said}: all were locked out of {order}"


def draw_together(rng: Draws) -> dict[str, Any]:
    """Two or three commands, and who moves when: bursts of steps, a death or a stop by a person, and
    the seconds that pass in between."""
    commands = [rng.choice(CHANGES) for _ in range(rng.randint(2, 3))]
    moves = [
        (
            "go" if often(rng, 90) else rng.choice(("kill", "stop")),
            rng.randint(0, len(commands) - 1),
            rng.choice((1, 1, 2, 3, 4, 6, 9, 99)),
            rng.choice((0, 0, 0, 1, 1, 30)),
        )
        for _ in range(rng.randint(3, 20))
    ]
    return {"commands": commands, "moves": moves}


@whole_runs(drawn(draw_together, size=96))
def test_exp_r18_to_r21_commands_that_overlap(case: dict[str, Any]) -> None:
    with overlapping(*(Command(**changes) for changes in case["commands"])) as schedule:
        for what, who, burst, later in case["moves"]:
            schedule.world.now += later * SECOND
            command = schedule.commands[who]
            if what == "kill":
                schedule.kill(command)
            elif what == "stop":
                command.stop = True
            else:
                for _ in range(burst):
                    if schedule.step(command) is None:
                        break
        schedule.finish()
        calm = all(what == "go" for what, *_ in case["moves"])
        keeps_one_order(schedule, f"{case}", calm=calm)


@pytest.mark.parametrize(
    ("ends", "profile"),
    [
        ("while the first reads", "local/try"),
        ("after the first ended", "local/try"),
        ("while the first reads", "local/try@1.0.0"),
    ],
)
def test_exp_r18_two_commands_at_once_send_one(ends: str, profile: str) -> None:
    """The example of the rule: the same command is given again a second later, while the first still
    reads the instrument and has no row yet. It goes on then, or only once the first has ended. It
    may name the version of the profile. Both would send 10; one does."""
    with overlapping(Command(), Command(profile=profile)) as schedule:
        first, second = schedule.commands
        schedule.until(first, "instrument")
        schedule.world.now += SECOND
        schedule.step(second)
        schedule.step(second)  # it has looked, or it was turned away
        if ends == "while the first reads":
            schedule.finish(second)
        schedule.finish(first, second)
        filled = sum(order.filled for order in schedule.world.orders.values())
        assert filled == 10, f"EXP-R18: {filled} filled for one order of 10"
        assert (first.said, second.said, second.sends) == ("done", "refused", [])
        keeps_one_order(schedule, "two at once", calm=True)


@pytest.mark.parametrize("named", ["p1", None])
def test_exp_r19_a_command_does_not_go_on_with_a_run_that_ended(named: str | None) -> None:
    """The example of the rule: a command without an id is given while a run of the order is worked,
    and before it can go on a person stops the run with 7 of 10 left. It sends none of them. It finds
    a run with an id of its own and then sees that it has ended; for a run without one it is turned
    away before it looks."""
    with overlapping(Command(parent_id=named), Command()) as schedule:
        first, second = schedule.commands
        schedule.until(first, "submit")
        schedule.step(first)  # its first order, 3 of the 10, is filled
        schedule.until(second, "look")
        schedule.step(second)  # it has looked and found p1
        first.stop = True
        schedule.finish(first)
        assert first.result is not None and first.result.state == "STOPPED"
        left = 10 - sum(order.filled for order in schedule.world.orders.values())
        schedule.finish(second)
        assert second.sends == [], f"EXP-R19: {left} were left, it sent {second.sends}"
        why = "has ended" if named else "works this order"
        assert second.said == "refused" and why in str(second.error), second.error
        keeps_one_order(schedule, "a run that ended", calm=False)


@pytest.mark.parametrize("named", [None, "p1"])
def test_exp_r20_the_lock_of_a_command_holds_back_only_its_own_order(named: str | None) -> None:
    """The example of the rule: 10 and 12 of one symbol run side by side on one account, also when
    the first has an id and is still starting, and a command that was killed with everything locked
    holds back nobody, also when it had written no row yet."""
    with overlapping(Command(parent_id=named), Command(qty=12)) as schedule:
        first, second = schedule.commands
        schedule.until(first, "instrument")
        schedule.finish(second)
        schedule.finish(first)
        assert (first.said, second.said) == ("done", "done"), (first.error, second.error)
        keeps_one_order(schedule, "two orders", calm=True)
    for where in ("instrument", "submit"):
        with overlapping(Command(parent_id=named), Command()) as schedule:
            first, second = schedule.commands
            schedule.until(first, where)
            schedule.kill(first)
            schedule.world.now += SECOND
            schedule.finish(second)
            assert second.said == "done", (
                f"EXP-R20: a dead command holds the next back: {second.error}"
            )
            assert second.result is not None and second.result.state == "DONE"
            keeps_one_order(schedule, "after a death", calm=False)


def test_exp_r21_a_command_without_an_id_sends_nothing_while_one_with_an_id_starts() -> None:
    """The example of the rule: ``--parent-id p1`` reads the instrument and has no row yet, and the
    same order is given without an id a second later. Both would send 10; the named one does."""
    with overlapping(Command(parent_id="p1"), Command()) as schedule:
        named, plain = schedule.commands
        schedule.until(named, "instrument")
        schedule.world.now += SECOND
        schedule.finish(plain, named)
        filled = sum(order.filled for order in schedule.world.orders.values())
        assert filled == 10, f"EXP-R21: {filled} filled for one order of 10"
        assert (named.said, plain.said, plain.sends) == ("done", "refused", [])
        keeps_one_order(schedule, "one with an id starts", calm=True)


@pytest.mark.parametrize(
    ("first", "second"), [({}, {"parent_id": "p1"}), ({"parent_id": "p1"}, {"parent_id": "p2"})]
)
def test_exp_r21_a_command_with_an_id_is_not_turned_away_by_one_that_starts(
    first: dict[str, Any], second: dict[str, Any]
) -> None:
    """The other side of the rule: one with an id of its own is given while the same order starts,
    without an id or with another one. It is not turned away: both send."""
    with overlapping(Command(**first), Command(**second)) as schedule:
        one, other = schedule.commands
        schedule.until(one, "instrument")
        schedule.world.now += SECOND
        schedule.finish(other, one)
        assert (one.said, other.said) == ("done", "done"), (one.error, other.error)
        filled = sum(order.filled for order in schedule.world.orders.values())
        assert filled == 20, f"EXP-R21: {filled} filled for two orders of 10 side by side"
        keeps_one_order(schedule, "beside", calm=True)


# ---------------------------------------------------------------------- the runs of the TLA+ model


@pytest.fixture(scope="module")
def recorded() -> dict[str, list[dict[str, Any]]]:
    """What the recorder writes for the gate."""
    return record()


def test_saved_profile_runs(recorded: dict[str, list[dict[str, Any]]]) -> None:
    """The runs are those that the model accepted (``saved/exec_profile_run``), without its checker."""
    as_accepted("exec_profile_run", recorded, STORIES)


def test_saved_profile_start_runs() -> None:
    """The same for the commands that overlap (``saved/exec_profile_start``)."""
    as_accepted("exec_profile_start", record_start(), START_STORIES)


def as_accepted(
    model: str, recorded: Mapping[str, list[dict[str, Any]]], stories: Mapping[str, Any]
) -> None:
    folder = FOLDER / model
    saved = {file.stem: json.loads(file.read_text("utf-8")) for file in folder.glob("*.json")}
    assert sorted(saved) == sorted(recorded) == sorted(stories), ADVICE
    for name, events in recorded.items():
        pairs = itertools.zip_longest(saved[name], events)
        wrong = next((f"event {n}: {old}, got {new}" for n, (old, new) in enumerate(pairs, 1)
                      if old != new), None)  # fmt: skip
        assert wrong is None, f"the run {name}, {wrong}. {ADVICE}"


def test_exp_r16_the_recorded_runs_die_at_every_step(
    recorded: dict[str, list[dict[str, Any]]],
) -> None:
    """A run that goes well writes its rows, sends and cancels; for each of them one run dies before it
    and one right after it."""
    steps = [event["event"] for event in recorded["rests"]]
    for step, before, after in (
        ("row", "dies_in_row", "dies_after_row"),
        ("submit", "dies_before_send", "dies_after_send"),
        ("cancel", "dies_before_cancel", "dies_after_cancel"),
    ):
        for name in (before, after):
            there = [other for other in recorded if other.startswith(name + "_")]
            assert len(there) == steps.count(step), f"EXP-R16: {name} {len(there)}"
            died = [one for one in there if "crash" in [e["event"] for e in recorded[one]]]
            assert died == there, f"EXP-R16: {name}"
