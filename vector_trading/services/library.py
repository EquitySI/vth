"""The alpha library: every alpha with the facts of its backtests (Spec 26 section 5.6).

One row per alpha file: its parameters and the metrics of its latest successful backtest, so the
list can be searched, filtered and sorted without opening a run."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from vector_trading.services import alphas as alpha_service
from vector_trading.services.settings import Settings
from vector_trading.services.store import Store

METRICS = (
    "total_return", "cagr", "sharpe_ratio", "sortino_ratio", "max_drawdown", "calmar_ratio",
    "turnover", "trades", "win_rate", "annual_volatility", "profit_factor",
)  # fmt: skip


def _modified(settings: Settings, file: str | None) -> str | None:
    if not file:
        return None
    path = Path(file) if Path(file).is_absolute() else settings.alphas_dir / file
    try:
        return datetime.fromtimestamp(path.stat().st_mtime, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    except OSError:
        return None


def latest_runs(store: Store) -> dict[str, dict[str, Any]]:
    """The latest successful backtest of each alpha (by alpha name)."""
    out: dict[str, dict[str, Any]] = {}
    for run in store.backtest_summaries():  # newest first
        if run["state"] == "succeeded" and run["metrics"] and run["alpha"] not in out:
            out[run["alpha"]] = run
    return out


def library(settings: Settings, store: Store) -> list[dict[str, Any]]:
    """Every alpha with its run counts and the metrics of its latest successful backtest."""
    runs_by_alpha: dict[str, list[dict[str, Any]]] = {}
    for run in store.backtest_summaries():
        runs_by_alpha.setdefault(run["alpha"], []).append(run)
    rows = []
    for alpha in alpha_service.list_all(settings):
        runs = runs_by_alpha.get(alpha["name"], [])
        done = [r for r in runs if r["state"] == "succeeded" and r["metrics"]]
        last = runs[0] if runs else None
        shown = done[0] if done else None
        sharpes = [r["metrics"].get("sharpe_ratio") for r in done]
        rows.append(
            {
                "name": alpha["name"],
                "description": alpha.get("description") or "",
                "file": alpha.get("file"),
                "source_hash": alpha.get("source_hash"),
                "modified": _modified(settings, alpha.get("file")),
                "error": alpha.get("error"),
                "data": alpha.get("data"),
                "params": alpha.get("params") or [],
                "runs": len(runs),
                "succeeded": len(done),
                "last_run": (
                    {k: last[k] for k in ("id", "created", "state", "dataset", "profile")}
                    if last
                    else None
                ),
                "metrics_run": shown["id"] if shown else None,
                "metrics": {k: shown["metrics"].get(k) for k in METRICS} if shown else None,
                "best_sharpe": max((s for s in sharpes if s is not None), default=None),
                "profiles": sorted({r["profile"] for r in runs if r["profile"]}),
                "datasets": sorted({r["dataset"] for r in runs if r["dataset"]}),
            }
        )
    return rows
