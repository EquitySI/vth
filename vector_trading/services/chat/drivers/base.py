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
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vector_trading.errors import ConfigError

__all__ = [
    "Driver",
    "DriverResult",
    "ListResult",
    "ModelInfo",
    "PlannedDriver",
    "SendRequest",
    "spawn_options",
    "terminate_process_tree",
]


@dataclass(frozen=True)
class ModelInfo:
    """A model supported by an agent harness."""

    id: str
    name: str
    description: str = ""
    is_default: bool = False
    reasoning_levels: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "is_default": self.is_default,
            "reasoning_levels": list(self.reasoning_levels),
        }


@dataclass(frozen=True)
class ListResult:
    """Result of querying models or reasoning levels."""

    items: list[Any]
    source: str
    note: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "items": [item.to_dict() if hasattr(item, "to_dict") else item for item in self.items],
            "source": self.source,
            "note": self.note,
        }


@dataclass
class SendRequest:
    """A request to send a prompt to an agent harness."""

    prompt: str
    session_id: str
    model: str | None = None
    reasoning: str | None = None
    conversation_id: str | None = None
    extra_args: list[str] = field(default_factory=list)
    cancel_token: Any = None
    cwd: Path | None = None
    env: Mapping[str, str] | None = None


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


def prompt_word(prompt: str) -> str:
    """The prompt as a word of a harness command line.

    A prompt that starts with ``-`` gets one leading newline, so the harness reads it as text
    and never as one of its options. Every other prompt is returned unchanged.
    """
    if prompt.startswith("-"):
        return "\n" + prompt
    return prompt


def spawn_options(request: SendRequest) -> dict[str, Any]:
    """The ``cwd`` and ``env`` arguments a send passes to its child process, when set.

    An unset field is left out so the child inherits the parent's working directory and
    environment exactly as before these fields existed.
    """
    options: dict[str, Any] = {}
    if request.cwd is not None:
        options["cwd"] = str(request.cwd)
    if request.env is not None:
        options["env"] = {**os.environ, **request.env}
    return options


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

    # The file the harness reads from its working directory by its own rules; generated from
    # AGENT.md before each turn. Claude Code and Qwen Code name it after themselves.
    instruction_file: str = "AGENTS.md"

    @abstractmethod
    def detect(self, configured_path: str | None = None) -> tuple[str | None, str | None]:
        """Detect binary path and version. Returns (path, version)."""

    @abstractmethod
    def models(self, binary_path: str) -> list[ModelInfo]:
        """List models offered by the harness."""

    def list_models(
        self,
        binary_path: str,
        refresh: bool = False,
        cache_dir: Path | None = None,
    ) -> ListResult:
        """List models offered by the harness with provenance."""
        return ListResult(items=self.models(binary_path), source="static")

    def reasoning_levels(
        self,
        binary_path: str,
        model: str | None = None,
        refresh: bool = False,
        cache_dir: Path | None = None,
    ) -> ListResult:
        """List reasoning levels supported by the harness or model."""
        return ListResult(items=[], source="static")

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

    def list_models(
        self,
        binary_path: str,
        refresh: bool = False,
        cache_dir: Path | None = None,
    ) -> ListResult:
        return ListResult(items=[], source="static")

    def reasoning_levels(
        self,
        binary_path: str,
        model: str | None = None,
        refresh: bool = False,
        cache_dir: Path | None = None,
    ) -> ListResult:
        return ListResult(items=[], source="static")

    def send(self, binary_path: str, request: SendRequest) -> Iterator[dict[str, Any]]:
        msg = f"Harness driver '{self.name}' ({self.display_name}) is planned but not implemented."
        raise ConfigError(msg)

    def cancel(self) -> None:
        pass
