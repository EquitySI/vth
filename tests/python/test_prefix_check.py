"""The prefix test and the lookback measurement of Spec 06, run through the check service."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading import ta
from vector_trading.errors import ConfigError, DataError
from vector_trading.host import registry
from vector_trading.services import check as check_service
from vector_trading.services import data as data_service
from vector_trading.services import window as window_service
from vector_trading.services.settings import Settings, load_settings

BARS = 1500
SYMBOLS = 2
#: The bars of the full form where each case runs it twice: it starts one process for every bar.
FULL_BARS = 200

HEADER = "from vector_trading import DataFrame, Series, register_alpha, ta\n\n"

SMA = HEADER + (
    "@register_alpha(name='sma_ratio')\n"
    "def sma_ratio(df: DataFrame) -> Series:\n"
    "    return df['close'] / ta.ts_sma(df['close'], 20) - 1\n"
)

EMA = HEADER + (
    "@register_alpha(name='ema_ratio'{declared})\n"
    "def ema_ratio(df: DataFrame, span: int = 50) -> Series:\n"
    "    return df['close'] / ta.ts_ema(df['close'], span=span) - 1\n"
)

OBV = HEADER + (
    "@register_alpha(name='obv_raw'{declared})\n"
    "def obv_raw(df: DataFrame) -> Series:\n"
    "    return ta.ts_obv(df['close'], df['volume'])\n"
)

# The weight is the number of rows the operator sees, so it changes when later bars exist.
LEAKY = HEADER + (
    "def row_count(x: Series) -> Series:\n"
    "    return x * 0.0 + float(len(x))\n\n"
    "if 'ts_row_count' not in ta.CUSTOM:\n"
    "    ta.register_ta('ts_row_count')(row_count)\n\n"
    "@register_alpha(name='leaky')\n"
    "def leaky(df: DataFrame) -> Series:\n"
    "    return ta.ts_row_count(df['close'])\n"
)

REPORT_FIELDS = {
    "alpha",
    "params",
    "data_fingerprint",
    "prefix_status",
    "prefix_bars_tested",
    "prefix_mismatches",
    "lookback_status",
    "lookback_measured",
    "lookback_declared",
    "worst_difference",
    "alpha_eval_seconds",
}


@pytest.fixture(autouse=True)
def _clean_registries() -> Any:
    yield
    ta.clear_custom()
    registry.clear()


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    (tmp_path / "alphas").mkdir()
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    data_service.generate_sample(settings, symbols=SYMBOLS, bars_per_symbol=BARS)
    return settings


def run(settings: Settings, source: str, alpha: str, **check: Any) -> check_service.CheckReport:
    request = {"alpha": alpha, "source": source, "dataset": "sample_panel", "check": check}
    return check_service.run_check(settings, request)


def bar_times(settings: Settings) -> list[datetime]:
    panel, _ = window_service.load_window(settings, "sample_panel", {})
    return sorted(set(panel["datetime"].to_list()))


def stamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


# ---- the comparison --------------------------------------------------------------------------


def test_values_match_within_atol_plus_rtol_times_b() -> None:
    assert check_service.matches(1.0, 1.0 + 5e-7, atol=1e-9, rtol=1e-6)
    assert not check_service.matches(1.0, 1.0 + 2e-6, atol=1e-9, rtol=1e-6)
    assert check_service.matches(0.0, 5e-10, atol=1e-9, rtol=1e-6)
    assert not check_service.matches(0.0, 2e-9, atol=1e-9, rtol=1e-6)


def test_atol_and_rtol_are_configurable() -> None:
    assert check_service.matches(1.0, 1.01, atol=0.02, rtol=0.0)
    assert check_service.matches(100.0, 101.0, atol=0.0, rtol=0.01)
    assert not check_service.matches(100.0, 101.0, atol=0.0, rtol=0.001)


def test_null_counts_as_zero() -> None:
    assert check_service.matches(None, 0.0, atol=1e-9, rtol=1e-6)
    assert check_service.matches(0.0, None, atol=1e-9, rtol=1e-6)
    assert check_service.matches(None, None, atol=1e-9, rtol=1e-6)
    assert not check_service.matches(None, 1.0, atol=1e-9, rtol=1e-6)


def test_the_default_options_are_those_of_spec_06() -> None:
    options = check_service.CheckOptions.from_request({})
    assert options == check_service.CheckOptions(
        samples=30, full=False, lookback=True, max_lookback=2048, atol=1e-9, rtol=1e-6
    )


@pytest.mark.parametrize(
    "bad",
    [{"samples": 0}, {"max_lookback": 0}, {"atol": -1.0}, {"rtol": float("nan")}],
)
def test_bad_options_are_config_errors(bad: dict[str, Any]) -> None:
    with pytest.raises(ConfigError):
        check_service.CheckOptions.from_request({"check": bad})


# ---- sampling --------------------------------------------------------------------------------


def test_k_times_between_40_and_95_percent_plus_the_last_with_a_later_bar() -> None:
    picks = check_service.sample_indices(1000, 30)
    assert len(picks) == 31
    assert picks[-1] == 998
    assert picks[0] == int(0.40 * 999)
    assert picks[-2] == int(0.95 * 999)
    assert picks == sorted(set(picks))


def test_sampling_is_deterministic(settings: Settings) -> None:
    first = run(settings, LEAKY, "leaky", samples=5, lookback=False)
    second = run(settings, LEAKY, "leaky", samples=5, lookback=False)
    times = bar_times(settings)
    expected = [stamp(times[i]) for i in check_service.sample_indices(len(times), 5)]
    tested = sorted({m.datetime for m in first.prefix_mismatches})
    assert tested == expected
    assert first.prefix_mismatches == second.prefix_mismatches


def test_samples_sets_the_number_of_tested_bars(settings: Settings) -> None:
    report = run(settings, SMA, "sma_ratio", samples=10, lookback=False)
    assert report.prefix_bars_tested == 11
    assert report.rows_checked == 11 * SYMBOLS


def test_full_tests_every_bar(tmp_path: Path) -> None:
    (tmp_path / "alphas").mkdir()
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    data_service.generate_sample(settings, symbols=SYMBOLS, bars_per_symbol=60)
    report = run(settings, SMA, "sma_ratio", full=True, lookback=False)
    assert report.prefix_status == "PASS"
    assert report.prefix_bars_tested == 60
    assert report.rows_checked == 60 * SYMBOLS


# ---- the prefix test -------------------------------------------------------------------------


def test_a_leaky_alpha_fails_and_reports_the_first_bad_bar(settings: Settings) -> None:
    report = run(settings, LEAKY, "leaky", lookback=False)
    times = bar_times(settings)
    first = check_service.sample_indices(len(times), 30)[0]
    bad = report.prefix_mismatches[0]
    assert report.prefix_status == "FAIL"
    assert not report.ok()
    assert bad.datetime == stamp(times[first])
    assert bad.full_value == float(BARS * SYMBOLS)
    assert bad.prefix_value == float((first + 1) * SYMBOLS)
    assert bad.datetime in report.message and bad.symbol in report.message
    assert len(report.prefix_mismatches) == check_service.MAX_MISMATCHES


def test_a_causal_alpha_passes(settings: Settings) -> None:
    report = run(settings, SMA, "sma_ratio", lookback=False)
    assert report.prefix_status == "PASS"
    assert report.prefix_mismatches == ()
    assert report.prefix_bars_tested == 31


# ---- the lookback measurement ----------------------------------------------------------------


def test_the_candidates_run_from_32_to_max_lookback() -> None:
    assert check_service.lookback_candidates(2048) == [32, 64, 128, 256, 512, 1024, 2048]
    assert check_service.lookback_candidates(8192)[-3:] == [2048, 4096, 8192]
    assert check_service.lookback_candidates(100) == [32, 64, 100]


def test_sma20_measures_32(settings: Settings) -> None:
    report = run(settings, SMA, "sma_ratio")
    assert report.lookback_status == "OK"
    assert report.lookback_measured == 32


def test_ema50_measures_between_256_and_1024(settings: Settings) -> None:
    report = run(settings, EMA.format(declared=""), "ema_ratio")
    assert report.lookback_status == "OK"
    assert report.lookback_measured is not None
    assert 256 <= report.lookback_measured <= 1024
    assert report.worst_difference is not None


def test_obv_is_unbounded(settings: Settings) -> None:
    report = run(settings, OBV.format(declared=""), "obv_raw")
    assert report.lookback_status == "UNBOUNDED"
    assert report.lookback_measured is None
    assert report.ok()
    assert "ts_obv" in report.message


def test_a_declared_lookback_below_the_measured_one_is_too_small(settings: Settings) -> None:
    report = run(settings, EMA.format(declared=", lookback=100"), "ema_ratio")
    assert report.lookback_status == "DECLARED_TOO_SMALL"
    assert report.lookback_declared == 100
    assert report.lookback_measured is not None and report.lookback_measured > 100
    assert not report.ok()


def test_a_declared_lookback_covering_the_measured_one_is_ok(settings: Settings) -> None:
    report = run(settings, EMA.format(declared=", lookback=1500"), "ema_ratio")
    assert report.lookback_status == "OK"
    assert report.lookback_declared == 1500
    assert report.ok()


def test_an_unbounded_alpha_with_a_short_declared_lookback_is_too_small(
    settings: Settings,
) -> None:
    report = run(settings, OBV.format(declared=", lookback=100"), "obv_raw")
    assert report.lookback_status == "DECLARED_TOO_SMALL"
    assert not report.ok()


def test_max_lookback_limits_the_windows(settings: Settings) -> None:
    report = run(settings, EMA.format(declared=""), "ema_ratio", max_lookback=128)
    assert report.lookback_status == "UNBOUNDED"
    assert "128 bars" in report.message


def test_the_tolerance_reaches_the_lookback_measurement(settings: Settings) -> None:
    report = run(settings, EMA.format(declared=""), "ema_ratio", atol=1.0)
    assert report.lookback_measured == 32


def test_no_lookback_skips_the_measurement(settings: Settings) -> None:
    report = run(settings, SMA, "sma_ratio", lookback=False)
    assert report.lookback_status == "SKIP"
    assert report.lookback_measured is None
    assert report.worst_difference is None


def test_a_panel_too_short_for_32_bars_skips_the_lookback(tmp_path: Path) -> None:
    (tmp_path / "alphas").mkdir()
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    data_service.generate_sample(settings, symbols=1, bars_per_symbol=30)
    report = run(settings, SMA, "sma_ratio")
    assert report.prefix_status == "PASS"
    assert report.lookback_status == "SKIP"
    assert report.ok()


# ---- the report ------------------------------------------------------------------------------


def test_the_report_has_every_field_and_the_old_keys(settings: Settings) -> None:
    report = run(settings, EMA.format(declared=""), "ema_ratio", samples=5)
    out = report.to_dict()
    assert set(out) >= REPORT_FIELDS | {"ok", "causal", "message", "rows_checked"}
    assert out["ok"] is True and out["causal"] is True
    assert out["params"] == {"span": 50}
    info = data_service.dataset_info(settings, "sample_panel")
    assert out["data_fingerprint"] == info["fingerprint"]
    assert out["alpha_eval_seconds"] > 0
    assert out["prefix_mismatches"] == []


@pytest.mark.parametrize(
    ("prefix", "lookback", "ok"),
    [
        ("PASS", "OK", True),
        ("PASS", "UNBOUNDED", True),
        ("PASS", "SKIP", True),
        ("PASS", "DECLARED_TOO_SMALL", False),
        ("FAIL", "OK", False),
        ("SKIP", "OK", False),
    ],
)
def test_ok_is_prefix_pass_and_lookback_not_declared_too_small(
    prefix: str, lookback: str, ok: bool
) -> None:
    report = check_service.CheckReport(
        alpha="a",
        params={},
        data_fingerprint="f",
        prefix_status=prefix,
        prefix_bars_tested=1,
        prefix_mismatches=(),
        lookback_status=lookback,
        lookback_measured=None,
        lookback_declared=None,
        worst_difference=None,
        alpha_eval_seconds=0.0,
        rows_checked=1,
        message="",
    )
    assert report.ok() is ok


# ---- the registry ----------------------------------------------------------------------------


def test_register_alpha_stores_lookback_and_tags() -> None:
    @registry.register_alpha("trend_atr", lookback=400, tags=("momentum", "trend"))
    def trend_atr(df: Any, fast_span: int = 10) -> Any:
        return df

    spec = registry.get_alpha("trend_atr")
    assert spec.lookback == 400
    assert spec.tags == ("momentum", "trend")
    assert spec.to_dict()["lookback"] == 400
    assert spec.to_dict()["tags"] == ["momentum", "trend"]


def test_an_alpha_without_a_declaration_has_no_lookback_and_no_tags() -> None:
    @registry.register_alpha("plain")
    def plain(df: Any) -> Any:
        return df

    out = registry.get_alpha("plain").to_dict()
    assert out["lookback"] is None
    assert out["tags"] == []


@pytest.mark.parametrize("bad", [{"lookback": 0}, {"lookback": True}, {"lookback": "400"}])
def test_a_bad_lookback_is_a_config_error(bad: dict[str, Any]) -> None:
    with pytest.raises(ConfigError, match="lookback"):
        registry.register_alpha("bad_lookback", **bad)


@pytest.mark.parametrize("bad", ["momentum", ("momentum", ""), (1,)])
def test_bad_tags_are_a_config_error(bad: Any) -> None:
    with pytest.raises(ConfigError, match="tags"):
        registry.register_alpha("bad_tags", tags=bad)


def test_register_alpha_stores_ranges_targets_and_legs() -> None:
    @registry.register_alpha(
        "basis",
        ranges={
            "window": {"min": 12, "max": 240, "step": 12, "grid": True},
            "z": {"min": 0, "max": 4},
        },
        targets=[
            {"venue": "Binance", "kind": "spot", "symbol": "BTCUSDT"},
            {"venue": "binance", "kind": "perp", "symbol": "BTCUSDT", "id": "perp"},
        ],
        legs=[
            {"target": "t1", "side": "long", "profile": "binance_spot", "weight": 0.5},
            {"target": "perp", "side": "short", "profile": "binance_perp", "weight": 0.5},
        ],
    )
    def basis(df: Any, window: int = 48, z: float = 2.0) -> Any:
        return df

    spec = registry.get_alpha("basis")
    window = spec.params[0]
    assert (window.min, window.max, window.step, window.grid) == (12, 240, 12, (12, 240))
    assert (spec.params[1].min, spec.params[1].step, spec.params[1].grid) == (0, None, None)
    assert [t["id"] for t in spec.targets] == ["t1", "perp"] and spec.targets[0][
        "venue"
    ] == "binance"
    assert [(leg["id"], leg["bar"], leg["leverage"]) for leg in spec.legs] == [
        ("leg1", "1d", 1.0),
        ("leg2", "1d", 1.0),
    ]
    out = spec.to_dict()
    assert out["params"][0]["grid"] == [12, 240] and len(out["legs"]) == 2


def test_an_alpha_without_a_setup_keeps_its_old_dictionary_shape() -> None:
    @registry.register_alpha("bare")
    def bare(df: Any, k: int = 3) -> Any:
        return df

    out = registry.get_alpha("bare").to_dict()
    assert "targets" not in out and "legs" not in out
    assert out["params"][0] == {
        "name": "k", "type": "int", "default": 3, "choices": None,
        "min": None, "max": None, "step": None, "grid": None,
    }  # fmt: skip


@pytest.mark.parametrize(
    ("keywords", "message"),
    [
        ({"ranges": {"k": {"min": 5, "max": 9}}}, "outside its range"),
        ({"ranges": {"q": {"min": 0, "max": 9}}}, "not a parameter"),
        ({"ranges": {"k": {"min": 9, "max": 1}}}, "above max"),
        ({"ranges": {"k": {"min": 0, "max": 9, "step": 0}}}, "step"),
        ({"ranges": {"k": {"min": 0, "max": 9, "grid": [2, 12]}}}, "grid"),
        ({"ranges": {"k": {"min": 0, "max": 9.5}}}, "whole numbers"),
        ({"ranges": {"name": {"min": 0, "max": 9}}}, "only an int or float"),
        ({"ranges": {"k": {"low": 0}}}, "unknown key"),
        ({"targets": [{"venue": "binance", "kind": "future", "symbol": "X"}]}, "kind"),
        ({"targets": [{"venue": "binance", "symbol": ""}]}, "symbol"),
        ({"targets": [{"venue": "b", "symbol": "X", "id": "a"}, {"venue": "b", "symbol": "Y", "id": "a"}]}, "twice"),
        ({"targets": [{"venue": "b", "symbol": "X"}], "legs": [{"target": "t9", "profile": "p"}]}, "declared target"),
        ({"targets": [{"venue": "b", "symbol": "X"}], "legs": [{"target": "t1", "profile": "p"}] * 3}, "at most 2"),
        ({"targets": [{"venue": "b", "symbol": "X"}], "legs": [{"target": "t1", "profile": "p", "bar": "1h"}]}, "1d bars"),
        ({"targets": [{"venue": "b", "symbol": "X"}], "legs": [{"target": "t1", "profile": "p", "weight": 0.4}]}, "add up to 1"),
        ({"targets": [{"venue": "b", "symbol": "X"}], "legs": [{"target": "t1", "profile": "p", "side": "up"}]}, "long or short"),
    ],
)  # fmt: skip
def test_a_bad_setup_declaration_is_a_config_error(keywords: dict[str, Any], message: str) -> None:
    with pytest.raises(ConfigError, match=message):

        @registry.register_alpha("bad_setup", **keywords)
        def bad_setup(df: Any, k: int = 3, name: str = "x") -> Any:
            return df


# ---- the weights at one bar ------------------------------------------------------------------


def test_the_weights_at_a_bar_are_those_of_its_rows_in_the_whole_run() -> None:
    """``at`` keeps the rows of one bar by their nanoseconds: the same symbols and values as the
    rows of that bar in ``rows``, also on a panel where symbols start late and skip bars."""
    from vector_trading import _core
    from vector_trading.host import load_source

    hour = 3_600_000_000_000
    start = 1_704_070_800_000_000_000
    plan = {"A": range(60), "B": range(10, 60, 2), "C": [*range(5, 30), *range(40, 60)]}
    rows = [(s, start + h * hour, 100.0 + h + i) for i, s in enumerate(plan) for h in plan[s]]
    close = [r[2] for r in rows]
    panel = _core._panel_from_columns(
        {
            "datetime": [r[1] for r in rows],
            "symbol": [r[0] for r in rows],
            "open": close,
            "high": [c + 1.0 for c in close],
            "low": [c - 1.0 for c in close],
            "close": close,
            "volume": [10.0] * len(rows),
        },
        interval="1h",
    )
    (spec,) = load_source(SMA.replace("20)", "3)"), "<test>")
    alpha = check_service._Alpha(spec, panel, None)
    for last in range(len(alpha.times)):
        moment = alpha.times[last]
        for first in (None, max(0, last - 4)):
            start_at = None if first is None else alpha.times[first]
            slice_rows = alpha.rows(panel.slice_time(start=start_at, end=moment))
            want = {symbol: value for when, symbol, value in slice_rows if when == moment}
            assert alpha.at(first, last) == want
            assert set(want) == {s for s in plan if moment in {alpha.times[h] for h in plan[s]}}


def test_the_whole_run_read_at_some_bars_is_that_of_all_its_rows() -> None:
    """``rows_at`` gives the rows of ``rows`` at the asked bars, also rows a few nanoseconds
    after a bar, which Python's microseconds put at that bar."""
    from vector_trading import _core
    from vector_trading.host import load_source

    hour = 3_600_000_000_000
    start = 1_704_070_800_000_000_000
    times = [start + h * hour for h in range(40)]
    late = {7: 999, 21: 1_000, 30: 1}  # nanoseconds after the bar, for symbol B
    rows = [("A", t) for t in times] + [("B", t + late.get(h, 0)) for h, t in enumerate(times)]
    close = [100.0 + i % 17 for i in range(len(rows))]
    panel = _core._panel_from_columns(
        {
            "datetime": [r[1] for r in rows],
            "symbol": [r[0] for r in rows],
            "open": close,
            "high": [c + 1.0 for c in close],
            "low": [c - 1.0 for c in close],
            "close": close,
            "volume": [10.0] * len(rows),
        },
        interval="1h",
    )
    (spec,) = load_source(SMA.replace("20)", "3)"), "<test>")
    alpha = check_service._Alpha(spec, panel, None)
    every = {(when, symbol): value for when, symbol, value in alpha.rows(panel)}
    for picked in ([], [0], [7, 21, 30], list(range(len(alpha.times)))):
        moments = [alpha.times[i] for i in picked]
        want = {key: value for key, value in every.items() if key[0] in moments}
        assert alpha.rows_at(panel, moments) == want


