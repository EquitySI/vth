"""The rules of a whole run by an execution profile (Spec 43 section 3.23) on the real code: ``EXP-R2``,
``EXP-R3``, ``EXP-R10``, ``EXP-R15`` and ``EXP-R16``, and ``EXP-R4`` to ``EXP-R9`` again for every order that
reached the venue. A failure starts with the rule.

The venue of ``profile_world`` keeps the truth, and only the truth is checked: what it got, when, and what
it filled. What is due and what may go out is worked out here, never by the code that is tested.
"""

from __future__ import annotations

import itertools
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from typing import Any

import pytest

from logic import builtin_orders
from logic.every import drawn, every
from logic.exec_cases import Draws, often
from logic.profile_world import ACCOUNT, PROFILE, START, World, quick
from vector_trading.connectors.models import Side
from vector_trading.services.execution import profile_choice, profile_report
from vector_trading.services.execution.errors import ExecutionError, ExecutionRuleData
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


def stories(**kind: bool) -> Any:
    return drawn(lambda rng: draw(rng, **kind), size=96)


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
    """``EXP-R7``: a second before a break and a pause the run asks for each order back that it knows to be
    open."""
    for first, _ in story["closed"]:
        edge = START + timedelta(seconds=first)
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
    assert filled <= world.qty, f"EXP-R4: {story}: {filled} of {world.qty}"
    assert open_ <= run.own.rest, f"{said}; {open_} is open at the venue"
    assert run.own.filled <= filled <= run.own.filled + run.own.rest, f"{said}; filled {filled}"
    if run.state != "STOPPED":
        assert run.own.rest == 0 and run.own.filled == filled, said
        assert (run.state == "EXPIRED") <= (filled < world.qty), said


@every(stories(), parts=4)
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


@every(drawn(draw_breaks, size=96), parts=4)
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
        assert run.halted == (name == "halt"), said


@every(drawn(draw_stopped, size=96), parts=4)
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


@every(stories(crashes=True), parts=4)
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
