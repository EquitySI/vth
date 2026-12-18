"""The one-click change routes of the Plugins page (Spec 41 section 16), local mode only.

``GET /api/v1/plugins/changes`` says what this machine offers by click. ``POST .../prepare`` shows
and keeps a plan, ``POST .../apply`` runs exactly it as a job, ``GET .../jobs/{job_id}`` reads the
job (its stage, percent and log lines), ``POST .../jobs/{job_id}/cancel`` stops it before it
installs and ``POST /api/v1/plugins/pin`` pins or unpins. ``POST /api/v1/plugins/session/pair`` and
``.../confirm`` pair the page (CCR-41-11): the server shows a code on its own terminal, the person
types it into the page, and the session cookie is replaced by a granted one. A JS plugin changes
from any session of the local page; a Python package, a profile or a dataset only from a granted
one (``services.plugin_ui_session``).

The guard of every change call, in order, each refusal ``FORBIDDEN`` with one reason: the gateway's
``extra["origin"]`` is ``local`` and the caller is on this machine (``not_local``); the server does
not run as a bot or a harness and the call presents no credential (``not_ui_session``); ``Origin``
is this server's own (``bad_origin``); ``Sec-Fetch-Site: same-origin`` (``bad_fetch_site``);
``X-Requested-By: vth-ui`` (``missing_requested_by``); ``Content-Type: application/json``
(``bad_content_type``). Then the rate limits, the request, and for ``apply`` the confirmation,
which is bound to the session cookie ``prepare`` (or ``pair``) set.
"""

from __future__ import annotations

import ipaddress
import json
import os
import threading
from typing import Any

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from vector_trading.services.plugin_change_rules import (
    ACTIONS,
    KINDS,
    REQUESTED_BY,
    Refused,
    forbid,
    parse_apply,
    parse_pin,
    parse_prepare,
    request_name,
    ui_session_refusal,
)
from vector_trading.services.plugin_changes import ChangeService
from vector_trading.services.plugin_ui_session import GRANT_SECONDS

router = APIRouter(prefix="/plugins", tags=["plugin changes"])

SESSION_COOKIE = "vth_ui_session"
COOKIE_PATH = "/api/v1/plugins"
MAX_BODY = 4096
_MAKE = threading.Lock()


def service_of(request: Request) -> ChangeService:
    """The change service of this application: made on first use, so a restart starts empty."""
    with _MAKE:
        service = getattr(request.app.state, "plugin_changes", None)
        if not isinstance(service, ChangeService):
            service = ChangeService()
            request.app.state.plugin_changes = service
        return service


def _origin_flag(request: Request) -> str:
    """``extra["origin"]`` of the gateway's commands for this request (``routes.cli._shared``)."""
    from vector_trading.server.routes.cli import _shared

    return str(_shared(request).extra.get("origin"))


def _on_this_machine(request: Request) -> bool:
    host = request.client.host if request.client else ""
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _where(request: Request) -> str:
    """``local``, ``lan`` (local mode, a caller on another machine) or ``remote``."""
    flag = _origin_flag(request)
    if flag != "local":
        return flag[:40]
    return "local" if _on_this_machine(request) else "lan"


def _check(request: Request, where: str, *, change: bool) -> None:
    """The guard; ``where`` is ``_where(request)``; ``change`` adds the ``Origin`` and content
    type of a POST."""
    if where != "local":
        raise forbid(
            "not_local",
            "only the web or desktop app on the machine that runs this server changes plugins; "
            "never a phone, a tablet or another computer",
        )
    refusal = ui_session_refusal(os.environ, request.headers.getlist("authorization"))
    if refusal is not None:
        raise refusal
    own = f"{request.url.scheme}://{request.headers.get('host', '')}".lower()
    origins = request.headers.getlist("origin")
    if change and (len(origins) != 1 or origins[0].strip().lower() != own):
        raise forbid("bad_origin", "the call must come from a page of this server")
    if request.headers.getlist("sec-fetch-site") != ["same-origin"]:
        raise forbid("bad_fetch_site", "the call must come from a page of this server")
    if request.headers.getlist("x-requested-by") != [REQUESTED_BY]:
        raise forbid("missing_requested_by", f"the call needs X-Requested-By: {REQUESTED_BY}")
    types = request.headers.getlist("content-type")
    media = types[0].partition(";")[0].strip().lower() if len(types) == 1 else ""
    if change and media != "application/json":
        raise forbid("bad_content_type", "the body must be application/json")


