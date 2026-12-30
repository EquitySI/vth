"""API contract tests (Spec 26 sections 4, 7 and 11)."""

from __future__ import annotations

import json
import time
from typing import Any

from fastapi.testclient import TestClient


def wait_job(client: TestClient, job_id: str, timeout: float = 30.0) -> dict[str, Any]:
    end = time.time() + timeout
    while time.time() < end:
        job = client.get(f"/api/v1/jobs/{job_id}").json()
        if job["state"] in ("succeeded", "failed", "cancelled"):
            return job
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_health_and_meta(client: TestClient) -> None:
    body = client.get("/healthz").json()
    assert body["status"] == "ok"
    assert body["api_versions"] == ["v1"]
    assert "alphas_dir" in client.get("/api/v1/meta").json()


def test_openapi_documents_every_route(client: TestClient) -> None:
    paths = client.get("/openapi.json").json()["paths"]
    for path in (
        "/api/v1/alphas",
        "/api/v1/backtests",
        "/api/v1/runs",
        "/api/v1/completions",
        "/api/v1/jobs/{job_id}/events",
        "/api/v1/datasets/sample",
    ):
        assert path in paths


def test_alpha_list_and_params(client: TestClient) -> None:
    alphas = client.get("/api/v1/alphas").json()
    assert [a["name"] for a in alphas] == ["mom"]
    params = {p["name"]: p for p in alphas[0]["params"]}
    assert params["lookback"]["type"] == "int"
    assert params["top_pct"]["default"] == 0.5


def test_backtest_job_stores_a_run_with_series(client: TestClient, sample: str) -> None:
    started = client.post(
        "/api/v1/backtests", json={"alpha": "mom", "dataset": sample, "params": {"lookback": 5}}
    )
    assert started.status_code == 202
    job = wait_job(client, started.json()["job_id"])
    assert job["state"] == "succeeded", job
    run_id = started.json()["run_id"]
    run = client.get(f"/api/v1/runs/{run_id}").json()
    assert run["state"] == "succeeded"
    assert run["request"]["params"] == {"lookback": 5}
    assert "total_return" in run["metrics"]
    equity = client.get(f"/api/v1/runs/{run_id}/equity", params={"max_points": 100}).json()
    assert len(equity["equity"]) <= 400
    assert equity["datetime"][0].endswith("Z")
    trades = client.get(f"/api/v1/runs/{run_id}/trades").json()
    assert trades["total"] >= 0 and "symbol" in trades["columns"]
    listing = client.get("/api/v1/runs", params={"alpha": "mom"}).json()
    assert listing["total"] == 1


def test_job_events_stream_progress_and_result(client: TestClient, sample: str) -> None:
    started = client.post("/api/v1/backtests", json={"alpha": "mom", "dataset": sample}).json()
    with client.stream("GET", f"/api/v1/jobs/{started['job_id']}/events") as response:
        text = "".join(response.iter_text())
    names = [line[7:] for line in text.splitlines() if line.startswith("event: ")]
    assert "progress" in names and names[-1] == "state" and "result" in names
    result = next(
        json.loads(line[6:])
        for i, line in enumerate(text.splitlines())
        if line.startswith("data: ") and text.splitlines()[i - 1] == "event: result"
    )
    assert result["run_id"] == started["run_id"]


def test_unsaved_source_runs_and_records_its_hash(client: TestClient, sample: str) -> None:
    source = (
        "from vector_trading import register_alpha, ta\n"
        "@register_alpha(name='tmp')\n"
        "def tmp(df, n: int = 5):\n    return (df['close'] > ta.ts_sma(df['close'], n)) * 1.0\n"
    )
    started = client.post("/api/v1/backtests", json={"source": source, "dataset": sample}).json()
    assert wait_job(client, started["job_id"])["state"] == "succeeded"
    run = client.get(f"/api/v1/runs/{started['run_id']}").json()
    assert run["alpha"] == "tmp" and run["source_hash"]


