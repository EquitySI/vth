"""The strategy fit (Spec 40 sections 3 to 6, 13 and 14): selection, weights, walk-forward,
the ledgers, the contributions and the warnings."""

from __future__ import annotations

import math
import random
from collections.abc import Iterator, Mapping
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from vector_trading import ta
from vector_trading.host import registry
from vector_trading.services import data as data_service
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.store import Store
from vector_trading.services.strategies import flags, panel, stats, windows
from vector_trading.services.strategies.errors import StrategyInvalid
from vector_trading.services.strategies.fit import Job, run_fit
from vector_trading.services.strategies.request import normalise

# --------------------------------------------------------------------- one window, fake returns

DAYS = [date(2024, 1, 1) + timedelta(days=i) for i in range(400)]
CORR = {"threshold": 0.7, "window_days": 252, "min_days": 120, "unstable_gap": 0.2}
LIMITS = {"method": "equal", "cap": 1.0, "floor": 0.01, "max_change": 1.0}


def _noise(seed: int, drift: float = 0.0, count: int = len(DAYS)) -> list[float]:
    rng = random.Random(seed)  # noqa: S311 - test data
    return [drift + rng.gauss(0.0, 0.01) for _ in range(count)]


def _series(values: list[float], start: int = 0) -> dict[date, float]:
    return dict(zip(DAYS[start : start + len(values)], values, strict=True))


def _select(returns: windows.Returns, train: list[date]) -> windows.Selection:
    return windows.select(returns, DAYS, train, CORR, 365, 0.0)


def test_selection_reads_no_day_after_its_window() -> None:
    base = {"a": _noise(1, 0.001), "b": _noise(2), "c": _noise(3, -0.001)}
    train = DAYS[:300]
    changed = {name: list(values) for name, values in base.items()}
    # After the training end, "c" becomes a copy of "a" and far the best.
    changed["c"][300:] = [v + 0.05 for v in changed["a"][300:]]
    first = {name: _series(values) for name, values in base.items()}
    second = {name: _series(values) for name, values in changed.items()}

    assert _select(first, train) == _select(second, train)
    upto = panel.days_up_to(DAYS, train[-1])
    assert windows.matrices(first, ["a", "b", "c"], upto, CORR) == windows.matrices(
        second, ["a", "b", "c"], upto, CORR
    )


@pytest.mark.parametrize(("sign", "duplicate"), [(1.0, True), (-1.0, False)])
def test_a_duplicate_is_a_strongly_positive_pair_only(sign: float, duplicate: bool) -> None:
    base = _noise(1, 0.002)
    extra = _noise(2)
    other = [sign * b + 0.3 * e for b, e in zip(base, extra, strict=True)]
    returns = {"best": _series(base), "other": _series(other)}
    value = windows.pair(returns, "best", "other", DAYS, CORR).recent
    assert value is not None and abs(value) >= 0.7

    found = _select(returns, DAYS)

    if duplicate:
        better, worse = found.order[0], found.order[1]
        assert found.kept == [better]
        assert found.dropped == {worse: ("duplicate", better)}
    else:
        assert sorted(found.kept) == ["best", "other"]


def test_unknown_below_min_days_and_never_zero() -> None:
    returns = {"old": _series(_noise(1)), "new": _series(_noise(2, count=119), start=281)}

    found = _select(returns, DAYS)

    assert found.kept == ["old"]
    assert found.dropped == {"new": ("unknown", None)}
    assert found.order == ["old", "new"]
    assert windows.pair(returns, "old", "new", DAYS, CORR).recent is None
    later = {"old": returns["old"], "new": _series(_noise(2, count=120), start=280)}
    assert sorted(_select(later, DAYS).kept) == ["new", "old"]


def test_a_tie_goes_to_the_name_that_sorts_first_and_flat_returns_are_dropped() -> None:
    values = _noise(4)
    returns = {"zz": _series(values), "aa": _series(values), "flat": _series([0.0] * 400)}

    found = _select(returns, DAYS)

    assert found.kept == ["aa"]
    assert found.dropped["zz"] == ("duplicate", "aa")
    assert found.dropped["flat"] == ("zero_volatility", None)


