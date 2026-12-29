"""The bars a home has stored from a source that left the core give the same daily bars without its
plugin (Spec 27 section 3.1, FINAL-5513).

A daily bar made from stored minutes ends where the trading day of its market ends. The class of the
source says when that is; without it only the rows of ``MOVED_CLOSES`` know. A missing row is silent:
the daily bar is still made, and it ends at another minute. No plugin and no network.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from typer.testing import CliRunner

from vector_trading.cli.main import app
from vector_trading.services import ohlcv
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.sources import MOVED, SOURCES, known_closes

VIETNAM = ZoneInfo("Asia/Ho_Chi_Minh")
AT_1445, AT_1500 = (14, 45), (15, 0)
DNSE = [
    ("hose", "FPT", AT_1445),
    ("hnx", "SHS", AT_1445),
    ("upcom", "BSR", AT_1500),
    ("futures", "VN30F1M", AT_1445),
    ("index", "VN30", AT_1445),
]
NINE = {
    ("dnse", "hose"): ("Asia/Ho_Chi_Minh", "14:45"),
    ("dnse", "hnx"): ("Asia/Ho_Chi_Minh", "14:45"),
    ("dnse", "upcom"): ("Asia/Ho_Chi_Minh", "15:00"),
    ("dnse", "futures"): ("Asia/Ho_Chi_Minh", "14:45"),
    ("dnse", "index"): ("Asia/Ho_Chi_Minh", "14:45"),
    ("binance", "spot-usdt"): ("UTC", "24:00"),
    ("binance", "perp-usdt"): ("UTC", "24:00"),
    ("yahoo", "global"): ("UTC", "24:00"),
    ("tradingview", "global"): ("UTC", "24:00"),
}


@pytest.fixture(autouse=True)
def _no_plugin(monkeypatch: pytest.MonkeyPatch) -> None:
    """No package of a moved source is installed, whatever the machine has."""
    len(SOURCES)  # read the installed ones first
    for source_id in MOVED:
        monkeypatch.delitem(SOURCES, source_id, raising=False)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return load_settings({"VT_HOME": str(tmp_path)}).ensure()


def _store_minutes(
    settings: Settings, source: str, market: str, symbol: str, ends: list[datetime]
) -> None:
    ohlcv.ingest_columns(
        settings,
        {
            "datetime": ends,
            "symbol": [symbol] * len(ends),
            "open": [10.0 + n for n in range(len(ends))],
            "high": [12.0 + n for n in range(len(ends))],
            "low": [9.0 + n for n in range(len(ends))],
            "close": [11.0 + n for n in range(len(ends))],
            "volume": [100.0] * len(ends),
        },
        source=source,
        market=market,
        interval="1m",
    )


def _vietnam(day: int, hour: int, minute: int) -> datetime:
    return datetime(2026, 11, day, hour, minute, tzinfo=VIETNAM).astimezone(UTC)


@pytest.mark.parametrize(("market", "symbol", "close"), DNSE, ids=[m for m, _, _ in DNSE])
def test_a_daily_bar_of_stored_dnse_minutes_ends_at_the_close_of_its_market(
    settings: Settings, market: str, symbol: str, close: tuple[int, int]
) -> None:
    # the last trade of a day is at 10:13, so only the known close can say when the day ends; the
    # minutes of the third day close the second
    _store_minutes(
        settings, "dnse", market, symbol,
        [_vietnam(day, *at) for day in (16, 17, 18) for at in ((9, 16), (10, 13))],
    )  # fmt: skip
    frame, _ = ohlcv.panel_frame(settings, {"instruments": [symbol], "interval": "1d"})
    ends = [end.astimezone(VIETNAM) for end in frame["datetime"].to_list()]
    assert [(end.day, end.hour, end.minute) for end in ends][:2] == [(16, *close), (17, *close)]
    assert frame["open"].to_list()[:2] == [10.0, 12.0]
    assert frame["close"].to_list()[:2] == [12.0, 14.0]


def test_a_stored_dataset_is_resampled_to_the_same_day_by_the_command(settings: Settings) -> None:
    """``vth ohlcv panel`` reads the store as a backtest does."""
    _store_minutes(settings, "dnse", "hose", "FPT", [_vietnam(day, 10, 13) for day in (16, 17, 18)])
    words = ["ohlcv", "panel", "--instruments", "FPT", "--interval", "1d", "--json", "--home"]
    done = CliRunner().invoke(app, [*words, str(settings.home)])
    assert done.exit_code == 0, done.output
    assert "2026-11-16T07:45:00" in json.dumps(json.loads(done.stdout))


@pytest.mark.parametrize(
    ("source", "market"), [key for key in NINE if key[0] != "dnse"], ids=lambda part: str(part)
)
def test_a_daily_bar_of_the_other_three_sources_ends_with_the_utc_day(
    settings: Settings, source: str, market: str
) -> None:
    _store_minutes(
        settings,
        source,
        market,
        "ABC",
        [datetime(2026, 11, day, 10, 13, tzinfo=UTC) for day in (16, 17, 18)],
    )
    frame, _ = ohlcv.panel_frame(settings, {"instruments": ["ABC"], "interval": "1d"})
    assert frame["datetime"].to_list()[:2] == [
        datetime(2026, 11, 17, tzinfo=UTC),
        datetime(2026, 11, 18, tzinfo=UTC),
    ]


def test_the_nine_closes_are_known_without_a_plugin() -> None:
    closes = known_closes()
    assert {key: closes.get(key) for key in NINE} == NINE
    assert ohlcv.market_closes() == closes
