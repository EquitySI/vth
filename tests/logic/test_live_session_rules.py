"""The rules of FINAL-5704 on the real live session (Spec 33 section 14.9), one test per rule; a failure
starts with the rule. A case is a story: what goes wrong at which call, when the venue is away, when
the sign-in ends and returns. What a rule expects is worked out here from what the venue saw and what
was on disk, never from what the session says of itself.

``LIV-R10``: nothing new before every answer. ``LIV-R14``: an id goes out once. ``LIV-R15``: only
reads are repeated, only before the claim, and no bar is decided late. ``LIV-R19``: no sign-in, no
order. Below them the process dies before and after every file write and every request.
"""

from __future__ import annotations

import asyncio
import functools
import json
import os
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import polars as pl
import pytest

from logic import every as splitting
from logic import live_world
from logic.every import AT_ONCE, Drawn, drawn, every, parts_of
from logic.live_world import HOUR, MOMENTS, START, Event, Story, World, played
from logic.saved import ADVICE
from tests.cli import test_live_session as real
from vector_trading.connectors.errors import AuthRequired, ConnectorError
from vector_trading.services.live_wait import meaning, open_orders

Order = tuple[int, int]
#: How often a session calls each port within a story, about: a fault beyond it never comes.
CALLS = {"state": 20, "line": 7, "reserve": 6, "audit": 6, "account": 6, "find": 3, "submit": 6,
         "sleep": 12}  # fmt: skip


def story_of(rng: Drawn) -> Story:
    plan = {}
    for _ in range(rng.randint(0, 4)):
        port = rng.choice(sorted(MOMENTS))
        what = rng.choice(MOMENTS[port])
        if "hangs" in what and rng.randint(0, 9):  # each costs 50 ms of real time
            what = "no answer"
        plan[(port, rng.randint(1, CALLS[port]))] = what
    # Most stories are short: each bar and each short step costs a millisecond, 100,000 times.
    bars = rng.choice((2, 2, 2, 3))

    def times(count: int, lengths: tuple[int, ...]) -> tuple[tuple[int, int], ...]:
        found, since = [], START + 60
        for _ in range(count):
            since += rng.randint(0, 30) * 300
            until = since + rng.choice(lengths)
            found.append((since, until))
            since = until + 60
        return tuple(found)

    return Story(
        plan,
        orders=rng.randint(1, 3),
        bars=bars,
        away=times(rng.choice((0, 0, 1, 2)), (300, 1500, 4000, 9000)),
        out=times(rng.choice((0, 0, 1, 2)), (3000, 5000, 9000)),
        step=rng.choice((1500, 1500, 1500, 900)),
        down=rng.choice((5, 200, 2000, 8000)),
    )


# -- the rules on what happened --------------------------------------------------------------------


def told(world: World) -> str:
    rows = "\n".join(str(tuple(event)) for event in world.book.events)
    return f"{world.story}\nended with {world.stop}\n{rows}"


def orders(world: World, what: str) -> list[Order]:
    return [(event.bar, event.number) for event in world.book.events if event.what == what]


def r10(world: World) -> None:
    """Before a claim, a decision and each new order, every order before it has a known result."""
    unknown: set[Order] = set()
    claimed = -1
    for event in world.book.events:
        order = (event.bar, event.number)
        new = event.what in ("decide", "reserve")
        if event.what == "state" and event.said[1] == "deciding" and event.bar != claimed:
            new, claimed = True, event.bar  # a later start shows the same bar again
        assert not (new and unknown), f"LIV-R10: {event} while {unknown} is open\n{told(world)}"
        if event.what == "reserve":
            unknown.add(order)
        elif event.what == "settled" or (
            event.what == "answer" and event.said in ("acked", "ORDER_REJECTED")
        ):
            unknown.discard(order)


def r14(world: World) -> None:
    """An id is handed over once, and only by the one decision of its bar."""
    sent = orders(world, "submit")
    twice = [order for order, count in Counter(sent).items() if count > 1]
    assert not twice, f"LIV-R14: {twice} went out twice\n{told(world)}"
    assert max(Counter(orders(world, "reserve")).values(), default=1) == 1, told(world)
    deciding: Event | None = None
    for event in world.book.events:
        if event.what == "decide":
            deciding = event
        elif event.what in ("crash", "start") or (
            event.what == "state" and event.said[1] != "deciding"
        ):
            deciding = None
        elif event.what == "submit":
            assert deciding is not None and deciding.bar == event.bar, (
                f"LIV-R14: {event} is of no decision that goes on\n{told(world)}"
            )


