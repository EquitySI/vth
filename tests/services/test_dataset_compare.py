"""Cross-venue spread and anomaly view of a stored dataset (CDATA-04).

The expected numbers are worked out by hand or with ``statistics``, never with the code under
test. Every result must also serialise as strict JSON (no NaN, no infinity)."""

from __future__ import annotations

import hashlib
import json
import math
import statistics
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from vector_trading.errors import ConfigError, DataError
from vector_trading.services import data_migrate, dataset_compare
from vector_trading.services.settings import Settings, load_settings

T0 = datetime(2024, 1, 1, tzinfo=UTC)
HOUR = timedelta(hours=1)
NAN = float("nan")


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return load_settings({"VT_HOME": str(tmp_path)}).ensure()


def bar(
    symbol: str,
    at: datetime,
    close: float | None,
    volume: float | None = 10.0,
    *,
    open_: float | None = None,
    high: float | None = None,
    low: float | None = None,
) -> dict[str, Any]:
    """One bar; by default a narrow bar around the close (0.1 % each side)."""
    base = close if close is not None and math.isfinite(close) and close > 0 else 1.0
    return {
        "datetime": at,
        "symbol": symbol,
        "open": base if open_ is None else open_,
        "high": base * 1.001 if high is None else high,
        "low": base * 0.999 if low is None else low,
        "close": close,
        "volume": volume,
    }


def save(settings: Settings, dataset_id: str, rows: list[dict[str, Any]]) -> Path:
    frame = pl.DataFrame(
        rows,
        schema={
            "datetime": pl.Datetime("us", "UTC"),
            "symbol": pl.String,
            "open": pl.Float64,
            "high": pl.Float64,
            "low": pl.Float64,
            "close": pl.Float64,
            "volume": pl.Float64,
        },
    )
    path = settings.data_dir / f"{dataset_id}.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.write_parquet(path)
    return path


def strict_json(out: dict[str, Any]) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(json.dumps(out, allow_nan=False))
    return loaded


def at(i: int) -> datetime:
    return T0 + i * HOUR


def iso(i: int) -> str:
    return at(i).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture
def venues(settings: Settings) -> str:
    """BTC_BINANCE at hours 0-3 and BTC_HL at hours 0, 1, 2 and 4, plus a third symbol."""
    rows = [
        bar("BTC_BINANCE", at(0), 101.0, 10.0),
        bar("BTC_BINANCE", at(1), 102.0, 20.0, high=110.0),  # upper wick 8/102 = 7.84 %
        bar("BTC_BINANCE", at(2), 99.0, 30.0),  # close move 99/102 - 1 = -2.94 %
        bar("BTC_BINANCE", at(3), 100.0, 40.0),  # only in A
        bar("BTC_HL", at(0), 100.0, 30.0),
        bar("BTC_HL", at(1), 100.0, 0.0),  # zero volume
        bar("BTC_HL", at(2), 100.0, 10.0, open_=100.0, high=100.0, low=100.0),  # flat
        bar("BTC_HL", at(4), 100.0, 5.0),  # only in B
        bar("ETH_HL", at(0), 5.0, 1.0),
    ]
    save(settings, "venues", rows)
    return "venues"


# ---- the numbers -------------------------------------------------------------------------------


