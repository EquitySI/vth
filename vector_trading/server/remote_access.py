"""Laptop operator access to ``vth serve --remote``: the web UI behind the paired token.

A phone or a main sends its token as ``Authorization: Bearer <token>``. A browser cannot put that
header on a page load or on the files of the UI, so a laptop holds its token in one cookie,
``vth_operator``, set by ``POST /pair/laptop`` when the code is right:

- ``HttpOnly``: the page's scripts never read it, so a script on the page cannot send it away;
- ``SameSite=Strict`` and host-only: another site's page never makes the browser send it;
- ``Secure`` on a TLS server.

The cookie counts only for a device of scope ``operator``, and a call of ``/api/`` that carries it
must also carry the header ``X-Requested-By`` (any value), which a form or a link of another site
cannot add. A missing, wrong, revoked or idle token is refused with 401: a browser loading a page
of the web UI gets the sign-in page, any other request the error body; nothing falls back to open
access.
"""

from __future__ import annotations

import re
import time
import unicodedata
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import parse_qs

from starlette.types import Receive, Scope, Send

from vector_trading.server import remote_pair_answers
from vector_trading.server.laptop_page import LAPTOP_PAGE_HEADERS, render_laptop_page
from vector_trading.services.remote import pairing, store_v3

if TYPE_CHECKING:
    from vector_trading.server.remote import RemoteState

__all__ = [
    "COOKIE_NAME",
    "MARK_MSG",
    "OPERATOR_SCOPE",
    "Credential",
    "credential",
    "is_api",
    "is_web_route",
    "laptop_pair",
    "marked",
    "revoked",
    "revoked_message",
    "send_sign_in",
    "wants_page",
]

TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")
COOKIE_NAME = "vth_operator"
#: The cookie lives as long as an idle device does (Spec 30 section 3.9: 90 days).
COOKIE_MAX_AGE = 90 * 24 * 60 * 60
OPERATOR_SCOPE = "operator"
#: A pairing form is two short fields; anything larger is refused unread.
MAX_FORM_BYTES = 4096

MARK_MSG = "a call of /api/ from the web UI needs the header X-Requested-By (any value)"
MAKE_CODE = "vth remote pair --scope operator"
NAME_INVALID_MSG = "the name of this laptop must be 1 to 64 characters, with no control character"
FORM_INVALID_MSG = "the pairing form could not be read; reload this page and try again"


@dataclass(frozen=True)
class Credential:
    """A token and where it came from."""

    token: str
    source: Literal["bearer", "cookie"]


def is_api(path: str) -> bool:
    return path == "/api" or path.startswith("/api/")


def is_web_route(method: str, path: str) -> bool:
    """A read of the web UI: its page, a client-side route or one of its files."""
    return method in ("GET", "HEAD") and not is_api(path) and path != "/healthz"


def _header_values(headers: list[tuple[bytes, bytes]], name: bytes) -> list[str]:
    return [value.decode("latin-1") for key, value in headers if key.lower() == name]


def wants_page(headers: list[tuple[bytes, bytes]]) -> bool:
    """A browser loading a page: it accepts HTML. Other clients keep the JSON error body."""
    return any("text/html" in value.lower() for value in _header_values(headers, b"accept"))


def marked(headers: list[tuple[bytes, bytes]]) -> bool:
    return any(value.strip(" \t") for value in _header_values(headers, b"x-requested-by"))


def _cookie_token(headers: list[tuple[bytes, bytes]]) -> str | None:
    """The one well-formed ``vth_operator`` value; two of them (a planted second cookie) is none."""
    found: list[str] = []
    for header in _header_values(headers, b"cookie"):
        for part in header.split(";"):
            name, sep, value = part.strip().partition("=")
            if sep and name == COOKIE_NAME:
                found.append(value)
    if len(found) == 1 and TOKEN_RE.fullmatch(found[0]):
        return found[0]
    return None


def credential(headers: list[tuple[bytes, bytes]]) -> Credential | None:
    """The request's token. An ``Authorization`` header decides alone: it is exactly
    ``Bearer <token>`` (scheme in any case, one space), else the request has no token. Without
    that header the ``vth_operator`` cookie is read."""
    auths = _header_values(headers, b"authorization")
    if auths:
        scheme, sep, rest = auths[-1].partition(" ")
        if sep == " " and scheme.lower() == "bearer" and TOKEN_RE.fullmatch(rest):
            return Credential(rest, "bearer")
        return None
    token = _cookie_token(headers)
    return Credential(token, "cookie") if token is not None else None


def session_cookie(token: str, secure: bool) -> bytes:
    attributes = f"Path=/; Max-Age={COOKIE_MAX_AGE}; HttpOnly; SameSite=Strict"
    if secure:
        attributes += "; Secure"
    return f"{COOKIE_NAME}={token}; {attributes}".encode("ascii")


async def _send_page(
    send: Send, status: int, payload: bytes, extra: list[tuple[bytes, bytes]] | None = None
) -> None:
    headers = [(key.encode("ascii"), value.encode("ascii")) for key, value in LAPTOP_PAGE_HEADERS]
    headers.append((b"content-length", str(len(payload)).encode("ascii")))
    headers.extend(extra or [])
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": payload})