def r15(world: World) -> None:
    """A bar is decided once, as the newest one and at most two intervals old. A decision reads once,
    and no bar that was there at a start is decided."""
    decided: set[int] = set()
    history, reads = -1, 0
    for event in world.book.events:
        if event.what == "start":
            history = world.newest(event.at)
        elif event.what == "decide":
            why = f"LIV-R15: {event}\n{told(world)}"
            assert event.bar not in decided, why
            assert event.bar == world.newest(event.at) > history, why
            assert event.at - event.bar * HOUR <= 2 * HOUR, why
            decided.add(event.bar)
            reads = 0
        elif event.what == "read" and event.said == "decision":
            reads += 1
            assert reads == 1, f"LIV-R15: {event} is a second read\n{told(world)}"


def refused_at(event: Event) -> float:
    """The time of the sign-in that the venue refused: of one that comes late, when it was asked."""
    return event.at if event.said is None else float(event.said)


def r19(world: World) -> None:
    """Without a live sign-in no order leaves and the waiting session asks nothing. A bar that closed
    meanwhile is never decided, and no session ends for it."""
    refused: float | None = None
    for event in world.book.events:
        live = world.signed_in(event.at)
        if refused is not None and any(refused < until <= event.at for _, until in world.story.out):
            refused = None  # signed in anew since
        why = f"LIV-R19: {event}\n{told(world)}"
        waits = event.what == "read" and event.said != "decision"
        if event.what in ("reserve", "submit", "find") or waits:
            assert live and refused is None, why
        elif event.what == "decide":
            close = event.bar * HOUR
            assert not any(since <= close < until for since, until in world.story.out), why
        elif event.what == "refused":
            refused = refused_at(event)
        elif event.what == "start":  # a new process knows the file, and asks once with it
            refused = None
    assert world.stop is not None and world.stop["code"] != "LIVE_SESSION_SIGN_IN", told(world)


def goes_on(world: World) -> None:
    """Once nothing goes wrong any more, each later bar is decided and every order of it is known:
    a session that decides nothing would keep every rule above."""
    assert world.stop is not None
    if world.stop["code"] == "LIVE_SESSION_FAILING":  # three refused bars, or slow ones, in a row
        assert sum("submit" in str(event.said) or "hangs" in str(event.said)
                   for event in world.book.events if event.what == "trouble") >= 3  # fmt: skip
        return
    assert world.stop["code"] == "LIVE_SESSION_STOPPED", told(world)
    refused = [refused_at(event) for event in world.book.events if event.what == "refused"]
    if refused and not any(until > refused[-1] for _, until in world.story.out):
        return  # nobody signed in again
    trouble = [event.at for event in world.book.events if event.what in ("trouble", "start")]
    quiet = max([*trouble, *(until for _, until in (*world.story.away, *world.story.out))])
    done = Counter(orders(world, "answer"))
    for bar in range(1, world.story.bars + 1):
        if bar * HOUR > quiet + HOUR:
            wanted = [(bar, number) for number in range(1, world.story.orders + 1)]
            assert all(done[order] == 1 for order in wanted), f"{bar} is left out\n{told(world)}"


def shown(world: World, bar: int) -> list[str]:
    """What the state file said of ``bar``, without repeats."""
    said = [event.said[1] for event in world.book.events
            if event.what == "state" and event.bar == bar]  # fmt: skip
    return [state for n, state in enumerate(said) if n == 0 or state != said[n - 1]]


def every_rule(world: World) -> None:
    for check in (r10, r14, r15, r19, goes_on):
        check(world)


# Each rule is followed by its case with the numbers of the rule. The order matters: pytest-xdist gives
# each worker two tests that stand beside each other, and two rules on one worker take twice as long.
# A rule runs in two parts with its fixed cases between them, so the eight parts take eight workers.

