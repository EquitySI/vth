"""The rules of FINAL-5704 on the real live session (Spec 33 section 14.9), one test per rule; a failure
starts with the rule. A case is a story: what goes wrong at which call, when the venue is away, when
the sign-in ends and returns. What a rule expects is worked out here from what the venue saw and what
was on disk, never from what the session says of itself.

``LIV-R10``: nothing new before every answer. ``LIV-R14``: an id goes out once. ``LIV-R15``: only
reads are repeated, only before the claim, and no bar is decided late. ``LIV-R19``: no sign-in, no
order. Below them the process dies before and after every file write and every request.
"""

from __future__ import annotations

from collections import Counter

import pytest

from logic.every import Drawn, drawn, every
from logic.live_world import HOUR, MOMENTS, START, Event, Story, World, played

Order = tuple[int, int]
#: How often a session calls each port within a story, about: a fault beyond it never comes.
CALLS = {"state": 24, "line": 7, "reserve": 7, "audit": 7, "account": 7, "find": 4, "submit": 7,
         "sleep": 20}  # fmt: skip


def story_of(rng: Drawn) -> Story:
    plan = {}
    for _ in range(rng.randint(0, 4)):
        port = rng.choice(sorted(MOMENTS))
        what = rng.choice(MOMENTS[port])
        if "hangs" in what and rng.randint(0, 9):  # each costs 50 ms of real time
            what = "no answer"
        plan[(port, rng.randint(1, CALLS[port]))] = what
    bars = rng.randint(2, 4)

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
        step=rng.choice((600, 1500)),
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
            refused = event.at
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
    refused = [event.at for event in world.book.events if event.what == "refused"]
    if refused and not any(until > refused[-1] for _, until in world.story.out):
        return  # nobody signed in again
    trouble = [event.at for event in world.book.events if event.what in ("trouble", "start")]
    quiet = max([*trouble, *(until for _, until in (*world.story.away, *world.story.out))])
    done = Counter(orders(world, "answer"))
    for bar in range(1, world.story.bars + 1):
        if bar * HOUR > quiet + HOUR:
            wanted = [(bar, number) for number in range(1, world.story.orders + 1)]
            assert all(done[order] == 1 for order in wanted), f"{bar} is left out\n{told(world)}"


def every_rule(world: World) -> None:
    for check in (r10, r14, r15, r19, goes_on):
        check(world)


STORIES = drawn(story_of, size=48)
SETTLE = {("submit", 2): "lost"}  # order 2 of the first bar has no answer
KILLED = {("submit", 3): "dies after"}


@every(STORIES, Story(SETTLE), Story(KILLED, orders=5), Story({("submit", 1): "no answer"}))
def test_liv_r10_nothing_new_before_every_answer(story: Story) -> None:
    with played(story) as world:
        r10(world)
        goes_on(world)


@every(STORIES, Story(SETTLE), Story(KILLED, orders=5), Story({("reserve", 2): "dies after"}))
def test_liv_r14_an_id_goes_out_once(story: Story) -> None:
    with played(story) as world:
        r14(world)
        goes_on(world)


@every(
    STORIES,
    Story(away=((HOUR, HOUR + 1500),)),
    Story(away=((HOUR, 2 * HOUR + 60),)),
    Story({("account", 2): "no answer"}),
    Story({("sleep", 5): "dies after"}, down=HOUR),
)
def test_liv_r15_a_wait_never_decides_a_bar_late(story: Story) -> None:
    with played(story) as world:
        r15(world)
        goes_on(world)


@every(
    STORIES,
    Story(out=((2 * HOUR + 1800, 2 * HOUR + 2700),), step=60),
    Story(out=((HOUR + 5, 3 * HOUR),)),
    Story({("submit", 1): "signed out"}, out=((2 * HOUR, 3 * HOUR),)),
)
def test_liv_r19_no_sign_in_no_order(story: Story) -> None:
    with played(story) as world:
        r19(world)
        goes_on(world)


# -- the cases of the rules, with their numbers ----------------------------------------------------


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


def test_a_crash_after_order_three_of_five() -> None:
    """LIV-R14: ids 1 to 3 once each, 4 and 5 never, the next bar gets new ids."""
    with played(Story(KILLED, orders=5, bars=2)) as world:
        every_rule(world)
        assert orders(world, "submit") == [(1, 1), (1, 2), (1, 3)] + [(2, n) for n in range(1, 6)]


def test_the_venue_is_back_in_time_and_too_late() -> None:
    """LIV-R15, bars of 1 h: back 25 minutes after the bar: decided once. Back when the next bar is
    there: only that one."""
    with played(Story(away=((HOUR, HOUR + 1500),), bars=2, step=60)) as world:
        assert [event.bar for event in world.book.events if event.what == "decide"] == [1, 2]
    with played(Story(away=((HOUR, 2 * HOUR + 60),), bars=2, step=60)) as world:
        assert [event.bar for event in world.book.events if event.what == "decide"] == [2]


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
                died = "crash" in {event.what for event in world.book.events}
                # A slow PC writes one state more while a read runs, so the last step may not come.
                assert died or world.book.calls[port] < number, told(world)
