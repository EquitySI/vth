"""The rules of FINAL-7001 on the real code: which fills of a DNSE account are one and the same.

DNSE numbers the fills of an order `<order number>-<cumulative quantity>` and may use an order
number again on another day. So a DNSE fill is known by its id and the DNSE day of its time, which
starts at 00:00 UTC+7 (``FIL-R1``). A fill that is read again is one line (``FIL-R2``), and one that
comes with other content moves no state (``FIL-R3``). The key is no claim (``FIL-R4``), the anchor
counts on its day (``FIL-R5``), and a page that names an order moves no state (``FIL-R6``). A day with
a known fill that came with other content is not moved over (``FIL-R7``). Spec 33 section 5.7.

The journal is the real one, called as the connector service calls it, in a folder of its own for
each case. The pages are made up; no test opens a socket. What a rule expects is worked out here
from the drawn case, the DNSE day too.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, NamedTuple

import pytest

from logic.every import Drawn, drawn, every
from vector_trading.connectors import fill_journal, registry
from vector_trading.connectors.fill_journal import FillJournal, FillState
from vector_trading.connectors.models import Fill, FillsPage, Side

#: The ids of the rules: the live connector of DNSE and its sandboxes.
DNSE = ("dnse", "dnse-sandbox", "dnse-lightspeed-api-v2", "dnse-lightspeed-api-v2-sandbox")
#: Those that follow the claim rules of DNSE; the live one of the API V2 claims nothing.
CLAIMING = ("dnse", "dnse-sandbox", "dnse-lightspeed-api-v2-sandbox")
VIETNAM = timezone(timedelta(hours=7))
#: The start of the first DNSE day of every case: 28 December.
MONDAY = datetime(2026, 12, 28, tzinfo=VIETNAM)
#: Seconds into a DNSE day: its first and last ones, 07:00 (a new day in UTC), 10:00 and 14:45.
SECONDS = (0, 1, 25_199, 25_200, 36_000, 53_100, 86_399)
#: Memory in place of a disk: the files of a case are gone at its end.
MEMORY = "/dev/shm" if os.path.isdir("/dev/shm") else None  # noqa: S108 - a random folder in it


@pytest.fixture(scope="module", autouse=True)
def _no_disk_wait() -> Iterator[None]:
    """No rule here is about a power cut, so nothing waits for the disk."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(os, "fsync", lambda descriptor: None)
        yield


@contextmanager
def a_journal(connector: str) -> Iterator[FillJournal]:
    with tempfile.TemporaryDirectory(dir=MEMORY) as home:
        new_process()
        yield FillJournal.for_account(Path(home), connector, "main")


def new_process() -> None:
    """Forgets what the process before had read of the journal."""
    fill_journal._TAILS.clear()


class Part(NamedTuple):
    """A fill as DNSE names it: the order's number and the quantity filled so far, on a day."""

    order: int
    quantity: int
    day: int  # days after MONDAY
    second: int  # into that day

    @property
    def fill_id(self) -> str:
        return f"{self.order}-{self.quantity}"

    @property
    def at(self) -> datetime:
        return MONDAY + timedelta(days=self.day, seconds=self.second)

    @property
    def price(self) -> int:
        """Another one on each day: 25,000 on 28 December, 27,000 on 29 December."""
        return 25_000 + 2_000 * self.day

    def fill(self, **other: Any) -> Fill:
        values = {
            "fill_id": self.fill_id,
            "client_order_id": f"c-{self.order}",
            "symbol": "ACB",
            "side": Side.BUY,
            "qty": Decimal(self.quantity),
            "price": Decimal(self.price),
            "fee": Decimal(0),
            "fee_currency": "VND",
            "at": self.at.astimezone(UTC),
        }
        return Fill(**{**values, **other})


def a_part(draw: Drawn) -> Part:
    return Part(
        draw.choice((1001, 1002)),
        draw.choice((100, 300)),
        draw.randint(0, 2),
        draw.choice(SECONDS),
    )


def dnse_day(row: dict[str, Any]) -> date:
    return datetime.fromisoformat(row["at"]).astimezone(VIETNAM).date()


def lines(journal: FillJournal) -> list[dict[str, Any]]:
    """Every line of the file: a reader of the journal may not hide a second one."""
    return [json.loads(line) for line in journal.path.read_text(encoding="utf-8").splitlines()]


