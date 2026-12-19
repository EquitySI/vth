"""The run of an alpha's setup (``alphas setup NAME --run``): the matrix of symbols, profiles and
parameter sets, one stored backtest each.

A cell is a symbol under a profile (``symbol|profile``); its trials are the parameter sets of the
setup (one, or the grid). Every trial is a backtest of ``services/backtest.py`` with the
look-ahead pre-check on; an alpha with legs runs each trial as one book
(``services/book_run.py``). The run's request JSON keeps the resolved setup under ``setup``: the
alpha's source hash and the engine version (the code), the dataset and its symbols (the data;
the run row adds the dataset's fingerprint), the values, the window and the cell. Each cell sends
``{"event": "cell", "key", "cell"}`` as it moves, then ``{"event": "finished"}``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from vector_trading.errors import CancelledError, VectorTradingError
from vector_trading.services import alpha_setup, alpha_setup_checks
from vector_trading.services.settings import Settings
from vector_trading.services.store import Store

Emit = Callable[[dict[str, Any]], None]
Progress = Callable[[str, float, str], None]
SHARPE = "sharpe_ratio"


def _label(params: dict[str, Any]) -> str:
    return ", ".join(f"{k}={v}" for k, v in params.items())


def _record(
    spec: dict[str, Any], setup: dict[str, Any], cell: dict[str, str], params: dict[str, Any]
) -> dict[str, Any]:
    from vector_trading.services.backtest import engine_version

    return {
        "alpha": spec["name"],
        "source_hash": spec["source_hash"],
        "engine_version": engine_version(),
        "datasets": [
            {"name": d["name"], "symbols": d["symbols"], "bar": d["bar"]} for d in spec["datasets"]
        ],
        "cell": cell["key"],
        "symbol": cell["symbol"],
        "profile": cell["profile"],
        "params": params,
        "start": setup["start"],
        "end": setup["end"],
        "bar": setup["bar"],
        "warmup_bars": spec["time"]["warmup_bars"],
        "legs": setup["legs"],
    }


def _reads(spec: dict[str, Any], symbol: str) -> list[str] | None:
    """The symbols of the data a cell's backtest reads; ``None`` is every symbol."""
    if symbol == alpha_setup.ALL_SYMBOLS:
        return None
    target = next(t for t in spec["targets"] if t["symbol"] == symbol)
    return [target["data_symbol"] or target["symbol"]]


def _backtest(
    settings: Settings,
    store: Store,
    spec: dict[str, Any],
    setup: dict[str, Any],
    cell: dict[str, str],
    params: dict[str, Any],
    cancel: Any,
    dataset: str | None,
) -> dict[str, Any]:
    from vector_trading.services import backtest as backtest_service

    request = {
        "alpha": spec["name"],
        "dataset": dataset,
        "profile": cell["profile"],
        "params": params,
        "config": {},
        "risk": {},
        "range": {
            "from": setup["start"],
            "to": setup["end"],
            "symbols": _reads(spec, cell["symbol"]),
        },
        "save": True,
        "setup": _record(spec, setup, cell, params),
    }
    return backtest_service.run_backtest(settings, store, request, cancel=cancel)


def _book(
    settings: Settings,
    store: Store,
    spec: dict[str, Any],
    setup: dict[str, Any],
    params: dict[str, Any],
    cancel: Any,
) -> dict[str, Any]:
    from vector_trading.services import book_run, ohlcv

    recipe_dataset = spec["dataset"]
    profiles = {leg["id"]: leg["profile"] for leg in setup["legs"]}
    legs = []
    for leg in spec["legs"]:
        dataset = leg["dataset"] or recipe_dataset
        if dataset is None:
            from vector_trading.host.registry import ALPHAS, discover_alphas

            discover_alphas(settings.alphas_dir)
            dataset = ohlcv.build_for_alpha(settings, spec["name"], ALPHAS[spec["name"]].data or {})
        legs.append(
            {
                "id": leg["id"],
                "profile": profiles[leg["id"]],
                "dataset": dataset,
                "alpha": spec["name"],
                "params": params,
                "weight": leg["weight"],
            }
        )
    currency = next(
        (p["currency"] for p in spec["profiles"] if p["name"] == legs[0]["profile"]), None
    )
    mapping = {
        "name": spec["name"],
        "interval": "1d",
        "currency": currency,
        "initial_cash": alpha_setup.defaults()["initial_cash"],
        "start": setup["start"],
        "end": _book_end(setup["end"], spec["time"]["data_end"]),
        "legs": legs,
    }
    return book_run.run_book(settings, store, mapping, cancel=cancel)


