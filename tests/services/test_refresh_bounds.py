"""A refresh or a feed never adds bars before the first one (Spec 27 section 4.1), and a bar of
the offline ``synthetic`` source does not depend on the window it was asked in."""

from __future__ import annotations

import itertools
import json
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from typer.testing import CliRunner

from vector_trading import _core
from vector_trading.cli.main import app
from vector_trading.extensions.contracts import StreamBar, append_bars
from vector_trading.services import downloads, symbol_lists
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.sources.base import Bar, Chunk, DownloadRequest
from vector_trading.services.sources.binance import BinanceSource
from vector_trading.services.sources.synthetic import SyntheticSource

HOUR, MINUTE, DAY = timedelta(hours=1), timedelta(minutes=1), timedelta(days=1)
PRICES = ("open", "high", "low", "close", "volume")
ANCHOR = datetime(2021, 1, 1, tzinfo=UTC)  # the first day of the example data


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return load_settings({"VT_HOME": str(tmp_path)}).ensure()


@pytest.fixture
def start() -> datetime:
    """Three hours before the running one: a refresh has bars to add."""
    return datetime.now(UTC).replace(minute=0, second=0, microsecond=0) - 3 * HOUR


def download(settings: Settings, start: datetime, end: datetime, **over: Any) -> dict[str, Any]:
    body = {
        "source": "synthetic", "market": "random-walk", "symbols": ["AAA"], "interval": "1m",
        "start": start.isoformat(), "end": end.isoformat(), "dataset_id": "t", **over,
    }  # fmt: skip
    return downloads.run_download(settings, body)


def refresh(settings: Settings) -> dict[str, Any]:
    return downloads.run_download(settings, downloads.refresh_body(settings, "t"))


def poll(settings: Settings) -> dict[str, Any]:
    return downloads.run_live(
        settings, "t", _core.CancelToken(), lambda kind, payload: None, max_polls=1
    )


def rows(settings: Settings, dataset_id: str = "t") -> pl.DataFrame:
    file = settings.data_dir / f"{dataset_id}.parquet"
    return pl.read_parquet(file).sort("symbol", "datetime")


def firsts(settings: Settings, dataset_id: str = "t") -> dict[str, datetime]:
    return dict(
        rows(settings, dataset_id).group_by("symbol").agg(pl.col("datetime").min()).iter_rows()
    )


# ---- the first bar stays ---------------------------------------------------------------------


@pytest.mark.parametrize("update", [refresh, poll], ids=["refresh", "live"])
def test_a_short_dataset_only_grows_forward(
    settings: Settings, start: datetime, update: Any
) -> None:
    download(settings, start, start + HOUR)
    old = rows(settings)
    assert old.height == 60
    update(settings)
    new = rows(settings)
    assert new.height > old.height
    assert new.head(old.height).equals(old), "the stored bars changed"
    update(settings)
    assert firsts(settings) == {"AAA": start + MINUTE}


def test_a_feed_counts_and_sends_only_the_bars_after_the_last_one(
    settings: Settings, start: datetime
) -> None:
    download(settings, start, start + HOUR)
    events: list[dict[str, Any]] = []
    out = downloads.run_live(
        settings,
        "t",
        _core.CancelToken(),
        lambda kind, payload: events.append(payload) if kind == "bar" else None,
        max_polls=1,
    )
    assert out["new_bars"] == rows(settings).height - 60
    assert min(bar["datetime"] for bar in events[0]["bars"]) > f"{start + HOUR:%Y-%m-%dT%H:%M:%SZ}"


def test_each_symbol_keeps_its_own_first_bar(settings: Settings, start: datetime) -> None:
    download(settings, start, start + HOUR)
    download(settings, start + 2 * HOUR, start + 3 * HOUR, symbols=["BBB"], mode="merge")
    before = firsts(settings)
    assert before == {"AAA": start + MINUTE, "BBB": start + 2 * HOUR + MINUTE}
    refresh(settings)
    assert firsts(settings) == before


def test_each_leg_keeps_its_own_first_bar(settings: Settings, start: datetime) -> None:
    download(settings, start, start + HOUR)
    late = start + 2 * HOUR
    download(settings, late, late + HOUR, market="factor-sim", symbols=["BBB"], mode="merge")
    body = downloads.refresh_body(settings, "t")
    assert [leg["start"] for leg in body["legs"]] == [start.isoformat(), late.isoformat()]
    before = firsts(settings)
    refresh(settings)
    assert firsts(settings) == before


