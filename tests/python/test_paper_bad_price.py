"""A bar with a bad price in the store of a paper session (issue 1372, REC-R4).

A session follows a dataset while bars are written into it. One bar of the symbol AAA has a price
that is NaN, infinite, zero or negative. The session has to go on as if that bar were missing: the
other symbol gets the same orders and fills, and an event names the bad price.
"""

import json
import math
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from vector_trading import _core
from vector_trading.services import data, paper
from vector_trading.services.settings import Settings, load_settings

HOUR = timedelta(hours=1)
FIRST = datetime(2024, 1, 2, tzinfo=UTC)
#: The bars before the session, and those it trades.
HISTORY, TRADED = 30, 10
#: The bar whose price of AAA is bad: both symbols are held then.
BAD_BAR = HISTORY + 4
NAMES = ["datetime", "symbol", "open", "high", "low", "close", "volume"]
ALPHA = '''"""Two weights that change with each bar, so that every bar has orders."""
from vector_trading import DataFrame, Series, register_alpha


@register_alpha(name="bad_price_two", lookback=1)
def bad_price_two(df: DataFrame) -> Series:
    return 0.1 + 0.05 * (df["close"] % 7)
'''
BAD = {
    "nan": math.nan,
    "inf": math.inf,
    "-inf": -math.inf,
    "0.0": 0.0,
    "-5.0": -5.0,
}

Row = tuple[datetime, str, float, float, float, float, float]


def bar(number: int, symbol: str) -> Row:
    base = 100.0 if symbol == "AAA" else 40.0
    price = round(base + 3.0 * math.sin(number) + 0.1 * number, 2)
    return (FIRST + HOUR * number, symbol, price, price + 1, price - 1, price, 1e9)


def stamp(number: int) -> str:
    return (FIRST + HOUR * number).strftime("%Y-%m-%dT%H:%M:%SZ")


def rows_of(number: int, change: Callable[[Row], Row | None] | None = None) -> list[Row]:
    rows = [bar(number, symbol) for symbol in ("AAA", "BBB")]
    if change is None:
        return rows
    return [row for row in map(change, rows) if row is not None]


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.setenv("VT_HOME", str(tmp_path))
    for name in ("VT_DATA_DIR", "VT_ALPHAS_DIR", "VT_PROFILES_DIR", "VT_CONNECTORS"):
        monkeypatch.delenv(name, raising=False)
    found = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    (tmp_path / "alphas").mkdir(exist_ok=True)
    (tmp_path / "alphas" / "bad_price_two.py").write_text(ALPHA)
    return found


class Session:
    """A paper session on a followed dataset; each bar is written while the session waits."""

    def __init__(
        self, settings: Settings, name: str, change: Callable[[Row], Row | None] | None = None
    ) -> None:
        self.settings, self.name = settings, name
        self.db = settings.data_dir / f"{name}.sqlite3"
        self.change = change
        self.rows = [row for number in range(HISTORY) for row in rows_of(number)]
        self.next, self.polls = HISTORY, 0
        self.cancel = _core.CancelToken()
        self.told: list[tuple[str, dict[str, Any]]] = []
        self.write()

    def write(self) -> None:
        frame = pl.DataFrame(self.rows, schema=NAMES, orient="row").with_columns(
            pl.col("datetime").cast(pl.Datetime("ns", "UTC"))
        )
        data.write_parquet_atomic(frame, self.settings.data_dir / f"{self.name}.parquet")

    def sleep(self, seconds: float) -> None:
        """A bar is taken when two reads agree, so a new one comes after every third."""
        self.polls += 1
        if self.polls % 3:
            return
        if self.next == HISTORY + TRADED:
            self.cancel.cancel()
            return
        change = self.change if self.next == BAD_BAR else None
        self.rows += rows_of(self.next, change)
        self.next += 1
        self.write()

    def run(self) -> None:
        # A poll shorter than one look at the control is slept in one step: one sleep for each read.
        feed = paper.DatasetFeed(self.settings, self.name, follow=True, poll=0.01, sleep=self.sleep)
        options = paper.PaperOptions(
            alpha="bad_price_two",
            dataset=self.name,
            follow=True,
            max_order_value=100_000.0,
            db=self.db,
        )
        with pytest.raises(paper.CancelledError):
            paper.run_paper(
                self.settings,
                options,
                feed,
                self.cancel,
                lambda kind, payload: self.told.append((kind, payload)),
            )

    def table(self, sql: str) -> list[tuple[Any, ...]]:
        with sqlite3.connect(self.db) as conn:
            return conn.execute(sql).fetchall()

    def ledger(self) -> dict[str, list[tuple[Any, ...]]]:
        """Everything the session decided and did."""
        return {
            "bars": self.table("SELECT * FROM bars ORDER BY datetime, symbol"),
            "decisions": self.table("SELECT * FROM decisions ORDER BY datetime, symbol"),
            "fills": self.table("SELECT * FROM fills ORDER BY rowid"),
            "equity": self.table("SELECT * FROM equity ORDER BY datetime"),
            "account": self.table("SELECT json FROM account"),
        }

    def events(self, code: str) -> list[dict[str, Any]]:
        found = self.table(f"SELECT details FROM events WHERE code = '{code}' ORDER BY id")  # noqa: S608
        return [json.loads(row[0]) for row in found]


