"""The rules of a start and an end, DATA-R2 to DATA-R5 (Spec 43 section 3.3), on the real readers
of a dataset; a failure starts with the rule.

A case is one symbol of a small dataset, a start, an end and the time zone of the computer. What a
bound means is worked out here in whole nanoseconds from the parts it is written from, never by
reading its text. Every case goes through ``load_panel``, ``read_frame`` and the cut of
``data query``, which must keep the same bars. A test sets ``TZ``; vth never does.
"""

from __future__ import annotations

import itertools
import os
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, timedelta
from types import SimpleNamespace
from typing import Any, NamedTuple

import polars as pl
import pytest

from logic.every import Drawn, drawn, every
from vector_trading import _core
from vector_trading.errors import DataError
from vector_trading.services import backtest, data_read, dataset_query
from vector_trading.services.profiles import get_profile
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.store import Store

pytestmark = pytest.mark.skipif(
    not hasattr(time, "tzset"), reason="this system has no time.tzset to change the zone with"
)

SECOND = 1_000_000_000
DAY = 86_400 * SECOND
#: Each zone with its seconds west of UTC in winter, which show that the system knows it.
ZONES = {"UTC": 0, "Asia/Ho_Chi_Minh": -25_200, "America/New_York": 18_000}
#: A leap day, the last day of a month and the night when New York changes its clocks.
FIRST_DAY, DAYS = date(2024, 2, 26), 16
FIRST = (FIRST_DAY - date(1970, 1, 1)).days * DAY
#: Offsets as they are written, in seconds.
OFFSETS = {"Z": 0, "+00:00": 0, "+07:00": 25_200, "-05:00": -18_000, "+05:30": 19_800}
#: Seconds of a day where bars are, and beside them.
CLOCKS = (0, 1, 25_200, 27_899, 27_900, 27_901, 61_200, 64_800, 68_400, 86_399)


def _stamps() -> dict[str, list[int]]:
    """The bar times by symbol: daily at 00:00 and at 07:45 UTC, hourly, and a second around each
    midnight."""
    days = [FIRST + i * DAY for i in range(DAYS + 1)]
    return {
        "DAILY": days,
        "CLOSE": [day + 27_900 * SECOND for day in days[:-1]],
        "HOURLY": [day + hour * 3_600 * SECOND for day in days[:-1] for hour in range(1, 25)],
        "EDGE": [day + beside * SECOND for day in days for beside in (-1, 0, 1)],
    }


STAMPS = _stamps()


class Bound(NamedTuple):
    day: int  # from FIRST_DAY
    clock: int | None = None  # seconds of the day; None: only a date
    offset: str = ""  # a key of OFFSETS; "": none is written
    between: str = "T"

    @property
    def text(self) -> str:
        day = (FIRST_DAY + timedelta(days=self.day)).isoformat()
        if self.clock is None:
            return day
        hours, rest = divmod(self.clock, 3_600)
        return f"{day}{self.between}{hours:02}:{rest // 60:02}:{rest % 60:02}{self.offset}"

    def ns(self, last: bool) -> int:
        """What the rules say it means."""
        if self.clock is None:
            return FIRST + (self.day + last) * DAY
        return FIRST + self.day * DAY + (self.clock - OFFSETS.get(self.offset, 0)) * SECOND


class Case(NamedTuple):
    symbol: str
    zone: str
    start: Bound | None
    end: Bound | None


def _time(draw: Drawn, offsets: tuple[str, ...]) -> Bound:
    day = draw.randint(-1, DAYS + 1)
    return Bound(day, draw.choice(CLOCKS), draw.choice(offsets), draw.choice("T "))


def _date(draw: Drawn) -> Bound:
    return Bound(draw.randint(-1, DAYS + 1))


def without_offset(draw: Drawn) -> Case:
    """A start, an end or both, each a date or a time without an offset."""
    sides = draw.choice(((True, True), (True, False), (False, True)))
    bounds = [_time(draw, ("",)) if draw.randint(0, 1) else _date(draw) for _ in sides]
    start, end = (bound if there else None for bound, there in zip(bounds, sides, strict=True))
    return Case(draw.choice(tuple(STAMPS)), draw.choice(tuple(ZONES)), start, end)


