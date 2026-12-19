"""The alpha library and the pool (Spec 26 section 5.6): one row per alpha with its latest
backtest, and a comparison of alphas by their daily returns. No network."""

from __future__ import annotations

import math
from typing import Any

import pytest
from fastapi.testclient import TestClient
from test_api import wait_job

NAMES = ["alp_fast", "alp_slow", "alp_rank"]


def run(client: TestClient, alpha: str, dataset: str, **params: Any) -> dict[str, Any]:
    started = client.post(
        "/api/v1/backtests", json={"alpha": alpha, "dataset": dataset, "params": params}
    ).json()
    job = wait_job(client, started["job_id"])
    assert job["state"] == "succeeded", job
    return job["result"]


@pytest.fixture
def seeded(client: TestClient, sample: str) -> str:
    for name, template in zip(NAMES, ["momentum", "momentum", "cross_sectional"], strict=True):
        client.post("/api/v1/alphas", json={"name": name, "template": template}).raise_for_status()
    client.post(
        "/api/v1/alphas", json={"name": "alp_unrun", "template": "blank"}
    ).raise_for_status()
    run(client, "alp_fast", sample, lookback=5)
    run(client, "alp_slow", sample, lookback=40)
    run(client, "alp_rank", sample)
    return sample


def test_library_has_one_row_per_alpha_with_the_latest_metrics(
    client: TestClient, seeded: str
) -> None:
    rows = {r["name"]: r for r in client.get("/api/v1/alphas/library").json()}
    assert {"alp_fast", "alp_slow", "alp_rank", "alp_unrun"} <= set(rows)
    fast = rows["alp_fast"]
    assert fast["runs"] == 1 and fast["succeeded"] == 1 and fast["datasets"] == [seeded]
    assert fast["last_run"]["dataset"] == seeded and fast["metrics_run"] == fast["last_run"]["id"]
    assert {"sharpe_ratio", "total_return", "max_drawdown", "turnover"} <= set(fast["metrics"])
    assert any(p["name"] == "lookback" for p in fast["params"]) and fast["modified"]
    unrun = rows["alp_unrun"]
    assert unrun["runs"] == 0 and unrun["metrics"] is None and unrun["last_run"] is None


def test_library_shows_the_newest_successful_run_and_counts_failures(
    client: TestClient, seeded: str
) -> None:
    first = client.get("/api/v1/alphas/library").json()
    old = next(r for r in first if r["name"] == "alp_fast")["metrics_run"]
    new = run(client, "alp_fast", seeded, lookback=10)["run_id"]
    bad = client.post(
        "/api/v1/backtests", json={"alpha": "alp_fast", "dataset": seeded, "params": {"nope": 1}}
    ).json()
    assert wait_job(client, bad["job_id"])["state"] == "failed"
    row = next(r for r in client.get("/api/v1/alphas/library").json() if r["name"] == "alp_fast")
    assert row["metrics_run"] == new != old  # a failed run does not replace the metrics
    assert row["runs"] == 3 and row["succeeded"] == 2


def test_pool_correlation_curves_and_pool_statistics(client: TestClient, seeded: str) -> None:
    out = client.post("/api/v1/alphas/pool", json={"alphas": NAMES}).json()
    assert out["alphas"] == NAMES and out["missing"] == []
    n = len(NAMES)
    for i in range(n):
        assert out["matrix"][i][i] == pytest.approx(1.0)
        for j in range(n):
            assert out["matrix"][i][j] == pytest.approx(out["matrix"][j][i])
            assert out["counts"][i][j] == out["counts"][j][i] > 10
    assert len(out["dates"]) == len(out["pool"]["curve"]) == len(out["curves"][NAMES[0]])
    pool = out["pool"]
    assert pool["days"] > 10 and math.isfinite(pool["total_return"]) and pool["mdd"] <= 0
    assert pool["start"] < pool["end"] and pool["curve"][-1] == pytest.approx(pool["total_return"])
    assert [m["alpha"] for m in out["members"]] == NAMES
    assert all(m["mean_abs_corr"] is not None for m in out["members"])