def test_spread_coverage_and_volume_match_hand_values(settings: Settings, venues: str) -> None:
    out = strict_json(dataset_compare.compare(settings, venues, "BTC_BINANCE", "BTC_HL"))

    spreads = [(101 - 100) / 100 * 10_000, (102 - 100) / 100 * 10_000, (99 - 100) / 100 * 10_000]
    assert spreads == [100.0, 200.0, -100.0]
    spread = out["spread"]
    assert spread["bars"] == 3
    assert spread["mean"] == pytest.approx(statistics.mean(spreads))
    assert spread["std"] == pytest.approx(statistics.stdev(spreads))
    assert spread["min"] == -100.0 and spread["max"] == 200.0
    assert spread["median"] == 100.0
    assert spread["mean_abs"] == pytest.approx((100 + 200 + 100) / 3)

    assert out["coverage"] == {
        "a_bars": 4,
        "b_bars": 4,
        "both": 3,
        "only_a": 1,
        "only_b": 1,
        "first_shared": iso(0),
        "last_shared": iso(2),
    }
    volume = out["volume"]
    assert volume["a_total"] == 10 + 20 + 30
    assert volume["b_total"] == 30 + 0 + 10
    assert volume["share_a"] == pytest.approx(60 / 100)
    assert volume["ratio_a_to_b"] == pytest.approx(60 / 40)
    assert volume["bars"] == 3

    assert out["interval"] == {"a": "60m", "b": "60m"}
    assert out["health"]["b"]["zero_volume_bars"] == 1
    assert out["health"]["b"]["flat_bars"] == 1
    assert out["health"]["a"]["zero_volume_bars"] == 0


def test_flags_with_a_two_percent_threshold(settings: Settings, venues: str) -> None:
    out = strict_json(
        dataset_compare.compare(settings, venues, "BTC_BINANCE", "BTC_HL", threshold_pct=2.0)
    )

    items = {(a["datetime"], a["symbol"], a["kind"]): a for a in out["anomalies"]["items"]}
    wick = items[(iso(1), "BTC_BINANCE", "wick")]
    assert wick["value"] == pytest.approx((110 - 102) / 102 * 100)
    spike = items[(iso(2), "BTC_BINANCE", "spike")]
    assert spike["value"] == pytest.approx((99 / 102 - 1) * 100)
    assert (iso(1), "BTC_HL", "zero_volume") in items
    assert (iso(2), "BTC_HL", "flat") in items
    assert out["anomalies"]["by_kind"] == {
        "spike": 1,
        "wick": 1,
        "zero_volume": 1,
        "flat": 1,
        "spread_z": 0,
    }
    assert all(a["known_at_bar"] for a in out["anomalies"]["items"])
    assert out["anomalies"]["total"] == 4


def test_spread_z_flags_use_the_whole_period_and_say_so(settings: Settings, venues: str) -> None:
    out = strict_json(
        dataset_compare.compare(settings, venues, "BTC_BINANCE", "BTC_HL", z_threshold=1.0)
    )

    spreads = [100.0, 200.0, -100.0]
    mean, std = statistics.mean(spreads), statistics.stdev(spreads)
    z = [(s - mean) / std for s in spreads]
    assert [abs(v) > 1.0 for v in z] == [False, False, True]
    flagged = [a for a in out["anomalies"]["items"] if a["kind"] == "spread_z"]
    assert [a["datetime"] for a in flagged] == [iso(2)]
    assert flagged[0]["value"] == pytest.approx(z[2])
    assert flagged[0]["known_at_bar"] is False
    assert out["zscore"]["look_ahead"] is True
    assert "later bars" in out["zscore"]["note"]


def test_output_says_what_a_spread_and_a_flag_are_not(settings: Settings, venues: str) -> None:
    out = dataset_compare.compare(settings, venues, "BTC_BINANCE", "BTC_HL")

    method = " ".join(out["method"].values()).lower()
    assert "(a - b) / b * 10000" in method
    assert "fees" in method and "funding" in method and "latency" in method
    assert "depth" in method and "quote currenc" in method
    assert "not an arbitrage" in method or "not a tradable" in method
    assert "not proof" in method or "not wrong data" in method


# ---- reading only ------------------------------------------------------------------------------


def test_the_dataset_files_are_byte_identical_after_a_call(settings: Settings, venues: str) -> None:
    def digest() -> dict[str, str]:
        return {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(settings.data_dir.iterdir())
            if p.name != ".lock"  # the folder of the writer locks
        }

    data_migrate.ensure(settings)  # the first use of a home writes its sidecars
    before = digest()
    dataset_compare.compare(settings, venues, "BTC_BINANCE", "BTC_HL", z_threshold=1.0)
    assert digest() == before