STORIES = drawn(story_of, size=48)
SETTLE = {("submit", 2): "lost"}  # order 2 of the first bar has no answer
KILLED = {("submit", 3): "dies after"}
#: The process dies after order 1 and is back at 6,080. It asks for the order and has no answer at 6,500.
LATE_REFUSAL = Story(
    {("submit", 1): "dies after", ("find", 1): "refused late"},
    orders=1,
    bars=3,
    out=((7000, 9000),),
    step=20,
    down=2397,
)
TWO = ("BTCUSDT", "ETHUSDT")


#: How long a story that failed is made smaller, in seconds. Hypothesis takes five minutes for it, and
#: a rule that is broken then looks like a session that never ends.
SMALLER = 10.0


def soon(test: Callable[[Story], None]) -> Callable[[Story], None]:
    """Once a story failed and ``SMALLER`` is over, only stories that failed are played again: the
    test fails then with the smallest one found so far. Until a story fails, every one is played."""
    failed: dict[str, float] = {}

    @functools.wraps(test)
    def run(story: Story) -> None:
        over = failed and time.monotonic() - min(failed.values()) > SMALLER
        if over and repr(story) not in failed:
            return
        try:
            test(story)
        except BaseException:
            failed.setdefault(repr(story), time.monotonic())
            raise

    return run


@every(
    STORIES,
    Story(SETTLE),
    Story(KILLED, orders=5),
    Story({("submit", 1): "no answer"}),
    parts=2,
)
@soon
def test_liv_r10_nothing_new_before_every_answer(story: Story) -> None:
    with played(story) as world:
        r10(world)
        goes_on(world)


def test_five_orders_known_and_four_known() -> None:
    """LIV-R10: 5 sent, 5 known: the next bar is decided. 4 known and 1 unknown: it is settled first,
    and the rest of its bar is dropped."""
    with played(Story(orders=5, bars=2)) as world:
        assert orders(world, "submit") == [(bar, n) for bar in (1, 2) for n in range(1, 6)]
        assert orders(world, "find") == []
    with played(Story({("submit", 4): "no answer"}, orders=5, bars=2)) as world:
        every_rule(world)
        assert orders(world, "submit") == [(1, n) for n in range(1, 5)] + [
            (2, n) for n in range(1, 6)
        ]
        assert orders(world, "settled") == [(1, 4)]
        assert shown(world, 1) == ["deciding", "unsettled", "failed"]


@every(
    STORIES,
    Story(SETTLE),
    Story(KILLED, orders=5),
    Story({("reserve", 2): "dies after"}),
    parts=2,
)
@soon
def test_liv_r14_an_id_goes_out_once(story: Story) -> None:
    with played(story) as world:
        r14(world)
        goes_on(world)


def test_a_crash_after_order_three_of_five() -> None:
    """LIV-R14: ids 1 to 3 once each, 4 and 5 never, the next bar gets new ids. The bar that was cut
    off is ``failed`` once its orders are known."""
    with played(Story(KILLED, orders=5, bars=2)) as world:
        every_rule(world)
        assert orders(world, "submit") == [(1, 1), (1, 2), (1, 3)] + [(2, n) for n in range(1, 6)]
        assert (shown(world, 1), shown(world, 2)) == (["deciding", "failed"], ["deciding", "done"])


@every(
    STORIES,
    Story(away=((HOUR, HOUR + 1500),)),
    Story(away=((HOUR, 2 * HOUR + 60),)),
    Story({("account", 2): "no answer"}),
    Story({("sleep", 5): "dies after"}, down=HOUR),
    parts=2,
)
@soon
def test_liv_r15_a_wait_never_decides_a_bar_late(story: Story) -> None:
    with played(story) as world:
        r15(world)
        goes_on(world)


def test_the_venue_is_back_in_time_and_too_late() -> None:
    """LIV-R15, bars of 1 h: back 25 minutes after the bar: decided once. Back when the next bar is
    there: only that one."""
    with played(Story(away=((HOUR, HOUR + 1500),), bars=2, step=60)) as world:
        assert [event.bar for event in world.book.events if event.what == "decide"] == [1, 2]
    with played(Story(away=((HOUR, 2 * HOUR + 60),), bars=2, step=60)) as world:
        assert [event.bar for event in world.book.events if event.what == "decide"] == [2]


