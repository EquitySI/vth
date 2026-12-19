"""A backtest started with ``unsafe_imports`` is never reused (Spec 12 section 5.2).

The modules an alpha imports with ``--unsafe-imports`` are not part of ``config_hash``, so such
a run stores the never-reuse mark (``diagnostics.reuse``), as a run whose custom operators
changed does, and says why in ``not_reused``. A later run with the same config runs again, with
or without the flag; a stored run whose request has ``unsafe_imports`` is refused even without
the mark; and a run with the flag never takes a stored result. Runs without the flag keep
reusing each other as before.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

import vector_trading
from vector_trading.host import registry
from vector_trading.services import backtest as backtest_service
from vector_trading.services import data as data_service
from vector_trading.services import optimize as optimize_service
from vector_trading.services.run_reuse import UNSAFE_IMPORTS, never_reuse, unsafe_run
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.store import Store
from vector_trading.ta import clear_custom

PROFILES = Path(vector_trading.__file__).resolve().parent / "profiles"
DATASET = "reuse_panel"

PLAIN = """from vector_trading import register_alpha


@register_alpha(name="plain")
def plain(df, lookback: int = 10):
    return (df["close"].pct_change(lookback) > 0.0) * 1.0
"""

#: An alpha that imports a module outside the alpha API: it loads only with the check off.
IMPORTS = """import json

from vector_trading import register_alpha


@register_alpha(name="imports")
def imports(df, lookback: int = 10):
    lookback = json.loads(json.dumps(lookback))
    return (df["close"].pct_change(lookback) > 0.0) * 1.0
"""


# ---- the rule ------------------------------------------------------------------------------------


def test_only_a_request_with_unsafe_imports_true_is_unsafe() -> None:
    assert unsafe_run({"alpha": "a", "unsafe_imports": True}) == UNSAFE_IMPORTS
    assert "--unsafe-imports" in UNSAFE_IMPORTS
    for request in ({"alpha": "a"}, {"unsafe_imports": False}, {"unsafe_imports": None}, None):
        assert unsafe_run(request) is None


def test_never_reuse_reads_the_mark_the_diagnostics_and_the_request() -> None:
    clean = {"diagnostics": {"bars": 3}, "request": {"alpha": "a"}}
    assert never_reuse(clean) is False
    assert never_reuse({**clean, "request": {"alpha": "a", "unsafe_imports": True}}) is True
    assert never_reuse({**clean, "diagnostics": {"reuse": "never: x"}}) is True
    assert never_reuse({**clean, "diagnostics": None}) is True
    assert never_reuse(None) is True


# ---- run_backtest ----------------------------------------------------------------------------------


def _restart() -> None:
    """What a new process starts with: no alpha, no custom operator, no load recorded."""
    registry.clear()
    clear_custom()


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    _restart()
    (tmp_path / "alphas").mkdir()
    (tmp_path / "alphas" / "plain.py").write_text(PLAIN)
    (tmp_path / "profiles").mkdir()
    shutil.copy(PROFILES / "binance_spot.yaml", tmp_path / "profiles" / "binance_spot.yaml")
    loaded = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    data_service.generate_sample(loaded, DATASET, symbols=3, bars_per_symbol=200)
    monkeypatch.setattr(registry, "_unsafe_granted", True)  # as after a person typed the flag
    yield loaded
    _restart()


@pytest.fixture
def store(settings: Settings) -> Iterator[Store]:
    opened = Store(settings.db_path)
    yield opened
    opened.close()


def _backtest(
    settings: Settings, store: Store, alpha: str = "plain", unsafe: bool = False
) -> dict[str, Any]:
    request: dict[str, Any] = {"alpha": alpha, "dataset": DATASET}
    if unsafe:
        request["unsafe_imports"] = True
    return backtest_service.run_backtest(settings, store, request, reuse=True)


def _row(settings: Settings, run_id: str) -> dict[str, Any]:
    conn = sqlite3.connect(settings.db_path)
    conn.row_factory = sqlite3.Row
    try:
        return dict(conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone())
    finally:
        conn.close()


def _ran(out: dict[str, Any], *before: dict[str, Any]) -> None:
    assert "reused" not in out
    assert out["run_id"] not in {b["run_id"] for b in before}


def test_a_run_with_unsafe_imports_stores_the_mark_and_runs_again(
    settings: Settings, store: Store
) -> None:
    first = _backtest(settings, store, unsafe=True)
    row = _row(settings, first["run_id"])
    assert row["state"] == "succeeded"
    assert json.loads(row["request_json"])["unsafe_imports"] is True
    mark = json.loads(row["diagnostics_json"])["reuse"]
    assert mark == f"never: {UNSAFE_IMPORTS}"
    assert first["diagnostics"]["reuse"] == mark
    assert first["not_reused"] == UNSAFE_IMPORTS
    second = _backtest(settings, store, unsafe=True)
    _ran(second, first)
    assert _row(settings, second["run_id"])["config_hash"] == row["config_hash"]
    assert second["metrics"] == first["metrics"]


def test_a_run_without_the_flag_runs_again_after_an_unsafe_one_then_reuses(
    settings: Settings, store: Store
) -> None:
    unsafe = _backtest(settings, store, unsafe=True)
    safe = _backtest(settings, store)
    _ran(safe, unsafe)
    assert "not_reused" not in safe
    assert "reuse" not in json.loads(_row(settings, safe["run_id"])["diagnostics_json"])
    again = _backtest(settings, store)
    assert again["reused"] is True and again["run_id"] == safe["run_id"]


def test_a_run_with_the_flag_never_takes_a_stored_result(settings: Settings, store: Store) -> None:
    safe = _backtest(settings, store)
    assert _backtest(settings, store)["run_id"] == safe["run_id"]  # reuse works without the flag
    unsafe = _backtest(settings, store, unsafe=True)
    _ran(unsafe, safe)
    assert "reused" not in unsafe and unsafe["not_reused"] == UNSAFE_IMPORTS


def test_a_stored_unsafe_run_without_the_mark_is_never_reused(
    settings: Settings, store: Store
) -> None:
    first = _backtest(settings, store)
    conn = sqlite3.connect(settings.db_path)
    try:
        request = json.dumps({"alpha": "plain", "dataset": DATASET, "unsafe_imports": True})
        conn.execute("UPDATE runs SET request_json=? WHERE id=?", (request, first["run_id"]))
        conn.commit()
    finally:
        conn.close()
    _ran(_backtest(settings, store), first)


def test_an_alpha_that_imports_a_module_is_never_reused(settings: Settings, store: Store) -> None:
    (Path(settings.alphas_dir) / "imports.py").write_text(IMPORTS)
    first = _backtest(settings, store, "imports", unsafe=True)
    assert first["not_reused"] == UNSAFE_IMPORTS
    _restart()  # a new process loads the file again
    second = _backtest(settings, store, "imports", unsafe=True)
    _ran(second, first)


def test_a_stored_unsafe_optimization_is_never_reused(settings: Settings, store: Store) -> None:
    request = {"alpha": "plain", "dataset": DATASET, "grid": {"lookback": [5, 10]}}
    unsafe = {**request, "unsafe_imports": True}
    first = optimize_service.run_optimization(settings, store, unsafe, reuse=True)
    safe = optimize_service.run_optimization(settings, store, dict(request), reuse=True)
    _ran(safe, first)
    again = optimize_service.run_optimization(settings, store, dict(request), reuse=True)
    assert again["reused"] is True and again["run_id"] == safe["run_id"]