async def _json(request: Request) -> Any:
    raw = await request.body()
    if len(raw) > MAX_BODY:
        raise Refused("INVALID", "bad_request", f"the body is larger than {MAX_BODY} bytes")
    try:
        return json.loads(raw)
    except ValueError:
        raise Refused("INVALID", "bad_request", "the body is not JSON") from None


def _refusal(exc: Refused) -> JSONResponse:
    return JSONResponse(exc.document(), status_code=exc.status)


def _audit_refusal(
    service: ChangeService, step: str, exc: Refused, body: Any, session: str | None, where: str
) -> None:
    asked = body if isinstance(body, dict) else {}
    action = asked.get("action") if asked.get("action") in ACTIONS else None
    if step == "pin":
        action = "unpin" if asked.get("version", "") is None else "pin"
    fields: dict[str, Any] = {
        "action": action,
        "kind": asked.get("kind") if asked.get("kind") in KINDS else None,
        "name": request_name(body),
    }
    fields.update(exc.context)
    service.audit.write(
        step=step, origin=where, session=session, result="refused", reason=exc.reason, **fields
    )


def _with_session(
    response: JSONResponse,
    request: Request,
    session: str,
    minted: bool,
    max_age: int | None = None,
) -> None:
    if minted:
        response.set_cookie(
            SESSION_COOKIE,
            session,
            max_age=max_age,
            httponly=True,
            samesite="strict",
            path=COOKIE_PATH,
            secure=request.url.scheme == "https",
        )


@router.get("/changes", response_model=None)
def capabilities(request: Request) -> Any:
    """``vt.plugins.changes.v1``: what this machine offers by click, and whether this caller is
    the local app (``local``); the page hides every change control otherwise."""
    session = request.cookies.get(SESSION_COOKIE)
    return service_of(request).capabilities(local=_where(request) == "local", session=session)


@router.post("/changes/prepare", response_model=None)
async def prepare(request: Request) -> Any:
    """Show and keep the plan of one change (``changePrepareResponse``); nothing is installed."""
    service = service_of(request)
    body: Any = None
    where = _where(request)
    session = request.cookies.get(SESSION_COOKIE)
    try:
        _check(request, where, change=True)
        body = await _json(request)
        service.take(service.prepare_window, "prepare")
        asked = parse_prepare(body)
        session, minted = service.session(session)
        settings = request.app.state.ctx.settings
        doc = await run_in_threadpool(service.prepare, session, asked, settings)
    except Refused as exc:
        _audit_refusal(service, "prepare", exc, body, session, where)
        return _refusal(exc)
    review = doc["review"]
    service.audit.write(
        step="prepare",
        action=asked["action"],
        kind=review["kind"],
        name=review["name"],
        **{"from": review["from_version"]},
        to=review["to_version"],
        commit=review["commit"],
        source_url=review["source_url"],
        origin=where,
        session=session,
        result="prepared",
    )
    response = JSONResponse(doc)
    _with_session(response, request, session, minted)
    return response


@router.post("/changes/apply", response_model=None)
async def apply(request: Request) -> Any:
    """Run the plan a ``confirm_id`` names (``changeApplyResponse``), as a background job."""
    service = service_of(request)
    body: Any = None
    where = _where(request)
    session = request.cookies.get(SESSION_COOKIE)
    session = session if service.known(session) else None
    try:
        _check(request, where, change=True)
        body = await _json(request)
        service.take(service.apply_window, "apply")
        confirm = parse_apply(body)
        settings = request.app.state.ctx.settings
        job = await run_in_threadpool(service.apply, session, confirm, settings, where)
    except Refused as exc:
        _audit_refusal(service, "apply", exc, body, session, where)
        return _refusal(exc)
    return {"job_id": job.job_id}


@router.get("/changes/jobs/{job_id}", response_model=None)
def job(job_id: str, request: Request) -> Any:
    """``changeJob``: the state, the stage, the percent, the last log lines, whether it can still
    be cancelled and, once it ended, the result of a change job."""
    service = service_of(request)
    try:
        _check(request, _where(request), change=False)
        found = service.job(request.cookies.get(SESSION_COOKIE), job_id)
    except Refused as exc:
        return _refusal(exc)
    return found.document()