HOUR = 3_600_000_000_000


@pytest.mark.parametrize(
    "first",
    [
        -(2**63),  # the first nanosecond, which is not a whole microsecond
        (2**63 - 1) // 1000 * 1000 - 9 * HOUR,  # ends at the last whole microsecond
        2**63 - 1 - 9 * HOUR,  # ends at the last nanosecond
    ],
)
def test_the_bars_at_the_ends_of_the_nanosecond_range_are_read(first: int) -> None:
    """At either end of the nanosecond range, ``rows_at`` and ``at`` give what reading all
    the rows of the same run gives at a bar, a refused slice included. The datetime of the
    first nanosecond is the start of its microsecond, before the range: a slice ending there is
    refused as outside the range."""
    from vector_trading.host import load_source

    panel = hourly_panel(first)
    (spec,) = load_source(SMA.replace("20)", "3)"), "<test>")
    alpha = check_service._Alpha(spec, panel, None)
    every = {(when, symbol): value for when, symbol, value in alpha.rows(panel)}
    assert len(every) == 10
    assert alpha.rows_at(panel, alpha.times) == every

    def by_all_rows(moment: datetime) -> dict[str, float | None]:
        sliced = alpha.rows(panel.slice_time(end=moment))
        return {symbol: value for when, symbol, value in sliced if when == moment}

    def outcome(read: Callable[[], Any]) -> Any:
        try:
            return read()
        except DataError as exc:  # a slice that ends before its first bar holds none
            return str(exc)
        except ConfigError as exc:
            return str(exc)

    for last, moment in enumerate(alpha.times):
        want = outcome(partial(by_all_rows, moment))
        assert outcome(partial(alpha.at, None, last)) == want
    refused = "outside the range of UTC nanoseconds"
    assert (refused in outcome(partial(by_all_rows, alpha.times[0]))) == (first == -(2**63))