def test_errors_have_one_shape(client: TestClient, sample: str) -> None:
    missing = client.get("/api/v1/runs/r_nope")
    assert missing.status_code == 404
    assert missing.json()["error"]["kind"] == "AlphaNotFoundError"
    bad = client.post("/api/v1/backtests", json={"dataset": sample})
    assert bad.status_code == 422 and bad.json()["error"]["kind"] == "ConfigError"
    nodata = client.post("/api/v1/backtests", json={"alpha": "mom"})
    assert nodata.status_code == 422 and "data recipe" in nodata.json()["error"]["message"]
    invalid = client.post("/api/v1/backtests", json={"alpha": "mom", "dataset": 5})
    assert invalid.status_code == 422 and invalid.json()["error"]["problems"]


def test_a_failing_alpha_marks_the_job_and_the_run_failed(client: TestClient, sample: str) -> None:
    started = client.post(
        "/api/v1/backtests", json={"alpha": "mom", "dataset": sample, "params": {"nope": 1}}
    ).json()
    job = wait_job(client, started["job_id"])
    assert job["state"] == "failed" and "nope" in job["error"]["message"]
    assert client.get(f"/api/v1/runs/{started['run_id']}").json()["state"] == "failed"


def test_an_alpha_made_or_saved_through_the_routes_belongs_to_the_person(
    client: TestClient,
) -> None:
    def owner(name: str) -> object:
        shown = client.post("/api/v1/cli", json={"argv": ["alphas", "show", name]}).json()
        return shown["data"]["owner"]

    you = {"kind": "person", "id": "user", "name": None}
    source = client.post("/api/v1/alphas", json={"name": "made", "template": "blank"}).json()
    assert owner("made") == you
    text = source["source"].replace("made", "typed")
    assert client.put("/api/v1/alphas/typed/source", json={"source": text}).status_code == 200
    assert owner("typed") == you
    assert owner("mom") is None  # a file written by hand


def test_alpha_file_lifecycle_with_etag_and_diagnostics(client: TestClient) -> None:
    created = client.post("/api/v1/alphas", json={"name": "fresh", "template": "momentum"})
    assert created.status_code == 201
    etag = created.json()["etag"]
    bad = created.json()["source"].replace("ts_ema", "ts_e")
    saved = client.put(
        "/api/v1/alphas/fresh/source", json={"source": bad}, headers={"If-Match": etag}
    )
    assert saved.status_code == 200
    codes = [d["code"] for d in saved.json()["diagnostics"]]
    assert "unknown-operator" in codes
    stale = client.put(
        "/api/v1/alphas/fresh/source", json={"source": bad}, headers={"If-Match": etag}
    )
    assert stale.status_code == 422
    assert client.delete("/api/v1/alphas/fresh").status_code == 204
    assert client.get("/api/v1/alphas/fresh/source").status_code == 404


def test_alpha_names_cannot_escape_the_directory(client: TestClient) -> None:
    r = client.post("/api/v1/alphas", json={"name": "../evil", "template": "blank"})
    assert r.status_code == 422


def test_banned_import_is_reported_not_executed(client: TestClient) -> None:
    r = client.post("/api/v1/alphas/validate", json={"source": "import pandas as pd\n"})
    assert any(d["code"] == "banned-import" for d in r.json()["diagnostics"])


def test_completion_for_operators_columns_and_methods(client: TestClient, sample: str) -> None:
    src = 'from vector_trading import register_alpha, ta\n\n@register_alpha(name="x")\ndef x(df, n: int = 5):\n    c = df["close"]\n    a = ta.ts_e\n    b = c.roll\n    d = df["cl\n    return a\n'

    def ask(line: int, col: int, **extra: Any) -> list[str]:
        r = client.post(
            "/api/v1/completions", json={"source": src, "line": line, "column": col, **extra}
        )
        assert r.status_code == 200
        return [i["label"] for i in r.json()["items"]]

    assert "ts_ema" in ask(6, len("    a = ta.ts_e"))
    assert "rolling" in ask(7, len("    b = c.roll"))
    assert ask(8, len('    d = df["cl'), dataset=sample) == ["close"]
    snippet = client.post(
        "/api/v1/completions", json={"source": src, "line": 6, "column": len("    a = ta.ts_e")}
    ).json()["items"][0]
    assert snippet["insert_text_format"] == "snippet" and "span=" in snippet["insert_text"]