@router.post("/changes/jobs/{job_id}/cancel", response_model=None)
async def cancel(job_id: str, request: Request) -> Any:
    """Ask a change job of this session to stop (CCR-41-13): ``changeJob`` with ``cancel``
    ``requested``, and the job ends ``cancelled`` at its next stage. ``BUSY`` with ``job_done``
    once it ended, or ``too_late`` once it is installing."""
    service = service_of(request)
    try:
        _check(request, _where(request), change=True)
        body = await _json(request)
        if body != {}:
            raise Refused("INVALID", "bad_request", "the request is {}")
        found = service.cancel(request.cookies.get(SESSION_COOKIE), job_id)
    except Refused as exc:
        return _refusal(exc)
    return found.document()


@router.post("/pin", response_model=None)
async def pin(request: Request) -> Any:
    """Pin an installed JS plugin at a version, or take the pin off (``changePinResponse``)."""
    service = service_of(request)
    body: Any = None
    where = _where(request)
    session = request.cookies.get(SESSION_COOKIE)
    try:
        _check(request, where, change=True)
        body = await _json(request)
        service.take(service.pin_window, "pin")
        asked = parse_pin(body)
        session, minted = service.session(session)
        settings = request.app.state.ctx.settings
        doc = await run_in_threadpool(service.pin, asked, session, settings)
    except Refused as exc:
        _audit_refusal(service, "pin", exc, body, session, where)
        return _refusal(exc)
    service.audit.write(
        step="pin",
        action="pin" if doc["pinned"] else "unpin",
        kind=doc["kind"],
        name=doc["name"],
        to=doc["version"],
        origin=where,
        session=session,
        result="changed",
    )
    response = JSONResponse(doc)
    _with_session(response, request, session, minted)
    return response


@router.post("/session/pair", response_model=None)
async def pair(request: Request) -> Any:
    """Ask for a pairing code; the server shows it on its own terminal, never in the answer."""
    service = service_of(request)
    where = _where(request)
    session = request.cookies.get(SESSION_COOKIE)
    try:
        _check(request, where, change=True)
        body = await _json(request)
        if body != {}:
            raise Refused("INVALID", "bad_request", "the request is {}")
        session, minted = service.session(session)
        page = f"{request.url.scheme}://{request.headers.get('host', '')}"
        doc = await run_in_threadpool(service.ui.pair, session, page)
    except Refused as exc:
        service.audit.write(
            step="session", action="pair", origin=where, session=session, result="refused",
            reason=exc.reason,
        )  # fmt: skip
        return _refusal(exc)
    service.audit.write(
        step="session", action="pair", origin=where, session=session, result="prepared"
    )
    response = JSONResponse(doc)
    _with_session(response, request, session, minted)
    return response


@router.post("/session/confirm", response_model=None)
async def confirm(request: Request) -> Any:
    """Take the code the person typed; the answer replaces the session cookie with a granted
    one, for ``GRANT_SECONDS``."""
    service = service_of(request)
    where = _where(request)
    session = request.cookies.get(SESSION_COOKIE)
    session = session if service.known(session) else None
    try:
        _check(request, where, change=True)
        body = await _json(request)
        if not isinstance(body, dict) or set(body) != {"code"} or not isinstance(body["code"], str):
            raise Refused("INVALID", "bad_request", "the request is {code}")
        if session is None:
            raise forbid("code_unknown", "this page asked for no code; ask for one first")
        old = session
        fresh, seconds = service.ui.confirm(old, body["code"], lambda: service.rotate(old))
    except Refused as exc:
        service.audit.write(
            step="session", action="confirm", origin=where, session=session, result="refused",
            reason=exc.reason,
        )  # fmt: skip
        return _refusal(exc)
    service.audit.write(
        step="session", action="confirm", origin=where, session=old, result="changed"
    )
    response = JSONResponse({"paired": True, **service.ui.state(fresh)})
    _with_session(response, request, fresh, True, max_age=int(seconds))
    return response


__all__ = ["GRANT_SECONDS", "router", "service_of"]