# ----------------------------------------------------------------------------------------- FIL-R1


class Reads(NamedTuple):
    """The pages of an account, one after the other; a new process may read the next one."""

    connector: str
    pages: tuple[tuple[Part, ...], ...]
    new_process: tuple[bool, ...]


def some_reads(draw: Drawn) -> Reads:
    count = draw.randint(1, 4)
    return Reads(
        draw.choice(DNSE),
        tuple(tuple(a_part(draw) for _ in range(draw.randint(1, 3))) for _ in range(count)),
        tuple(bool(draw.randint(0, 1)) for _ in range(count)),
    )


FIRST, NEXT_DAY = Part(1001, 100, 0, 36_000), Part(1001, 100, 1, 36_000)


@every(
    drawn(some_reads),
    Reads("dnse-sandbox", ((FIRST,), (NEXT_DAY,)), (False, True)),
    Reads("dnse-lightspeed-api-v2", ((FIRST, NEXT_DAY),), (False,)),
    Reads("dnse", ((FIRST, FIRST),), (False,)),
)
def test_fil_r1_fill_key_includes_dnse_day(case: Reads) -> None:
    with a_journal(case.connector) as journal:
        booked: dict[tuple[str, int], Part] = {}
        for number, page in enumerate(case.pages):
            if case.new_process[number]:
                new_process()
            read_at = max(part.at for part in page) + timedelta(seconds=30)
            cursor = f"p{number}" if number else None
            fills = tuple(part.fill() for part in page)
            journal.record_locked(cursor, FillsPage(fills, f"p{number + 1}"), read_at)
            for part in page:
                booked.setdefault((part.fill_id, part.day), part)
        wanted = sum(part.quantity for part in booked.values())
        rows, unreadable = journal.read()
        for where, found in (("the file", lines(journal)), ("read()", rows)):
            total = sum(Decimal(row["qty"]) for row in found)
            assert (len(found), total) == (len(booked), wanted), (
                f"FIL-R1: {where} has {len(found)} lines and {total} shares, "
                f"expected {len(booked)} lines and {wanted} shares"
            )
            keys = {(row["fill_id"], (dnse_day(row) - MONDAY.date()).days) for row in found}
            assert keys == set(booked), f"FIL-R1: {where} has the fills {sorted(keys)}"
            assert all(
                Decimal(row["price"]) == 25_000 + 2_000 * (dnse_day(row) - MONDAY.date()).days
                for row in found
            ), f"FIL-R1: {where} has a fill at the price of another day"
        assert unreadable == 0


# ----------------------------------------------------------------------------------------- FIL-R2


class Again(NamedTuple):
    """Fills that are read ``times`` over, each time so many minutes after the last fill."""

    connector: str
    fills: tuple[Part, ...]
    before: int  # how many of them the version before this change had stored
    times: tuple[int, ...]  # minutes; a DNSE day has 1,440
    new_process: tuple[bool, ...]
    other_name: tuple[bool, ...]  # the read names the orders by the venue's id


def read_again(draw: Drawn) -> Again:
    drawn_fills = [a_part(draw) for _ in range(draw.randint(1, 4))]
    fills = tuple({(part.fill_id, part.day): part for part in drawn_fills}.values())
    count = draw.randint(1, 4)
    return Again(
        draw.choice(DNSE),
        fills,
        draw.randint(0, len(fills)),
        tuple(draw.choice((0, 1, 300, 1_439, 1_440, 4_000)) for _ in range(count)),
        tuple(bool(draw.randint(0, 1)) for _ in range(count)),
        tuple(bool(draw.randint(0, 1)) for _ in range(count)),
    )


def line_of_before(part: Part) -> bytes:
    """The line that the version before this change wrote, byte for byte (Spec 33 section 5.7)."""
    at = part.at.astimezone(UTC)
    return (
        f'{{"v":1,"fill_id":"{part.fill_id}","client_order_id":"c-{part.order}","symbol":"ACB",'
        f'"side":"BUY","qty":"{part.quantity}","price":"{part.price}","fee":"0",'
        f'"fee_currency":"VND","at":"{at:%Y-%m-%dT%H:%M:%SZ}","read_at":"{at:%Y-%m-%dT%H:%M:%S}.000Z"}}\n'
    ).encode()


