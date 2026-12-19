"""Versions of a strategy (Spec 40 sections 8, 9 and 14): the pins, that a version never
changes, reproduce and refit, the source store and the runs a version names."""

from __future__ import annotations

import json
import shutil
import sqlite3
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from test_strategy_fit import ALPHAS, alone, make_home, small_request, write_alpha
from typer.testing import CliRunner

from vector_trading.cli.main import app
from vector_trading.errors import StoreError
from vector_trading.host import registry
from vector_trading.services import alpha_sources, book_run, strategy_run
from vector_trading.services import alphas as alpha_service
from vector_trading.services import backtest as backtest_service
from vector_trading.services import book as book_service
from vector_trading.services import check as check_service
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.store import Store
from vector_trading.services.strategies import panel, versions
from vector_trading.services.strategies.errors import StrategyInvalid, StrategyNotFound
from vector_trading.services.strategies.fit import Job, run_fit
from vector_trading.services.strategies.holdout import run_holdout
from vector_trading.services.strategies.reproduce import refit, reproduce


@pytest.fixture(autouse=True)
def no_operators_of_other_tests() -> None:
    alone()


@pytest.fixture(scope="module")
def template(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict[str, Any]]:
    """A home with version 1 of ``blend`` saved from a fit of the test alphas."""
    registry.clear()
    root = tmp_path_factory.mktemp("versions")
    settings, store = make_home(root)
    fit = run_fit(settings, store, Job(small_request(end="2024-08-20")))
    versions.save(settings, store, fit["run"], "blend", "first", "terminal:t")
    store.close()
    registry.clear()
    return root, fit


@pytest.fixture
def saved(template: tuple[Path, dict[str, Any]], tmp_path: Path) -> Iterator[tuple[Any, ...]]:
    """A copy of that home: ``(settings, store, fit document, version document)``."""
    root, fit = template
    home = tmp_path / "home"
    shutil.copytree(root, home)
    registry.clear()
    settings = load_settings({"VT_HOME": str(home)})
    store = Store(settings.db_path)
    yield settings, store, fit, versions.document(settings, "blend", 1)
    store.close()
    registry.clear()


def _data(settings: Settings) -> Path:
    return settings.data_dir / "daily.parquet"


def test_a_save_pins_what_computes_the_version_again(saved: tuple[Any, ...]) -> None:
    settings, _, fit, version = saved

    assert (version["strategy"], version["version"]) == ("blend", 1)
    assert version["fit_run"] == fit["run"] and version["refit_of"] is None
    assert version["created_by"] == "terminal:t" and version["note"] == "first"
    assert [m["alpha"] for m in version["members"]] == [m["alpha"] for m in fit["next"]["members"]]
    for member in version["members"]:
        held = alpha_sources.get(settings.db_path, member["alpha"], member["source_hash"])
        assert held is not None and member["first_saved"] == held["first_saved"]
    assert [c["alpha"] for c in version["candidates"]] == sorted(ALPHAS)
    assert version["backtest"]["slippage_bps"] == 5.0
    assert version["backtest"]["fill_at"] == "NEXT_OPEN"
    assert "max_gross_leverage" in version["risk"]
    assert version["profile"]["id"] == "binance_spot"
    assert "content" not in version["profile"] and version["profile"]["content_hash"]
    assert version["data"] == fit["data"]
    assert version["windows"]["refit_due"] == fit["periods"]["refit_due"]
    assert version["metrics"] == fit["metrics"]
    assert version["operators"] == [] and version["looks"] == []
    pins = versions.row_of(settings, "blend@1")["pins"]
    assert pins["profile"]["content"]["taker_fee_bps"] == 10.0


def test_a_version_never_changes_and_the_next_save_is_the_next_one(
    saved: tuple[Any, ...],
) -> None:
    settings, store, fit, first = saved

    with sqlite3.connect(settings.db_path) as conn:
        with pytest.raises(sqlite3.IntegrityError, match="never changes"):
            conn.execute("UPDATE strategy_versions SET note = 'x'")
        with pytest.raises(sqlite3.IntegrityError, match="never deleted"):
            conn.execute("DELETE FROM strategy_versions")
    second = versions.save(settings, store, fit["run"], "blend", "", "web:t")

    assert second["version"] == 2
    assert versions.document(settings, "blend", 1) == first
    shown = versions.show(settings, "blend", None, [])
    assert shown["version"]["version"] == 2
    assert [v["version"] for v in shown["versions"]] == [2, 1]
    assert shown["reproduced"] is None and shown["stages"] == []
    listed = versions.listing(settings, [])["items"]
    assert [(i["name"], i["versions"], i["newest"]["version"]) for i in listed] == [("blend", 2, 2)]
    with pytest.raises(StrategyNotFound, match="has no version 3"):
        versions.document(settings, "blend", 3)
    with pytest.raises(StrategyNotFound, match="does not exist"):
        versions.document(settings, "other", None)
    with pytest.raises(StrategyInvalid, match="not a strategy name"):
        versions.save(settings, store, fit["run"], "Blend!", "", "web:t")


