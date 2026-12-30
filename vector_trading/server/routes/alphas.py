"""Alpha files, validation and the causality check."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, Response
from pydantic import Field

from vector_trading.host import get_alpha
from vector_trading.server.context import Context, get_context
from vector_trading.server.schemas import (
    AlphaModel,
    AlphaPreview,
    AlphaSource,
    BacktestRequest,
    JobStarted,
    LibraryRow,
    NewAlpha,
    Out,
    PoolRequest,
    PoolResult,
    SaveResult,
    SaveSource,
    SuggestedName,
    ValidateRequest,
    ValidateResponse,
)
from vector_trading.services import alphas as alpha_service
from vector_trading.services import check, library, lint, pool

router = APIRouter(tags=["alphas"])


class WeightedPoolRequest(PoolRequest):
    """The pool request with the optional weights (PORT-00); without them it is the old call."""

    weights: Literal["equal", "inverse_vol", "inverse-vol", "custom"] | None = Field(
        None,
        description="also combine the alphas: equal, inverse_vol (alias inverse-vol) or custom",
    )
    custom: dict[str, float] | None = Field(
        None, max_length=40, description="alpha to weight for custom (positive, normalised)"
    )


class PortfolioStats(Out):
    days: int
    sharpe: float | None = None
    annual_return: float | None = None
    total_return: float
    mdd: float
    start: str | None = None
    end: str | None = None
    vol: float | None = None
    alphas: int
    overlap_days: int


class PortfolioRow(Out):
    alpha: str
    weight: float
    days: int
    sharpe: float | None = None
    annual_return: float | None = None
    total_return: float
    mdd: float
    start: str | None = None
    end: str | None = None
    vol: float | None = None


class Diversification(Out):
    ratio: float | None = None
    weighted_vol: float | None = None
    portfolio_vol: float | None = None
    days: int
    alphas: int
    reason: str | None = None


class Turnover(Out):
    value: float | None = None
    reason: str


class Portfolio(Out):
    method: str
    weights: dict[str, float]
    rule: str
    in_sample: bool
    dates: list[str]
    equity: list[float | None]
    drawdown: list[float | None]
    alphas_per_day: list[int]
    stats: PortfolioStats
    diversification: Diversification
    table: list[PortfolioRow]
    turnover: Turnover
    notes: list[str]


class WeightedPoolResult(PoolResult):
    portfolio: Portfolio


@router.get("/alphas", response_model=list[AlphaModel])
def list_alphas(ctx: Context = Depends(get_context)) -> list[dict[str, Any]]:
    return alpha_service.list_all(ctx.settings)


@router.get("/alphas/library", response_model=list[LibraryRow])
def alpha_library(ctx: Context = Depends(get_context)) -> list[dict[str, Any]]:
    """Every alpha with its run counts and the metrics of its latest successful backtest."""
    return library.library(ctx.settings, ctx.store)


@router.post(
    "/alphas/pool",
    response_model=None,
    responses={200: {"model": WeightedPoolResult, "description": "portfolio only with weights"}},
)
def alpha_pool(body: WeightedPoolRequest, ctx: Context = Depends(get_context)) -> dict[str, Any]:
    """Compare alphas as a pool: correlation, curves, equal-weight pool and what adds least.
    With ``weights`` or ``custom`` it also combines them (``portfolio``); read-only."""
    out = pool.build(
        ctx.store, body.alphas, body.runs, body.suggest, weights=body.weights, custom=body.custom
    )
    model = WeightedPoolResult if "portfolio" in out else PoolResult
    return model.model_validate(out).model_dump(mode="json")


@router.get("/alphas/suggest-name", response_model=SuggestedName)
def suggest_name(ctx: Context = Depends(get_context)) -> dict[str, str]:
    """A readable random name (``amber_falcon``) that no alpha uses yet."""
    return {"name": alpha_service.suggest_name(ctx.settings)}


@router.post("/alphas/preview", response_model=AlphaPreview)
def preview_alpha(body: NewAlpha, ctx: Context = Depends(get_context)) -> dict[str, Any]:
    """The source a new alpha would get, with its data block, without creating it."""
    return alpha_service.preview(
        ctx.settings, body.name, body.template, body.data, body.description
    )


@router.post("/alphas", response_model=AlphaSource, status_code=201)
def create_alpha(body: NewAlpha, ctx: Context = Depends(get_context)) -> dict[str, Any]:
    return alpha_service.create(
        ctx.settings, body.name, body.template, body.data, body.description, "user"
    )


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
    return alpha_service.save_source(ctx.settings, name, body.source, if_match, "user")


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
        with check.run_hooks(job.cancel_token, None):
            return check.check_alpha(ctx.settings, request)

    job = ctx.jobs.submit("check", f"check {name}", work)
    return JobStarted(job_id=job.id)