@every(
    drawn(read_again),
    # Three times on 28 December and once on 29 December, then the same from a journal of before.
    Again("dnse-sandbox", (FIRST,), 0, (0, 1, 300, 1_440), (False,) * 4, (False,) * 4),
    Again("dnse", (FIRST,), 1, (0, 1, 300, 1_440), (True,) * 4, (False, True, True, True)),
)
def test_fil_r2_a_repeated_read_is_one_line(case: Again) -> None:
    with a_journal(case.connector) as journal:
        journal.path.parent.mkdir(exist_ok=True)
        kept = b"".join(line_of_before(part) for part in case.fills[: case.before])
        journal.path.write_bytes(kept)
        last = max(part.at for part in case.fills)
        for number, minutes in enumerate(case.times):
            if case.new_process[number]:
                new_process()
            other = {"client_order_id": "1001"} if case.other_name[number] else {}
            page = FillsPage(tuple(part.fill(**other) for part in case.fills), "p1")
            journal.record_locked(None, page, last + timedelta(minutes=minutes))
            now = journal.path.read_bytes()
            assert now.startswith(kept), "FIL-R2: a line that was there has changed"
            kept = now
            found = [(row["fill_id"], row["qty"]) for row in lines(journal)]
            wanted = [(part.fill_id, str(part.quantity)) for part in case.fills]
            assert found == wanted, f"FIL-R2: read {number + 1} times: {found}, expected {wanted}"
            rows, unreadable = journal.read()
            assert (len(rows), unreadable) == (len(wanted), 0), "FIL-R2: read() differs"


# ----------------------------------------------------------------------------------------- FIL-R3

#: What a fill may come with when it is read again. The first ones are the same content.
SAME: tuple[dict[str, Any], ...] = (
    {},
    {"price": Decimal("25000.0"), "qty": Decimal("100.00")},
    {"price": Decimal("2.5E+4")},
    {"client_order_id": "1001"},
    {"fee": Decimal("12.5"), "fee_currency": "USD"},
    {"at": MONDAY.astimezone(UTC)},
)
OTHER: tuple[dict[str, Any], ...] = (
    {"price": Decimal(27_000)},
    {"price": Decimal("25000.01")},
    {"qty": Decimal(200)},
    {"symbol": "HPG"},
    {"side": Side.SELL},
    {"side": Side.SELL, "client_order_id": "1001", "price": Decimal(24_000)},
)


class Differs(NamedTuple):
    """Known fills that come again, each with one of ``SAME`` or ``OTHER``, beside new ones."""

    connector: str
    changes: tuple[dict[str, Any], ...]  # one for each known fill
    new: int
    claimed: bool  # an empty page at 10:01 made a claim
    from_cursor: bool  # the read starts at the stored cursor, not at the start
    next_day: bool
    new_process: bool


def a_difference(draw: Drawn) -> Differs:
    pool = SAME if draw.randint(0, 1) else SAME + OTHER
    return Differs(
        draw.choice(DNSE),
        tuple(draw.choice(pool) for _ in range(draw.randint(1, 3))),
        draw.randint(0, 2),
        bool(draw.randint(0, 1)),
        bool(draw.randint(0, 1)),
        bool(draw.randint(0, 1)),
        bool(draw.randint(0, 1)),
    )


class Heard(logging.Handler):
    """What the journal logs."""

    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@contextmanager
def heard() -> Iterator[list[logging.LogRecord]]:
    handler = Heard()
    fill_journal.logger.addHandler(handler)
    try:
        yield handler.records
    finally:
        fill_journal.logger.removeHandler(handler)


