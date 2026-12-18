"""The Host, Origin and read guard: the outermost middleware in both modes (Spec 26 section 4.7)."""

from __future__ import annotations

import json
import logging
import threading
import time

from starlette._utils import get_route_path
from starlette.types import ASGIApp, Receive, Scope, Send

from vector_trading.server.remote import make_error_body
from vector_trading.services.origins import (
    CallerRules,
    Defer,
    ReadRequest,
    Refusal,
    judge,
    parse_host_header,
    parse_origin,
)
from vector_trading.services.remote.audit import AuditLog

log = logging.getLogger("vector_trading.server")

MAX_LOGGED = 100
LAST_WARNING = "further refused requests are not logged"

HOST_INVALID_MSG = "the request needs exactly one valid Host header"
ORIGIN_INVALID_MSG = "the Origin header is not one valid origin"
REMOTE_ORIGIN_MSG = (
    "remote mode takes no requests from pages of other sites, only from its own web UI"
)
CROSS_SITE_MSG = (
    "this server takes no reads of /api/ from other sites or from the address bar; "
    "use the web UI or /docs on this server"
)
FETCH_SITE_INVALID_MSG = "the Sec-Fetch-Site header is not one valid value"
NO_FETCH_METADATA_MSG = (
    "a read of /api/ needs the header X-Requested-By (any value), or a call to 127.0.0.1 or [::1]"
)

_DETAIL_KEYS = {
    "HOST_NOT_ALLOWED": "host",
    "ORIGIN_NOT_ALLOWED": "origin",
    "CROSS_SITE_REQUEST": "sec_fetch_site",
}


class _RefusalLog:
    """Logs each distinct ``(reason, value)`` once, up to ``MAX_LOGGED`` per process."""

    def __init__(self) -> None:
        self._seen: set[tuple[str, str]] = set()
        self._done = False
        self._lock = threading.Lock()

    def warn(self, refusal: Refusal) -> None:
        key = (refusal.reason, refusal.value)
        with self._lock:
            if self._done or key in self._seen:
                return
            if len(self._seen) >= MAX_LOGGED:
                self._done = True
                log.warning(LAST_WARNING)
                return
            self._seen.add(key)
        log.warning("refused request: %s %r", refusal.reason, refusal.value)


_REFUSALS = _RefusalLog()


def _is_api(path: str) -> bool:
    return path == "/api" or path.startswith("/api/")


def _message(refusal: Refusal, remote: bool, hosts: list[str], origins: list[str]) -> str:
    reason = refusal.reason
    if reason == "host_not_listed":
        host = parse_host_header(hosts[0])
        name = host.name if host is not None else ""
        return (
            f"this server does not answer to the host name '{name}'; "
            f"to use it, start it with: vth serve --allow-host {name}"
        )
    if reason.startswith("host_"):
        return HOST_INVALID_MSG
    if reason.startswith("origin_") and remote:
        return REMOTE_ORIGIN_MSG
    if reason == "origin_not_listed":
        origin = parse_origin(origins[0]) or ""
        return (
            f"this server takes no requests from pages on {origin}; "
            f"to allow it, start it with: vth serve --allow-origin {origin}"
        )
    if reason.startswith("origin_"):
        return ORIGIN_INVALID_MSG
    if reason == "fetch_site_invalid":
        return FETCH_SITE_INVALID_MSG
    if reason == "no_fetch_metadata":
        return NO_FETCH_METADATA_MSG
    return CROSS_SITE_MSG


class OriginGuardMiddleware:
    """Refuses a foreign Host or Origin, and (local mode) cross-site reads of ``/api/``."""

    def __init__(
        self,
        app: ASGIApp,
        rules: CallerRules,
        remote: bool,
        audit: AuditLog | None = None,
    ) -> None:
        self.app = app
        self.rules = rules
        self.remote = remote
        self.audit = audit

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        kind = scope["type"]
        if kind not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        t0 = time.monotonic()
        hosts: list[str] = []
        origins: list[str] = []
        sites: list[str] = []
        marked = False
        for raw_name, raw_value in scope.get("headers", []):
            name = raw_name.decode("latin-1").lower()
            value = raw_value.decode("latin-1")
            if name == "host":
                hosts.append(value)
            elif name == "origin":
                origins.append(value)
            elif name == "sec-fetch-site":
                sites.append(value)
            elif name == "x-requested-by" and value.strip(" \t"):
                marked = True
        method = scope.get("method", "GET")
        path = scope.get("path", "")
        read = None
        # The router's own path: ``path`` without ``root_path`` (a root path or a parent mount).
        route_path = get_route_path(scope)
        if _is_api(route_path) and (kind == "websocket" or method in ("GET", "HEAD")):
            read = ReadRequest(fetch_sites=sites, marked=marked)

        # Only an HTTP request can be deferred to the export key check (Spec 38 section 5.3).
        refusal = judge(
            self.rules, hosts, origins, read, path=route_path if kind == "http" else None
        )
        if refusal is None:
            await self.app(scope, receive, send)
            return
        if isinstance(refusal, Defer):
            scope.setdefault("state", {})["vt_foreign_origin"] = refusal.origin
            await self.app(scope, receive, send)
            return

        _REFUSALS.warn(refusal)
        if kind == "websocket":
            await send({"type": "websocket.close", "code": 1008})
        else:
            await self._answer(send, refusal, hosts, origins)
        is_health = kind == "http" and method == "GET" and path == "/healthz"
        if self.audit is not None and not is_health:
            client = scope.get("client")
            self.audit.write(
                device_id=None,
                route="other",
                command=None,
                status=refusal.status,
                ok=False,
                code=refusal.kind,
                reason=refusal.reason,
                duration_ms=int((time.monotonic() - t0) * 1000),
                client=client[0] if client else "127.0.0.1",
            )

    async def _answer(
        self, send: Send, refusal: Refusal, hosts: list[str], origins: list[str]
    ) -> None:
        details = {"reason": refusal.reason, _DETAIL_KEYS[refusal.kind]: refusal.value}
        message = _message(refusal, self.remote, hosts, origins)
        body = make_error_body(refusal.kind, message, details)
        payload = json.dumps(body).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": refusal.status,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(payload)).encode("ascii")),
                ],
            }
        )
        await send({"type": "http.response.body", "body": payload})


__all__ = ["OriginGuardMiddleware"]
