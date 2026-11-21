"""Driver base classes and interfaces for coding agent CLI harnesses.

A harness is an agent CLI (e.g. Antigravity, Claude Code, Codex). Each driver encapsulates
CLI argument construction, stream parsing, version detection, and process cancellation.
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import time
from abc import ABC, abstractmethod
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from vector_trading.errors import ConfigError

__all__ = [
    "Driver",
    "DriverResult",
    "ModelInfo",
    "PlannedDriver",
    "SendRequest",
    "terminate_process_tree",
]


@dataclass(frozen=True)
class ModelInfo:
    """A model supported by an agent harness."""

    id: str
    name: str
    description: str = ""
    is_default: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "is_default": self.is_default,
        }


@dataclass
class SendRequest:
    """A request to send a prompt to an agent harness."""

    prompt: str
    session_id: str
    model: str | None = None
    conversation_id: str | None = None
    extra_args: list[str] = field(default_factory=list)
    cancel_token: Any = None


@dataclass
class DriverResult:
    """The final result of an agent harness send."""

    conversation_id: str | None
    response: str
    status: str = "SUCCESS"
    duration_seconds: float = 0.0
    usage: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "conversation_id": self.conversation_id,
            "response": self.response,
            "status": self.status,
            "duration_seconds": self.duration_seconds,
            "usage": self.usage,
        }


def terminate_process_tree(proc: subprocess.Popen[Any]) -> None:
    """Terminate a process and its child processes cleanly across platforms."""
    if proc.poll() is not None:
        return
    pid = proc.pid
    if sys.platform == "win32":
        try:
            subprocess.run(  # noqa: S603
                ["taskkill", "/F", "/T", "/PID", str(pid)],  # noqa: S607
                capture_output=True,
                timeout=2.0,
                check=False,
            )
        except Exception:
            with contextlib.suppress(Exception):
                proc.kill()
    else:
        try:
            pgid = os.getpgid(pid)
            os.killpg(pgid, signal.SIGTERM)
        except Exception:
            with contextlib.suppress(Exception):
                proc.terminate()

        deadline = time.time() + 1.0
        while time.time() < deadline:
            if proc.poll() is not None:
                return
            time.sleep(0.05)

        try:
            pgid = os.getpgid(pid)
            os.killpg(pgid, signal.SIGKILL)
        except Exception:
            with contextlib.suppress(Exception):
                proc.kill()


class Driver(ABC):
    """Abstract interface for an agent CLI harness driver."""

    name: str
    display_name: str
    binary_names: list[str]
    default_model: str

    @abstractmethod
    def detect(self, configured_path: str | None = None) -> tuple[str | None, str | None]:
        """Detect binary path and version. Returns (path, version)."""

    @abstractmethod
    def models(self, binary_path: str) -> list[ModelInfo]:
        """List models offered by the harness."""

    @abstractmethod
    def send(self, binary_path: str, request: SendRequest) -> Iterator[dict[str, Any]]:
        """Stream reply events for a prompt."""

    @abstractmethod
    def cancel(self) -> None:
        """Cancel an in-flight send command."""


class PlannedDriver(Driver):
    """Placeholder driver for harnesses that are planned for future milestones."""

    def __init__(self, name: str, display_name: str, binary_names: list[str] | None = None) -> None:
        self.name = name
        self.display_name = display_name
        self.binary_names = binary_names or [name]
        self.default_model = ""

    def detect(self, configured_path: str | None = None) -> tuple[str | None, str | None]:
        return (None, None)

    def models(self, binary_path: str) -> list[ModelInfo]:
        return []

    def send(self, binary_path: str, request: SendRequest) -> Iterator[dict[str, Any]]:
        msg = f"Harness driver '{self.name}' ({self.display_name}) is planned but not implemented."
        raise ConfigError(msg)

    def cancel(self) -> None:
        pass