def test_a_symbol_new_in_the_dataset_starts_at_the_first_bar_of_the_dataset(
    settings: Settings, start: datetime
) -> None:
    download(settings, start + HOUR, start + 2 * HOUR)
    download(settings, start, start + 2 * HOUR, symbols=["AAA", "NEW"], mode="merge", refresh=True)
    first = start + HOUR + MINUTE
    assert firsts(settings) == {"AAA": first, "NEW": first}


def test_a_push_adds_no_bar_before_the_first_one_of_its_symbol(
    settings: Settings, start: datetime
) -> None:
    download(settings, start, start + HOUR)
    late = start + 2 * HOUR
    download(settings, late, late + HOUR, symbols=["BBB"], mode="merge")
    before = firsts(settings)
    assert before == {"AAA": start + MINUTE, "BBB": late + MINUTE}

    def push(symbol: str, *ends: datetime) -> int:
        updates = [StreamBar(symbol, "1m", Bar(end, 7.0, 8.0, 6.0, 7.0, 1.0)) for end in ends]
        return append_bars("t", updates, settings=settings, now=late + 2 * HOUR)

    old = rows(settings)
    # Every one ends after the first bar of the dataset, and before the first one of BBB.
    assert push("BBB", start + MINUTE, start + HOUR, late) == 0
    assert push("AAA", start) == 0
    assert rows(settings).equals(old)
    assert push("AAA", start + HOUR + MINUTE) == 1  # AAA may have that bar
    assert push("BBB", late + MINUTE) == 1  # the first bar itself may be corrected
    assert push("BBB", late + HOUR + MINUTE) == 1
    assert push("NEW", start, start + MINUTE) == 1  # a new symbol: the first bar of the dataset
    assert firsts(settings) == {**before, "NEW": start + MINUTE}


