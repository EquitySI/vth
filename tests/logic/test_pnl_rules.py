"""The rules of FINAL-63 on the real code: what the profit and loss of an account may say.

``PNL-R1`` to ``PNL-R11`` (Spec 33 section 10.3). Each rule is worked out here a second time, with sums
of ``fractions.Fraction`` over the drawn case, and compared with the strings the code writes. The fill
journal is the real one where a rule is about a repeated, turned round or missing fill. The venue is a
list in memory whose fills arrive between the reads; no test opens a socket.

A result that needs a division (an average) is compared within half of the last written decimal, every
other one exactly.
"""

from __future__ import annotations

import asyncio
import os
import re
import tempfile
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any, NamedTuple

import pytest

from logic.every import Drawn, drawn, every
from vector_trading.connectors import fill_journal
from vector_trading.connectors.fill_journal import FillJournal
from vector_trading.connectors.models import Fill, FillsPage, Side
from vector_trading.services import connector_figures as figures
from vector_trading.services import connector_positions as positions

#: The start of the day of every case, in UTC: 31 December for ``fake``, and for ``dnse``.
STARTS = {
    "fake": datetime(2026, 12, 31, tzinfo=UTC),
    "dnse": datetime(2026, 12, 30, 17, tzinfo=UTC),
}
MONEY = {"fake": "USDT", "dnse": "VND"}
NAME = {"fake": "BTCUSDT", "dnse": "HPG"}
#: Seconds after the start of the day at which the account is read.
READ = 36_000
QTYS = ("1", "3", "40", "100", "0.5", "0.00000001", "7.123")
PRICES = ("100", "110", "25000", "25400.5", "0.0001", "31000.25")
WRITTEN = re.compile(r"-?(0|[1-9]\d*)(\.\d*[1-9])?")
LAST = Fraction(1, 10**12)
#: Memory in place of a disk: the files of a case are gone at its end.
MEMORY = "/dev/shm" if os.path.isdir("/dev/shm") else None  # noqa: S108 - a random folder in it


