"""Backtests, runs and jobs."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

from fastapi import APIRouter, Depends, Header, Query, Response
from fastapi.responses import StreamingResponse

from vector_trading.errors import AlphaNotFoundError, ConfigError
from vector_trading.server.context import Context, get_context
from vector_trading.server.schemas import (
    BacktestRequest,
    CompareRequest,
    JobModel,
    JobStarted,
    RunList,
    RunModel,
)
from vector_trading.services import backtest as backtest_service
from vector_trading.services.series import downsample, thin, thin_chart
from vector_trading.services.store import new_run_id

router = APIRouter()


def _run(ctx: Context, run_id: str) -> dict[str, Any]:
    run = ctx.store.find_run(run_id)
    if run is None:
        raise AlphaNotFoundError(f"run '{run_id}' was not found.")
    return run


@router.post("/backtests", response_model=JobStarted, status_code=202, tags=["backtests"])
def start_backtest(body: BacktestRequest, ctx: Context = Depends(get_context)) -> JobStarted:
    if not body.alpha and not body.source:
        raise ConfigError("send an 'alpha' name or the editor 'source' to run.")
    request = body.model_dump(by_alias=True)
    if not body.dataset:  # only an alpha with a data recipe can build its own
        backtest_service.require_data(
            backtest_service.resolve_alpha(ctx.settings, request), request
        )
    run_id = new_run_id()
    label = f"{body.alpha or 'editor'} on {body.dataset or 'its own data'}"

    def work(job: Any) -> dict[str, Any]:
        def progress(stage: str, percent: float, text: str) -> None:
            job.progress = percent
            job.emit("progress", {"phase": stage, "percent": percent, "label": text})

        result = backtest_service.run_backtest(
            ctx.settings,
            ctx.store,
            request,
            cancel=job.cancel_token,
            progress=progress,
            run_id=run_id,
        )
        metrics = result["metrics"]
        return {
            "run_id": result["run_id"],
            "summary": {
                k: metrics.get(k)
                for k in ("total_return", "sharpe_ratio", "max_drawdown", "trades")
            },
        }

    job = ctx.jobs.submit("backtest", label, work)
    return JobStarted(job_id=job.id, run_id=run_id)


@router.get("/runs", response_model=RunList, tags=["runs"])
def list_runs(
    alpha: str | None = None,
    dataset: str | None = None,
    profile: str | None = None,
    kind: str | None = None,
    state: str | None = None,
    sort: str = "created",
    desc: bool = True,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    ctx: Context = Depends(get_context),
) -> dict[str, Any]:
    total, runs = ctx.store.list_runs(
        alpha, dataset, profile, kind, state, sort, desc, page, page_size
    )
    return {"total": total, "page": page, "page_size": page_size, "runs": runs}


@router.get("/runs/{run_id}", response_model=RunModel, tags=["runs"])
def get_run(run_id: str, ctx: Context = Depends(get_context)) -> dict[str, Any]:
    return _run(ctx, run_id)


@router.get("/runs/{run_id}/equity", tags=["runs"])
def equity(
    run_id: str,
    max_points: int = Query(2000, ge=50, le=50_000),
    ctx: Context = Depends(get_context),
) -> dict[str, list[Any]]:
    _run(ctx, run_id)
    chart = ctx.store.get_series_chart(run_id, "equity")
    if chart is not None:
        thinned = thin_chart(chart, max_points)
        if thinned is not None:
            return thinned
    found = ctx.store.get_series_table(run_id, "equity")
    if found is None:
        raise AlphaNotFoundError(f"run '{run_id}' has no equity series.")
    return thin(found, "equity", max_points)


@router.get("/runs/{run_id}/trades", tags=["runs"])
def trades(
    run_id: str,
    symbol: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500),
    ctx: Context = Depends(get_context),
) -> dict[str, Any]:
    _run(ctx, run_id)
    table = ctx.store.get_series(run_id, "trades") or {}
    n = len(next(iter(table.values()), []))
    rows = [i for i in range(n) if symbol is None or table["symbol"][i] == symbol]
    chosen = rows[(page - 1) * page_size : page * page_size]
    return {
        "total": len(rows),
        "page": page,
        "page_size": page_size,
        "columns": list(table),
        "rows": [[table[c][i] for c in table] for i in chosen],
    }


@router.get("/runs/{run_id}/positions", tags=["runs"])
def positions(
    run_id: str,
    symbol: str | None = None,
    max_points: int = Query(5000, ge=50, le=100_000),
    ctx: Context = Depends(get_context),
) -> dict[str, list[Any]]:
    _run(ctx, run_id)
    table = ctx.store.get_series(run_id, "positions")
    if table is None:
        raise AlphaNotFoundError(
            f"run '{run_id}' recorded no positions (record_positions was off)."
        )
    if symbol is not None:
        keep = [i for i, s in enumerate(table["symbol"]) if s == symbol]
        table = {k: [v[i] for i in keep] for k, v in table.items()}
    key = "target_weight" if "target_weight" in table else next(iter(table))
    return downsample(table, key, max_points)


@router.delete("/runs/{run_id}", status_code=204, tags=["runs"])
def delete_run(run_id: str, ctx: Context = Depends(get_context)) -> Response:
    if not ctx.store.delete_run(run_id):
        raise AlphaNotFoundError(f"run '{run_id}' was not found.")
    return Response(status_code=204)


@router.post("/runs/compare", tags=["runs"])
def compare(body: CompareRequest, ctx: Context = Depends(get_context)) -> dict[str, Any]:
    columns: dict[str, dict[str, float | None]] = {}
    metrics: dict[str, Any] = {}
    stamps: set[str] = set()
    for run_id in body.run_ids:
        run = _run(ctx, run_id)
        series = ctx.store.get_series(run_id, "equity") or {"datetime": [], "equity": []}
        columns[run_id] = dict(zip(series["datetime"], series["equity"], strict=True))
        stamps.update(series["datetime"])
        metrics[run_id] = run["metrics"]
    ordered = sorted(stamps)
    aligned: dict[str, list[Any]] = {
        "datetime": ordered,
        **{rid: [col.get(t) for t in ordered] for rid, col in columns.items()},
    }
    thinned = downsample(aligned, body.run_ids[0], body.max_points)
    return {"equity": thinned, "metrics": metrics}


@router.get("/jobs", response_model=list[JobModel], tags=["jobs"])
def list_jobs(
    state: str | None = None, ctx: Context = Depends(get_context)
) -> list[dict[str, Any]]:
    return [j.to_dict() for j in ctx.jobs.list(state)]


@router.get("/jobs/{job_id}", response_model=JobModel, tags=["jobs"])
def get_job(job_id: str, ctx: Context = Depends(get_context)) -> dict[str, Any]:
    job = ctx.jobs.get(job_id)
    if job is None:
        raise AlphaNotFoundError(f"job '{job_id}' was not found.")
    return job.to_dict()


@router.post("/jobs/{job_id}/cancel", response_model=JobModel, tags=["jobs"])
def cancel_job(job_id: str, ctx: Context = Depends(get_context)) -> dict[str, Any]:
    job = ctx.jobs.cancel(job_id)
    if job is None:
        raise AlphaNotFoundError(f"job '{job_id}' was not found.")
    return job.to_dict()


@router.get("/jobs/{job_id}/events", tags=["jobs"])
def job_events(
    job_id: str,
    last_event_id: str | None = Header(None),
    ctx: Context = Depends(get_context),
) -> StreamingResponse:
    job = ctx.jobs.get(job_id)
    if job is None:
        raise AlphaNotFoundError(f"job '{job_id}' was not found.")
    after = int(last_event_id) if last_event_id and last_event_id.isdigit() else 0

    def stream() -> Iterator[str]:
        for item in job.events(after):
            if item is None:
                yield ": keep-alive\n\n"
                continue
            event_id, name, data = item
            yield f"id: {event_id}\nevent: {name}\ndata: {json.dumps(data)}\n\n"

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
