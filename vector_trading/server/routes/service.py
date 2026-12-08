"""Service, updates, catalog, profiles and completions."""

from __future__ import annotations

import platform
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from vector_trading import _core
from vector_trading.server.context import Context, get_context
from vector_trading.server.schemas import (
    CompletionRequest,
    CompletionResponse,
    Health,
    JobStarted,
    Meta,
    ProfileRow,
    ProfileYaml,
    UpdateInstallRequest,
    UpdateStatus,
)
from vector_trading.services import catalog, completion, profiles, updater
from vector_trading.version import __version__

root = APIRouter()
api = APIRouter()


@root.get("/healthz", response_model=Health, tags=["service"])
def healthz(request: Request) -> Any:
    if getattr(request.app.state, "remote", None) is not None:
        return JSONResponse({"status": "ok", "version": __version__, "remote": True})
    return Health(
        status="ok",
        service="vector-trading",
        version=__version__,
        engine_version=_core.version(),
        python=platform.python_version(),
        api_versions=["v1"],
    )


@api.get("/meta", response_model=Meta, tags=["service"])
def meta(ctx: Context = Depends(get_context)) -> Meta:
    s = ctx.settings
    return Meta(
        data_dir=str(s.data_dir),
        alphas_dir=str(s.alphas_dir),
        profiles_dir=str(s.profiles_dir),
        db_path=str(s.db_path),
        max_jobs=s.max_jobs,
    )


@api.get("/system/update", response_model=UpdateStatus, tags=["service"])
def update_status(
    force: bool = False, prerelease: bool = False, ctx: Context = Depends(get_context)
) -> dict[str, Any]:
    return updater.check_update(ctx.make_http(), force=force, include_prerelease=prerelease)


@api.post("/system/update/install", response_model=JobStarted, status_code=202, tags=["service"])
def install_update(body: UpdateInstallRequest, ctx: Context = Depends(get_context)) -> JobStarted:
    """Install the newest release as a job; follow it at ``/jobs/{job_id}/events``."""

    def work(job: Any) -> dict[str, Any]:
        def progress(stage: str, percent: float, label: str) -> None:
            job.progress = percent
            job.emit("progress", {"phase": stage, "percent": percent, "label": label})

        return updater.install_update(
            ctx.make_http(job.cancel_token),
            force=body.force,
            include_prerelease=body.prerelease,
            progress=progress,
            cancel=job.cancel_token,
        )

    job = ctx.jobs.submit("update", "install the newest release", work)
    return JobStarted(job_id=job.id)


@api.get("/catalog/operators", tags=["catalog"])
def operators() -> list[dict[str, Any]]:
    return catalog.operators()


@api.get("/catalog/series-api", tags=["catalog"])
def series_api() -> dict[str, Any]:
    return catalog.series_api()


@api.get("/catalog/columns", tags=["catalog"])
def columns(dataset: str, ctx: Context = Depends(get_context)) -> list[dict[str, str]]:
    return catalog.columns(ctx.settings, dataset)


@api.get("/profiles", response_model=list[ProfileRow], tags=["profiles"])
def list_profiles(ctx: Context = Depends(get_context)) -> list[dict[str, Any]]:
    return profiles.list_profiles(ctx.settings)


@api.get("/profiles/{profile_id}", tags=["profiles"])
def get_profile(profile_id: str, ctx: Context = Depends(get_context)) -> dict[str, Any]:
    found = profiles.get_profile(ctx.settings, profile_id, kinds=profiles.KINDS)
    profile: dict[str, Any] = found.to_dict()
    return profile


@api.post("/profiles/validate", tags=["profiles"])
def validate_profile(body: ProfileYaml) -> dict[str, Any]:
    return profiles.validate_yaml(body.yaml)


@api.post("/completions", response_model=CompletionResponse, tags=["editor"])
def completions(body: CompletionRequest, ctx: Context = Depends(get_context)) -> dict[str, Any]:
    if body.kind == "hover":
        return {"items": [], **completion.hover(body.source, body.line, body.column)}
    if body.kind == "signature":
        return {"items": [], **completion.signature(body.source, body.line, body.column)}
    return completion.complete(ctx.settings, body.source, body.line, body.column, body.dataset)
