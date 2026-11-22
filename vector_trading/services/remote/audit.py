"""JSON lines audit log for remote mode requests (Spec 30 §3.10, §3.11, §3.12)."""

from __future__ import annotations

import contextlib
import json
import os
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

MAX_AUDIT_LOG_BYTES = 5 * 1024 * 1024  # 5 MiB


class AuditLog:
    """Append-only audit log rotating at 5 MiB under a process-wide lock."""

    def __init__(
        self,
        path: Path,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.path = path.resolve()
        parent = self.path.parent
        parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if os.name == "posix":
            with contextlib.suppress(OSError):
                parent.chmod(0o700)
        self._clock = clock or (lambda: datetime.now(UTC))
        self._lock = threading.Lock()

    def _rotate_if_needed(self) -> None:
        if self.path.is_file() and self.path.stat().st_size >= MAX_AUDIT_LOG_BYTES:
            rotated = self.path.with_name(f"{self.path.name}.1")
            if rotated.exists():
                with contextlib.suppress(OSError):
                    rotated.unlink()
            with contextlib.suppress(OSError):
                self.path.rename(rotated)

    def write(self, **fields: Any) -> None:
        """Write one audit entry as a single JSON line.

        Redaction rules (Spec 30 §3.11): Never log tokens, pairing codes,
        message text, argv values after command path, or standard input.
        """
        now = self._clock().astimezone(UTC)
        ts = now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{int(now.microsecond / 1000):03d}Z"

        entry = {
            "ts": fields.get("ts", ts),
            "device_id": fields.get("device_id"),
            "route": fields.get("route", "other"),
            "command": fields.get("command"),
            "status": int(fields.get("status", 200)),
            "ok": bool(fields.get("ok", True)),
            "code": fields.get("code"),
            "reason": fields.get("reason"),
            "duration_ms": int(fields.get("duration_ms", 0)),
            "client": str(fields.get("client", "127.0.0.1")),
        }

        line = json.dumps(entry, separators=(",", ":"), ensure_ascii=False) + "\n"
        with self._lock:
            self._rotate_if_needed()
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(line)
            if os.name == "posix":
                with contextlib.suppress(OSError):
                    self.path.chmod(0o600)


__all__ = ["AuditLog"]
