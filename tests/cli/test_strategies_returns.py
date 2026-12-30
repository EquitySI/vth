"""``strategies returns``: the Returns view of alphas that trade one target symbol.

Every test seeds a store in a temporary home with backtest runs whose request names the symbols
they trade (``range.symbols``) and whose equity is stored; nothing is computed by the engine but
the day bucketing of the returns, and nothing is downloaded.
"""

from __future__ import annotations

import json
import math
import sqlite3
import statistics
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

from vector_trading.services.settings import load_settings
from vector_trading.services.store import Store
from vector_trading.services.strategies import ledger, returns_view

START = datetime(2025, 1, 1, tzinfo=UTC)
CASH = 1000.0


def _equity(seed: float, days: int, size: float = 0.01) -> list[float]:
    return _levels([size * math.sin(seed * (k + 1)) + 0.0002 for k in range(days)])


def _levels(daily: list[float]) -> list[float]:
    """The equity that ``daily`` returns make of ``CASH``."""
    level, out = CASH, []
    for value in daily:
        level *= 1 + value
        out.append(level)
    return out


def _run(
    store: Store,
    run_id: str,
    alpha: str,
    symbols: list[str] | None,
    *,
    dataset: str = "d1",
    timezone: str = "UTC",
    first: int = 0,
    days: int = 150,
    seed: float = 1.0,
    state: str = "succeeded",
    equity: list[float] | None = None,
    per_year: int | None = None,
) -> None:
    """A daily backtest of ``alpha`` on ``symbols`` from day ``first`` for ``days`` days."""
    times = [
        (START + timedelta(days=first + k + 1)).strftime("%Y-%m-%dT%H:%M:%SZ") for k in range(days)
    ]
    profile: dict[str, Any] = {"timezone": timezone, "currency": "USDT"}
    if per_year is not None:
        profile["trading_days_per_year"] = per_year
    inputs = {
        "profile": profile,
        "config": {"initial_cash": CASH},
    }
    request = {
        "alpha": alpha,
        "dataset": dataset,
        "range": {"symbols": symbols},
        "source": "x" * 50,
    }
    store.create_run(
        run_id, "backtest", request, alpha=alpha, dataset=dataset, profile="p1",
        config_json=json.dumps(inputs),
    )  # fmt: skip
    store.finish_run(
        run_id,
        state,
        1,
        metrics={"sharpe_ratio": 1.0},
        series={"equity": {"datetime": times, "equity": equity or _equity(seed, days)}},
    )


@pytest.fixture
def store(home: Path) -> Any:
    found = Store(load_settings({"VT_HOME": str(home)}).db_path)
    yield found
    found.close()


def _ok(out: Any) -> dict[str, Any]:
    assert out.code == 0, out.stdout + out.stderr
    data: dict[str, Any] = out.json()["data"]
    return data


def _refused(out: Any, reason: str) -> dict[str, Any]:
    assert out.code == 1, out.stdout + out.stderr
    error: dict[str, Any] = out.json()["error"]
    assert error["code"] == "STRATEGY_INVALID"
    assert error["details"]["reason"] == reason
    assert error["details"]["problems"]
    assert all(p["code"] == reason for p in error["details"]["problems"])
    return error


def returns(pbt: Callable[..., Any], *candidates: str, target: str = "BTCUSDT", extra: tuple[str, ...] = ()) -> Any:  # fmt: skip
    argv = ["strategies", "returns", "--target", target]
    for name in candidates:
        argv += ["--candidates", name]
    return pbt(*argv, *extra, "--json")