def _book_end(end: str, data_end: str | None) -> str:
    """The last day of a book: a daily bar is stamped at its end (Spec 03 section 2.1), so the
    data's last stamp is the day after its last trading day."""
    if data_end is None or end < data_end:
        return end
    last = datetime.strptime(data_end, "%Y-%m-%d").replace(tzinfo=UTC) - timedelta(days=1)
    return last.strftime("%Y-%m-%d")


def _dataset(settings: Settings, spec: dict[str, Any], setup: dict[str, Any]) -> str | None:
    """The dataset a cell reads: the named one, else the recipe's panel built at the setup's bar
    when it is not the recipe's own (``None``: the backtest builds the recipe's own)."""
    if spec["dataset"] is not None or setup["bar"] == spec["time"]["bar"] or spec["legs"]:
        named: str | None = spec["dataset"]
        return named
    from vector_trading.services import alpha_setup_align

    return alpha_setup_align.dataset_at(settings, spec["name"], setup["bar"])


def run(
    settings: Settings,
    store: Store,
    spec: dict[str, Any],
    setup: dict[str, Any],
    mode: str,
    *,
    confirm: bool,
    emit: Emit,
    progress: Progress,
    cancel: Any,
) -> dict[str, Any]:
    """Run the matrix of ``setup``; refused (``alpha_setup_checks.refusal``) before anything
    runs. Returns every cell with its best trial, the run ids and the number of trials."""
    alpha_setup_checks.refusal(spec, setup, mode, confirm)
    cells = alpha_setup.cells(spec, setup)
    sets = alpha_setup.trials(spec, setup, mode)
    dataset = _dataset(settings, spec, setup)
    total = len(cells) * len(sets)
    done = 0
    out: list[dict[str, Any]] = []
    run_ids: list[str] = []
    for cell in cells:
        emit({"event": "cell", "key": cell["key"], "cell": {"status": "queued"}})
    for cell in cells:
        best: tuple[float, dict[str, Any], str] | None = None
        ran: list[str] = []
        state: dict[str, Any] | None = None
        for index, params in enumerate(sets):
            if cancel is not None:
                cancel.check()
            running = {"status": "running", "done": index, "total": len(sets)}
            emit({"event": "cell", "key": cell["key"], "cell": running})
            progress(
                "trial", 100.0 * done / max(total, 1), f"{cell['key']} {index + 1}/{len(sets)}"
            )
            try:
                if spec["legs"]:
                    result = _book(settings, store, spec, setup, params, cancel)
                else:
                    result = _backtest(settings, store, spec, setup, cell, params, cancel, dataset)
            except CancelledError:
                raise
            except VectorTradingError as exc:
                state = {"status": "refused", "reason": str(exc)}
                break
            done += 1
            ran.append(result["run_id"])
            sharpe = (result.get("metrics") or {}).get(SHARPE)
            score = (
                sharpe if isinstance(sharpe, int | float) and math.isfinite(sharpe) else -math.inf
            )
            if best is None or score > best[0]:
                best = (score, params, result["run_id"])
        if state is None and best is None:
            state = {"status": "refused", "reason": "the setup has no parameter set to run"}
        if state is None and best is not None:
            state = {
                "status": "done",
                "sharpe": best[0] if math.isfinite(best[0]) else None,
                "trials": len(ran),
                "best": _label(best[1]),
                "best_params": best[1],
                "run_id": best[2],
            }
        run_ids += ran
        state = state or {}
        emit({"event": "cell", "key": cell["key"], "cell": state})
        out.append({**cell, **state, "runs": ran})
    emit({"event": "finished"})
    return {"cells": out, "runs": run_ids, "trials": total}
