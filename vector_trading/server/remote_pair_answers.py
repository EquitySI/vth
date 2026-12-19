"""The answers of ``POST /api/v1/remote/pair`` beyond a paired device (UX11-02).

A code that does not redeem gets the answer of why: ``PAIR_CODE_WRONG`` with ``tries_left`` (the
wrong codes this address may still type before the rate limit locks it), ``PAIR_CODE_USED`` or
``PAIR_CODE_EXPIRED``. Every one counts as a failure of the rate limiter, as before; a locked
address gets 429 ``PAIR_RATE_LIMITED`` with ``retry_after`` before its code is read. A phone
(platform ``ios`` or ``android``) keeps the one answer ``PAIR_CODE_INVALID`` of Spec 30 section
3.3, with the same facts in ``details``: the phone app reads that kind.

A main that adds a worker may first send ``check: true`` (``vth nodes add --check``): the worker
answers who it is (node id, host name, version, OS, a signature of the main's nonce and the
seconds left on the code) and uses nothing: the code stays unused and no device is made.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

from fastapi.responses import JSONResponse

from vector_trading.services.remote import nodes, store_v3
from vector_trading.version import __version__

if TYPE_CHECKING:
    from vector_trading.server.remote import RemoteState

PHONES = ("ios", "android")

KINDS = {
    "wrong": "PAIR_CODE_WRONG",
    "used": "PAIR_CODE_USED",
    "expired": "PAIR_CODE_EXPIRED",
}

MESSAGES = {
    "PAIR_CODE_WRONG": "the pairing code is wrong; read it again where it is shown",
    "PAIR_CODE_USED": "the pairing code was used already; make a new one",
    "PAIR_CODE_EXPIRED": "the pairing code expired; make a new one",
}


def accepted_versions(version: str = __version__) -> dict[str, str]:
    """The vth versions this home works with: the same major and minor release."""
    parts = [*version.split("."), "0", "0"][:2]
    head = ".".join(parts)
    return {"min": f"{head}.0", "max": f"{head}.x"}


def _audit(
    state: RemoteState,
    status: int,
    code: str | None,
    client: str,
    t0: float,
    reason: str | None = None,
) -> None:
    state.audit_log.write(
        device_id=None,
        route="pair",
        command=None,
        status=status,
        ok=status < 400,
        code=code,
        reason=reason,
        duration_ms=int((time.monotonic() - t0) * 1000),
        client=client,
    )


def _error(kind: str, message: str, status: int, details: dict[str, Any]) -> JSONResponse:
    from vector_trading.server.remote import make_error_body

    body = make_error_body(kind, message)
    body["error"]["details"] = details
    return JSONResponse(content=body, status_code=status)


def answer_of(state: RemoteState, code: str | None, platform: str, client: str) -> dict[str, Any]:
    """Count a failed code and say why it failed: ``kind``, ``message`` and ``tries_left``."""
    state.rate_limiter.failure(client)
    kind = KINDS[store_v3.code_answer(state.store, code, platform)]
    return {
        "kind": kind,
        "message": MESSAGES[kind],
        "tries_left": state.rate_limiter.tries_left(client),
    }


def refused(
    state: RemoteState, code: str | None, platform: str, client: str, t0: float
) -> JSONResponse:
    """401 for a code that did not redeem, with its audit line."""
    found = answer_of(state, code, platform, client)
    details = {"answer": found["kind"], "tries_left": found["tries_left"]}
    if platform in PHONES:
        from vector_trading.server.remote import PAIR_INVALID_MSG

        _audit(state, 401, "PAIR_CODE_INVALID", client, t0)
        return _error("PAIR_CODE_INVALID", PAIR_INVALID_MSG, 401, details)
    _audit(state, 401, found["kind"], client, t0)
    return _error(found["kind"], found["message"], 401, {"tries_left": found["tries_left"]})


def probe(
    state: RemoteState, code: str, platform: str, nonce: str | None, client: str, t0: float
) -> JSONResponse:
    """A worker's answer to ``check``: who it is and the seconds left on the code; nothing used."""
    if platform != "worker" or not nonce:
        _audit(state, 422, "VALIDATION_ERROR", client, t0)
        return _error(
            "VALIDATION_ERROR", "only a main adding a worker checks a code, with a nonce", 422, {}
        )
    left = store_v3.code_seconds_left(state.store, code, platform)
    if left is None:
        return refused(state, code, platform, client, t0)
    home = state.store.path.parent.parent  # the store is <home>/remote/remote.sqlite3
    me = nodes.identity(home)
    _audit(state, 200, None, client, t0, reason="check")
    answer = {
        "probe": {
            "node_id": me.node_id,
            "public_key": me.public_key,
            "signature": me.sign(nonce),
            "protocol": nodes.PROTOCOL,
            "version": __version__,
            "hostname": state.config.name,
            "os": nodes.os_name(),
            "code_seconds_left": left,
        }
    }
    return JSONResponse(content=answer, status_code=200)


__all__ = [
    "KINDS",
    "MESSAGES",
    "PHONES",
    "accepted_versions",
    "answer_of",
    "probe",
    "refused",
]
