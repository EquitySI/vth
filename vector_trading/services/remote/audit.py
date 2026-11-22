"""Audit logging for remote mode commands."""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime
from pathlib import Path


class AuditLogger:
    """Thread-safe append-only JSON lines logger for remote mode requests."""

    def __init__(self, log_path: Path) -> None:
        self.path = log_path.resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def log(
        self,
        device_id: str,
        command_path: str,
        ok: bool,
        duration_ms: int,
        client_address: str,
    ) -> None:
        """Write one audit entry. NEVER logs message text or chat send argument values."""
        entry = {
            "time": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "device_id": device_id,
            "command_path": command_path,
            "ok": ok,
            "duration_ms": duration_ms,
            "client_address": client_address,
        }
        line = json.dumps(entry, ensure_ascii=False) + "\n"
        with self._lock, open(self.path, "a", encoding="utf-8") as f:
            f.write(line)


__all__ = ["AuditLogger"]