def end_date(draw: Drawn) -> Case:
    start = _date(draw) if draw.randint(0, 1) else None
    return Case(draw.choice(tuple(STAMPS)), draw.choice(tuple(ZONES)), start, _date(draw))


def with_offset(draw: Drawn) -> Case:
    start = _time(draw, tuple(OFFSETS)) if draw.randint(0, 1) else None
    end = _time(draw, tuple(OFFSETS))
    return Case(draw.choice(tuple(STAMPS)), draw.choice(tuple(ZONES)), start, end)


@contextmanager
def computer_in(zone: str) -> Iterator[None]:
    before = os.environ.get("TZ")
    os.environ["TZ"] = zone
    time.tzset()
    try:
        assert time.timezone == ZONES[zone], f"this system does not know the zone {zone}"
        yield
    finally:
        os.environ.pop("TZ") if before is None else os.environ.update(TZ=before)
        time.tzset()


@pytest.fixture(scope="module")
def home(tmp_path_factory: pytest.TempPathFactory) -> Settings:
    settings = load_settings({"VT_HOME": str(tmp_path_factory.mktemp("period"))}).ensure()
    rows = [(ns, symbol) for symbol, times in STAMPS.items() for ns in times]
    pl.DataFrame(rows, schema={"datetime": pl.Int64, "symbol": pl.String}, orient="row").select(
        pl.col("datetime").cast(pl.Datetime("ns")).dt.replace_time_zone("UTC"),
        "symbol",
        *(pl.lit(1.0).alias(name) for name in data_read.REQUIRED[2:]),
    ).write_parquet(settings.data_dir / "bars.parquet")
    return settings


HOME: list[Settings] = []


@pytest.fixture(autouse=True)
def _the_home(home: Settings) -> Iterator[None]:
    """``every`` gives a test its case and nothing else."""
    HOME.append(home)
    yield
    HOME.clear()


def kept(case: Case) -> dict[str, list[int]]:
    """The bars each reader keeps on a computer in the zone of the case."""
    settings = HOME[0]
    start, end = (bound and bound.text for bound in (case.start, case.end))
    cut = ([case.symbol], start, end)
    with computer_in(case.zone):
        return {
            "load_panel": _times(lambda: _core._datetime_ns(_panel(settings, cut))),
            "read_frame": _times(lambda: _ns(data_read.read_frame(settings, "bars", *cut))),
            "data query": _ns(
                dataset_query._cut(dataset_query._scan(settings, "bars"), *cut).collect()
            ),
        }


def _panel(settings: Settings, cut: Any) -> Any:
    return data_read.load_panel(settings, "bars", *cut)


def _ns(frame: pl.DataFrame) -> list[int]:
    return frame["datetime"].dt.epoch("ns").to_list()


def _times(read: Any) -> list[int]:
    try:
        return sorted(read())
    except DataError:  # no row is left
        return []


def holds(rule: str, case: Case) -> None:
    low = case.start.ns(last=False) if case.start else -(2**63)
    high = case.end.ns(last=True) if case.end else 2**63 - 1
    wanted = [ns for ns in STAMPS[case.symbol] if low <= ns <= high]
    for reader, got in kept(case).items():
        assert got == wanted, (
            f"{rule}: {reader} of {case.symbol} from {case.start and case.start.text} to "
            f"{case.end and case.end.text} on a computer in {case.zone}: expected {len(wanted)} "
            f"bars, got {len(got)}, different at {sorted(set(got) ^ set(wanted))[:3]}"
        )


LAST = Bound(DAYS - 1)


@every(
    drawn(without_offset, 16),
    *(Case("DAILY", zone, None, LAST) for zone in ZONES),
    *(Case("DAILY", zone, Bound(1), None) for zone in ZONES),
    *(Case("EDGE", zone, Bound(1, 0), Bound(3, 0)) for zone in ZONES),
)
def test_data_r2_the_zone_of_the_computer_changes_no_bar(case: Case) -> None:
    holds("DATA-R2", case)