@every(
    STORIES,
    Story(out=((2 * HOUR + 1800, 2 * HOUR + 2700),), step=60),
    Story(out=((HOUR + 5, 3 * HOUR),)),
    Story(out=((2 * HOUR - 300, 2 * HOUR + 900),), bars=3, step=300),  # bar 2 closes meanwhile
    Story({("submit", 1): "signed out"}, out=((2 * HOUR, 3 * HOUR),)),
    LATE_REFUSAL,
    parts=2,
)
@soon
def test_liv_r19_no_sign_in_no_order(story: Story) -> None:
    with played(story) as world:
        r19(world)
        goes_on(world)


def test_the_sign_in_ends_for_fifteen_minutes() -> None:
    """LIV-R19: the token ends at :30, the code is entered at :45: 15 minutes waiting, no request,
    then the next bar is decided."""
    since, until = 2 * HOUR + 1800, 2 * HOUR + 2700
    with played(Story(out=((since, until),), bars=3, step=60)) as world:
        every_rule(world)
        waits = [event.at for event in world.book.events
                 if event.what == "state" and event.said[2] == "SIGN_IN"]  # fmt: skip
        back = [event.at for event in world.book.events
                if event.what == "state" and event.at > waits[0] and event.said[2] is None]  # fmt: skip
        assert since <= waits[0] <= since + 120 and until <= back[0] <= until + 120
        assert [event.bar for event in world.book.events if event.what == "decide"] == [1, 2, 3]


def test_a_refusal_counts_also_when_its_thread_gets_no_processor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """LIV-R19: order 1 has no answer, and the venue refuses the sign-in when it is asked for it. The
    wait before that question took the clock of the story over the deadline of the call. The thread
    then stands still for 200 ms, as on a busy computer: the refusal still counts."""
    ask = World.ask

    async def slow(world: World, name: str, what: str) -> None:
        try:
            await ask(world, name, what)
        except AuthRequired:
            time.sleep(0.2)
            raise

    monkeypatch.setattr(World, "ask", slow)
    plan = {("submit", 1): "lost", ("find", 1): "signed out"}
    with played(Story(plan, bars=6, out=((3 * HOUR, 4 * HOUR),))) as world:
        every_rule(world)
        assert "refused" in {event.what for event in world.book.events}


def test_a_refusal_that_comes_after_the_deadline_counts() -> None:
    """LIV-R19: the session gives its question about order 1 up at 6,500, and the venue refuses the
    sign-in at 6,506. The next question would come at 6,520. It is not asked: the session waits for the
    sign-in of 9,000 and then goes on."""
    with played(LATE_REFUSAL) as world:
        events = world.book.events
        assert [event.at for event in events if event.what == "refused"] == [6506]
        every_rule(world)
        asked = [event.at for event in events if event.what in ("find", "read", "submit")]
        assert not any(6500 <= at < 9000 for at in asked), told(world)
        (wait,) = [event.at for event in events
                   if event.what == "state" and event.said[2] == "SIGN_IN"]  # fmt: skip
        assert 6506 <= wait <= 6520
        assert orders(world, "settled") == [(1, 1)]
        assert [event.bar for event in events if event.what == "decide"] == [1, 3]


def test_a_late_refusal_counts_for_its_own_sign_in_only() -> None:
    """LIV-R19: the same story, but the person signed in anew at 6,503. The refusal of 6,506 is one of
    the sign-in before it: the session goes on with the new one, and the next question is asked."""
    with played(LATE_REFUSAL._replace(out=((6100, 6503),))) as world:
        every_rule(world)
        assert [event.at for event in world.book.events if event.what == "refused"] == [6506]
        assert [event.at for event in world.book.events if event.what == "find"] == [6080, 6520]
        assert [event.bar for event in world.book.events if event.what == "decide"] == [1, 2, 3]


@pytest.mark.parametrize("port", ["account", "find"])
def test_every_other_late_answer_is_dropped(port: str) -> None:
    """A good answer that comes 6 s after the deadline settles nothing and shows nothing: the session
    asks again, as after no answer."""
    plan = {("submit", 1): "dies after", (port, 1 if port == "find" else 3): "answers late"}
    with played(LATE_REFUSAL._replace(plan=plan, out=())) as world:
        every_rule(world)
        events = world.book.events
        (late,) = [event.at for event in events if event.what == "trouble" and "late" in event.said]
        what = "settled" if port == "find" else "decide"
        first = next(event.at for event in events if event.what == what and event.at > late)
        asked = [event.at for event in events
                 if event.what in ("find", "read") and late <= event.at <= first]  # fmt: skip
        assert len(asked) >= 2 and "refused" not in {event.what for event in events}
        assert orders(world, "settled") == [(1, 1)]


