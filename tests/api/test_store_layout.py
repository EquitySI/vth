"""The OHLCV store as two datasets, ``1m`` and ``1d``: partitions, tail dedupe, no-op appends,
period pruning and the move from the single-file store (Spec 27 section 6a). No network."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import polars as pl
import pytest

from vector_trading.errors import ConfigError
from vector_trading.services import ohlcv
from vector_trading.services.settings import Settings, load_settings

T0 = datetime(2026, 11, 16, 2, 0, tzinfo=UTC)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return load_settings({"VT_HOME": str(tmp_path)}).ensure()


def bars(
    symbol: str, first: datetime, count: int, close: float = 100.0, step: int = 60
) -> pl.DataFrame:
    ends = [first + timedelta(seconds=step * (i + 1)) for i in range(count)]
    return pl.DataFrame(
        {
            "datetime": ends,
            "symbol": [symbol] * count,
            "open": [close] * count,
            "high": [close + 1] * count,
            "low": [close - 1] * count,
            "close": [close + i * 0.01 for i in range(count)],
            "volume": [100.0 + i for i in range(count)],
        },
        schema={
            "datetime": pl.Datetime("us", "UTC"), "symbol": pl.String, "open": pl.Float64,
            "high": pl.Float64, "low": pl.Float64, "close": pl.Float64, "volume": pl.Float64,
        },
    )  # fmt: skip


def put(settings: Settings, frame: pl.DataFrame, interval: str = "1m", market: str = "hose") -> int:
    return ohlcv.ingest(settings, frame, source="dnse", market=market, interval=interval)


def files(settings: Settings, interval: str) -> list[str]:
    return sorted(p.name for p in (settings.data_dir / "store" / interval).glob("*.parquet"))


def test_the_store_keeps_one_dataset_per_bar_size_split_by_period(settings: Settings) -> None:
    put(settings, bars("AAA", T0, 3 * 1440))  # three UTC days of minutes
    put(settings, bars("AAA", datetime(2025, 12, 30, tzinfo=UTC), 5, step=86400), "1d")
    assert files(settings, "1m") == ["2026-11-16.parquet", "2026-11-17.parquet", "2026-11-18.parquet",
                                     "2026-11-19.parquet"]  # fmt: skip
    assert files(settings, "1d") == ["2025.parquet", "2026.parquet"]
    catalog = ohlcv.catalog(settings)
    assert {i["value"]: i["rows"] for i in catalog["intervals"]} == {"1m": 3 * 1440, "1d": 5}


def test_hours_are_minutes_and_the_store_refuses_other_sizes(settings: Settings) -> None:
    with pytest.raises(ConfigError, match="1m and 1d bars only"):
        put(settings, bars("AAA", T0, 3), "60m")
    put(settings, bars("AAA", T0, 3), "1m")
    with pytest.raises(ConfigError, match="Write 60m instead"):
        ohlcv.panel_frame(settings, {"instruments": ["AAA"], "interval": "1h"})


def test_a_resent_forming_bar_replaces_the_stored_one_and_only_the_tail_is_touched(
    settings: Settings,
) -> None:
    put(settings, bars("AAA", T0, 200))
    put(settings, bars("BBB", T0, 200, 50.0))
    day = settings.data_dir / "store" / "1m" / "2026-11-16.parquet"
    before = day.stat().st_mtime_ns
    # the stored last minute is sent again (twice: last write wins) and the next minute follows
    last_end = T0 + timedelta(minutes=200)
    resent = pl.concat(
        [
            bars("AAA", last_end - timedelta(minutes=1), 1, 123.0),
            bars("AAA", last_end - timedelta(minutes=1), 1, 124.0),
            bars("AAA", last_end, 1, 125.0),
        ]
    )
    assert put(settings, resent) == 2  # the corrected bar and the new one
    rows = (
        ohlcv.select(settings, {"instruments": ["AAA"], "interval": "1m"})
        .sort("datetime")
        .collect()
    )
    assert rows.height == 201 and rows["datetime"].is_unique().all()
    assert rows.filter(pl.col("datetime") == last_end)["open"].item() == 124.0
    assert (
        rows.filter(pl.col("datetime") == last_end + timedelta(minutes=1))["open"].item() == 125.0
    )
    assert day.stat().st_mtime_ns > before
    # BBB was not part of the batch and is intact
    assert ohlcv.select(settings, {"instruments": ["BBB"]}).collect().height == 200


def test_an_identical_append_changes_nothing(settings: Settings) -> None:
    frame = bars("AAA", T0, 50)
    assert put(settings, frame) == 50
    day = settings.data_dir / "store" / "1m" / "2026-11-16.parquet"
    stamp = ohlcv.store_stamp(settings)
    mtime = day.stat().st_mtime_ns
    assert put(settings, frame) == 0
    assert day.stat().st_mtime_ns == mtime and ohlcv.store_stamp(settings) == stamp


def test_a_backfill_into_an_old_day_leaves_the_other_days_alone(settings: Settings) -> None:
    put(settings, bars("AAA", T0, 2 * 1440))
    newest = settings.data_dir / "store" / "1m" / "2026-11-17.parquet"
    mtime = newest.stat().st_mtime_ns
    put(settings, bars("BBB", T0, 30, 20.0))  # only the first day
    assert newest.stat().st_mtime_ns == mtime
    both = ohlcv.select(settings, {"start": "2026-11-16", "end": "2026-11-16T12:00:00Z"}).collect()
    assert set(both["instrument"].unique()) == {"AAA", "BBB"}


def test_the_files_are_sorted_by_time_then_symbol(settings: Settings) -> None:
    put(settings, pl.concat([bars("ZZZ", T0, 5), bars("AAA", T0, 5)]))
    frame = pl.read_parquet(settings.data_dir / "store" / "1m" / "2026-11-16.parquet")
    assert frame.select("datetime", "symbol").equals(
        frame.select("datetime", "symbol").sort("datetime", "symbol")
    )
    assert "interval" not in frame.columns  # the bar size is the folder


def test_remove_drops_rows_and_deletes_an_emptied_file(settings: Settings) -> None:
    put(settings, bars("AAA", T0, 10))
    put(settings, bars("BBB", T0, 10))
    assert ohlcv.remove(settings, {"instruments": ["AAA"]}) == 10
    assert ohlcv.catalog(settings)["rows"] == 10
    assert ohlcv.remove(settings, {"instruments": ["BBB"], "interval": "1m"}) == 10
    assert files(settings, "1m") == [] and ohlcv.catalog(settings)["rows"] == 0


def test_the_single_file_store_of_earlier_versions_is_moved_once(settings: Settings) -> None:
    legacy = settings.data_dir / "store" / "ohlcv.parquet"
    legacy.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    for size, step in (("1m", 60), ("1d", 86400), ("1h", 3600)):
        frame = bars("AAA", T0, 4, step=step).with_columns(
            pl.lit("vietnam").alias("source"), pl.lit("hose").alias("market"),
            pl.col("symbol").alias("instrument"), pl.lit(size).alias("interval"),
            pl.lit(1.0).alias("scale"),
        )  # fmt: skip
        rows.append(frame.select(list(ohlcv.SCHEMA)))
    pl.concat(rows).write_parquet(legacy)
    catalog = ohlcv.catalog(settings)  # the first read migrates
    assert {i["value"]: i["rows"] for i in catalog["intervals"]} == {"1m": 4, "1d": 4}
    assert not legacy.exists()
    assert (settings.data_dir / "store" / "legacy" / "ohlcv_1h.parquet").is_file()  # kept, not read
    assert (settings.data_dir / "store" / "legacy" / "ohlcv_single_file.parquet").is_file()
    assert ohlcv.catalog(settings)["rows"] == 8  # a second read changes nothing