def test_folds_end_at_the_holdout_with_the_unused_days_first() -> None:
    walk = {"mode": "rolling", "window_days": 252, "step_days": 63, "embargo_days": 0}
    days = [date(2021, 1, 1) + timedelta(days=i) for i in range(1977)]

    found = windows.folds(days, walk, "majors_1d")

    assert len(found) == 27
    assert found[-1].test[-1] == days[-1]
    assert found[0].train[0] == days[24]
    assert all(len(f.train) == 252 and len(f.test) == 63 for f in found)
    assert all(f.train[-1] < f.test[0] for f in found)

    expanding = windows.folds(days, {**walk, "mode": "expanding", "embargo_days": 5}, "x")
    assert expanding[0].train[0] == days[0]
    assert days.index(expanding[1].test[0]) - days.index(expanding[1].train[-1]) == 6


def test_too_few_days_for_one_fold_names_both_counts() -> None:
    walk = {"mode": "rolling", "window_days": 252, "step_days": 63, "embargo_days": 0}

    with pytest.raises(StrategyInvalid, match=r"290 days before the holdout.*needs 315"):
        windows.folds(DAYS[:290], walk, "majors_1d")


def test_the_holdout_is_the_last_calendar_months() -> None:
    assert panel.add_months(date(2026, 12, 1), -6) == date(2026, 6, 1)
    assert panel.add_months(date(2026, 3, 31), -1) == date(2026, 2, 28)


def _blend(
    returns: windows.Returns,
    kept: list[str],
    previous: Mapping[str, float] | None = None,
    one_member: bool = False,
    **limits: Any,
) -> windows.Weights:
    settings = {**LIMITS, **limits}
    return windows.blend(returns, kept, DAYS, settings, 120, previous, one_member, "Fold 3")


def test_a_cap_that_cannot_be_met_names_the_window_and_the_smallest_cap() -> None:
    returns = {name: _series(_noise(i)) for i, name in enumerate("abcd")}

    with pytest.raises(StrategyInvalid) as found:
        _blend(returns, ["d", "c", "b", "a"], cap=0.2)

    assert "Fold 3 keeps 4 members (a, b, c, d); a cap of 0.2 needs at least 5." in str(found.value)
    assert "raise the cap to 0.25 or more" in str(found.value)


def test_one_candidate_has_no_cap() -> None:
    returns = {"solo": _series(_noise(1))}

    found = _blend(returns, ["solo"], one_member=True, cap=0.2)

    assert found.traded == {"solo": 1.0}
    assert found.step == 1.0


def test_the_change_cap_moves_every_weight_by_the_same_step() -> None:
    returns = {name: _series(_noise(i)) for i, name in enumerate(("a", "b"))}

    found = _blend(returns, ["a", "b"], previous={"a": 0.9, "b": 0.1}, max_change=0.1)

    assert found.target == pytest.approx({"a": 0.5, "b": 0.5})
    assert found.traded == pytest.approx({"a": 0.8, "b": 0.2})
    assert found.step == pytest.approx(0.25)


def test_risk_shares_of_held_weights_add_up_to_one() -> None:
    returns = {"a": _series(_noise(1)), "b": _series([2 * v for v in _noise(2)])}

    shares = windows.risk_shares(returns, {"a": 0.5, "b": 0.5}, DAYS)

    assert sum(shares.values()) == pytest.approx(1.0)
    assert shares["b"] > 0.6


def test_sharpe_is_the_engines() -> None:
    values = _noise(7, count=40)
    mean = sum(values) / 40
    deviation = math.sqrt(sum((v - mean) ** 2 for v in values) / 39)
    assert stats.sharpe(values, 365) == pytest.approx(mean / deviation * math.sqrt(365))
    assert stats.sharpe(values[:19], 365) is None
    assert stats.sharpe([0.01] * 40, 365) is None
    assert stats.spearman([1.0, 2.0, 3.0], [1.0, 8.0, 27.0]) == pytest.approx(1.0)