@pytest.mark.parametrize("port", ["account", "find", "submit"])
def test_a_call_that_is_meant_to_hang_is_cut_off(port: str) -> None:
    """The session leaves it and goes on by itself, so the wait for a slow thread hides no hang."""
    plan = {("submit", 1): "lost", (port, 1): "hangs"}
    began = time.monotonic()
    with played(Story(plan)) as world:
        every_rule(world)
        waits = {event.said[2] for event in world.book.events if event.what == "state"}
        assert ("VENUE" if port == "account" else "SETTLING") in waits, told(world)
        assert world.stop is not None and world.stop["code"] == "LIVE_SESSION_STOPPED"
    assert time.monotonic() - began < live_world.PATIENCE


# -- more cases with their numbers -------------------------------------------------------------------


def test_the_sign_in_ends_and_returns_within_one_pause_for_the_venue() -> None:
    """LIV-R19: the session reads an absent venue every 300 s. The minute without a sign-in in which
    bar 2 closes lies between two reads, and that bar is left out all the same."""
    out = (2 * HOUR - 5, 2 * HOUR + 55)
    with played(Story(away=((HOUR, 2 * HOUR + 50),), out=(out,), bars=3, step=1)) as world:
        every_rule(world)
        reads = [event.at for event in world.book.events if event.what == "read"]
        assert not any(out[0] - 30 <= at <= out[1] for at in reads)
        assert [event.bar for event in world.book.events if event.what == "decide"] == [3]


def test_a_good_read_starts_the_day_of_a_lost_venue_again() -> None:
    """LIV-R9: the venue is away for 20 hours, back for one bar, and away for 20 hours more. No 24
    hours went by without a good answer, so the session goes on."""
    away = ((HOUR, 20 * HOUR + 1800), (21 * HOUR + 1800, 41 * HOUR + 1800))
    with played(Story(away=away, orders=1, bars=43)) as world:
        every_rule(world)
        assert [event.bar for event in world.book.events if event.what == "decide"][-3:] == [
            41,
            42,
            43,
        ]
        assert world.stop is not None and world.stop["code"] == "LIVE_SESSION_STOPPED"


def test_a_day_without_a_good_read_ends_the_session() -> None:
    """LIV-R9: the venue never comes back. The session ends after 24 hours and not much later."""
    with played(Story(away=((HOUR, 40 * HOUR),), orders=1, bars=30)) as world:
        assert world.stop is not None and world.stop["code"] == "LIVE_SESSION_FAILING"
        first, last = (world.book.events[n].at for n in (0, -1))
        assert 24 * HOUR <= last - first <= 26 * HOUR and orders(world, "submit") == []


def test_an_order_that_got_settled_starts_the_day_of_a_lost_venue_again() -> None:
    """LIV-R9: the process died after its order. The venue is away for 20 hours, says what became of
    the order and shows the account once, and is away for 20 hours more."""
    first, until = (HOUR + 150, 20 * HOUR + 1800), 41 * HOUR + 1800
    story = Story({("submit", 1): "dies after"}, away=(first,), orders=1, bars=43, step=60)
    with played(story) as world:
        (answer,) = [event.at for event in world.book.events if event.what == "settled"]
        assert answer > first[1]
    with played(story._replace(away=(first, (int(answer) + 2, until)))) as world:
        every_rule(world)
        assert orders(world, "settled") == [(1, 1)]
        assert world.stop is not None and world.stop["code"] == "LIVE_SESSION_STOPPED"


def test_a_sign_in_starts_the_day_of_a_lost_venue_again() -> None:
    """LIV-R9: nothing was asked while the sign-in was missing, so the day begins after it."""
    out = ((20 * HOUR, 21 * HOUR),)
    with played(Story(away=((HOUR, 60 * HOUR),), out=out, orders=1, bars=50)) as world:
        assert world.stop is not None and world.stop["code"] == "LIVE_SESSION_FAILING"
        assert 45 * HOUR <= world.book.events[-1].at <= 47 * HOUR