def test_the_returns_view_is_research_only_with_no_profile(
    store: Store, pbt: Callable[..., Any]
) -> None:
    _run(store, "aaaa000000000001", "mom", ["BTCUSDT"], seed=1.0)
    _run(store, "aaaa000000000002", "rev", ["BTCUSDT"], seed=2.3)

    data = _ok(returns(pbt, "mom", "rev"))

    # without --method nothing is combined, and every other field is the one it was
    assert data["combined"] is None
    assert " ".join(data) == (
        "id kind research_only assignable profile target dataset timezone min_days period "
        "candidates dates returns correlation combined notes"
    )
    assert data["kind"] == "returns" and data["research_only"] is True
    assert data["profile"] is None and data["assignable"] is False
    assert data["id"].startswith("rv_") and len(data["id"]) == 19
    assert (data["target"], data["dataset"], data["timezone"]) == ("BTCUSDT", "d1", "UTC")
    # a bar that ends at midnight UTC closes the day before it
    assert data["period"] == {"start": "2025-01-01", "end": "2025-05-30", "days": 150}
    assert [m["candidate"] for m in data["candidates"]] == ["mom", "rev"]
    assert [m["run"] for m in data["candidates"]] == ["aaaa000000000001", "aaaa000000000002"]
    assert len(data["dates"]) == len(data["returns"]["mom"]) == 150
    first = _equity(1.0, 1)[0] / CASH - 1
    assert data["returns"]["mom"][0] == pytest.approx(first)
    matrix = data["correlation"]["matrix"]
    assert matrix[0][0] == pytest.approx(1.0) and matrix[0][1] == pytest.approx(matrix[1][0])
    assert any("Research only" in note for note in data["notes"])
    # the same candidates give the same id; the text says it is research only
    assert _ok(returns(pbt, "mom", "rev"))["id"] == data["id"]
    text = pbt("strategies", "returns", "--target", "BTCUSDT", "--candidates", "mom,rev")
    assert text.code == 0 and "research only" in text.stdout and data["id"] in text.stdout


def test_an_alpha_is_read_as_its_newest_backtest_of_the_target_alone(
    store: Store, pbt: Callable[..., Any]
) -> None:
    _run(store, "bbbb000000000001", "mom", ["BTCUSDT"], seed=1.0)
    _run(store, "bbbb000000000002", "mom", ["BTCUSDT"], seed=1.7)
    _run(store, "bbbb000000000003", "mom", ["BTCUSDT", "ETHUSDT"], seed=2.0)  # newest: two
    _run(store, "bbbb000000000004", "mom", ["BTCUSDT"], seed=3.0, state="failed")
    _run(store, "bbbb000000000005", "rev", ["BTCUSDT"], seed=2.3)

    data = _ok(returns(pbt, "mom", "rev"))

    assert data["candidates"][0]["run"] == "bbbb000000000002"


def test_a_run_id_is_a_candidate_too(store: Store, pbt: Callable[..., Any]) -> None:
    _run(store, "cccc000000000001", "mom", ["BTCUSDT"], seed=1.0)
    _run(store, "cccc000000000002", "mom", ["BTCUSDT"], seed=1.7)

    data = _ok(returns(pbt, "cccc000000000001", "cccc000000000002"))

    assert [m["alpha"] for m in data["candidates"]] == ["mom", "mom"]
    assert [m["run"] for m in data["candidates"]] == ["cccc000000000001", "cccc000000000002"]


def test_mixed_targets_are_refused(store: Store, pbt: Callable[..., Any]) -> None:
    _run(store, "dddd000000000001", "mom", ["BTCUSDT"])
    _run(store, "dddd000000000002", "eth", ["ETHUSDT"])
    _run(store, "dddd000000000003", "both", ["BTCUSDT", "ETHUSDT"])
    _run(store, "dddd000000000004", "every", None)

    error = _refused(returns(pbt, "mom", "eth", "both", "every"), "mixed_targets")

    fields = [p["field"] for p in error["details"]["problems"]]
    assert fields == ["candidates[1]", "candidates[2]", "candidates[3]"]
    assert "share one target" in error["message"] and "ETHUSDT" in error["message"]
    assert "every symbol of its dataset" in error["message"]
    _refused(returns(pbt, "dddd000000000003"), "mixed_targets")  # a run id that trades two


