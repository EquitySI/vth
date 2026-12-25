"""The execution run rules EXE-R1, EXE-R2 and EXE-R9 to EXE-R11 (Spec 43 section 3) on the real runtime, one test
per rule; a failure starts with the rule. A case is a story: an algorithm, what goes wrong at which
call, and how often the run is started. What a rule expects is worked out here from what the service
saw and what is on disk, never with the model.

The cases of fixed bugs are below the rules, and below them the runtime is really killed: after every
journal row and every send, for every built-in algorithm.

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

from logic.every import Drawn, drawn, every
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
    told,
)
from vector_trading.connectors.credentials import MemoryStore
from vector_trading.connectors.errors import ConnectorError
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import OrderRequest, OrderType, Side, TimeInForce
from vector_trading.connectors.service import ConnectorService
from vector_trading.services.execution.algos import BUILTIN_ALGOS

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


@every(
    stories(*ALGOS),
    TOUCH,
    CRASH,
    Story("best-bid-ask", 2, {("row", 3): "dies after"}),
    Story("best-bid-ask", 3, {("submit", 2): "dies after", ("row", 7): "dies after"}, 2),
    Story("best-bid-ask", 2, {("row", 3): "short"}),
)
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
    """The first half of EXE-R1 on its own for a price that follows the touch."""
    wrong = broken_plan_or_id(story.play())
    assert not wrong, f"EXE-R9: {story.text()}, expected {wrong}"


# ---------------------------------------------------------------------- EXE-R10


# The calls during which the time can pass, "submit" included: what the service does is not covered.
WAITS = ("snapshot", "decide", "halted", "open_orders", "cancel", "sleep", "row", "submit")


def late_story(rng: Drawn) -> Story:
    """A story in which the clock moves to the end of the window, or beside it, during a call."""
    story = story_of(ALGOS, rng)
    wait = (rng.choice(WAITS), rng.randint(1, 6))
    return story._replace(plan={**story.plan, wait: rng.choice(tuple(TIMES))})


def broken_window(world: World) -> str:
    """No child is handed over from the end of the window on. The parent only cancels children of its
    own, and its report tells what became of each child."""
    for ask in world.book.asks:
        if ask.at >= world.end:
            return f"{ask.client_order_id} held back from {world.end} s on, got {ask.at} s"
    reports = iter([attempt.report for attempt in world.book.attempts if attempt.report])
    placed: set[int] = set()  # the children that reached the venue, by any attempt
    resting: set[int] = set()
    filled: set[int] = set()
    asked: set[int] = set()  # what this attempt handed over
    halted = False
    for event in world.events:
        kind, child, answer = event["event"], event.get("child", -1), event.get("answer")
        if kind == "start":
            asked, halted = set(), False
        elif kind == "look":
            halted = event["halted"]
        elif kind == "fill":
            filled.add(child)
            resting.discard(child)
        elif kind == "submit":
            asked.add(child)
            if event["placed"]:
                placed.add(child)
                resting.add(child)
        elif kind == "cancel":
            if child not in placed:
                return f"a cancel only for a child of this parent, got one for child {child}"
            if answer == "cancelled":
                resting.discard(child)
        elif kind == "report":
            report = next(reports)
            if event["state"] == "STOPPED":
                continue
            wrong = broken_report(report, asked, placed, filled)
            if wrong:
                return wrong
            if resting and not halted:
                return f"no child of its own open at the end, got {sorted(resting)}"
    return ""


def broken_report(
    report: dict[str, Any], asked: set[int], placed: set[int], filled: set[int]
) -> str:
    """A run that was not stopped: what it did not hand over is not sent, unless an earlier attempt
    sent it, and it is DONE only with all of its quantity."""
    for row in report["slices"]:
        index, unsent = row["index"], row["plan_status"] == "not_sent"
        if unsent and index in asked:
            return f"child {index} handed over, got not_sent"
        if unsent and index in placed and not row["error"]:
            return f"child {index} sent by an earlier attempt, got not_sent without a word"
        if not unsent and index not in asked | placed:
            return f"not_sent for child {index}, got {row['plan_status']}"
    qty = sum(Decimal(row["qty"]) for row in report["slices"] if row["index"] in filled)
    state = "DONE" if qty == Decimal(report["qty"]) else "EXPIRED"
    if (report["state"], Decimal(report["filled_qty"])) != (state, qty):
        return f"{state} with {qty} filled, got {report['state']} with {report['filled_qty']}"
    return ""


SLOW_DATA = Story("market", 1, {("snapshot", 1): "slow"})
SLOW_ALGORITHM = Story("twap", 2, {("decide", 3): "slow"})
SLOW_CANCEL = Story(EXTERNAL, 2, {("cancel", 1): "slow"})
SLOW_ROW = Story("twap", 2, {("row", 5): "slow"})  # the priced child 1, right before its hand-over


@pytest.mark.parametrize(
    ("story", "sent", "filled"),
    [
        pytest.param(SLOW_DATA, 0, 0, id="slow market data"),
        pytest.param(SLOW_ALGORITHM, 1, 1, id="slow algorithm"),
        pytest.param(SLOW_CANCEL, 1, 0, id="slow cancel"),
        pytest.param(SLOW_ROW, 1, 1, id="slow journal row"),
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
    Story("market", 1, {("row", 3): "slow"}),
    Story("market", 1, {("row", 3): "at the end"}),
)
def test_exe_r10_no_child_is_handed_over_after_the_window(story: Story) -> None:
    world = story.play()
    wrong = broken_window(world)
    assert not wrong, f"EXE-R10: {story.text()}, expected {wrong}"


@pytest.mark.parametrize(("moment", "sent"), [("a second before the end", 1), ("at the end", 0)])
def test_the_window_end_itself_is_too_late(moment: str, sent: int) -> None:
    world = Story("market", 1, {("snapshot", 1): moment}).play()
    assert (world.book.now - world.end, len(world.book.orders)) == (TIMES[moment], sent)


# ---------------------------------------------------------------------- EXE-R11


def broken_family(world: World) -> str:
    """Every report tells the fills of all children of the parent, whichever attempt sent them. A run
    that ends after the window leaves none resting, unless a halt or a venue error ended it; those
    that rest are listed."""
    reports = iter([attempt.report for attempt in world.book.attempts if attempt.report])
    resting: set[int] = set()
    filled: set[int] = set()
    over = halted = late = False
    for event in world.events:
        kind, child, answer = event["event"], event.get("child", -1), event.get("answer")
        if kind == "start":
            halted = late = False
        elif kind == "window":
            over = True
        elif kind == "look":
            halted = event["halted"]
        elif kind == "decide":
            late = over and answer == "refuse"  # the algorithm refused when the window was over
        elif kind == "fill":
            filled.add(child)
            resting.discard(child)
        elif kind == "submit" and event["placed"]:
            resting.add(child)
        elif kind == "cancel" and answer == "cancelled":
            resting.discard(child)
        elif kind == "report":
            report = next(reports)
            stopped = report["state"] == "STOPPED"
            if stopped and late and report["errors"][-1]["code"] == "EXEC_NO_QUOTE":
                return "no stop by the algorithm after the window, got STOPPED"
            if resting and not stopped and not halted:
                return f"no child resting after {report['state']}, got {sorted(resting)}"
            if told(report) == -1:
                if not stopped:
                    return f"the fills read before {report['state']}, got an error"
                continue
            wrong = broken_sum(report, filled, resting)
            if wrong:
                return wrong
    return ""


def broken_sum(report: dict[str, Any], filled: set[int], resting: set[int]) -> str:
    """The report against the venue: what each child filled, their sum, and what rests."""
    total = Decimal(0)
    for row in report["slices"]:
        qty = Decimal(row["qty"]) if row["index"] in filled else Decimal(0)
        total += qty
        if Decimal(row["filled_qty"]) != qty:
            return f"child {row['index']} with {qty} filled, got {row['filled_qty']}"
        if (row["order_status"] == "NEW") != (row["index"] in resting):
            return f"{sorted(resting)} resting, got child {row['index']} {row['order_status']}"
    left = Decimal(report["qty"]) - total
    if (Decimal(report["filled_qty"]), Decimal(report["unfilled_qty"])) != (total, left):
        return f"{total} filled, {left} left, got {report['filled_qty']}, {report['unfilled_qty']}"
    if (report["state"] == "DONE") and left:
        return f"DONE only when all is filled, got {left} left"
    return ""


@every(
    stories(*ALGOS),
    Story("market", 1, {("start", 2): "slow"}, 2),
    Story("limit", 1, {("submit", 1): "dies after", ("start", 2): "slow"}, 2),
    Story(
        "limit",
        1,
        {("submit", 1): "dies after", ("start", 2): "slow", ("open_orders", 1): "halt"},
        2,
    ),
    Story("twap", 3, {("submit", 2): "dies after", ("start", 2): "halt"}, 2),
    Story(EXTERNAL, 2, {("snapshot", 3): "slow", ("decide", 3): "refuse"}),
    Story("limit", 1, {("cancel", 1): "unknown"}),
    Story("market", 1, {("submit", 1): "no answer"}),
    Story("market", 1, {("submit", 1): "no answer", ("fills", 1): "refused"}),
)
def test_exe_r11_a_report_counts_all_children_and_leaves_none_resting(story: Story) -> None:
    wrong = broken_family(story.play())
    assert not wrong, f"EXE-R11: {story.text()}, expected {wrong}"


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
    the window or the algorithm ended it, or nothing was left to ask for."""
    asked, over, finished = 0, False, False
    filled: set[int] = set()
    for event in world.events:
        if event["event"] == "start":
            asked, finished = 0, False
        elif event["event"] == "window":
            over = True
        elif event["event"] == "submit":
            asked += 1
        elif event["event"] == "fill":
            filled.add(event["child"])
        elif event.get("answer") == "finish":
            finished = True
        nothing_left = asked == 0 and len(filled) == world.slices
        excused = asked == world.slices or over or finished or nothing_left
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
    Story("twap", 1, {("decide", 1): "refuse", ("fills", 1): "halted"}),
)
def test_exe_r2_a_finished_or_halted_run_writes_nothing(story: Story) -> None:
    world = story.play()
    wrong = next(filter(None, map(broken_end, attempts(world))), "") or broken_skip(world)
    assert not wrong, f"EXE-R2: {story.text()}, expected {wrong}"
    for attempt in world.book.attempts:
        cause = attempt.report.get("errors", [])[-1:]  # what stopped the run is its last error
        halted = [error["code"] for error in cause] == ["CONNECTOR_HALTED"]
        assert attempt.end not in FINAL or attempt.report["halted"] == halted, story.text()


