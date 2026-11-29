"""The export key check and CORS on export paths (Spec 38 section 5).

The guard of Spec 26 section 4.7 marks an HTTP request to an export path whose ``Origin`` is a
well-formed foreign one with ``scope["state"]["vt_foreign_origin"]``; :func:`require_key` and
:class:`ExportCorsMiddleware` decide it here. No key, hash or store data goes into an answer,
an exception message or a log line.
"""

from __future__ import annotations

import json
import math
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import anyio.to_thread
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette._utils import get_route_path
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from vector_trading.server.remote import make_error_body
from vector_trading.services.export_keys import ExportKey, KeyStore
from vector_trading.services.origins import (
    EXPORT_PREFIX,
    OAUTH_DISCOVERY_PREFIXES,
    is_export_path,
)

EVENTS_PATH = "/api/v1/export/events"
MCP_PATH = "/api/v1/export/mcp"
KEY_FILE = "keys.sqlite3"

MAX_FAILURES = 10
FAILURE_WINDOW = 60.0
LOCK_SECONDS = 60.0
#: Addresses the limiter remembers at once; the least recently failing is forgotten first.
MAX_ADDRESSES = 4096
ORIGINS_TTL = 2.0

KEY_IN_URL_MSG = "send the key in the Authorization header"
CONFLICT_MSG = "the key in the URL and the key in the Authorization header differ"
REQUIRED_MSG = "an export key is required; create one with: vth export keys create NAME"
INVALID_MSG = "the export key is not valid"

ALLOW_METHODS = b"GET, POST, OPTIONS"
ALLOW_HEADERS = (
    b"authorization, content-type, accept, last-event-id, mcp-protocol-version, mcp-method, "
    b"mcp-name"
)
EXPOSE_HEADERS = b"mcp-protocol-version"
MAX_AGE = b"600"

_BEARER = "bearer"
#: What a malformed or repeated ``Authorization`` header presents: a key nothing verifies.
_MALFORMED = ""
_CORS_HEADERS = frozenset(
    {
        b"access-control-allow-origin",
        b"access-control-allow-credentials",
        b"access-control-expose-headers",
    }
)