def test_a_wait_for_the_venue_is_no_time_without_a_feed() -> None:
    """The venue is away for four bars and nothing shows a feed at work. The bars came all the time,
    so the session does not wait for a feed when the venue is back."""
    with played(Story(away=((HOUR, 5 * HOUR),), orders=1, bars=7, feed=False)) as world:
        every_rule(world)
        waits = [event.said[2] for event in world.book.events if event.what == "state"]
        assert "VENUE" in waits and "FEED" not in waits, told(world)


def test_a_session_that_goes_round_without_time_fails_by_an_assertion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The bound of the world: here a pause takes no time, so nobody ever signs in again."""
    monkeypatch.setattr(World, "sleep", lambda self, seconds: None)
    with (
        pytest.raises(AssertionError, match="no time passes"),
        played(Story(out=((START + 60, 2 * HOUR),))),
    ):
        pass


def test_the_pauses_between_two_reads_get_longer() -> None:
    """LIV-R9: 5, 10, 20 and 40 s after each read of the account that had no answer, never less."""
    with played(Story(away=((HOUR, HOUR + 130),), orders=1, bars=1, step=1)) as world:
        reads = [event.at for event in world.book.events if event.what == "read"]
        gaps = [later - before for before, later in pairwise(reads)]
        assert [round(gap / 5) * 5 for gap in gaps[:4]] == [5, 10, 20, 40], gaps


# -- a death at every step -------------------------------------------------------------------------

BASES = {
    "calm": Story(orders=3, bars=3),
    "an order without an answer": Story({("submit", 2): "lost"}, orders=3, bars=3),
    "an order that arrived": Story({("submit", 2): "no answer"}, orders=3, bars=3),
    "the venue is away": Story(away=((HOUR, HOUR + 1500),), orders=2, bars=3),
    "the sign-in ends": Story(out=((HOUR + 1800, 2 * HOUR + 900),), orders=2, bars=3),
}


@pytest.mark.parametrize("base", sorted(BASES))
def test_a_process_that_dies_at_any_step_keeps_every_rule(base: str) -> None:
    """Before and after every file write and every request, and in the middle of a journal line; then
    once more at the step where the comeback is."""
    story = BASES[base]
    with played(story) as world:
        every_rule(world)
        calls = dict(world.book.calls)
    steps = [
        (port, number, what)
        for port, count in calls.items()
        for number in range(1, count + 1)
        for what in MOMENTS[port]
        if what in ("dies before", "dies after", "torn")
    ]
    assert len(steps) > 60
    for port, number, what in steps:
        for again in ({}, {(port, number + 1): what}):
            with played(
                story._replace(plan={**story.plan, (port, number): what, **again})
            ) as world:
                every_rule(world)
                assert "crash" in {event.what for event in world.book.events}, told(world)


# -- the world is like the real one ----------------------------------------------------------------


@pytest.fixture(autouse=True)
def installed(monkeypatch: pytest.MonkeyPatch) -> None:
    real.venue_double.serve(monkeypatch, *real.VENUES.values())
    live_world.resolved.cache_clear()  # another file on this worker serves classes of its own


def _real(what: str, home: Path) -> tuple[ConnectorError | None, int, int]:
    """One order through the real connector service on the stand-in venue."""
    world = real.World(home)
    handler = world.handler

    def venue(request: httpx.Request) -> httpx.Response:
        if request.method != "POST" or what in ("works", "rejected"):
            return handler(request)
        if what == "no answer":
            handler(request)
        if what in ("no answer", "lost"):
            raise httpx.ReadTimeout("no answer")
        return httpx.Response(401, json={"code": "BAD_KEY"})

    world.handler = venue  # type: ignore[method-assign]
    if what == "rejected":
        world.mock.inject("rejected")
    bar = real.T0

    async def send() -> dict[str, Any]:
        async with world.service(lambda: what == "left") as service:
            report = await real.orders_of(service, real.KEY, bar, 1)
            return dict(report)

    errors = asyncio.run(send())["errors"]
    error = None
    if errors:
        error = ConnectorError(errors[0]["message"])
        error.code = errors[0]["code"]  # type: ignore[misc]
    desk = world.service(lambda: True)
    journal = live_world.Journal(world.home, live_world.AccountRef.parse(real.KEY))
    sends = len(desk.send_journal(real.KEY).read())
    return error, sends, len(open_orders(desk, real.KEY, journal))


def _scripted(what: str, home: Path) -> tuple[ConnectorError | None, int, int]:
    world = World(Story({("submit", 1): what}), home)
    service = world.service(lambda: what == "left")
    order_id = live_world.live.client_order_id(live_world.REF, live_world.moment(HOUR), "HPG", 1)
    error = None
    try:
        asyncio.run(service.submit(live_world.KEY, order_id))
    except ConnectorError as raised:
        error = raised
    return error, len(world.book.sends), len(open_orders(service, live_world.KEY, world.journal()))  # type: ignore[arg-type]


@pytest.mark.parametrize("what", ["works", "rejected", "no answer", "lost", "signed out", "left"])
def test_the_scripted_session_service_answers_like_the_real_one(tmp_path: Path, what: str) -> None:
    """The rules and the model rely on this: which answer leaves an order open, what is in the send
    journal, and what the runner does after the error."""
    (tmp_path / "scripted").mkdir()
    error, sends, unknown = _real(what, tmp_path / "real")
    said, reserved, unsettled = _scripted(what, tmp_path / "scripted")
    assert (sends, unknown) == (reserved, unsettled)
    assert (error is None) == (said is None) == (what == "works")
    if error is not None and said is not None:
        assert meaning(error.code, bool(unknown)) == meaning(said.code, bool(unknown))


def test_the_real_decision_drops_the_rest_of_its_bar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The stories script ``run_live``. The real one also stops at the first order without an answer:
    of two orders one goes out, and the next bar sends both."""
    world = real.World(tmp_path / "home")
    handler = world.handler

    def two_symbols() -> None:
        rows = [(bar, name, 5e4, 5e4, 5e4, 5e4, 10.0) for bar in world.bars for name in TWO]
        frame = pl.DataFrame(rows, orient="row", schema=[
            "datetime", "symbol", "open", "high", "low", "close", "volume"])  # fmt: skip
        frame = frame.with_columns(pl.col("datetime").cast(pl.Datetime("ns", "UTC")))
        path = world.settings.data_dir / "feed.parquet"
        live_world.data_service.write_parquet_atomic(frame, path)

    def venue(request: httpx.Request) -> httpx.Response:
        answer = handler(request)
        if request.method == "POST" and len(world.sends()) == 1:
            raise httpx.ReadTimeout("no answer")
        return answer

    monkeypatch.setattr(os, "fsync", lambda number: None)  # no test cuts the power
    monkeypatch.setattr(world, "_write_bars", two_symbols)
    monkeypatch.setattr(world, "handler", venue)
    two_symbols()
    ended = world.play("01:30")
    assert ended["counts"]["failed"] == ended["counts"]["decided"] == 1
    assert world.hours() == [0, 1, 1] and len(set(world.sends())) == 3


