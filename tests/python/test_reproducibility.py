"""Run reproducibility and reuse (Spec 12 section 5.2, Spec 13 section 4.2).

Every stored run records ``config_hash``, ``config_json`` and ``engine_version``. The CLI looks a
``config_hash`` up before running and reuses a succeeded run with it; ``--rerun`` forces a new
one. A ``compare`` is stored as one run with ``raw``, ``managed`` and ``benchmark`` artifacts. The
data fingerprint is ``"vt1:" + sha256`` of the file, or of its size and its first and last 64 MiB
for a file over 256 MiB.
"""

from __future__ import annotations

import hashlib
import io
import json
import shutil
import sqlite3
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

import vector_trading
from vector_trading.cli.main import app
from vector_trading.host import registry
from vector_trading.server.app import create_app
from vector_trading.services import backtest as backtest_service
from vector_trading.services import compare as compare_service
from vector_trading.services import data as data_service
from vector_trading.services import optimize as optimize_service
from vector_trading.services import store_recover
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.store import Store
from vector_trading.ta import clear_custom

pytestmark = pytest.mark.integration

PROFILES = Path(vector_trading.__file__).resolve().parent / "profiles"

ALPHA = """
from vector_trading import register_alpha, ta


@register_alpha(name="repro_mom")
def repro_mom(df, lookback: int = 10, ema_span: int = 20, top_pct: float = 0.5):
    trend = df["close"] > ta.ts_ema(df["close"], span=ema_span)
    ranks = ta.cs_rank(df["close"].pct_change(lookback))
    return ((ranks >= (1.0 - top_pct)) & trend) * 1.0


@register_alpha(name="repro_twin")
def repro_twin(df, lookback: int = 10, ema_span: int = 20, top_pct: float = 0.5):
    trend = df["close"] > ta.ts_ema(df["close"], span=ema_span)
    ranks = ta.cs_rank(df["close"].pct_change(lookback))
    return ((ranks >= (1.0 - top_pct)) & trend) * 1.0
"""

DATASET = "repro_panel"


@pytest.fixture
def home(tmp_path: Path) -> Iterator[Path]:
    """A home with the alpha file, a user profile and a CSV dataset (a byte of it can change)."""
    registry.clear()
    clear_custom()
    (tmp_path / "alphas").mkdir()
    (tmp_path / "alphas" / "repro.py").write_text(ALPHA)
    (tmp_path / "profiles").mkdir()
    shutil.copy(PROFILES / "binance_spot.yaml", tmp_path / "profiles" / "repro_prof.yaml")
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    data_service.generate_sample(settings, "repro_src", symbols=4, bars_per_symbol=400)
    frame = pl.read_parquet(settings.data_dir / "repro_src.parquet")
    frame.write_csv(settings.data_dir / f"{DATASET}.csv")
    yield tmp_path
    registry.clear()


@pytest.fixture
def settings(home: Path) -> Settings:
    return load_settings({"VT_HOME": str(home)}).ensure()


@pytest.fixture
def store(settings: Settings) -> Iterator[Store]:
    opened = Store(settings.db_path)
    yield opened
    opened.close()


def _request(**changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {"alpha": "repro_mom", "dataset": DATASET, "profile": "repro_prof"}
    base.update(changes)
    return base


def _backtest(settings: Settings, store: Store, **changes: Any) -> dict[str, Any]:
    return backtest_service.run_backtest(settings, store, _request(**changes), reuse=True)


def _row(settings: Settings, run_id: str) -> dict[str, Any]:
    conn = sqlite3.connect(settings.db_path)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        return dict(row)
    finally:
        conn.close()


def _count(settings: Settings) -> int:
    conn = sqlite3.connect(settings.db_path)
    try:
        return int(conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0])
    finally:
        conn.close()


def _change_one_byte(path: Path) -> None:
    """Swap one digit of the last CSV line, so the file stays a valid panel."""
    data = bytearray(path.read_bytes())
    at = len(data.rstrip(b"\n")) - 1
    assert chr(data[at]).isdigit(), data[at - 20 : at + 1]
    data[at] = ord("1") if data[at] != ord("1") else ord("2")
    path.write_bytes(bytes(data))


