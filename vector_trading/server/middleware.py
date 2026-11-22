"""Authentication middleware for remote mode (Spec 30 / Epic #46 M-4)."""

from __future__ import annotations

import json
import uuid
from typing import Any

from starlette.types import ASGIApp, Receive, Scope, Send

from vector_trading.services.remote.store import RemoteStore


def _unauthorized_body(request_id: str) -> bytes:
    body: dict[str, Any] = {
        "error": {
            "kind": "UNAUTHORIZED",
            "code": "UNAUTHORIZED",
            "message": "unauthorized: valid device token required.",
            "details": {},
            "problems": [],
            "request_id": request_id,
        }
    }
    return json.dumps(body).encode("utf-8")


class RemoteAuthMiddleware:
    """Enforces M-4 in remote mode: valid Bearer token on every route except

    GET /healthz and POST /api/v1/remote/pair.
    """

    def __init__(self, app: ASGIApp, remote_store: RemoteStore) -> None:
        self.app = app
        self.remote_store = remote_store

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        method = scope.get("method", "GET")

        # Public endpoints: GET /healthz and POST /api/v1/remote/pair
        if (path == "/healthz" and method == "GET") or (
            path == "/api/v1/remote/pair" and method == "POST"
        ):
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers", []))
        auth_header = headers.get(b"authorization", b"").decode("utf-8").strip()

        token = ""
        if auth_header.startswith("Bearer "):
            token = auth_header[7:].strip()

        if not token:
            await self._reject_unauthorized(send)
            return

        device = self.remote_store.get_device_by_token(token)
        if device is None or device.revoked:
            await self._reject_unauthorized(send)
            return

        # Touch last_seen and last_ip
        client = scope.get("client")
        forwarded = headers.get(b"x-forwarded-for")
        client_ip = (
            forwarded.decode("utf-8").split(",")[0].strip()
            if forwarded
            else (client[0] if client else "127.0.0.1")
        )
        self.remote_store.touch_device(device.id, client_ip)

        # Attach device to request.state
        scope.setdefault("state", {})["device"] = device

        await self.app(scope, receive, send)

    async def _reject_unauthorized(self, send: Send) -> None:
        request_id = "q_" + uuid.uuid4().hex[:10]
        payload = _unauthorized_body(request_id)
        await send(
            {
                "type": "http.response.start",
                "status": 401,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(payload)).encode("ascii")),
                ],
            }
        )
        await send({"type": "http.response.body", "body": payload})


__all__ = ["RemoteAuthMiddleware"]
