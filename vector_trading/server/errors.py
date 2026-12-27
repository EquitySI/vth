"""One error shape for every failure (Spec 26 section 7, Spec 30 section 3.3)."""

from __future__ import annotations

import logging
import math
import re
import secrets
import uuid
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from vector_trading import errors as vt_errors
from vector_trading.connectors.errors import ConnectorError
from vector_trading.services.plugin_starter import connector_error
from vector_trading.services.remote.errors import (
    CommandForbidden,
    PairCodeInvalid,
    PairRateLimited,
)

log = logging.getLogger("vector_trading.server")

_STATUS = {
    "AlphaNotFoundError": 404,
    "CancelledError": 409,
    "StoreError": 500,
    "InternalError": 500,
}


#: The ``StoreError`` of a run id prefix that names more than one run: the caller's error.
_AMBIGUOUS_RUN = re.compile(r"run id '.*' matches more than one run \(", re.DOTALL)


def _status(kind: str, exc: Exception) -> int:
    """The HTTP status of a library error: a 404 for an unknown id, else by its class; every
    class not in ``_STATUS`` is a 422."""
    if getattr(exc, "unknown_id", False):
        return 404
    if kind == "StoreError" and _AMBIGUOUS_RUN.match(str(exc)):
        return 422
    return _STATUS.get(kind, 422)


#: Connector error code -> HTTP status (Spec 33); every other connector code is a 422.
_CONNECTOR_STATUS = {
    "CONNECTOR_NOT_FOUND": 404,
    "CONNECTOR_AUTH_REQUIRED": 401,
    "CONNECTOR_CHALLENGE_EXPIRED": 401,
    "CONNECTOR_RATE_LIMITED": 429,
    "VENUE_UNAVAILABLE": 503,
}


#: The ``CONNECTOR_CONFIG`` of an account that nobody added: an unknown id.
_NO_ACCOUNT = re.compile(r"account '[^']*' does not exist\.")


def _connector_status(exc: ConnectorError) -> int:
    if exc.code == "CONNECTOR_CONFIG" and _NO_ACCOUNT.match(str(exc)):
        return 404
    return _CONNECTOR_STATUS.get(exc.code, 422)


def _retry_after(details: dict[str, Any]) -> str | None:
    """Whole seconds for the ``Retry-After`` header, from ``details.retry_after`` when numeric."""
    raw = details.get("retry_after")
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or raw < 0:
        return None
    return str(max(1, math.ceil(raw)))


def _body(
    kind: str,
    message: str,
    request_id: str,
    problems: list[str] | None = None,
    details: dict[str, Any] | None = None,
) -> dict[str, object]:
    return {
        "error": {
            "kind": kind,
            "message": message,
            "details": details or {},
            "problems": problems or [],
            "request_id": request_id,
        }
    }


def install(app: FastAPI) -> None:
    """Register the exception handlers."""

    @app.exception_handler(CommandForbidden)
    async def _forbidden(_: Request, exc: CommandForbidden) -> JSONResponse:
        request_id = "q_" + secrets.token_hex(5)
        details = {"command": exc.command, "reason": exc.reason}
        if exc.option is not None:
            details["option"] = exc.option
        return JSONResponse(
            _body("FORBIDDEN_COMMAND", str(exc), request_id, details=details),
            status_code=403,
        )

    @app.exception_handler(PairCodeInvalid)
    async def _pair_code_invalid(_: Request, exc: PairCodeInvalid) -> JSONResponse:
        request_id = "q_" + secrets.token_hex(5)
        msg = (
            "the pairing code is wrong, used or expired; "
            "create a new one on the PC with: vth remote pair"
        )
        return JSONResponse(
            _body(
                "PAIR_CODE_INVALID",
                msg,
                request_id,
            ),
            status_code=401,
        )

    @app.exception_handler(PairRateLimited)
    async def _pair_rate_limited(_: Request, exc: PairRateLimited) -> JSONResponse:
        request_id = "q_" + secrets.token_hex(5)
        headers = {"Retry-After": str(exc.retry_after)}
        details = {"retry_after": str(exc.retry_after)}
        return JSONResponse(
            _body(
                "PAIR_RATE_LIMITED",
                f"too many wrong pairing codes; try again in {exc.retry_after} s",
                request_id,
                details=details,
            ),
            status_code=429,
            headers=headers,
        )

    @app.exception_handler(vt_errors.VectorTradingError)
    async def _vt(_: Request, exc: Exception) -> JSONResponse:
        request_id = "q_" + uuid.uuid4().hex[:10]
        if isinstance(exc, ConnectorError):
            # kind is the stable code and details stay JSON-native (Spec 33 section 6). A connector
            # whose plugin is not installed is named with its plugin (Spec 37 section 14.2).
            exc = connector_error(exc)
            code_status = _connector_status(exc)
            headers: dict[str, str] = {}
            wait = _retry_after(exc.details)
            if wait is not None and code_status in (429, 503):
                headers["Retry-After"] = wait
            elif code_status == 429:
                headers["Retry-After"] = "1"
            return JSONResponse(
                _body(exc.code, str(exc), request_id, details=exc.details),
                status_code=code_status,
                headers=headers,
            )
        kind = type(exc).__name__
        status = _status(kind, exc)
        if status >= 500:
            log.exception("request %s failed", request_id, exc_info=exc)
            return JSONResponse(_body(kind, "internal error", request_id), status_code=status)
        problems = [str(p) for p in getattr(exc, "problems", []) or []]
        details = {str(k): str(v) for k, v in (getattr(exc, "details", {}) or {}).items()}
        return JSONResponse(
            _body(kind, str(exc), request_id, problems, details), status_code=status
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        problems = [f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()]
        request_id = "q_" + uuid.uuid4().hex[:10]
        return JSONResponse(
            _body("ConfigError", "the request is not valid", request_id, problems),
            status_code=422,
        )

    @app.exception_handler(Exception)
    async def _unexpected(_: Request, exc: Exception) -> JSONResponse:
        request_id = "q_" + uuid.uuid4().hex[:10]
        log.exception("request %s failed", request_id, exc_info=exc)
        return JSONResponse(_body("InternalError", "internal error", request_id), status_code=500)


__all__ = ["install"]