# ---- the data fingerprint --------------------------------------------------------------------


MIB = 1 << 20


def test_the_fingerprint_starts_with_vt1_and_is_the_sha256_of_a_small_file(
    settings: Settings,
) -> None:
    path = settings.data_dir / f"{DATASET}.csv"
    info = data_service.dataset_info(settings, DATASET)
    assert info["fingerprint"].startswith("vt1:")
    assert info["fingerprint"] == "vt1:" + hashlib.sha256(path.read_bytes()).hexdigest()


def test_one_changed_byte_changes_the_fingerprint(settings: Settings) -> None:
    before = data_service.dataset_info(settings, DATASET)["fingerprint"]
    _change_one_byte(settings.data_dir / f"{DATASET}.csv")
    after = data_service.dataset_info(settings, DATASET)["fingerprint"]
    assert before != after and after.startswith("vt1:")


def _sparse(path: Path, size: int, marks: dict[int, bytes] | None = None) -> Path:
    """A file of ``size`` bytes that takes almost no disk: zeros except at ``marks``."""
    with path.open("wb") as handle:
        handle.truncate(size)
        for offset, value in (marks or {}).items():
            handle.seek(offset)
            handle.write(value)
    return path


def _large_rule(path: Path) -> str:
    size = path.stat().st_size
    with path.open("rb") as handle:
        head = handle.read(64 * MIB)
        handle.seek(size - 64 * MIB)
        tail = handle.read(64 * MIB)
    digest = hashlib.sha256(size.to_bytes(8, "big") + head + tail).hexdigest()
    return "vt1:" + digest


def test_a_file_of_exactly_256_mib_is_hashed_whole(tmp_path: Path) -> None:
    path = _sparse(tmp_path / "edge.bin", 256 * MIB, {128 * MIB: b"x"})
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(8 * MIB), b""):
            digest.update(chunk)
    assert data_service.fingerprint_file(path) == "vt1:" + digest.hexdigest()


def test_a_file_one_byte_over_256_mib_hashes_size_head_and_tail(tmp_path: Path) -> None:
    path = _sparse(tmp_path / "big.bin", 256 * MIB + 1, {0: b"h", 256 * MIB: b"t"})
    assert data_service.fingerprint_file(path) == _large_rule(path)


def test_a_large_file_fingerprint_sees_the_head_the_tail_and_the_size(tmp_path: Path) -> None:
    size = 300 * MIB
    base = data_service.fingerprint_file(_sparse(tmp_path / "a.bin", size))
    head = data_service.fingerprint_file(_sparse(tmp_path / "b.bin", size, {64 * MIB - 1: b"1"}))
    tail = data_service.fingerprint_file(_sparse(tmp_path / "c.bin", size, {size - 64 * MIB: b"1"}))
    middle = data_service.fingerprint_file(_sparse(tmp_path / "d.bin", size, {64 * MIB: b"1"}))
    longer = data_service.fingerprint_file(_sparse(tmp_path / "e.bin", size + 1))
    assert len({base, head, tail, longer}) == 4
    assert middle == base  # the rule of Spec 14 section 5: bytes between are not read


# ---- reuse -----------------------------------------------------------------------------------


def test_a_backtest_stores_config_hash_config_json_and_engine_version(
    settings: Settings, store: Store
) -> None:
    result = _backtest(settings, store)
    row = _row(settings, result["run_id"])
    assert row["config_hash"] == hashlib.sha256(row["config_json"].encode()).hexdigest()
    config = json.loads(row["config_json"])
    info = data_service.dataset_info(settings, DATASET)
    assert config["alpha"] == "repro_mom"
    assert config["data_fingerprint"] == info["fingerprint"] == row["dataset_fingerprint"]
    assert row["engine_version"] == vector_trading.__version__ == config["engine_version"]
    for key in ("source_sha", "params", "profile", "config", "risk", "split"):
        assert key in config


