"""The public Python API of ``vector_trading`` (Spec 03 section 8).

The package exports exactly the names of Spec 03 section 8, and each function is a thin layer over
the services. Every function runs once on the sample panel in a temporary home; nothing reaches
the network. The functions that read files, write files or run the engine refuse to run while
alpha code is on the stack.
"""

from __future__ import annotations

import os
import subprocess
import sys
import types
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import polars as pl
import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

import vector_trading
from vector_trading import _core
from vector_trading.errors import ConfigError, DataError, StoreError
from vector_trading.host import registry
from vector_trading.host.import_check import import_problems
from vector_trading.services import backtest as backtest_service
from vector_trading.services import check as check_service
from vector_trading.services import compare as compare_service
from vector_trading.services import data as data_service
from vector_trading.services import optimize as optimize_service
from vector_trading.services import snapshot_api
from vector_trading.services.optimize_config import OptimizeConfig
from vector_trading.services.settings import load_settings
from vector_trading.services.store import Store

#: Spec 03 section 8, in the order of its table.
SPEC_03_SECTION_8 = [
    "DataFrame",
    "Series",
    "ta",
    "register_alpha",
    "register_ta",
    "get_alpha",
    "list_alphas",
    "discover_alphas",
    "combine_alphas",
    "target_context",
    "load_data",
    "get_profile",
    "list_profiles",
    "load_profile_file",
    "MarketProfile",
    "RiskConfig",
    "BacktestConfig",
    "backtest",
    "backtest_book",  # Spec 10 section 13.2
    "compare",
    "check_alpha",
    "optimize",
    "BacktestEngine",
    "BacktestResult",
    "ComparisonResult",
    "CheckReport",
    "OptimizationResult",
    "SnapshotStore",
    "RunRecord",  # Spec 12 section 5.4
    "StepRecord",
    "Page",
    "errors",
    "__version__",
]

#: Exported before Spec 03 section 8 was built; no longer public.
REMOVED = ["CancelToken", "evaluate", "load_file", "simulate"]

#: The names that refuse to run from alpha code, and a call of each.
GUARDED = {
    "load_data": "load_data('x.parquet')",
    "get_profile": "get_profile('binance_spot')",
    "list_profiles": "list_profiles()",
    "load_profile_file": "load_profile_file('x.yaml')",
    "backtest": "backtest(df, 'trend')",
    "backtest_book": "backtest_book({})",
    "compare": "compare(df, 'trend')",
    "check_alpha": "check_alpha(df, 'trend')",
    "optimize": "optimize(df, 'trend', {'window': [5]})",
    "BacktestEngine": "BacktestEngine()",
    "SnapshotStore": "SnapshotStore('x.sqlite')",
}

REPO = Path(__file__).resolve().parents[2]
BARS = 300
HEADER = "from vector_trading import DataFrame, Series, register_alpha, ta\n\n"
TREND = HEADER + (
    "@register_alpha(name='trend')\n"
    "def trend(df: DataFrame, window: int = 20) -> Series:\n"
    "    return (df['close'] > ta.ts_sma(df['close'], window)) * 1.0\n"
)
FADE = HEADER + (
    "@register_alpha(name='fade')\n"
    "def fade(df: DataFrame) -> Series:\n"
    "    return ta.cs_rank(df['close'].pct_change(5) * -1.0)\n"
)
# Weighs symbols by the number of rows it is given, which grows with the later bars.
LEAKY = HEADER + (
    "def rows_seen(x: Series) -> Series:\n"
    "    return x * 0.0 + float(len(x))\n\n"
    "if 'ts_rows_seen_api' not in ta.CUSTOM:\n"
    "    ta.register_ta('ts_rows_seen_api')(rows_seen)\n\n"
    "@register_alpha(name='leaky')\n"
    "def leaky(df: DataFrame) -> Series:\n"
    "    return df['close'] - ta.ts_rows_seen_api(df['close'])\n"
)
PROFILE = "market_id: api_test_spot\nextends: binance_spot\ntaker_fee_bps: 25.0\n"


