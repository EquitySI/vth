"""Lifecycle and health check for <home>/remote/server.json (Spec 30 §5.5)."""

from __future__ import annotations

import contextlib
import json
import os
import ssl
from pathlib import Path
from typing import Any

from vector_trading.services.remote import remote_dir


def write_server_json(home: Path, data: dict[str, Any]) -> Path:
    """Atomically write server.json with mode 0600 (Spec 30 §5.5)."""
    r_dir = remote_dir(home)
    target = r_dir / "server.json"
    tmp_path = r_dir / f"server.{os.getpid()}.tmp"
    tmp_path.write_text(json.dumps(data), encoding="utf-8")
    if os.name == "posix":
        with contextlib.suppress(OSError):
            tmp_path.chmod(0o600)
    tmp_path.replace(target)
    return target


def read_server_json(home: Path) -> dict[str, Any] | None:
    """Read server.json if it exists and is valid JSON, else None."""
    target = remote_dir(home) / "server.json"
    if not target.is_file():
        return None
    try:
        content = target.read_text(encoding="utf-8")
        parsed = json.loads(content)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        return None
    return None


def remove_server_json(home: Path) -> None:
    """Remove server.json if present."""
    target = remote_dir(home) / "server.json"
    with contextlib.suppress(OSError):
        target.unlink()


def is_server_live(
    info: dict[str, Any] | None, timeout: float = 1.0, home: Path | None = None
) -> bool:
    """Check whether a remote server is live (Spec 30 §5.5).

    GET <scheme>://<host>:<port>/healthz answers 200 within 1.0 s with "remote": true.
    For an HTTPS server the self-signed certificate under ``<home>/remote/tls`` is
    the trust anchor, so the liveness probe verifies the same pin the phone uses.
    """
    if not info:
        return False
    scheme = info.get("scheme", "http")
    host = info.get("host")
    port = info.get("port")
    if not host or not port:
        return False
    host_str = f"[{host}]" if ":" in str(host) else str(host)
    url = f"{scheme}://{host_str}:{port}/healthz"
    verify: bool | ssl.SSLContext = True
    if scheme == "https":
        if home is None:
            return False
        cert_path = home.resolve() / "remote" / "tls" / "cert.pem"
        if not cert_path.is_file():
            return False
        verify = ssl.create_default_context(cafile=str(cert_path))
    try:
        import httpx

        resp = httpx.get(url, timeout=timeout, verify=verify)
        if resp.status_code == 200:
            payload = resp.json()
            return bool(payload.get("remote") is True)
    except Exception:
        return False
    return False


__all__ = [
    "is_server_live",
    "read_server_json",
    "remove_server_json",
    "write_server_json",
]
