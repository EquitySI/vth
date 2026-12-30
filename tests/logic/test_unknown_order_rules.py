"""The rules of FINAL-7302 on the real code: an order without an answer is "result unknown", and vth asks
the venue what became of it by reading only (Spec 33 sections 5.6 and 5.7).

``SEND-R9``: what counts as a known result. The test writes the send journal and the order audit as the
service writes them, cuts them where a crash would, reads them back and works out from the rows that
are whole which orders have a known result.

``SEND-R10``: the real service and a stand-in connector of each kind, with a count of every request.
``SEND-R11`` and ``SEND-R12``: the real files and the real service, whose one question to the venue
is scripted. No test opens a socket.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import os
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, NamedTuple

import pytest

from logic.every import Drawn, drawn, every
from logic.test_live_settle_rules import (
    ACCOUNT,
    FAULTS,
    KEY,
    LOOP,
    ORDERS,
    REF,
    Venue,
    connectors,
    installed,  # noqa: F401 - the connectors of the demo hosts, for every test here
)
from vector_trading.connectors import registry, trail
from vector_trading.connectors.credentials import MemoryStore
from vector_trading.connectors.demo_guard import DEMO_ENDPOINTS
from vector_trading.connectors.errors import (
    ConnectorConfigError,
    ConnectorError,
    RateLimited,
    UnknownOrderState,
    VenueUnavailable,
)
from vector_trading.connectors.models import Environment, OrderRequest
from vector_trading.connectors.send_journal import SendJournal
from vector_trading.connectors.service import ConnectorService, OrderAudit
from vector_trading.services import live_settle
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.live_journal import Journal
from vector_trading.services.live_session_base import Files as SessionFiles
from vector_trading.services.live_settle import look_up

AT = "2026-01-05T10:00:{:02}.000Z"
ORDER = {"symbol": "BTCUSDT", "side": "BUY", "type": "LIMIT", "qty": "0.001", "limit_price": "9"}

# -- SEND-R9 ----------------------------------------------------------------------------------------

#: The two codes that say the order is surely not at the venue.
REFUSED = ("ORDER_CONSTRAINT", "ORDER_REJECTED")
CODES = (
    *REFUSED,
    "VENUE_UNAVAILABLE",
    "ORDER_UNKNOWN",
    "ORDER_DUPLICATE",
    "CONNECTOR_RATE_LIMITED",
    "CONNECTOR_AUTH_REQUIRED",
    "CONNECTOR_CONFIG",
    "CONNECTOR_HALTED",
    "SOMETHING_NEW",
    "ORDER_REJECTED_LATER",
    "",
)
#: The other rows of an id: none of them says what the venue did with the order.
OTHERS = ("dry run", "refused before", "cancel", "no result", "half an answer")


class Cut(NamedTuple):
    """``orders``: the audit rows of each order in turn: ``ack``, a code of ``CODES`` or one of ``OTHERS``.
    ``journal`` and ``audit``: how many bytes a crash cut off the end of each file."""

    orders: tuple[tuple[str, ...], ...]
    journal: int = 0
    audit: int = 0


def a_row(order_id: str, says: str) -> dict[str, Any]:
    row: dict[str, Any] = {
        "at": AT.format(30),
        "action": "submit",
        "dry_run": False,
        "client_order_id": order_id,
        "request": {**ORDER, "client_order_id": order_id},
        "risk": {"order_value": "0.009"},
        "sent": True,
    }
    ack = {"venue_order_id": "7", "status": "NEW", "submitted_at": AT.format(31)}
    if says == "ack":
        return {**row, "result": ack}
    if says == "dry run":
        return {**row, "dry_run": True, "sent": False, "result": {"would_submit": True}}
    if says == "refused before":
        return {**row, "sent": False, "error": {"code": "ORDER_REJECTED", "message": "no"}}
    if says == "cancel":
        return {**row, "action": "cancel", "result": {"canceled": True}}
    if says == "no result":
        return {**row, "result": None}
    if says == "half an answer":
        return {**row, "result": {"status": "NEW"}}
    return {**row, "error": {"code": says, "message": "no"}}


def cut(lines: list[dict[str, Any]], off: int) -> tuple[bytes, int]:
    """The file with ``off`` bytes cut off its end, and how many of its lines are still whole."""
    text = [json.dumps(line, separators=(",", ":")) for line in lines]
    data = "".join(f"{line}\n" for line in text).encode()
    left = max(0, len(data) - off)
    whole, end = 0, 0
    for line in text:
        end += len(line) + 1
        whole += end - 1 <= left  # a line that lacks only its newline is whole
    return data[:left], whole


def some_files(draw: Drawn) -> Cut:
    says = ("ack", *CODES, *REFUSED, *OTHERS)
    orders = tuple(
        tuple(draw.choice(says) for _ in range(draw.choice((0, 1, 1, 1, 2, 3))))
        for _ in range(draw.randint(1, 4))
    )
    return Cut(orders, draw.choice((0, 0, 0, 1, 40, 200)), draw.choice((0, 0, 1, 2, 60, 400, 900)))


@pytest.fixture(scope="module")
def folder(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("files")


FOLDER: list[Path] = []


@pytest.fixture(autouse=True)
def _folder(folder: Path) -> None:
    FOLDER[:] = [folder]


@every(
    drawn(some_files),
    Cut((("VENUE_UNAVAILABLE",), ("ORDER_REJECTED",))),  # d-1 is unknown, d-2 is known
    Cut(((),)),
    Cut((("ORDER_REJECTED", "VENUE_UNAVAILABLE"), ("ORDER_REJECTED", "ORDER_CONSTRAINT"))),
    Cut((("VENUE_UNAVAILABLE", "ack"), ("ack", "ORDER_UNKNOWN"))),
    Cut((("SOMETHING_NEW",), ("refused before",), ("dry run", "cancel"))),
    Cut((("VENUE_UNAVAILABLE",), ("ack",)), journal=1),
    Cut((("ack",), ("ORDER_REJECTED",)), audit=2),
)
def test_send_r9_no_answer_is_unknown(files: Cut) -> None:
    ids = [f"d-{number}" for number in range(1, len(files.orders) + 1)]
    lines = [
        {
            "v": 1,
            "client_order_id": order_id,
            "at": AT.format(number),
            "order_value": "0.009",
            "request": {**ORDER, "client_order_id": order_id},
        }
        for number, order_id in enumerate(ids)
    ]
    rows = [
        (order_id, says)
        for order_id, answers in zip(ids, files.orders, strict=True)
        for says in answers
    ]
    journal = SendJournal(FOLDER[0] / "a.sends.jsonl")
    kept, _ = cut(lines, files.journal)
    journal.path.write_bytes(kept)
    data, whole = cut([a_row(*row) for row in rows], files.audit)
    journal.audit.write_bytes(data)

    try:
        sends = journal.read()
    except ConnectorConfigError:
        sends = {}
    listed = [
        row["client_order_id"]
        for row in trail.unknown_orders(sends, OrderAudit(journal.audit).read(), {})
        if row["state"] == trail.RESULT_UNKNOWN
    ]

    expected = []
    for order_id in ids:
        said = [says for row_id, says in rows[:whole] if row_id == order_id]
        ends = [s for s in said if s not in ("ack", "dry run", "refused before", "cancel")]
        handed_over = order_id in sends or "ack" in said or bool(ends)
        known = "ack" in said or (bool(ends) and all(end in REFUSED for end in ends))
        if handed_over and not known:
            expected.append(order_id)
    assert listed == expected, (
        f"SEND-R9: {files}: expected {expected} as result unknown, got {listed}"
    )


@contextmanager
def quickly() -> Iterator[None]:
    """The connectors are read once for all cases, and nothing waits for the disk: no power is cut."""
    found = connectors()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(registry, "discover", lambda: found)
        patch.setattr(os, "fsync", lambda descriptor: None)
        yield


# -- SEND-R10 ---------------------------------------------------------------------------------------


class Look(NamedTuple):
    """An order without an answer, and what the venue says to each question about it."""

    connector: str
    goes: str  # ``lost``: the venue took it; ``dropped``: it never arrived
    answers: tuple[str | None, ...]
    age: int = 90


class Desk:
    """One account whose home and venue live through many stories, a day and more apart."""

    def __init__(self, home: Path, connector: str) -> None:
        self.venue = Venue(home, connector)
        self.told, self.began = 0, self.venue.clock.now
        LOOP.run_until_complete(self.venue.sign_in())

    async def look(self) -> dict[str, Any]:
        """``look_up`` in a new process."""
        async with self.venue.service() as service:
            return await look_up(service, self.venue.home, self.venue.key, self.venue.clock)

    async def again(self, order_id: str, **changes: str) -> str:
        """The code of the same order, sent once more."""
        async with self.venue.service() as service:
            try:
                order = self.venue.order(order_id, **changes)
                await service.submit(self.venue.key, order, dry_run=False)
            except ConnectorError as error:
                return error.code
        return "sent"


DESKS: dict[str, Desk] = {}
_NUMBERS = itertools.count()


def desk_of(connector: str) -> Desk:
    """A new home after 8 stories: the files that every command reads stay short."""
    desk = DESKS.get(connector)
    if desk is None or desk.told >= 8:
        home = FOLDER[0] / f"desk-{next(_NUMBERS)}"
        desk = DESKS[connector] = Desk(home, connector)
    desk.told += 1
    return desk


def a_look(draw: Drawn) -> Look:
    answers = (None, None, *FAULTS)
    return Look(
        draw.choice(tuple(ORDERS)),
        draw.choice(("lost", "dropped")),
        tuple(draw.choice(answers) for _ in range(draw.randint(1, 2))),
        draw.choice((90, 90, 91, 600)),
    )


@every(
    drawn(a_look, 16),
    *(Look(name, goes, (None,)) for name in ORDERS for goes in ("lost", "dropped")),
    Look("binance-demo", "dropped", (None, None, None)),
    *(Look("dnse-sandbox", "lost", (fault, None)) for fault in FAULTS),
    parts=8,
)
def test_send_r10_the_look_up_only_reads(look: Look) -> None:
    with quickly():
        desk = desk_of(look.connector)
    venue, order_id = desk.venue, f"d-{desk.told}"
    size = str(desk.told * Decimal(ORDERS[look.connector]["qty"]))

    async def story() -> None:
        taken = len(venue.mock.orders)
        await venue.submit(order_id, look.goes, qty=size)
        venue.advance(look.age)
        there = len(venue.mock.orders)
        assert there == taken + (look.goes == "lost")
        for fault in look.answers:
            venue.requests.clear()
            venue.answers = [None if fault is None else FAULTS[fault]]
            found = await desk.look()
            assert venue.writes() == [], (
                f"SEND-R10: {look}: expected 0 writes, got {venue.writes()}"
            )
            assert {host for _, host, _ in venue.requests} == {DEMO_ENDPOINTS[look.connector]}
            path = "/orders" if venue.coded else "/order"
            questions = [request for request in venue.requests if request[2] == path]
            assert len(questions) == 1, f"SEND-R10: {look}: 1 look-up, got {len(questions)}"
            # Whatever the venue said, the same id goes out to nobody.
            venue.requests.clear()
            assert await desk.again(order_id, qty=size) == "ORDER_UNKNOWN"
            assert venue.writes() == [], f"SEND-R10: {look}: the id was sent again"
            assert len(venue.mock.orders) == there
            if order_id in found:
                assert (look.goes, fault) == ("lost", None)
                venue.requests.clear()
                assert await desk.look() == {}
                assert venue.requests == []  # a settled order is not asked for again
                break
            assert (look.goes, fault) != ("lost", None)
        # Two days on, at the hour of the first story: no story meets the end of the venue's day.
        venue.clock.now = desk.began + desk.told * timedelta(days=2)
        venue.requests.clear()
        assert await desk.look() == {}
        assert venue.requests == []
        if venue.coded:  # its session lasts 8 hours
            await venue.sign_in_again()

    with quickly():
        LOOP.run_until_complete(story())


# -- SEND-R11 and SEND-R12: the files, and a venue whose one answer is scripted ----------------------

NOW = datetime(2026, 1, 5, 12, tzinfo=UTC)
LOOKED = replace(ACCOUNT, max_orders_per_day=5)
LIVE = replace(ACCOUNT, environment=Environment.LIVE)


def stamp(at: datetime) -> str:
    return at.strftime("%Y-%m-%dT%H:%M:%S.") + f"{at.microsecond // 1000:03}Z"


def seconds(number: float) -> timedelta:
    return timedelta(seconds=number)


class Asked(NamedTuple):
    order_id: str
    at: datetime


class Shop:
    """The real service on real files. ``find_order`` is scripted: ``says`` holds the answer about each
    order and ``jumps`` how far the clock moves with each question in turn."""

    def __init__(self) -> None:
        self.home = FOLDER[0] / "shop"
        self.store = MemoryStore()
        self.now = NOW
        self.service = ConnectorService(self.home, store=self.store, clock=lambda: self.now)
        self.service.find_order = self.find_order  # type: ignore[method-assign]
        self.sends = self.service.send_journal(KEY).path
        self.audit = self.service.audit(KEY).path
        self.lock = FileLock(SessionFiles(self.home, REF).lock)
        self.says: dict[str, str] = {}
        self.jumps: list[float] = []
        self.asked: list[Asked] = []

    def fill(
        self,
        lines: Sequence[tuple[str, float, Mapping[str, Any]]],
        rows: Sequence[Mapping[str, Any]],
        settled: Sequence[tuple[str, str, str | None]] = (),
        account: Any = LOOKED,
    ) -> None:
        """``lines``: the id, the age in seconds and the order of each send journal line."""
        self.now, self.asked, self.jumps = NOW, [], []
        self.store.save(account)
        self.sends.parent.mkdir(parents=True, exist_ok=True)
        text = [
            json.dumps(
                {
                    "v": 1,
                    "client_order_id": order_id,
                    "at": stamp(NOW - seconds(age)),
                    "order_value": "0.009",
                    "request": {**order, "client_order_id": order_id},
                }
            )
            for order_id, age, order in lines
        ]
        self.sends.write_text("".join(f"{line}\n" for line in text))
        self.audit.write_text("".join(f"{json.dumps(row)}\n" for row in rows))
        kept = [
            {
                "v": 1,
                "seq": number,
                "at": "2026-01-05T11:00:00Z",
                "session": "s-1",
                "event": "settled",
                "client_order_id": order_id,
                "result": result,
                "venue_order_id": venue_id,
            }
            for number, (order_id, result, venue_id) in enumerate(settled, start=1)
        ]
        journal = Journal(self.home, REF)
        journal.path.write_text("".join(f"{json.dumps(line)}\n" for line in kept))
        assert len(journal.read()) == len(settled)

    async def find_order(self, key: str, order_id: str) -> dict[str, Any] | None:
        assert key == KEY
        self.asked.append(Asked(order_id, self.now))
        self.now += seconds(self.jumps.pop(0) if self.jumps else 0)
        says = self.says[order_id]
        if says == "none":
            return None
        if says == "slow":
            await asyncio.sleep(3600)
        if says == "away":
            raise VenueUnavailable("away")
        if says == "limited":
            raise RateLimited(retry_after=5)
        if says == "damaged":
            raise ConnectorConfigError("odd", field="find_order")
        if says == "crash":
            raise RuntimeError("odd")
        if says in ("ambiguous", "other_order", "archived", "day_over", "no reason"):
            error = UnknownOrderState("words")
            if says != "no reason":
                error.details["reason"] = says
            raise error
        return {"venue_order_id": says, "status": "FILLED"}

    def look(self) -> dict[str, dict[str, Any]]:
        with quickly():
            return LOOP.run_until_complete(
                look_up(self.service, self.home, KEY, lambda: self.now, read_seconds=0.002)
            )

    def settled(self) -> dict[str, tuple[str, str | None]]:
        lines = Journal(self.home, REF).read()
        ids = [line["client_order_id"] for line in lines]
        assert len(ids) == len(set(ids)), f"SEND-R12: two settled lines for one order: {ids}"
        return {line["client_order_id"]: (line["result"], line["venue_order_id"]) for line in lines}


SHOPS: list[Shop] = []


def shop() -> Shop:
    if not SHOPS:
        SHOPS.append(Shop())
    return SHOPS[0]


#: Every answer that leaves an order at "result unknown".
IN_DOUBT = ("none", "away", "limited", "damaged", "crash", "ambiguous", "other_order", "archived",
            "no reason", "slow")  # fmt: skip
DAY = 24 * 3600


class Sent(NamedTuple):
    """One order: its age in seconds, what the venue says, and whose it is: ``person``, ``session`` or
    ``hand`` (a line without the order, written in a recovery)."""

    age: float
    says: str
    whose: str = "person"


class Morning(NamedTuple):
    orders: tuple[Sent, ...]
    jumps: tuple[float, ...] = ()
    live: bool = False
    #: A live session holds the runner lock.
    held: bool = False


def a_morning(draw: Drawn) -> Morning:
    ages = (90, 90, 89.999, 90.001, 89, 91, 120, 3600, DAY, DAY, DAY - 1, DAY + 0.001, 0, 30, -5)
    answers = ("found", "found", "found", "day_over", *IN_DOUBT[:-1], *IN_DOUBT[:-1])
    orders = tuple(
        Sent(
            draw.choice(ages),
            draw.choice(answers),
            draw.choice(("person", "person", "person", "person", "person", "session", "hand")),
        )
        for _ in range(draw.randint(1, 8))
    )
    jumps = tuple(draw.choice((0, 0, 0, 1, -1, 10, -3600, DAY)) for _ in range(draw.randint(0, 3)))
    odd = draw.randint(0, 9)
    return Morning(orders, jumps, live=odd == 0, held=odd == 1)


@every(
    drawn(a_morning),
    Morning((Sent(90, "found"),)),
    Morning((Sent(90, "none"),)),
    Morning((Sent(89, "found"),)),
    Morning((Sent(DAY, "found"), Sent(DAY + 0.001, "found"))),
    Morning(tuple(Sent(90 + number, "found") for number in range(7))),
    Morning((Sent(90, "found"), Sent(100, "slow"), Sent(110, "day_over"))),
    Morning((Sent(90, "found"),), live=True),
    Morning((Sent(90, "found"),), held=True),
    Morning((Sent(100, "found"), Sent(91, "none")), jumps=(-10,)),
    *(Morning((Sent(90, says),)) for says in IN_DOUBT),
)
def test_send_r11_in_doubt_it_was_sent(story: Morning) -> None:
    desk = shop()
    names = {
        "person": "d-{}",
        "hand": "h-{}",
        "session": f"{REF.connector}-{REF.account}-17-X-{{}}",
    }
    ids = [names[order.whose].format(n) for n, order in enumerate(story.orders, start=1)]
    orders = dict(zip(ids, story.orders, strict=True))
    # Oldest first, as the journal has them, and each with a quantity of its own.
    lines = sorted(
        (
            (name, order.age, {**ORDER, "qty": f"0.00{n}"})
            for n, (name, order) in enumerate(orders.items(), 1)
        ),
        key=lambda line: -line[1],
    )
    rows = [
        {
            **a_row(name, "VENUE_UNAVAILABLE"),
            "at": stamp(NOW - seconds(age)),
            "request": {**order, "client_order_id": name},
        }
        for name, age, order in lines
    ]
    desk.fill(lines, rows, account=LIVE if story.live else LOOKED)
    if "hand" in {order.whose for order in story.orders}:
        text = [json.loads(line) for line in desk.sends.read_text().splitlines()]
        for line in text:
            line["request"] = None if line["client_order_id"][0] == "h" else line["request"]
        desk.sends.write_text("".join(f"{json.dumps(line)}\n" for line in text))
    desk.says = {name: f"v-{name}" if o.says == "found" else o.says for name, o in orders.items()}
    desk.jumps = list(story.jumps)
    before = (desk.sends.read_bytes(), desk.audit.read_bytes())
    counted = desk.service._sent_today(KEY, NOW)
    if story.held:
        assert desk.lock.try_acquire()
    try:
        answers = desk.look()
    finally:
        desk.lock.release()

    sent_at = {name: NOW - seconds(age) for name, age, _ in lines}
    for name, at in desk.asked:
        age = at - sent_at[name]
        assert seconds(90) <= age <= seconds(DAY), (
            f"SEND-R11: {story}: {name} was asked for {age.total_seconds()} s after its line"
        )
        assert orders[name].whose == "person"
    asked = [name for name, _ in desk.asked]
    assert len(asked) == len(set(asked)) <= 5
    if story.live:
        assert asked == [], f"SEND-R11: {story}: a live account was asked"
    elif not any(story.jumps):
        may = [name for name, age, _ in reversed(lines) if 90 <= age <= DAY and name[0] == "d"]
        assert asked == may[:5], f"SEND-R11: {story}: expected {may[:5]} to be asked, got {asked}"

    expected = {
        name: ("at_venue", f"v-{name}") if orders[name].says == "found" else ("day_over", None)
        for name in asked
        if orders[name].says in ("found", "day_over")
    }
    shown = {name: (line["result"], line["venue_order_id"]) for name, line in answers.items()}
    assert shown == expected, f"SEND-R11: {story}: expected {expected}, got {shown}"
    assert desk.settled() == ({} if story.held else expected)
    if story.held:
        assert {line["at"] for line in answers.values()} <= {None}
    # Everything else stays "result unknown", and every order counts as sent, as before.
    sends, audit = desk.service.send_journal(KEY).read(), desk.service.audit(KEY).read()
    states = {r["client_order_id"]: r["state"] for r in trail.unknown_orders(sends, audit, answers)}
    left = {name: trail.RESULT_UNKNOWN for name in ids}
    assert states == {**left, **{name: result for name, (result, _) in expected.items()}}
    assert (desk.sends.read_bytes(), desk.audit.read_bytes()) == before
    assert desk.service._sent_today(KEY, NOW) == counted
    assert counted[0] == {name for name, at in sent_at.items() if at.date() == NOW.date()}


# -- SEND-R12 ----------------------------------------------------------------------------------------


class One(NamedTuple):
    """One order. ``state``: ``acked``, ``settled`` (as at the venue, before this call), ``over`` (settled
    otherwise) or ``unknown``. ``venue_id``: the venue's id in the acknowledgement, in the line or in the
    answer. ``says``: ``found`` or an answer of ``IN_DOUBT``. ``size``: its quantity."""

    state: str
    venue_id: str = "7"
    says: str = "found"
    size: int = 1
    young: bool = False


def some_orders(draw: Drawn) -> tuple[One, ...]:
    return tuple(
        One(
            draw.choice(("acked", "settled", "over", "unknown", "unknown", "unknown")),
            draw.choice(("7", "8", "9")),
            draw.choice(("found", "found", "found", "found", "none", "ambiguous", "away")),
            draw.randint(1, 3),
            draw.randint(0, 5) == 0,
        )
        for _ in range(draw.randint(1, 5))
    )


class Told:
    """A connector that is told the orders of this home."""

    environment = Environment.SANDBOX

    def __init__(self, names_by_client_id: bool) -> None:
        self.names_by_client_id = names_by_client_id
        self.orders: dict[str, tuple[str, OrderRequest]] = {}
        self.times: dict[str, datetime] = {}

    def remember_orders(self, orders: Mapping[str, tuple[str, OrderRequest]]) -> None:
        self.orders = dict(orders)

    def remember_send_times(self, times: Mapping[str, datetime]) -> None:
        self.times = dict(times)


@every(
    drawn(some_orders),
    (One("acked", "7"), One("unknown", "8", size=2)),  # two names
    (One("acked", "7"), One("unknown", "7", size=2)),  # 7 keeps its name
    (One("unknown", "8"), One("unknown", "8", size=2)),  # neither gets 8
    (One("settled", "8"), One("unknown", "8", size=2)),
    (One("settled", "7"), One("acked", "7", size=2)),
    (One("settled", "7"), One("settled", "7", size=2)),
    (One("unknown", "8"), One("unknown", "9", young=True)),
    (One("unknown", "8"), One("unknown", "9", says="away")),
    (One("unknown", "8", says="away"), One("unknown", "9")),
    (One("unknown", "8"), One("unknown", "9")),
)
def test_send_r12_one_order_one_name(story: tuple[One, ...]) -> None:
    desk = shop()
    orders = {f"d-{number}": one for number, one in enumerate(story, start=1)}
    count = len(orders)
    #: Oldest first; the young ones were sent last.
    ages = {
        name: (60.0 if one.young else 200.0) - number
        for number, (name, one) in enumerate(orders.items())
    }
    names = sorted(orders, key=lambda name: -ages[name])
    lines = [(name, ages[name], {**ORDER, "qty": f"0.00{orders[name].size}"}) for name in names]
    rows = []
    for name in names:
        row = a_row(name, "ack" if orders[name].state == "acked" else "ORDER_UNKNOWN")
        if orders[name].state == "acked":
            row = {**row, "environment": "SANDBOX"}
            row["result"] = {**row["result"], "venue_order_id": orders[name].venue_id}
        rows.append(row)
    old = [
        (name, "at_venue" if one.state == "settled" else "day_over",
         one.venue_id if one.state == "settled" else None)
        for name, one in orders.items() if one.state in ("settled", "over")
    ]  # fmt: skip
    desk.fill(lines, rows, old)
    desk.says = {name: o.venue_id if o.says == "found" else o.says for name, o in orders.items()}
    answers = desk.look()
    assert len(lines) == count

    open_ones = [name for name in names if orders[name].state == "unknown"]
    asked = [name for name in reversed(open_ones) if not orders[name].young]
    assert [name for name, _ in desk.asked] == asked
    found = [name for name in asked if orders[name].says == "found"]
    silent = [name for name in open_ones if orders[name].young or orders[name].says == "away"]
    acked = {one.venue_id: name for name, one in orders.items() if one.state == "acked"}
    before = [one.venue_id for one in orders.values() if one.state == "settled"]
    expected = {}
    for name in found:
        one = orders[name]
        shared = [other for other in found if orders[other].venue_id == one.venue_id]
        if one.venue_id in acked or one.venue_id in before or shared != [name]:
            continue
        # In doubt it stays "result unknown".
        if any(orders[other].size == one.size for other in silent):
            continue
        expected[name] = one.venue_id
    got = {name: line["venue_order_id"] for name, line in answers.items()}
    assert got == expected, f"SEND-R12: {story}: expected {expected}, got {got}"

    named = {name: one.venue_id for name, one in orders.items() if one.state == "settled"}
    named |= expected
    mine = {
        name: venue_id
        for name, venue_id in named.items()
        if venue_id not in acked and list(named.values()).count(venue_id) == 1
    }
    by_number, by_name = Told(False), Told(True)
    for connector in (by_number, by_name):
        desk.service._remember_orders(connector, REF)  # type: ignore[arg-type]
    told = {name: venue_id for name, (venue_id, _) in by_number.orders.items()}
    assert len(set(told.values())) == len(told), f"SEND-R12: {story}: one id, two names: {told}"
    for venue_id in acked:
        owner = next(name for name, number in told.items() if number == venue_id)
        assert orders[owner].state == "acked", f"SEND-R12: {story}: {venue_id} got the name {owner}"
    assert {name: v for name, v in told.items() if orders[name].state != "acked"} == mine, (
        f"SEND-R12: {story}: expected the names {mine}, got {told}"
    )
    assert all(order.client_order_id == name for name, (_, order) in by_number.orders.items())
    assert {name: at for name, at in by_number.times.items() if name in mine} == {
        name: NOW - seconds(ages[name]) for name in mine
    }
    full = {name: one.venue_id for name, one in orders.items() if one.state == "acked"} | mine
    assert {name: v for name, (v, _) in by_name.orders.items()} == {
        name: full.get(name, "") for name in orders
    }


# -- around the rules --------------------------------------------------------------------------------


def test_the_limits_of_the_look_up() -> None:
    limits = (live_settle.FIRST_ANSWER, live_settle.LAST_LOOK)
    assert limits == (timedelta(seconds=90), timedelta(hours=24))
    assert (live_settle.MOST_LOOKS, live_settle.LOOK_SECONDS) == (5, 10.0)
