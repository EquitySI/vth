"""A bar with a bad price in the dataset of a live session (issue 1372, REC-R4).

The dataset has BTCUSDT and ETHUSDT. A price of a new bar is NaN, infinite, zero or negative, as
only a program other than vth writes it. The session goes on as if that bar were missing, the other
symbol gets its order, and the status names the price. The venue is the mock of ``test_live_session``
on a demo account: the orders are counted at the transport.
"""

import asyncio
import math
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from tests.cli.test_live_session import (  # noqa: F401 - ``_clean`` is a fixture for every test
    HOUR,
    T0,
    World,
    _clean,
)
from vector_trading import _core
from vector_trading.services import data, live, paper
from vector_trading.services.settings import Settings

BAD = {"nan": math.nan, "inf": math.inf, "-inf": -math.inf, "0.0": 0.0, "-5.0": -5.0}
SYMBOLS = ("BTCUSDT", "ETHUSDT")
NAMES = ["datetime", "symbol", "open", "high", "low", "close", "volume"]
#: The first two bars that close while the session runs.
FIRST, SECOND = T0, T0 + HOUR

Row = tuple[Any, ...]
Change = Callable[[list[Row]], list[Row]]


class Two(World):
    """The world with two symbols; ``change`` is what another program does to the file."""

    change: Change = staticmethod(lambda rows: rows)

    def _write_bars(self) -> None:
        price = {bar: 6e4 + 10 * number for number, bar in enumerate(self.bars)}
        rows = [(bar, name, *[price[bar]] * 4, 10.0) for bar in self.bars for name in SYMBOLS]
        write(self.settings, self.change(rows))

    def sent(self) -> list[tuple[str, str]]:
        """The symbol and quantity of every order that reached the venue."""
        return [
            (item.body["symbol"], str(item.body["qty"]))
            for item in self.mock.requests
            if (item.method, item.path) == ("POST", "/order")
        ]


def write(settings: Settings, rows: list[Row]) -> None:
    frame = pl.DataFrame(rows, schema=NAMES, orient="row")
    frame = frame.with_columns(pl.col("datetime").cast(pl.Datetime("ns", "UTC")))
    data.write_parquet_atomic(frame, settings.data_dir / "feed.parquet")


def without(bar: datetime, *symbols: str) -> Change:
    return lambda rows: [row for row in rows if not (row[0] == bar and row[1] in symbols)]


def bad(bar: datetime, value: float, *symbols: str, column: str = "close") -> Change:
    place = NAMES.index(column)
    return lambda rows: [
        (*row[:place], value, *row[place + 1 :]) if row[0] == bar and row[1] in symbols else row
        for row in rows
    ]


@pytest.fixture
def make(tmp_path: Path) -> Iterator[Callable[[str], Two]]:
    made: list[Two] = []

    def build(name: str) -> Two:
        world = Two(tmp_path / name)
        world._write_bars()
        made.append(world)
        return world

    yield build
    for world in made:
        world.gone = True
        if world.thread is not None:
            world.thread.join(30)


def two_bars(world: Two, change: Change) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """A session over two bars with ``change`` in the file: both bars and the end."""
    world.start()
    world.change = change
    world.settle(world.bar())
    assert world.outcome is None, world.outcome
    first = world.status()["bar"]
    world.settle(world.bar())
    second = world.status()["bar"]
    world.stop()
    return first, second, world.end()