# ---------------------------------------------------------------------- cases of fixed bugs (issue 1201)


def test_a_rerun_goes_on_after_the_touch_moved() -> None:
    """Child 0 is sent, the process dies, the touch moves. The rerun repeats child 0 as it was priced
    and sends child 1."""
    world = TOUCH.play()
    assert [len(world.orders_of(index)) for index in range(2)] == [1, 1]
    prices = [ask.request.limit_price for ask in world.book.asks]
    assert prices[0] == prices[1] != prices[2]
    assert [ask.answer for ask in world.book.asks] == ["sent", "duplicate", "sent"]


def test_a_priced_child_that_was_never_sent_keeps_its_price() -> None:
    """Nobody can know that the process died before the hand-over and not after it."""
    world = World("best-bid-ask", 1, {("row", 3): "dies after"})
    world.start()
    assert world.book.asks == []
    world.start()
    assert [(ask.answer, ask.request.limit_price) for ask in world.book.asks] == [
        ("sent", PRICE + Decimal("0.01"))
    ]


def test_a_filled_parent_stays_done_after_the_window() -> None:
    """The run is DONE. The same command after the window says so again, and sends nothing."""
    world = Story("market", 1, {("start", 2): "slow"}, 2).play()
    assert (world.book.attempts[0].end, len(world.book.filled)) == ("DONE", 1)
    again = world.book.attempts[1]
    assert (again.end, Decimal(again.report["filled_qty"])) == ("DONE", 1)
    assert [ask.attempt for ask in world.book.asks] == [1]