@pytest.fixture(scope="module", autouse=True)
def _no_disk_wait() -> Iterator[None]:
    """No rule here is about a power cut, so nothing waits for the disk."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(os, "fsync", lambda descriptor: None)
        yield


class Row(NamedTuple):
    """One fill: ``second`` is after the start of the day, negative before it."""

    second: int
    buys: bool
    qty: str
    price: str
    fee: str = "0"
    paid: str = ""  # the account's currency
    number: int = 0

    @property
    def signed(self) -> Fraction:
        return Fraction(self.qty) * (1 if self.buys else -1)

    @property
    def cash(self) -> Fraction:
        """What the fill brought in, before its fee."""
        return -self.signed * Fraction(self.price)


def value_of(text: str) -> Fraction:
    assert WRITTEN.fullmatch(text) and text != "-0", text
    return Fraction(text)


def exact(number: Fraction) -> Fraction:
    """``number`` with 12 decimals, half-even."""
    return round(number / LAST) * LAST


def near(text: str, number: Fraction) -> bool:
    return abs(value_of(text) - number) <= LAST / 2 + Fraction(1, 10**25)


def text_of(number: Fraction) -> str:
    """A fraction with a finite decimal form, in full."""
    scaled = number * 10**24
    assert scaled.denominator == 1
    return format(Decimal(scaled.numerator).scaleb(-24), "f")


def stamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def held(
    symbol: str, qty: Fraction, mark: str | None, average: str = "1", worth: str | None = None
) -> dict[str, Any]:
    if worth is None and mark is not None:
        worth = text_of(qty * Fraction(mark))
    return {
        "symbol": symbol,
        "qty": text_of(qty),
        "avg_price": average,
        "market_price": mark,
        "market_value": worth,
    }


def snapshot(currency: str, at: datetime, *rows: dict[str, Any]) -> dict[str, Any]:
    return {"currency": currency, "positions": list(rows), "at": stamp(at)}


def line(venue: str, row: Row, symbol: str | None = None) -> dict[str, Any]:
    return {
        "fill_id": f"f-{row.number:03d}",
        "symbol": symbol or NAME[venue],
        "side": "BUY" if row.buys else "SELL",
        "qty": row.qty,
        "price": row.price,
        "fee": row.fee,
        "fee_currency": row.paid or MONEY[venue],
        "at": stamp(STARTS[venue] + timedelta(seconds=row.second)),
    }


def in_order(rows: Sequence[Row]) -> list[Row]:
    return sorted(rows, key=lambda row: (row.second, row.number))


def day_of(
    venue: str,
    opening: Fraction,
    rows: Sequence[Row],
    mark: str | None = "105",
    average: str = "1",
    since: int | None = None,
) -> dict[str, Any]:
    """The row of the one symbol: ``opening`` held before every fill, all of them claimed."""
    now = STARTS[venue] + timedelta(seconds=READ)
    qty = opening + sum(row.signed for row in rows)
    own = [held(NAME[venue], qty, mark, average)] if qty else []
    first = None if since is None else STARTS[venue] + timedelta(seconds=since)
    fills = figures.DayFills([line(venue, row) for row in rows], first, now)
    day = figures.day_figures(f"{venue}:main", snapshot(MONEY[venue], now, *own), now, fills)
    for name in ("realized_pnl", "fees", "fees_included", "total_pnl"):  # one symbol is the account
        assert day["symbols"] == [] or day["symbols"][0][name] == day[name]
    return day["symbols"][0] if day["symbols"] else day


class Book(NamedTuple):
    """An account with average cost, in fractions. ``average`` is ``None`` when it is not known."""

    qty: Fraction
    average: Fraction | None
    realized: Fraction | None

    def after(self, row: Row, counts: bool) -> Book:
        price, signed = Fraction(row.price), row.signed
        qty, average, realized = self.qty, self.average, self.realized
        same = min(abs(qty), abs(signed)) if qty * signed < 0 else Fraction(0)
        if same and counts:
            gain = None if average is None else (price - average) * (same if qty > 0 else -same)
            realized = None if realized is None or gain is None else realized + gain
        rest = abs(signed) - same
        if rest and abs(qty) == same:  # opened, or turned over
            average = price
        elif rest and average is not None:
            average = (abs(qty) * average + rest * price) / (abs(qty) + rest)
        return Book(qty + signed, average, realized)


def book(opening: Fraction, rows: Sequence[Row]) -> Book:
    state = Book(opening, None, Fraction(0))
    for row in in_order(rows):
        state = state.after(row, row.second >= 0)
    return state


def a_row(draw: Drawn, number: int, first: int = 0, fee: bool = True) -> Row:
    second = draw.choice(
        tuple(s for s in (-90_000, -1, 0, 1, 60, 61, 3600, READ - 1) if s >= first)
    )
    return Row(
        second,
        bool(draw.randint(0, 1)),
        draw.choice(QTYS),
        draw.choice(PRICES),
        draw.choice(("0", "2500", "0.001", "-1.5")) if fee else "0",
        number=number,
    )


# -- PNL-R1 ----------------------------------------------------------------------------------------


class One(NamedTuple):
    venue: str
    qty: str
    average: str
    mark: str


def one(draw: Drawn) -> One:
    sign = draw.choice(("", "-"))
    qty = draw.choice(("0", sign + draw.choice(QTYS)))
    return One(draw.choice(("fake", "dnse")), qty, draw.choice(PRICES), draw.choice(PRICES))


@every(
    drawn(one),
    One("dnse", "100", "25000", "25400"),
    One("dnse", "-100", "25000", "25400"),
)
def test_pnl_r1_unrealized_has_the_sign_of_the_position(case: One) -> None:
    now, qty = STARTS[case.venue], Fraction(case.qty)
    own = held(NAME[case.venue], qty, case.mark, case.average)
    data = figures.with_figures(f"{case.venue}:main", snapshot(MONEY[case.venue], now, own), now)
    gain = qty * (Fraction(case.mark) - Fraction(case.average))
    (row,) = data["positions"]
    assert value_of(row["unrealized_pnl"]) == gain
    assert value_of(data["totals"]["unrealized_pnl"]) == gain
    assert value_of(row["notional"]) == abs(qty) * Fraction(case.mark)
    assert row["unknown"] == {}


# -- PNL-R2 ----------------------------------------------------------------------------------------


class Mark(NamedTuple):
    connector: str
    mark: str | None
    average: str
    late: int  # milliseconds from the read to the clock


def a_mark(draw: Drawn) -> Mark:
    return Mark(
        draw.choice(("fake", "dnse", "dnse-sandbox", "binance-demo", "okx", "bybit-sandbox")),
        draw.choice((None, "NaN", "Infinity", "-Infinity", "0", "-0", "-1", "25400", "25400")),
        draw.choice(("25000", "25000", "25000", "0", "-3", "NaN")),
        draw.choice((0, 1, 4999, 5000, 5001, 60_000, -1, -5000, -5001, -86_400_000)),
    )


@every(
    drawn(a_mark),
    Mark("dnse", "25400", "25000", 5000),
    Mark("dnse", "25400", "25000", 5001),
    Mark("dnse", "0", "25000", 0),
)
def test_pnl_r2_no_figure_from_an_unusable_mark(case: Mark) -> None:
    at = datetime(2026, 12, 31, 3, tzinfo=UTC)
    now = at + timedelta(milliseconds=case.late)
    worth = None if case.mark is None else "2540000"
    own = held("HPG", Fraction(100), None, case.average, worth) | {"market_price": case.mark}
    key, seen = f"{case.connector}:main", snapshot("VND", at, own)
    data = figures.with_figures(key, seen, now)
    (row,) = data["positions"]

    why = None
    if case.mark is None:
        why = "no_mark"
    elif case.mark != "25400":
        why = "bad_mark"
    elif abs(case.late) > 5000:
        why = "stale_mark"
    given = case.connector in ("fake", "dnse", "dnse-sandbox") and case.average == "25000"
    assert (row["notional"], row["unknown"].get("notional")) == (
        ("2540000", None) if why is None else (None, why)
    )
    assert (row["unrealized_pnl"], row["unknown"].get("unrealized_pnl")) == (
        (None, "no_average_price") if not given else ("40000", None) if why is None else (None, why)
    )
    assert (row["average_source"] == "venue") == given
    no_time = why in ("no_mark", "bad_mark")
    assert (row["mark_at"] is None, row["mark_source"] is None) == (no_time, no_time)

    (summed,) = positions.by_symbol([(key, data)])
    for name in ("notional", "unrealized_pnl"):
        assert summed[name] == row[name] == data["totals"][name]
        assert summed["unknown"].get(name) == row["unknown"].get(name)
    assert (summed["market_price"], summed["unknown"].get("market_price")) == (
        ("25400", None) if why is None else (None, why)
    )

    bought = Row(READ // 2, True, "100", "25000")
    if case.connector in (
        "fake",
        "dnse",
        "dnse-sandbox",
    ):  # the others cannot name the fill's money
        venue = "fake" if case.connector == "fake" else "dnse"
        rows = [line(venue, bought, "HPG") | {"fee_currency": "VND", "at": stamp(at)}]
        day = figures.day_figures(key, seen, now, figures.DayFills(rows, None, at))
        assert (day["total_pnl"], day["unknown"].get("total_pnl")) == (
            ("40000", None) if why is None else (None, why)
        )


# -- PNL-R3, PNL-R4 --------------------------------------------------------------------------------


class Day(NamedTuple):
    venue: str
    rows: tuple[Row, ...]
    mark: str
    opening: str = "0"


def a_day(draw: Drawn) -> Day:
    rows = tuple(a_row(draw, number) for number in range(draw.randint(1, 5)))
    return Day(draw.choice(("fake", "dnse")), rows, draw.choice(PRICES))


EXAMPLE = Day(
    "dnse",
    (Row(3600, True, "100", "25000", "2500"), Row(7200, False, "40", "25500", "1020", number=1)),
    "25400",
)


@every(drawn(a_day), EXAMPLE)
def test_pnl_r3_the_total_is_cash_flow_plus_value(case: Day) -> None:
    row = day_of(case.venue, Fraction(0), case.rows, case.mark)
    fees = sum(Fraction(fill.fee) for fill in case.rows)
    qty = sum(fill.signed for fill in case.rows)
    whole = qty * Fraction(case.mark) + sum(fill.cash for fill in case.rows) - fees
    assert value_of(row["total_pnl"]) == exact(whole)
    assert value_of(row["fees"]) == fees and row["fees_included"] is True
    state = book(Fraction(0), case.rows)
    assert state.average is not None and state.realized is not None
    assert near(row["realized_pnl"], state.realized - fees)
    assert near(row["realized_pnl"], whole - state.qty * (Fraction(case.mark) - state.average))
    if case == EXAMPLE:
        assert (row["realized_pnl"], row["total_pnl"]) == ("16480", "40480")


class Turn(NamedTuple):
    venue: str
    long: bool
    known: bool  # the position was opened within the claim
    first: tuple[str, str]
    more: str  # what the second fill has beyond the first one's quantity
    price: str
    mark: str
    before: bool = False  # turned over the day before, and a part of the rest closed today


def a_turn(draw: Drawn) -> Turn:
    return Turn(
        draw.choice(("fake", "dnse")),
        bool(draw.randint(0, 1)),
        bool(draw.randint(0, 2)),
        (draw.choice(QTYS), draw.choice(PRICES)),
        draw.choice(QTYS),
        draw.choice(PRICES),
        draw.choice(PRICES),
        bool(draw.randint(0, 1)),
    )


@every(drawn(a_turn), Turn("fake", True, True, ("1", "100"), "2", "110", "105"))
def test_pnl_r4_a_turn_closes_only_what_was_held(case: Turn) -> None:
    side = 1 if case.long else -1
    (qty, bought), more, price = case.first, Fraction(case.more), Fraction(case.price)
    day = -90_000 if case.before else 0
    opened = Row(day, case.long, qty, bought)
    turned = Row(day + 60, not case.long, text_of(Fraction(qty) + more), case.price, number=1)
    rows, opening = [opened, turned], Fraction(0)
    if not case.known:  # held from before the claim, at a cost nobody knows
        rows, opening = [turned], side * Fraction(qty)
    if case.before:
        part = Row(3600, case.long, text_of(more / 2), case.mark, number=2)
        row = day_of(case.venue, opening, [*rows, part], case.mark)
        assert value_of(row["realized_pnl"]) == exact(
            more / 2 * side * (price - Fraction(case.mark))
        )
        return
    row = day_of(case.venue, opening, rows, case.mark)
    if not case.known:
        assert (row["realized_pnl"], row["unknown"]["realized_pnl"]) == (None, "older_position")
        return
    closed = side * Fraction(qty) * (price - Fraction(bought))
    rest = -side * more
    assert value_of(row["realized_pnl"]) == exact(closed)
    assert value_of(row["total_pnl"]) == exact(closed + rest * (Fraction(case.mark) - price))


# -- PNL-R5 ----------------------------------------------------------------------------------------


class Reads(NamedTuple):
    venue: str
    rows: tuple[Row, ...]
    pages: tuple[tuple[int, ...], ...]  # the numbers of the fills each read lists
    opening: str


def reads(draw: Drawn) -> Reads:
    count = draw.randint(1, 5)
    rows = tuple(a_row(draw, number) for number in range(count))
    pages = [
        tuple(draw.randint(0, count - 1) for _ in range(draw.randint(1, 4)))
        for _ in range(draw.randint(0, 3))
    ]
    rest = list(range(count))
    if draw.randint(0, 1):
        rest.reverse()
    pages.insert(draw.randint(0, len(pages)), tuple(rest))
    return Reads(draw.choice(("fake", "dnse")), rows, tuple(pages), draw.choice(("0", "0", "3")))


def a_fill(venue: str, row: Row) -> Fill:
    known = line(venue, row)
    return Fill(
        fill_id=known["fill_id"],
        client_order_id="c",
        symbol=known["symbol"],
        side=Side(known["side"]),
        qty=Decimal(known["qty"]),
        price=Decimal(known["price"]),
        fee=Decimal(known["fee"]),
        fee_currency=known["fee_currency"],
        at=datetime.fromisoformat(known["at"]),
    )


@every(drawn(reads), Reads("dnse", EXAMPLE.rows, ((1, 0), (1, 0)), "0"))
def test_pnl_r5_repeats_and_order_change_nothing(case: Reads) -> None:
    now = STARTS[case.venue] + timedelta(seconds=READ)
    with tempfile.TemporaryDirectory(dir=MEMORY) as home:
        fill_journal._TAILS.clear()
        journal = FillJournal.for_account(Path(home), case.venue, "main")
        for page in case.pages:
            fills = tuple(a_fill(case.venue, case.rows[number]) for number in page)
            journal.record_locked(None, FillsPage(fills, "1"), now)
        stored, _ = journal.read()
    opening = Fraction(case.opening)
    qty = opening + sum(row.signed for row in case.rows)
    own = [held(NAME[case.venue], qty, "25400")] if qty else []
    seen = snapshot(MONEY[case.venue], now, *own)
    day = figures.day_figures(f"{case.venue}:main", seen, now, figures.DayFills(stored, None, now))
    again = figures.day_figures(
        f"{case.venue}:main", seen, now, figures.DayFills(stored[::-1], None, now)
    )
    assert day == again
    today = [row for row in case.rows if row.second >= 0]
    state, fees = book(opening, case.rows), sum((Fraction(r.fee) for r in today), Fraction(0))
    if state.realized is None:
        reduces = all(row.signed * qty < 0 for row in today)  # then the venue's average is the cost
        expected = sum((row.cash + row.signed for row in today), Fraction(0)) if reduces else None
    else:
        expected = state.realized
    if expected is None:
        assert day["unknown"]["realized_pnl"] == "older_position"
    else:
        assert near(day["realized_pnl"], expected - (fees if today else 0))
    assert value_of(day["fees"]) == fees


# -- PNL-R6 ----------------------------------------------------------------------------------------


class Part(NamedTuple):
    connector: str
    currency: str
    symbol: str
    qty: str
    mark: str | None
    average: str


def a_part(draw: Drawn) -> Part:
    return Part(
        draw.choice(("fake", "fake", "dnse", "binance-demo")),
        draw.choice(("USDT", "VND")),
        draw.choice(("BTCUSDT", "HPG")),
        draw.choice(("", "-")) + draw.choice(QTYS),
        draw.choice((None, *PRICES)),
        draw.choice(PRICES),
    )


def parts(draw: Drawn) -> tuple[Part, ...]:
    return tuple(a_part(draw) for _ in range(draw.randint(1, 5)))


FIVE_AND_TWO = (
    Part("fake", "USDT", "BTCUSDT", "0.5", "31000", "30000"),
    Part("fake", "USDT", "BTCUSDT", "2", "2000", "1900"),
    Part("dnse", "VND", "HPG", "100", "25400", "25000"),
)


def summed(own: Sequence[Part], name: str) -> Fraction | None:
    """The sum in fractions, or ``None`` when one part cannot be known."""
    result = Fraction(0)
    for part in own:
        if part.mark is None or (name == "unrealized_pnl" and part.connector == "binance-demo"):
            return None
        less = Fraction(part.average) if name == "unrealized_pnl" else 0
        gain = Fraction(part.qty) * (Fraction(part.mark) - less)
        result += gain if name == "unrealized_pnl" else abs(gain)
    return result


@every(drawn(parts), FIVE_AND_TWO, (*FIVE_AND_TWO, FIVE_AND_TWO[0]._replace(mark=None)))
def test_pnl_r6_a_sum_has_one_currency_and_every_part(case: tuple[Part, ...]) -> None:
    at = datetime(2026, 12, 31, 3, tzinfo=UTC)

    def row(part: Part) -> dict[str, Any]:
        return held(part.symbol, Fraction(part.qty), part.mark, part.average)

    def agrees(document: dict[str, Any], own: Sequence[Part]) -> None:
        for name in ("notional", "unrealized_pnl"):
            expected = summed(own, name)
            if expected is None:
                assert document[name] is None and document["unknown"][name]
            else:
                assert value_of(document[name]) == expected
                assert name not in document["unknown"]

    accounts = [
        (
            f"{part.connector}:a{number}",
            figures.with_figures(
                f"{part.connector}:a{number}", snapshot(part.currency, at, row(part)), at
            ),
        )
        for number, part in enumerate(case)
    ]
    rows = positions.by_symbol(accounts)
    groups = {(part.symbol, part.currency) for part in case}
    assert {(row["symbol"], row["currency"]) for row in rows} == groups and len(rows) == len(groups)
    for found in rows:
        own = [p for p in case if (p.symbol, p.currency) == (found["symbol"], found["currency"])]
        agrees(found, own)
        venues = {p.connector for p in own}
        if len(venues) > 1:
            assert found["unknown"]["market_price"] == "different_venues"
        assert (found["market_price"] is None) == ("market_price" in found["unknown"])
    # One account that holds them all.
    first = [part for part in case if part.connector == case[0].connector]
    whole = figures.with_figures(
        f"{case[0].connector}:main", snapshot("USDT", at, *(row(part) for part in first)), at
    )
    agrees(whole["totals"], first)
    # Its day: a symbol without a figure leaves the sum without one.
    if case[0].connector != "binance-demo":
        bought = [
            line("fake", Row(0, True, part.qty.lstrip("-"), "1", number=number), f"S{number}")
            | {"at": stamp(at)}
            for number, part in enumerate(first)
        ]
        own_rows = [
            row(part._replace(symbol=f"S{number}", qty=part.qty.lstrip("-")))
            for number, part in enumerate(first)
        ]
        day = figures.day_figures(
            f"{case[0].connector}:main",
            snapshot("USDT", at, *own_rows),
            at,
            figures.DayFills(bought, None, at),
        )
        if any(part.mark is None for part in first):
            assert day["total_pnl"] is None and day["unknown"]["total_pnl"] == "no_mark"
        else:
            total = sum(
                abs(Fraction(part.qty)) * (Fraction(part.mark or "0") - 1) for part in first
            )
            assert value_of(day["total_pnl"]) == total


# -- PNL-R7 ----------------------------------------------------------------------------------------


class Claim(NamedTuple):
    venue: str
    since: int | None  # seconds after the start of the day
    through: int | None  # seconds after the snapshot
    second: int  # the snapshot


def a_claim(draw: Drawn) -> Claim:
    return Claim(
        draw.choice(("fake", "dnse")),
        draw.choice((None, -86_400, -1, 0, 1, 28_800)),
        draw.choice((None, -3600, -1, 0, 1, 60)),
        draw.choice((0, 1, READ, 86_399)),
    )


@every(drawn(a_claim), Claim("fake", 0, 1, READ), Claim("fake", 28_800, 1, READ))
def test_pnl_r7_a_day_needs_every_fill(case: Claim) -> None:
    start = STARTS[case.venue]
    at = start + timedelta(seconds=case.second)
    fills = figures.DayFills(
        [line(case.venue, Row(0, True, "1", "100"))],
        None if case.since is None else start + timedelta(seconds=case.since),
        None if case.through is None else at + timedelta(seconds=case.through),
    )
    seen = snapshot(MONEY[case.venue], at, held(NAME[case.venue], Fraction(1), "105"))
    day = figures.day_figures(f"{case.venue}:main", seen, at, fills)
    assert day["start"] == stamp(start) and day["date"] == "2026-12-31"
    covers = (case.since is None or case.since <= 0) and (case.through or 0) >= 0
    if covers and case.through is not None:
        assert (day["total_pnl"], day["realized_pnl"], day["fees"]) == ("5", "0", "0")
        return
    for document in (day, *day["symbols"]):
        for name in ("realized_pnl", "fees", "fees_included", "total_pnl"):
            assert document[name] is None and document["unknown"][name] == "fills_not_complete"


class Desk(NamedTuple):
    """A venue whose fills arrive while it is read: ``come`` has the call before which each does."""

    connector: str
    opening: str
    rows: tuple[Row, ...]
    come: tuple[int, ...]  # 0: before the first call
    stranger: int | None = (
        None  # after this call one more fill comes, and another process stores it
    )
    old: bool = False  # the venue answers with the account as it was before the first call
    quick: bool = False  # everything happens in one second, the finest time a snapshot has


def a_desk(draw: Drawn) -> Desk:
    rows, come, last = [], [], 0
    for number in range(draw.randint(0, 5)):
        last = max(last, draw.choice((0, 0, 0, 1, 2, 3, 4, 5, 6, 7)))
        rows.append(
            Row(0, bool(draw.randint(0, 1)), draw.choice(QTYS), draw.choice(PRICES), number=number)
        )
        come.append(last)
    old = not draw.randint(0, 5)
    return Desk(
        draw.choice(("fake", "dnse", "fake", "dnse-sandbox", "binance-demo")),
        draw.choice(("0", "0", "3")),
        tuple(rows),
        tuple(come),
        draw.choice((None, None, 2, 3, 4, 5)),
        old,
        not old and bool(draw.randint(0, 1)),
    )


class Venue:
    """The calls of the connector service over the fills of a ``Desk``, two on a page. A call takes
    a second or none. Everything that is not a read is written down."""

    def __init__(self, root: Path, case: Desk) -> None:
        self.root, self.case = root, case
        self.rules = "dnse" if case.connector.startswith("dnse") else "fake"
        self.calls: list[str] = []
        self.wrote: list[str] = []
        self.now = STARTS[self.rules] + timedelta(seconds=READ)
        self.done: list[Fill] = []
        self._arrive()
        self.first = (list(self.done), self.now)
        #: The fills that are in the last snapshot.
        self.seen: list[Fill] = []

    def _arrive(self) -> None:
        for row, call in zip(self.case.rows, self.case.come, strict=True):
            if call == len(self.calls):
                second = int((self.now - STARTS[self.rules]).total_seconds())
                self.done.append(a_fill(self.rules, row._replace(second=second)))

    def _call(self, name: str) -> None:
        self.calls.append(name)
        self.now += timedelta(seconds=0 if self.case.quick else 1)
        self._arrive()

    def _answered(self) -> None:
        if self.case.stranger != len(self.calls):
            return
        self.now += timedelta(seconds=0 if self.case.quick else 1)
        second = int((self.now - STARTS[self.rules]).total_seconds())
        self.done.append(a_fill(self.rules, Row(second, True, "7", "90", number=99)))
        cursor = self.fill_journal("").state().cursor
        while (page := self._page(cursor)).fills:
            self._keep(cursor, page)
            cursor = page.cursor
        self._keep(cursor, page)

    def _page(self, cursor: str | None) -> FillsPage:
        first = int(cursor or 0)
        fills = tuple(self.done[first : first + 2])
        return FillsPage(fills, str(first + len(fills)) if fills else cursor)

    def _keep(self, cursor: str | None, page: FillsPage) -> None:
        self.fill_journal("").record_locked(cursor, page, self.now)

    def clock(self) -> datetime:
        return self.now

    def fill_journal(self, key: str) -> FillJournal:
        return FillJournal.for_account(self.root, self.case.connector, "main")

    async def fills(self, key: str, cursor: str | None = None) -> dict[str, Any]:
        self._call("fills")
        page = self._page(cursor)
        self._keep(cursor, page)
        self._answered()
        return page.to_dict()

    async def account_snapshot(self, key: str) -> dict[str, Any]:
        self._call("account_snapshot")
        self.seen, at = self.first if self.case.old else (list(self.done), self.now)
        qty = Fraction(self.case.opening) + sum(
            Fraction(fill.qty) * (1 if fill.side is Side.BUY else -1) for fill in self.seen
        )
        own = [held(NAME[self.rules], qty, "105")] if qty else []
        self._answered()
        return snapshot(MONEY[self.rules], at, *own)

    def __getattr__(self, name: str) -> Any:
        async def writes(*args: Any, **kwargs: Any) -> None:
            self.wrote.append(name)

        return writes


def read(home: str, case: Desk, *, day: bool) -> tuple[Venue, dict[str, Any]]:
    fill_journal._TAILS.clear()
    venue = Venue(Path(home), case)
    key = f"{case.connector}:main"
    answer = asyncio.run(figures.read_account(venue, key, venue.clock, day=day))  # type: ignore[arg-type]
    return venue, answer


ONE = Row(0, True, "1", "100")


@every(
    drawn(a_desk),
    Desk("fake", "0", (ONE,), (0,)),
    Desk("fake", "0", (ONE, ONE), (0, 4)),
    Desk("fake", "0", (ONE, ONE, ONE), (0, 4, 8)),
    Desk("fake", "0", (ONE,), (0,), stranger=4),
    Desk("fake", "0", (ONE,), (0,), stranger=4, quick=True),
    Desk("fake", "0", (ONE, ONE), (0, 1), old=True),
    parts=2,
)
def test_pnl_r7_a_fill_during_the_read_is_never_half_counted(case: Desk) -> None:
    rows = tuple(row._replace(number=number) for number, row in enumerate(case.rows))
    case = case._replace(rows=rows)
    with tempfile.TemporaryDirectory(dir=MEMORY) as home:
        venue, answer = read(home, case, day=True)
    day, there = answer["day"], venue.seen
    if case.connector == "binance-demo":  # it claims nothing, so nothing is asked
        assert venue.calls == ["account_snapshot"]
        assert day["unknown"]["total_pnl"] == "fills_not_complete"
        return
    snapshots = [call for call, name in enumerate(venue.calls, 1) if name == "account_snapshot"]
    assert len(snapshots) in (1, 2)
    if day["unknown"].get("fees") == "moving":
        # Read twice, and each time a fill came between the empty page and the one after the snapshot.
        assert len(snapshots) == 2
        assert case.old or case.stranger or max(case.come) >= snapshots[1]
        assert day["total_pnl"] is None and day["realized_pnl"] is None
        return
    # Whatever is said is the truth at the moment of the snapshot.
    signed = [Fraction(f.qty) * (1 if f.side is Side.BUY else -1) for f in there]
    if case.opening == "0":
        cash = sum(
            (-s * Fraction(f.price) for s, f in zip(signed, there, strict=True)), Fraction(0)
        )
        if case.old and sum(signed) != 0 and snapshots[-1] > 5:  # seconds, one for each call
            assert day["unknown"]["total_pnl"] == "stale_mark"
        else:
            assert value_of(day["total_pnl"]) == exact(sum(signed) * 105 + cash)
    else:
        assert day["unknown"]["total_pnl"] == "open_at_day_start"


# -- PNL-R8 ----------------------------------------------------------------------------------------


class Fees(NamedTuple):
    venue: str
    rows: tuple[Row, ...]


def fees_of(draw: Drawn) -> Fees:
    venue = draw.choice(("fake", "dnse"))
    kinds = ("", "", "BNB", "USD", "BTC" if venue == "fake" else "HPG")
    rows = tuple(
        a_row(draw, number, first=0)._replace(paid=draw.choice(kinds))
        for number in range(draw.randint(1, 4))
    )
    return Fees(venue, rows)


SOLD_40 = (Row(3600, True, "100", "25000"), Row(7200, False, "40", "25500", "1", "BNB", 1))


@every(drawn(fees_of), Fees("dnse", SOLD_40))
def test_pnl_r8_an_unknown_fee_is_said(case: Fees) -> None:
    row = day_of(case.venue, Fraction(0), case.rows)
    asset = "BTC" if case.venue == "fake" else "HPG"
    paid = [fill for fill in case.rows if Fraction(fill.fee) != 0]
    if any(fill.paid == asset for fill in paid):
        for name in ("realized_pnl", "fees", "total_pnl"):
            assert row[name] is None and row["unknown"][name] == "fee_in_asset"
        assert row["fees_included"] is False
        return
    unknown = any(fill.paid for fill in paid)
    fees = Fraction(0) if unknown else sum((Fraction(fill.fee) for fill in paid), Fraction(0))
    state = book(Fraction(0), case.rows)
    assert state.realized is not None
    whole = state.qty * 105 + sum(fill.cash for fill in case.rows)
    assert near(row["realized_pnl"], state.realized - fees)
    assert value_of(row["total_pnl"]) == exact(whole - fees)
    assert row["fees_included"] is not unknown
    assert (row["fees"], row["unknown"]) == (
        (None, {"fees": "other_currency"}) if unknown else (row["fees"], {})
    )
    assert unknown or value_of(row["fees"]) == fees
    if case.rows == SOLD_40:
        assert row["realized_pnl"] == "20000"


# -- PNL-R9 ----------------------------------------------------------------------------------------


def older_days(draw: Drawn) -> Day:
    rows = tuple(a_row(draw, number, first=-90_000) for number in range(draw.randint(0, 5)))
    return Day(
        draw.choice(("fake", "dnse")),
        rows,
        draw.choice(PRICES),
        draw.choice(("0", "0", "60", "-3", "1")),
    )


@every(
    drawn(older_days),
    Day("dnse", (Row(3600, True, "100", "25000"),), "25400", "0"),
    Day("dnse", (Row(3600, True, "100", "25000"),), "25400", "60"),
)
def test_pnl_r9_a_position_from_before_has_no_day_total(case: Day) -> None:
    row = day_of(case.venue, Fraction(case.opening), case.rows, case.mark)
    before = Fraction(case.opening) + sum(r.signed for r in case.rows if r.second < 0)
    today = [fill for fill in case.rows if fill.second >= 0]
    if before != 0:
        assert (row["total_pnl"], row["unknown"]["total_pnl"]) == (None, "open_at_day_start")
        return
    qty = sum((fill.signed for fill in today), Fraction(0))
    whole = qty * Fraction(case.mark) + sum(fill.cash - Fraction(fill.fee) for fill in today)
    assert value_of(row["total_pnl"]) == exact(whole)


# -- PNL-R10 ---------------------------------------------------------------------------------------


def small_parts(draw: Drawn) -> tuple[str, ...]:
    tiny = ("0.0000000000004", "0.0000000000005", "0.00000000000049", "1", "0.1234567890125")
    return tuple(draw.choice(tiny) for _ in range(draw.randint(1, 4)))


@every(drawn(small_parts), ("0.0000000000004",) * 3, ("0.0000000000005",))
def test_pnl_r10_a_sum_is_rounded_once(case: tuple[str, ...]) -> None:
    now = STARTS["fake"] + timedelta(seconds=READ)
    rows = [held("BTCUSDT", Fraction(qty), "3", "2") for qty in case]
    whole = sum((Fraction(qty) for qty in case), Fraction(0))
    data = figures.with_figures("fake:main", snapshot("USDT", now, *rows), now)
    accounts = [
        (f"fake:{n}", figures.with_figures(f"fake:{n}", snapshot("USDT", now, row), now))
        for n, row in enumerate(rows)
    ]
    (by_symbol,) = positions.by_symbol(accounts)
    for document in (data["totals"], by_symbol):
        assert value_of(document["unrealized_pnl"]) == exact(whole)
        assert value_of(document["notional"]) == exact(3 * whole)
    # The same parts as the day of as many symbols, each bought today at 2.
    names = [f"S{number}" for number in range(len(case))]
    bought = [
        line("fake", Row(60, True, qty, "2", number=n), name)
        for n, (name, qty) in enumerate(zip(names, case, strict=True))
    ]
    own = [held(name, Fraction(qty), "3", "2") for name, qty in zip(names, case, strict=True)]
    day = figures.day_figures(
        "fake:main", snapshot("USDT", now, *own), now, figures.DayFills(bought, None, now)
    )
    assert value_of(day["total_pnl"]) == exact(whole)
    if case == ("0.0000000000004",) * 3:
        assert day["total_pnl"] == "0.000000000001"


# -- PNL-R11 ---------------------------------------------------------------------------------------


class Asked(NamedTuple):
    desk: Desk
    day: bool


def asked(draw: Drawn) -> Asked:
    return Asked(a_desk(draw), bool(draw.randint(0, 3)))


@every(drawn(asked), Asked(Desk("fake", "0", (Row(0, True, "1", "100"),), (0,)), True))
def test_pnl_r11_the_figures_only_read(case: Asked) -> None:
    with tempfile.TemporaryDirectory(dir=MEMORY) as home:
        venue, answer = read(home, case.desk, day=case.day)
    assert venue.wrote == []
    assert set(venue.calls) <= {"fills", "account_snapshot"}
    assert ("day" in answer) is case.day
    if not case.day:
        assert venue.calls == ["account_snapshot"]
