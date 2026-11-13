"""Data sources, download jobs and the dataset tools (Spec 27)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from vector_trading.errors import AlphaNotFoundError
from vector_trading.server.context import Context, get_context
from vector_trading.server.schemas import (
    DownloadRequestModel,
    DownloadStarted,
    GroupModel,
    MergeRequest,
    MergeResult,
    QueryRequest,
    QueryResult,
    SourceModel,
    SymbolModel,
    ValueCount,
)
from vector_trading.services import dataset_query, downloads
from vector_trading.services.sources import describe_sources, get_source

router = APIRouter(tags=["data sources"])


@router.get("/sources", response_model=list[SourceModel])
def list_sources() -> list[dict[str, Any]]:
    return describe_sources()


@router.get("/sources/{source_id}/groups", response_model=list[GroupModel])
def groups(
    source_id: str, market: str, ctx: Context = Depends(get_context)
) -> list[dict[str, Any]]:
    source = get_source(source_id, ctx.make_http())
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
    source = get_source(source_id, ctx.make_http())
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
        return result

    return ctx.jobs.submit("download", label, work)


@router.post("/downloads", response_model=DownloadStarted, status_code=202)
def start_download(
    body: DownloadRequestModel, ctx: Context = Depends(get_context)
) -> DownloadStarted:
    request = body.model_dump()
    job = _start_download(ctx, request, f"download {body.dataset_id}")
    return DownloadStarted(job_id=job.id, dataset_id=body.dataset_id)


@router.post("/datasets/{dataset_id}/refresh", response_model=DownloadStarted, status_code=202)
def refresh(dataset_id: str, ctx: Context = Depends(get_context)) -> DownloadStarted:
    request = downloads.refresh_body(ctx.settings, dataset_id)
    job = _start_download(ctx, request, f"refresh {dataset_id}")
    return DownloadStarted(job_id=job.id, dataset_id=dataset_id)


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


@router.post("/datasets/merge", response_model=MergeResult)
def merge(body: MergeRequest, ctx: Context = Depends(get_context)) -> dict[str, Any]:
    return dataset_query.merge(ctx.settings, body.model_dump())