def test_the_result_carries_the_reproducibility_fields(settings: Settings, store: Store) -> None:
    result = _backtest(settings, store, params={"lookback": 5})
    assert result["alpha_name"] == "repro_mom"
    assert result["params"] == {"lookback": 5, "ema_span": 20, "top_pct": 0.5}
    assert result["data_fingerprint"] == data_service.dataset_info(settings, DATASET)["fingerprint"]
    assert result["engine_version"] == vector_trading.__version__


def test_the_same_backtest_twice_reuses_the_stored_run(settings: Settings, store: Store) -> None:
    first = _backtest(settings, store)
    second = _backtest(settings, store)
    assert "reused" not in first
    assert second["reused"] is True and second["run_id"] == first["run_id"]
    assert second["metrics"] == first["metrics"]
    assert second["assumptions"] == first["assumptions"]
    assert _count(settings) == 1


def test_reuse_is_off_unless_asked(settings: Settings, store: Store) -> None:
    first = backtest_service.run_backtest(settings, store, _request())
    second = backtest_service.run_backtest(settings, store, _request())
    assert first["run_id"] != second["run_id"] and "reused" not in second
    assert (
        _row(settings, first["run_id"])["config_hash"]
        == _row(settings, second["run_id"])["config_hash"]
    )


EDITOR = ALPHA.split('\n\n\n@register_alpha(name="repro_twin")')[0]

#: One change per input of ``config_hash`` (Spec 12 section 5.2, plus the extra inputs).
CHANGES: dict[str, Callable[[Path], dict[str, Any]]] = {
    "alpha name": lambda home: {"alpha": "repro_twin"},
    "parameters": lambda home: {"params": {"lookback": 5}},
    "profile name": lambda home: {"profile": "binance_spot"},
    "BacktestConfig": lambda home: {"config": {"slippage_bps": 9.0}},
    "RiskConfig": lambda home: {"risk": {"stop_loss_pct": 0.05}},
    "symbols": lambda home: {"range": {"symbols": ["S0001", "S0002"]}},
    "range end": lambda home: {"range": {"to": "2024-01-10T00:00:00Z"}},
    "sectors": lambda home: {"sectors": {"S0001": "a"}},
}


@pytest.mark.parametrize("name", list(CHANGES))
def test_each_input_changes_the_hash_and_is_not_reused(
    name: str, home: Path, settings: Settings, store: Store
) -> None:
    first = _backtest(settings, store)
    symbols = data_service.dataset_info(settings, DATASET)["symbols"]
    change = CHANGES[name](home)
    if name == "symbols":
        change = {"range": {"symbols": symbols[:2]}}
    if name == "sectors":
        change = {"sectors": {s: ("a" if i % 2 else "b") for i, s in enumerate(symbols)}}
    if name == "range end":
        end = data_service.dataset_info(settings, DATASET)["end"]
        change = {"range": {"to": end[:10] + "T00:00:00Z"}}
    second = _backtest(settings, store, **change)
    assert "reused" not in second and second["run_id"] != first["run_id"]
    assert (
        _row(settings, first["run_id"])["config_hash"]
        != _row(settings, second["run_id"])["config_hash"]
    )


def test_the_alpha_source_sha_changes_the_hash(settings: Settings, store: Store) -> None:
    first = _backtest(settings, store, alpha="repro_mom", source=EDITOR)
    edited = EDITOR + "\n# one more comment\n"
    second = _backtest(settings, store, alpha="repro_mom", source=edited)
    assert "reused" not in second
    a, b = _row(settings, first["run_id"]), _row(settings, second["run_id"])
    assert a["source_hash"] != b["source_hash"] and a["config_hash"] != b["config_hash"]
    assert _backtest(settings, store, alpha="repro_mom", source=edited)["reused"] is True


