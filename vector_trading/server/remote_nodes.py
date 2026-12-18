"""The worker's side of pairing with a main (Spec 28 section 3.2).

A main pairs as platform ``worker`` with a code ``vth nodes pair-code`` made. Before the code is
used, the main's node protocol is checked: out of range, the answer is 409 ``VERSION_MISMATCH``
naming the side to update, and the code stays unused. A paired main gets this worker's node id,
public key and a signature of the main's nonce, so it can check the id belongs to this key.
"""

from __future__ import annotations

import time
from pathlib import Path

from fastapi.responses import JSONResponse
from pydantic import BaseModel

from vector_trading.services.remote import nodes
from vector_trading.services.remote.audit import AuditLog
from vector_trading.version import __version__


class NodeInfo(BaseModel):
    node_id: str
    public_key: str
    signature: str
    protocol: int
    version: str


def version_refusal(platform: str, protocol: int | None, nonce: str | None) -> tuple[str, str]:
    """``(kind, message)`` when a main's pairing request cannot be served, else ``("", "")``."""
    if platform != "worker":
        return "", ""
    if protocol is None or not nonce:
        return "VERSION_MISMATCH", (
            "the main sent no node protocol: its vth is older than this worker's; update the main"
        )
    try:
        nodes.check_protocol(protocol, "main", "worker")
    except nodes.VersionRefused as exc:
        return "VERSION_MISMATCH", str(exc)
    return "", ""


def node_info(home: Path, nonce: str | None, scope: str) -> NodeInfo | None:
    """This worker's proof of identity for a main that just paired; None for other devices."""
    if scope != "worker" or not nonce:
        return None
    me = nodes.identity(home)
    return NodeInfo(
        node_id=me.node_id,
        public_key=me.public_key,
        signature=me.sign(nonce),
        protocol=nodes.PROTOCOL,
        version=__version__,
    )


def refusal_response(
    audit_log: AuditLog, kind: str, message: str, client: str, t0: float
) -> JSONResponse:
    """The 409 answer, with its audit line (Spec 30 section 3.10)."""
    from vector_trading.server.remote import error_response

    audit_log.write(
        device_id=None,
        route="pair",
        command=None,
        status=409,
        ok=False,
        code=kind,
        reason=None,
        duration_ms=int((time.monotonic() - t0) * 1000),
        client=client,
    )
    return error_response(
        kind=kind, message=message, status_code=409, details={"protocol": str(nodes.PROTOCOL)}
    )


__all__ = ["NodeInfo", "node_info", "refusal_response", "version_refusal"]