def test_the_other_symbol_is_traded_as_with_the_bar_missing(make: Callable[[str], Two]) -> None:
    missing = make("missing")
    first, second, ended = two_bars(missing, without(FIRST, "BTCUSDT"))
    assert (first["state"], first["reason"], second["reason"]) == ("done", None, None)
    assert ended["counts"]["decided"] == 2
    # The comparison is of something: the bar without BTCUSDT sends ETHUSDT alone.
    assert [name for name, _ in missing.sent()] == ["ETHUSDT", *SYMBOLS]
    for name, value in BAD.items():
        world = make(name)
        first, second, ended = two_bars(world, bad(FIRST, value, "BTCUSDT"))
        assert world.sent() == missing.sent() and world.sends() == missing.sends(), name
        assert first["state"] == second["state"] == "done"
        assert f"'BTCUSDT' has the close {name} at the decision bar" in first["reason"]
        assert "1 earlier bar(s) of 'BTCUSDT'" in second["reason"]
        assert ended["counts"]["decided"] == 2 and ended["stop"]["code"] == "LIVE_SESSION_STOPPED"
        told = [body["bar"]["reason"] for _, body in world.events if body.get("bar")]
        assert first["reason"] in told


def test_a_bar_without_any_good_price_is_skipped_and_nothing_is_sent(
    make: Callable[[str], Two],
) -> None:
    world = make("none")
    first, second, ended = two_bars(world, bad(FIRST, 0.0, *SYMBOLS))
    assert first["state"] == "skipped"
    assert first["reason"] == (
        "no symbol has a good price at it: BTCUSDT close 0.0; ETHUSDT close 0.0"
    )
    assert second["state"] == "done"
    assert world.epochs() == [int(SECOND.timestamp())] * len(SYMBOLS)
    assert (ended["counts"]["skipped"], ended["counts"]["decided"]) == (1, 1)


def test_a_good_bar_is_not_decided_once_a_newer_one_is_there_with_bad_prices(
    make: Callable[[str], Two],
) -> None:
    """The newest bar has no good price: the one before it is not taken as if it were new."""
    world = make("newer")
    world.start()
    world.change = bad(SECOND, math.nan, *SYMBOLS)
    last = world.bar(2)
    world.settle(last)
    assert world.status()["bar"]["state"] == "skipped"
    assert world.status()["counts"]["skipped"] == 2 and world.sent() == []


def test_a_session_starts_with_a_bad_price_in_its_history(make: Callable[[str], Two]) -> None:
    world = make("history")
    world.change = bad(T0 - 2 * HOUR, math.inf, "ETHUSDT", column="high")
    world._write_bars()
    world.start()
    world.settle(world.bar())
    assert world.status()["bar"]["state"] == "done"
    assert sorted(name for name, _ in world.sent()) == list(SYMBOLS)


def test_a_long_list_of_bad_prices_is_cut() -> None:
    from vector_trading.services import live_session

    assert live_session._some("bad price", list("abcde")) == "bad price: a; b; c; and 2 more"
    assert live_session._some("bad price", list("abc")) == "bad price: a; b; c"


def doubled(rows: list[Row]) -> list[Row]:
    return [*rows, rows[-1]]


def low_above_close(rows: list[Row]) -> list[Row]:
    return bad(FIRST, 9e4, "BTCUSDT", column="low")(rows)


@pytest.mark.parametrize("with_bad_price", [False, True])
@pytest.mark.parametrize("fault", [doubled, low_above_close])
def test_another_fault_of_the_dataset_ends_the_session(
    make: Callable[[str], Two], fault: Change, with_bad_price: bool
) -> None:
    world = make("fault")
    world.start()
    price = bad(FIRST, math.nan, "ETHUSDT") if with_bad_price else (lambda rows: rows)
    world.change = lambda rows: fault(price(rows))
    world.bar()
    ended = world.end()
    assert ended["state"] == "stopped" and ended["stop"]["code"] == "LIVE_SESSION_ERROR"
    assert world.sent() == []