# -- the recorded runs -----------------------------------------------------------------------------

TESTS = Path(__file__).resolve().parents[1]
SAVED = Path(__file__).parent / "saved" / "live_session"
Lines = list[dict[str, Any]]


@pytest.fixture(scope="module")
def recorded(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Lines]:
    """What the recorder writes for the gate. It runs on its own, because it forks."""
    folder = tmp_path_factory.mktemp("runs")
    path = os.pathsep.join([str(TESTS), str(TESTS.parent)])
    command = [sys.executable, "-m", "logic.live_world", str(folder)]
    subprocess.run(
        command, cwd=TESTS.parent, env={**os.environ, "PYTHONPATH": path}, check=True, timeout=100
    )
    return {
        file.stem: [json.loads(line) for line in file.read_text("utf-8").splitlines()]
        for file in folder.glob("*.ndjson")
    }


def difference(saved: Lines, now: Lines) -> str:
    """The first event that is not as saved."""
    for n in range(max(len(saved), len(now))):
        old, new = saved[n : n + 1], now[n : n + 1]
        if old != new:
            return f"event {n + 1}, expected {old}, got {new}"
    return ""


def test_saved_live_session_runs(recorded: dict[str, Lines]) -> None:
    """The runs that the TLA+ model accepted are still what the session does."""
    saved = {file.stem: json.loads(file.read_text("utf-8")) for file in SAVED.glob("*.json")}
    assert sorted(saved) == sorted(recorded) == sorted(live_world.STORIES), ADVICE
    for name, lines in recorded.items():
        wrong = difference(saved[name], lines)
        assert not wrong, f"the run {name}, {wrong}. {ADVICE}"


