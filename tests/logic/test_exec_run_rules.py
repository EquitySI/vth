"""The execution run rules EXE-R1, EXE-R2, EXE-R9 and EXE-R10 (Spec 43 section 3) on the real runtime, one test
per rule; a failure starts with the rule. A case is a story: an algorithm, what goes wrong at which
call, and how often the run is started. What a rule expects is worked out here from what the service
saw and what is on disk, never with the model.

The cases of open bugs are below the rules: each one is expected to fail and names its issue. Whoever
fixes the bug removes the mark.

The short cases of EXE-R10 stand between the long tests, because pytest-xdist hands two neighbours to
one worker: two long ones would run one after the other."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from datetime import timedelta
from decimal import Decimal
from itertools import pairwise
from pathlib import Path
from typing import Any, NamedTuple

import pytest

from logic.every import Drawn, drawn, every, known_broken
from logic.exec_adapter import EXTERNAL, at
from logic.exec_world import (
    ALGOS,
    BY_PLAN,
    CONSTRAINTS,
    MOMENTS,
    PARENT,
    PRICE,
    TARGET,
    TIMES,
    Plan,
    Ports,
    World,
    index_of,
    moments,
)
from vector_trading.connectors.credentials import MemoryStore
from vector_trading.connectors.errors import ConnectorError
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import OrderRequest, OrderType, Side, TimeInForce
from vector_trading.connectors.service import ConnectorService

RESUMES = "https://github.com/EquitySI/vth/issues/1201"
FINAL = ("DONE", "EXPIRED", "STOPPED")
LAST_ROWS = {"run_done": "DONE", "run_expired": "EXPIRED", "run_stopped": "STOPPED"}
REFUSALS = ("halted", "cap", "error")  # answers of the service that send nothing, whatever the id
PORTS = sorted(MOMENTS)


class Story(NamedTuple):
    algo: str
    slices: int
    plan: Plan
    starts: int = 1
    limit: bool = False

    def play(self) -> World:
        world = World(self.algo, self.slices, self.plan, limit=self.limit).play(self.starts)
        assert not world.book.after_death, f"a dead process called {world.book.after_death}"
        return world

    def text(self) -> str:
        return f"{self.algo}, {self.slices} slices, {self.starts} starts, {moments(self.plan)}"


def story_of(algos: tuple[str, ...], rng: Drawn) -> Story:
    algo, slices, starts = rng.choice(algos), rng.randint(1, 3), rng.randint(1, 3)
    plan = {}
    for _ in range(rng.randint(0, 4)):
        port = rng.choice(PORTS)
        plan[(port, rng.randint(1, 6))] = rng.choice(MOMENTS[port])
    return Story(algo, slices, plan, starts, bool(rng.randint(0, 1)))


def stories(*algos: str) -> Any:
    return drawn(lambda rng: story_of(algos, rng), 32)


# ---------------------------------------------------------------------- EXE-R1 and EXE-R9


def broken_plan_or_id(world: World) -> str:
    """The first half: no child before its plan row, and no child twice."""
    for ask in world.book.asks:
        content = world.book.attempts[ask.attempt - 1].content
        if ask.row_on_disk != content:
            return f"the plan row {content} on disk before a child, got {ask.row_on_disk}"
        if index_of(ask.client_order_id) < 0:
            return f"an id {PARENT}-<index>, got {ask.client_order_id}"
    for index in range(world.slices):
        if len(world.orders_of(index)) > 1:
            return f"one order for child {index}, got {len(world.orders_of(index))}"
    planned = ""  # the content of the first plan row on disk: later starts are held to it
    for event, then in pairwise(world.events):
        if event.get("row") == "plan":
            planned = planned or event["content"]
        other = event["event"] == "start" and planned not in ("", event["content"])
        if other and then["event"] != "refused":
            return f"EXEC_PARENT_CONFLICT for another content, got {then}"
    for number, attempt in enumerate(world.book.attempts, 1):
        sent = [ask for ask in world.book.asks if ask.attempt == number]
        if attempt.end == "EXEC_PARENT_CONFLICT" and sent:
            return f"nothing sent after EXEC_PARENT_CONFLICT, got {len(sent)}"
    return ""


def broken_resume(world: World) -> str:
    """The second half: a sent child answers ``duplicate``, and the last start, in which nothing goes
    wrong, sends what is missing."""
    acked: set[str] = set()
    for ask in world.book.asks:
        if ask.client_order_id in acked and ask.answer not in ("duplicate", *REFUSALS):
            return f"duplicate for the sent child {ask.client_order_id}, got {ask.answer}"
        if ask.answer == "sent":
            acked.add(ask.client_order_id)
    last = world.book.attempts[-1]
    nobody_knows = any(not known for _, known in world.book.reserved.values())
    if last.end == "EXEC_PARENT_CONFLICT" or last.at >= world.end or nobody_knows:
        return ""
    for index in range(world.slices):
        if len(world.orders_of(index)) != 1:
            return f"child {index} sent by the last start, got {len(world.orders_of(index))} orders"
    return ""


CRASH = Story("twap", 2, {("submit", 1): "dies after"})
TOUCH = Story("best-bid-ask", 2, {("submit", 1): "dies after"})


@known_broken(RESUMES)
@every(stories(*ALGOS), TOUCH, CRASH)
def test_exe_r1_a_rerun_sends_each_child_once(story: Story) -> None:
    world = story.play()
    wrong = broken_plan_or_id(world) or broken_resume(world)
    assert not wrong, f"EXE-R1: {story.text()}, expected {wrong}"


@every(
    stories(*BY_PLAN, EXTERNAL),
    CRASH,
    Story("market", 1, {("row", 1): "dies after"}),
    Story("limit", 1, {("row", 2): "dies after"}),
    Story("vwap", 3, {("row", 4): "dies after", ("submit", 4): "dies after"}, 2),
    Story("twap", 2, {("row", 1): "torn"}),
    Story("twap", 2, {("submit", 1): "dies after", ("start", 2): "other content"}, 2),
    Story("market", 1, {("row", 1): "disk full", ("start", 2): "other content"}, 2),
)
def test_exe_r9_a_rerun_with_planned_prices_sends_each_child_once(story: Story) -> None:
    world = story.play()
    wrong = broken_plan_or_id(world) or broken_resume(world)
    assert not wrong, f"EXE-R9: {story.text()}, expected {wrong}"


@every(stories("best-bid-ask"), TOUCH)
def test_exe_r9_no_algorithm_sends_before_its_plan_or_twice(story: Story) -> None:
    """What still holds of EXE-R1 for a price that follows the touch: it must not get lost while the
    whole rule is known broken."""
    wrong = broken_plan_or_id(story.play())
    assert not wrong, f"EXE-R9: {story.text()}, expected {wrong}"


# ---------------------------------------------------------------------- EXE-R10


# The calls during which the time can pass, "submit" included: what the service does is not covered.
WAITS = ("snapshot", "decide", "halted", "open_orders", "cancel", "sleep", "submit")


def late_story(rng: Drawn) -> Story:
    """A story in which the clock moves to the end of the window, or beside it, during a call."""
    story = story_of(ALGOS, rng)
    wait = (rng.choice(WAITS), rng.randint(1, 6))
    return story._replace(plan={**story.plan, wait: rng.choice(tuple(TIMES))})


def broken_window(world: World) -> str:
    """No child is handed over from the end of the window on. The parent only cancels children that
    this attempt sent, and its report tells what became of each child."""
    for ask in world.book.asks:
        if ask.at >= world.end:
            return f"{ask.client_order_id} held back from {world.end} s on, got {ask.at} s"
    reports = iter([attempt.report for attempt in world.book.attempts if attempt.report])
    resting: set[int] = set()
    filled: set[int] = set()
    asked: set[int] = set()
    own: set[int] = set()  # sent by this attempt, and no cancel has answered
    halted = False
    for event in world.events:
        kind, child, answer = event["event"], event.get("child", -1), event.get("answer")
        if kind == "start":
            asked, own, halted = set(), set(), False
        elif kind == "look":
            halted = event["halted"]
        elif kind == "fill":
            filled.add(child)
            resting.discard(child)
        elif kind == "submit":
            asked.add(child)
            if event["placed"]:
                resting.add(child)
            if answer in ("sent", "duplicate"):
                own.add(child)
        elif kind == "cancel":
            if child not in own:
                return f"a cancel only for a child of this attempt, got one for child {child}"
            if answer in ("cancelled", "not open"):
                own.discard(child)
            if answer == "cancelled":
                resting.discard(child)
        elif kind == "report":
            report = next(reports)
            if event["state"] == "STOPPED":
                continue
            wrong = broken_report(report, asked, filled)
            if wrong:
                return wrong
            if own & resting and not halted:
                return f"no child of its own open at the end, got {sorted(own & resting)}"
    return ""


def broken_report(report: dict[str, Any], asked: set[int], filled: set[int]) -> str:
    """A run that was not stopped: what it did not hand over is not sent, and it is DONE only with all
    of its quantity."""
    for row in report["slices"]:
        if (row["plan_status"] == "not_sent") == (row["index"] in asked):
            return f"not_sent for all but {sorted(asked)}, got {row['plan_status']}"
    qty = sum(Decimal(row["qty"]) for row in report["slices"] if row["index"] in asked & filled)
    state = "DONE" if qty == Decimal(report["qty"]) else "EXPIRED"
    if (report["state"], Decimal(report["filled_qty"])) != (state, qty):
        return f"{state} with {qty} filled, got {report['state']} with {report['filled_qty']}"
    return ""


SLOW_DATA = Story("market", 1, {("snapshot", 1): "slow"})
SLOW_ALGORITHM = Story("twap", 2, {("decide", 3): "slow"})
SLOW_CANCEL = Story(EXTERNAL, 2, {("cancel", 1): "slow"})


@pytest.mark.parametrize(
    ("story", "sent", "filled"),
    [
        pytest.param(SLOW_DATA, 0, 0, id="slow market data"),
        pytest.param(SLOW_ALGORITHM, 1, 1, id="slow algorithm"),
        pytest.param(SLOW_CANCEL, 1, 0, id="slow cancel"),
    ],
)
def test_a_child_held_back_at_the_window_end_expires(story: Story, sent: int, filled: int) -> None:
    """The wait before the last child passes the window's end: that child is not sent, and the run ends
    like any other whose window is over."""
    world = World(story.algo, story.slices, story.plan)
    attempt = world.start()
    assert [index_of(ask.client_order_id) for ask in world.book.asks] == list(range(sent))
    assert attempt.end == "EXPIRED"
    assert Decimal(attempt.report["filled_qty"]) == filled
    assert attempt.report["slices"][-1]["plan_status"] == "not_sent"
    assert attempt.report["errors"][-1]["code"] == "EXEC_UNFILLED"
    assert world.events[-2] == {"event": "row", "row": "run_expired"}
    assert world.resting() == []


@every(
    drawn(late_story, 32),
    SLOW_DATA,
    SLOW_ALGORITHM,
    SLOW_CANCEL,
    Story("market", 1, {("snapshot", 1): "at the end"}),
    Story("market", 1, {("snapshot", 1): "a second before the end"}),
    Story(EXTERNAL, 2, {("open_orders", 1): "slow"}),
    Story("limit", 1, {("submit", 1): "slow"}),
)
def test_exe_r10_no_child_is_handed_over_after_the_window(story: Story) -> None:
    world = story.play()
    wrong = broken_window(world)
    assert not wrong, f"EXE-R10: {story.text()}, expected {wrong}"


@pytest.mark.parametrize(("moment", "sent"), [("a second before the end", 1), ("at the end", 0)])
def test_the_window_end_itself_is_too_late(moment: str, sent: int) -> None:
    world = Story("market", 1, {("snapshot", 1): moment}).play()
    assert (world.book.now - world.end, len(world.book.orders)) == (TIMES[moment], sent)


# ---------------------------------------------------------------------- EXE-R2


def attempts(world: World) -> Iterator[list[dict[str, Any]]]:
    """The events of each start of the run."""
    starts = [n for n, event in enumerate(world.events) if event["event"] == "start"]
    for start, stop in zip(starts, [*starts[1:], len(world.events)], strict=True):
        yield world.events[start:stop]


def broken_end(events: list[dict[str, Any]]) -> str:
    """After its last row, a halt or a venue error an attempt writes nothing at the venue."""
    state, stopped = "", ""
    asked: list[int] = []
    for number, event in enumerate(events):
        kind = event["event"]
        if kind in ("submit", "cancel"):
            if state or stopped:
                return f"nothing written after {state or stopped}, got a {kind}"
            if kind == "submit":
                asked.append(event["child"])
                if event["placed"] and event["units"] != 1:
                    return f"child {event['child']} of its planned size, got {event['units']}"
        if event.get("answer") in ("halted", "error", "other"):
            stopped = event["answer"]
        if event.get("answer") == "cap":
            row = next((e["row"] for e in events[number:] if e["event"] == "row"), "slice_skipped")
            if row != "slice_skipped":
                return f"slice_skipped after a cap refusal, got {row}"
        if event.get("row") in LAST_ROWS:
            if state:
                return f"one last row, got {state} and {event['row']}"
            state = LAST_ROWS[event["row"]]
            if stopped and state != "STOPPED":
                return f"STOPPED after {stopped}, got {state}"
        if kind == "report" and event["state"] != state:
            return f"the state {state} of the last row in the report, got {event['state']}"
    if asked != list(range(len(asked))):
        return f"each child asked for once and in order, got {asked}"
    return ""


def broken_skip(world: World) -> str:
    """A cap refusal skips its slice only: a run that was not stopped has asked for every child, unless
    the window or the algorithm ended it."""
    asked, over, finished = 0, False, False
    for event in world.events:
        if event["event"] == "start":
            asked, finished = 0, False
        elif event["event"] == "window":
            over = True
        elif event["event"] == "submit":
            asked += 1
        elif event.get("answer") == "finish":
            finished = True
        excused = asked == world.slices or over or finished
        if event.get("row") in ("run_done", "run_expired") and not excused:
            return f"all {world.slices} children asked for before {event['row']}, got {asked}"
    return ""


HALT = Story(EXTERNAL, 3, {("submit", 2): "halt"})


@every(
    stories(*ALGOS),
    HALT,
    Story(EXTERNAL, 4, {("submit", 3): "halt"}),
    Story("best-bid-ask", 3, {("cancel", 1): "halted"}),
    Story("limit", 1, {("sleep", 1): "halt"}),
    Story("twap", 3, {("submit", 2): "cap"}),
    Story("twap", 2, {("submit", 1): "refused"}),
    Story("market", 1, {("start", 2): "slow"}, 2),
)
def test_exe_r2_a_finished_or_halted_run_writes_nothing(story: Story) -> None:
    world = story.play()
    wrong = next(filter(None, map(broken_end, attempts(world))), "") or broken_skip(world)
    assert not wrong, f"EXE-R2: {story.text()}, expected {wrong}"
    for attempt in world.book.attempts:
        halted = any(
            error["code"] == "CONNECTOR_HALTED" for error in attempt.report.get("errors", ())
        )
        assert attempt.end not in FINAL or attempt.report["halted"] == halted, story.text()


# ---------------------------------------------------------------------- cases of open bugs


@pytest.mark.xfail(strict=True, raises=AssertionError, reason=f"known broken: {RESUMES}, case A")
def test_a_rerun_goes_on_after_the_touch_moved() -> None:
    """Child 0 is sent, the process dies, the touch moves. The rerun gets ORDER_DUPLICATE and stops."""
    world = TOUCH.play()
    assert [len(world.orders_of(index)) for index in range(2)] == [1, 1]


@pytest.mark.xfail(strict=True, raises=AssertionError, reason=f"known broken: {RESUMES}, case B")
def test_a_filled_parent_stays_done_after_the_window() -> None:
    """The run is DONE. The same command after the window says EXPIRED, filled 0."""
    world = Story("market", 1, {("start", 2): "slow"}, 2).play()
    assert (world.book.attempts[0].end, len(world.book.filled)) == ("DONE", 1)
    again = world.book.attempts[1]
    assert (again.end, Decimal(again.report["filled_qty"])) == ("DONE", 1)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason=f"known broken: {RESUMES}, case C")
def test_a_rerun_after_the_window_leaves_no_child_resting() -> None:
    """A limit child rests, the process dies, the rerun starts after the window: EXPIRED, but the child
    still rests."""
    world = Story("limit", 1, {("submit", 1): "dies after", ("start", 2): "slow"}, 2).play()
    assert world.book.attempts[1].end == "EXPIRED"
    assert world.resting() == []


@pytest.mark.xfail(
    strict=True, raises=AssertionError, reason=f"known broken: {RESUMES}, short write"
)
def test_a_plan_row_that_is_cut_sends_nothing() -> None:
    """The disk takes half of the plan row and says so; the run goes on and sends."""
    world = Story("market", 1, {("row", 1): "short"}).play()
    assert [ask.row_on_disk for ask in world.book.asks if ask.row_on_disk != "a"] == []


# ---------------------------------------------------------------------- what the model relies on


class Venue(FakeConnector):
    """The fake connector with its book in memory; it counts what it is asked to place."""

    placed: list[str]

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **(kwargs | {"root": None}))

    async def submit(self, request: OrderRequest) -> Any:
        Venue.placed.append(request.client_order_id)
        return await super().submit(request)


def order(index: int, price: Decimal = PRICE, qty: int = 1) -> OrderRequest:
    return OrderRequest(
        client_order_id=f"{PARENT}-{index:04d}",
        symbol=CONSTRAINTS.symbol,
        side=Side.BUY,
        type=OrderType.LIMIT,
        qty=Decimal(qty),
        limit_price=price,
        tif=TimeInForce.GTC,
        reduce_only=False,
        note=f"exec:{PARENT}",
    )


# (what is sent, whether the account is halted): new, again, another price, over the cap, halted
SENT = [
    (order(0), False),
    (order(0), False),
    (order(0, PRICE + 1), False),
    (order(1, qty=50), False),
    (order(1), True),
    (order(1), False),
    (order(1), False),
]


async def answers(service: Any, halt: Any) -> list[str]:
    got = []
    for request, halted in SENT:
        halt(halted)
        try:
            result = await service.submit(TARGET_OF[type(service)], request, dry_run=False)
            got.append("duplicate" if result["ack"].get("duplicate") else "sent")
        except ConnectorError as error:
            got.append(error.code)
    return got


TARGET_OF = {ConnectorService: "fake:main", Ports: TARGET}


def test_the_scripted_service_answers_like_the_real_one(tmp_path: Path) -> None:
    """The model and the runs above rely on this: ``ConnectorService`` hands an id to the connector once,
    answers a repeat with ``duplicate``, and sends nothing with any other answer."""
    Venue.placed = []

    async def real() -> list[str]:
        service = ConnectorService(
            tmp_path,
            store=MemoryStore(),
            clock=lambda: at(0) + timedelta(hours=9),
            monotonic=lambda: 0.0,
            connectors={"fake": Venue},
        )
        service.add_account(
            "fake:main",
            environment="sandbox",
            fields={"api_key": "public-key-1234", "api_secret": "secret-value-1234"},
            max_order_value=PRICE * 2,
            caps_currency="USDT",
        )
        await service.auth("fake:main")

        def halt(on: bool) -> None:
            if on:
                service.halt("fake:main", "test")
            elif service.halted("fake:main"):
                service.resume("fake:main")

        return await answers(service, halt)

    world = World(EXTERNAL, 2, {("submit", 4): "cap"})
    scripted = asyncio.run(answers(Ports(world, "a"), world.set_halt))
    expected = ["sent", "duplicate", "ORDER_DUPLICATE", "ORDER_CONSTRAINT", "CONNECTOR_HALTED"]
    expected += ["sent", "duplicate"]
    assert scripted == expected
    assert asyncio.run(real()) == expected
    assert Venue.placed == [f"{PARENT}-0000", f"{PARENT}-0001"]
    assert [o.client_order_id for o in world.book.orders] == Venue.placed