@pytest.mark.parametrize("fault", ["column", "file"])
def test_a_dataset_that_cannot_be_read_ends_the_session(
    make: Callable[[str], Two], monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    world = make("unreadable")
    world.start()

    def broken(rows: list[Row]) -> None:
        path = world.settings.data_dir / "feed.parquet"
        if fault == "file":
            path.write_bytes(b"not a table")
        else:
            data.write_parquet_atomic(pl.read_parquet(path).drop("close"), path)

    monkeypatch.setattr(world, "_write_bars", lambda: broken([]))
    world.bar()
    ended = world.end()
    assert ended["stop"]["code"] == "LIVE_SESSION_ERROR" and world.sent() == []


# -- one rule for the three that decide -------------------------------------------------------------

Seen = list[tuple[datetime, list[Row]]]


def paper_session(world: Two, change: Change) -> None:
    """A paper session that follows the dataset over the two new bars."""
    cancel, polls = _core.CancelToken(), 0

    def sleep(seconds: float) -> None:
        """A bar is taken when two reads agree, so a new one comes after every third."""
        nonlocal polls
        polls += 1
        if polls % 3 == 0:
            if world.bars[-1] == SECOND:
                return cancel.cancel()
            world.bar()

    options = paper.PaperOptions(
        alpha="steady",
        dataset="feed",
        follow=True,
        max_order_value=100_000.0,
        db=world.settings.data_dir / "own.sqlite3",
    )
    # A poll shorter than one look at the control is slept in one step: one sleep for each read.
    feed = paper.DatasetFeed(world.settings, "feed", follow=True, poll=0.01, sleep=sleep)
    world.change = change
    with pytest.raises(paper.CancelledError):
        paper.run_paper(world.settings, options, feed, cancel)


def live_run(world: Two, change: Change) -> None:
    """``live run`` once after each new bar."""

    async def once(bar: datetime) -> None:
        async with world.service(lambda: False) as service:
            await live.run_live(
                world.settings,
                service=service,
                target=world.key,
                alpha="steady",
                dataset="feed",
                max_order_value=1000.0,
                bar=bar,
                clock=world.clock,
            )

    world.change = change
    for _ in range(2):
        asyncio.run(once(world.bar()))


def live_session(world: Two, change: Change) -> None:
    two_bars(world, change)


@pytest.mark.parametrize("name", BAD)
def test_paper_live_run_and_live_session_give_the_alpha_the_data_without_that_bar(
    make: Callable[[str], Two], monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """What the alpha is called with at both bars is the same in the three, and is the dataset with
    the bar of BTCUSDT missing."""
    real, seen = paper.evaluate, []

    def evaluate(spec: Any, panel: Any, params: Any = None) -> Any:
        columns = [panel[column].to_list() for column in NAMES]
        seen.append((panel.end, sorted(zip(*columns, strict=True))))
        return real(spec, panel, params)

    monkeypatch.setattr(paper, "evaluate", evaluate)

    def data_of(run: Callable[[Two, Change], None], case: str, change: Change) -> Seen:
        seen.clear()
        run(make(f"{run.__name__}-{case}"), change)
        return [one for one in seen if one[0] in (FIRST, SECOND)]

    expected = data_of(live_run, "missing", without(FIRST, "BTCUSDT"))
    assert [when for when, _ in expected] == [FIRST, SECOND]
    first, second = (rows for _, rows in expected)
    assert [row[1] for row in first if row[0] == FIRST] == ["ETHUSDT"]
    assert [row[1] for row in second if row[0] == FIRST] == ["ETHUSDT"]
    assert len(first) == 2 * 3 + 1 and len(second) == 2 * 3 + 3
    for run in (paper_session, live_run, live_session):
        assert data_of(run, "missing2", without(FIRST, "BTCUSDT")) == expected, run.__name__
        assert data_of(run, "bad", bad(FIRST, BAD[name], "BTCUSDT")) == expected, run.__name__


def test_the_age_rule_counts_a_bar_with_a_bad_price_like_any_other(
    make: Callable[[str], Two],
) -> None:
    world = make("old")
    world.start()
    world.change = bad(FIRST, math.nan, "BTCUSDT")
    world.bars.append(FIRST)
    world.now = FIRST + 2 * HOUR + timedelta(minutes=2)
    world._write_bars()
    world.settle(FIRST)
    assert world.status()["bar"]["reason"] == "it is older than two bars"
    assert world.sent() == []
