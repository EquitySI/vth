"""Optimization: grid syntax, constraints, statistics and the job flow (Spec 12)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from test_api import wait_job

from vector_trading.errors import ConfigError
from vector_trading.host import registry
from vector_trading.services import optimize as opt


def _spec() -> registry.AlphaSpec:
    def alpha(df, fast: int = 5, slow: int = 20, k: float = 1.0, use: bool = True):  # type: ignore[no-untyped-def]
        return df["close"] * 0.0

    return registry.AlphaSpec("a", "", alpha, registry.params_of(alpha))


def test_grid_value_syntax() -> None:
    assert opt.parse_values("8..16:2") == [8, 10, 12, 14, 16]
    assert opt.parse_values("1.5..2.5:0.5") == [1.5, 2.0, 2.5]
    assert opt.parse_values("[8,10,12]") == [8, 10, 12]
    assert opt.parse_values("[true,false]") == [True, False]
    assert opt.parse_values("14") == [14]
    assert opt.parse_values([1, 2]) == [1, 2]
    with pytest.raises(ConfigError):
        opt.parse_values("16..8:2")
    with pytest.raises(ConfigError):
        opt.parse_values("1..5:0")


def test_expand_follows_signature_order_and_converts_types() -> None:
    combos = opt.expand_grid(_spec(), {"slow": "[20,30]", "fast": "[5,8]"})
    assert combos == [
        {"fast": 5, "slow": 20},
        {"fast": 5, "slow": 30},
        {"fast": 8, "slow": 20},
        {"fast": 8, "slow": 30},
    ]
    assert opt.expand_grid(_spec(), {"k": "[1,2]"})[0] == {"k": 1.0}


def test_expand_rejects_unknown_parameters_bad_types_and_too_many() -> None:
    with pytest.raises(ConfigError, match="no parameter 'nope'"):
        opt.expand_grid(_spec(), {"nope": [1]})
    with pytest.raises(ConfigError, match="not valid for parameter 'fast'"):
        opt.expand_grid(_spec(), {"fast": [1.5]})
    with pytest.raises(ConfigError, match="more than max_combos"):
        opt.expand_grid(_spec(), {"fast": "1..100:1", "slow": "1..100:1"}, max_combos=50)


def test_constraint_filters_and_only_accepts_a_small_language() -> None:
    combos = opt.expand_grid(
        _spec(), {"fast": "[5,10,30]", "slow": "[20]"}, "fast < slow and slow - fast >= 10"
    )
    assert [c["fast"] for c in combos] == [5, 10]
    for bad in (
        "__import__('os').system('x')",
        "fast.real",
        "fast[0]",
        "[x for x in fast]",
        "open('f')",
    ):
        with pytest.raises(ConfigError):
            opt.expand_grid(_spec(), {"fast": [5]}, bad)
    with pytest.raises(ConfigError, match="not a parameter"):
        opt.expand_grid(_spec(), {"fast": [5]}, "fast < ghost")
    with pytest.raises(ConfigError, match="removes every combination"):
        opt.expand_grid(_spec(), {"fast": [5]}, "fast > 100")


def test_spearman_known_values() -> None:
    assert opt.spearman([1, 2, 3, 4], [10, 20, 30, 40]) == pytest.approx(1.0)
    assert opt.spearman([1, 2, 3, 4], [4, 3, 2, 1]) == pytest.approx(-1.0)
    assert opt.spearman([1, 2], [1, 2]) is None
    assert opt.spearman([1, 1, 1], [1, 2, 3]) is None


def test_overfit_warning_when_the_ranking_does_not_carry_over() -> None:
    steps = [
        {"eligible": True, "train": 3.0, "test": -1.0},
        {"eligible": True, "train": 2.0, "test": 1.0},
        {"eligible": True, "train": 1.0, "test": 2.0},
    ]
    out = opt.overfit_indicators(steps, 3, False)
    assert out["rank_correlation"] == pytest.approx(-1.0)
    assert out["warning"]
    assert out["test_percentile_of_best"] == pytest.approx(1 / 3)
    assert opt.overfit_indicators(steps, 3, True)["in_sample_only"] is True


def test_preview_reports_the_count_and_a_problem(client: TestClient, sample: str) -> None:
    ok = client.post(
        "/api/v1/optimizations/preview",
        json={
            "alpha": "mom",
            "dataset": sample,
            "grid": {"lookback": "3..9:3", "ema_span": [10, 20]},
        },
    ).json()
    assert ok["combinations"] == 6 and ok["problem"] is None
    bad = client.post(
        "/api/v1/optimizations/preview",
        json={"alpha": "mom", "dataset": sample, "grid": {"zzz": [1]}},
    ).json()
    assert bad["combinations"] == 0 and "zzz" in bad["problem"]


def test_optimization_job_ranks_on_train_and_reports_test(client: TestClient, sample: str) -> None:
    body = {
        "alpha": "mom",
        "dataset": sample,
        "grid": {"lookback": "[3,6,9]", "ema_span": "[10,20]"},
        "objective": "total_return",
        "test_frac": 0.3,
    }
    started = client.post("/api/v1/optimizations", json=body).json()
    job = wait_job(client, started["job_id"], timeout=60)
    assert job["state"] == "succeeded", job
    run = client.get(f"/api/v1/optimizations/{started['run_id']}").json()
    summary = run["metrics"]
    assert summary["combinations"] == 6 and summary["split_time"]
    assert {"rank_correlation", "best_train", "best_test", "warning"} <= set(summary)
    res = client.get(f"/api/v1/optimizations/{started['run_id']}/results").json()
    assert res["total"] == 6
    trains = [s["train"] for s in res["steps"]]
    assert trains == sorted(trains, reverse=True), "ranked by training objective"
    assert res["steps"][0]["rank"] == 1 and "test" in res["steps"][0]
    by_test = client.get(
        f"/api/v1/optimizations/{started['run_id']}/results", params={"sort": "test"}
    ).json()
    tests = [s["test"] for s in by_test["steps"] if s["test"] is not None]
    assert tests == sorted(tests, reverse=True)
    listed = client.get("/api/v1/runs", params={"kind": "optimization"}).json()
    assert listed["total"] == 1


def test_no_split_is_labelled_in_sample_only(client: TestClient, sample: str) -> None:
    started = client.post(
        "/api/v1/optimizations",
        json={"alpha": "mom", "dataset": sample, "grid": {"lookback": "[3,6]"}, "no_split": True},
    ).json()
    assert wait_job(client, started["job_id"], timeout=60)["state"] == "succeeded"
    run = client.get(f"/api/v1/optimizations/{started['run_id']}").json()
    assert run["metrics"]["in_sample_only"] is True
    steps = client.get(f"/api/v1/optimizations/{started['run_id']}/results").json()["steps"]
    assert all(s["test"] is None for s in steps)


def test_cancel_marks_the_run_cancelled(client: TestClient, sample: str) -> None:
    started = client.post(
        "/api/v1/optimizations",
        json={
            "alpha": "mom",
            "dataset": sample,
            "grid": {"lookback": "3..40:1", "ema_span": "5..30:1"},
        },
    ).json()
    client.post(f"/api/v1/jobs/{started['job_id']}/cancel")
    assert wait_job(client, started["job_id"], timeout=60)["state"] == "cancelled"


def test_unknown_objective_and_unknown_run(client: TestClient, sample: str) -> None:
    started = client.post(
        "/api/v1/optimizations", json={"alpha": "mom", "dataset": sample, "objective": "magic"}
    ).json()
    job = wait_job(client, started["job_id"])
    assert job["state"] == "failed" and "objective" in job["error"]["message"]
    assert client.get("/api/v1/optimizations/o_nope").status_code == 404
