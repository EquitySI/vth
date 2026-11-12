"""FastAPI Thin Async Server exposing core engine and SQLite database via REST API.

No custom domain logic: delegates directly to the exact same services as the CLI.
"""

from pathlib import Path
from typing import Dict, Any, Optional
from fastapi import FastAPI, HTTPException, Query
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware

from vector_trading.core.registry import list_alphas
from vector_trading.core.profile import list_profiles, get_profile, ProfileValidationError
from vector_trading.optimize.snapshots import SnapshotStore, DEFAULT_DB_PATH

app = FastAPI(title="VectorTrading Thin API Server", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/v1/health")
def health():
    return {"status": "ok", "engine": "VectorTrading", "version": "0.1.0"}


@app.get("/api/v1/alphas")
def get_alphas():
    return {"alphas": list_alphas()}


@app.get("/api/v1/profiles")
def get_all_profiles():
    profiles = list_profiles()
    return {
        "total": len(profiles),
        "profiles": [p.to_dict() for p in profiles],
    }


@app.get("/api/v1/profiles/{profile_id}")
def get_single_profile(profile_id: str):
    try:
        prof = get_profile(profile_id)
        return {"profile": prof.to_dict()}
    except (KeyError, FileNotFoundError, ProfileValidationError) as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.get("/api/v1/runs")
def list_runs(
    alpha: Optional[str] = Query(None, description="Filter by alpha name"),
    profile: Optional[str] = Query(None, description="Filter by market profile"),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=100, description="Items per page"),
    db_path: str = DEFAULT_DB_PATH,
):
    """List historical simulation runs with filtering and pagination."""
    store = SnapshotStore(db_path=db_path)
    total = store.count_runs(alpha_name=alpha, profile=profile)
    offset = (page - 1) * page_size
    runs = store.list_runs(alpha_name=alpha, profile=profile, limit=page_size, offset=offset)
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "runs": runs,
    }


@app.get("/api/v1/runs/{run_id}")
def get_run(
    run_id: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    objective: str = Query("sharpe_ratio"),
    min_trades: Optional[int] = Query(None),
    db_path: str = DEFAULT_DB_PATH,
):
    """Retrieve details and paginated simulation steps for a run."""
    store = SnapshotStore(db_path=db_path)
    run = store.get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found")

    total_steps = store.count_run_steps(run_id=run_id, min_trades=min_trades)
    offset = (page - 1) * page_size
    steps = store.get_run_steps(
        run_id=run_id, limit=page_size, offset=offset, objective=objective, min_trades=min_trades
    )
    return {
        "run": run,
        "total_steps": total_steps,
        "page": page,
        "page_size": page_size,
        "steps": steps,
    }


# Static mount for React Web UI (web/dist) if built
dist_path = Path(__file__).parent.parent.parent / "web" / "dist"
if dist_path.exists():
    app.mount("/", StaticFiles(directory=str(dist_path), html=True), name="web")