def test_runs_delete_refuses_a_run_a_version_names(saved: tuple[Any, ...]) -> None:
    settings, store, fit, _ = saved
    look = run_holdout(settings, store, fit["run"], "terminal:t")

    for run_id in (fit["run"], look["run"]):
        with pytest.raises(StoreError, match="blend@1"):
            store.delete_run(run_id)
    free = run_fit(settings, store, Job(small_request(), until="correlation"))
    assert store.delete_run(free["run"])


def test_a_look_is_recorded_and_the_next_one_says_so(saved: tuple[Any, ...]) -> None:
    settings, store, fit, _ = saved

    first = run_holdout(settings, store, fit["run"], "terminal:t")
    second = run_holdout(settings, store, fit["run"], "web:t")
    later = run_fit(settings, store, Job(small_request(end="2024-08-20")))

    assert first["period"] == fit["periods"]["holdout"]
    assert (first["look"]["number"], second["look"]["number"]) == (1, 2)
    assert "holdout_seen" not in {w["code"] for w in first["warnings"]}
    assert "holdout_seen" in {w["code"] for w in second["warnings"]}
    assert first["metrics"] == second["metrics"]
    assert first["blocks"][0]["test"]["start"] == first["period"]["start"]
    assert later["holdout_looks"] == 2
    assert "holdout_seen" in {w["code"] for w in later["warnings"]}
    looks = versions.document(settings, "blend", 1)["looks"]
    assert [look["by"] for look in looks] == ["terminal:t", "web:t"]
    stored = store.get_run(first["run"])
    assert stored["kind"] == "strategy_holdout"
    assert stored["metrics"]["sharpe_ratio"] == first["metrics"]["holdout"]["sharpe_ratio"]
    assert store.get_series(first["run"], "equity")["equity"]


def test_reproduce_passes_from_the_pins_after_the_files_changed(
    saved: tuple[Any, ...],
) -> None:
    settings, store, _, _ = saved
    write_alpha(settings, "fit_trend", 'ta.cs_rank(df["close"].pct_change(2))')
    (settings.alphas_dir / "fit_dip.py").unlink()
    registry.clear()

    document = reproduce(settings, store, "blend@1")

    assert document["reproduced"] == {"ok": True, "differences": []}
    assert document["reproduce_of"] == "blend@1"
    shown = versions.show(settings, "blend", 1, [])
    assert shown["reproduced"]["ok"] and shown["reproduced"]["run"] == document["run"]
    with pytest.raises(StrategyInvalid, match="not a new fit"):
        versions.save(settings, store, document["run"], "blend", "", "web:t")


def test_appended_bars_keep_the_rows_fingerprint_and_changed_ones_do_not(
    saved: tuple[Any, ...],
) -> None:
    settings, store, fit, _ = saved
    frame = pl.read_parquet(_data(settings))
    newest = frame.filter(pl.col("datetime") == frame["datetime"].max())
    later = newest.with_columns(
        (pl.col("datetime") + timedelta(days=1)).cast(frame["datetime"].dtype)
    )
    pl.concat([frame, later]).sort("symbol", "datetime").write_parquet(_data(settings))

    again = reproduce(settings, store, "blend@1")

    assert again["reproduced"]["ok"]
    assert again["data"]["rows_fingerprint"] == fit["data"]["rows_fingerprint"]
    assert again["data"]["fingerprint"] != fit["data"]["fingerprint"]

    doubled = pl.when(pl.col("datetime") < pl.lit(frame["datetime"][100]))
    frame.with_columns(
        (doubled.then(pl.col("volume") * 3).otherwise(pl.col("volume"))).alias("volume")
    ).write_parquet(_data(settings))

    changed = reproduce(settings, store, "blend@1")

    assert not changed["reproduced"]["ok"]
    assert changed["reproduced"]["differences"][0].startswith("rows_fingerprint: pinned vt1r:")
    assert not versions.show(settings, "blend", 1, [])["reproduced"]["ok"]