def test_the_profile_dict_changes_the_hash(home: Path, settings: Settings, store: Store) -> None:
    first = _backtest(settings, store)
    path = home / "profiles" / "repro_prof.yaml"
    text = path.read_text()
    edited = text.replace("taker_fee_bps: 10.0", "taker_fee_bps: 12.0")
    assert edited != text
    path.write_text(edited)
    second = _backtest(settings, store)
    assert "reused" not in second
    assert (
        _row(settings, first["run_id"])["config_hash"]
        != _row(settings, second["run_id"])["config_hash"]
    )


def test_one_changed_byte_changes_data_fingerprint_and_config_hash(
    settings: Settings, store: Store
) -> None:
    first = _backtest(settings, store)
    _change_one_byte(settings.data_dir / f"{DATASET}.csv")
    second = _backtest(settings, store)
    assert "reused" not in second
    a, b = _row(settings, first["run_id"]), _row(settings, second["run_id"])
    assert a["dataset_fingerprint"] != b["dataset_fingerprint"]
    assert a["config_hash"] != b["config_hash"]


def test_the_engine_version_changes_the_hash(
    settings: Settings, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = _backtest(settings, store)
    monkeypatch.setattr(vector_trading, "__version__", "999.0.0")
    second = _backtest(settings, store)
    assert "reused" not in second
    b = _row(settings, second["run_id"])
    assert b["engine_version"] == "999.0.0"
    assert _row(settings, first["run_id"])["config_hash"] != b["config_hash"]


def test_no_check_changes_the_hash(settings: Settings, store: Store) -> None:
    first = _backtest(settings, store)
    second = _backtest(settings, store, config={"check": False})
    assert "reused" not in second and second["run_id"] != first["run_id"]


def _stored_hash(settings: Settings, store: Store) -> tuple[str, str]:
    """``(config_hash, config_json)`` of the base request, with no run left that has it."""
    run = _backtest(settings, store)
    row = _row(settings, run["run_id"])
    assert store.delete_run(run["run_id"])
    return row["config_hash"], row["config_json"]


def _plant(store: Store, run_id: str, config_hash: str | None, config_json: str | None) -> None:
    store.create_run(
        run_id,
        "backtest",
        _request(),
        alpha="repro_mom",
        dataset=DATASET,
        profile="repro_prof",
        config_hash=config_hash,
        config_json=config_json,
        engine_version=vector_trading.__version__,
    )


@pytest.mark.parametrize("state", ["failed", "cancelled"])
def test_a_failed_or_cancelled_run_is_never_reused(
    state: str, settings: Settings, store: Store
) -> None:
    config_hash, config_json = _stored_hash(settings, store)
    _plant(store, "0" * 16, config_hash, config_json)
    store.finish_run("0" * 16, state, 1, error="boom" if state == "failed" else None)
    run = _backtest(settings, store)
    assert "reused" not in run and run["run_id"] != "0" * 16


def test_a_still_running_run_is_never_reused(settings: Settings, store: Store) -> None:
    config_hash, config_json = _stored_hash(settings, store)
    _plant(store, "1" * 16, config_hash, config_json)
    run = _backtest(settings, store)
    assert "reused" not in run and run["run_id"] != "1" * 16
    assert _row(settings, "1" * 16)["state"] == "running"


def test_an_interrupted_run_is_never_reused(settings: Settings, store: Store) -> None:
    config_hash, config_json = _stored_hash(settings, store)
    _plant(store, "2" * 16, config_hash, config_json)
    store.close()  # its process no longer owns the run
    reopened = Store(settings.db_path)
    try:
        assert store_recover.interrupt_dead_runs(settings.db_path) == ["2" * 16]
        assert _row(settings, "2" * 16)["error"] == "interrupted"
        run = _backtest(settings, reopened)
        assert "reused" not in run and run["run_id"] != "2" * 16
    finally:
        reopened.close()


def test_an_older_run_without_config_hash_is_never_reused(settings: Settings, store: Store) -> None:
    _stored_hash(settings, store)
    info = data_service.dataset_info(settings, DATASET)
    store.create_run(
        "3" * 16,
        "backtest",
        _request(),
        alpha="repro_mom",
        dataset=DATASET,
        dataset_fingerprint=info["fingerprint"],
        profile="repro_prof",
    )
    store.finish_run("3" * 16, "succeeded", 1, metrics={"total_return": 0.0})
    assert _row(settings, "3" * 16)["config_hash"] is None
    run = _backtest(settings, store)
    assert "reused" not in run and run["run_id"] != "3" * 16


def test_a_compare_is_never_reused_as_a_backtest(settings: Settings, store: Store) -> None:
    compared = compare_service.compare_backtest(settings, _request(), store=store)
    run = _backtest(settings, store)
    assert "reused" not in run and run["run_id"] != compared["run_id"]


def test_no_save_returns_the_events_and_stores_nothing(settings: Settings, store: Store) -> None:
    risk = {"stop_loss_pct": 0.01}
    result = _backtest(settings, store, save=False, risk=risk)
    assert isinstance(result["events"], list) and result["events"]
    assert _count(settings) == 0


# ---- optimize --------------------------------------------------------------------------------


def _optimize(settings: Settings, store: Store, **changes: Any) -> dict[str, Any]:
    request = _request(**{"grid": {"lookback": [5, 10]}, "test_frac": 0.3, **changes})
    return optimize_service.run_optimization(settings, store, request, reuse=True)


def test_the_same_optimization_twice_reuses_the_stored_run(
    settings: Settings, store: Store
) -> None:
    first = _optimize(settings, store)
    second = _optimize(settings, store)
    assert second["reused"] is True and second["run_id"] == first["run_id"]
    assert second["summary"] == first["summary"]
    assert second["best_params"] == first["best_params"]
    assert _count(settings) == 1


OPT_CHANGES: dict[str, dict[str, Any]] = {
    "grid": {"grid": {"lookback": [5, 12]}},
    "constraint": {"constraint": "lookback < 8"},
    "split": {"test_frac": 0.4},
    "objective": {"objective": "total_return"},
    "min trades": {"min_trades": 3},
}


@pytest.mark.parametrize("name", list(OPT_CHANGES))
def test_each_optimization_input_changes_the_hash(
    name: str, settings: Settings, store: Store
) -> None:
    first = _optimize(settings, store)
    second = _optimize(settings, store, **OPT_CHANGES[name])
    assert "reused" not in second and second["run_id"] != first["run_id"]
    assert (
        _row(settings, first["run_id"])["config_hash"]
        != _row(settings, second["run_id"])["config_hash"]
    )


# ---- compare ---------------------------------------------------------------------------------


def test_a_compare_is_stored_as_one_run_with_three_variants(
    settings: Settings, store: Store
) -> None:
    out = compare_service.compare_backtest(settings, _request(), store=store)
    run = store.get_run(out["run_id"])
    assert run["kind"] == "compare" and run["state"] == "succeeded"
    assert _count(settings) == 1
    stored = store.list_artifacts(out["run_id"])
    variants = {a["variant"] for a in stored}
    assert variants == {"raw", "managed", "benchmark"} == set(out["variants"])
    for variant in ("raw", "managed", "benchmark"):
        body = json.loads(store.get_artifact(out["run_id"], out["params_hash"], variant, "result"))
        assert body["metrics"] == out["variants"][variant]["metrics"]
        blob = store.get_artifact(out["run_id"], out["params_hash"], variant, "equity")
        equity = pl.read_parquet(io.BytesIO(blob))
        assert equity.height > 0 and "equity" in equity.columns
    formats = {(a["artifact_type"], a["format"]) for a in stored}
    assert ("equity", "parquet+zstd") in formats and ("result", "json") in formats
    row = _row(settings, out["run_id"])
    assert row["config_hash"] and row["engine_version"] == vector_trading.__version__


def test_a_compare_without_a_store_stores_nothing(settings: Settings, store: Store) -> None:
    out = compare_service.compare_backtest(settings, _request())
    assert "run_id" not in out and _count(settings) == 0


# ---- the CLI ---------------------------------------------------------------------------------


@pytest.fixture
def vth(home: Path) -> Callable[..., Any]:
    runner = CliRunner()

    def run(*args: str) -> Any:
        return runner.invoke(app, [*args, "--home", str(home)])

    return run


BACKTEST = ("backtest", "-a", "repro_mom", "-d", DATASET, "-p", "repro_prof")


def _data(out: Any) -> dict[str, Any]:
    assert out.exit_code == 0, out.stdout + out.stderr
    data: dict[str, Any] = json.loads(out.stdout)["data"]
    return data


def test_cli_the_same_command_twice_gives_one_run_and_a_notice(
    vth: Callable[..., Any], settings: Settings
) -> None:
    first = _data(vth(*BACKTEST, "--json"))
    again = vth(*BACKTEST)
    assert again.exit_code == 0, again.stdout + again.stderr
    assert f"reused run {first['run_id']}" in again.stderr
    assert again.stdout.rstrip("\n").split("\n")[-1] == f"run {first['run_id']}"
    second = _data(vth(*BACKTEST, "--json"))
    assert second["reused"] is True and second["run_id"] == first["run_id"]
    assert _count(settings) == 1


def test_cli_rerun_gives_a_new_run(vth: Callable[..., Any], settings: Settings) -> None:
    first = _data(vth(*BACKTEST, "--json"))
    second = _data(vth(*BACKTEST, "--rerun", "--json"))
    assert second["run_id"] != first["run_id"] and "reused" not in second
    assert _count(settings) == 2
    assert (
        _row(settings, first["run_id"])["config_hash"]
        == _row(settings, second["run_id"])["config_hash"]
    )


def test_cli_one_changed_byte_gives_a_new_run(vth: Callable[..., Any], settings: Settings) -> None:
    first = _data(vth(*BACKTEST, "--json"))
    _change_one_byte(settings.data_dir / f"{DATASET}.csv")
    second = _data(vth(*BACKTEST, "--json"))
    assert "reused" not in second and second["run_id"] != first["run_id"]
    a, b = _row(settings, first["run_id"]), _row(settings, second["run_id"])
    assert b["dataset_fingerprint"].startswith("vt1:")
    assert a["dataset_fingerprint"] != b["dataset_fingerprint"]
    assert a["config_hash"] != b["config_hash"]


def test_cli_optimize_reuses_and_reruns(vth: Callable[..., Any], settings: Settings) -> None:
    args = ("optimize", "-a", "repro_mom", "-d", DATASET, "-g", "lookback=[5,10]")
    first = _data(vth(*args, "--json"))
    second = _data(vth(*args, "--json"))
    assert second["reused"] is True and second["run_id"] == first["run_id"]
    assert second["steps"] == first["steps"]
    third = _data(vth(*args, "--rerun", "--json"))
    assert third["run_id"] != first["run_id"] and "reused" not in third
    assert _count(settings) == 2


def test_cli_compare_is_stored_with_three_variants(
    vth: Callable[..., Any], settings: Settings
) -> None:
    data = _data(vth("compare", "-a", "repro_mom", "-d", DATASET, "--json"))
    assert set(data["variants"]) == {"raw", "managed", "benchmark"}
    assert _count(settings) == 1
    store = Store(settings.db_path)
    try:
        variants = {a["variant"] for a in store.list_artifacts(data["run_id"])}
    finally:
        store.close()
    assert variants == {"raw", "managed", "benchmark"}


def test_cli_every_runs_reader_handles_a_compare_run(
    vth: Callable[..., Any], settings: Settings
) -> None:
    compared = _data(vth("compare", "-a", "repro_mom", "-d", DATASET, "--json"))["run_id"]
    backtest = _data(vth(*BACKTEST, "--json"))["run_id"]
    listed = _data(vth("runs", "list", "--json"))
    assert {r["id"]: r["kind"] for r in listed["items"]}[compared] == "compare"
    assert vth("runs", "list").exit_code == 0
    assert vth("runs", "list", "--kind", "compare", "--json").exit_code == 0
    shown = _data(vth("runs", "show", compared, "--json"))["run"]
    assert shown["kind"] == "compare" and shown["metrics"]["total_return"] is not None
    assert vth("runs", "show", compared).exit_code == 0
    exported = _data(
        vth("runs", "export", compared, "--what", "result", "--format", "json", "--json")
    )
    assert json.loads(exported["content"])["id"] == compared
    for what in ("equity", "trades", "positions"):
        assert vth("runs", "export", compared, "--what", what).exit_code == 1
        assert vth("runs", "series", compared, "--what", what).exit_code == 1
    assert vth("runs", "steps", compared).exit_code == 1
    side_by_side = _data(vth("runs", "compare", compared, backtest, "--json"))
    assert set(side_by_side["metrics"]) == {compared, backtest}
    assert _data(vth("runs", "delete", compared, "--yes", "--json"))["deleted"] == compared
    conn = sqlite3.connect(settings.db_path)
    try:
        left = conn.execute("SELECT COUNT(*) FROM run_artifacts WHERE run_id=?", (compared,))
        assert left.fetchone()[0] == 0
    finally:
        conn.close()


# ---- the API ---------------------------------------------------------------------------------


@pytest.fixture
def client(home: Path) -> Iterator[TestClient]:
    api = create_app(load_settings({"VT_HOME": str(home)}), web_dist=home / "no_ui")
    with TestClient(api) as c:
        yield c


def _wait(client: TestClient, job_id: str) -> dict[str, Any]:
    end = time.time() + 60
    while time.time() < end:
        job: dict[str, Any] = client.get(f"/api/v1/jobs/{job_id}").json()
        if job["state"] in ("succeeded", "failed", "cancelled"):
            return job
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_the_api_runs_fresh_and_stores_config_hash(client: TestClient, settings: Settings) -> None:
    ids = []
    for _ in range(2):
        started = client.post("/api/v1/backtests", json=_request()).json()
        assert _wait(client, started["job_id"])["state"] == "succeeded"
        ids.append(started["run_id"])
    a, b = (_row(settings, i) for i in ids)
    assert a["id"] != b["id"] and a["config_hash"] and a["config_hash"] == b["config_hash"]


def test_every_api_run_route_handles_a_compare_run(client: TestClient, settings: Settings) -> None:
    store = Store(settings.db_path)
    try:
        compared = compare_service.compare_backtest(settings, _request(), store=store)["run_id"]
    finally:
        store.close()
    started = client.post("/api/v1/backtests", json=_request()).json()
    assert _wait(client, started["job_id"])["state"] == "succeeded"
    listed = client.get("/api/v1/runs").json()
    assert compared in {r["id"] for r in listed["runs"]}
    assert client.get("/api/v1/runs", params={"kind": "compare"}).json()["total"] == 1
    run = client.get(f"/api/v1/runs/{compared}")
    assert run.status_code == 200 and run.json()["kind"] == "compare"
    assert client.get(f"/api/v1/runs/{compared}/equity").status_code == 404
    assert client.get(f"/api/v1/runs/{compared}/positions").status_code == 404
    trades = client.get(f"/api/v1/runs/{compared}/trades")
    assert trades.status_code == 200 and trades.json()["total"] == 0
    assert client.get(f"/api/v1/optimizations/{compared}").status_code == 404
    pair = client.post("/api/v1/runs/compare", json={"run_ids": [compared, started["run_id"]]})
    assert pair.status_code == 200, pair.text
    library = client.get("/api/v1/alphas/library")
    assert library.status_code == 200, library.text
    row = next(r for r in library.json() if r["name"] == "repro_mom")
    assert row["runs"] == 1 and row["metrics_run"] == started["run_id"]
    assert compared not in json.dumps(library.json())
    assert client.delete(f"/api/v1/runs/{compared}").status_code == 204