# ---- bad requests ------------------------------------------------------------------------------


def test_an_unknown_dataset_is_a_data_error(settings: Settings) -> None:
    with pytest.raises(DataError, match="not found"):
        dataset_compare.compare(settings, "missing", "A", "B")


def test_a_dataset_id_that_is_a_path_is_refused(settings: Settings) -> None:
    with pytest.raises(ConfigError, match="invalid"):
        dataset_compare.compare(settings, "../venues", "A", "B")


def test_an_unknown_symbol_names_the_symbols_there_are(settings: Settings, venues: str) -> None:
    with pytest.raises(ConfigError, match="BTC_OKX") as found:
        dataset_compare.compare(settings, venues, "BTC_OKX", "BTC_HL")
    assert "BTC_BINANCE" in str(found.value)


def test_a_symbol_is_matched_exactly(settings: Settings, venues: str) -> None:
    with pytest.raises(ConfigError, match="btc_hl"):
        dataset_compare.compare(settings, venues, "BTC_BINANCE", "btc_hl")


def test_a_and_b_must_differ(settings: Settings, venues: str) -> None:
    with pytest.raises(ConfigError, match="two different symbols"):
        dataset_compare.compare(settings, venues, "BTC_HL", "BTC_HL")


@pytest.mark.parametrize("symbol", ["", " ", "X" * 129])
def test_an_empty_or_huge_symbol_is_refused(settings: Settings, venues: str, symbol: str) -> None:
    with pytest.raises(ConfigError, match="symbol"):
        dataset_compare.compare(settings, venues, symbol, "BTC_HL")


def test_a_dataset_with_one_symbol_cannot_be_compared(settings: Settings) -> None:
    save(settings, "single", [bar("ONLY", at(0), 1.0), bar("ONLY", at(1), 1.0)])
    with pytest.raises(ConfigError, match="no symbol 'OTHER'"):
        dataset_compare.compare(settings, "single", "ONLY", "OTHER")


def test_a_symbol_without_rows_in_the_period_is_named(settings: Settings, venues: str) -> None:
    with pytest.raises(DataError, match=r"BTC_HL.*no rows"):
        dataset_compare.compare(
            settings, venues, "BTC_BINANCE", "BTC_HL", start="2024-01-01T03:00:00Z",
            end="2024-01-01T03:30:00Z",
        )  # fmt: skip


def test_a_dataset_without_the_price_columns_is_refused(settings: Settings) -> None:
    frame = pl.DataFrame(
        {"datetime": [at(0)], "symbol": ["A"], "close": [1.0]},
        schema={"datetime": pl.Datetime("us", "UTC"), "symbol": pl.String, "close": pl.Float64},
    )
    frame.write_parquet(settings.data_dir / "thin.parquet")
    with pytest.raises(ConfigError, match="volume"):
        dataset_compare.compare(settings, "thin", "A", "B")


@pytest.mark.parametrize("value", [0.0, -1.0, NAN, math.inf, -math.inf])
def test_a_threshold_must_be_a_positive_finite_number(
    settings: Settings, venues: str, value: float
) -> None:
    with pytest.raises(ConfigError, match="threshold"):
        dataset_compare.compare(settings, venues, "BTC_BINANCE", "BTC_HL", threshold_pct=value)
    with pytest.raises(ConfigError, match="z"):
        dataset_compare.compare(settings, venues, "BTC_BINANCE", "BTC_HL", z_threshold=value)


@pytest.mark.parametrize(
    ("option", "value"),
    [("max_points", 9), ("max_points", 5001), ("max_anomalies", 0), ("max_anomalies", 1001)],
)
def test_output_limits_are_bounded(
    settings: Settings, venues: str, option: str, value: int
) -> None:
    with pytest.raises(ConfigError, match=option.replace("_", "-")):
        dataset_compare.compare(settings, venues, "BTC_BINANCE", "BTC_HL", **{option: value})


# ---- timeframes and alignment --------------------------------------------------------------------


