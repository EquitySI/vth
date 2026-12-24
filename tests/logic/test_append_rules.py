"""The rule of writing market data, DATA-R1 (Spec 43 section 3.2), on the real ``append_bars`` with real
files; a failure starts with the rule.

A case is one symbol: its stored bars and two batches of updates. A call costs about as much on a
small dataset as on a larger one, so one dataset holds 50 cases. What the rule expects is worked out
here for one bar at a time, from the stored bars and the updates, never with the code under test.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import NamedTuple

import polars as pl
import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from logic.every import CASES, PHASES
from vector_trading.extensions.contracts import Bar, StreamBar, append_bars
from vector_trading.services import dataset_meta
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.sources.base import dataset_schema

SYMBOLS = 50
UPDATES = 4
HOUR, SECOND = timedelta(hours=1), timedelta(seconds=1)
#: The bar ends of a case: the days of the rule's own example, each with the next hourly bar.
ENDS = tuple(
    datetime(2026, month, 1, tzinfo=UTC) + hour for month in (1, 3, 6) for hour in (0 * HOUR, HOUR)
)
JAN, JAN_1, MARCH, _, JUNE, _ = range(len(ENDS))
SLOT_OF = {end: slot for slot, end in enumerate(ENDS)}

Update = tuple[int, int]  # slot, price
Row = tuple[int, float, float, float, float, float]  # slot, open to volume


class History(NamedTuple):
    stored: dict[int, int]  # slot -> price; empty: the symbol is new in the dataset
    first: list[Update]
    second: list[Update]


def history(number: int) -> History:
    """One drawn number is a whole case, because drawing costs time. A price is 1 or 2, so an update
    is often the stored bar again."""
    number, start = divmod(number, len(ENDS) + 1)
    stored = {}
    for slot in range(len(ENDS)):
        number, price = divmod(number, 3)
        if slot == start or (slot > start and price):
            stored[slot] = max(price, 1)
    batches: list[list[Update]] = [[], []]
    for batch in batches:
        for _ in range(UPDATES):
            number, pick = divmod(number, 2 * len(ENDS) + 1)
            if pick:
                batch.append(((pick - 1) // 2, (pick - 1) % 2 + 1))
    return History(stored, *batches)


NUMBERS = (len(ENDS) + 1) * 3 ** len(ENDS) * (2 * len(ENDS) + 1) ** (2 * UPDATES)
HISTORIES = st.lists(st.integers(0, NUMBERS - 1), min_size=SYMBOLS, max_size=SYMBOLS).map(
    lambda numbers: [history(number) for number in numbers]
)
#: The first slot any symbol of the dataset may have, so that updates end before the whole dataset.
BASES = st.integers(0, len(ENDS) - 1)
#: Exactly at a bar's end, and one second beside it.
NOWS = st.builds(
    lambda end, beside: end + beside * SECOND, st.sampled_from(ENDS), st.integers(-1, 1)
)


def row(slot: int, price: int) -> Row:
    return slot, price, price + 0.5, price / 2, price + 0.25, 10.0 * price


def expected(
    stored: dict[int, int], updates: Sequence[Update], dataset_first: int, now: datetime
) -> dict[int, int]:
    """Bar by bar: the last update that may be written, else what is stored."""
    first = min(stored, default=dataset_first)
    after = {}
    for slot, end in enumerate(ENDS):
        told = [price for at, price in updates if at == slot and slot >= first and end <= now]
        if told or slot in stored:
            after[slot] = told[-1] if told else stored[slot]
    return after


class Dataset:
    """A dataset with its sidecar, as vth writes one. Its rows are newest first: a file may have any
    order."""

    def __init__(self, settings: Settings, stored: list[dict[int, int]]) -> None:
        self._settings = settings
        self._count = len(stored)
        self.file = settings.data_dir / "live.parquet"
        rows = [
            (ENDS[slot], f"S{symbol:02}", *row(slot, price)[1:])
            for symbol, bars in enumerate(stored)
            for slot, price in sorted(bars.items(), reverse=True)
        ]
        frame = pl.DataFrame(rows, schema=dataset_schema(), orient="row")
        described = dataset_meta.imported(
            self.file.name, dataset_meta.symbols_of(frame), interval="60m"
        )
        dataset_meta.save(self.file, frame, described)

    def append(self, batches: list[list[Update]], now: datetime) -> int:
        updates = [
            StreamBar(f"S{symbol:02}", "60m", Bar(ENDS[slot], *row(slot, price)[1:]))
            for symbol, batch in enumerate(batches)
            for slot, price in batch
        ]
        return append_bars("live", updates, settings=self._settings, now=now)

    def bars(self) -> list[list[Row]]:
        """The rows of each symbol, oldest first; a bar that is there twice is two rows."""
        found: list[list[Row]] = [[] for _ in range(self._count)]
        columns = ("symbol", "datetime", "open", "high", "low", "close", "volume")
        for symbol, end, *values in pl.read_parquet(self.file).select(columns).iter_rows():
            found[int(symbol[1:])].append((SLOT_OF[end], *values))
        return [sorted(rows) for rows in found]

    def version(self) -> tuple[int, int]:
        """Another one after every write, because a write replaces the file."""
        status = self.file.stat()
        return status.st_ino, status.st_mtime_ns


@pytest.fixture(scope="module")
def home(tmp_path_factory: pytest.TempPathFactory) -> Settings:
    root: Path = tmp_path_factory.mktemp("append")
    return load_settings({"VT_HOME": str(root)}).ensure()


JANUARY = History({JAN: 1}, [], [])


@settings(max_examples=math.ceil(CASES / SYMBOLS), deadline=None, database=None, phases=PHASES)
@given(HISTORIES, BASES, NOWS, NOWS)
# two closed bars, sent twice: two rows
@example([History({JAN: 1}, [(JAN_1, 1), (MARCH, 1)], [])], 0, ENDS[-1], ENDS[-1])
# a bar that ends one second after now
@example([History({JAN: 1}, [(MARCH, 1)], [])], 0, ENDS[MARCH] - SECOND, ENDS[MARCH])
# A starts in January, B in June, and a March bar of B comes
@example([JANUARY, History({JUNE: 1}, [(MARCH, 1)], [(JUNE, 2)])], 0, ENDS[-1], ENDS[-1])
# a new symbol starts at the first bar of the dataset, and from then on has a first bar of its own
@example([History({JAN_1: 1}, [], []), History({}, [(MARCH, 1)], [(JAN_1, 1)])], 0, *ENDS[-2:])
@example([History({JAN_1: 1}, [], []), History({}, [(JAN, 1), (JAN_1, 1)], [])], 0, *ENDS[-2:])
# a dataset without a bar has no first bar
@example([History({}, [(MARCH, 1)], [(JAN, 1), (JUNE, 1)])], 0, ENDS[-1], ENDS[-1])
def test_data_r1_a_batch_is_written_once_closed_and_never_before_the_first_bar(
    home: Settings, histories: list[History], base: int, now: datetime, later: datetime
) -> None:
    """A batch, the same batch again, another one, and the first one backwards."""
    held = [{at: price for at, price in h.stored.items() if at >= base} for h in histories]
    dataset = Dataset(home, held)
    first, second = [h.first for h in histories], [h.second for h in histories]
    backwards = [batch[::-1] for batch in first]
    calls = (("sent", first, now), ("again", first, now), ("next", second, later))
    for name, batches, moment in (*calls, ("backwards", backwards, later)):
        before, version = held, dataset.version()
        dataset_first = min((slot for bars in before for slot in bars), default=0)
        written = dataset.append(batches, moment)
        held = [
            expected(bars, batch, dataset_first, moment)
            for bars, batch in zip(before, batches, strict=True)
        ]
        for bars, batch, after, got in zip(before, batches, held, dataset.bars(), strict=True):
            wanted = [row(slot, price) for slot, price in after.items()]
            assert got == wanted, (
                f"DATA-R1: {name}: stored {bars}, updates {batch}, first bar of the dataset "
                f"{dataset_first}, now {moment}, expected {wanted}, got {got}"
            )
        changed = held != before
        assert (written > 0, dataset.version() != version) == (changed, changed), (
            f"DATA-R1: {name}: {batches} on {before}, now {moment}, expected "
            f"{'a write' if changed else 'no write'}, got {written} rows written"
        )
        assert name != "again" or not changed, "DATA-R1: the test itself expects a second write"
