"""Data sources, download jobs and the dataset tools (Spec 27)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from vector_trading.errors import AlphaNotFoundError, ConfigError, unknown_id
from vector_trading.server.context import Context, get_context
from vector_trading.server.schemas import (
    DownloadRequestModel,
    DownloadStarted,
    GroupModel,
    LiveStatus,
    MergeRequest,
    MergeResult,
    QueryRequest,
    QueryResult,
    QuoteModel,
    SourceModel,
    SymbolModel,
    ValueCount,
)
from vector_trading.services import data, dataset_compare, dataset_query, downloads
from vector_trading.services.sources import describe_sources, get_source
from vector_trading.services.sources.base import Source

router = APIRouter(tags=["data sources"])


@router.get("/sources", response_model=list[SourceModel])
def list_sources() -> list[dict[str, Any]]:
    return describe_sources()


def _source(ctx: Context, source_id: str) -> Source:
    """The source the path names. Only here is an unknown source an unknown id: elsewhere it is
    the source of a known dataset, or of a request body."""
    try:
        return get_source(source_id, ctx.make_http())
    except ConfigError as exc:
        raise unknown_id(exc) from None


def _known(ctx: Context, dataset_id: str) -> None:
    """Refuse a dataset that does not exist, before its missing sidecar or feed is reported."""
    data._path(ctx.settings, dataset_id)


@router.get("/sources/{source_id}/groups", response_model=list[GroupModel])
def groups(
    source_id: str, market: str, ctx: Context = Depends(get_context)
) -> list[dict[str, Any]]:
    source = _source(ctx, source_id)
    return [
        {"id": g.id, "name": g.name, "count": g.count} for g in source.groups(source.market(market))
    ]


@router.get("/sources/{source_id}/symbols", response_model=list[SymbolModel])
def symbols(
    source_id: str,
    market: str,
    group: str | None = None,
    q: str | None = None,
    limit: int = Query(200, ge=1, le=2000),
    ctx: Context = Depends(get_context),
) -> list[dict[str, Any]]:
    source = _source(ctx, source_id)
    found = source.symbols(source.market(market), group, q, limit)
    return [s.to_dict() for s in found]


def _start_download(ctx: Context, body: dict[str, Any], label: str) -> Any:
    def work(job: Any) -> dict[str, Any]:
        def progress(percent: float, text: str, info: dict[str, Any]) -> None:
            job.progress = percent
            job.emit("progress", {"phase": "download", "percent": percent, "label": text, **info})

        def log(message: str) -> None:
            job.emit("log", {"level": "info", "message": message})

        http = ctx.make_http(job.cancel_token, log)
        result = downloads.run_download(
            ctx.settings, body, cancel=job.cancel_token, progress=progress, log=log, http=http
        )
        if result.get("live"):
            result["live_job_id"] = start_feed(ctx, result["dataset_id"]).id
        return result

    return ctx.jobs.submit("download", label, work)


def _live_job(ctx: Context, dataset_id: str) -> Any:
    job = ctx.jobs.get(ctx.live.get(dataset_id, ""))
    if job is None or job.cancel_token.cancelled:  # a feed on its way out keeps nothing current
        return None
    return job if job.state in ("queued", "running") else None


def start_feed(ctx: Context, dataset_id: str, poll: float | None = None) -> Any:
    """The running live feed of a dataset, started if there is none."""

    def work(job: Any) -> dict[str, Any]:
        def log(message: str) -> None:
            job.emit("log", {"level": "info", "message": message})

        def answered(trouble: str | None) -> None:
            job.trouble = trouble

        return downloads.run_live(
            ctx.settings,
            dataset_id,
            job.cancel_token,
            job.emit,
            log=log,
            http=ctx.make_http(job.cancel_token, log),
            poll=poll,
            answered=answered,
        )

    with ctx.live_lock:
        running = _live_job(ctx, dataset_id)
        if running is not None:
            return running
        job = ctx.jobs.submit("live", f"live {dataset_id}", work, dedicated=True)
        ctx.live[dataset_id] = job.id
        return job


@router.post("/downloads", response_model=DownloadStarted, status_code=202)
def start_download(
    body: DownloadRequestModel, ctx: Context = Depends(get_context)
) -> DownloadStarted:
    request = body.model_dump()
    downloads.check_names(ctx.settings, request)  # a name collision is a 422, not a failed job
    job = _start_download(ctx, request, f"download {body.dataset_id}")
    return DownloadStarted(job_id=job.id, dataset_id=body.dataset_id)


@router.post("/datasets/{dataset_id}/refresh", response_model=DownloadStarted, status_code=202)
def refresh(dataset_id: str, ctx: Context = Depends(get_context)) -> DownloadStarted:
    _known(ctx, dataset_id)
    request = downloads.refresh_body(ctx.settings, dataset_id)
    job = _start_download(ctx, request, f"refresh {dataset_id}")
    return DownloadStarted(job_id=job.id, dataset_id=dataset_id)


@router.post("/datasets/{dataset_id}/live", response_model=LiveStatus, status_code=202)
def start_live(
    dataset_id: str,
    poll_seconds: float | None = Query(None, ge=1),
    ctx: Context = Depends(get_context),
) -> LiveStatus:
    """Keep the dataset current: new closed bars are merged into the file and streamed as events."""
    _known(ctx, dataset_id)
    downloads.check_live(ctx.settings, dataset_id)  # raises when no feed can keep it current
    job = start_feed(ctx, dataset_id, poll_seconds)
    return LiveStatus(dataset_id=dataset_id, running=True, job_id=job.id)


@router.get("/datasets/{dataset_id}/live", response_model=LiveStatus)
def live_status(dataset_id: str, ctx: Context = Depends(get_context)) -> LiveStatus:
    job = _live_job(ctx, dataset_id)
    if job is None:
        _known(ctx, dataset_id)
    return LiveStatus(
        dataset_id=dataset_id, running=job is not None, job_id=job.id if job else None
    )


@router.delete("/datasets/{dataset_id}/live", response_model=LiveStatus)
def stop_live(dataset_id: str, ctx: Context = Depends(get_context)) -> LiveStatus:
    job = _live_job(ctx, dataset_id)
    if job is None:
        _known(ctx, dataset_id)
    else:
        ctx.jobs.cancel(job.id)
    return LiveStatus(dataset_id=dataset_id, running=False, job_id=None)


@router.get("/datasets/{dataset_id}/quotes", response_model=list[QuoteModel])
def dataset_quotes(dataset_id: str, ctx: Context = Depends(get_context)) -> list[dict[str, Any]]:
    """Latest prices of the dataset's symbols from the vendor (realtime snapshot)."""
    _known(ctx, dataset_id)
    return downloads.quotes(ctx.settings, dataset_id, ctx.make_http())


