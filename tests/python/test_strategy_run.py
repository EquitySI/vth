"""A saved strategy version run as one backtest or one paper session (Spec 40 sections 6, 8.2
and 10.1): netting, contributions and the residual, determinism and the commands."""

from __future__ import annotations

import json
import shutil
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from test_strategy_fit import alone, make_home, small_request
from typer.testing import CliRunner

from vector_trading import _core
from vector_trading.cli.main import app
from vector_trading.errors import CancelledError, ConfigError, PaperError
from vector_trading.host import registry
from vector_trading.services import backtest as backtest_service
from vector_trading.services import paper, strategy_run
from vector_trading.services.settings import load_settings
from vector_trading.services.store import Store
from vector_trading.services.strategies import evidence, versions
from vector_trading.services.strategies.errors import StrategyGate
from vector_trading.services.strategies.fit import Job, run_fit
from vector_trading.services.strategies.reproduce import reproduce

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def clean_registry() -> Iterator[None]:
    alone()
    yield
    registry.clear()


# ------------------------------------------------------------------------- netting, by itself


def test_two_members_on_one_symbol_net_to_one_target() -> None:
    targets = {"long": {"X": 0.6}, "short": {"X": -0.4}}

    assert strategy_run.net(targets) == {"X": pytest.approx(0.2)}


def test_contributions_are_the_targets_times_the_next_close() -> None:
    sums = strategy_run.Contributions(1000.0, ["long", "short"])

    sums.decide({"X": 100.0}, 1000.0, {"long": {"X": 0.6}, "short": {"X": -0.4}})
    sums.settle({"Y": 1.0})  # another symbol's bar settles nothing of X
    sums.settle({"X": 110.0})
    sums.settle({"X": 220.0})  # the decision is counted once

    assert sums.total == {"long": pytest.approx(0.06), "short": pytest.approx(-0.04)}


def test_the_residual_is_what_the_contributions_leave_of_the_total() -> None:
    weights = {"long": 0.6, "short": 0.4}

    found, residual = strategy_run.rows(weights, {"long": 0.06, "short": -0.04}, 0.015)

    assert [(m["alpha"], m["weight"], m["contribution"]) for m in found] == [
        ("long", 0.6, 0.06),
        ("short", 0.4, -0.04),
    ]
    assert residual == pytest.approx(-0.005)
    before, none = strategy_run.rows(weights, None, None)
    assert [m["contribution"] for m in before] == [None, None] and none is None


# ------------------------------------------------------------------------------ a saved version