@every(
    drawn(end_date, 16),
    *(Case(symbol, "UTC", None, Bound(3)) for symbol in STAMPS),
    Case("CLOSE", "UTC", None, LAST),
)
def test_data_r3_an_end_date_is_its_whole_utc_day(case: Case) -> None:
    holds("DATA-R3", case)


@every(
    drawn(with_offset, 16),
    Case("DAILY", "UTC", None, Bound(3, 0, "+07:00")),
    Case("DAILY", "Asia/Ho_Chi_Minh", None, Bound(3, 0, "Z")),
    Case("EDGE", "America/New_York", Bound(3, 0, "+07:00"), Bound(3, 0, "-05:00")),
)
def test_data_r4_an_offset_keeps_its_instant(case: Case) -> None:
    holds("DATA-R4", case)


# ---- the run that is given back ----------------------------------------------------------------

#: The ends of the stored runs: what an earlier version put into the key, the text as it was typed.
STORED = tuple(
    Bound(day, clock, offset, between)
    for day, clock in itertools.product(range(4), (None, 0, 25_200, 61_200))
    for offset, between in (
        [("", "T")] if clock is None else itertools.product(("", *OFFSETS), "T ")
    )
)


SPEC = SimpleNamespace(name="alpha", source_hash="source")
RUNS: list[Store] = []


def _key(end: str, old: bool = False) -> tuple[str, str]:
    """The key of a backtest with this end; ``old`` is the one an earlier version made."""
    inputs = backtest.run_inputs(
        "backtest", SPEC, {"range": {"to": end}}, "bars", "vt1:0", "binance_spot",
        get_profile(HOME[0], "binance_spot"), _core.BacktestConfig(), _core.RiskConfig(),
    )  # fmt: skip
    if old:
        inputs["to"] = end
    return backtest.config_key({**inputs, "params": {}, "split": None})


@pytest.fixture(scope="module")
def stored(home: Settings) -> Iterator[Store]:
    """One succeeded backtest for each text of STORED, named by its place there."""
    HOME.append(home)
    store = Store(home.db_path)
    for number, end in enumerate(STORED):
        key, inputs = _key(end.text, old=True)
        store.create_run(
            f"{number:016}", "backtest", {"range": {"to": end.text}}, config_hash=key,
            config_json=inputs,
        )  # fmt: skip
        body = b'{"equity_curve": []}'
        result = (backtest.params_hash({}), "main", "result", "json", body)
        store.finish_run(f"{number:016}", "succeeded", 1, diagnostics={}, artifacts=[result])
    HOME.clear()
    yield store
    store.close()


@pytest.fixture
def runs(stored: Store) -> Iterator[None]:
    RUNS.append(stored)
    yield
    RUNS.clear()


def _rows() -> list[Any]:
    conn = sqlite3.connect(HOME[0].db_path)
    try:
        return conn.execute("SELECT * FROM runs ORDER BY id").fetchall()
    finally:
        conn.close()


def _new_end(draw: Drawn) -> Bound:
    day = draw.randint(-1, 5)
    if not draw.randint(0, 3):
        return Bound(day)
    clock = draw.choice((0, 25_200, 61_200, 86_399))
    return Bound(day, clock, draw.choice(("", *OFFSETS)), draw.choice("T "))


@pytest.mark.usefixtures("runs")
@every(
    drawn(_new_end, 16),
    *(Bound(day) for day in range(4)),
    *(Bound(1, 0, offset) for offset in ("", *OFFSETS)),
)
def test_data_r5_an_end_without_an_offset_is_never_reused(end: Bound) -> None:
    """Of the stored runs only the one whose end was written ``...Z`` has the key of its instant."""
    before = _rows()
    found = backtest._reused(RUNS[0], _key(end.text)[0], {})
    given = STORED[int(found["run_id"])] if found else None
    same = [
        old
        for old in STORED
        if (old.offset, old.between) == ("Z", "T") and old.ns(last=True) == end.ns(last=True)
    ]
    assert [given] == (same or [None]), (
        f"DATA-R5: a request with the end {end.text} is given the stored run with the end "
        f"{given and given.text}, expected {[old.text for old in same] or 'a new run'}"
    )
    assert _rows() == before, f"DATA-R5: a request with the end {end.text} changed a stored run"
