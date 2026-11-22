"""One error shape for every failure (Spec 26 section 7)."""

from __future__ import annotations

import logging
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from vector_trading import errors as vt_errors
from vector_trading.services.remote.errors import RemoteError

log = logging.getLogger("vector_trading.server")

_STATUS = {
    "AlphaNotFoundError": 404,
    "CancelledError": 409,
    "StoreError": 500,
    "InternalError": 500,
}


def _body(
    kind: str,
    message: str,
    request_id: str,
    problems: list[str] | None = None,
    details: dict[str, str] | None = None,
    code: str | None = None,
) -> dict[str, object]:
    return {
        "error": {
            "kind": kind,
            "code": code or kind,
            "message": message,
            "details": details or {},
            "problems": problems or [],
            "request_id": request_id,
        }
    }


def install(app: FastAPI) -> None:
    """Register the exception handlers."""

    @app.exception_handler(RemoteError)
    async def _remote(_: Request, exc: RemoteError) -> JSONResponse:
        request_id = "q_" + uuid.uuid4().hex[:10]
        details = {str(k): str(v) for k, v in exc.details.items()}
        return JSONResponse(
            _body(exc.kind, exc.message, request_id, details=details, code=exc.kind),
            status_code=exc.status_code,
        )

    @app.exception_handler(vt_errors.VectorTradingError)
    async def _vt(_: Request, exc: Exception) -> JSONResponse:
        kind = type(exc).__name__
        request_id = "q_" + uuid.uuid4().hex[:10]
        status = _STATUS.get(kind, 422)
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