def test_a_filled_parent_is_done_at_once_inside_the_window() -> None:
    """Both children are filled at the first two moments; the rerun hands over nothing again."""
    world = World("twap", 2)
    assert [world.start().end, world.start().end] == ["DONE", "DONE"]
    assert [ask.attempt for ask in world.book.asks] == [1, 1]
    report = world.book.attempts[1].report
    assert [row["plan_status"] for row in report["slices"]] == ["duplicate", "duplicate"]
    assert (report["totals"]["duplicate"], report["totals"]["not_sent"]) == (2, 0)


def test_a_rerun_after_the_window_leaves_no_child_resting() -> None:
    """A limit child rests, the process dies, the rerun starts after the window: EXPIRED, and the
    child is cancelled."""
    world = Story("limit", 1, {("submit", 1): "dies after", ("start", 2): "slow"}, 2).play()
    again = world.book.attempts[1]
    assert again.end == "EXPIRED"
    assert world.resting() == []
    row = again.report["slices"][0]
    assert (row["plan_status"], row["order_status"]) == ("duplicate", "CANCELED")


def test_a_halted_rerun_lists_the_child_that_rests() -> None:
    """The same with a halt: nothing is cancelled, and the report shows the child."""
    plan = {("submit", 1): "dies after", ("start", 2): "slow", ("open_orders", 1): "halt"}
    world = World("limit", 1, plan)
    world.start()
    again = world.start()
    assert [event for event in world.events if event["event"] == "cancel"] == []
    assert world.resting() == [f"{PARENT}-0000"]
    assert again.report["slices"][0]["order_status"] == "NEW"


def test_a_child_that_may_have_been_sent_is_not_called_unsent_in_silence() -> None:
    """Child 0 is sent and cancelled by processes that die before they write it down: the venue shows
    nothing of it. Child 1 was never priced."""
    plan = {("submit", 1): "dies after", ("start", 2): "slow", ("cancel", 1): "dies after"}
    world = World(EXTERNAL, 2, plan)
    world.start()
    world.start()
    rows = world.start().report["slices"]
    assert [row["plan_status"] for row in rows] == ["not_sent", "not_sent"]
    assert "may have sent" in rows[0]["error"]
    assert rows[1]["error"] is None