def without(*symbols: str) -> Callable[[Row], Row | None]:
    return lambda row: None if row[1] in symbols else row


def bad_close(value: float, *symbols: str) -> Callable[[Row], Row | None]:
    return lambda row: (*row[:5], value, row[6]) if row[1] in symbols else row


@pytest.mark.parametrize("name", BAD)
def test_a_bad_close_of_one_symbol_is_a_missing_bar_and_an_event_names_it(
    settings: Settings, name: str
) -> None:
    bad = Session(settings, "bad", bad_close(BAD[name], "AAA"))
    missing = Session(settings, "missing", without("AAA"))
    bad.run()
    missing.run()

    assert bad.events("ALPHA_ERROR") == [] and bad.events("PAUSED") == []
    assert bad.ledger() == missing.ledger()
    # The comparison is of something: BBB is traded on the bar after the bad one, AAA is not.
    after = bad.table(f"SELECT symbol FROM fills WHERE datetime = '{stamp(BAD_BAR + 1)}'")  # noqa: S608
    assert after == [("BBB",)]
    assert len(bad.table("SELECT * FROM equity")) == TRADED

    prices = {"AAA": {"close": name}}
    assert bad.events("BAD_PRICE") == [{"datetime": stamp(BAD_BAR), "prices": prices}]
    assert missing.events("BAD_PRICE") == []
    notices = [payload["message"] for kind, payload in bad.told if kind == "notice"]
    assert len(notices) == 1 and "AAA" in notices[0] and name in notices[0]
    shown = paper.status(bad.db)
    assert [e["details"]["prices"] for e in shown["events"] if e["code"] == "BAD_PRICE"] == [prices]
    json.dumps(shown, allow_nan=False)  # what `paper status --json` writes stays JSON


@pytest.mark.parametrize("column", ["open", "high", "low"])
def test_a_bad_open_high_or_low_is_a_bad_price_too(settings: Settings, column: str) -> None:
    """An order fills at the open, and a stop reads the high and the low."""
    index = NAMES.index(column)
    bad = Session(
        settings,
        "bad",
        lambda row: (*row[:index], 0.0, *row[index + 1 :]) if row[1] == "AAA" else row,
    )
    missing = Session(settings, "missing", without("AAA"))
    bad.run()
    missing.run()
    assert bad.ledger() == missing.ledger()
    [event] = bad.events("BAD_PRICE")
    assert event["prices"] == {"AAA": {column: "0.0"}}


def test_a_bar_without_any_good_price_is_no_bar(settings: Settings) -> None:
    bad = Session(settings, "bad", bad_close(math.nan, "AAA", "BBB"))
    missing = Session(settings, "missing", without("AAA", "BBB"))
    bad.run()
    missing.run()
    assert bad.ledger() == missing.ledger()
    [event] = bad.events("BAD_PRICE")
    assert sorted(event["prices"]) == ["AAA", "BBB"]


def test_a_restart_after_a_bad_bar_makes_the_same_account(settings: Settings) -> None:
    """Also for a state file that holds the bad bar: SQLite keeps a NaN as NULL."""
    session = Session(settings, "feed", bad_close(math.nan, "AAA"))
    session.run()
    before = session.ledger()
    with sqlite3.connect(session.db) as conn:
        conn.execute(
            "INSERT INTO bars VALUES (?, 'AAA', 100.0, 101.0, 99.0, NULL, 1.0)", (stamp(BAD_BAR),)
        )
    # The start refuses a dataset with a bad price, so a person has taken the bar out.
    session.rows = [row for row in session.rows if row[5] == row[5]]
    session.write()
    session.cancel, session.told = _core.CancelToken(), []
    session.run()
    after = session.ledger()
    assert {k: v for k, v in after.items() if k != "bars"} == {
        k: v for k, v in before.items() if k != "bars"
    }
    assert len(session.events("RESTART")) == 1 and session.events("HISTORY_RECONCILED") == []


def test_good_prices_make_no_event(settings: Settings) -> None:
    good = Session(settings, "good")
    good.run()
    assert good.events("BAD_PRICE") == []
    assert [payload for kind, payload in good.told if kind == "notice"] == []
    assert len(good.table("SELECT * FROM fills")) > TRADED