def test_mixed_timeframes_are_refused(settings: Settings) -> None:
    rows = [bar("H", at(i), 1.0) for i in range(4)]
    rows += [bar("D", T0 + timedelta(days=i), 1.0) for i in range(4)]
    save(settings, "mixed", rows)
    with pytest.raises(ConfigError, match=r"60m.*1d|1d.*60m"):
        dataset_compare.compare(settings, "mixed", "H", "D")


def test_one_shared_bar_has_no_spread_std_and_says_why(settings: Settings) -> None:
    save(settings, "one", [bar("A", at(0), 101.0), bar("B", at(0), 100.0)])
    out = strict_json(dataset_compare.compare(settings, "one", "A", "B", z_threshold=0.5))

    assert out["interval"] == {"a": None, "b": None}
    assert out["spread"]["bars"] == 1
    assert out["spread"]["mean"] == 100.0
    assert out["spread"]["std"] is None
    assert "one" in out["spread"]["std_reason"]
    assert out["zscore"]["available"] is False
    assert out["anomalies"]["by_kind"]["spread_z"] == 0


def test_no_shared_timestamp_gives_empty_stats_with_a_reason(settings: Settings) -> None:
    save(settings, "apart", [bar("A", at(i), 1.0) for i in (0, 1)] + [
        bar("B", at(i), 1.0) for i in (2, 3)
    ])  # fmt: skip
    out = strict_json(dataset_compare.compare(settings, "apart", "A", "B"))

    assert out["coverage"]["both"] == 0
    assert out["coverage"]["only_a"] == 2 and out["coverage"]["only_b"] == 2
    assert out["coverage"]["first_shared"] is None
    assert out["spread"]["bars"] == 0 and out["spread"]["mean"] is None
    assert "no shared" in out["spread"]["reason"]
    assert out["series"]["total"] == 0 and out["series"]["datetime"] == []
    assert out["volume"]["share_a"] is None and out["volume"]["reason"]


def test_a_duplicate_timestamp_never_multiplies_rows(settings: Settings) -> None:
    rows = [
        bar("A", at(0), 101.0, 10.0),
        bar("A", at(0), 150.0, 99.0),  # duplicate of hour 0: the first row is kept
        bar("A", at(1), 102.0, 10.0),
        bar("B", at(0), 100.0, 10.0),
        bar("B", at(0), 100.0, 10.0),
        bar("B", at(1), 100.0, 10.0),
    ]
    save(settings, "dups", rows)
    out = strict_json(dataset_compare.compare(settings, "dups", "A", "B"))

    assert out["coverage"]["both"] == 2
    assert out["spread"]["bars"] == 2
    assert out["spread"]["mean"] == pytest.approx((100 + 200) / 2)
    assert out["volume"]["a_total"] == 20
    assert out["health"]["a"]["duplicate_bars"] == 1
    assert out["health"]["b"]["duplicate_bars"] == 1
    assert out["health"]["a"]["bars"] == 2


@pytest.mark.parametrize(
    ("b_close", "reason"),
    [(0.0, "invalid_price"), (-5.0, "invalid_price"), (None, "invalid_price"),
     (NAN, "invalid_price")],
)  # fmt: skip
def test_a_bad_b_close_is_left_out_of_the_spread(
    settings: Settings, b_close: float | None, reason: str
) -> None:
    rows = [bar("A", at(i), 101.0) for i in range(3)]
    rows += [bar("B", at(0), 100.0), bar("B", at(1), b_close), bar("B", at(2), 100.0)]
    save(settings, "bad", rows)
    out = strict_json(dataset_compare.compare(settings, "bad", "A", "B"))

    assert out["spread"]["bars"] == 2
    assert out["spread"]["excluded"] == {reason: 1, "non_finite": 0}
    assert out["spread"]["mean"] == 100.0
    assert out["coverage"]["both"] == 3
    assert out["health"]["b"]["invalid_price_bars"] == 1