def test_fewer_shared_days_than_min_days_are_refused(store: Store, pbt: Callable[..., Any]) -> None:
    _run(store, "eeee000000000001", "mom", ["BTCUSDT"], first=0, days=150)
    _run(store, "eeee000000000002", "rev", ["BTCUSDT"], first=50, days=150)  # 100 shared

    error = _refused(returns(pbt, "mom", "rev"), "too_few_days")

    assert "share 100 days, fewer than min_days 120" in error["message"]
    assert returns_view.MIN_DAYS == 120
    data = _ok(returns(pbt, "mom", "rev", extra=("--min-days", "100")))
    assert data["period"]["days"] == 100 and data["min_days"] == 100


def test_different_datasets_are_refused(store: Store, pbt: Callable[..., Any]) -> None:
    _run(store, "ffff000000000001", "mom", ["BTCUSDT"], dataset="binance_1d")
    _run(store, "ffff000000000002", "rev", ["BTCUSDT"], dataset="okx_1d")

    error = _refused(returns(pbt, "mom", "rev"), "mixed_datasets")

    assert error["details"]["problems"][0]["field"] == "candidates[1]"
    assert "okx_1d" in error["message"] and "one dataset" in error["message"]


def test_different_time_zones_are_refused(store: Store, pbt: Callable[..., Any]) -> None:
    _run(store, "abab000000000001", "mom", ["BTCUSDT"])
    _run(store, "abab000000000002", "rev", ["BTCUSDT"], timezone="Asia/Ho_Chi_Minh")

    error = _refused(returns(pbt, "mom", "rev"), "mixed_timezones")

    assert "Asia/Ho_Chi_Minh" in error["message"]


def test_a_candidate_without_a_backtest_is_refused(store: Store, pbt: Callable[..., Any]) -> None:
    _run(store, "acac000000000001", "mom", ["BTCUSDT"])
    _run(store, "acac000000000002", "rev", ["BTCUSDT"], state="failed")

    _refused(returns(pbt, "mom", "rev"), "no_backtest")
    _refused(returns(pbt, "mom", "nope"), "no_backtest")


@pytest.mark.parametrize(
    ("candidates", "extra"),
    [
        ((), ()),
        (tuple(f"a{k}" for k in range(41)), ()),
        (("mom", "mom"), ()),
        (("mom",), ("--min-days", "19")),
        (("mom",), ("--min-days", "2521")),
    ],
)
def test_a_bad_request_is_refused_before_any_read(
    store: Store, pbt: Callable[..., Any], candidates: tuple[str, ...], extra: tuple[str, ...]
) -> None:
    _run(store, "adad000000000001", "mom", ["BTCUSDT"])
    if not candidates:
        out = pbt("strategies", "returns", "--target", "BTCUSDT", "--candidates", " , ", "--json")
    else:
        out = returns(pbt, *candidates, extra=extra)
    _refused(out, "candidates")


def test_a_blank_target_is_refused(store: Store, pbt: Callable[..., Any]) -> None:
    _run(store, "aeae000000000001", "mom", ["BTCUSDT"])
    _refused(returns(pbt, "mom", target="  "), "candidates")


def test_a_returns_view_cannot_be_assigned_run_or_paper_traded(
    store: Store, pbt: Callable[..., Any], home: Path
) -> None:
    _run(store, "afaf000000000001", "mom", ["BTCUSDT"], seed=1.0)
    _run(store, "afaf000000000002", "rev", ["BTCUSDT"], seed=2.3)
    view = _ok(returns(pbt, "mom", "rev"))["id"]
    credentials = json.dumps({"api_key": "key-returns-0123", "api_secret": "returns-s3cr3t"})
    added = pbt(
        "connectors", "add", "fake", "--account", "main", "--env", "sandbox",
        "--fields-file", "-", "--json", input=credentials,
    )  # fmt: skip
    assert added.code == 0, added.stdout

    for argv in (
        ("strategies", "assign", "fake:main", view),
        ("strategies", "assign", "fake:main", view, "--confirm", "ap_0123456789abcdef"),
        ("strategies", "show", view),
    ):
        out = pbt(*argv, "--json")
        if argv[1] == "show":
            assert out.code == 1 and out.json()["error"]["code"] in (
                "STRATEGY_INVALID",
                "STRATEGY_NOT_FOUND",
            )
            continue
        error = _refused(out, "research_only")
        assert (
            "research only" in error["message"] and "cannot run on an account" in error["message"]
        )
    from vector_trading.services.strategies import db

    with db.connect(load_settings({"VT_HOME": str(home)})) as conn:
        assert conn.execute("SELECT COUNT(*) FROM account_assignments").fetchone()[0] == 0


