"""Remote mode configuration, state, auth middleware, and endpoints (Spec 30 §3)."""

from __future__ import annotations

import json
import secrets
import threading
import time
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator
from starlette._utils import get_route_path
from starlette.types import ASGIApp, Receive, Scope, Send

from vector_trading.cli.runner import dumps
from vector_trading.server import remote_access, remote_nodes, remote_pair_answers
from vector_trading.server.laptop_page import LAPTOP_PAIR_PATH
from vector_trading.server.pair_page import PAIR_PAGE_HEADERS, render_pair_page
from vector_trading.services.origins import OAUTH_DISCOVERY_PREFIXES, is_export_path
from vector_trading.services.remote import audit, nodes, pairing, server_json, store
from vector_trading.services.remote.calls import DetachedCalls
from vector_trading.version import __version__

UNAUTH_MSG = "a valid device token is required; pair this phone again with: vth remote pair"
PAIR_INVALID_MSG = (
    "the pairing code is wrong, used or expired; create a new one on the PC with: vth remote pair"
)


@dataclass(frozen=True)
class RemoteConfig:
    """Configuration for remote companion mode (Spec 30 §3.1)."""

    name: str  # server name shown on the phone
    host: str  # advertised address
    port: int  # advertised port


def _served_fingerprint(config: RemoteConfig, home: Path) -> str | None:
    """The certificate fingerprint of a TLS server, from the ``server.json`` written before it."""
    info = server_json.read_server_json(home) or {}
    served = (info.get("scheme"), info.get("host"), info.get("port"))
    if served != ("https", config.host, config.port):
        return None
    return str(info.get("fp") or "") or None


class RemoteState:
    """Process-wide state held on app.state.remote in remote mode."""

    def __init__(
        self,
        config: RemoteConfig,
        store_instance: store.RemoteStore,
        rate_limiter: pairing.RateLimiter,
        audit_log: audit.AuditLog,
        home_label: str = "trading",
        clock: Callable[[], datetime] | None = None,
        detached: DetachedCalls | None = None,
        watch_interval: float = 2.0,
    ) -> None:
        self.config = config
        self.store = store_instance
        # The store is <home>/remote/remote.sqlite3.
        self.fingerprint = _served_fingerprint(config, store_instance.path.parent.parent)
        self.rate_limiter = rate_limiter
        self.audit_log = audit_log
        self.home_label = home_label
        self.clock = clock or (lambda: datetime.now(UTC))
        # Active streaming calls: call_id -> (cancel_token, device_id)
        self.call_owners: dict[str, str] = {}
        self.call_tokens: dict[str, Any] = {}
        # Concurrency tracking: device_id -> set of active call_ids
        self.active_device_streams: dict[str, set[str]] = {}
        self.lock = threading.Lock()
        # Detached chat calls and the revocation watcher's period (Spec 30 section 11).
        self.detached = detached or DetachedCalls(time.monotonic, encode=dumps)
        self.watch_interval = watch_interval

    def cancel_device_calls(self, device_id: str) -> None:
        """Cancel every running call of a device and drop its detached calls (section 11.7)."""
        with self.lock:
            tokens = [
                self.call_tokens[call_id]
                for call_id, owner in self.call_owners.items()
                if owner == device_id and call_id in self.call_tokens
            ]
        self.detached.revoke_device(device_id)
        for token in tokens:
            token.cancel()