def test_a_spread_that_overflows_is_left_out_not_infinite(settings: Settings) -> None:
    rows = [bar("A", at(0), 1e308), bar("A", at(1), 1e300), bar("A", at(2), 2.0)]
    rows += [bar("B", at(0), 1e-10), bar("B", at(1), 1e300), bar("B", at(2), 1.0)]
    save(settings, "huge", rows)
    out = strict_json(dataset_compare.compare(settings, "huge", "A", "B"))

    assert out["spread"]["excluded"]["non_finite"] == 1
    assert out["spread"]["bars"] == 2
    assert out["spread"]["min"] == 0.0 and out["spread"]["max"] == 10_000.0


def test_null_and_negative_volumes_are_counted_and_skipped(settings: Settings) -> None:
    rows = [bar("A", at(0), 1.0, 5.0), bar("A", at(1), 1.0, None), bar("A", at(2), 1.0, 7.0)]
    rows += [bar("B", at(0), 1.0, 5.0), bar("B", at(1), 1.0, 3.0), bar("B", at(2), 1.0, -1.0)]
    save(settings, "vols", rows)
    out = strict_json(dataset_compare.compare(settings, "vols", "A", "B"))

    assert out["health"]["a"]["null_volume_bars"] == 1
    assert out["health"]["b"]["negative_volume_bars"] == 1
    assert out["volume"]["bars"] == 1  # only hour 0 has a valid volume on both sides
    assert out["volume"]["share_a"] == pytest.approx(0.5)


def test_zero_total_volume_gives_no_share(settings: Settings) -> None:
    rows = [bar("A", at(i), 1.0, 0.0) for i in range(2)]
    rows += [bar("B", at(i), 1.0, 0.0) for i in range(2)]
    save(settings, "novol", rows)
    out = strict_json(dataset_compare.compare(settings, "novol", "A", "B"))

    assert out["volume"]["share_a"] is None
    assert out["volume"]["ratio_a_to_b"] is None
    assert "zero" in out["volume"]["reason"]


def test_a_constant_spread_with_rounding_noise_gives_no_z_score(settings: Settings) -> None:
    prices = [0.1, 0.2, 0.3, 0.7, 1.1, 3.3]
    spreads = [(p * 1.1 - p) / p * 10_000 for p in prices]
    assert len(set(spreads)) > 1  # the float noise this test is about
    rows = [bar("A", at(i), p * 1.1) for i, p in enumerate(prices)]
    rows += [bar("B", at(i), p) for i, p in enumerate(prices)]
    save(settings, "flat", rows)
    out = strict_json(dataset_compare.compare(settings, "flat", "A", "B", z_threshold=0.001))

    assert out["zscore"]["available"] is False
    assert "constant" in out["zscore"]["reason"]
    assert out["anomalies"]["by_kind"]["spread_z"] == 0
    assert out["spread"]["mean"] == pytest.approx(1000.0)


# ---- bounded output ------------------------------------------------------------------------------


def test_the_series_is_downsampled_and_keeps_the_extremes(settings: Settings) -> None:
    n = 100
    rows = [bar("A", at(i), 100.0 + (50.0 if i == 37 else 0.0)) for i in range(n)]
    rows += [bar("B", at(i), 100.0) for i in range(n)]
    save(settings, "long", rows)
    out = strict_json(dataset_compare.compare(settings, "long", "A", "B", max_points=10))

    series = out["series"]
    assert series["total"] == n
    assert series["step"] == 10
    assert len(series["datetime"]) == 10
    assert series["datetime"][-1] == iso(n - 1)
    assert max(series["high"]) == 5000.0  # the spike at hour 37 survives the downsampling
    assert series["close"][3] == 0.0