def test_the_symbol_lookup_reads_only_succeeded_backtests_of_the_alpha(store: Store) -> None:
    _run(store, "baba000000000001", "mom", ["BTCUSDT"])
    _run(store, "baba000000000002", "mom", None)
    _run(store, "baba000000000003", "mom", ["ETHUSDT"], state="failed")
    _run(store, "baba000000000004", "rev", ["BTCUSDT"])

    found = store.succeeded_backtests("mom")

    assert [(r["id"], r["symbols"]) for r in found] == [
        ("baba000000000002", None),
        ("baba000000000001", ["BTCUSDT"]),
    ]
    assert set(found[0]) == {"id", "dataset", "profile", "created", "symbols"}


# ------------------------------------------------------------------ a combination of the candidates


#: Five candidates whose daily returns do not move together.
FIVE = {"aa": 1.0, "bb": 2.3, "cc": 0.7, "dd": 1.7, "ee": 2.9}


def _five(store: Store, days: int = 400, **over: Any) -> list[str]:
    for k, (name, seed) in enumerate(FIVE.items()):
        _run(store, f"caca00000000000{k}", name, ["BTCUSDT"], days=days, seed=seed, **over)
    return list(FIVE)


def _daily(seed: float, days: int) -> list[float]:
    """The daily returns of ``_equity``."""
    return [b / a - 1 for a, b in pairwise([CASH, *_equity(seed, days)])]


def test_equal_weights_of_five_uncorrelated_candidates(
    store: Store, pbt: Callable[..., Any]
) -> None:
    names = _five(store)

    combined = _ok(returns(pbt, *names, extra=("--method", "equal")))["combined"]

    assert [f["fold"] for f in combined["folds"]] == [0, 1]
    for fold in combined["folds"]:
        assert fold["train"]["days"] == 252 and fold["test"]["days"] == 63
        assert [m["candidate"] for m in fold["members"]] == names
        assert all(m["weight"] == pytest.approx(0.2) for m in fold["members"])
    # the 126 test days are the last of the 400, and a day's return is the mean of the five
    daily = [_daily(seed, 400)[-126:] for seed in FIVE.values()]
    level, expected = 10_000.0, []
    for row in zip(*daily, strict=True):
        level *= 1 + sum(row) / 5
        expected.append(level)
    assert combined["series"]["equity"] == pytest.approx(expected)
    assert combined["series"]["dates"][0] == combined["folds"][0]["test"]["start"]
    assert combined["series"]["dates"][-1] == "2026-02-04"
    assert combined["series"]["equal_weight"] == pytest.approx(expected)
    falls = [e / max(10_000.0, *expected[: k + 1]) - 1 for k, e in enumerate(expected)]
    assert combined["series"]["drawdown"] == pytest.approx(falls)
    assert combined["method"] == "equal"
    assert combined["weights"] == {"cap": 0.2, "floor": 0.01, "max_change": 0.1}
    assert combined["walk_forward"] == {
        "mode": "rolling", "window_days": 252, "step_days": 63, "embargo_days": 0,
    }  # fmt: skip
    assert [m["weight"] for m in combined["next"]["members"]] == pytest.approx([0.2] * 5)


WIDE = ("--cap", "1", "--floor", "0", "--max-change", "1")


def _three(store: Store) -> list[str]:
    """Three candidates that do not move together, each with twice the moves of the one before."""
    for k, (name, seed) in enumerate((("aa", 1.0), ("bb", 2.3), ("cc", 0.7))):
        equity = _equity(seed, 330, 0.005 * 2**k)
        _run(store, f"cbcb00000000000{k}", name, ["BTCUSDT"], days=330, equity=equity)
    return ["aa", "bb", "cc"]


