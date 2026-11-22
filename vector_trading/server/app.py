"""The FastAPI application: one process serving the API and the built UI (Spec 26)."""

from __future__ import annotations

import os
import platform
import threading
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from vector_trading.host import discover_alphas
from vector_trading.server import errors
from vector_trading.server.context import Context
from vector_trading.server.middleware import RemoteAuthMiddleware
from vector_trading.server.routes import (
    alphas,
    cli,
    data,
    ohlcv,
    optimizations,
    runs,
    service,
    sources,
)
from vector_trading.server.routes import (
    remote as remote_route,
)
from vector_trading.server.schemas import ErrorResponse
from vector_trading.services import completion
from vector_trading.services.jobs import JobManager
from vector_trading.services.remote.audit import AuditLogger
from vector_trading.services.remote.store import RemoteStore
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.sources import Http
from vector_trading.services.store import Store
from vector_trading.version import __version__

DEV_ORIGINS = ["http://127.0.0.1:5173", "http://localhost:5173"]


def create_app(
    settings: Settings | None = None,
    web_dist: Path | None = None,
    http_factory: Callable[[Any, Callable[[str], None] | None], Http] | None = None,
    remote: bool | None = None,
    server_name: str | None = None,
) -> FastAPI:
    """Build the application. ``settings`` default to the ``VT_*`` environment."""
    cfg = (settings or load_settings()).ensure()
    is_remote = (
        remote
        if remote is not None
        else os.environ.get("VT_REMOTE", "").lower() in ("1", "true", "yes", "on")
    )
    remote_dir = cfg.home / "remote"
    remote_dir.mkdir(parents=True, exist_ok=True)
    remote_store = RemoteStore(remote_dir / "remote.sqlite3")
    audit_logger = AuditLogger(remote_dir / "audit.log")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        ctx = Context(cfg, Store(cfg.db_path), JobManager(cfg.max_jobs), http_factory)
        app.state.ctx = ctx
        discover_alphas(cfg.alphas_dir)
        # Jedi is slow on its first request; warm it up off the request path.
        threading.Thread(
            target=lambda: completion.complete(
                cfg, "import vector_trading\nvector_trading.", 2, 15
            ),
            daemon=True,
        ).start()
        try:
            yield
        finally:
            ctx.jobs.shutdown()

    app = FastAPI(
        title="VectorTrading API",
        version=__version__,
        description="Research API: alphas, datasets, backtests, runs and editor intelligence.",
        lifespan=lifespan,
        responses={
            404: {"model": ErrorResponse},
            409: {"model": ErrorResponse},
            422: {"model": ErrorResponse},
        },
    )
    app.state.remote = is_remote
    app.state.server_name = server_name or platform.node()
    app.state.remote_store = remote_store
    app.state.audit_logger = audit_logger

    if is_remote:
        app.add_middleware(RemoteAuthMiddleware, remote_store=remote_store)

    app.add_middleware(
        CORSMiddleware, allow_origins=DEV_ORIGINS, allow_methods=["*"], allow_headers=["*"]
    )
    errors.install(app)
    app.include_router(service.root)
    v1 = APIRouter(prefix="/api/v1")
    v1.include_router(cli.router)
    v1.include_router(remote_route.router)
    # The REST routes below are deprecated: no client uses them any more (Spec 28). The gateway
    # above is the one way in; these stay only while the service tests exercise them.
    for router in (
        service.api,
        alphas.router,
        sources.router,
        data.router,
        ohlcv.router,
        runs.router,
        optimizations.router,
    ):
        v1.include_router(router, deprecated=True)
    app.include_router(v1)

    if not is_remote:
        if web_dist is not None:
            dist = web_dist
        elif os.environ.get("WEB_DIST"):  # the container image sets it
            dist = Path(os.environ["WEB_DIST"])
        else:
            # An installed wheel carries the built UI inside the package (release.yml copies it
            # there); a source checkout has it in web/dist.
            packaged = Path(__file__).resolve().parents[1] / "webui"
            dist = (
                packaged
                if (packaged / "index.html").is_file()
                else (Path(__file__).resolve().parents[2] / "web" / "dist")
            )
        if (dist / "index.html").is_file():
            app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

            @app.get("/{path:path}", include_in_schema=False)
            def spa(path: str) -> FileResponse:  # client-side routes fall back to index.html
                target = (dist / path).resolve()
                if path and dist.resolve() in target.parents and target.is_file():
                    return FileResponse(target)
                return FileResponse(dist / "index.html")

    return app