def test_a_raised_death_tells_the_story_of_a_killed_session(recorded: dict[str, Lines]) -> None:
    """The tests above raise their deaths; the recorded runs are killed. Both tell the same."""
    for name, lines in recorded.items():
        wrong = difference(lines, live_world.record(name, killed=False))
        assert not wrong, f"the run {name}, {wrong}"


def test_the_recorded_runs_die_after_every_step(recorded: dict[str, Lines]) -> None:
    """A calm session dies once after each request and each write of a bar."""

    def step(line: dict[str, Any]) -> str:
        return " ".join(str(line.get(key, "")) for key in ("event", "number", "state", "good"))

    steps = {step(line) for line in recorded["calm"]} - {"world   ", "bar   ", "stop   "}
    died = {
        step(before)
        for name, lines in recorded.items()
        if name.startswith("dies_after")
        for before, after in pairwise(lines)
        if after == {"event": "crash"}
    }
    assert steps <= died, steps - died


# -- a rule in parts ----------------------------------------------------------------------------------


def test_the_parts_of_a_rule_draw_other_cases(monkeypatch: pytest.MonkeyPatch) -> None:
    """Together they are the cases of the whole test, also when both start from the same seed: only the
    simplest example, which Hypothesis always tries first, is in both, and one part has one more."""
    monkeypatch.setattr(splitting, "CASES", 2000)
    monkeypatch.setattr(splitting, "SEED", "1")
    numbers, told = drawn(lambda rng: rng.randint(0, 2**380), size=48), []

    def test_probe(number: int) -> None:
        told.append(number)

    found = {}
    for name, run in parts_of(test_probe, numbers, (-1,), 2).items():
        run()
        found[name], told = told, []
    assert list(found) == ["part-1-of-2", "fixed-cases-1", "part-2-of-2"]
    first, fixed, second = found.values()
    assert fixed == [-1]
    assert (len(first), len(second)) == (1 + 1000, 1 + 1000 + AT_ONCE)
    assert set(first) & set(second) == {-1, 0}


def test_a_part_that_fails_names_the_command_that_repeats_it() -> None:
    """Without the stack print, which can crash pytest when the part takes more than 120 s."""

    def test_probe() -> None:
        raise ValueError("a rule is broken")

    run = splitting.in_parts(test_probe, {"part-1-of-2": test_probe})
    node = SimpleNamespace(nodeid="test_file.py::test_probe[part-1-of-2]")
    with pytest.raises(ValueError, match="a rule is broken") as failed:
        run(SimpleNamespace(node=node), "part-1-of-2")
    assert failed.value.__notes__ == [
        f"Repeat it: LOGIC_SEED={splitting.SEED} LOGIC_CASES={splitting.CASES} "
        "pytest -o faulthandler_timeout=0 'test_file.py::test_probe[part-1-of-2]'"
    ]


@pytest.mark.parametrize("left_out", [None, "part-1-of-2", "part-2-of-2", "fixed-cases-1"])
def test_a_rule_without_one_of_its_parts_does_not_pass(left_out: str | None) -> None:
    """A run of its own, as the gate starts it: a part that holds is skipped then, and for the gate a
    test that was skipped shows nothing."""
    rule = "tests/logic/test_live_session_rules.py::test_liv_r19_no_sign_in_no_order"
    command = [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-q", "-rA", rule]
    command += [] if left_out is None else [f"--deselect={rule}[{left_out}]"]
    kept = {name: value for name, value in os.environ.items() if "PYTEST_XDIST" not in name}
    done = subprocess.run(
        command,
        env={**kept, "LOGIC_CASES": "50"},
        cwd=Path(__file__).parents[2],
        capture_output=True,
        text=True,
        timeout=100,
        check=False,
    )
    assert done.returncode == 0, done.stdout
    said = Counter(word for word in done.stdout.split() if word in ("PASSED", "SKIPPED"))
    assert said["PASSED"] == (3 if left_out is None else 0), done.stdout
    assert ("nothing is shown" in done.stdout) is (left_out is not None), done.stdout