def hourly_panel(first: int) -> Any:
    """Ten hourly bars of one symbol, the first ending ``first`` nanoseconds after the epoch."""
    from vector_trading import _core

    close = [100.0 + i for i in range(10)]
    return _core._panel_from_columns(
        {
            "datetime": [first + i * HOUR for i in range(10)],
            "symbol": ["A"] * 10,
            "open": close,
            "high": [c + 1.0 for c in close],
            "low": [c - 1.0 for c in close],
            "close": close,
            "volume": [10.0] * 10,
        },
        interval="1h",
    )


@pytest.mark.parametrize(
    "moment",
    [
        datetime(1, 1, 1, tzinfo=UTC),
        datetime(1677, 9, 21, 0, 12, 43, 145224, tzinfo=UTC),  # the first nanosecond's microsecond
        datetime(2262, 4, 11, 23, 47, 16, 854776, tzinfo=UTC),  # after the last nanosecond
        datetime(9999, 12, 31, 23, 59, 59, 999999, tzinfo=UTC),
    ],
)
def test_a_datetime_outside_the_nanosecond_range_is_a_config_error(moment: datetime) -> None:
    panel = hourly_panel(0)
    for bound in ("start", "end"):
        with pytest.raises(ConfigError, match="outside the range of UTC nanoseconds"):
            panel.slice_time(**{bound: moment})