# --------------------------------------------------------------------------------- warnings


def test_every_warning_on_a_case_that_raises_it_and_one_that_does_not() -> None:
    days = DAYS[:100]
    correlation = {
        "alphas": ["a", "b"],
        "recent": [[1.0, 0.6], [0.6, 1.0]],
        "full": [[1.0, 0.1], [0.1, 1.0]],
        "unstable": [["a", "b"]],
        "rank_gap": [],
    }
    saved = {"a": "2024-02-01T00:00:00Z"}
    raised = {
        "oos_below_half": flags.oos_below_half(0.4, 1.0, 0.5),
        "no_better_than_equal": flags.no_better_than_equal("risk_parity", 1.0, 1.0),
        "short_history": flags.short_history(DAYS[0], DAYS[-1], 2.0),
        "oos_before_design": flags.oos_before_design(saved, days, []),
        "unstable_weights": flags.unstable_weights([0.5, 0.5, 1.0], 0.5),
        "risk_concentration": flags.risk_concentration({"a": 0.6, "b": 0.4}, 0.5),
        "holdout_seen": flags.holdout_seen(1),
        "holdout_off": flags.holdout_off(0, refit=False),
        "holdout_below_half": flags.holdout_below_half(0.4, 1.0, 0.5),
        "fallback": flags.fallback([2], next_window=False),
        "unstable_correlation": flags.unstable_correlation(correlation),
        "variants": flags.variants(3, "majors_1d"),
    }
    quiet = [
        flags.oos_below_half(0.5, 1.0, 0.5),
        flags.no_better_than_equal("equal", 0.1, 1.0),
        flags.no_better_than_equal("inverse_vol", 1.1, 1.0),
        flags.short_history(DAYS[0], DAYS[-1], 1.0),
        flags.oos_before_design({"a": "2023-01-01T00:00:00Z"}, days, []),
        flags.unstable_weights([0.5, 1.0], 0.5),
        flags.risk_concentration({"a": 0.5, "b": 0.5}, 0.5),
        flags.holdout_seen(0),
        flags.holdout_off(0, refit=True),
        flags.holdout_off(6, refit=False),
        flags.holdout_below_half(0.5, 1.0, 0.5),
        flags.fallback([], next_window=False),
        flags.unstable_correlation({**correlation, "unstable": []}),
    ]

    for code, found in raised.items():
        assert found is not None and found["code"] == code
    infos = {code for code, found in raised.items() if found["severity"] == "info"}
    assert infos == {"fallback", "unstable_correlation", "variants"}
    assert quiet == [None] * len(quiet)
    designed = raised["oos_before_design"]["detail"]["members"]["a"]
    assert designed == {"first_saved": "2024-02-01", "oos_days": 31, "holdout_days": 0}


# --------------------------------------------------------------------------------- request


def test_a_request_gets_the_defaults_and_names_every_problem() -> None:
    request = normalise({"dataset": "d", "profile": "binance_spot", "candidates": [{"alpha": "a"}]})
    assert request["correlation"] == CORR
    assert request["weights"] == {
        "method": "equal",
        "cap": 0.2,
        "floor": 0.01,
        "max_change": 0.1,
    }
    assert request["holdout_months"] == 6
    assert request["candidates"] == [{"alpha": "a", "params": {}}]

    with pytest.raises(StrategyInvalid) as found:
        normalise(
            {
                "dataset": "d",
                "profile": "p",
                "candidates": [{"alpha": "a"}, {"alpha": "a"}],
                "holdout_months": 13,
                "weights": {"method": "magic"},
                "surprise": 1,
            }
        )
    fields = {p["field"] for p in found.value.problems}
    assert fields == {"surprise", "candidates[1].alpha", "weights.method"}
    with pytest.raises(StrategyInvalid, match="holdout_months"):
        normalise(
            {
                "dataset": "d",
                "profile": "p",
                "candidates": [{"alpha": "a"}],
                "holdout_months": 13,
            }
        )


