"""The rules of the runs of a live session (Spec 43 section 3): ``EXP-R13`` and ``EXP-R17``,
``EXP-R2`` with the choice of a strategy, ``LIV-R18`` with runs, and ``EXP-R4`` to ``EXP-R9`` again
over many bars. A failure starts with the rule.

The first part works ``services.live_profile_runs`` bar by bar on the venue of ``profile_world``.
Only what that venue holds is checked: what it got, when, and what it filled. What is due and what
may go out is worked out here. The second part runs whole live sessions on the venue of
``venue_double``.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import math
import shutil
import sys
import tempfile
from collections.abc import Callable, Iterator, Mapping, Sequence
from datetime import datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any
from unittest import mock

import httpx
import pytest
from exec_algos import EvenSteps, installed
from hypothesis import Phase, example, given, settings
from hypothesis import strategies as st

from logic import profile_world
from logic.every import AT_ONCE, CASES, drawn, examples_of
from logic.exec_cases import Draws, often
from logic.profile_world import ACCOUNT, PROFILE, START, Died, World, quick
from logic.profile_world import told as profile_world_told
from logic.test_exec_profile_run_rules import (
    CANCEL_FATES,
    DEATHS,
    SEND_FATES,
    as_accepted,
    seconds,
)
from tests.cli.test_live_session import KEY, _clean, at  # noqa: F401
from tests.python.test_live_profile import TEN, Desk, follow
from vector_trading.connectors.errors import ConnectorError
from vector_trading.connectors.models import Side
from vector_trading.services import live_profile, live_session
from vector_trading.services.execution import profile_choice
from vector_trading.services.execution.errors import ExecutionProfileMissing
from vector_trading.services.execution.profiles import store
from vector_trading.services.execution.trading_clock import as_decimal
from vector_trading.services.live_profile_runs import Item, Runs, Wanted
from vector_trading.services.strategies import db as strategy_db

SECOND, MINUTE = timedelta(seconds=1), timedelta(minutes=1)
SYMBOLS = ("AAA", "BBB")
#: What a bar wants to hold of a symbol.
TARGETS = (0, 0, 4, 10, 20, -5)
#: Whole sessions take seconds each, so a run of the gate draws fewer of them.
SESSIONS = max(10, CASES // 50)
#: About the requests of a session of four bars: what may happen at any of them.
REQUESTS = 230

# ---------------------------------------------------------------------- many bars of the runs


def draw_bars(rng: Draws) -> dict[str, Any]:
    """Bars of one minute and what each wants to hold, the profile, and what goes wrong."""
    names = SYMBOLS[: rng.randint(1, 2)]
    held = {name: rng.choice(TARGETS) for name in names}
    bars: list[dict[str, int] | None] = []
    for _ in range(rng.randint(3, 9)):
        held = {name: old if often(rng, 65) else rng.choice(TARGETS) for name, old in held.items()}
        if len(names) == 2 and often(rng, 15):  # one is sold to make room for the other
            held = dict(zip(names, reversed(held.values()), strict=True))
        bars.append(held if often(rng, 92) else None)  # a bar that does not come
    slices, pace, kept = rng.choice((2, 5, 10)), rng.choice((60, 60, 20)), rng.choice((20, 5))
    after = slices * pace + kept + rng.choice((0, 30, 240))
    at_end = rng.choice(("last-order", "cancel", "leave"))
    rests = often(rng, 70)
    changes = {
        "window": f"{slices * pace}s",
        "pace": f"{pace}s",
        "after": f"{after}s",
        "at_end": at_end,
        "last_order_before": f"{kept}s" if at_end == "last-order" else "none",
        "first": "passive" if rests else "cross",
        "rest_for": f"{rng.choice((pace, 5))}s" if rests else "none",
        "cross_when_behind": str(rng.randint(1, 3)) if rests and often(rng, 60) else "none",
        "share": str(Decimal(rng.randint(-(-10 // slices), 10)) / 10),
        "value": rng.choice(("none", "none", "300", "1000")),
        "volume_share": "{share: 0.1, over: 5m}" if often(rng, 35) else "none",
    }
    plan: dict[tuple[str, int], str] = {}
    for _ in range(rng.randint(0, 3)):
        plan["submit", rng.randint(1, 12)] = rng.choice(SEND_FATES)
    for _ in range(rng.randint(0, 2)):
        plan["cancel", rng.randint(1, 8)] = rng.choice(CANCEL_FATES)
    for _ in range(rng.randint(0, 3)):
        plan[rng.choice(("read", "fills", "quote", "find")), rng.randint(2, 60)] = "down"
    for _ in range(rng.randint(0, 2) if often(rng, 40) else 0):
        port, how = rng.choice(DEATHS)
        plan[port, rng.randint(1, 30)] = how
    finds = often(rng, 50)
    story: dict[str, Any] = {
        "bars": bars,
        "changes": changes,
        "plan": plan,
        "seed": rng.randint(0, 10**6),
        "resting": rng.choice(("drawn", "drawn", "none", "all")),
        "crossing": rng.choice(("all", "all", "drawn")),
        "finds": finds,
        "named": finds and often(rng, 50),
        "latency": rng.choice((0.0, 0.0, 0.2)),
        "minute_volume": rng.choice((Decimal(1000), Decimal(40), Decimal(0))),
    }
    if often(rng, 30):
        story[rng.choice(("stop_after", "halt_after"))] = rng.randint(0, 60 * len(bars))
    return story


#: As in the example of ``EXP-R13``: a window of 10m and a pace of 1m, the latest end 14m after
#: the decision, so 10 goes out as ten orders of 1, one in each minute.
EXAMPLE = {"rest_for": "60s", "cross_when_behind": "none", "share": "0.1", "at_end": "cancel",
           "last_order_before": "none"}  # fmt: skip


def story_of(bars: Sequence[Mapping[str, int] | None], **more: Any) -> dict[str, Any]:
    """A story that always runs: ``EXAMPLE``, and ``changes`` of it."""
    changes = {**PROFILE, **EXAMPLE, **more.pop("changes", {})}
    plain = {"plan": {}, "resting": "all", "latency": 0.0}
    return {**plain, "bars": list(bars), "changes": changes, **more}


#: The example of ``EXP-R13``: the order is wanted at every bar until it is all there.
TEN_BARS = story_of([{"AAA": 10}] * 12)
#: An order that grows, shrinks, turns and ends.
TURNS = story_of(
    [{"AAA": 10}] * 3 + [{"AAA": 12}, {"AAA": 6}, {"AAA": -5}, {"AAA": -5}] + [{"AAA": 0}] * 3,
)
#: A sale of ``BBB`` makes room, so the purchase of ``AAA`` waits for it.
ROOM = story_of(
    [{"AAA": 0, "BBB": 12}] * 4 + [{"AAA": 10, "BBB": 0}] * 6,
    changes={"window": "2m", "after": "3m", "share": "0.5"},
)
#: The same with shares of the volume and of the value, which the runs that are over count for.
TIGHT = story_of(
    [{"AAA": 20}] * 3 + [{"AAA": -5}] * 3 + [{"AAA": 20}] * 3,
    changes={"share": "0.5", "value": "600", "volume_share": "{share: 0.1, over: 5m}"},
    minute_volume=Decimal(100),
)
#: A sale right after a purchase, with room in the volume for little of it: the purchase counts.
SHARED = story_of(
    [{"AAA": 8}] * 3 + [{"AAA": 0}] * 3,
    changes={"window": "2m", "after": "3m", "share": "1", "volume_share": "{share: 0.1, over: 5m}"},
    minute_volume=Decimal(20),
)
#: The process dies after its second order, and the next bar is decided by a new one.
CRASH = story_of([{"AAA": 10}] * 6, plan={("submit", 2): "dies after"}, resting="none")
#: A Halt while a run works, and a stop while one does.
HALT = story_of([{"AAA": 10}] * 6, halt_after=130, resting="none")
STOP = story_of([{"AAA": 10}] * 6, stop_after=130, resting="none")


class Bars:
    """The runs of one account over many bars of one minute, as a live session works them: what is
    open is taken back before a bar is decided, and a process that died comes back at the next
    bar."""

    def __init__(self, world: World, story: Mapping[str, Any]) -> None:
        self.world, self.story = world, story
        self.decided = self.seen = START
        #: The wants and the quantity of each run, by the number of the bar that was decided.
        self.wants: dict[int, dict[str, Wanted]] = {}
        self.qty: dict[int, dict[str, Fraction]] = {}
        #: Every run there ever was.
        self.items: list[Item] = []
        #: Runs that a decision ended, with how many orders had gone out then.
        self.over: list[tuple[Item, int]] = []
        #: The runs that wait, the sales that each waits for, and when it was first wanted.
        self.waiting: list[tuple[Item, list[Item], int]] = []
        self.runs = self._begin()
        self.restarted, self.restarts = False, 0

    def _begin(self) -> Runs:
        cap = Decimal(10**9)
        return Runs(
            self.world.ground(), ACCOUNT, self.world.pick, cap, "session", "s", self._stopped,
            self._held,
        )  # fmt: skip

    def _stopped(self) -> bool:
        self.world.tick()
        return self.world.stopped_at is not None

    def _held(self) -> bool:
        return self.seen > self.decided or self.world.now - self.decided > 2 * MINUTE

    def _gone(self) -> bool:
        return self.world.stopped_at is not None or self.world.halted_at is not None

    def filled(self, item: Item) -> Fraction:
        """What the venue filled of the orders of the run."""
        own = set() if item.run is None else {one.client_order_id for one in item.run.own.orders}
        return sum((Fraction(qty) for _, id, qty, _ in self.world.fills if id in own), Fraction(0))

    def held(self, symbol: str) -> Fraction:
        """What the account holds of ``symbol``, by the fills of the venue."""
        total = Fraction(0)
        for _, order, qty, _ in self.world.fills:
            line = self.world.lines[order]
            if line.symbol == symbol:
                total += Fraction(qty) if line.side is Side.BUY else -Fraction(qty)
        return total

    async def _clear(self) -> None:
        """As ``live_orders.clear``: one cancel for each open order that was never asked back."""
        service: Any = self.world.ground().service
        try:
            rows = await service.open_orders(ACCOUNT)
        except ConnectorError:
            return
        asked = {name for _, name in self.world.asked_back}
        for row in rows:
            self.world.tick()
            if (name := row["client_order_id"]) not in asked and not self._gone():
                with contextlib.suppress(ConnectorError):
                    await service.cancel(ACCOUNT, name, abandoned=lambda: False)

    async def _come_back(self) -> None:
        """What a session does before it decides (``services.live_profile_session``)."""
        if self.runs.open_ids():
            await self.runs.stand_down({})
        await self._clear()
        if self.restarted:
            await self.runs.recover({})
            self.restarted = False
        if self.runs.open_ids():
            await self.runs.stand_down({})

    async def bar(self, number: int, targets: Mapping[str, int] | None) -> None:
        """Bar ``number`` closes, and the runs work until the next one is there."""
        world, end = self.world, START + number * MINUTE
        world.now = max(world.now, end)
        world.tick()
        if targets is not None:  # a bar that does not come is never seen
            self.seen = end
            if not self._gone():
                await self._come_back()
                if not self.runs.open_ids() and not self._gone():
                    self._decide(number, targets)
        await self.work(end + MINUTE)

    def _decide(self, number: int, targets: Mapping[str, int]) -> None:
        """The decision of a bar, and what ``EXP-R13`` says of it."""
        runs, world, said = self.runs, self.world, f"EXP-R13: {self.story}: bar {number}"
        open_ = [order.id for order in world.orders.values() if order.open]
        assert not open_, f"{said} is decided while {open_} is open"
        wants = {}
        for symbol, target in targets.items():
            held = self.held(symbol)
            if delta := Fraction(target) - held:
                side = Side.BUY if delta > 0 else Side.SELL
                name = f"s{number}-{symbol}"
                reducing = abs(Fraction(target)) < abs(held)
                wants[symbol] = Wanted(
                    symbol, side, as_decimal(abs(delta)), world.price(), name, "", reducing
                )
        alive = {symbol: item for symbol, item in runs.items.items() if not item.ended}
        before = {
            symbol: (item.want.side, None if item.run is None else item.run.plan.end)
            for symbol, item in alive.items()
        }
        filled = {symbol: self.filled(item) for symbol, item in alive.items()}
        self.decided = START + number * MINUTE
        runs.follow(list(wants.values()))
        self.wants[number] = wants
        self.qty[number] = {}
        want = [targets.get(name, self.held(name)) for name in SYMBOLS]
        self.world.emit("decide", bar=number, want=want)
        for symbol, item in alive.items():
            side, end = before[symbol]
            want, now = wants.get(symbol), runs.items.get(symbol)
            if want is not None and want.side is side:
                assert now is item, f"{said}: the run of {symbol} was left, the side is the same"
                if item.run is not None:
                    assert item.run.plan.end == end, f"{said}: the clock of {symbol} started again"
                    wanted = filled[symbol] + Fraction(want.qty)
                    assert Fraction(item.run.qty) == wanted, f"{said}: {item.run.qty} of {wanted}"
            else:
                assert now is not item, f"{said}: the run of {symbol} goes on"
                assert item.run is None or item.run.state is not None, f"{said}: {symbol} not over"
                self.over.append((item, len(world.sends)))
        for symbol, want in wants.items():
            item = runs.items.get(symbol)
            if item is None:
                continue
            self.qty[number][symbol] = filled.get(symbol, Fraction(0)) * (item is alive.get(symbol))
            self.qty[number][symbol] += Fraction(want.qty)
            if item not in self.items:
                self.items.append(item)
                if not want.reducing:
                    sales = [
                        runs.items[other]
                        for other, one in wants.items()
                        if one.reducing and other in runs.items and not runs.items[other].ended
                    ]
                    self.waiting.append((item, sales, number))

    async def work(self, until: datetime) -> None:
        """The runs work until the next bar is there, as a session works them between two bars."""
        world = self.world
        for _ in range(2000):
            for step in self.runs.due(world.now):
                await step()
            tried: set[Item] = set()
            while (found := self.runs.startable(tried)) is not None:
                await found()
            due = self.runs.next_due()
            if self._gone() or not self.runs.working() or due is None or due >= until:
                world.now = max(world.now, until)
                world.tick()
                return
            world.now = max(world.now, due)
            world.tick()
        raise AssertionError(f"EXP-R13: {self.story}: the runs do not wait")

    async def end(self) -> None:
        """The session ends: each run takes back its open order, and nothing new goes out."""
        world = self.world
        if self.restarted and self._gone():
            return  # it died first: nobody ends it, and the next session takes back what is open
        if self.restarted:
            await self._come_back()
        sent = len(world.sends)
        await self.runs.end_all({})
        said = f"EXP-R13: {self.story}"
        assert len(world.sends) == sent, f"{said}: an order went out at the end of the session"
        open_ = {order.id for order in world.orders.values() if order.open}
        assert open_ <= set(self.runs.open_ids()), f"{said}: {open_} is open and not named"

    def _die(self) -> None:
        """The process is gone: the next bar is decided by a new one."""
        self.runs, self.restarted, self.restarts = self._begin(), True, self.restarts + 1
        self.world.emit("crash")
        self.world.emit("back")

    async def all(self) -> None:
        for number, targets in enumerate(self.story["bars"]):
            try:
                await self.bar(number, targets)
            except Died:
                self._die()
            if self._gone():
                break
        while True:
            try:
                await self.work(self.world.now + 2 * MINUTE)
                await self.end()
                return
            except Died:  # each fate of the plan comes once, so this ends
                self._die()


@contextlib.contextmanager
def bars_of(story: Mapping[str, Any], made: type[World] = World) -> Iterator[Bars]:
    world = made(**{key: value for key, value in story.items() if key != "bars"})
    try:
        with quick(world):
            bars = Bars(world, story)
            asyncio.run(bars.all())
            yield bars
    finally:
        world.close()


# ------------------------------------------------------------- the runs that the model reads


def _one(bars: Sequence[Mapping[str, int]], **more: Any) -> dict[str, Any]:
    """A small story whose account only holds and buys, as ``BarSpec`` of ``ExecProfile.tla``."""
    changes = {"window": "2m", "after": "4m", "share": "0.5", **more.pop("changes", {})}
    return story_of(bars, changes=changes, **more)


#: The order grows, shrinks and ends; a sale makes room for a purchase; a run turns into a sale;
#: the process dies; a Halt, a stop and a cancel that gets lost while an order rests; a send
#: without an answer; orders that cross in parts.
RECORDED = {
    "grows": _one([{"AAA": 2}] * 3 + [{"AAA": 4}] * 4 + [{"AAA": 1}] * 3),
    "turns": _one([{"AAA": 4, "BBB": 0}] * 4 + [{"AAA": 0, "BBB": 4}] * 6),
    "flips": _one([{"AAA": 4}] * 2 + [{"AAA": 0}] * 4),
    "crash": _one(
        [{"AAA": 4}] * 8, plan={("submit", 2): "dies after"}, resting="none", finds=True, named=True
    ),
    "halt": _one([{"AAA": 4}] * 6, halt_after=130, resting="none"),
    "stop": _one([{"AAA": 4}] * 6, stop_after=130, resting="none"),
    "lost_cancel": _one([{"AAA": 4}] * 5, plan={("cancel", 1): "lost"}, resting="none"),
    "no_answer": _one([{"AAA": 4}] * 5, plan={("submit", 1): "no answer"}),
    "crosses": _one(
        [{"AAA": 4}] * 5, changes={"first": "cross", "rest_for": "none"}, crossing="drawn"
    ),
}


def number(symbol: str) -> int:
    """The number of a symbol in the model."""
    return SYMBOLS.index(symbol) + 1


class Told(World):
    """A world whose events name the symbol of the order, which the model of the bars needs."""

    #: The order that filled last.
    on = ""

    def _fill(self, order: Any, qty: Decimal, at: datetime) -> None:
        self.on = order.id
        super()._fill(order, qty, at)

    def emit(self, event: str, **fields: Any) -> None:
        if event == "submit" and fields["says"] != "no":
            order = list(self.lines.values())[-1]  # its line was written just now
            fields |= {"sym": number(order.symbol), "qty": int(order.qty)}
        elif event == "cancel":
            fields["sym"] = number(self.lines[self.asked_back[-1][1]].symbol)
        elif event in ("fill", "lapse"):
            fields["sym"] = number(self.lines[self.on].symbol)
        super().emit(event, **fields)


def _row(row: Mapping[str, Any]) -> dict[str, Any]:
    """A journal row with the symbol and the bar of its run, from its id (``s3-AAA-0000``)."""
    bar, symbol = str(row.get("client_order_id") or row["parent_id"]).split("-")[:2]
    return profile_world_told(row) | {"sym": number(symbol), "bar": int(bar[1:])}


def of_the_model(events: Sequence[Mapping[str, Any]]) -> Iterator[dict[str, Any]]:
    """The events that ``BarRunSpec`` reads. The others change nothing that it keeps. An order
    whose result was read without a row, as one of a process that died, is told as settled before
    the next decision. A run that ends is named by the decision that it began at."""
    rows = {"plan": "start", "settled": "settle", "done": "end", "expired": "end", "stopped": "end"}
    unsettled: set[int] = set()
    decided: list[int] = []  # the bars that were decided: the model counts the decisions
    for event in events:
        kind, sym = str(event["event"]), event.get("sym")
        if kind == "row":
            kind = rows.get(event["row"], "")
            if kind == "settle" and sym in unsettled:
                unsettled.discard(sym)
                yield {"event": kind, "sym": sym}
            elif kind == "start":
                yield {"event": kind, "sym": sym}
            elif kind == "end":
                yield {"event": kind, "sym": sym, "bar": decided.index(event["bar"]) + 1}
        elif kind == "submit" and event["says"] == "no":
            yield {"event": kind, "says": "no"}
        elif kind == "submit":
            assert isinstance(sym, int)
            unsettled.add(sym)
            yield {name: event[name] for name in ("event", "sym", "qty", "says", "placed")}
        elif kind == "cancel":
            lands = {} if event["says"] == "no" else {"lands": event["lands"] != "never"}
            yield {"event": kind, "sym": sym, "says": event["says"], **lands}
        elif kind == "decide":
            yield from ({"event": "settle", "sym": one} for one in sorted(unsettled))
            unsettled.clear()
            decided.append(event["bar"])
            yield {"event": kind, "want": [int(want) for want in event["want"]]}
        elif kind in ("fill", "lapse"):
            yield {"event": kind, "sym": sym, **({"qty": event["qty"]} if kind == "fill" else {})}
        elif kind in ("crash", "back", "halt", "stop"):
            yield {"event": kind}


def record_bars() -> dict[str, list[dict[str, Any]]]:
    """What the runs of each story of ``RECORDED`` did, the same each time."""
    runs = {}
    for name, story in RECORDED.items():
        with (
            mock.patch.object(profile_world, "told", _row),
            bars_of(story, Told) as bars,
        ):
            events = list(of_the_model(bars.world.events))
        held = max(want for bar in story["bars"] for want in bar.values())
        head = {"event": "run", "qty": held, "bars": len(story["bars"]), "has": [0, 0]}
        runs[name] = [head, *events]
    return runs


def main(folder: Path) -> None:
    for name, events in record_bars().items():
        lines = "".join(json.dumps(event) + "\n" for event in events)
        (folder / f"{name}.ndjson").write_text(lines, encoding="utf-8")


def test_saved_bar_runs() -> None:
    """The runs are those that the model accepted (``saved/exec_profile_bars``), without its
    checker."""
    as_accepted("exec_profile_bars", record_bars(), RECORDED)


def goes_by_the_decisions(bars: Bars) -> None:
    """``EXP-R13``: what went out after a decision is what it wants, a run that it ended sends
    nothing more, and a purchase waits for the sales."""
    world, story = bars.world, bars.story
    owner = {
        one.client_order_id: item
        for item in bars.items
        for one in (() if item.run is None else item.run.own.orders)
    }
    for send in world.sends:
        line, number = world.lines[send.id], int(send.id.split("-")[0][1:])
        want = bars.wants[number].get(line.symbol)
        said = f"EXP-R13: {story}: {send.id} at {send.at - START}"
        assert want is not None and line.side is want.side, f"{said}: the bar wants {want}"
    for item, count in bars.over:
        late = [send.id for send in world.sends[count:] if owner[send.id] is item]
        assert not late, f"EXP-R13: {story}: {late} went out for a run that was ended"
    for item, sales, first in bars.waiting:
        if any(wants[item.want.symbol].reducing for number, wants in bars.wants.items()
               if number > first and item.want.symbol in wants):  # fmt: skip
            continue  # it makes the position smaller now, so it does not wait any more
        mine = [index for index, send in enumerate(world.sends) if owner[send.id] is item]
        if not mine:
            continue
        start = mine[0]
        for sale in sales:
            own = [index for index, send in enumerate(world.sends) if owner[send.id] is sale]
            assert not own or max(own) < start, f"EXP-R13: {story}: a purchase passed its sale"
            open_ = [
                one for one, _, rest, _ in world.sends[start].before
                if rest and owner.get(one) is sale
            ]  # fmt: skip
            assert not open_, f"EXP-R13: {story}: {open_} of a sale rests while a purchase goes out"


def keeps_the_limits(bars: Bars) -> None:
    """``EXP-R4`` to ``EXP-R9`` and ``EXP-R12`` for every order that got its line in the send
    journal, over all the bars and runs: those of the runs before count, as point 7 says."""
    world, story = bars.world, bars.story
    values = {**PROFILE, **story["changes"]}
    pace, after = (timedelta(seconds=seconds(values[key])) for key in ("pace", "after"))
    slices = -(-seconds(values["window"]) // seconds(values["pace"]))
    kept = values["last_order_before"]
    last = None if kept == "none" else after - timedelta(seconds=seconds(kept))
    age = timedelta(seconds=seconds(values["age"]))
    owner = {
        one.client_order_id: item
        for item in bars.items
        for one in (() if item.run is None else item.run.own.orders)
    }
    worth: dict[str, Fraction] = {}
    for send in world.sends:
        line, item = world.lines[send.id], owner[send.id]
        number = int(send.id.split("-")[0][1:])
        want, qty = bars.wants[number][line.symbol], bars.qty[number][line.symbol]
        begin = item.run.started.decided
        gone = send.at - begin
        said = f"{story}: {send.id} of {send.qty} at {send.at - START}"
        before = {one: (filled, rest, parts) for one, filled, rest, parts in send.before}

        of_bar = [one for one in before if one.startswith(f"s{number}-{line.symbol}-")]
        taken = sum((Fraction(before[one][0] + before[one][1]) for one in of_bar), Fraction(0))
        assert taken + Fraction(send.qty) <= Fraction(want.qty), f"EXP-R4: {said}: {taken} before"

        assert timedelta(0) <= gone < after, f"EXP-R7: {said}: {gone} of {after}"
        own = [one for one in before if owner.get(one) is item]
        had = sum((Fraction(before[one][0] + before[one][1]) for one in own), Fraction(0))
        if last is None or gone < last:
            due = qty * min(slices, gone // pace + 1) // slices
            assert had + Fraction(send.qty) <= due, f"EXP-R8: {said}: {had} had of {due} due"

        since = begin + (gone // pace) * pace
        used = []
        for one, (_, rest, parts) in before.items():
            other = world.lines[one]
            if other.symbol == line.symbol and other.side is line.side:
                first = since if owner.get(one) is item else send.at - pace
                amount = sum(
                    (Fraction(part) for when, part in parts if when >= first), Fraction(rest)
                )
                used.append((one, amount))
        most = Fraction(values["share"]) * qty
        assert sum(amount for _, amount in used) + Fraction(send.qty) <= most, (
            f"EXP-R5: {said}: {used}"
        )
        price = send.price if line.side is Side.BUY else max(send.price, send.quote.bid)
        worth[send.id] = Fraction(price)
        if values["value"] != "none":
            value = (
                sum(amount * worth[one] for one, amount in used)
                + Fraction(send.qty) * worth[send.id]
            )
            assert value <= Fraction(values["value"]), f"EXP-R5: {said}: worth {float(value)}"

        if values["volume_share"] != "none":
            first = send.at - 5 * MINUTE
            closed = sum(
                first <= START + (k - 1) * MINUTE and START + k * MINUTE <= send.at
                for k in range(-10, 100)
            )
            filled = sum(
                (
                    sum((Fraction(part) for when, part in parts if when >= first), Fraction(rest))
                    for one, (_, rest, parts) in before.items()
                    if world.lines[one].symbol == line.symbol
                ),
                Fraction(0),
            )
            room = closed * Fraction(world.minute_volume or 0) / 10
            assert filled + Fraction(send.qty) <= room, f"EXP-R6: {said}: {filled} of {room}"

        assert send.at - send.quote.at <= age, f"EXP-R9: {said}: quote of {send.quote.at}"
        assert send.limits.max_quote_age == age, f"EXP-R12: {said}"


def writes_nothing_after(bars: Bars) -> None:
    """``EXP-R13``: a session that a stop or a Halt ends sends nothing, takes each order back with
    one cancel at most, and writes nothing after a Halt."""
    world = bars.world
    for name, when in (("stop", world.stopped_at), ("halt", world.halted_at)):
        if when is None:
            continue
        said = f"EXP-R13: {bars.story}: after the {name}"
        assert all(send.at < when for send in world.sends), f"{said} an order went out"
        cancels = [
            one for at_, one in world.cancels if at_ > when or (name == "halt" and at_ == when)
        ]
        most = 0 if name == "halt" else 1
        assert all(cancels.count(one) <= most for one in cancels), f"{said}: {cancels}"


def ends_once(bars: Bars) -> None:
    """A run ends with one row, also after a stop, a Halt or the death of its process."""
    ends = [
        row["parent_id"]
        for row in bars.world.journal()
        if row["row"] in ("profile_done", "profile_expired", "profile_stopped")
    ]
    assert len(ends) == len(set(ends)), f"EXP-R13: {bars.story}: {ends}"


def whole_bars(test: Callable[[dict[str, Any]], None]) -> Callable:
    """The test on drawn stories of many bars and on the stories that always run."""
    count = math.ceil(CASES / AT_ONCE)
    fixed = (TEN_BARS, TURNS, ROOM, TIGHT, SHARED, CRASH, HALT, STOP)
    return examples_of(
        test, drawn(draw_bars, size=96), fixed, count, (Phase.explicit, Phase.generate)
    )


@whole_bars
def test_exp_r13_a_run_follows_the_newest_decision_over_many_bars(story: dict[str, Any]) -> None:
    with bars_of(story) as bars:
        goes_by_the_decisions(bars)
        writes_nothing_after(bars)
        ends_once(bars)


@whole_bars
def test_exp_r4_to_r9_every_order_of_the_runs_over_many_bars_keeps_the_hard_rules(
    story: dict[str, Any],
) -> None:
    with bars_of(story) as bars:
        keeps_the_limits(bars)


def test_exp_r13_the_example_sends_one_of_ten_in_each_minute_and_ends_at_the_start_plus_14() -> (
    None
):
    with bars_of(TEN_BARS) as bars:
        sends = bars.world.sends
        assert [send.qty for send in sends] == [1] * 10
        assert [(send.at - START) // MINUTE for send in sends] == list(range(10))
        assert {item.run.plan.end for item in bars.items} == {START + 14 * MINUTE}


# ---------------------------------------------------------------------- which profile counts


STRATEGY = (None, "none", "local/p", "local/gone")
ACCOUNT_CHOICE = (None, "none", "local/a")


def choice_of(settings: Any, text: str) -> dict[str, str]:
    """The choice as an assignment keeps it; ``local/gone`` was removed after it was chosen."""
    if text == "none":
        return {"id": "none"}
    name = text.removeprefix("local/")
    found = store.stored(settings, store.LOCAL, name, "1.0.0") if name != "gone" else None
    sha = "0" * 64 if found is None else found.sha256
    return {"id": text, "version": "1.0.0", "sha256": sha}


@pytest.mark.parametrize("strategy", STRATEGY)
@pytest.mark.parametrize("account", ACCOUNT_CHOICE)
def test_exp_r2_a_bar_follows_the_profile_of_the_strategy_else_that_of_the_account(
    strategy: str | None, account: str | None
) -> None:
    with contextlib.closing(World()) as world, quick(world):
        for name in ("p", "a"):
            world.install(id=name)
        if account is not None:
            profile_choice.pick(world.settings, ACCOUNT, account, world.now)
        stamp = strategy_db.stamp(START - timedelta(days=1))
        pins = {"members": [], "operators": [], "backtest": {}, "risk": {}, "warnings": [],
                "data": {}, "profile": {}, "metrics": {}}  # fmt: skip
        chosen = (
            {} if strategy is None else {"execution_profile": choice_of(world.settings, strategy)}
        )
        with strategy_db.connect(world.settings) as conn:
            strategy_db.add_version(conn, "core", "fit1", None, pins, "", "t:t", stamp)
            strategy_db.add_assignment(
                conn, ACCOUNT, "assign", ("core", 1), stamp, "ap_t", [], "t:t", stamp, **chosen
            )  # fmt: skip
        said = f"EXP-R2: strategy {strategy}, account {account}"
        pick = live_profile.follows(world.settings, ACCOUNT, world.now)
        expected = strategy if strategy is not None else account
        if expected in (None, "none"):
            assert pick is None, f"{said}: {pick}"
            return
        assert pick is not None and pick.id == expected, f"{said}: {pick}"
        assert pick.origin == ("strategy" if strategy is not None else "account"), said
        if expected == "local/gone":
            with pytest.raises(ExecutionProfileMissing):
                profile_choice.take(world.settings, pick)


# ---------------------------------------------------------------------- whole sessions


@contextlib.contextmanager
def a_desk() -> Iterator[Desk]:
    """A session on bars of one minute whose account follows ``local/ten``."""
    root = Path(tempfile.mkdtemp(prefix="live-profile-"))
    try:
        with installed(EvenSteps()):
            world = Desk(root / "home")
            follow(world, TEN, "ten")
            yield world
    finally:
        shutil.rmtree(root, ignore_errors=True)


def at_request(world: Desk, number: int, act: Callable[[], None]) -> dict[str, Any]:
    """Do ``act`` once, while the venue handles its request ``number``; the answer then says how
    many had reached it and when."""
    done: dict[str, Any] = {}

    def look(request: httpx.Request) -> None:
        if not done and len(world.reached) >= number:
            done.update(count=len(world.reached), at=world.clock())
            act()

    world.on_request = look
    return done


def change_of(world: Desk, kind: str) -> Callable[[], None]:
    """The choice of the account becomes another one, or is made again."""

    def act() -> None:
        if kind == "none":
            profile_choice.pick(world.settings, KEY, "none", world.clock())
            return
        name = "two" if kind == "another profile" else "ten"
        text = TEN.replace("id: ten", "id: two") if name == "two" else TEN
        if kind == "another version":
            text = TEN.replace("version: 1.0.0", "version: 1.1.0")
        if kind != "the same again":
            store.publish(world.settings, store.LOCAL, text.encode(), source={"kind": "file"})
        profile_choice.pick(world.settings, KEY, f"local/{name}", world.clock())

    return act


def one_cancel_each(world: Desk) -> None:
    """No order is asked back twice."""
    asked = [call.body["client_order_id"] for call in world.mock.writes if call.method == "DELETE"]
    assert len(asked) == len(set(asked)), f"an order was asked back twice: {asked}"


CHANGES = ("none", "another profile", "another version", "the same again")


@settings(max_examples=SESSIONS, deadline=None, database=None)
@given(number=st.integers(1, REQUESTS), change=st.sampled_from(CHANGES), fills=st.booleans())
@example(number=65, change="none", fills=False)  # while the step before an order reads the venue
def test_exp_r17_a_choice_that_changes_at_any_request_ends_the_session_and_nothing_follows(
    number: int, change: str, fills: bool
) -> None:
    with a_desk() as world:
        world.fills = fills
        done = at_request(world, number, change_of(world, change))
        ended = world.play("00:04", poll=5.0)
        said = f"EXP-R17: {change} at request {number}, fills {fills}: {ended['stop']}"
        assert ended["state"] == "stopped", said
        if not done or change == "the same again":
            assert ended["stop"]["code"] == "LIVE_SESSION_STOPPED", said
            return
        after = world.reached[done["count"] :]
        assert "POST /order" not in after, f"{said}: {after}"
        if done["at"] < at("00:03"):  # else the stop at 00:04 can come first
            assert ended["stop"]["code"] == "LIVE_SESSION_ERROR", said
        assert all(row["status"] in ("FILLED", "CANCELED") for row in world.mock.orders.values()), (
            said
        )
        one_cancel_each(world)


@settings(max_examples=SESSIONS, deadline=None, database=None)
@given(number=st.integers(1, REQUESTS), fills=st.booleans())
@example(number=80, fills=False)  # while a run has an open order
def test_liv_r18_after_live_stop_has_answered_no_run_sends_or_cancels(
    number: int, fills: bool
) -> None:
    with a_desk() as world:
        world.fills = fills
        answered = lambda: live_session.stop(world.settings, KEY, wait=0.0, clock=world.clock)  # noqa: E731
        done = at_request(world, number, answered)
        ended = world.play("00:04", poll=5.0)
        said = f"LIV-R18: stop answered at request {number}, fills {fills}: {ended['stop']}"
        assert ended["state"] == "stopped", said
        if done:
            after = world.reached[done["count"] :]
            writes = [one for one in after if one.split()[0] in ("POST", "DELETE")]
            assert not writes, f"{said}: {writes}"


if __name__ == "__main__":
    main(Path(sys.argv[1]))
