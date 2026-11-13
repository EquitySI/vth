"""Optimization Runner executing parameter grid sweeps and snapshot logging."""

from __future__ import annotations
import time
import inspect
import hashlib
from dataclasses import dataclass
from typing import Dict, List, Any, Optional, Callable, Union

from vector_trading.core.dataframe import DataFrame
from vector_trading.core.profile import MarketProfile, VN_STOCK_HSX
from vector_trading.core.registry import get_alpha, AlphaMetadata
from vector_trading.engine.backtest import BacktestEngine
from vector_trading.optimize.grid import expand_grid
from vector_trading.optimize.snapshots import SnapshotStore, compute_hash, DEFAULT_DB_PATH


@dataclass
class OptimizationResult:
    run_id: str
    alpha_name: str
    total_evaluated: int
    best_params: Dict[str, Any]
    best_metrics: Dict[str, float]
    top_steps: List[Dict[str, Any]]

    def ranking_table(self) -> str:
        """Formatted terminal table of top parameter combinations."""
        header = f"{'Rank':<5} | {'Sharpe':<7} | {'CAGR (%)':<9} | {'MDD (%)':<8} | {'WinRate':<8} | {'Trades':<7} | Params"
        sep = "-" * len(header) + "-" * 30
        lines = [
            sep,
            f" Optimization Ranking: {self.alpha_name} (Run ID: {self.run_id[:8]})",
            sep,
            header,
            sep,
        ]

        for step in self.top_steps:
            r = step.get("rank") or "-"
            sh = f"{step.get('sharpe_ratio') or 0.0:>7.2f}"
            cagr = f"{(step.get('cagr') or 0.0) * 100:>9.2f}"
            mdd = f"{(step.get('max_drawdown') or 0.0) * 100:>8.2f}"
            wr = f"{(step.get('win_rate') or 0.0) * 100:>8.2f}"
            tr = f"{step.get('trades') or 0:>7d}"
            params = step.get("params_json", "{}")
            lines.append(f"{r:<5} | {sh} | {cagr} | {mdd} | {wr} | {tr} | {params}")

        lines.append(sep)
        return "\n".join(lines)


def optimize(
    alpha: Union[str, Callable],
    df: DataFrame,
    grid: Dict[str, Any],
    profile: Optional[MarketProfile] = None,
    objective: str = "sharpe_ratio",
    constraint: Optional[Union[Callable[[dict], bool], str]] = None,
    min_trades: int = 1,
    max_combos: Optional[int] = None,
    initial_cash: float = 1_000_000_000.0,
    db_path: str = DEFAULT_DB_PATH,
) -> OptimizationResult:
    """Execute grid search optimization and record immutable snapshots in SQLite."""
    # Resolve alpha
    if isinstance(alpha, str):
        meta = get_alpha(alpha)
        alpha_fn = meta.fn
        alpha_name = meta.name
    elif callable(alpha):
        alpha_fn = alpha
        alpha_name = getattr(alpha, "__name__", "custom_alpha")
    else:
        raise TypeError(f"Invalid alpha target: {type(alpha)}")

    profile = profile or VN_STOCK_HSX
    store = SnapshotStore(db_path=db_path)

    # Source code hash
    try:
        source_code = inspect.getsource(alpha_fn)
        source_sha = hashlib.sha256(source_code.encode("utf-8")).hexdigest()[:16]
    except Exception:
        source_sha = "source_unavailable"

    # Expand parameter grid
    combos = expand_grid(grid, constraint=constraint, max_combos=max_combos)
    if not combos:
        raise ValueError("Grid expansion resulted in 0 combinations. Check grid or constraint.")

    # Master Run ID
    run_config = {
        "alpha_name": alpha_name,
        "profile": profile.market_id,
        "grid": grid,
        "objective": objective,
        "combos": len(combos),
        "source_sha": source_sha,
    }
    run_id = compute_hash(run_config)

    store.save_run(
        run_id=run_id,
        alpha_name=alpha_name,
        profile=profile.market_id,
        objective=objective,
        combinations=len(combos),
        source_sha=source_sha,
        initial_cash=initial_cash,
        config=run_config,
    )

    engine = BacktestEngine(profile=profile, initial_cash=initial_cash)

    # Evaluate each combination
    for idx, params in enumerate(combos):
        t0 = time.perf_counter()
        error_msg = None
        metrics = None

        try:
            result = engine.run(df=df, alpha_fn=alpha_fn, params=params)
            metrics = result.metrics
        except Exception as e:
            error_msg = str(e)

        elapsed = time.perf_counter() - t0
        eligible = 1 if (metrics and metrics.get("trades", 0) >= min_trades) else 0

        store.save_step(
            run_id=run_id,
            idx=idx,
            params=params,
            metrics=metrics,
            seconds=elapsed,
            error=error_msg,
            eligible=eligible,
        )

    # Rank and finalize
    store.update_ranks_and_best(run_id=run_id, objective=objective)
    top_steps = store.get_top_steps(run_id=run_id, top=10, objective=objective)

    best_params = {}
    best_metrics = {}
    if top_steps:
        import json

        best_params = json.loads(top_steps[0]["params_json"])
        best_metrics = top_steps[0]

    return OptimizationResult(
        run_id=run_id,
        alpha_name=alpha_name,
        total_evaluated=len(combos),
        best_params=best_params,
        best_metrics=best_metrics,
        top_steps=top_steps,
    )
