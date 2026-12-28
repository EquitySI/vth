"""The FastAPI application: one process serving the API and the built UI (Spec 26, Spec 30)."""

from __future__ import annotations

import os
import threading
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import APIRouter, FastAPI
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from vector_trading.connectors.service import ConnectorService, utc_now
from vector_trading.errors import ConfigError
from vector_trading.host import discover_alphas
from vector_trading.server import errors, node_routes
from vector_trading.server.access_log import install_access_log_filter
from vector_trading.server.context import Context
from vector_trading.server.export_auth import KEY_FILE, ExportAuth, ExportCorsMiddleware
from vector_trading.server.export_auth import install_errors as install_export_errors
from vector_trading.server.origin_guard import OriginGuardMiddleware
from vector_trading.server.remote import (
    RemoteAuthMiddleware,
    RemoteConfig,
    RemoteState,
    make_error_body,
)
from vector_trading.server.remote import (
    router as remote_router,
)
from vector_trading.server.routes import (
    alphas,
    broker_read,
    cli,
    connectors,
    data,
    export,
    live,
    mcp,
    ohlcv,
    optimizations,
    plugins_catalog,
    plugins_changes,
    plugins_js,
    runs,
    service,
    sources,
    system_metrics,
    usage,
)
from vector_trading.server.running import RunningCalls, stop_running_calls
from vector_trading.server.schemas import ErrorResponse
from vector_trading.services import completion
from vector_trading.services.alert_check import AlertCheckThread, connector_alerts
from vector_trading.services.alerts import AlertStore
from vector_trading.services.bots.scheduler import SchedulerThread
from vector_trading.services.dispatch import recovery
from vector_trading.services.dispatch.node_server import NodeJobs
from vector_trading.services.export import Feed
from vector_trading.services.export.sources import default_sources
from vector_trading.services.export_keys import export_dir
from vector_trading.services.follows import FollowSupervisor
from vector_trading.services.jobs import JobManager
from vector_trading.services.live_supervisor import LiveSupervisor
from vector_trading.services.origins import (
    OAUTH_DISCOVERY_PREFIXES,
    CallerRules,
    parse_host_list,
    parse_origin_list,
)
from vector_trading.services.remote import remote_dir
from vector_trading.services.remote.audit import AuditLog
from vector_trading.services.remote.node_watch import NodeWatch
from vector_trading.services.remote.pairing import RateLimiter
from vector_trading.services.remote.store import RemoteStore
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.sources import Http
from vector_trading.services.store import Store
from vector_trading.version import __version__

DEV_ORIGINS = ["http://127.0.0.1:5173", "http://localhost:5173"]


async def _no_oauth() -> JSONResponse:
    """There is no OAuth authorization server: 404 JSON, never the web UI (Spec 38 7.3)."""
    body = make_error_body("NOT_FOUND", "this server has no OAuth authorization server")
    return JSONResponse(body, status_code=404)


def _has_control_character(path: str) -> bool:
    """True for a NUL or any other control character: no id or file name holds one."""
    return any(ord(char) < 0x20 or ord(char) == 0x7F for char in path)


def _not_found() -> JSONResponse:
    return JSONResponse(make_error_body("NOT_FOUND", "not found"), status_code=404)


def _add_oauth_discovery(app: FastAPI) -> None:
    for prefix in OAUTH_DISCOVERY_PREFIXES:
        for path in (prefix, f"{prefix}/{{rest:path}}"):
            app.add_api_route(path, _no_oauth, methods=["GET"], include_in_schema=False)


def _web_dist(web_dist: Path | None) -> Path:
    if web_dist is not None:
        return web_dist
    if os.environ.get("WEB_DIST"):  # the container image sets it
        return Path(os.environ["WEB_DIST"])
    # An installed wheel carries the built UI inside the package (release.yml copies it there); a
    # source checkout has it in web/dist.
    packaged = Path(__file__).resolve().parents[1] / "webui"
    if (packaged / "index.html").is_file():
        return packaged
    return Path(__file__).resolve().parents[2] / "web" / "dist"