def _train(data: dict[str, Any]) -> dict[str, list[float]]:
    """Each candidate's returns on the days the first fold was fitted on."""
    fold = data["combined"]["folds"][0]
    first = data["dates"].index(fold["train"]["start"])
    last = data["dates"].index(fold["train"]["end"])
    return {name: values[first : last + 1] for name, values in data["returns"].items()}


def _weights(fold: dict[str, Any], key: str = "weight") -> dict[str, float]:
    return {m["candidate"]: m[key] for m in fold["members"]}


def test_each_method_weighs_by_the_training_window(store: Store, pbt: Callable[..., Any]) -> None:
    names = _three(store)
    folds, train = {}, {}
    for method in ("inverse_vol", "risk_parity"):
        data = _ok(returns(pbt, *names, extra=("--method", method, *WIDE)))
        folds[method], train = data["combined"]["folds"][0], _train(data)
        assert folds[method]["method_used"] == method

    parts = {n: 1 / statistics.stdev(v) for n, v in train.items()}
    expected = {n: part / sum(parts.values()) for n, part in parts.items()}
    assert _weights(folds["inverse_vol"]) == pytest.approx(expected) and expected["aa"] > 0.5
    # risk parity: each member adds the same share of the variance
    held = _weights(folds["risk_parity"])
    cov = statistics.covariance
    risk = [held[a] * sum(held[b] * cov(train[a], train[b]) for b in held) for a in held]
    assert risk == pytest.approx([sum(risk) / 3] * 3, rel=1e-4)


def test_a_method_that_falls_back_says_so(store: Store, pbt: Callable[..., Any]) -> None:
    daily = [0.01 * math.sin(k + 1) for k in range(330)]
    # two mirrored candidates have no risk parity: the mix with no risk is a line
    for name, sign in (("up", 1), ("down", -1)):
        mirrored = _levels([sign * value for value in daily])
        _run(store, f"cdcd{name:0>12}", name, ["BTCUSDT"], days=330, equity=mirrored)

    combined = _ok(returns(pbt, "up", "down", extra=("--method", "risk_parity", *WIDE)))["combined"]

    assert combined["method"] == "risk_parity"
    assert [f["method_used"] for f in combined["folds"]] == ["inverse_vol"]
    assert combined["next"]["method_used"] == "inverse_vol"


def test_one_candidate_has_the_weight_1(store: Store, pbt: Callable[..., Any]) -> None:
    _run(store, "cece000000000001", "mom", ["BTCUSDT"], days=400, per_year=365)

    combined = _ok(returns(pbt, "mom", extra=("--method", "risk_parity")))["combined"]
    _run(store, "cece000000000002", "flat", ["BTCUSDT"], days=330, equity=[CASH] * 330)
    error = _refused(returns(pbt, "flat", extra=("--method", "equal")), "weights")

    assert "keeps no member" in error["message"]  # one that never moves has no weight at all
    assert [_weights(f) for f in combined["folds"]] == [{"mom": 1.0}, {"mom": 1.0}]
    assert combined["next"]["members"] == [{"candidate": "mom", "weight": 1.0}]
    end = 10_000 * math.prod(1 + r for r in _daily(1.0, 400)[-126:])
    assert combined["series"]["equity"][-1] == pytest.approx(end)


def test_the_figures_are_those_of_the_mixed_returns(store: Store, pbt: Callable[..., Any]) -> None:
    names = _five(store, per_year=365)

    metrics = _ok(returns(pbt, *names, extra=("--method", "equal")))["combined"]["metrics"]

    mixed = [sum(row) / 5 for row in zip(*(_daily(s, 400) for s in FIVE.values()), strict=True)]
    year = math.sqrt(365)
    out = metrics["out_of_sample"]
    assert out["total_return"] == pytest.approx(math.prod(1 + r for r in mixed[-126:]) - 1)
    assert out["annual_volatility"] == pytest.approx(statistics.stdev(mixed[-126:]) * year)
    sharpe = statistics.mean(mixed[-126:]) / statistics.stdev(mixed[-126:]) * year
    assert out["sharpe_ratio"] == pytest.approx(sharpe)
    assert out["max_drawdown"] < 0
    assert metrics["equal_weight"] == pytest.approx(out)
    # in sample: the mean of the two training windows
    windows = [mixed[22:274], mixed[85:337]]
    inside = metrics["in_sample"]
    moves = [statistics.stdev(w) * year for w in windows]
    totals = [math.prod(1 + r for r in w) - 1 for w in windows]
    assert inside["annual_volatility"] == pytest.approx(statistics.mean(moves))
    assert inside["total_return"] == pytest.approx(statistics.mean(totals))
    # a mix of returns has no orders of its own
    for block in metrics.values():
        assert tuple(block) == ledger.BLOCK_KEYS
        for key in ("fee_rate", "turnover", "cost_drag", "win_rate", "round_trips"):
            assert block[key] is None


