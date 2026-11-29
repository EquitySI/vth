"""Optimizations: grid search with a train/test split or walk-forward folds (Spec 12)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from vector_trading.errors import AlphaNotFoundError, ConfigError
from vector_trading.server.context import Context, get_context
from vector_trading.server.schemas import (
    JobStarted,
    OptimizationResults,
    OptimizePreview,
    OptimizeRequest,
    RunModel,
)
from vector_trading.services import backtest as backtest_service
from vector_trading.services import optimize as optimize_service
from vector_trading.services.store import new_run_id

router = APIRouter(tags=["optimizations"])


def _request(body: OptimizeRequest) -> dict[str, Any]:
    """The request of a body. ``walk_forward`` is left out when not given, so a run without it
    stores the request (and so the identity) it always had."""
    request = body.model_dump(by_alias=True)
    if request.get("walk_forward") is None:
        request.pop("walk_forward", None)
    return request


SORTS = {"rank", "train", "test", "trades"}


def _run(ctx: Context, run_id: str) -> dict[str, Any]:
    run = ctx.store.find_run(run_id)
    if run is None or run["kind"] != "optimization":
        raise AlphaNotFoundError(f"optimization '{run_id}' was not found.")
    return run


@router.post("/optimizations/preview", response_model=OptimizePreview)
def preview(body: OptimizeRequest, ctx: Context = Depends(get_context)) -> dict[str, Any]:
    return optimize_service.preview(ctx.settings, _request(body))


@router.post("/optimizations", response_model=JobStarted, status_code=202)
def start(body: OptimizeRequest, ctx: Context = Depends(get_context)) -> JobStarted:
    if not body.alpha and not body.source:
        raise ConfigError("send an 'alpha' name or the editor 'source' to optimize.")
    request = _request(body)
    if not body.dataset:
        spec = backtest_service.resolve_alpha(ctx.settings, request)
        backtest_service.require_data(spec, request)
    run_id = new_run_id()

    def work(job: Any) -> dict[str, Any]:
        def progress(stage: str, percent: float, text: str) -> None:
            job.progress = percent
            job.emit("progress", {"phase": stage, "percent": percent, "label": text})

        result = optimize_service.run_optimization(
            ctx.settings,
            ctx.store,
            request,
            cancel=job.cancel_token,
            progress=progress,
            run_id=run_id,
        )
        summary = {
            "best_params": result["best_params"],
            "rank_correlation": result["summary"].get("rank_correlation"),
            "warning": result["summary"].get("warning"),
        }
        walked = result["summary"].get("walk_forward")
        if walked is not None:
            summary["folds"] = len(walked["folds"])
            summary["stability_score"] = walked["stability_score"]
        return {"run_id": result["run_id"], "summary": summary}

    job = ctx.jobs.submit("optimization", f"optimize {body.alpha or 'editor'}", work)
    return JobStarted(job_id=job.id, run_id=run_id)


@router.get("/optimizations/{run_id}", response_model=RunModel)
def get(run_id: str, ctx: Context = Depends(get_context)) -> dict[str, Any]:
    return _run(ctx, run_id)


@router.get("/optimizations/{run_id}/results", response_model=OptimizationResults)
def results(
    run_id: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=500),
    sort: str = "rank",
    min_trades: int = Query(0, ge=0),
    ctx: Context = Depends(get_context),
) -> dict[str, Any]:
    run = _run(ctx, run_id)
    if sort not in SORTS:
        raise ConfigError(f"sort '{sort}' is unknown. Use one of {', '.join(sorted(SORTS))}.")
    steps: list[dict[str, Any]] = ctx.store.get_series(run_id, "steps") or []
    steps = [s for s in steps if (s["trades"] or 0) >= min_trades]
    if sort == "rank":
        steps.sort(key=lambda s: (s["rank"] is None, s["rank"] or 0))
    else:
        steps.sort(key=lambda s: (s.get(sort) is None, -(s.get(sort) or 0)))
    start = (page - 1) * page_size
    objective = (run["metrics"] or {}).get("objective", "sharpe_ratio")
    return {
        "total": len(steps),
        "page": page,
        "page_size": page_size,
        "objective": objective,
        "steps": steps[start : start + page_size],
    }