@router.get("/datasets/{dataset_id}/meta")
def meta(dataset_id: str, ctx: Context = Depends(get_context)) -> dict[str, Any]:
    found = downloads.read_meta(ctx.settings, dataset_id)
    if found is None:
        raise AlphaNotFoundError(
            f"dataset '{dataset_id}' has no provenance record (not downloaded)."
        )
    return found


@router.post("/datasets/{dataset_id}/query", response_model=QueryResult)
def query(
    dataset_id: str, body: QueryRequest, ctx: Context = Depends(get_context)
) -> dict[str, Any]:
    return dataset_query.query(
        ctx.settings,
        dataset_id,
        columns=body.columns,
        symbols=body.symbols,
        start=body.start,
        end=body.end,
        filters=[f.model_dump() for f in body.filters],
        sort=body.sort,
        descending=body.descending,
        offset=body.offset,
        limit=body.limit,
    )


@router.get("/datasets/{dataset_id}/stats")
def stats(
    dataset_id: str,
    symbols: list[str] | None = Query(None),
    from_: str | None = Query(None, alias="from"),
    to: str | None = None,
    ctx: Context = Depends(get_context),
) -> dict[str, Any]:
    return dataset_query.stats(ctx.settings, dataset_id, symbols, from_, to)


@router.get("/datasets/{dataset_id}/values", response_model=list[ValueCount])
def values(
    dataset_id: str,
    column: str,
    q: str | None = None,
    limit: int = Query(50, ge=1, le=500),
    ctx: Context = Depends(get_context),
) -> list[dict[str, Any]]:
    return dataset_query.values(ctx.settings, dataset_id, column, q, limit)


@router.get("/datasets/{dataset_id}/anomalies")
def anomalies(
    dataset_id: str,
    a: str = Query(..., min_length=1, max_length=dataset_compare.MAX_SYMBOL),
    b: str = Query(..., min_length=1, max_length=dataset_compare.MAX_SYMBOL),
    from_: str | None = Query(None, alias="from", max_length=40),
    to: str | None = Query(None, max_length=40),
    threshold_pct: float = Query(10.0, gt=0),
    z_threshold: float = Query(4.0, gt=0),
    max_points: int = Query(500, ge=dataset_compare.POINTS[0], le=dataset_compare.POINTS[1]),
    max_anomalies: int = Query(
        200, ge=dataset_compare.ANOMALIES[0], le=dataset_compare.ANOMALIES[1]
    ),
    ctx: Context = Depends(get_context),
) -> dict[str, Any]:
    """Read-only spread of symbol A against B and flagged bars of one dataset (CDATA-04)."""
    return dataset_compare.compare(
        ctx.settings,
        dataset_id,
        a,
        b,
        start=from_,
        end=to,
        threshold_pct=threshold_pct,
        z_threshold=z_threshold,
        max_points=max_points,
        max_anomalies=max_anomalies,
    )


@router.post("/datasets/merge", response_model=MergeResult)
def merge(body: MergeRequest, ctx: Context = Depends(get_context)) -> dict[str, Any]:
    return dataset_query.merge(ctx.settings, body.model_dump())