def _mount_web_ui(app: FastAPI, web_dist: Path | None) -> None:
    """The built UI and its client-side routes, after every other route."""
    dist = _web_dist(web_dist)
    if not (dist / "index.html").is_file():
        return
    app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> Response:  # client-side routes fall back to index.html
        if _has_control_character(path):
            return _not_found()
        target = (dist / path).resolve()
        if path and dist.resolve() in target.parents and target.is_file():
            return FileResponse(target)
        return FileResponse(dist / "index.html")


def create_app(
    settings: Settings | None = None,
    web_dist: Path | None = None,
    http_factory: Callable[[Any, Callable[[str], None] | None], Http] | None = None,
    remote: RemoteConfig | None = None,
    scheduler: bool | None = None,
    *,
    checks: bool | None = None,
    node: bool | None = None,
    allowed_hosts: str | None = None,
    allowed_origins: str | None = None,
) -> FastAPI:
    """Build the application (Spec 30 §3.1). ``settings`` default to the ``VT_*`` environment.

    ``scheduler`` starts the scheduler loop of Spec 32 section 8.2: ``True`` always, ``False``
    never, and ``None`` only when the environment sets ``VT_SCHEDULER=1`` (``vth serve`` does).

    ``checks`` starts the server's own loops, which do not depend on the scheduler: the spool
    replay, the worker check and the feeds of the followed datasets (Spec 27 section 4.2) of a
    main, and the 60 s sign-in check of Spec 30 section 14.5.
    ``True`` always, ``False`` never, and ``None`` when the scheduler starts or ``VT_SCHEDULER``
    is ``1`` or ``0``: ``vth serve`` writes ``0`` for ``--no-scheduler``.

    ``node`` (remote mode only; ``None`` reads ``VT_NODE=1``) serves the worker's node routes of
    distributed mode (``vth serve --node``).

    ``allowed_hosts`` and ``allowed_origins`` are comma lists of extra host names and origins for
    local mode (Spec 26 section 4.7); ``None`` reads ``VT_ALLOWED_HOSTS`` and
    ``VT_ALLOWED_ORIGINS``. Remote mode reads neither.
    """
    cfg = (settings or load_settings()).ensure()
    install_access_log_filter()
    # The key check reads <home>/export/keys.sqlite3 once it exists; no request creates it.
    export_auth = ExportAuth(export_dir(cfg.home) / KEY_FILE)

    # Determine remote configuration (Spec 30 §3.1)
    if remote is None:
        vt_remote = os.environ.get("VT_REMOTE")
        if vt_remote == "1":
            try:
                remote_name = os.environ["VT_REMOTE_NAME"]
                remote_host = os.environ["VT_REMOTE_HOST"]
                remote_port = int(os.environ["VT_REMOTE_PORT"])
                remote = RemoteConfig(name=remote_name, host=remote_host, port=remote_port)
            except (KeyError, ValueError) as err:
                raise ConfigError(
                    f"invalid or missing remote configuration in environment: {err}"
                ) from err

    remote_state: RemoteState | None = None
    if remote is not None:
        r_dir = remote_dir(cfg.home)
        r_store = RemoteStore(r_dir / "remote.sqlite3")
        r_limiter = RateLimiter(clock=time.monotonic)
        r_audit = AuditLog(r_dir / "audit.log")
        remote_state = RemoteState(
            config=remote,
            store_instance=r_store,
            rate_limiter=r_limiter,
            audit_log=r_audit,
            home_label=cfg.home.name,
        )

    node_jobs: NodeJobs | None = None
    if node is None:
        node = os.environ.get("VT_NODE") == "1"
    if node and remote_state is not None:
        node_jobs = NodeJobs(cfg.home)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        ctx = Context(cfg, Store(cfg.db_path), JobManager(cfg.max_jobs), http_factory)
        app.state.ctx = ctx
        app.state.running_calls = RunningCalls()
        discover_alphas(cfg.alphas_dir)
        # Jedi is slow on its first request; warm it up off the request path. It takes the
        # completion lock with a short timeout, so it never delays a request that is already
        # running.
        threading.Thread(target=completion.warm_up, daemon=True).start()
        start_scheduler = scheduler
        if start_scheduler is None:
            start_scheduler = os.environ.get("VT_SCHEDULER") == "1"
        start_checks = checks
        if start_checks is None:
            start_checks = start_scheduler or os.environ.get("VT_SCHEDULER") in ("0", "1")
        scheduler_thread: SchedulerThread | None = None
        alert_check: AlertCheckThread | None = None
        replay: recovery.Replay | None = None
        watch: NodeWatch | None = None
        follows: FollowSupervisor | None = None
        lives: LiveSupervisor | None = None
        if start_scheduler:
            scheduler_thread = SchedulerThread(cfg.home, host="serve")
            scheduler_thread.start()
        if start_checks:
            if node_jobs is None:  # the main takes what its workers kept while it was away
                replay = recovery.Replay(recovery.main_of(cfg, ctx.store))
                replay.start()
                watch = NodeWatch(cfg.home)  # and asks its workers every 30 s (UX11-02)
                watch.start()
                # Every follow is off until a person turns it on: a fresh home starts no feed.
                follows = FollowSupervisor(cfg, lambda name: sources.start_feed(ctx, name))
                follows.start()
                # A live session whose process is gone comes back; only one a person started.
                lives = LiveSupervisor(cfg)
                lives.start()
            # The 60 s check of Spec 30 section 14.5 runs with or without the scheduler.
            alert_check = AlertCheckThread(cfg.home, AlertStore(cfg.db_path, utc_now))
            alert_check.start()
        # Built here, started by the first export request that passes the key check.
        # A sign-in this feed finds lost raises its alert like any other call (Spec 30 14.5).
        sign_in_alerts = connector_alerts(AlertStore(cfg.db_path, utc_now))
        feed = Feed(
            default_sources(cfg, lambda: ConnectorService(cfg.home, on_alert=sign_in_alerts))
        )
        app.state.export_feed = feed
        try:
            yield
        finally:
            # A chat turn can outlive its client: end the programs of the turns still running.
            await run_in_threadpool(stop_running_calls, app)
            feed.stop()
            if follows is not None:  # before the jobs end: a feed it stops keeps its follow
                await run_in_threadpool(follows.stop)
            if lives is not None:  # the sessions themselves go on
                await run_in_threadpool(lives.stop)
            if alert_check is not None:
                alert_check.stop()
            if node_jobs is not None:
                node_jobs.shutdown()
            if replay is not None:
                replay.stop()
            if watch is not None:
                watch.stop()
            if scheduler_thread is not None:
                scheduler_thread.stop()
            ctx.jobs.shutdown()

    # In remote mode: docs_url, redoc_url, openapi_url are None (Spec 30 §3.1)
    docs_url = None if remote_state is not None else "/docs"
    redoc_url = None if remote_state is not None else "/redoc"
    openapi_url = None if remote_state is not None else "/openapi.json"

    app = FastAPI(
        title="Vector Trading Harness API",
        version=__version__,
        description="Research API: alphas, datasets, backtests, runs and editor intelligence.",
        lifespan=lifespan,
        docs_url=docs_url,
        redoc_url=redoc_url,
        openapi_url=openapi_url,
        responses={
            404: {"model": ErrorResponse},
            409: {"model": ErrorResponse},
            422: {"model": ErrorResponse},
        },
    )
    app.state.remote = remote_state
    app.state.node_jobs = node_jobs
    app.state.export_auth = export_auth
    app.state.get_key_store = export_auth.get_key_store
    app.state.export_streams = export.StreamLimits()

    if remote_state is not None:
        # Remote mode wiring (Spec 30 §3.1, §3.2)
        app.add_middleware(RemoteAuthMiddleware, remote_state=remote_state)
        app.add_middleware(ExportCorsMiddleware, auth=export_auth)
        # The guard is added last, so it runs first (Spec 26 section 4.7).
        app.add_middleware(
            OriginGuardMiddleware,
            rules=CallerRules(
                check_names=False, names=frozenset(), origins=frozenset(), check_reads=False
            ),
            remote=True,
            audit=remote_state.audit_log,
        )
        errors.install(app)
        install_export_errors(app)
        app.include_router(service.root)  # GET /healthz
        v1 = APIRouter(prefix="/api/v1")
        v1.include_router(cli.router)  # gateway /api/v1/cli/*
        v1.include_router(remote_router)  # /api/v1/remote/*
        if node_jobs is not None:
            v1.include_router(node_routes.router)  # /api/v1/node/*, a paired main only
        v1.include_router(export.router)  # /api/v1/export/*, key holders only
        v1.include_router(mcp.router)  # /api/v1/export/mcp, key holders only
        v1.include_router(export.catch_all)  # after every other export route
        app.include_router(v1)
        _add_oauth_discovery(app)
        # The web UI for a laptop paired with the main: RemoteAuthMiddleware serves it to scope
        # operator only, and a worker (serve --node) serves none. No CORS middleware and no
        # deprecated REST routes in remote mode.
        if node_jobs is None:
            _mount_web_ui(app, web_dist)
    else:
        # Normal mode wiring
        if allowed_hosts is None:
            allowed_hosts = os.environ.get("VT_ALLOWED_HOSTS", "")
        if allowed_origins is None:
            allowed_origins = os.environ.get("VT_ALLOWED_ORIGINS", "")
        hosts = parse_host_list(allowed_hosts)
        origins = parse_origin_list(allowed_origins)
        app.add_middleware(
            CORSMiddleware,
            allow_origins=[*DEV_ORIGINS, *sorted(origins)],
            allow_methods=["*"],
            allow_headers=["*"],
        )
        app.add_middleware(ExportCorsMiddleware, auth=export_auth)
        # The guard is added last, so it runs first (Spec 26 section 4.7).
        app.add_middleware(
            OriginGuardMiddleware,
            rules=CallerRules(
                check_names=True,
                names=frozenset({"localhost"}) | hosts,
                origins=frozenset(DEV_ORIGINS) | origins,
                check_reads=True,
            ),
            remote=False,
        )
        errors.install(app)
        install_export_errors(app)
        app.include_router(service.root)
        v1 = APIRouter(prefix="/api/v1")
        v1.include_router(cli.router)
        v1.include_router(connectors.router)
        v1.include_router(live.router)  # GET /api/v1/live/drift, read only
        v1.include_router(plugins_js.api)  # JS plugins: the list and two market reads
        v1.include_router(plugins_js.catalog)  # GET /api/v1/plugins/catalog
        v1.include_router(plugins_catalog.router)  # the catalog's images and entry text
        v1.include_router(plugins_changes.router)  # one-click JS plugin changes, local only
        v1.include_router(system_metrics.api)  # GET /api/v1/system/sample, read only
        v1.include_router(usage.api)  # GET /api/v1/usage/summary, read only
        v1.include_router(broker_read.api)  # GET /api/v1/broker-read/..., an account read only
        v1.include_router(export.router)
        v1.include_router(mcp.router)
        v1.include_router(export.catch_all)  # after every other export route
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
        _add_oauth_discovery(app)  # before the web UI fallback
        app.include_router(plugins_js.static)  # /plugins-static/, before the web UI fallback

        _mount_web_ui(app, web_dist)

    return app