def test_no_market_data_is_read_after_the_window() -> None:
    """The last child is sent and the window is over: a failing read must not stop the cancels."""
    world = World("limit", 1, {("submit", 1): "slow", ("snapshot", 2): "refused"})
    assert world.start().end == "EXPIRED"
    assert (world.book.calls["snapshot"], world.resting()) == (1, [])


def test_a_cancel_the_venue_does_not_know_stops_the_run() -> None:
    """ORDER_UNKNOWN for a child that still rests is a venue error, not the end of the child."""
    world = World("limit", 1, {("cancel", 1): "unknown"})
    attempt = world.start()
    assert (attempt.end, attempt.report["errors"][-1]["code"]) == ("STOPPED", "ORDER_UNKNOWN")
    row = attempt.report["slices"][0]
    assert (row["plan_status"], row["order_status"]) == ("sent", "NEW")
    assert world.start().end == "EXPIRED"
    assert world.resting() == []


def test_fills_that_cannot_be_read_are_not_reported_as_zero_in_silence() -> None:
    """The submit has no answer and the fills cannot be read: the report says that it does not know."""
    world = World("market", 1, {("submit", 1): "no answer", ("fills", 1): "refused"})
    report = world.start().report
    assert [error["code"] for error in report["errors"]] == ["VENUE_UNAVAILABLE", "ORDER_UNKNOWN"]
    assert report["errors"][0]["details"]["field"] == "filled_qty"


@pytest.mark.parametrize("row", [1, 3, 4], ids=["plan", "priced child", "sent child"])
def test_a_row_that_is_cut_is_written_to_its_end(row: int) -> None:
    """The disk takes half of a row and says so: the rest follows before anything is sent."""
    world = Story("best-bid-ask", 1, {("row", row): "short"}).play()
    assert [ask.row_on_disk for ask in world.book.asks if ask.row_on_disk != "a"] == []
    assert world.book.attempts[-1].end != "EXEC_PARENT_CONFLICT"
    assert len(world.book.orders) == 1


def before_the_change(world: World) -> None:
    """The journal as it was before the row of the priced child existed."""
    lines = world.path.read_bytes().splitlines(keepends=True)
    world.path.write_bytes(b"".join(line for line in lines if b'"row":"slice_priced"' not in line))


@pytest.mark.parametrize(
    ("algo", "end", "sent"), [("twap", "DONE", 2), ("best-bid-ask", "STOPPED", 1)]
)
def test_an_older_journal_still_loads(algo: str, end: str, sent: int) -> None:
    """It has no rows of priced children. A planned price is the same again; a price from the touch
    is another one, and the run stops as before, however often it is started."""
    world = World(algo, 2, {("submit", 1): "dies after"})
    world.start()
    before_the_change(world)
    for _ in range(2):
        again = world.start()
        assert (again.end, len(world.book.orders)) == (end, sent)
        assert end == "DONE" or again.report["errors"][-1]["code"] == "ORDER_DUPLICATE"


# ---------------------------------------------------------------------- the runtime is really killed


def steps(algo: str) -> list[tuple[str, int]]:
    """Every journal row and every send of a run in which nothing goes wrong."""
    calm = World(algo, 2)
    calm.start()
    return [(port, n) for port in ("row", "submit") for n in range(1, calm.book.calls[port] + 1)]


BUILT_IN = sorted(BUILTIN_ALGOS)


@pytest.mark.parametrize("late", [False, True], ids=["inside the window", "after the window"])
@pytest.mark.parametrize("algo", BUILT_IN)
def test_a_killed_run_is_taken_up_by_the_next(algo: str, late: bool) -> None:
    """SIGKILL after each journal row and each send; then the same command again. With ``late`` the
    window ends in between."""
    for port, number in steps(algo):
        plan: Plan = {(port, number): "dies after"}
        world = World(algo, 2, {**plan, **({("start", 2): "slow"} if late else {})}, killed=True)
        assert world.start().end == "died"
        again = world.start()
        story = f"{algo}, killed after {port} {number}"
        assert again.end in ("DONE", "EXPIRED"), story
        assert [len(world.orders_of(n)) for n in range(world.slices)] <= [1] * world.slices, story
        assert Decimal(again.report["filled_qty"]) == len(world.book.filled), story
        assert (world.resting(), broken_family(world)) == ([], ""), story
        if not late and world.book.attempts[1].at < world.end:
            assert len(world.book.orders) == world.slices, story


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
            order_proof=lambda connector_id, cls: None,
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
