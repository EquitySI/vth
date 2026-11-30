"""The live HTTP API: ``GET /live/drift`` (issue 250), mounted in local mode only.

The route returns the same ``vt.live.drift.v1`` data as ``vth live drift``. It reads the order
audit, the fill journal and the paper state of the application home (``mode=ro``) and calls no
venue. It takes no file path, so a caller cannot point it at another file. Remote mode does not
mount it; a paired phone reaches the command through the gateway and its scope rules.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.concurrency import run_in_threadpool

from vector_trading.errors import ConfigError
from vector_trading.server.context import Context, get_context
from vector_trading.services import drift

router = APIRouter(prefix="/live", tags=["live"])


def _since(text: str | None) -> datetime | None:
    if not text:
        return None
    try:
        value = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ConfigError(
            f"since '{text}' is not an ISO-8601 datetime. Example: 2024-01-11T00:00:00Z."
        ) from exc
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


@router.get("/drift")
async def live_drift(
    account: str = Query(description="The account, written <connector>:<account>."),
    threshold_bps: float = Query(default=drift.DEFAULT_THRESHOLD_BPS),
    since: str | None = Query(default=None),
    limit: int = Query(default=drift.DEFAULT_LIMIT),
    ctx: Context = Depends(get_context),
) -> dict[str, Any]:
    settings = ctx.settings
    return await run_in_threadpool(
        drift.drift_report,
        settings.home,
        account,
        paper_db=settings.data_dir / "paper.sqlite3",
        threshold_bps=threshold_bps,
        since=_since(since),
        limit=limit,
        settings=settings,
    )