def make_error_body(
    kind: str,
    message: str,
    details: dict[str, str] | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Build the Spec 26 / Spec 30 error body (Spec 30 §3.3)."""
    req_id = request_id or ("q_" + secrets.token_hex(5))
    return {
        "error": {
            "kind": kind,
            "message": message,
            "details": details or {},
            "problems": [],
            "request_id": req_id,
        }
    }


def error_response(
    kind: str,
    message: str,
    status_code: int,
    details: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    """Build a JSONResponse with the Spec 30 error body."""
    body = make_error_body(kind, message, details)
    return JSONResponse(content=body, status_code=status_code, headers=headers)


# Table 3.2 route matching
def _is_public_route(method: str, path: str) -> bool:
    if method == "GET" and path == "/healthz":
        return True
    return bool(method == "POST" and path == "/api/v1/remote/pair")


def _is_export_route(path: str) -> bool:
    """An export path or an OAuth discovery path: the export key check decides, or 404
    (Spec 38 section 8). ``path`` is the router path, never ``scope["path"]``."""
    return is_export_path(path) or path.startswith(OAUTH_DISCOVERY_PREFIXES)


def _is_table_route(method: str, path: str) -> bool:
    if _is_public_route(method, path):
        return True
    if method == "GET" and path == "/api/v1/remote/me":
        return True
    if method == "POST" and path == "/api/v1/remote/unpair":
        return True
    if method == "GET" and path == "/api/v1/cli/commands":
        return True
    if method == "POST" and path == "/api/v1/cli":
        return True
    if method == "POST" and path == "/api/v1/cli/stream":
        return True
    if path.startswith("/api/v1/node/"):  # served by vth serve --node; a paired main only
        return True
    return bool(method == "POST" and path.startswith("/api/v1/cli/") and path.endswith("/cancel"))


class RemoteAuthMiddleware:
    """Enforces M-4 in remote mode: strict Bearer token authentication (Spec 30 §3.2)."""

    def __init__(self, app: ASGIApp, remote_state: RemoteState) -> None:
        self.app = app
        self.state = remote_state

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        kind = scope["type"]
        if kind not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        # A websocket is checked like a request; no route of remote mode takes one.
        method = scope.get("method", "GET") if kind == "http" else "WEBSOCKET"
        path = scope.get("path", "")
        route = get_route_path(scope)
        client_tuple = scope.get("client")
        client_ip = client_tuple[0] if client_tuple else "127.0.0.1"
        t0 = time.monotonic()

        # The pair page takes no token and reads nothing from the request (Spec 30 §12.6).
        if method == "GET" and route == "/pair":
            await self._pair_page(send, client_ip, t0)
            return
        # A laptop's sign-in form: an operator code for the cookie (remote_access).
        if method == "POST" and route == LAPTOP_PAIR_PATH:
            await remote_access.laptop_pair(self.state, scope, receive, send, client_ip, t0)
            return

        # 1. Public route check
        if _is_public_route(method, path):
            await self.app(scope, receive, send)
            return

        # Export and discovery paths take no device token and write no device audit line.
        if kind == "http" and _is_export_route(route):
            await self.app(scope, receive, send)
            return

        # 2. ``Authorization: Bearer <token>`` exactly, or the laptop's cookie (remote_access).
        headers: list[tuple[bytes, bytes]] = list(scope.get("headers", []))
        cred = remote_access.credential(headers)
        device = self.state.store.device_for_token(cred.token) if cred is not None else None
        reason: str | None = None
        if device is not None and self.state.store.revoke_idle(device):
            # Not seen for 90 days: this request revokes it (Spec 30 §3.9).
            self.state.cancel_device_calls(device.id)
            device, reason = None, "idle"
        on_cookie = cred is not None and cred.source == "cookie"
        if device is not None and on_cookie and device.scope != remote_access.OPERATOR_SCOPE:
            device, reason = None, "cookie_scope"  # the cookie is a laptop's, never a phone's
        if device is None or device.revoked:
            # A token of a device revoked earlier is told so, and the device's refused_at is set.
            revoked = remote_access.revoked(self.state, cred) if reason is None else None
            await self._unauthorized(scope, send, method, route, client_ip, t0, reason, revoked)
            return

        # A call of /api/ on the cookie carries a header no other site's form or link can add.
        if on_cookie and remote_access.is_api(route) and not remote_access.marked(headers):
            await self._reject(scope, send, 403, "CROSS_SITE_REQUEST", remote_access.MARK_MSG)
            self._audit(device.id, 403, "CROSS_SITE_REQUEST", "no_mark", client_ip, t0)
            return

        # 3. Authenticated request to a route outside Table 3.2 gets 404 NOT_FOUND; an operator
        # also reads the web UI.
        web = device.scope == remote_access.OPERATOR_SCOPE and remote_access.is_web_route(
            method, route
        )
        if not (web or _is_table_route(method, path)):
            await self._reject(scope, send, 404, "NOT_FOUND", "not found")
            self._audit(device.id, 404, "NOT_FOUND", None, client_ip, t0)
            return

        # 4. Touch device & attach to request state
        self.state.store.touch(device.id, client_ip)
        scope.setdefault("state", {})["device"] = device

        await self.app(scope, receive, send)

    async def _unauthorized(
        self,
        scope: Scope,
        send: Send,
        method: str,
        route: str,
        client_ip: str,
        t0: float,
        reason: str | None,
        revoked: dict[str, Any] | None = None,
    ) -> None:
        """401: the sign-in page for a browser loading the web UI, else the error body;
        ``DEVICE_REVOKED`` with ``revoked_at`` for the token of a revoked device."""
        headers = list(scope.get("headers", []))
        page = remote_access.is_web_route(method, route) and remote_access.wants_page(headers)
        note = remote_access.revoked_message(revoked) if revoked else None
        kind = "DEVICE_REVOKED" if revoked else "UNAUTHORIZED"
        if scope["type"] == "http" and page:
            await remote_access.send_sign_in(send, self.state.config.name, note)
        else:
            bearer = [(b"www-authenticate", b"Bearer")]
            details = {"revoked_at": revoked["revoked_at"]} if revoked else None
            message = note or UNAUTH_MSG
            await self._reject(scope, send, 401, kind, message, headers=bearer, details=details)
        self._audit(revoked["id"] if revoked else None, 401, kind, reason, client_ip, t0)

    def _audit(
        self,
        device_id: str | None,
        status: int,
        code: str,
        reason: str | None,
        client_ip: str,
        t0: float,
    ) -> None:
        self.state.audit_log.write(
            device_id=device_id,
            route="other",
            command=None,
            status=status,
            ok=False,
            code=code,
            reason=reason,
            duration_ms=int((time.monotonic() - t0) * 1000),
            client=client_ip,
        )

    async def _pair_page(self, send: Send, client_ip: str, t0: float) -> None:
        cfg = self.state.config
        payload = render_pair_page(cfg.name, cfg.host, cfg.port, self.state.fingerprint)
        headers = [(key.encode("ascii"), value.encode("ascii")) for key, value in PAIR_PAGE_HEADERS]
        headers.append((b"content-length", str(len(payload)).encode("ascii")))
        await send({"type": "http.response.start", "status": 200, "headers": headers})
        await send({"type": "http.response.body", "body": payload})
        self.state.audit_log.write(
            device_id=None,
            route="pair_page",
            command=None,
            status=200,
            ok=True,
            code=None,
            reason=None,
            duration_ms=int((time.monotonic() - t0) * 1000),
            client=client_ip,
        )

    async def _reject(
        self,
        scope: Scope,
        send: Send,
        status: int,
        kind: str,
        message: str,
        headers: list[tuple[bytes, bytes]] | None = None,
        details: dict[str, str] | None = None,
    ) -> None:
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        payload = json.dumps(make_error_body(kind, message, details)).encode("utf-8")
        out_headers: list[tuple[bytes, bytes]] = [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(payload)).encode("ascii")),
        ]
        out_headers.extend(headers or [])
        await send({"type": "http.response.start", "status": status, "headers": out_headers})
        await send({"type": "http.response.body", "body": payload})


# Pydantic Schemas for Remote Endpoints
class ServerInfo(BaseModel):
    name: str
    version: str
    home_label: str


class PairRequest(BaseModel):
    code: str = Field(min_length=1, max_length=32)
    device_name: str
    platform: str
    # Sent by a main pairing with a worker (Spec 28 section 3.2).
    node_id: str | None = Field(None, pattern=r"^n_[0-9a-f]{16}$")
    protocol: int | None = Field(None, ge=0, le=1000)
    nonce: str | None = Field(None, min_length=16, max_length=128)
    check: bool = False

    @field_validator("device_name")
    @classmethod
    def validate_device_name(cls, v: str) -> str:
        trimmed = v.strip()
        if not (1 <= len(trimmed) <= 64):
            raise ValueError("device_name must be 1 to 64 characters after trimming whitespace")
        if any(unicodedata.category(c) == "Cc" for c in trimmed):
            raise ValueError("device_name must not contain Unicode control characters (Cc)")
        return trimmed

    @field_validator("platform")
    @classmethod
    def validate_platform(cls, v: str) -> str:
        if v not in store.PLATFORM_SCOPE:
            raise ValueError("platform must be one of " + ", ".join(store.PLATFORM_SCOPE))
        return v


class PairResponse(BaseModel):
    device_id: str
    token: str
    scope: str
    server: ServerInfo
    node: remote_nodes.NodeInfo | None = None


class MeResponse(BaseModel):
    device_id: str
    name: str
    platform: str
    scope: str
    created: str
    last_seen: str
    server: ServerInfo
    #: The vth versions and node protocols this server works with (UX11-02).
    accepts: dict[str, str]
    protocol_range: dict[str, int]


class UnpairResponse(BaseModel):
    device_id: str
    revoked: bool


router = APIRouter(prefix="/remote", tags=["remote"])


def _get_remote_state(request: Request) -> RemoteState:
    state = getattr(request.app.state, "remote", None)
    if state is None or not isinstance(state, RemoteState):
        raise HTTPException(status_code=500, detail="remote mode state not initialized")
    return state


@router.post("/pair", response_model=PairResponse, response_model_exclude_none=True)
def pair(body: PairRequest, request: Request) -> Any:
    """Redeem a pairing code and issue a device token (Spec 30 §3.4)."""
    t0 = time.monotonic()
    st = _get_remote_state(request)
    client_tuple = request.client
    client_ip = client_tuple.host if client_tuple else "127.0.0.1"

    # 1. Rate limiter check
    retry_after = st.rate_limiter.retry_after(client_ip)
    if retry_after > 0:
        dur = int((time.monotonic() - t0) * 1000)
        st.audit_log.write(
            device_id=None,
            route="pair",
            command=None,
            status=429,
            ok=False,
            code="PAIR_RATE_LIMITED",
            reason=None,
            duration_ms=dur,
            client=client_ip,
        )
        return error_response(
            kind="PAIR_RATE_LIMITED",
            message=f"too many wrong pairing codes; try again in {retry_after} s",
            status_code=429,
            details={"retry_after": str(retry_after)},
            headers={"Retry-After": str(retry_after)},
        )

    # 2. Normalize code
    norm = pairing.normalize_code(body.code)
    if norm is None:
        return remote_pair_answers.refused(st, body.code, body.platform, client_ip, t0)

    # A main with a node protocol out of range: refused before the code is used.
    kind, refusal = remote_nodes.version_refusal(body.platform, body.protocol, body.nonce)
    if kind:
        return remote_nodes.refusal_response(st.audit_log, kind, refusal, client_ip, t0)
    if body.check:  # a main reads who the worker is before it pairs; nothing is used
        return remote_pair_answers.probe(st, norm, body.platform, body.nonce, client_ip, t0)

    # 3. Redeem in one transaction
    redeem_result = st.store.redeem(
        code=norm,
        device_name=body.device_name,
        platform=body.platform,
        client=client_ip,
        node_id=body.node_id,
    )
    if redeem_result is None:
        return remote_pair_answers.refused(st, body.code, body.platform, client_ip, t0)

    # 4. Success
    st.rate_limiter.success(client_ip)
    device, token = redeem_result
    server_info = ServerInfo(
        name=st.config.name,
        version=__version__,
        home_label=st.home_label,
    )
    dur = int((time.monotonic() - t0) * 1000)
    st.audit_log.write(
        device_id=device.id,
        route="pair",
        command=None,
        status=200,
        ok=True,
        code=None,
        reason=None,
        duration_ms=dur,
        client=client_ip,
    )
    home = st.store.path.parent.parent  # the store is <home>/remote/remote.sqlite3
    return PairResponse(
        device_id=device.id,
        token=token,
        scope=device.scope,
        server=server_info,
        node=remote_nodes.node_info(home, body.nonce, device.scope),
    )


@router.get("/me", response_model=MeResponse)
def me(request: Request) -> Any:
    """Return caller's device status and server info (Spec 30 §3.6)."""
    t0 = time.monotonic()
    st = _get_remote_state(request)
    device: store.Device = request.state.device
    client_tuple = request.client
    client_ip = client_tuple.host if client_tuple else "127.0.0.1"

    server_info = ServerInfo(
        name=st.config.name,
        version=__version__,
        home_label=st.home_label,
    )
    dur = int((time.monotonic() - t0) * 1000)
    st.audit_log.write(
        device_id=device.id,
        route="me",
        command=None,
        status=200,
        ok=True,
        code=None,
        reason=None,
        duration_ms=dur,
        client=client_ip,
    )
    return MeResponse(
        device_id=device.id,
        name=device.name,
        platform=device.platform,
        scope=device.scope,
        created=device.created,
        last_seen=device.last_seen,
        server=server_info,
        accepts=remote_pair_answers.accepted_versions(),
        protocol_range={"min": nodes.MIN_PROTOCOL, "max": nodes.MAX_PROTOCOL},
    )


@router.post("/unpair", response_model=UnpairResponse)
def unpair(request: Request) -> Any:
    """Revoke caller's device pairing (Spec 30 §3.6)."""
    t0 = time.monotonic()
    st = _get_remote_state(request)
    device: store.Device = request.state.device
    client_tuple = request.client
    client_ip = client_tuple.host if client_tuple else "127.0.0.1"

    st.store.revoke(device.id)
    st.cancel_device_calls(device.id)
    node_jobs = getattr(request.app.state, "node_jobs", None)
    if node_jobs is not None:  # a main unpaired from this worker: its jobs here end (DIST-08)
        node_jobs.forget(device.id)
    dur = int((time.monotonic() - t0) * 1000)
    st.audit_log.write(
        device_id=device.id,
        route="unpair",
        command=None,
        status=200,
        ok=True,
        code=None,
        reason=None,
        duration_ms=dur,
        client=client_ip,
    )
    return UnpairResponse(device_id=device.id, revoked=True)


__all__ = [
    "RemoteAuthMiddleware",
    "RemoteConfig",
    "RemoteState",
    "error_response",
    "make_error_body",
    "router",
]