@every(
    drawn(a_difference),
    Differs("dnse-sandbox", ({"price": Decimal("25000.0")},), 0, True, True, False, False),
    Differs("dnse-sandbox", ({"price": Decimal(27_000)},), 0, True, True, False, False),
    Differs("dnse-lightspeed-api-v2", ({"price": Decimal(27_000)},), 1, True, True, False, True),
)
def test_fil_r3_other_content_moves_no_state(case: Differs) -> None:
    known = [Part(1001 + n, 100, 0, 36_000 + n) for n in range(len(case.changes))]
    first = MONDAY + timedelta(hours=10, seconds=30)
    with a_journal(case.connector) as journal, heard() as records:
        journal.record_locked(None, FillsPage(tuple(p.fill() for p in known), "p1"), first)
        if case.claimed:
            journal.record_locked("p1", FillsPage((), "p1"), first + timedelta(seconds=30))
        before, stored = journal.state(), journal.path.read_bytes()
        assert records == []

        day = 1 if case.next_day else 0
        new = [Part(2001 + n, 100, day, 39_600 + n) for n in range(case.new)]
        again = [p.fill(**change) for p, change in zip(known, case.changes, strict=True)]
        page = FillsPage((*again, *(p.fill() for p in new)), "p2")
        if case.new_process:
            new_process()
        later = MONDAY + timedelta(days=day, hours=11, minutes=1)
        journal.record_locked("p1" if case.from_cursor else None, page, later)

        after = journal.path.read_bytes()
        assert after.startswith(stored), "FIL-R3: the first line did not stay"
        assert len(after.splitlines()) == len(known) + len(new), "FIL-R3: not one line for each"
        state = journal.state()
        count = sum(change in OTHER for change in case.changes)
        if count:
            assert state == before, f"FIL-R3: {count} fills came with other content: {state}"
            # And the claim does not grow from the page that was not taken.
            journal.record_locked("p2", FillsPage((), "p2"), later + timedelta(minutes=1))
            assert journal.state() == before, "FIL-R3: the next empty page claims over it"
            said = [(record.levelno, record.getMessage()) for record in records]
            text = f"event=known_fill_other_content connector={case.connector} fills={count}"
            assert said == [(logging.WARNING, text)], f"FIL-R3: the log says {said}"
            return
        assert records == [], "FIL-R3: a warning for the same content"
        start = MONDAY + timedelta(days=day)
        claims = case.connector in CLAIMING
        if case.from_cursor or (claims and not case.next_day):
            wanted = ("p2", page.fills[-1].fill_id, before.since, before.read_through)
        elif claims:  # a read from the start on a new day begins a new chain
            wanted = ("p2", page.fills[-1].fill_id, start, None)
        else:
            wanted = (before.cursor, before.anchor, before.since, before.read_through)
        found = (state.cursor, state.anchor, state.since, state.read_through)
        assert found == wanted, f"FIL-R3: the same content: the state is {found}, not {wanted}"


# ----------------------------------------------------------------------------------------- FIL-R4


def two_pages(journal: FillJournal) -> FillState:
    """A page of one fill and an empty page at its cursor, on one DNSE day."""
    at = FIRST.at + timedelta(minutes=1)
    journal.record_locked(None, FillsPage((FIRST.fill(),), "p1"), at)
    journal.record_locked("p1", FillsPage((), "p1"), at + timedelta(minutes=1))
    return journal.state()


