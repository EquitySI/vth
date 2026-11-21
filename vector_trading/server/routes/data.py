"""Datasets."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, File, Form, Response, UploadFile

from vector_trading.server.context import Context, get_context
from vector_trading.server.schemas import DatasetModel, SampleRequest
from vector_trading.services import data

router = APIRouter(tags=["datasets"])


@router.get("/datasets", response_model=list[DatasetModel])
def list_datasets(ctx: Context = Depends(get_context)) -> list[dict[str, Any]]:
    return data.list_datasets(ctx.settings)


@router.post("/datasets/sample", response_model=DatasetModel, status_code=201)
def sample(body: SampleRequest, ctx: Context = Depends(get_context)) -> dict[str, Any]:
    return data.generate_sample(
        ctx.settings, body.dataset_id, body.symbols, body.bars, body.interval, body.seed
    )


@router.post("/datasets/upload", response_model=DatasetModel, status_code=201)
async def upload(
    dataset_id: str = Form(...),
    file: UploadFile = File(...),
    ctx: Context = Depends(get_context),
) -> dict[str, Any]:
    content = await file.read()
    return data.save_upload(ctx.settings, dataset_id, file.filename or "upload.parquet", content)


@router.get("/datasets/{dataset_id}", response_model=DatasetModel)
def get(dataset_id: str, ctx: Context = Depends(get_context)) -> dict[str, Any]:
    return data.dataset_info(ctx.settings, dataset_id)


@router.get("/datasets/{dataset_id}/preview")
def preview(
    dataset_id: str,
    symbol: str | None = None,
    limit: int = 50,
    ctx: Context = Depends(get_context),
) -> dict[str, Any]:
    return data.preview(ctx.settings, dataset_id, symbol, limit)


@router.get("/datasets/{dataset_id}/bars")
def bars(
    dataset_id: str,
    symbol: str,
    from_: str | None = None,
    to: str | None = None,
    max_points: int = 2000,
    ctx: Context = Depends(get_context),
) -> dict[str, list[Any]]:
    return data.bars(ctx.settings, dataset_id, symbol, from_, to, max_points)


@router.delete("/datasets/{dataset_id}", status_code=204)
def delete(dataset_id: str, ctx: Context = Depends(get_context)) -> Response:
    if (live := ctx.live.pop(dataset_id, None)) is not None:
        ctx.jobs.cancel(live)  # a feed for a dataset that is gone would only fail
    data.delete_dataset(ctx.settings, dataset_id)
    return Response(status_code=204)
