"""The world of ``live_world.py`` with a venue where an order rests, for the rule LIV-R22 (Spec 33
section 14.9). An order is open from the moment it gets there until it is filled or cancelled. Two more
ports can go wrong: the list of open orders and the cancel. The runner, its files and its price
style are the real ones.

``python3 -m logic.resting_world <dir>`` records runs whose processes are really killed, one event of
``proofs/tla/LiveLimitRun.tla`` per line.
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NamedTuple

from python.venue_double import serve_all

from logic import live_world
from logic.live_world import DEATHS, HOUR, MEMORY, REF, Book, Event, Service, Story, World, named
from vector_trading.connectors.errors import (
    AuthRequired,
    ConnectorError,
    OrderRejected,
    UnknownOrderState,
    VenueUnavailable,
)
from vector_trading.services import live, live_session_base

#: What can happen at a call of each port, besides that it works.
MOMENTS: dict[str, tuple[str, ...]] = {
    **live_world.MOMENTS,
    "open": (*DEATHS, "no answer", "hangs", "signed out", "in doubt"),
    "cancel": (
        *DEATHS, "not sent", "no answer", "lost", "refused", "stays", "hangs", "lost and hangs",
        "signed out",
    ),
    "submit": (*live_world.MOMENTS["submit"], "extra"),
}  # fmt: skip


class Rest(NamedTuple):
    """A story, and after how many seconds an order is filled: the first order, the second one and so
    on, then from the start again. Below 0 it never is."""

    story: Story = Story()
    fills: tuple[int, ...] = (-1,)


@dataclass
class Venue(Book):
    """The book of the world, and the orders that rest."""

    since: dict[str, float] = field(default_factory=dict)  # order id -> when it got there
    until: dict[str, float] = field(default_factory=dict)  # order id -> when it is filled or gone
    marks: tuple[str, ...] = ()  # the orders that the state file says were cancelled


class RestingWorld(World):
    """One account whose orders stay open at the venue."""

    book: Venue

    def __init__(self, case: Rest, home: Path, *, killed: bool = False) -> None:
        super().__init__(case.story, home, killed=killed)
        self.case, self.book = case, Venue()

    def service(self, abandoned: Any) -> Service:
        return RestingService(self, abandoned)

    def note(self, what: str, bar: int = -1, number: int = -1, said: Any = None) -> None:
        """An order is at the venue at the moment of its event, also when the process dies there."""
        moment = self.story.plan.get((what, self.book.calls[what]))
        there = what == "submit" and said and moment != "signed out"
        super().note(what, bar, number, there if what == "submit" else said)
        if there:
            self.arrives(live.client_order_id(REF, live_world.moment(bar * HOUR), "HPG", number))

    def arrives(self, order_id: str) -> None:
        """The order rests at the venue."""
        book, fills = self.book, self.case.fills
        after = fills[len(book.since) % len(fills)]
        book.since[order_id] = book.now
        if after >= 0:
            book.until[order_id] = book.now + after

    def rests(self) -> list[str]:
        book = self.book
        return [i for i in book.since if i not in book.until or book.now < book.until[i]]

    def write_row(self, order_id: str, ack: str | None, code: str | None) -> None:
        super().write_row(order_id, ack and "NEW", code)
        if ack and self.story.plan.get(("submit", self.book.calls["submit"])) != "extra":
            self.book.audit[-1]["result"]["venue_order_id"] = order_id[-12:]

    def write_cancel(self, order_id: str, sent: bool, code: str | None) -> None:
        with self.port("audit"):
            row = {"action": "cancel", "client_order_id": order_id, "sent": sent}
            self.book.audit.append({**row, "error": code and {"code": code}})
            said = "done" if code is None else code if sent else "not sent"
            self.note("cancel_row", *named(order_id), said=said)

    async def run_live(self, settings: Any, **rest: Any) -> Any:
        assert rest.pop("order_style") == "limit_at_close", (
            "LIV-R23: the venue has no MARKET orders"
        )
        return await super().run_live(settings, **rest)

    def attempt(self) -> dict[str, Any]:
        """One start of the session. A mark is noted when it is on disk."""
        write = live_session_base.write_synced

        def write_synced(path: Path, data: bytes) -> None:
            if path.name.endswith(".live.json") and not self.dead:
                what = self.story.plan.get(("state", self.book.calls["state"] + 1))
                marks = tuple(json.loads(data)["cancels"])
                if what != "dies before":
                    for name, some, others in (("mark", marks, self.book.marks),
                                               ("unmark", self.book.marks, marks)):  # fmt: skip
                        for order_id in some:
                            if order_id not in others:
                                self.note(name, *named(order_id))
                    self.book.marks = marks
            write(path, data)

        live_session_base.write_synced = write_synced
        try:
            return super().attempt()
        finally:
            live_session_base.write_synced = write


class RestingService(Service):
    """The connector service with the list of open orders and the cancel."""

    _world: RestingWorld

    async def open_orders(self, key: str) -> list[dict[str, Any]]:
        world = self._world
        with world.port("open") as what:
            world.note("ask")
            await world.ask("open", what)
            rests = world.rests()
            doubt = what == "in doubt" and bool(rests)
            world.note("open", said=(doubt, tuple(named(order_id) for order_id in rests)))
            return [
                {
                    "client_order_id": f"other-{order_id[-12:]}" if doubt else order_id,
                    "venue_order_id": order_id[-12:],
                    "status": "NEW",
                }
                for order_id in rests
            ]

    async def cancel(self, key: str, order_id: str) -> dict[str, Any]:
        """As the real one: it reads first, and only what comes after that counts as sent."""
        world, sent = self._world, False
        try:
            with world.port("cancel") as what:
                await world.ask("check", "works")
                if what == "not sent":
                    raise VenueUnavailable("DNSE could not be reached; retry later.")
                if order_id not in world.rests():
                    raise UnknownOrderState("the order is not open.", client_order_id=order_id)
                self._look()
                sent = True
                gone = what not in ("lost", "lost and hangs", "refused", "stays", "signed out")
                if gone:
                    world.book.until[order_id] = world.book.now
                world.note("cancel", *named(order_id), said=gone)
                if what == "refused":
                    raise OrderRejected("DNSE rejected the cancel.")
                if what == "signed out":
                    world.note("refused")
                    raise AuthRequired()
                await world.ask("cancel", what)
        except ConnectorError as error:
            world.write_cancel(order_id, sent, error.code)
            raise
        world.write_cancel(order_id, True, None)
        return {"key": key, "client_order_id": order_id, "canceled": True}


@contextmanager
def played(case: Rest, *, killed: bool = False) -> Iterator[RestingWorld]:
    """The world of ``case`` after its last start; its files are gone afterwards."""
    home = Path(tempfile.mkdtemp(prefix="vth-resting-world-", dir=MEMORY))
    try:
        world = RestingWorld(case, home, killed=killed)
        world.play()
        yield world
    finally:
        shutil.rmtree(home, ignore_errors=True)


# -- the recorded runs -----------------------------------------------------------------------------

TWO = Story(bars=2, orders=1)
RUNS: dict[str, Rest] = {
    "calm": Rest(TWO),
    "two_orders": Rest(Story(bars=2, orders=2), (-1, 1200)),
    "filled": Rest(TWO, (1200,)),
    "filled_before_the_cancel": Rest(TWO, (HOUR - 60,)),
    "stays_open": Rest(Story({("cancel", 1): "stays"}, bars=3, orders=1)),
    "stays_open_until_it_is_filled": Rest(
        Story({("cancel", 1): "stays"}, bars=3, orders=1), (HOUR + 1200, -1)
    ),
    "no_answer": Rest(Story({("cancel", 1): "no answer"}, bars=3, orders=1)),
    "lost": Rest(Story({("cancel", 1): "lost"}, bars=3, orders=1)),
    "refused": Rest(Story({("cancel", 1): "refused"}, bars=3, orders=1)),
    "not_sent": Rest(Story({("cancel", 1): "not sent"}, bars=3, orders=1)),
    "in_doubt": Rest(Story({("open", 1): "in doubt"}, bars=3, orders=1)),
    "list_without_an_answer": Rest(Story({("open", 1): "no answer"}, bars=2, orders=1)),
    "no_answer_but_there": Rest(Story({("submit", 1): "no answer"}, bars=2, orders=1)),
    "submit_lost": Rest(Story({("submit", 1): "lost"}, bars=2, orders=1)),
    "order_refused": Rest(Story({("submit", 1): "rejected"}, bars=2, orders=1)),
    "dies_after_the_order": Rest(Story({("submit", 1): "dies after"}, bars=3, orders=1)),
    **{
        f"dies_{when}_{port}_{number}": Rest(
            Story({(port, number): f"dies {when}"}, bars=3, orders=1)
        )
        for when in ("before", "after")
        for port, number in (("open", 1), ("open", 2), ("cancel", 1), ("audit", 2))
    },
    **{
        f"dies_after_state_{n}": Rest(Story({("state", n): "dies after"}, bars=3, orders=1))
        for n in range(1, 8)
    },
    "dies_twice": Rest(
        Story({("cancel", 1): "dies after", ("open", 3): "dies before"}, bars=3, orders=1)
    ),
}


def told(world: RestingWorld) -> list[dict[str, Any]]:
    """The events of a world in the words of ``proofs/tla/LiveLimitRun.tla``."""
    story, events, book = world.story, world.book.events, world.book
    lines: list[dict[str, Any]] = [{"event": "world", "bars": story.bars, "orders": story.orders}]
    newest, shown, over = 0, (-1, None), True
    #: The orders that a fill ends, and when: one that a cancel ended first has its event already.
    ended = {(e.bar, e.number): e.at for e in events if e.what == "cancel" and e.said}
    fills = [(at, named(i)) for i, at in book.until.items() if ended.get(named(i)) != at]
    fills.sort(reverse=True)
    for event, after in zip(events, [*events[1:], None], strict=True):
        while newest < world.newest(event.at):
            newest += 1
            lines.append({"event": "bar", "bar": newest})
        while fills and fills[-1][0] <= event.at and (event.at, event.what) != (
            book.since[_id(world, fills[-1][1])], "submit",
        ):  # fmt: skip
            bar, number = fills.pop()[1]
            lines.append({"event": "fill", "bar": bar, "number": number})
        lines += _line(event, after)
        if event.what in ("start", "crash"):
            over = event.what == "crash"
        elif event.what == "state":
            session, state, _ = event.said
            if state is not None and (event.bar, state) != shown:
                shown = (event.bar, state)
                lines.append({"event": "state", "bar": event.bar, "state": state})
            if session == "stopped" and not over:
                lines.append({"event": "stop"})
                over = True
    return lines


def _id(world: RestingWorld, order: tuple[int, int]) -> str:
    return next(order_id for order_id in world.book.since if named(order_id) == order)


def _line(event: Event, after: Event | None) -> list[dict[str, Any]]:
    order: Mapping[str, Any] = {"bar": event.bar, "number": event.number}
    what, said = event.what, event.said
    if what in ("start", "crash"):
        return [{"event": what}]
    if what in ("reserve", "find", "settled", "mark", "unmark"):
        return [{"event": what, **order}]
    if what == "submit":
        return [{"event": what, **order, "arrives": bool(said)}]
    if what == "answer":
        name = {"acked": "acked", "ORDER_REJECTED": "rejected"}.get(said, "error")
        return [{"event": what, **order, "said": name}]
    if what == "read":
        name = "read_again" if said == "decision" else "read"
        return [{"event": name, "good": after is not None and after.what == "shown"}]
    if what == "open":
        return [{"event": what, "doubt": said[0], "orders": [list(one) for one in said[1]]}]
    if what == "cancel":
        return [{"event": what, **order, "gone": said}]
    if what == "cancel_row":
        name = {"done": "clear", "ORDER_REJECTED": "clear", "not sent": "not sent"}.get(
            said, "unclear"
        )
        return [{"event": what, **order, "said": name}]
    return []


def record(name: str, killed: bool = True) -> list[dict[str, Any]]:
    """One recorded run; its processes really die."""
    with played(RUNS[name], killed=killed) as world:
        return told(world)


def main(folder: Path) -> None:
    for name in RUNS:
        lines = "".join(json.dumps(line) + "\n" for line in record(name))
        (folder / f"{name}.ndjson").write_text(lines, encoding="utf-8")


if __name__ == "__main__":
    serve_all()
    main(Path(sys.argv[1]))