@pytest.mark.parametrize(
    ("connector", "claims"),
    [
        ("dnse", True),
        ("dnse-sandbox", True),
        ("dnse-lightspeed-api-v2", False),
        ("dnse-lightspeed-api-v2-sandbox", True),
        ("binance", False),
        ("okx", True),
        ("bybit", True),
        ("fake", True),
    ],
)
def test_fil_r4_the_key_is_no_claim(
    connector: str, claims: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    through = FIRST.at + timedelta(minutes=2) if claims else None
    with a_journal(connector) as journal:
        state = two_pages(journal)
        assert (state.cursor, state.read_through) == ("p1", through), f"FIL-R4: {connector}"
        # The key is there with a claim and without one: only the four ids tell the days apart.
        journal.record_locked("p1", FillsPage((NEXT_DAY.fill(),), "p2"), NEXT_DAY.at)
        assert len(lines(journal)) == (2 if connector in DNSE else 1), f"FIL-R4: {connector}"
    # Another answer of ``fill_venue`` is another claim, whatever the key is.
    for venue, wanted in (("dnse", FIRST.at + timedelta(minutes=2)), ("binance", None)):
        monkeypatch.setattr(registry, "fill_venue", lambda name, venue=venue: venue)
        with a_journal(connector) as journal:
            assert two_pages(journal).read_through == wanted, f"FIL-R4: {connector} as {venue}"


# ----------------------------------------------------------------------------------------- FIL-R5


class Chain(NamedTuple):
    """A chain of 28 December and one page after it."""

    connector: str
    fills: int  # of the chain; the last one is its anchor
    claimed: bool
    days: int  # from the chain to the page
    goes_on: bool  # on the day of the page, an empty page at the stored cursor came before it
    second: int  # of the page's read, into its day
    cursor: str | None  # "p1" is the stored one
    anchor: str  # what the page has with the id of the anchor: "its fill", "a new fill", ""
    beside: int  # other fills on the page


def a_chain(draw: Drawn) -> Chain:
    return Chain(
        draw.choice(DNSE),
        draw.randint(1, 3),
        bool(draw.randint(0, 1)),
        draw.randint(0, 2),
        bool(draw.randint(0, 1)),
        draw.choice((36_060, 53_100, 86_399)) if draw.randint(0, 1) else draw.choice(SECONDS),
        draw.choice(("elsewhere", "elsewhere", None, "p1")),
        draw.choice(("its fill", "a new fill", "")),
        draw.randint(0, 2),
    )


@every(
    drawn(a_chain),
    Chain("dnse-sandbox", 1, True, 0, False, 39_600, "elsewhere", "its fill", 1),
    Chain("dnse-sandbox", 1, True, 1, False, 39_600, "elsewhere", "a new fill", 1),
    Chain("dnse-sandbox", 1, True, 1, False, 39_600, "elsewhere", "its fill", 1),
    # The claim goes on over midnight, and the next day uses the id of the anchor again.
    Chain("dnse-sandbox", 1, True, 1, True, 39_600, "elsewhere", "a new fill", 0),
)
def test_fil_r5_the_anchor_counts_on_its_day(case: Chain) -> None:
    chain = [Part(1000 + case.fills - n, 100, 0, 36_000 - n) for n in reversed(range(case.fills))]
    anchor = chain[-1]
    read_at = MONDAY + timedelta(days=case.days, seconds=case.second)
    with a_journal(case.connector) as journal:
        at = anchor.at + timedelta(seconds=30)
        journal.record_locked(None, FillsPage(tuple(p.fill() for p in chain), "p1"), at)
        if case.claimed:
            journal.record_locked("p1", FillsPage((), "p1"), at)
        if case.goes_on:
            journal.record_locked("p1", FillsPage((), "p1"), read_at)
        before, claims = journal.state(), case.connector in CLAIMING
        assert (before.cursor, before.anchor) == ("p1", anchor.fill_id)
        fills = []
        if case.anchor:
            # On the day of the chain there is one fill with that id: the anchor itself.
            fills = [anchor._replace(day=case.days if case.anchor == "a new fill" else 0)]
        fills += [Part(3001 + n, 100, case.days, 36_010 + n) for n in range(case.beside)]
        if not fills:
            fills = [Part(3001, 100, case.days, 36_010)]
        page = FillsPage(tuple(part.fill() for part in fills), "p2")
        journal.record_locked(case.cursor, page, read_at)

        state = journal.state()
        same_day = case.days == 0 or case.goes_on  # as ``since``: the day of the page
        is_anchor = case.anchor == "its fill" or (case.anchor != "" and case.days == 0)
        moved = FillState("p2", before.read_through, before.since, page.fills[-1].fill_id)
        if case.cursor == "p1":  # the stored cursor: as before this change, on every day
            wanted = moved
        elif case.cursor is None and claims and not same_day:  # a new chain: as before this change
            start = MONDAY + timedelta(days=case.days)
            wanted = FillState("p2", None, start, page.fills[-1].fill_id)
        elif claims and same_day and is_anchor:
            wanted = moved
        else:
            wanted = before
        assert state == wanted, f"FIL-R5: the state is {state}, expected {wanted}"


# ----------------------------------------------------------------------------------------- FIL-R6


@dataclass(frozen=True)
class NamingPage(FillsPage):
    """A page that has the field, as a connector of DNSE gives it."""

    incomplete: tuple[str, ...] = ()


class Turn(NamedTuple):
    """One read of 28 December."""

    fills: int  # new ones on its page
    names: tuple[str, ...] | None  # ``None``: a page without the field
    stored_cursor: bool
    new_process: bool


class Turns(NamedTuple):
    connector: str
    reads: tuple[Turn, ...]


def some_turns(draw: Drawn) -> Turns:
    return Turns(
        draw.choice(DNSE),
        tuple(
            Turn(
                draw.choice((0, 0, 1, 2)),
                draw.choice((None, (), ("c-1002",), ("c-1002", "c-1003"))),
                bool(draw.randint(0, 4)),
                bool(draw.randint(0, 1)),
            )
            for _ in range(draw.randint(1, 6))
        ),
    )


NAMES = ("c-1002",)


@every(
    drawn(some_turns),
    # 10:00:31 is claimed, the page that names an order moves nothing, the next one does.
    Turns(
        "dnse-sandbox",
        (
            Turn(1, None, True, False),
            Turn(0, None, True, False),
            Turn(0, NAMES, True, False),
            Turn(0, (), True, False),
        ),
    ),
    Turns(
        "dnse-lightspeed-api-v2",
        (Turn(1, (), True, True), Turn(1, NAMES, True, True), Turn(1, None, True, True)),
    ),
)
def test_fil_r6_a_named_order_moves_no_state(case: Turns) -> None:
    claims = case.connector in CLAIMING
    with a_journal(case.connector) as journal:
        wanted, count = FillState(None, None), 0
        for number, read in enumerate(case.reads):
            if read.new_process:
                new_process()
            at = MONDAY + timedelta(hours=10, seconds=31 + 45 * number)
            new = [Part(4001 + count + n, 100, 0, 36_000 + count + n) for n in range(read.fills)]
            count += len(new)
            cursor = wanted.cursor if read.stored_cursor else "elsewhere"
            after = f"p{number + 1}" if new else cursor
            fills = tuple(part.fill() for part in new)
            if read.names is None:
                page = FillsPage(fills, after)
            else:
                page = NamingPage(fills, after, incomplete=read.names)
            journal.record_locked(cursor, page, at)

            if not read.names and read.stored_cursor:
                since = MONDAY if claims else None
                if new:
                    wanted = replace(wanted, cursor=after, anchor=new[-1].fill_id, since=since)
                elif claims:
                    wanted = replace(wanted, since=since, read_through=at)
            state = journal.state()
            assert state == wanted, f"FIL-R6: read {number + 1}: {state}, expected {wanted}"
            assert len(lines(journal)) == count, "FIL-R6: a fill of the page is not stored"
        files = [path.read_bytes() for path in journal.path.parent.iterdir() if path.is_file()]
        assert not any(b"c-100" in content for content in files), "FIL-R6: a name is stored"


# ----------------------------------------------------------------------------------------- FIL-R7

DAY = timedelta(days=1)


class Look(NamedTuple):
    """One read of an account, and what its page has."""

    days: int  # from the read before
    second: int  # into its day; a read is at least 45 s after the one before
    page: str  # "empty", "new", "other", "two contents" or "named"
    beside: int  # new fills beside it
    known: int  # which known fill comes with other content
    change: int  # what is other: the price, a little of it, the quantity, the symbol, the side
    from_start: bool  # not from the stored cursor: the page lists every fill of its day
    new_process: bool


class Looks(NamedTuple):
    connector: str
    reads: tuple[Look, ...]


def some_looks(draw: Drawn) -> Looks:
    return Looks(
        draw.choice(DNSE),
        tuple(
            Look(
                draw.choice((0, 0, 0, 0, 1, 2)),
                draw.choice(SECONDS),
                draw.choice(("empty", "empty", "empty", "new", "other", "two contents", "named")),
                draw.choice((0, 0, 1)),
                draw.randint(0, 5),
                draw.randint(0, 4),
                draw.randint(0, 2) == 0,
                bool(draw.randint(0, 1)),
            )
            for _ in range(draw.randint(2, 7))
        ),
    )


def with_other_content(part: Part, change: int) -> Fill:
    changes: tuple[dict[str, Any], ...] = (
        {"price": Decimal(part.price + 3_000)},
        {"price": Decimal(part.price) + Decimal("0.01")},
        {"qty": Decimal(part.quantity + 100)},
        {"symbol": "HPG"},
        {"side": Side.SELL},
    )
    return part.fill(**changes[change])


def day_start(moment: datetime) -> datetime:
    return moment.astimezone(VIETNAM).replace(hour=0, minute=0, second=0, microsecond=0)


def files(journal: FillJournal) -> list[bytes]:
    """The bytes of the journal and of its state."""
    paths = (journal.path, journal.state_path)
    return [path.read_bytes() if path.exists() else b"" for path in paths]


def look(days: int, second: int, page: str, new_process: bool = False) -> Look:
    return Look(days, second, page, 0, 0, 0, False, new_process)


#: 10:00 one fill, 10:01 an empty page, 11:01 the fill with another price, 11:02 an empty page.
IN_DOUBT = (look(0, 36_000, "new"), look(0, 36_060, "empty"), look(0, 39_660, "other"))


@every(
    drawn(some_looks, size=96),
    Looks("dnse-sandbox", (*IN_DOUBT, look(0, 39_720, "empty"))),
    Looks("dnse-sandbox", (*IN_DOUBT, look(0, 39_720, "empty", new_process=True))),
    # The next DNSE day moves as today, from its first second.
    Looks("dnse", (*IN_DOUBT, look(0, 86_399, "empty", True), look(1, 0, "empty", True))),
    Looks("dnse-sandbox", (look(0, 36_000, "two contents"), look(0, 36_060, "empty"))),
)
def test_fil_r7_a_day_in_doubt_is_not_moved_over(case: Looks) -> None:
    claims = case.connector in CLAIMING
    with a_journal(case.connector) as journal:
        wanted, known, in_doubt = FillState(None, None), [], set()
        at = MONDAY
        for number, read in enumerate(case.reads):
            if read.new_process:
                new_process()
            asked = day_start(at) + read.days * DAY + timedelta(seconds=read.second)
            at = max(at + timedelta(seconds=45), asked) if number else asked
            today = day_start(at)
            day, second = (today - MONDAY).days, (at - today).seconds
            other = read.page == "other" and bool(known)
            new = [
                Part(5001 + len(known) + n, 100, day, second)
                for n in range(read.beside + (read.page in ("new", "two contents")))
            ]
            cursor = None if read.from_start else wanted.cursor
            old = [part for part in known if part.day == day] if read.from_start else []
            fills = [part.fill() for part in (*old, *new)]
            if other:
                fills.append(with_other_content(known[read.known % len(known)], read.change))
            if read.page == "two contents":
                fills.append(with_other_content(new[-1], read.change))
            after = f"p{number + 1}" if fills else cursor
            names = ("c-9001",) if read.page == "named" else ()
            page = NamingPage(tuple(fills), after, incomplete=names)
            before = files(journal)
            journal.record_locked(cursor, page, at)

            # What the state must be, from the case alone.
            listed = {part.fill_id for part in old}
            known += new
            if other or read.page == "two contents":
                in_doubt.add(today)
            elif read.page != "named":
                last = fills[-1].fill_id if fills else None
                since = wanted.since
                restarts = claims and cursor is None and since is not None and since < today
                if fills and restarts:
                    wanted = FillState(after, None, today, last)
                elif fills and (
                    cursor == wanted.cursor
                    or (claims and since == today and wanted.anchor in listed)
                ):
                    first = today if claims and wanted == FillState(None, None) else since
                    wanted = replace(wanted, cursor=after, anchor=last, since=first)
                elif not fills and claims and today not in in_doubt:
                    if restarts:
                        wanted = FillState(None, at, today, None)
                    elif cursor == wanted.cursor:
                        same = wanted.read_through and day_start(wanted.read_through) == today
                        wanted = replace(wanted, read_through=at, since=since if same else today)
            state = journal.state()
            where = f"FIL-R7: read {number + 1} at {at:%d %B %H:%M:%S}"
            assert state == wanted, f"{where}: the state is {state}, expected {wanted}"
            stored = files(journal)
            assert stored[0].startswith(before[0]), f"{where}: a line has changed"
            assert len(lines(journal)) == len(known), f"{where}: not one line for each fill"
            if stored[1] != before[1]:
                named = "doubted" in json.loads(stored[1])
                assert named == (today in in_doubt), f"{where}: the state is {stored[1]!r}"
