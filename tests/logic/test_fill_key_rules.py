"""The rules of FINAL-7001 on the real code: which fills of a DNSE account are one and the same.

DNSE numbers the fills of an order `<order number>-<cumulative quantity>` and may use an order
number again on another day. So a DNSE fill is known by its id and the DNSE day of its time, which
starts at 00:00 UTC+7 (``FIL-R1``). Spec 33 section 5.7.

The journal is the real one, called as the connector service calls it, in a folder of its own for
each case. The pages are made up; no test opens a socket. What a rule expects is worked out here
from the drawn case, the DNSE day too.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, NamedTuple

import pytest

from logic.every import Drawn, drawn, every
from vector_trading.connectors import fill_journal
from vector_trading.connectors.fill_journal import FillJournal
from vector_trading.connectors.models import Fill, FillsPage, Side

#: The ids of the rules: the live connector of DNSE and its sandboxes.
DNSE = ("dnse", "dnse-sandbox", "dnse-lightspeed-api-v2", "dnse-lightspeed-api-v2-sandbox")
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