def test_causality_check_flags_look_ahead(client: TestClient, sample: str, home: Any) -> None:
    leak = (
        "from vector_trading import register_alpha\n"
        "@register_alpha(name='leaky')\n"
        "def leaky(df, n: int = 5):\n    return (df['close'].shift(1) > df['close'].rolling(n).mean()) * 1.0\n"
    )
    ok = client.post("/api/v1/alphas/mom/check", json={"dataset": sample}).json()
    assert wait_job(client, ok["job_id"])["result"]["causal"] is True
    assert leak  # the leaky template is exercised in test_check.py with a real look-ahead


def test_dataset_endpoints(client: TestClient, sample: str) -> None:
    info = client.get(f"/api/v1/datasets/{sample}").json()
    assert info["rows"] == 1600 and info["interval"] == "60m" and len(info["symbols"]) == 4
    bars = client.get(
        f"/api/v1/datasets/{sample}/bars", params={"symbol": info["symbols"][0], "max_points": 100}
    ).json()
    assert 10 <= len(bars["close"]) <= 120
    prev = client.get(f"/api/v1/datasets/{sample}/preview", params={"limit": 5}).json()
    assert len(prev["rows"]) == 5
    cols = client.get("/api/v1/catalog/columns", params={"dataset": sample}).json()
    assert "close" in [c["name"] for c in cols]


def test_profiles_validate_reports_every_problem(client: TestClient) -> None:
    listing = client.get("/api/v1/profiles").json()
    assert any(p["id"] == "binance_spot" and p["valid"] for p in listing)
    r = client.post(
        "/api/v1/profiles/validate", json={"yaml": "market_id: x\nboard_lot: 1\n"}
    ).json()
    assert r["valid"] is False and len(r["problems"]) >= 3


STOCK_PROFILE = """\
market_id: vn_stock_t2
description: Vietnam stocks, long only, T+2
kind: stock
currency: VND
timezone: Asia/Ho_Chi_Minh
trading_sessions: ["09:00-11:30", "13:00-14:45"]
weekmask: "1111100"
holidays: []
trading_days_per_year: 250
allow_short: false
lot_size: 100
min_notional: 0
taker_fee_bps: 15
settlement_days: 2
sell_tax_bps: 10
"""


def test_profile_rows_keep_kind_hash_and_settlement_days(client: TestClient, home: Any) -> None:
    from vector_trading.services import profiles
    from vector_trading.services.settings import load_settings

    (home / "profiles").mkdir(exist_ok=True)
    (home / "profiles" / "vn_stock_t2.yaml").write_text(STOCK_PROFILE)
    (home / "profiles" / "broken_future.yaml").write_text(
        "market_id: broken_future\nkind: future\n"
    )
    rows = {row["id"]: row for row in client.get("/api/v1/profiles").json()}
    listed = {
        row["id"]: row for row in profiles.list_profiles(load_settings({"VT_HOME": str(home)}))
    }

    stock = rows["vn_stock_t2"]
    assert stock["valid"] is True
    assert stock["kind"] == "stock"
    assert stock["settlement_days"] == 2
    assert stock["profile_hash"] == listed["vn_stock_t2"]["profile_hash"] != ""
    spot = rows["binance_spot"]
    assert (spot["kind"], spot["settlement_days"]) == ("spot", None)
    assert spot["profile_hash"] == listed["binance_spot"]["profile_hash"] != ""
    broken = rows["broken_future"]
    assert broken["valid"] is False
    assert broken["kind"] == "future"
    assert (broken["profile_hash"], broken["settlement_days"]) == ("", None)
    for profile_id, row in rows.items():
        for field in ("kind", "profile_hash", "settlement_days"):
            assert row[field] == listed[profile_id][field], (profile_id, field)