def test_the_anomaly_list_is_capped_with_the_true_total(settings: Settings) -> None:
    rows = [bar("A", at(i), 1.0, 0.0) for i in range(30)]
    rows += [bar("B", at(i), 1.0, 1.0) for i in range(30)]
    save(settings, "zeros", rows)
    out = strict_json(dataset_compare.compare(settings, "zeros", "A", "B", max_anomalies=5))

    assert out["anomalies"]["total"] == 30
    assert out["anomalies"]["by_kind"]["zero_volume"] == 30
    assert len(out["anomalies"]["items"]) == 5
    assert out["anomalies"]["truncated"] is True
    assert [a["datetime"] for a in out["anomalies"]["items"]] == [iso(i) for i in range(5)]


def test_a_period_cut_applies_to_both_symbols(settings: Settings, venues: str) -> None:
    out = strict_json(
        dataset_compare.compare(
            settings, venues, "BTC_BINANCE", "BTC_HL", start="2024-01-01T01:00:00Z",
            end="2024-01-01T02:00:00Z",
        )
    )  # fmt: skip
    assert out["coverage"]["both"] == 2
    assert out["spread"]["mean"] == pytest.approx((200 - 100) / 2)


def test_volume_totals_that_add_past_the_largest_float_still_give_a_share(
    settings: Settings,
) -> None:
    rows = [bar("A", at(i), 1.0, 1.5e308 if i == 0 else 0.0) for i in range(2)]
    rows += [bar("B", at(i), 1.0, 1e308 if i == 0 else 0.0) for i in range(2)]
    save(settings, "vast", rows)
    out = strict_json(dataset_compare.compare(settings, "vast", "A", "B"))

    assert out["volume"]["a_total"] == 1.5e308 and out["volume"]["b_total"] == 1e308
    assert out["volume"]["share_a"] == pytest.approx(0.6)
    assert out["volume"]["ratio_a_to_b"] == pytest.approx(1.5)
    assert out["volume"]["reason"] is None


def test_spreads_too_large_to_average_give_a_reason(settings: Settings) -> None:
    # each spread is (1e300 - 1e-4) / 1e-4 * 10000 = 1e308, finite; their sum is not
    rows = [bar("A", at(i), 1e300) for i in range(3)]
    rows += [bar("B", at(i), 1e-4) for i in range(3)]
    save(settings, "wide", rows)
    out = strict_json(dataset_compare.compare(settings, "wide", "A", "B"))

    assert out["spread"]["bars"] == 3
    assert out["spread"]["mean"] is None
    assert out["spread"]["reason"] == "the spreads are too large to average"
    assert out["zscore"]["available"] is False
    assert out["zscore"]["reason"]


def test_a_flagged_bar_without_a_time_is_listed_last(settings: Settings) -> None:
    rows = [bar("A", at(0), 1.0), bar("A", at(1), 1.0)]
    rows.append(bar("A", None, 1.0, open_=1.0, high=1.0, low=1.0))  # type: ignore[arg-type]
    rows += [bar("B", at(0), 1.0, 0.0), bar("B", at(1), 1.0)]
    save(settings, "untimed", rows)
    out = strict_json(dataset_compare.compare(settings, "untimed", "A", "B"))

    items = out["anomalies"]["items"]
    assert items[0] == {
        "datetime": iso(0), "symbol": "B", "kind": "zero_volume", "value": 0.0,
        "threshold": None, "known_at_bar": True,
    }  # fmt: skip
    assert (items[-1]["datetime"], items[-1]["symbol"], items[-1]["kind"]) == (None, "A", "flat")


def test_one_spread_among_several_shared_bars_says_how_many_are_shared(
    settings: Settings,
) -> None:
    rows = [bar("A", at(i), 101.0) for i in range(3)]
    rows += [bar("B", at(0), 100.0), bar("B", at(1), None), bar("B", at(2), 0.0)]
    save(settings, "sparse", rows)
    out = strict_json(dataset_compare.compare(settings, "sparse", "A", "B"))

    assert out["coverage"]["both"] == 3 and out["spread"]["bars"] == 1
    reason = "only one of the 3 shared bars has a spread: a standard deviation needs two"
    assert out["spread"]["std_reason"] == reason
    assert out["zscore"]["reason"] == reason