@pytest.mark.parametrize("second", [252, None])
def test_without_one_number_of_days_per_year_two_figures_are_empty(
    store: Store, pbt: Callable[..., Any], second: int | None
) -> None:
    _run(store, "cfcf000000000001", "mom", ["BTCUSDT"], days=330, seed=1.0, per_year=365)
    _run(store, "cfcf000000000002", "rev", ["BTCUSDT"], days=330, seed=2.3, per_year=second)

    combined = _ok(returns(pbt, "mom", "rev", extra=("--method", "equal", *WIDE)))["combined"]

    for block in combined["metrics"].values():
        assert block["sharpe_ratio"] is None and block["annual_volatility"] is None
        assert block["total_return"] is not None and block["max_drawdown"] is not None
    assert len(combined["series"]["equity"]) == 63


def test_a_combination_needs_315_shared_days(store: Store, pbt: Callable[..., Any]) -> None:
    _run(store, "dada000000000001", "mom", ["BTCUSDT"], days=400, seed=1.0)
    _run(store, "dada000000000002", "short", ["BTCUSDT"], days=314, seed=2.3)
    _run(store, "dada000000000003", "enough", ["BTCUSDT"], days=315, seed=2.3)
    method = ("--method", "equal", "--cap", "0.5")

    error = _refused(returns(pbt, "mom", "short", extra=method), "walk_forward")

    for part in ("share 314 days", "needs 315", "longer common period"):
        assert part in error["message"]
    assert _ok(returns(pbt, "mom", "short"))["combined"] is None  # the view itself stays
    assert len(_ok(returns(pbt, "mom", "enough", extra=method))["combined"]["folds"]) == 1


def test_a_cap_that_the_members_cannot_hold_is_refused(
    store: Store, pbt: Callable[..., Any]
) -> None:
    error = _refused(returns(pbt, *_three(store), extra=("--method", "equal")), "weights")

    problem = error["details"]["problems"][0]
    assert problem["field"] == "weights.cap"
    assert returns_view.REASONS[-2:] == ("walk_forward", "weights")  # new, after the others
    assert "a cap of 0.2 needs at least 5" in problem["message"]
    assert "Add candidates or raise the cap" in problem["message"]


@pytest.mark.parametrize(
    ("extra", "field"),
    [
        (("--cap", "0.1", "--floor", "0.15"), "weights.floor"),
        (("--cap", "0"), "weights.cap"),
        (("--max-change", "1.5"), "weights.max_change"),
    ],
)
def test_limits_out_of_range_are_refused(
    store: Store, pbt: Callable[..., Any], extra: tuple[str, ...], field: str
) -> None:
    error = _refused(returns(pbt, *_five(store), extra=("--method", "equal", *extra)), "weights")

    assert error["details"]["problems"][0]["field"] == field


def test_a_duplicate_is_dropped_and_named(store: Store, pbt: Callable[..., Any]) -> None:
    names = _five(store)
    twin = [v * 1.1 for v in _daily(1.0, 400)]
    _run(store, "dede000000000001", "twin", ["BTCUSDT"], days=400, equity=_levels(twin))

    combined = _ok(returns(pbt, *names, "twin", extra=("--method", "equal")))["combined"]

    for fold in combined["folds"]:
        (gone,) = fold["dropped"]
        assert {gone["candidate"], gone["of"]} == {"aa", "twin"}
        assert gone["reason"] == "duplicate" and gone["candidate"] not in _weights(fold)