def test_the_datetimes_at_the_ends_of_the_nanosecond_range_are_read() -> None:
    first = datetime(1677, 9, 21, 0, 12, 43, 145225, tzinfo=UTC)
    last = datetime(2262, 4, 11, 23, 47, 16, 854775, tzinfo=UTC)
    panel = hourly_panel(0)
    assert len(panel.slice_time(start=first, end=last)) == 10
    with pytest.raises(DataError):
        panel.slice_time(end=first)
    with pytest.raises(DataError):
        panel.slice_time(start=last)


@pytest.mark.parametrize(
    "check",
    [{"samples": 5, "lookback": False}, {"samples": 40}, {"full": True}],
    ids=["few", "lookback", "full"],
)
@pytest.mark.parametrize(("source", "alpha"), [(SMA, "sma_ratio"), (LEAKY, "leaky")])
def test_a_check_on_a_given_panel_reports_as_one_that_loads_it(
    settings: Settings, source: str, alpha: str, check: dict[str, Any]
) -> None:
    request = {"alpha": alpha, "source": source, "dataset": "sample_panel", "check": check}
    if check.get("full"):
        request["range"] = {"to": stamp(bar_times(settings)[FULL_BARS - 1])}
    loaded = check_service.run_check(settings, request).to_dict()
    panel, _ = window_service.load_window(settings, "sample_panel", request)
    fingerprint = data_service.dataset_info(settings, "sample_panel")["fingerprint"]
    with check_service.loaded_window(panel, fingerprint):
        given = check_service.run_check(settings, request).to_dict()
    for report in (loaded, given):
        report.pop("alpha_eval_seconds")
    assert given == loaded
    bars = FULL_BARS if check.get("full") else check["samples"] + 1  # and the last bar
    assert loaded["prefix_bars_tested"] == bars
    assert loaded["prefix_status"] == ("PASS" if alpha == "sma_ratio" else "FAIL")


def test_a_given_window_is_used_only_inside_its_block(settings: Settings) -> None:
    request = {"alpha": "sma_ratio", "source": SMA, "dataset": "sample_panel"}
    real = data_service.dataset_info(settings, "sample_panel")["fingerprint"]
    panel, _ = window_service.load_window(settings, "sample_panel", request)
    with check_service.loaded_window(panel, "given"):
        inside = check_service.run_check(settings, request)
        second = check_service.run_check(settings, request)
    after = check_service.run_check(settings, request)
    assert inside.data_fingerprint == "given"
    assert second.data_fingerprint == real
    assert after.data_fingerprint == real


def test_a_window_no_check_read_is_dropped_with_its_block(settings: Settings) -> None:
    request = {"alpha": "sma_ratio", "source": SMA, "dataset": "sample_panel"}
    real = data_service.dataset_info(settings, "sample_panel")["fingerprint"]
    panel, _ = window_service.load_window(settings, "sample_panel", request)
    refused = {**request, "check": {"samples": 0}}  # refused before the window is read
    with pytest.raises(ConfigError), check_service.loaded_window(panel, "given"):
        check_service.run_check(settings, refused)
    assert check_service.run_check(settings, request).data_fingerprint == real