@pytest.fixture(scope="module")
def template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A home with version 1 of ``blend`` saved from a fit of the test alphas and reproduced."""
    registry.clear()
    root = tmp_path_factory.mktemp("run")
    settings, store = make_home(root)
    fit = run_fit(settings, store, Job(small_request(end="2024-08-20")))
    versions.save(settings, store, fit["run"], "blend", "", "terminal:t")
    registry.clear()
    assert reproduce(settings, store, "blend@1")["reproduced"]["ok"] is True
    store.close()
    registry.clear()
    return root


@pytest.fixture
def saved(template: Path, tmp_path: Path) -> Iterator[tuple[Any, Store]]:
    home = tmp_path / "home"
    shutil.copytree(template, home)
    settings = load_settings({"VT_HOME": str(home)})
    store = Store(settings.db_path)
    yield settings, store
    store.close()


def _facts(result: dict[str, Any]) -> dict[str, Any]:
    keys = ("metrics", "members", "residual", "equity_curve", "trades_count", "period", "events")
    return {key: result[key] for key in keys}


def test_a_backtest_of_a_version_adds_up_and_repeats(saved: tuple[Any, Store]) -> None:
    settings, store = saved
    request = {"strategy": "blend@1", "range": {"from": "2024-05-01", "to": "2024-08-31"}}

    first = backtest_service.run_backtest(settings, store, dict(request))
    registry.clear()
    again = backtest_service.run_backtest(settings, store, dict(request))

    assert first["alpha"] == first["alpha_name"] == "blend@1" and first["dataset"] == "daily"
    assert first["strategy"] == {"name": "blend", "version": 1}
    pinned = versions.row_of(settings, "blend@1")["pins"]["members"]
    assert {m["alpha"]: m["weight"] for m in first["members"]} == {
        m["alpha"]: m["weight"] for m in pinned
    }
    parts = sum(m["contribution"] for m in first["members"])
    assert any(m["contribution"] for m in first["members"])
    assert parts + first["residual"] == pytest.approx(first["metrics"]["total_return"], abs=1e-12)
    assert first["trades_count"] > 0
    assert _facts(first) == _facts(again)
    # One set of orders per bar: never two orders of one symbol at one time.
    trades = store.get_series(first["run_id"], "trades")
    assert trades is not None
    orders = list(zip(trades["datetime"], trades["symbol"], strict=True))
    assert len(orders) == len(set(orders))


def test_a_version_runs_from_its_pins_when_its_files_are_gone(saved: tuple[Any, Store]) -> None:
    settings, store = saved
    before = backtest_service.run_backtest(settings, store, {"strategy": "blend@1"})
    for path in settings.alphas_dir.glob("*.py"):
        path.unlink()
    registry.clear()

    after = backtest_service.run_backtest(settings, store, {"strategy": "blend@1"})

    assert _facts(after) == _facts(before)


@pytest.mark.parametrize(
    "extra",
    [
        {"alpha": "momentum"},
        {"dataset": "other"},
        {"profile": "binance_perp"},
        {"params": {"n": 3}},
        {"risk": {"max_asset_weight": 0.1}},
        {"config": {"slippage_bps": 0.0}},
        {"combine": {"momentum": 1.0}},
    ],
)
def test_a_request_may_not_change_what_a_version_pins(
    saved: tuple[Any, Store], extra: dict[str, Any]
) -> None:
    settings, store = saved

    with pytest.raises(ConfigError, match="blend@1 pins"):
        backtest_service.run_backtest(settings, store, {"strategy": "blend@1", **extra})


def _session(settings: Any, db: Path, **changes: Any) -> dict[str, Any]:
    fields: dict[str, Any] = {"max_order_value": 1e9, "db": db, "strategy": "blend@1", **changes}
    options = paper.PaperOptions(alpha=fields["strategy"], dataset="daily", **fields)
    feed = paper.DatasetFeed(settings, "daily")
    return paper.run_paper(settings, options, feed, _core.CancelToken())


def _rows(db: Path, sql: str) -> list[tuple[Any, ...]]:
    with sqlite3.connect(db) as conn:
        return conn.execute(sql).fetchall()


def test_a_paper_session_of_a_version_keeps_its_members(saved: tuple[Any, Store]) -> None:
    settings, _ = saved
    db = settings.data_dir / "one.sqlite3"

    _session(settings, db)
    status = paper.status(db)

    assert status["session"]["strategy"] == {"name": "blend", "version": 1}
    assert status["session"]["alpha"] == "blend@1"
    names = [m["alpha"] for m in status["members"]]
    parts = sum(m["contribution"] for m in status["members"])
    assert parts + status["residual"] == pytest.approx(status["metrics"]["total_return"])
    # The raw weight of every decision is the net of the members' weighted targets.
    net = _rows(db, "SELECT datetime, symbol, SUM(target) FROM member_targets GROUP BY 1, 2")
    raw = {(d, s): w for d, s, w in _rows(db, "SELECT datetime, symbol, raw_weight FROM decisions")}
    assert net and all(raw[d, s] == pytest.approx(total, abs=1e-12) for d, s, total in net)
    assert {m for (m,) in _rows(db, "SELECT DISTINCT member FROM member_targets")} == set(names)


def test_a_restarted_session_counts_the_same_contributions(saved: tuple[Any, Store]) -> None:
    settings, _ = saved
    whole, halves = settings.data_dir / "whole.sqlite3", settings.data_dir / "halves.sqlite3"
    _session(settings, whole)
    token = _core.CancelToken()
    seen: list[str] = []

    def stop_after_60(kind: str, payload: dict[str, Any]) -> None:
        if kind == "bar":
            seen.append(payload["datetime"])
            if len(seen) == 60:
                token.cancel()

    options = paper.PaperOptions(
        alpha="blend@1", dataset="daily", max_order_value=1e9, db=halves, strategy="blend@1"
    )
    feed = paper.DatasetFeed(settings, "daily")
    with pytest.raises(CancelledError):
        paper.run_paper(settings, options, feed, token, stop_after_60)
    assert _session(settings, halves)["restarted"] is True

    one, two = paper.status(whole), paper.status(halves)
    assert two["members"] == one["members"] and two["residual"] == one["residual"]


def test_another_version_needs_a_new_session(saved: tuple[Any, Store]) -> None:
    settings, store = saved
    db = settings.data_dir / "paper.sqlite3"
    fit_run = versions.row_of(settings, "blend@1")["fit_run"]
    versions.save(settings, store, fit_run, "blend", "", "terminal:t")
    registry.clear()
    assert reproduce(settings, store, "blend@2")["reproduced"]["ok"] is True
    _session(settings, db)

    with pytest.raises(PaperError, match="new-session"):
        _session(settings, db, strategy="blend@2")
    with pytest.raises(ConfigError, match="raise --buffer-bars"):
        _session(settings, settings.data_dir / "small.sqlite3", buffer_bars=3)


def test_a_paper_session_needs_a_version_reproduced_on_this_engine(
    saved: tuple[Any, Store], monkeypatch: pytest.MonkeyPatch
) -> None:
    settings, store = saved
    fit_run = versions.row_of(settings, "blend@1")["fit_run"]
    versions.save(settings, store, fit_run, "blend", "", "terminal:t")
    db = settings.data_dir / "paper.sqlite3"

    with pytest.raises(StrategyGate, match="never reproduced") as never:
        _session(settings, db, strategy="blend@2")
    assert never.value.problems[0]["field"] == "reproducible"
    monkeypatch.setattr("vector_trading.__version__", "0.0.0-other")
    with pytest.raises(StrategyGate, match=r"today's engine is 0\.0\.0-other"):
        _session(settings, db)
    assert not db.exists()


def test_a_paper_start_shows_the_three_blocks_and_every_warning(
    saved: tuple[Any, Store],
) -> None:
    settings, _ = saved
    pins = versions.row_of(settings, "blend@1")["pins"]

    shown = evidence.before_paper(settings, "blend@1")

    assert shown["strategy"] == {"name": "blend", "version": 1}
    assert shown["reproducible"].startswith("reproduced on engine")
    assert list(shown["metrics"]) == ["out_of_sample", "in_sample", "equal_weight"]
    assert shown["metrics"] == {key: pins["metrics"][key] for key in shown["metrics"]}
    assert shown["warnings"] == pins["warnings"]


def test_a_state_file_from_before_versions_still_opens(tmp_path: Path) -> None:
    db = tmp_path / "old.sqlite3"
    with sqlite3.connect(db) as conn:
        conn.execute(
            "CREATE TABLE sessions (id TEXT PRIMARY KEY, started_at TEXT, alpha TEXT, params TEXT,"
            " profile TEXT, feed TEXT, interval TEXT, config TEXT, risk TEXT,"
            " max_order_value REAL, max_orders_per_bar INTEGER)"
        )
        conn.execute(
            "INSERT INTO sessions VALUES ('p_old', '2024-01-01T00:00:00Z', 'a', '{}', 'p', 'f',"
            " '1d', '{}', '{}', 1.0, 1)"
        )

    status = paper.status(db)

    assert status["session"]["strategy"] is None and status["session"]["alpha"] == "a"
    assert status["members"] == [] and status["residual"] is None
    assert paper.version_sessions(db) == []


# -------------------------------------------------------------------------------- the commands

SAMPLES = ("demo_momentum", "sample_momentum")
REQUEST = {
    "dataset": "daily",
    "profile": "binance_spot",
    "end": "2024-10-31",
    "candidates": [{"alpha": name} for name in SAMPLES],
    "correlation": {"threshold": 0.99, "window_days": 90, "min_days": 30},
    "weights": {"method": "equal", "cap": 1.0},
    "walk_forward": {"window_days": 90, "step_days": 30},
    "holdout_months": 2,
}


def test_cli_a_version_in_a_backtest_and_a_paper_session(tmp_path: Path) -> None:
    (tmp_path / "alphas").mkdir()
    for name in SAMPLES:
        shutil.copy(ROOT / "alphas" / f"{name}.py", tmp_path / "alphas" / f"{name}.py")
    runner = CliRunner()

    def pbt(*args: str) -> Any:
        return runner.invoke(app, [*args, "--home", str(tmp_path)])

    def ok(*args: str) -> dict[str, Any]:
        done = pbt(*args, "--json")
        assert done.exit_code == 0, done.stdout + done.stderr
        data: dict[str, Any] = json.loads(done.stdout)["data"]
        return data

    ok("data", "sample", "daily", "--bars", "320", "--symbols", "6", "--interval", "1d")
    fit = ok("strategies", "fit", "--request-json", json.dumps(REQUEST))
    ok("strategies", "save", fit["run"], "--name", "pair")

    period = ("--from", "2024-06-01", "--to", "2024-09-30")
    run = ok("backtest", "--strategy", "pair@1", *period)
    assert run["strategy"] == {"name": "pair", "version": 1}
    assert sorted(m["alpha"] for m in run["members"]) == sorted(SAMPLES)
    assert run["period"]["start"] >= "2024-06-01" and run["period"]["end"] == "2024-10-01T00:00:00Z"
    assert ok("runs", "show", run["run_id"])["run"]["alpha"] == "pair@1"
    text = pbt("backtest", "--strategy", "pair@1", *period).stdout
    assert "netting, costs and limits" in text

    start = ("paper", "start", "--strategy", "pair@1", "--feed", "dataset:daily")
    limit = ("--max-order-value", "1000000", "--quiet")
    refused = pbt(*start, *limit, "--json")
    assert refused.exit_code == 1, refused.stdout
    error = json.loads(refused.stdout)["error"]
    assert error["code"] == "STRATEGY_GATE" and "strategies reproduce pair@1" in error["message"]
    assert not (tmp_path / "data" / "paper.sqlite3").exists()
    assert ok("strategies", "reproduce", "pair@1")["reproduced"]["ok"] is True
    text = pbt(*start, *limit)
    assert text.exit_code == 0, text.stdout + text.stderr
    before = text.stdout.split("bar  ")[0]
    for shown in ("reproduced on engine", "out of sample", "in sample", "equal weight"):
        assert shown in before
    pins = versions.row_of(load_settings({"VT_HOME": str(tmp_path)}), "pair@1")["pins"]
    for warning in pins["warnings"]:
        assert warning["code"] in before
    if not pins["warnings"]:
        assert "Warnings: none" in before
    ok(*start, *limit, "--new-session")
    status = ok("paper", "status")
    assert status["session"]["strategy"] == {"name": "pair", "version": 1}
    assert sorted(m["alpha"] for m in status["members"]) == sorted(SAMPLES)
    assert isinstance(status["residual"], float)
    shown = pbt("paper", "status").stdout
    assert "pair@1" in shown and "netting, costs and limits" in shown
    session = status["session"]["id"]
    assert ok("strategies", "list")["items"][0]["paper"] == [
        {"session": session, "version": 1, "since": status["session"]["started_at"]}
    ]
    assert ok("strategies", "show", "pair")["paper"][0]["state"] == "running"
    control = ok("paper", "pause")
    assert "members" not in control and control["session"]["strategy"]["name"] == "pair"

    for refused in (
        ("backtest", "--strategy", "pair@1", "--alpha", "sample_momentum"),
        ("backtest", "--strategy", "pair@1", "--profile", "binance_spot"),
        (*start, *limit, "--alpha", "sample_momentum"),
        (*start, *limit, "--max-asset-weight", "0.1"),
    ):
        done = pbt(*refused, "--json")
        assert done.exit_code == 1, done.stdout
        assert "--strategy cannot be used with" in json.loads(done.stdout)["error"]["message"]
    missing = pbt("backtest", "--strategy", "pair@7", "--json")
    assert json.loads(missing.stdout)["error"]["code"] == "STRATEGY_NOT_FOUND"