def test_a_refresh_by_the_list_of_a_market_keeps_the_first_bars(
    settings: Settings, start: datetime, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A market's dataset has its own request; its vendor is a stand-in, so nothing is sent."""

    def listing(*symbols: str) -> None:
        rows = [{"symbol": symbol, "source_market": "spot-usdt"} for symbol in symbols]
        monkeypatch.setattr(symbol_lists, "entries", lambda *args: rows)

    def fetch(self: BinanceSource, chunk: Chunk, request: DownloadRequest) -> list[Bar]:
        asked.append(chunk.start)
        begin = max(chunk.start, start + HOUR) if chunk.symbol == "BBB" and new else chunk.start
        count = max(0, (chunk.end - begin) // MINUTE)
        return [Bar(begin + (i + 1) * MINUTE, 1.0, 2.0, 0.5, 1.5, 9.0) for i in range(count)]

    asked: list[datetime] = []
    new = True  # BBB trades from the second hour on; later its vendor serves older bars too
    monkeypatch.setattr(BinanceSource, "fetch", fetch)
    listing("AAA", "BBB")
    body = {"dataset_id": "binance_spot_1m", "by_list": True}
    downloads.run_download(
        settings, {**body, "start": start.isoformat(), "end": (start + 2 * HOUR).isoformat()}
    )
    new = False
    asked.clear()
    listing("AAA", "BBB", "CCC")
    downloads.run_download(settings, downloads.refresh_body(settings, "binance_spot_1m"))
    first = start + MINUTE
    assert firsts(settings, "binance_spot_1m") == {
        "AAA": first, "BBB": first + HOUR, "CCC": first,
    }  # fmt: skip
    assert min(asked) == start, "nothing before the first bar was asked for"


def test_a_merge_a_person_asks_for_may_still_add_earlier_bars(
    settings: Settings, start: datetime
) -> None:
    download(settings, start + HOUR, start + 2 * HOUR)
    download(settings, start, start + 2 * HOUR, mode="merge")
    assert firsts(settings) == {"AAA": start + MINUTE}


def test_a_late_correction_of_a_recent_bar_is_still_merged(settings: Settings) -> None:
    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    download(settings, today - 9 * DAY, today, interval="1d")
    right = rows(settings)
    wrong = right.with_columns(
        pl.when(pl.col("datetime").rank("ordinal", descending=True).is_in([1, 9]))
        .then(pl.col("high"))
        .otherwise(pl.col("close"))
        .alias("close")
    )
    wrong.write_parquet(settings.data_dir / "t.parquet")
    refresh(settings)
    closes = rows(settings).head(9)["close"]
    assert closes[8] == right["close"][8], "the newest bar was corrected"
    assert closes[0] == wrong["close"][0], "a bar before the overlap was not read again"


def test_vth_data_live_reports_every_bar_a_push_corrected(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The vendor pushes five stored bars again with another close, and one as it is stored."""
    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    download(settings, today - 9 * DAY, today, interval="1d")
    right = rows(settings)

    def stream(self: SyntheticSource, *args: Any) -> Iterator[list[StreamBar]]:
        cancel = args[-1]
        pushed = rows(settings).tail(6).select("datetime", *PRICES).rows()
        time.sleep(1.0)  # the feed writes at most once a second
        yield [
            StreamBar("AAA", "1d", Bar(end, o, h, lo, c if n == 0 else h, volume))
            for n, (end, o, h, lo, c, volume) in enumerate(pushed)
        ]
        cancel.cancel()

    monkeypatch.setattr(SyntheticSource, "streams", True)
    monkeypatch.setattr(SyntheticSource, "stream", stream)
    out = CliRunner().invoke(app, ["data", "live", "t", "--ndjson", "--home", str(settings.home)])
    lines = [json.loads(line) for line in out.stdout.splitlines()]
    assert [line["new_bars"] for line in lines if line.get("event") == "bar"] == [5], out.output
    assert rows(settings).height == right.height
    assert rows(settings).tail(5)["close"].to_list() == right.tail(5)["high"].to_list()


# ---- the synthetic source --------------------------------------------------------------------


def bars(market: str, start: datetime, end: datetime, interval: str = "1d") -> list[Bar]:
    symbol = "SIMF1M" if market == "futures-sim" else "ALPHA"
    request = DownloadRequest("synthetic", market, [symbol], interval, start, end)
    source = SyntheticSource()
    return source.fetch(source.plan(request)[0], request)


@pytest.mark.parametrize(
    ("market", "interval"),
    [
        ("random-walk", "1m"), ("random-walk", "240m"), ("random-walk", "1d"),
        ("factor-sim", "1m"), ("factor-sim", "60m"), ("factor-sim", "1d"),
        ("futures-sim", "1d"),
    ],
)  # fmt: skip
@pytest.mark.parametrize("middle", [ANCHOR, datetime(2019, 5, 6, 7, tzinfo=UTC),
                                    datetime(2026, 3, 4, 5, tzinfo=UTC)])  # fmt: skip
def test_two_overlapping_windows_agree(market: str, interval: str, middle: datetime) -> None:
    reach = {"1m": 2 * HOUR, "60m": 40 * HOUR, "240m": 5 * DAY, "1d": 40 * DAY}[interval]
    whole = bars(market, middle - 2 * reach, middle + reach, interval)
    later = bars(market, middle - reach, middle + 2 * reach, interval)
    known = {bar.end: bar for bar in whole}
    common = [bar for bar in later if bar.end in known]
    assert len(common) >= 40 or interval == "240m"
    assert common == [known[bar.end] for bar in common]
    assert [bar.end for bar in whole if bar.end > common[0].end - MINUTE] == [
        bar.end for bar in common
    ]
    for bar in whole:
        assert 0 < bar.low <= min(bar.open, bar.close) <= max(bar.open, bar.close) <= bar.high
    if market != "futures-sim":  # a roll moves its price
        for one, two in itertools.pairwise(whole):
            assert two.open == pytest.approx(one.close, rel=1e-12)


def test_a_start_between_two_bars_gives_the_bars_of_the_clock() -> None:
    odd = ANCHOR + 90 * MINUTE + timedelta(seconds=17, microseconds=5)
    found = bars("random-walk", odd, odd + HOUR, "1m")
    assert found == bars("random-walk", ANCHOR, ANCHOR + 3 * HOUR, "1m")[91:150]


def test_minute_bars_open_and_close_with_their_daily_bar() -> None:
    day = ANCHOR + 700 * DAY
    (daily,) = bars("factor-sim", day, day + DAY)
    minutes = bars("factor-sim", day, day + DAY, "1m")
    assert len(minutes) == 1440 and minutes[-1].end == daily.end
    assert (minutes[0].open, minutes[-1].close) == (daily.open, daily.close)


@pytest.mark.parametrize(
    ("market", "close"),
    [("factor-sim", 1023.868353372732), ("futures-sim", 1885.130395771063)],
)
def test_the_example_data_keeps_its_prices(market: str, close: float) -> None:
    """The example fund (Spec 18 section 8.2) states numbers made from these bars."""
    example = bars(market, ANCHOR, datetime(2024, 12, 31, tzinfo=UTC))
    assert len(example) == 1460 and example[-1].close == pytest.approx(close, rel=1e-12)