# ------------------------------------------------------------------- a whole fit on a small panel

ALPHAS = {
    "fit_trend": 'ta.cs_rank(df["close"].pct_change(10))',
    "fit_twin": 'ta.cs_rank(df["close"].pct_change(10))',
    "fit_dip": '1.0 - ta.cs_rank(df["close"].pct_change(3))',
    "fit_volume": 'ta.cs_rank(ta.ts_ema(df["volume"], 5))',
}


def write_alpha(settings: Settings, name: str, expression: str) -> None:
    (settings.alphas_dir / f"{name}.py").write_text(
        "from vector_trading import DataFrame, Series, register_alpha, ta\n\n\n"
        f'@register_alpha(name="{name}", description="a test alpha")\n'
        f"def {name}(df: DataFrame) -> Series:\n"
        f"    return {expression}\n"
    )


def small_request(**changes: Any) -> dict[str, Any]:
    return normalise(
        {
            "dataset": "daily",
            "profile": "binance_spot",
            "candidates": [{"alpha": name} for name in ALPHAS],
            "correlation": {"window_days": 60, "min_days": 20},
            "weights": {"method": "inverse_vol", "cap": 0.8},
            "walk_forward": {"window_days": 60, "step_days": 20},
            "holdout_months": 1,
            **changes,
        }
    )


def alone() -> None:
    """Forget what other tests left registered: a fit pins every custom operator of the
    process."""
    ta.clear_custom()
    registry.clear()


def make_home(root: Path) -> tuple[Settings, Store]:
    alone()
    settings = load_settings({"VT_HOME": str(root)}).ensure()
    for name, expression in ALPHAS.items():
        write_alpha(settings, name, expression)
    data_service.generate_sample(settings, "daily", 4, 260, "1d", 11)
    return settings, Store(settings.db_path)


@pytest.fixture(autouse=True)
def no_operators_of_other_tests() -> None:
    alone()


@pytest.fixture(scope="module")
def fitted(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[Any, ...]]:
    registry.clear()
    settings, store = make_home(tmp_path_factory.mktemp("fit"))
    document = run_fit(settings, store, Job(small_request()))
    yield settings, store, document
    store.close()
    registry.clear()


def test_the_twin_is_a_duplicate_and_the_periods_follow_the_holdout(
    fitted: tuple[Any, ...],
) -> None:
    _, _, document = fitted
    outcomes = {c["alpha"]: (c["next"], c["duplicate_of"]) for c in document["candidates"]}

    assert outcomes["fit_twin"] == ("duplicate", "fit_trend")
    assert outcomes["fit_trend"] == ("member", None)
    periods = document["periods"]
    held = date.fromisoformat(periods["holdout"]["start"])
    assert date.fromisoformat(periods["oos"]["end"]) == held - timedelta(days=1)
    assert document["folds"][-1]["test"]["end"] == periods["oos"]["end"]
    assert periods["holdout"]["end"] == document["data"]["as_of"]
    first_train = date.fromisoformat(document["folds"][0]["train"]["start"])
    unused = periods["unused"]
    if unused is not None:
        assert date.fromisoformat(unused["end"]) == first_train - timedelta(days=1)
    assert periods["next"]["days"] == 60
    assert document["data"]["rows_fingerprint"].startswith("vt1r:")
    assert sum(m["weight"] for m in document["next"]["members"]) == pytest.approx(1.0)