def test_a_weight_never_uses_a_day_of_its_own_test_window(
    store: Store, pbt: Callable[..., Any]
) -> None:
    calm = [0.01 * math.sin(k + 1) for k in range(378)]
    # the same days, but wild on the test days of fold 0 (252 to 314) or of fold 1 (315 to 377)
    runs = {"calm": calm}
    for name, first in (("wild0", 252), ("wild1", 315)):
        runs[name] = [v * (9 if first <= k < first + 63 else 1) for k, v in enumerate(calm)]
    for k, (name, daily) in enumerate(runs.items()):
        _run(store, f"dfdf00000000000{k}", name, ["BTCUSDT"], days=378, equity=_levels(daily))
    _run(store, "dfdf000000000009", "other", ["BTCUSDT"], days=378, seed=2.3)

    folds = {}
    for name in runs:
        out = _ok(returns(pbt, name, "other", extra=("--method", "inverse_vol", *WIDE)))
        found = [_weights(f)["other"] for f in out["combined"]["folds"]]
        after = {m["candidate"]: m["weight"] for m in out["combined"]["next"]["members"]}
        folds[name] = [*found, after["other"]]

    calm0, calm1, calm_next = folds["calm"]
    # wild days weigh from the window after the one they were tested in
    assert folds["wild0"][0] == pytest.approx(calm0)
    assert folds["wild0"][1] > calm1 + 0.1
    assert folds["wild1"][:2] == pytest.approx([calm0, calm1])
    assert folds["wild1"][2] > calm_next + 0.1


def test_the_largest_change_holds_a_weight_back(store: Store, pbt: Callable[..., Any]) -> None:
    calm = [0.01 * math.sin(k + 1) * (9 if 252 <= k < 315 else 1) for k in range(378)]
    _run(store, "eded000000000001", "mom", ["BTCUSDT"], days=378, equity=_levels(calm))
    _run(store, "eded000000000002", "other", ["BTCUSDT"], days=378, seed=2.3)
    limits = ("--method", "inverse_vol", "--cap", "1", "--max-change", "0.05")

    first, second = _ok(returns(pbt, "mom", "other", extra=limits))["combined"]["folds"]

    assert abs(_weights(second)["mom"] - _weights(first)["mom"]) == pytest.approx(0.05)
    assert _weights(second, "target")["mom"] < _weights(second)["mom"]


def _contents(home: Path) -> list[str]:
    """The whole store as SQL."""
    with sqlite3.connect(load_settings({"VT_HOME": str(home)}).db_path) as conn:
        return list(conn.iterdump())


def test_a_combination_stores_nothing_and_stays_research_only(
    store: Store, pbt: Callable[..., Any], home: Path
) -> None:
    names = _five(store)
    plain = _ok(returns(pbt, *names))
    before = _contents(home)

    data = _ok(returns(pbt, *names, extra=("--method", "equal")))

    assert _contents(home) == before
    combined = data.pop("combined")
    assert combined is not None and plain.pop("combined") is None
    assert data == plain and data["research_only"] is True and data["assignable"] is False


def test_a_weight_option_needs_a_method(store: Store, pbt: Callable[..., Any]) -> None:
    names = _five(store)
    for option in ("--cap", "--floor", "--max-change"):
        out = returns(pbt, *names, extra=(option, "0.1"))
        assert out.code == 2 and "--method" in out.stdout + out.stderr
    out = returns(pbt, *names, extra=("--method", "best"))
    assert out.code == 2 and "inverse_vol" in out.stdout + out.stderr


def test_the_text_shows_the_combination(store: Store, pbt: Callable[..., Any]) -> None:
    argv = ("strategies", "returns", "--target", "BTCUSDT", "--candidates", ",".join(_five(store)))
    out = pbt(*argv, "--method", "equal")

    assert out.code == 0, out.stderr
    assert "aa 20.00%, bb 20.00%" in out.stdout and "Out of sample" in out.stdout
    assert "Net of the fees and slippage of each candidate's own backtest." in out.stdout
    assert "Out of sample" not in pbt(*argv).stdout