class ExportAuthError(Exception):
    """An answer of the key check: the status, the Spec 38 section 5.5 kind and message."""

    def __init__(
        self,
        status: int,
        kind: str,
        message: str,
        details: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(kind)
        self.status = status
        self.kind = kind
        self.message = message
        self.details = details or {}
        self.headers = headers or {}


def no_listed_origin(origin: str) -> ExportAuthError:
    return ExportAuthError(
        403,
        "ORIGIN_NOT_ALLOWED",
        f"no export key allows requests from pages on {origin}",
        {"origin": origin},
    )


def _unauthorized(kind: str, message: str) -> ExportAuthError:
    return ExportAuthError(401, kind, message, headers={"WWW-Authenticate": "Bearer"})


class FailureLimiter:
    """Wrong keys per client address: ``MAX_FAILURES`` in ``FAILURE_WINDOW`` seconds lock the
    address for ``LOCK_SECONDS``. In memory, with an injected monotonic clock.

    Memory is bounded: an address holds at most ``MAX_FAILURES`` times, entries whose window and
    lock are over are dropped, and past ``max_addresses`` the least recently failing address is
    forgotten. Forgetting only helps a caller that already spreads its failures over thousands
    of addresses, which the per-address limit cannot stop anyway."""

    def __init__(
        self,
        clock: Callable[[], float],
        max_failures: int = MAX_FAILURES,
        window: float = FAILURE_WINDOW,
        lock: float = LOCK_SECONDS,
        max_addresses: int = MAX_ADDRESSES,
    ) -> None:
        self._clock = clock
        self._max_failures = max_failures
        self._window = window
        self._lock_time = lock
        self._max_addresses = max_addresses
        self._mutex = threading.Lock()
        # address -> (failure times inside the window, locked until)
        self._entries: OrderedDict[str, tuple[list[float], float]] = OrderedDict()

    def __len__(self) -> int:
        with self._mutex:
            return len(self._entries)

    def retry_after(self, address: str) -> int:
        """Whole seconds the address stays locked (at least 1), or 0 when it is not locked."""
        now = self._clock()
        with self._mutex:
            entry = self._entries.get(address)
            if entry is None:
                return 0
            remaining = entry[1] - now
        if remaining <= 0:
            return 0
        return max(1, math.ceil(remaining))

    def failure(self, address: str) -> None:
        """Count one wrong key for the address."""
        now = self._clock()
        with self._mutex:
            times, locked_until = self._entries.pop(address, ([], 0.0))
            times = [t for t in times if t > now - self._window]
            times.append(now)
            if len(times) >= self._max_failures:
                locked_until = now + self._lock_time
                times = []
            self._entries[address] = (times, locked_until)
            self._prune(now)

    def _prune(self, now: float) -> None:
        cutoff = now - self._window
        stale = [
            address
            for address, (times, locked_until) in self._entries.items()
            if locked_until <= now and all(t <= cutoff for t in times)
        ]
        for address in stale:
            del self._entries[address]
        while len(self._entries) > self._max_addresses:
            self._entries.popitem(last=False)


class ExportAuth:
    """The process state of the key check, held on ``app.state.export_auth``."""

    def __init__(
        self,
        path: Path,
        now: Callable[[], datetime] | None = None,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self.path = path
        self.now = now or (lambda: datetime.now(UTC))
        self.monotonic = monotonic
        self.limiter = FailureLimiter(clock=monotonic)
        self._store: KeyStore | None = None
        self._mutex = threading.Lock()
        self._origins: frozenset[str] = frozenset()
        self._origins_at: float | None = None

    def get_key_store(self) -> KeyStore | None:
        """The store once ``keys.sqlite3`` exists; until then ``None``, checked on each call.

        Nothing here creates the file: only ``export keys create`` does."""
        with self._mutex:
            if self._store is None and self.path.is_file():
                self._store = KeyStore(self.path)
            return self._store

    def _read_origins(self) -> frozenset[str]:
        store = self.get_key_store()
        if store is None:
            return frozenset()
        return store.allowed_origins(self.now())

    async def allowed_origins(self) -> frozenset[str]:
        """The origins of the active keys, read at most every ``ORIGINS_TTL`` seconds."""
        at = self.monotonic()
        with self._mutex:
            fresh = self._origins_at is not None and at - self._origins_at < ORIGINS_TTL
            if fresh:
                return self._origins
        origins = await anyio.to_thread.run_sync(self._read_origins)
        with self._mutex:
            self._origins = origins
            self._origins_at = at
        return origins


def export_auth_for(app: Any) -> ExportAuth:
    """The key check state of ``app``; an app built without it fails the request (500)."""
    auth = getattr(app.state, "export_auth", None)
    if not isinstance(auth, ExportAuth):
        raise RuntimeError("the export key check is not configured")
    return auth


def get_key_store(app: Any) -> KeyStore | None:
    """The export key store of ``app``, or ``None`` while ``keys.sqlite3`` does not exist."""
    return export_auth_for(app).get_key_store()


def _header_key(values: list[str]) -> str | None:
    """The key of ``Authorization: Bearer <key>``: the scheme without case, one space, and
    the whole rest. A repeated or malformed header presents a key that never verifies."""
    if not values:
        return None
    if len(values) > 1:
        return _MALFORMED
    scheme, sep, rest = values[0].partition(" ")
    if sep != " " or scheme.lower() != _BEARER or not rest:
        return _MALFORMED
    return rest


def presented_key(request: Request) -> str | None:
    """The key the request presents, ``None`` when it presents none.

    The header comes first. The query parameter ``key`` is taken only on ``GET EVENTS_PATH``;
    elsewhere it is refused, as are several of them and a header and query that differ."""
    header = _header_key(request.headers.getlist("authorization"))
    query = [value for name, value in request.query_params.multi_items() if name == "key"]
    if not query:
        return header
    on_events = request.method == "GET" and get_route_path(request.scope) == EVENTS_PATH
    if not on_events:
        raise ExportAuthError(400, "KEY_IN_URL_REFUSED", KEY_IN_URL_MSG)
    if len(query) > 1:
        raise ExportAuthError(400, "EXPORT_KEY_CONFLICT", CONFLICT_MSG)
    if header is not None and header != query[0]:
        raise ExportAuthError(400, "EXPORT_KEY_CONFLICT", CONFLICT_MSG)
    return query[0]


def _client(request: Request) -> str:
    """The TCP peer address; ``X-Forwarded-For`` and ``Forwarded`` are never read here."""
    return request.client.host if request.client is not None else ""


def _foreign_origin(request: Request) -> str | None:
    state = request.scope.get("state") or {}
    origin = state.get("vt_foreign_origin")
    return origin if isinstance(origin, str) else None


def _cross_site(request: Request) -> bool:
    """A wrong key that another site's page sent without an ``Origin``, by Fetch Metadata.

    Such a failure is not counted (Spec 38 section 5.3): the request has no ``Origin`` and its
    ``Sec-Fetch-Site`` headers are present and are not exactly one ``same-origin``. A browser
    sets that header itself; a page cannot change it."""
    if request.headers.getlist("origin"):
        return False
    sites = request.headers.getlist("sec-fetch-site")
    return bool(sites) and sites != ["same-origin"]


def _route(request: Request) -> str:
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    return path if isinstance(path, str) else get_route_path(request.scope)


async def require_key(request: Request) -> ExportKey:
    """The FastAPI dependency of every export route (Spec 38 section 5.3)."""
    auth = export_auth_for(request.app)
    foreign = _foreign_origin(request)

    # 1. A foreign origin that no active key lists: the key is not read, nothing is counted.
    if foreign is not None and foreign not in await auth.allowed_origins():
        raise no_listed_origin(foreign)

    # 2. A locked address.
    address = _client(request)
    wait = auth.limiter.retry_after(address)
    if wait > 0:
        raise ExportAuthError(
            429,
            "EXPORT_RATE_LIMITED",
            f"too many invalid export keys from this address; try again in {wait} s",
            {"retry_after": str(wait)},
            {"Retry-After": str(wait)},
        )

    # 3. No key.
    presented = presented_key(request)
    if presented is None:
        raise _unauthorized("EXPORT_KEY_REQUIRED", REQUIRED_MSG)

    # 4. Unknown, revoked, expired or malformed: one answer, one failure unless cross-site.
    now = auth.now()
    store = auth.get_key_store()
    key = None if store is None else await anyio.to_thread.run_sync(store.verify, presented, now)
    if store is None or key is None:
        if not _cross_site(request):
            auth.limiter.failure(address)
        raise _unauthorized("EXPORT_KEY_INVALID", INVALID_MSG)

    # 5. A foreign origin the key does not list.
    if foreign is not None and foreign not in key.origins:
        raise ExportAuthError(
            403,
            "ORIGIN_NOT_ALLOWED",
            f"this key does not allow requests from pages on {foreign}",
            {"origin": foreign},
        )

    # 6. The usage row, then the key for the route.
    origins = request.headers.getlist("origin")
    await anyio.to_thread.run_sync(
        store.touch,
        key.id,
        address,
        origins[0] if len(origins) == 1 else None,
        request.headers.get("user-agent"),
        _route(request),
        now,
    )
    request.state.export_key = key
    return key


def _error_payload(exc: ExportAuthError) -> bytes:
    return json.dumps(make_error_body(exc.kind, exc.message, exc.details)).encode("utf-8")


def install_errors(app: FastAPI) -> None:
    """Answer :class:`ExportAuthError` with the Spec 26 section 7 body."""

    @app.exception_handler(ExportAuthError)
    async def _export_auth(_: Request, exc: ExportAuthError) -> JSONResponse:
        body = make_error_body(exc.kind, exc.message, exc.details)
        return JSONResponse(body, status_code=exc.status, headers=exc.headers)


def _origin_headers(origin: str) -> list[tuple[bytes, bytes]]:
    return [
        (b"access-control-allow-origin", origin.encode("latin-1")),
        (b"vary", b"Origin"),
    ]


class ExportCorsMiddleware:
    """CORS for export paths only, for origins that an active key lists (Spec 38 section 5.4).

    It acts on HTTP requests under ``EXPORT_PREFIX`` that the guard marked with
    ``vt_foreign_origin``; it never sends ``Access-Control-Allow-Credentials``."""

    def __init__(self, app: ASGIApp, auth: ExportAuth) -> None:
        self.app = app
        self.auth = auth

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not is_export_path(get_route_path(scope)):
            await self.app(scope, receive, send)
            return
        origin = (scope.get("state") or {}).get("vt_foreign_origin")
        if not isinstance(origin, str):
            await self.app(scope, receive, send)
            return
        allowed = origin in await self.auth.allowed_origins()
        preflight = _has_header(scope, b"access-control-request-method")
        if scope.get("method") == "OPTIONS" and preflight:
            await self._preflight(send, origin, allowed)
            return
        if not allowed:
            await self.app(scope, receive, send)
            return

        async def send_with_cors(message: Message) -> None:
            if message["type"] == "http.response.start":
                message = {**message, "headers": _with_cors(message.get("headers", []), origin)}
            await send(message)

        await self.app(scope, receive, send_with_cors)

    async def _preflight(self, send: Send, origin: str, allowed: bool) -> None:
        if not allowed:
            payload = _error_payload(no_listed_origin(origin))
            await send(
                {
                    "type": "http.response.start",
                    "status": 403,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(payload)).encode("ascii")),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": payload})
            return
        headers = [
            *_origin_headers(origin),
            (b"access-control-allow-methods", ALLOW_METHODS),
            (b"access-control-allow-headers", ALLOW_HEADERS),
            (b"access-control-max-age", MAX_AGE),
        ]
        await send({"type": "http.response.start", "status": 204, "headers": headers})
        await send({"type": "http.response.body", "body": b""})


def _has_header(scope: Scope, name: bytes) -> bool:
    return any(raw.lower() == name for raw, _ in scope.get("headers", []))


def _with_cors(headers: Any, origin: str) -> list[tuple[bytes, bytes]]:
    """The response headers without any CORS header an inner layer set, plus this origin's."""
    kept: list[tuple[bytes, bytes]] = []
    vary: list[bytes] = []
    for name, value in headers:
        lower = bytes(name).lower()
        if lower in _CORS_HEADERS:
            continue
        if lower == b"vary":
            vary.append(bytes(value))
            continue
        kept.append((bytes(name), bytes(value)))
    tokens = [t.strip() for value in vary for t in value.split(b",") if t.strip()]
    if not any(t.lower() == b"origin" for t in tokens):
        tokens.append(b"Origin")
    vary_value = b", ".join(tokens)
    return [
        *kept,
        (b"access-control-allow-origin", origin.encode("latin-1")),
        (b"vary", vary_value),
        (b"access-control-expose-headers", EXPOSE_HEADERS),
    ]


__all__ = [
    "EVENTS_PATH",
    "EXPORT_PREFIX",
    "KEY_FILE",
    "MCP_PATH",
    "OAUTH_DISCOVERY_PREFIXES",
    "ExportAuth",
    "ExportAuthError",
    "ExportCorsMiddleware",
    "FailureLimiter",
    "get_key_store",
    "install_errors",
    "presented_key",
    "require_key",
]
