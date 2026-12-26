"""The bots audit log writer and reader (Spec 31 section 12.3, Spec 32 section 13.4)."""

from __future__ import annotations

import contextlib
import json
import os
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

MAX_AUDIT_LOG_BYTES: Final = 5 * 1024 * 1024
AUDIT_KINDS: Final = frozenset({"mutation", "command", "refused", "run"})
_WRITE_LOCK: Final = threading.Lock()


def format_audit_timestamp(value: datetime) -> str:
    """Format an aware datetime as UTC with milliseconds (Spec 31 section 12.3)."""
    moment = value.astimezone(UTC)
    milliseconds = moment.microsecond // 1000
    return f"{moment.strftime('%Y-%m-%dT%H:%M:%S')}.{milliseconds:03d}Z"


class BotAudit:
    """Append-only ``<bots root>/audit.log`` with rotation to ``audit.log.1`` at 5 MiB.

    The writer selects the fields of Spec 31 section 12.3 explicitly, so a caller cannot
    accidentally persist descriptions, instruction text, memory text or environment values.
    """

    def __init__(self, root: Path, clock: Callable[[], datetime]) -> None:
        self.root = root
        self.log_path = root / "audit.log"
        self.rotated_path = root / "audit.log.1"
        self._clock = clock

    def _ensure_root(self) -> None:
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if os.name == "posix":
            with contextlib.suppress(OSError):
                self.root.chmod(0o700)

    def _rotate_if_needed(self) -> None:
        try:
            size = self.log_path.stat().st_size
        except OSError:
            return
        if size < MAX_AUDIT_LOG_BYTES:
            return
        with contextlib.suppress(OSError):
            self.rotated_path.unlink()
        with contextlib.suppress(OSError):
            self.log_path.rename(self.rotated_path)

    def write(self, **fields: Any) -> None:
        """Append one audit line with exactly the fields of Spec 31 section 12.3."""
        kind = str(fields.get("kind", "mutation"))
        if kind not in AUDIT_KINDS:
            raise ValueError(f"invalid audit kind '{kind}'")
        entry = {
            "ts": str(fields["ts"]) if "ts" in fields else format_audit_timestamp(self._clock()),
            "kind": kind,
            "actor": str(fields.get("actor", "user")),
            "origin": str(fields.get("origin", "local")),
            "command": fields.get("command"),
            "target": fields.get("target"),
            "ok": bool(fields.get("ok", True)),
            "code": fields.get("code"),
            "exit": fields.get("exit"),
            "duration_ms": int(fields.get("duration_ms", 0)),
        }
        # Only a line of a chat turn has it: the id of the chat the command came from.
        if fields.get("session"):
            entry["session"] = str(fields["session"])
        line = json.dumps(entry, separators=(",", ":"), ensure_ascii=False) + "\n"
        with _WRITE_LOCK:
            self._ensure_root()
            self._rotate_if_needed()
            with open(self.log_path, "a", encoding="utf-8") as handle:
                handle.write(line)
            if os.name == "posix":
                with contextlib.suppress(OSError):
                    self.log_path.chmod(0o600)

    def read(
        self,
        limit: int = 100,
        actor: str | None = None,
        target: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return matching audit entries newest first, from ``audit.log`` then ``audit.log.1``."""
        if limit <= 0:
            return []
        items: list[dict[str, Any]] = []
        for path in (self.log_path, self.rotated_path):
            if not path.is_file():
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for raw in reversed(text.splitlines()):
                line = raw.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(entry, dict):
                    continue
                if actor is not None and entry.get("actor") != actor:
                    continue
                if target is not None and entry.get("target") != target:
                    continue
                items.append(entry)
                if len(items) >= limit:
                    return items
        return items


__all__ = ["AUDIT_KINDS", "MAX_AUDIT_LOG_BYTES", "BotAudit", "format_audit_timestamp"]
