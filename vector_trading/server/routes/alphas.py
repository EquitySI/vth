"""Alpha files, validation and the causality check."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, Response

from vector_trading.host import get_alpha
from vector_trading.server.context import Context, get_context
from vector_trading.server.schemas import (
    AlphaModel,
    AlphaSource,
    BacktestRequest,
    JobStarted,
    NewAlpha,
    SaveResult,
    SaveSource,
    ValidateRequest,
    ValidateResponse,
)
from vector_trading.services import alphas as alpha_service
from vector_trading.services import check, lint

router = APIRouter(tags=["alphas"])


@router.get("/alphas", response_model=list[AlphaModel])
def list_alphas(ctx: Context = Depends(get_context)) -> list[dict[str, Any]]:
    return alpha_service.list_all(ctx.settings)


@router.post("/alphas", response_model=AlphaSource, status_code=201)
def create_alpha(body: NewAlpha, ctx: Context = Depends(get_context)) -> dict[str, Any]:
    return alpha_service.create(ctx.settings, body.name, body.template)


@router.post("/alphas/validate", response_model=ValidateResponse)
def validate(body: ValidateRequest) -> dict[str, Any]:
    return {"diagnostics": lint.lint(body.source)}


@router.get("/alphas/{name}", response_model=AlphaModel)
def get(name: str, ctx: Context = Depends(get_context)) -> dict[str, Any]:
    alpha_service.read_source(ctx.settings, name)
    row = get_alpha(name).to_dict()
    row["error"] = None
    return row


@router.get("/alphas/{name}/source", response_model=AlphaSource)
def get_source(name: str, ctx: Context = Depends(get_context)) -> dict[str, Any]:
    return alpha_service.read_source(ctx.settings, name)


@router.put("/alphas/{name}/source", response_model=SaveResult)
def put_source(
    name: str,
    body: SaveSource,
    ctx: Context = Depends(get_context),
    if_match: str | None = Header(None),
) -> dict[str, Any]:
    return alpha_service.save_source(ctx.settings, name, body.source, if_match)


@router.delete("/alphas/{name}", status_code=204)
def delete(name: str, ctx: Context = Depends(get_context)) -> Response:
    alpha_service.delete(ctx.settings, name)
    return Response(status_code=204)


@router.post("/alphas/{name}/check", response_model=JobStarted, status_code=202)
def run_check(name: str, body: BacktestRequest, ctx: Context = Depends(get_context)) -> JobStarted:
    request = body.model_dump(by_alias=True)
    request["alpha"] = name

    def work(job: Any) -> dict[str, Any]:
        job.emit("progress", {"phase": "check", "percent": 10.0, "label": name})
        return check.check_alpha(ctx.settings, request)

    job = ctx.jobs.submit("check", f"check {name}", work)
    return JobStarted(job_id=job.id)