def _env(home: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
    env["HOME"] = str(home)
    return env


def _python(code: str, home: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        env=_env(home),
        cwd=home,
        check=False,
        timeout=120,
    )


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A temporary ``VT_HOME`` with the sample panel and three alpha files."""
    for name in list(os.environ):
        if name.startswith("VT_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("VT_HOME", str(tmp_path))
    settings = load_settings()
    data_service.generate_sample(settings, symbols=3, bars_per_symbol=BARS)
    settings.alphas_dir.mkdir(parents=True)
    for name, source in (("trend", TREND), ("fade", FADE), ("leaky", LEAKY)):
        (settings.alphas_dir / f"{name}.py").write_text(source)
    registry.clear()
    yield tmp_path
    registry.clear()


@pytest.fixture
def panel(home: Path) -> Any:
    return vector_trading.load_data(home / "data" / "sample_panel.parquet")


def _service_backtest(home: Path, **request: Any) -> dict[str, Any]:
    settings = load_settings()
    request = {"alpha": "trend", "dataset": "sample_panel", "save": False, **request}
    return backtest_service.run_backtest(settings, None, request)  # type: ignore[arg-type]


# -- the list of names ----------------------------------------------------------------------------


def test_all_is_the_spec_03_section_8_list() -> None:
    assert len(set(vector_trading.__all__)) == len(vector_trading.__all__)
    assert sorted(vector_trading.__all__) == sorted(SPEC_03_SECTION_8)


@pytest.mark.parametrize("name", SPEC_03_SECTION_8)
def test_every_listed_name_resolves(name: str) -> None:
    assert getattr(vector_trading, name) is not None
    assert name in dir(vector_trading)


@pytest.mark.parametrize("name", REMOVED)
def test_the_old_names_are_gone(name: str) -> None:
    assert not hasattr(vector_trading, name)
    with pytest.raises(ImportError):
        exec(f"from vector_trading import {name}", {})  # noqa: S102 - the import is the test


def test_no_other_public_name() -> None:
    public = {
        name
        for name in dir(vector_trading)
        if not name.startswith("_")
        and not isinstance(getattr(vector_trading, name), types.ModuleType)
    }
    assert public <= set(SPEC_03_SECTION_8)


def test_the_classes_are_the_service_classes() -> None:
    assert vector_trading.CheckReport is check_service.CheckReport
    assert vector_trading.BacktestResult is _core.BacktestResult
    assert issubclass(vector_trading.SnapshotStore, snapshot_api.SnapshotStore)
    assert vector_trading.RunRecord is snapshot_api.RunRecord
    assert vector_trading.StepRecord is snapshot_api.StepRecord
    assert vector_trading.Page is snapshot_api.Page


# -- import cost and cycles -----------------------------------------------------------------------


def test_import_loads_no_service(tmp_path: Path) -> None:
    heavy = ["polars", "yaml", "sqlite3", "vector_trading.api", "vector_trading.services"]
    done = _python(
        f"import sys, vector_trading\nprint([m for m in {heavy!r} if m in sys.modules])",
        tmp_path,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "[]"
    assert list(tmp_path.iterdir()) == []


def test_import_loads_neither_the_engine_nor_the_alpha_host(tmp_path: Path) -> None:
    """Every name loads on first use (BACK-01): a bare import loads only the version, and lists
    every name of ``__all__`` in ``dir()`` before any is used."""
    code = (
        "import json, sys, vector_trading\n"
        "mods = ['vector_trading._core', 'vector_trading.host', 'vector_trading.ta',"
        " 'vector_trading.errors']\n"
        "listed = sorted(set(vector_trading.__all__) - set(dir(vector_trading)))\n"
        "print(json.dumps([[m for m in mods if m in sys.modules], listed]))"
    )
    done = _python(code, tmp_path)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "[[], []]"


def test_each_name_is_the_object_of_its_own_module() -> None:
    from vector_trading import errors, host, ta
    from vector_trading.host.combine import combine_alphas

    assert vector_trading.Series is _core.Series
    assert vector_trading.target_context is _core.target_context
    assert vector_trading.register_alpha is host.register_alpha
    assert vector_trading.register_ta is ta.register_ta
    assert vector_trading.combine_alphas is combine_alphas
    assert vector_trading.ta is ta
    assert vector_trading.errors is errors
    with pytest.raises(AttributeError):
        vector_trading.no_such_name  # noqa: B018 - the lookup is the test


@pytest.mark.parametrize("name", SPEC_03_SECTION_8)
def test_each_name_imports_first_in_a_fresh_interpreter(name: str, tmp_path: Path) -> None:
    done = _python(f"from vector_trading import {name}\nprint({name} is not None)", tmp_path)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "True"


# -- data and profiles ----------------------------------------------------------------------------


def test_load_data_returns_the_validated_panel(home: Path) -> None:
    df = vector_trading.load_data(home / "data" / "sample_panel.parquet", profile="binance_spot")
    assert isinstance(df, vector_trading.DataFrame)
    assert df.shape == (3 * BARS, 7)
    assert sorted(df.symbols) == ["BTCUSDT", "ETHUSDT", "SOLUSDT"]
    assert df.interval == "60m"


def test_load_data_reads_csv_outside_the_home(home: Path, tmp_path_factory: Any) -> None:
    frame = data_service.read_frame(load_settings(), "sample_panel")
    elsewhere = tmp_path_factory.mktemp("elsewhere") / "panel.csv"
    frame.with_columns(pl.col("datetime").dt.strftime("%Y-%m-%dT%H:%M:%SZ")).write_csv(elsewhere)
    assert vector_trading.load_data(str(elsewhere)).shape == (3 * BARS, 7)


def test_load_data_refuses_a_bad_panel_and_another_suffix(home: Path) -> None:
    bad = home / "bad.csv"
    bad.write_text("datetime,symbol,close\n2024-01-01T00:00:00Z,A,1.0\n")
    with pytest.raises(DataError, match="volume"):
        vector_trading.load_data(bad)
    with pytest.raises(ConfigError, match=r"\.parquet or \.csv"):
        vector_trading.load_data(home / "panel.txt")


def test_profiles(home: Path, tmp_path_factory: Any) -> None:
    spot = vector_trading.get_profile("binance_spot")
    assert isinstance(spot, vector_trading.MarketProfile)
    assert spot.market_id == "binance_spot"
    rows = {row["id"]: row for row in vector_trading.list_profiles()}
    assert rows["binance_spot"]["valid"] is True
    assert rows["binance_spot"]["profile"] == spot.to_dict()
    outside = tmp_path_factory.mktemp("profiles") / "mine.yaml"
    outside.write_text(PROFILE)
    mine = vector_trading.load_profile_file(outside)
    assert mine.market_id == "api_test_spot"
    assert mine.taker_fee_bps == 25.0
    assert mine.currency == spot.currency
    with pytest.raises(ConfigError, match="outside the profiles directory"):
        vector_trading.get_profile(str(outside))


# -- runs -----------------------------------------------------------------------------------------


def test_backtest_returns_the_result_of_the_service_run(home: Path, panel: Any) -> None:
    result = vector_trading.backtest(
        panel,
        "trend",
        params={"window": 10},
        config=vector_trading.BacktestConfig(initial_cash=20_000),
        risk=vector_trading.RiskConfig(max_asset_weight=0.5),
    )
    assert isinstance(result, vector_trading.BacktestResult)
    assert result.alpha_name == "trend"
    assert result.params == {"window": 10}
    assert result.config.initial_cash == 20_000
    assert len(result.equity["datetime"]) == BARS
    assert result.metrics["trades"] > 0
    direct = _service_backtest(
        home,
        params={"window": 10},
        config={"initial_cash": 20_000},
        risk={"max_asset_weight": 0.5},
    )
    assert result.metrics == direct["metrics"]
    assert not (home / "data" / "vt.sqlite").exists()


def test_backtest_engine_runs_the_same_backtest(home: Path, panel: Any) -> None:
    by_function = vector_trading.backtest(panel, "trend")
    engine = vector_trading.BacktestEngine(profile=vector_trading.get_profile("binance_spot"))
    by_engine = engine.run(panel, registry.get_alpha("trend"))
    assert by_engine.metrics == by_function.metrics


def test_backtest_takes_a_blend_and_refuses_a_plain_callable(home: Path, panel: Any) -> None:
    blend = vector_trading.backtest(panel, {"trend": 0.5, "fade": 0.5})
    assert blend.alpha_name == "combo(fade=0.5,trend=0.5)"
    with pytest.raises(ConfigError, match="registered alpha name"):
        vector_trading.backtest(panel, lambda df: df["close"] * 0.0)


def test_backtest_refuses_data_that_is_not_a_panel(home: Path) -> None:
    with pytest.raises(ConfigError, match="load_data"):
        vector_trading.backtest("sample_panel", "trend")


def test_compare_holds_three_results(home: Path, panel: Any) -> None:
    risk = {"max_asset_weight": 0.2}
    found = vector_trading.compare(panel, "trend", risk=risk)
    assert isinstance(found, vector_trading.ComparisonResult)
    assert found.benchmark_name == "equal_weight"
    for result in (found.raw, found.managed, found.benchmark):
        assert isinstance(result, vector_trading.BacktestResult)
    settings = load_settings()
    service = compare_service.compare_backtest(
        settings, {"alpha": "trend", "dataset": "sample_panel", "risk": risk}
    )
    assert found.managed.metrics == service["variants"]["managed"]["metrics"]
    assert found.raw.metrics == service["variants"]["raw"]["metrics"]
    table = found.table()
    assert "sharpe_ratio" in table
    assert table.splitlines()[0].split() == ["metric", "raw", "managed", "benchmark"]
    assert all(line == line.rstrip() for line in table.splitlines())


def test_check_alpha_reports_the_prefix_test(home: Path, panel: Any) -> None:
    report = vector_trading.check_alpha(panel, "trend", samples=5, lookback=False)
    assert isinstance(report, vector_trading.CheckReport)
    assert report.prefix_status == "PASS"
    assert report.ok()
    leaky = vector_trading.check_alpha(panel, "leaky", samples=5, lookback=False)
    assert leaky.prefix_status == "FAIL"
    assert not leaky.ok()


def test_optimize_returns_the_ranked_steps(home: Path, panel: Any) -> None:
    found = vector_trading.optimize(
        panel, "trend", {"window": [5, 10, 20]}, objective="total_return", min_trades=1
    )
    assert isinstance(found, vector_trading.OptimizationResult)
    assert sorted(step["params"]["window"] for step in found.steps) == [5, 10, 20]
    assert [step["rank"] for step in found.steps] == [1, 2, 3]
    assert found.best is not None
    assert found.best["params"]["window"] in (5, 10, 20)
    assert found.overfit["combinations"] == 3
    assert "rank_correlation" in found.overfit
    lines = found.ranking_table().splitlines()
    assert lines[0].split()[:2] == ["rank", "window"]
    assert len(lines) == 4
    assert found.to_dict()["best"] == found.best
    assert not (home / "data" / "vt.sqlite").exists()


def _windows(found: Any) -> list[int]:
    return sorted(step["params"]["window"] for step in found.steps)


def test_optimize_takes_a_callable_constraint(home: Path, panel: Any) -> None:
    found = vector_trading.optimize(
        panel,
        "trend",
        {"window": [5, 10, 20]},
        constraint=lambda params: params["window"] != 10,
        min_trades=1,
    )
    assert _windows(found) == [5, 20]
    assert found.overfit["combinations"] == 2


def test_optimize_takes_a_text_constraint(home: Path, panel: Any) -> None:
    found = vector_trading.optimize(
        panel, "trend", {"window": [5, 10, 20]}, constraint="window >= 10", min_trades=1
    )
    assert _windows(found) == [10, 20]


def test_optimize_takes_an_optimize_config(home: Path, panel: Any) -> None:
    search = OptimizeConfig(
        grid={"window": [5, 10, 20]},
        constraint="window >= 10",
        objective="total_return",
        min_trades=1,
    )
    found = vector_trading.optimize(panel, "trend", search)
    both = vector_trading.optimize(
        panel, "trend", search, constraint=lambda params: params["window"] < 20
    )
    assert _windows(found) == [10, 20]
    assert found.objective == "total_return"
    assert _windows(both) == [10]
    assert OptimizeConfig.from_dict(search.to_dict()) == search


def test_optimize_refuses_an_option_given_twice(home: Path, panel: Any) -> None:
    search = OptimizeConfig(grid={"window": [5, 10]})
    with pytest.raises(ConfigError, match="objective, min_trades in the OptimizeConfig"):
        vector_trading.optimize(panel, "trend", search, objective="cagr", min_trades=1)
    with pytest.raises(ConfigError, match="constraint in the OptimizeConfig"):
        vector_trading.optimize(panel, "trend", search, constraint="window > 5")


def test_optimize_refuses_a_constraint_that_is_neither_text_nor_callable(
    home: Path, panel: Any
) -> None:
    with pytest.raises(ConfigError, match="text or a callable, got int"):
        vector_trading.optimize(panel, "trend", {"window": [5]}, constraint=5)  # type: ignore[arg-type]


def test_snapshot_store_opens_a_run_database(tmp_path: Path) -> None:
    with vector_trading.SnapshotStore(tmp_path / "runs.sqlite") as store:
        found = store.list_runs()
    assert found == vector_trading.Page([], 1, 20, 0)
    assert found.pages == 0


@pytest.fixture
def stored(home: Path) -> dict[str, str]:
    """Two backtests and an optimization of ``trend``, stored in the home's run database."""
    settings = load_settings()
    store = Store(settings.db_path)
    ids: dict[str, str] = {}
    try:
        for window in (5, 10):
            request = {"alpha": "trend", "dataset": "sample_panel", "params": {"window": window}}
            ids[f"backtest{window}"] = backtest_service.run_backtest(settings, store, request)[
                "run_id"
            ]
        request = {
            "alpha": "trend",
            "dataset": "sample_panel",
            "grid": {"window": [5, 10, 20]},
            "min_trades": 1,
        }
        ids["optimization"] = optimize_service.run_optimization(settings, store, request)["run_id"]
    finally:
        store.close()
    return ids


def test_snapshot_store_lists_runs_as_records_on_pages(stored: dict[str, str]) -> None:
    with vector_trading.SnapshotStore(load_settings().db_path) as store:
        every = store.list_runs()
        backtests = store.list_runs(kind="backtest", page_size=1)
        second = store.list_runs(kind="backtest", page=2, page_size=1)
        later = store.list_runs(since=datetime.now(UTC) + timedelta(days=1))
        today = store.list_runs(alpha="trend", since=datetime.now(UTC).date())
    assert every.total == 3
    assert {run.id for run in every.items} == set(stored.values())
    assert all(isinstance(run, vector_trading.RunRecord) for run in every.items)
    assert (backtests.total, backtests.page, backtests.page_size, backtests.pages) == (2, 1, 1, 2)
    assert {backtests.items[0].id, second.items[0].id} == {
        stored["backtest5"],
        stored["backtest10"],
    }
    assert later.total == 0
    assert today.total == 3


def test_snapshot_store_reads_one_run_by_a_prefix(stored: dict[str, str]) -> None:
    run_id = stored["backtest5"]
    with vector_trading.SnapshotStore(load_settings().db_path) as store:
        run = store.get_run(run_id[:8])
        with pytest.raises(StoreError, match="not found"):
            store.get_run("ffffffffffffffff")
    assert run.id == run_id
    assert (run.kind, run.state, run.alpha, run.dataset) == (
        "backtest",
        "succeeded",
        "trend",
        "sample_panel",
    )
    assert run.request["params"] == {"window": 5}
    assert run.metrics is not None and "sharpe_ratio" in run.metrics
    assert run.to_dict()["id"] == run_id


def test_snapshot_store_finds_a_run_by_its_config_hash(stored: dict[str, str]) -> None:
    with vector_trading.SnapshotStore(load_settings().db_path) as store:
        hashes = {name: store.get_run(run_id).config_hash for name, run_id in stored.items()}
        found = {name: store.find_by_config_hash(str(h)) for name, h in hashes.items()}
        missing = store.find_by_config_hash("0" * 64)
    assert found == stored
    assert missing is None


def test_snapshot_store_lists_the_steps_of_an_optimization(stored: dict[str, str]) -> None:
    run_id = stored["optimization"]
    with vector_trading.SnapshotStore(load_settings().db_path) as store:
        ranked = store.list_steps(run_id)
        by_window = store.list_steps(run_id[:8], order_by="idx", descending=True, page_size=2)
        with pytest.raises(ConfigError, match="not a step column"):
            store.list_steps(run_id, order_by="params; DROP TABLE runs")
        with pytest.raises(StoreError, match="not found"):
            store.list_steps("ffffffffffffffff")
    assert ranked.total == 3
    assert all(isinstance(step, vector_trading.StepRecord) for step in ranked.items)
    assert [step.rank for step in ranked.items] == [1, 2, 3]
    assert sorted(step.params["window"] for step in ranked.items) == [5, 10, 20]
    assert (by_window.total, len(by_window.items)) == (3, 2)
    assert [step.index for step in by_window.items] == [2, 1]
    assert by_window.items[0].params == {"window": 20}


def test_snapshot_store_lists_the_steps_of_a_running_optimization(home: Path) -> None:
    settings = load_settings()
    store = Store(settings.db_path)
    try:
        store.create_run("a1b2c3d4e5f60718", "optimization", {"objective": "cagr"})
        for index, value in enumerate((0.1, 0.3)):
            step = {
                "index": index,
                "params": {"window": 5 * (index + 1)},
                "eligible": True,
                "train_metrics": {"cagr": value, "trades": 4},
            }
            row = optimize_service.step_row(step, f"hash{index}", f'{{"window": {index}}}', 0.1)
            store.add_step("a1b2c3d4e5f60718", row)
    finally:
        store.close()
    with vector_trading.SnapshotStore(settings.db_path) as snapshots:
        found = snapshots.list_steps("a1b2c3d4e5f60718", order_by="train", descending=True)
    assert found.total == 2
    assert [(step.index, step.train, step.rank) for step in found.items] == [
        (1, 0.3, None),
        (0, 0.1, None),
    ]


# -- alpha code cannot call them ------------------------------------------------------------------


def _bypass_the_import_check(monkeypatch: pytest.MonkeyPatch) -> None:
    """Load as if the import check missed the route (Spec 11 section 4.1 refuses these names),
    so the run-time refusal is what the test sees."""
    monkeypatch.setattr(registry, "check_imports", lambda source, filename="": None)


def _alpha_calling(call: str, at_import: bool) -> str:
    names = "DataFrame, Series, register_alpha, " + call.split("(")[0]
    body = f"    {call}\n    return df['close'] * 0.0\n"
    top = f"{call}\n" if at_import else ""
    return (
        f"from vector_trading import {names}\n\n{top}"
        "@register_alpha(name='caller')\n"
        f"def caller(df: DataFrame) -> Series:\n{body}"
    )


@pytest.mark.parametrize("name", sorted(GUARDED))
def test_alpha_code_cannot_call_at_import(
    name: str, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _alpha_calling(GUARDED[name].replace("df", "None"), at_import=True)
    assert import_problems(source)  # outside the alpha surface (Spec 11 section 4.1)
    _bypass_the_import_check(monkeypatch)  # a static route the check missed: the call stops it
    with pytest.raises(ConfigError, match="alpha code"):
        registry.load_source(source, "<caller>")


@pytest.mark.parametrize("name", sorted(GUARDED))
def test_alpha_code_cannot_call_while_it_runs(
    name: str, home: Path, panel: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.host import evaluate

    source = _alpha_calling(GUARDED[name], at_import=False)
    assert import_problems(source)  # outside the alpha surface (Spec 11 section 4.1)
    _bypass_the_import_check(monkeypatch)
    (spec,) = registry.load_source(source, "<caller>")
    with pytest.raises(ConfigError, match="alpha code"):
        evaluate(spec, panel)


def test_an_alpha_imports_only_the_alpha_surface(home: Path, panel: Any) -> None:
    from vector_trading.host import evaluate

    star = "from vector_trading import *\n\n" + TREND.split("\n\n", 1)[1]
    assert import_problems(star)  # the star import reaches past the surface (issue 475)
    surface = "from vector_trading import DataFrame, Series, register_alpha, ta\n\n"
    source = surface + TREND.split("\n\n", 1)[1]
    assert import_problems(source) == []
    (spec,) = registry.load_source(source, "<surface>")
    assert len(evaluate(spec, panel)) == 3 * BARS


def test_load_data_from_alpha_code_reads_no_file(
    home: Path, panel: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.host import evaluate

    _bypass_the_import_check(monkeypatch)
    target = home / "missing.parquet"
    (spec,) = registry.load_source(
        _alpha_calling(f"load_data({str(target)!r})", at_import=False), "<caller>"
    )
    with pytest.raises(ConfigError, match="alpha code") as caught:
        evaluate(spec, panel)
    assert "not found" not in str(caught.value)
    assert str(target) not in str(caught.value)