def test_one_ledger_crosses_the_folds_and_pays_its_fees(fitted: tuple[Any, ...]) -> None:
    _, store, document = fitted
    equity = store.get_series(document["run"], "equity")
    trades = store.get_series(document["run"], "trades")
    boundary = document["folds"][1]["test"]["start"]

    held: dict[str, float] = {}
    for stamp, symbol, side, qty in zip(
        trades["datetime"], trades["symbol"], trades["side"], trades["qty"], strict=True
    ):
        if stamp[:10] < boundary:
            held[symbol] = held.get(symbol, 0.0) + (qty if side == "BUY" else -qty)
    # The second fold starts with what the first one bought.
    assert any(qty > 1e-9 for qty in held.values())
    # No restart at initial_cash on the new fold: the equity goes on from the old one.
    at = next(i for i, stamp in enumerate(equity["datetime"]) if stamp[:10] >= boundary)
    assert equity["equity"][at] != 10_000.0
    after = [
        fee
        for stamp, fee in zip(trades["datetime"], trades["fee"], strict=True)
        if stamp[:10] >= boundary
    ]
    assert after and all(fee > 0 for fee in after)


def test_the_three_passes_and_the_in_sample_block(fitted: tuple[Any, ...]) -> None:
    _, store, document = fitted
    metrics = document["metrics"]
    out, equal, inside = (
        metrics["out_of_sample"],
        metrics["equal_weight"],
        metrics["in_sample"],
    )

    assert out["cost_drag"] > 0 and equal["cost_drag"] > 0
    assert out["total_return"] != equal["total_return"]
    assert inside["total_return"] is None and inside["round_trips"] is None
    assert inside["annual_volatility"] > 0 and inside["max_drawdown"] <= 0
    assert store.get_series(document["run"], "equal_weight")["equity"]
    stored = store.get_run(document["run"])
    assert stored["kind"] == "strategy_fit" and stored["alpha"] is None
    assert stored["metrics"]["total_return"] == out["total_return"]
    assert stored["metrics"]["candidates"] == document["candidates"]


def test_contributions_and_the_residual_add_up_to_the_total_return(
    fitted: tuple[Any, ...],
) -> None:
    _, store, document = fitted
    total = document["metrics"]["out_of_sample"]["total_return"]
    parts = {m["alpha"]: m["contribution"] for m in document["members"]}

    assert sum(parts.values()) + document["residual"] == pytest.approx(total, abs=1e-12)
    series = store.get_series(document["run"], "contributions")
    final = sum(series[name][-1] for name in parts) + series["residual"][-1]
    assert final == pytest.approx(total, abs=1e-9)
    for member in document["members"]:
        assert member["standalone"]["total_return"] is not None
        assert member["standalone_from"] >= document["periods"]["oos"]["start"]


def test_until_correlation_stops_before_the_folds(fitted: tuple[Any, ...]) -> None:
    settings, store, whole = fitted

    document = run_fit(settings, store, Job(small_request(), until="correlation"))

    assert document["folds"] == [] and document["members"] == []
    assert document["next"] is None and document["metrics"] is None
    assert document["residual"] is None and document["periods"]["oos"] is None
    assert document["correlation"] == whole["correlation"]
    assert store.get_series(document["run"], "equity") is None


def test_the_same_request_gives_the_same_document_and_series(
    fitted: tuple[Any, ...],
) -> None:
    settings, store, first = fitted

    second = run_fit(settings, store, Job(small_request()))

    def facts(document: dict[str, Any]) -> dict[str, Any]:
        # `run` and `variants` say what the store held, not what the fit computed.
        kept = {k: v for k, v in document.items() if k not in ("run", "variants")}
        kept["warnings"] = [w for w in kept["warnings"] if w["code"] != "variants"]
        return kept

    assert facts(second) == facts(first)
    assert second["variants"] > first["variants"]
    for name in ("equity", "equal_weight", "weights", "contributions", "members", "trades"):
        assert store.get_series(second["run"], name) == store.get_series(first["run"], name)


def test_an_unknown_alpha_is_refused_before_any_run_is_stored(
    fitted: tuple[Any, ...],
) -> None:
    settings, store, _ = fitted
    before, _rows = store.list_runs()
    request = small_request(candidates=[{"alpha": "fit_trend"}, {"alpha": "nowhere"}])

    with pytest.raises(StrategyInvalid, match=r"candidates\[1\].alpha: 'nowhere'"):
        run_fit(settings, store, Job(request))

    assert store.list_runs()[0] == before