def test_a_refit_keeps_the_pins_and_becomes_the_next_version(saved: tuple[Any, ...]) -> None:
    settings, store, fit, first = saved
    write_alpha(settings, "fit_trend", 'ta.cs_rank(df["close"].pct_change(2))')
    registry.clear()

    document = refit(settings, store, "blend@1", "2024-09-10")
    with pytest.raises(StrategyInvalid, match="saved as 'blend'"):
        versions.save(settings, store, document["run"], "other", "", "web:t")
    second = versions.save(settings, store, document["run"], "blend", "", "web:t")

    assert document["from_version"] == "blend@1"
    assert document["periods"]["holdout"] is None
    assert "holdout_off" not in {w["code"] for w in document["warnings"]}
    assert second["version"] == 2 and second["refit_of"] == 1
    assert second["data"]["as_of"] == "2024-09-10" > fit["data"]["as_of"]
    assert [c["source_hash"] for c in second["candidates"]] == [
        c["source_hash"] for c in first["candidates"]
    ]
    assert second["backtest"] == first["backtest"] and second["risk"] == first["risk"]
    assert second["profile"] == first["profile"]
    changed = {c["key"] for c in versions.diff(settings, "blend@1", "blend@2")["changes"]}
    assert {"data.as_of", "settings.holdout_months"} <= changed


def test_save_and_delete_of_an_alpha_keep_its_sources(saved: tuple[Any, ...]) -> None:
    settings, _, _, version = saved
    before = alpha_sources.versions(settings.db_path, "fit_trend")
    source = (settings.alphas_dir / "fit_trend.py").read_text()

    alpha_service.save_source(settings, "fit_trend", source + "\n# changed\n", None)
    alpha_service.delete(settings, "fit_trend")

    after = alpha_sources.versions(settings.db_path, "fit_trend")
    assert len(after) == len(before) + 1
    member = next(c for c in version["candidates"] if c["alpha"] == "fit_trend")
    held = alpha_sources.get(settings.db_path, "fit_trend", member["source_hash"])
    assert held is not None and held["source"] == source


def test_a_fit_with_unidentified_operators_is_read_but_not_saved(tmp_path: Path) -> None:
    registry.clear()
    settings, store = make_home(tmp_path)
    (settings.alphas_dir / "fit_odd.py").write_text(
        "from vector_trading import DataFrame, Series, register_alpha, register_ta, ta\n\n\n"
        '@register_ta("ts_odd_one")\n'
        "def ts_odd_one(x: Series) -> Series:\n"
        "    return ta.ts_delay(x, 1)\n\n\n"
        "reach = ta\n\n\n"
        '@register_alpha(name="fit_odd", description="reaches past its operators")\n'
        "def fit_odd(df: DataFrame) -> Series:\n"
        "    return reach.cs_rank(reach.ts_odd_one(df['close']))\n"
    )
    request = small_request(candidates=[{"alpha": "fit_odd"}], holdout_months=0)
    try:
        fit = run_fit(settings, store, Job(request))

        assert fit["metrics"] is not None
        assert fit["next"]["members"] == [{"alpha": "fit_odd", "weight": 1.0, "risk_share": 1.0}]
        assert "holdout_off" in {w["code"] for w in fit["warnings"]}
        with pytest.raises(StrategyInvalid, match="custom operators cannot be identified"):
            versions.save(settings, store, fit["run"], "odd", "", "web:t")
    finally:
        store.close()
        # The operator outlives the registry, and a later fit would see it.
        registry._forget_operators(["ts_odd_one"])
        registry.clear()


def test_history_of_an_account_without_a_change_is_empty(saved: tuple[Any, ...]) -> None:
    settings = saved[0]

    assert versions.history(settings, "binance:main", 50) == {
        "account": "binance:main",
        "items": [],
    }


def test_the_rows_fingerprint_covers_each_number_column(saved: tuple[Any, ...]) -> None:
    settings = saved[0]
    bars = panel.load(settings, "daily", None, "2024-08-20")
    changed = panel.Bars(
        bars.df,
        bars.ns,
        bars.symbols,
        {**bars.columns, "high": [None, *bars.columns["high"][1:]]},
        bars.row_days,
        bars.days,
        bars.interval,
    )

    assert panel.rows_fingerprint(changed) != panel.rows_fingerprint(bars)


# -- a version as the leg of a book (Spec 10 section 13.2) --------------------------------------