def test_pool_suggests_alphas_outside_the_pool_by_least_correlation(
    client: TestClient, seeded: str
) -> None:
    out = client.post("/api/v1/alphas/pool", json={"alphas": ["alp_fast"]}).json()
    suggested = [s["alpha"] for s in out["suggestions"]]
    assert set(suggested) == {"alp_slow", "alp_rank"} and "alp_fast" not in suggested
    means = [s["mean_abs_corr"] for s in out["suggestions"]]
    assert means == sorted(means) and out["candidates"] == 2
    assert all(s["pool_corr"] is not None for s in out["suggestions"])
    off = client.post("/api/v1/alphas/pool", json={"alphas": ["alp_fast"], "suggest": False}).json()
    assert off["suggestions"] == []


def test_pool_reports_alphas_without_a_backtest_and_refuses_an_empty_pool(
    client: TestClient, seeded: str
) -> None:
    mixed = client.post("/api/v1/alphas/pool", json={"alphas": ["alp_fast", "alp_unrun"]}).json()
    assert mixed["alphas"] == ["alp_fast"] and mixed["missing"] == ["alp_unrun"]
    none = client.post("/api/v1/alphas/pool", json={"alphas": ["alp_unrun"]})
    assert none.status_code == 422 and "successful backtest" in none.json()["error"]["message"]
    assert client.post("/api/v1/alphas/pool", json={"alphas": []}).status_code == 422


def test_pool_can_use_a_chosen_run(client: TestClient, seeded: str) -> None:
    older = next(r for r in client.get("/api/v1/alphas/library").json() if r["name"] == "alp_fast")[
        "metrics_run"
    ]
    run(client, "alp_fast", seeded, lookback=12)
    latest = client.post("/api/v1/alphas/pool", json={"alphas": ["alp_fast"]}).json()
    chosen = client.post(
        "/api/v1/alphas/pool", json={"alphas": ["alp_fast"], "runs": {"alp_fast": older}}
    ).json()
    assert chosen["runs"]["alp_fast"] == older != latest["runs"]["alp_fast"]


# -- the weighted pool (PORT-00) ------------------------------------------------------------------


def test_pool_without_weights_answers_as_main_did(client: TestClient, seeded: str) -> None:
    """Main's route validated ``pool.build`` through ``PoolResult``: same keys, no portfolio."""
    from vector_trading.server.schemas import PoolResult
    from vector_trading.services import pool

    for body in ({"alphas": NAMES}, {"alphas": NAMES[:2], "suggest": False}):
        got = client.post("/api/v1/alphas/pool", json=body).json()
        ctx = client.app.state.ctx  # type: ignore[attr-defined]
        expected = PoolResult.model_validate(
            pool.build(ctx.store, body["alphas"], None, body.get("suggest", True))
        ).model_dump(mode="json")
        assert got == expected and "portfolio" not in got
        assert set(got) == set(PoolResult.model_fields)


@pytest.mark.parametrize(
    "extra",
    [
        {"weights": "equal"},
        {"weights": "inverse_vol"},
        {"custom": {n: 1 + k for k, n in enumerate(NAMES)}},
    ],
)
def test_pool_with_weights_adds_the_portfolio(
    client: TestClient, seeded: str, extra: dict[str, Any]
) -> None:
    out = client.post("/api/v1/alphas/pool", json={"alphas": NAMES, "suggest": False, **extra})
    assert out.status_code == 200, out.text
    port = out.json()["portfolio"]
    assert sum(port["weights"].values()) == pytest.approx(1.0)
    assert len(port["dates"]) == len(port["equity"]) == len(port["drawdown"]) > 10
    assert port["equity"][-1] == pytest.approx(port["stats"]["total_return"])
    assert port["turnover"]["value"] is None and port["in_sample"] == (
        extra.get("weights") == "inverse_vol"
    )
    assert [r["alpha"] for r in port["table"]] == NAMES


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ({"alphas": [f"a{k}" for k in range(41)], "weights": "equal"}, 422),
        ({"alphas": NAMES, "custom": {f"a{k}": 1.0 for k in range(41)}}, 422),
        ({"alphas": NAMES, "weights": "median"}, 422),
        ({"alphas": NAMES[:1], "weights": "equal"}, 422),
        ({"alphas": NAMES[:2], "custom": {NAMES[0]: -1.0, NAMES[1]: 1.0}}, 422),
        ({"alphas": NAMES[:2], "custom": {NAMES[0]: 1.0}}, 422),
        ({"alphas": NAMES[:2], "custom": {NAMES[0]: "x", NAMES[1]: 1.0}}, 422),
        ({"alphas": NAMES[:2], "weights": "equal", "path": "/etc/passwd"}, 200),
    ],
)
def test_pool_weights_input_limits(
    client: TestClient, seeded: str, body: dict[str, Any], status: int
) -> None:
    r = client.post("/api/v1/alphas/pool", json=body)
    assert r.status_code == status, r.text
    if status == 422:
        assert "error" in r.json()