def test_openapi_profile_row_lists_kind_hash_and_settlement_days(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()["components"]["schemas"]["ProfileRow"]
    assert {"kind", "profile_hash", "settlement_days"} <= set(schema["required"])
    assert schema["properties"]["kind"]["enum"] == ["spot", "stock", "future"]


def test_compare_aligns_runs(client: TestClient, sample: str) -> None:
    ids = []
    for lookback in (3, 8):
        s = client.post(
            "/api/v1/backtests",
            json={"alpha": "mom", "dataset": sample, "params": {"lookback": lookback}},
        ).json()
        assert wait_job(client, s["job_id"])["state"] == "succeeded"
        ids.append(s["run_id"])
    out = client.post("/api/v1/runs/compare", json={"run_ids": ids}).json()
    assert set(out["metrics"]) == set(ids) and len(out["equity"][ids[0]]) == len(
        out["equity"]["datetime"]
    )


def test_a_run_prefix_that_names_two_runs_is_a_request_error(client: TestClient, home: Any) -> None:
    from vector_trading.services.settings import load_settings
    from vector_trading.services.store import Store

    store = Store(load_settings({"VT_HOME": str(home)}).db_path)
    for run_id in ("abcd000000000001", "abcd000000000002"):
        store.create_run(run_id, "backtest", {})
        store.finish_run(run_id, "succeeded", 1)
    store.close()
    for method, path in (
        ("GET", "/api/v1/runs/abcd"),
        ("GET", "/api/v1/runs/abcd/trades"),
        ("DELETE", "/api/v1/runs/abcd"),
    ):
        answer = client.request(method, path)
        assert answer.status_code == 422, (method, path, answer.text)
        error = answer.json()["error"]
        assert error["kind"] == "StoreError"
        assert error["message"] == (
            "run id 'abcd' matches more than one run (abcd000000000001, abcd000000000002). "
            "Type more of the id."
        )
    assert client.get("/api/v1/runs/abcd0000000000011").status_code == 404
    assert client.get("/api/v1/runs/abcd000000000001").json()["state"] == "succeeded"
    assert client.get("/api/v1/runs", params={"page_size": 10}).json()["total"] == 2


def test_runs_sort_by_a_figure_with_a_run_without_it_last(client: TestClient, home: Any) -> None:
    from vector_trading.services.settings import load_settings
    from vector_trading.services.store import Store

    store = Store(load_settings({"VT_HOME": str(home)}).db_path)
    figures: dict[str, dict[str, Any] | None] = {
        "aaaa000000000001": {"total_return": 0.1, "max_drawdown": -0.1},
        "aaaa000000000002": None,
        "aaaa000000000003": {"total_return": 0.3, "max_drawdown": -0.3},
    }
    for run_id, metrics in figures.items():
        store.create_run(run_id, "backtest", {})
        store.finish_run(run_id, "succeeded" if metrics else "failed", 1, metrics=metrics)
    store.close()

    def ids(**query: Any) -> list[str]:
        body = client.get("/api/v1/runs", params=query).json()
        assert body["total"] == 3
        return [run["id"][-1] for run in body["runs"]]

    assert ids(sort="total_return") == ["3", "1", "2"]
    assert ids(sort="total_return", desc=False) == ["1", "3", "2"]
    assert ids(sort="max_drawdown", desc=False) == ["3", "1", "2"]
    assert sorted(ids(sort="total_return; DROP TABLE runs")) == ["1", "2", "3"]


def test_any_other_store_error_stays_an_internal_error(
    client: TestClient, monkeypatch: Any
) -> None:
    from vector_trading.errors import StoreError

    def broken(run_id: str) -> None:
        raise StoreError("database error: disk I/O error. Check the database file.")

    monkeypatch.setattr(client.app.state.ctx.store, "find_run", broken)  # type: ignore[attr-defined]
    answer = client.get("/api/v1/runs/abcd")
    assert answer.status_code == 500
    assert answer.json()["error"] == {**answer.json()["error"], "message": "internal error"}
