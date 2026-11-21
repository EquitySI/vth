"""The OHLCV store: every bar of every market in one frame, queried by symbol, market and more."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from vector_trading.server.context import Context, get_context
from vector_trading.server.schemas import (
    OhlcvCatalog,
    OhlcvDeleteResult,
    OhlcvPanelRequest,
    OhlcvPanelResult,
    OhlcvQueryRequest,
    OhlcvSelection,
    OhlcvSyncResult,
    QueryResult,
)
from vector_trading.services import downloads, ohlcv

router = APIRouter(prefix="/ohlcv", tags=["ohlcv store"])


@router.get("/catalog", response_model=OhlcvCatalog)
def catalog(ctx: Context = Depends(get_context)) -> dict[str, Any]:
    return ohlcv.catalog(ctx.settings)


@router.post("/query", response_model=QueryResult)
def query(body: OhlcvQueryRequest, ctx: Context = Depends(get_context)) -> dict[str, Any]:
    spec = body.model_dump()
    paging = {k: spec.pop(k) for k in ("columns", "sort", "descending", "offset", "limit")}
    return ohlcv.query(ctx.settings, spec, **paging)


@router.get("/bars")
def bars(
    instrument: str,
    interval: str,
    max_points: int = Query(600, ge=10, le=5000),
    ctx: Context = Depends(get_context),
) -> dict[str, list[Any]]:
    return ohlcv.bars(ctx.settings, instrument, interval, max_points)


@router.post("/panel", response_model=OhlcvPanelResult)
def panel(body: OhlcvPanelRequest, ctx: Context = Depends(get_context)) -> dict[str, Any]:
    """Preview the panel a selection gives; with ``save_as`` save it as a dataset to backtest."""
    spec = body.model_dump()
    save_as, limit = spec.pop("save_as"), spec.pop("limit")
    if save_as:
        return ohlcv.materialize(ctx.settings, spec, save_as, limit)
    return ohlcv.preview(ctx.settings, spec, limit)


@router.post("/delete", response_model=OhlcvDeleteResult)
def delete(body: OhlcvSelection, ctx: Context = Depends(get_context)) -> dict[str, int]:
    return {"removed": ohlcv.remove(ctx.settings, body.model_dump())}


@router.post("/sync", response_model=OhlcvSyncResult)
def sync(ctx: Context = Depends(get_context)) -> dict[str, Any]:
    """Put every downloaded dataset into the store (for files that predate it)."""
    return downloads.sync_ohlcv(ctx.settings)
