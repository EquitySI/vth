"""Unit tests for grid expansion, constraints, and SQLite snapshot store."""

import os
from vector_trading.optimize.grid import expand_grid, parse_grid_spec
from vector_trading.optimize.snapshots import SnapshotStore


def test_parse_grid_spec():
    k1, v1 = parse_grid_spec("fast_span=[8, 10, 12]")
    assert k1 == "fast_span"
    assert v1 == [8, 10, 12]

    k2, v2 = parse_grid_spec("slow_span=20..40:10")
    assert k2 == "slow_span"
    assert v2 == [20, 30, 40]


def test_expand_grid_with_constraint():
    grid = {
        "fast": [5, 10, 15],
        "slow": [10, 20],
    }
    # Constraint: fast < slow
    combos = expand_grid(grid, constraint="fast < slow")
    assert len(combos) == 4
    for c in combos:
        assert c["fast"] < c["slow"]


def test_snapshot_store(tmp_path):
    db_file = str(tmp_path / "test_alpha.sqlite3")
    store = SnapshotStore(db_path=db_file)

    store.save_run(
        run_id="run_123",
        alpha_name="dummy_alpha",
        profile="VN_STOCK_HSX",
        objective="sharpe_ratio",
        combinations=2,
        source_sha="abc12345",
        initial_cash=1_000_000_000.0,
        config={"test": True},
    )

    store.save_step(
        run_id="run_123",
        idx=0,
        params={"fast": 5, "slow": 10},
        metrics={"sharpe_ratio": 1.5, "cagr": 0.25, "trades": 50},
        seconds=0.1,
    )

    store.save_step(
        run_id="run_123",
        idx=1,
        params={"fast": 10, "slow": 20},
        metrics={"sharpe_ratio": 2.1, "cagr": 0.35, "trades": 45},
        seconds=0.12,
    )

    store.update_ranks_and_best(run_id="run_123", objective="sharpe_ratio")
    top_steps = store.get_top_steps(run_id="run_123", top=5)

    assert len(top_steps) == 2
    assert top_steps[0]["rank"] == 1
    assert top_steps[0]["sharpe_ratio"] == 2.1
    assert top_steps[1]["rank"] == 2
    assert top_steps[1]["sharpe_ratio"] == 1.5