async def send_sign_in(send: Send, name: str, note: str | None = None) -> None:
    """401 with the sign-in page: a browser without a valid token sees the form, not the UI;
    ``note`` says why (a revoked laptop)."""
    page = render_laptop_page(name, note) if note else render_laptop_page(name)
    await _send_page(send, 401, page, [(b"www-authenticate", b"Bearer")])


def laptop_message(found: dict[str, Any]) -> str:
    """The sign-in page's line for a code that did not redeem (UX11-02)."""
    if found["kind"] == "PAIR_CODE_USED":
        return "the pairing code was used already; make a new one on the main with: " + MAKE_CODE
    if found["kind"] == "PAIR_CODE_EXPIRED":
        return "the pairing code expired; make a new one on the main with: " + MAKE_CODE
    left = int(found["tries_left"])
    tries = "1 try" if left == 1 else f"{left} tries"
    return (
        f"the pairing code is wrong; {tries} left before the main stops taking codes for a "
        "minute. Read it again on the main, or make a new one with: " + MAKE_CODE
    )


def revoked(state: RemoteState, cred: Credential | None) -> dict[str, Any] | None:
    """The revoked device whose token ``cred`` carries (its ``refused_at`` set now), else None."""
    if cred is None:
        return None
    return store_v3.refuse_revoked(state.store, cred.token)


def revoked_message(revoked: dict[str, Any]) -> str:
    """What a revoked device is told."""
    day = str(revoked.get("revoked_at") or "")[:10] or "an earlier day"
    return f"this device was revoked on {day}; pair it again with a new code"


async def _read_form(receive: Receive) -> bytes | None:
    """The body, or ``None`` past :data:`MAX_FORM_BYTES`."""
    body = b""
    while True:
        message = await receive()
        if message["type"] != "http.request":
            return None
        chunk = message.get("body", b"")
        body += chunk if isinstance(chunk, bytes) else b""
        if len(body) > MAX_FORM_BYTES:
            return None
        if not message.get("more_body", False):
            return body


def _parse_form(body: bytes) -> dict[str, list[str]] | None:
    """The fields of an urlencoded form; ``None`` past a few fields (``parse_qs`` raises then)."""
    try:
        return parse_qs(body.decode("utf-8", "replace"), max_num_fields=8)
    except ValueError:
        return None


def _field(fields: dict[str, list[str]], name: str) -> str | None:
    values = fields.get(name, [])
    return values[0] if len(values) == 1 else None


def _device_name(raw: str | None) -> str | None:
    name = (raw or "").strip()
    if not 1 <= len(name) <= 64 or any(unicodedata.category(c) == "Cc" for c in name):
        return None
    return name


async def laptop_pair(
    state: RemoteState,
    scope: Scope,
    receive: Receive,
    send: Send,
    client: str,
    t0: float,
) -> None:
    """``POST /pair/laptop``: redeem an ``operator`` code typed on the sign-in page.

    The rate limit, the one-use code and the audit line are those of ``POST /api/v1/remote/pair``.
    On success the answer is 303 to ``/`` with the cookie; the token is in no body and no URL."""
    name = state.config.name

    def audit(status: int, code: str | None, device_id: str | None = None) -> None:
        state.audit_log.write(
            device_id=device_id,
            route="pair",
            command=None,
            status=status,
            ok=status < 400,
            code=code,
            reason=None,
            duration_ms=int((time.monotonic() - t0) * 1000),
            client=client,
        )

    headers: list[tuple[bytes, bytes]] = list(scope.get("headers", []))
    kinds = _header_values(headers, b"content-type")
    form = len(kinds) == 1 and kinds[0].split(";")[0].strip().lower() == (
        "application/x-www-form-urlencoded"
    )
    body = await _read_form(receive) if form else None
    fields = _parse_form(body) if body is not None else None
    if fields is None:
        audit(400, "VALIDATION_ERROR")
        await _send_page(send, 400, render_laptop_page(name, FORM_INVALID_MSG))
        return

    retry_after = state.rate_limiter.retry_after(client)
    if retry_after > 0:
        audit(429, "PAIR_RATE_LIMITED")
        message = f"too many wrong pairing codes; try again in {retry_after} s"
        retry = [(b"retry-after", str(retry_after).encode("ascii"))]
        await _send_page(send, 429, render_laptop_page(name, message), retry)
        return

    device_name = _device_name(_field(fields, "device_name"))
    if device_name is None:
        audit(400, "VALIDATION_ERROR")
        await _send_page(send, 400, render_laptop_page(name, NAME_INVALID_MSG))
        return

    code = _field(fields, "code")
    norm = pairing.normalize_code(code) if code else None
    redeemed = None
    if norm is not None:
        redeemed = state.store.redeem(
            code=norm, device_name=device_name, platform="laptop", client=client
        )
    if redeemed is None:
        found = remote_pair_answers.answer_of(state, code, "laptop", client)
        audit(401, found["kind"])
        await _send_page(send, 401, render_laptop_page(name, laptop_message(found)))
        return

    state.rate_limiter.success(client)
    device, token = redeemed
    audit(303, None, device.id)
    secure = scope.get("scheme") == "https"
    headers_out = [
        (b"location", b"/"),
        (b"set-cookie", session_cookie(token, secure)),
        (b"cache-control", b"no-store"),
        (b"content-length", b"0"),
    ]
    await send({"type": "http.response.start", "status": 303, "headers": headers_out})
    await send({"type": "http.response.body", "body": b""})