def test_pool_refuses_nan_and_infinite_weights(client: TestClient, seeded: str) -> None:
    for value in ("NaN", "Infinity"):
        a, b = NAMES[0], NAMES[1]
        raw = f'{{"alphas": ["{a}", "{b}"], "custom": {{"{a}": {value}, "{b}": 1}}}}'
        r = client.post(
            "/api/v1/alphas/pool", content=raw, headers={"content-type": "application/json"}
        )
        assert r.status_code == 422, r.text


def test_pool_weights_whose_sum_overflows_answer_200(client: TestClient, seeded: str) -> None:
    a, b = NAMES[0], NAMES[1]
    ok = client.post("/api/v1/alphas/pool", json={"alphas": [a, b], "custom": {a: 1e308, b: 1e308}})
    assert ok.status_code == 200, ok.text
    assert ok.json()["portfolio"]["weights"] == {a: 0.5, b: 0.5}
    apart = {"alphas": [a, b], "custom": {a: 1e300, b: 1e-300}}
    bad = client.post("/api/v1/alphas/pool", json=apart)
    assert bad.status_code == 422 and "1e-12" in bad.json()["error"]["message"]


def test_pool_weights_refuse_an_equity_at_zero(
    client: TestClient, seeded: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    import polars as pl

    from vector_trading.services import pool

    real = pool._daily
    run_id = client.post("/api/v1/alphas/pool", json={"alphas": [NAMES[1]]}).json()["runs"][
        NAMES[1]
    ]

    def daily(store: Any, rid: str) -> Any:
        frame = real(store, rid)
        if rid != run_id or frame is None:
            return frame
        r = frame["r"].to_list()
        r[2:5] = [-1.0, float("nan"), float("inf")]
        return frame.with_columns(pl.Series("r", r))

    monkeypatch.setattr(pool, "_daily", daily)
    body = {"alphas": NAMES[:2], "weights": "inverse_vol", "suggest": False}
    r = client.post("/api/v1/alphas/pool", json=body)
    assert r.status_code == 422, r.text
    assert f"equity of {NAMES[1]} falls to 0 or below" in r.json()["error"]["message"]


def test_pool_takes_inverse_vol_in_both_spellings(client: TestClient, seeded: str) -> None:
    """``inverse_vol`` is the unified name; ``inverse-vol``, which callers sent before, stays an
    alias and answers the same portfolio under the unified name."""
    answers = []
    for method in ("inverse_vol", "inverse-vol"):
        body = {"alphas": NAMES[:2], "weights": method, "suggest": False}
        r = client.post("/api/v1/alphas/pool", json=body)
        assert r.status_code == 200, r.text
        answers.append(r.json()["portfolio"])
    assert answers[0] == answers[1] and answers[0]["method"] == "inverse_vol"


def test_pool_takes_an_alpha_named_d(client: TestClient, seeded: str) -> None:
    """``d`` was the name of the pool's date column: the pool of such an alpha failed."""
    client.post("/api/v1/alphas", json={"name": "d", "template": "momentum"}).raise_for_status()
    run(client, "d", seeded, lookback=20)
    for extra in ({}, {"weights": "equal"}, {"weights": "inverse_vol"}):
        r = client.post("/api/v1/alphas/pool", json={"alphas": ["d", NAMES[0]], **extra})
        assert r.status_code == 200, r.text
        out = r.json()
        assert out["alphas"] == ["d", NAMES[0]] and out["missing"] == []
        assert len(out["dates"]) == len(out["curves"]["d"]) == len(out["pool"]["curve"]) > 10
        assert [m["alpha"] for m in out["members"]] == ["d", NAMES[0]]
        if extra:
            assert set(out["portfolio"]["weights"]) == {"d", NAMES[0]}