def _strategy_book(settings: Settings, **leg: Any) -> dict[str, Any]:
    """A book of one leg that runs ``blend@1`` on its pinned dataset and profile, with the
    simulation settings the version pins, over every bar of the dataset (a daily bar ends at
    midnight after its day)."""
    pins = versions.row_of(settings, "blend@1")["pins"]
    ends = sorted(set(pl.read_parquet(_data(settings))["datetime"].to_list()))
    days = [end - timedelta(days=1) for end in (ends[0], ends[-1])]
    pinned = pins["backtest"]
    return {
        "name": "strategy_book",
        "currency": pins["profile"]["content"]["currency"],
        "initial_cash": pinned["initial_cash"],
        "interval": "1d",
        "start": days[0].date().isoformat(),
        "end": days[-1].date().isoformat(),
        **{k: pinned[k] for k in book_service.SETTING_KEYS if pinned.get(k) is not None},
        "legs": [
            {
                "id": "core",
                "profile": "binance_spot",
                "dataset": "daily",
                "strategy": "blend@1",
                "weight": 1.0,
                **leg,
            }
        ],
    }


def test_a_version_runs_as_the_leg_of_a_book_as_it_runs_alone(
    saved: tuple[Any, ...], monkeypatch: pytest.MonkeyPatch
) -> None:
    settings, store, _, version = saved
    checked: list[str] = []
    real = check_service.precheck

    def precheck(*args: Any, **kwargs: Any) -> Any:
        checked.append(args[1]["alpha"])
        return real(*args, **kwargs)

    monkeypatch.setattr(check_service, "precheck", precheck)
    booked = book_run.run_book(settings, store, _strategy_book(settings))
    members = [m["alpha"] for m in version["members"]]
    assert checked == sorted(members), "every member is pre-checked on the leg's bars"
    checked.clear()
    alone = backtest_service.run_backtest(settings, store, {"strategy": "blend@1"})

    assert checked == sorted(members)
    leg = booked["book"]["legs"][0]
    assert leg["alpha"] == "blend@1" and leg["profile"] == "binance_spot"
    assert leg["dataset"] == "daily" and leg["metrics"] == booked["book"]["metrics"]
    assert booked["diagnostics"]["checked"] is True
    assert booked["diagnostics"]["check_bars"] == alone["diagnostics"]["check_bars"]
    assert leg["fills"] == alone["trades_count"] > 0
    for key, value in alone["metrics"].items():
        assert booked["metrics"][key] == pytest.approx(value, rel=1e-9, abs=1e-12), key
    inputs = (store.run_inputs(booked["run_id"]) or {})["legs"][0]
    assert inputs["alpha"] == "blend@1"
    assert inputs["source_sha"] == strategy_run.load(settings, "blend@1").source_hash


STRATEGY_REFUSALS = [
    ("profile", {"profile": "vn_stock_hose"}, "legs[0].profile",
     "must be the profile of blend@1, 'binance_spot'"),
    ("dataset", {"dataset": "other"}, "legs[0].dataset",
     "must be the dataset of blend@1, 'daily'"),
    ("version", {"strategy": "blend@9"}, "legs[0].strategy", "has no version 9"),
    ("risk", {"risk": {"max_gross_leverage": 0.5}}, "legs[0].risk", "pins its risk settings"),
    ("params", {"params": {"n": 1}}, "legs[0].params", "takes no params"),
    ("alpha", {"alpha": "fit_trend"}, "legs[0].strategy", "one of alpha, strategy and hedge"),
]  # fmt: skip


@pytest.mark.parametrize(
    ("change", "field", "message"),
    [pytest.param(c, f, m, id=i) for i, c, f, m in STRATEGY_REFUSALS],
)
def test_a_strategy_leg_may_not_change_what_its_version_pins(
    saved: tuple[Any, ...], change: dict[str, Any], field: str, message: str
) -> None:
    settings = saved[0]
    _, problems = book_service.check(settings, _strategy_book(settings, **change))
    assert any(p["field"] == field and message in p["message"] for p in problems), problems


def test_a_strategy_leg_takes_its_version_s_risk(saved: tuple[Any, ...]) -> None:
    settings = saved[0]
    pinned = versions.row_of(settings, "blend@1")["pins"]["risk"]
    risk = {k: v for k, v in pinned.items() if v is not None}
    for book in (_strategy_book(settings), _strategy_book(settings, risk=risk)):
        prepared, problems = book_service.check(settings, book)
        assert problems == []
        assert book_service.core_legs(prepared, {})[0]["risk"] == risk


def test_backtest_book_json_runs_a_strategy_leg(saved: tuple[Any, ...]) -> None:
    settings = saved[0]
    book = json.dumps(_strategy_book(settings))
    home = str(settings.home)
    result = CliRunner().invoke(
        app, ["backtest", "--book-json", book, "--validate", "--json", "--home", home]
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["data"] == {"ok": True, "problems": []}
    result = CliRunner().invoke(app, ["backtest", "--book-json", book, "--json", "--home", home])
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)["data"]
    assert data["saved"] is True and data["book"]["legs"][0]["alpha"] == "blend@1"
    assert data["dataset"] == "daily" and data["profile"] == "binance_spot"
