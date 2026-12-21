"""An optimization started with ``unsafe_imports`` is never reused (Spec 12 section 5.2).

The modules an alpha imports with ``--unsafe-imports`` are not part of ``config_hash``, so a grid
or walk-forward run with the flag looks up no stored result, stores the never-reuse mark
(``diagnostics.reuse``) and says why in ``not_reused``, as a backtest does. Runs without the
flag keep reusing each other.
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
from vector_trading.services import data as data_service
from vector_trading.services import optimize as optimize_service
from vector_trading.services.run_reuse import UNSAFE_IMPORTS
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.store import Store
from vector_trading.ta import clear_custom

PROFILES = Path(vector_trading.__file__).resolve().parent / "profiles"
DATASET = "unsafe_reuse_panel"

PLAIN = """from vector_trading import register_alpha


@register_alpha(name="plain")
def plain(df, lookback: int = 10):
    return (df["close"].pct_change(lookback) > 0.0) * 1.0
"""

GRID = {"lookback": [5, 10]}
WALK = {"mode": "rolling", "window_bars": 80, "step_bars": 40}


def _restart() -> None:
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


def _optimize(settings: Settings, store: Store, walk: bool, unsafe: bool) -> dict[str, Any]:
    request: dict[str, Any] = {"alpha": "plain", "dataset": DATASET, "grid": GRID}
    if walk:
        request["walk_forward"] = WALK
    if unsafe:
        request["unsafe_imports"] = True
    return optimize_service.run_optimization(settings, store, request, reuse=True)


def _diagnostics(settings: Settings, run_id: str) -> dict[str, Any]:
    conn = sqlite3.connect(settings.db_path)
    try:
        row = conn.execute("SELECT diagnostics_json FROM runs WHERE id=?", (run_id,)).fetchone()
    finally:
        conn.close()
    found: dict[str, Any] = json.loads(row[0])
    return found


@pytest.mark.parametrize("walk", [False, True], ids=["grid", "walk_forward"])
def test_a_run_with_unsafe_imports_runs_again_and_stores_the_mark(
    settings: Settings, store: Store, walk: bool
) -> None:
    first = _optimize(settings, store, walk, unsafe=True)
    assert first["not_reused"] == UNSAFE_IMPORTS
    assert _diagnostics(settings, first["run_id"])["reuse"] == f"never: {UNSAFE_IMPORTS}"
    second = _optimize(settings, store, walk, unsafe=True)
    assert "reused" not in second
    assert second["run_id"] != first["run_id"]
    assert second["not_reused"] == UNSAFE_IMPORTS
    assert second["summary"] == first["summary"]
    assert second["best_params"] == first["best_params"]


@pytest.mark.parametrize("walk", [False, True], ids=["grid", "walk_forward"])
def test_a_run_without_the_flag_is_reused(settings: Settings, store: Store, walk: bool) -> None:
    first = _optimize(settings, store, walk, unsafe=False)
    assert "not_reused" not in first
    assert "reuse" not in _diagnostics(settings, first["run_id"])
    second = _optimize(settings, store, walk, unsafe=False)
    assert second["reused"] is True and second["run_id"] == first["run_id"]


@pytest.mark.parametrize("walk", [False, True], ids=["grid", "walk_forward"])
def test_a_run_with_the_flag_never_takes_a_stored_result(
    settings: Settings, store: Store, walk: bool
) -> None:
    safe = _optimize(settings, store, walk, unsafe=False)
    unsafe = _optimize(settings, store, walk, unsafe=True)
    assert "reused" not in unsafe and unsafe["run_id"] != safe["run_id"]
    assert unsafe["not_reused"] == UNSAFE_IMPORTS
    after = _optimize(settings, store, walk, unsafe=False)  # the newest run holds the mark
    assert "reused" not in after and after["run_id"] not in {safe["run_id"], unsafe["run_id"]}
    again = _optimize(settings, store, walk, unsafe=False)
    assert again["reused"] is True and again["run_id"] == after["run_id"]
