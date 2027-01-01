"""The interface of a harness driver, and what a turn is asked with.

A harness is an agent CLI. Each one is a plugin, and ``harness_driver.PluginDriver`` is the one
driver there is: it runs the program that the plugin names.
"""

from __future__ import annotations

import contextlib
import os
import re
import signal
import subprocess
import sys
import threading
import time
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.services.chat.modelcache import make_cache_key

__all__ = [
    "Driver",
    "ListResult",
    "ModelInfo",
    "ModelNotOffered",
    "ProviderEndpoint",
    "SendRequest",
    "choose_default_model",
    "conversation_id",
    "opened_conversation",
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
    #: The tokens the model reads at most; None when the harness does not say.
    context_window: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "is_default": self.is_default,
            "reasoning_levels": list(self.reasoning_levels),
            "context_window": self.context_window,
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


# The Rust error class is ``Any`` to mypy, so subclassing it needs the ignore.
class ModelNotOffered(ConfigError):  # type: ignore[misc]
    """The model a turn names is not one the harness offers (``MODEL_NOT_OFFERED``)."""


@dataclass(frozen=True)
class ProviderEndpoint:
    """An OpenAI-compatible endpoint a harness reaches for the models of one provider name.

    ``key`` is the value read from the secret store for this turn only: it goes into the
    harness process's environment and never into ``repr``, an argument, a file or an event.
    """

    name: str
    base_url: str
    key: str | None = field(default=None, repr=False)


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
    env: Mapping[str, str] | None = field(default=None, repr=False)
    #: Files the person attached to this message (absolute paths, already checked); only a
    #: driver whose ``accepts_files`` is true gets any.
    files: list[Path] = field(default_factory=list)
    #: The endpoint of the harness's custom provider; only a driver whose ``accepts_provider``
    #: is true gets one.
    provider: ProviderEndpoint | None = None
    #: Told the harness's conversation id as soon as a record names it, so a turn that is
    #: stopped or fails keeps its conversation (``opened_conversation``).
    on_conversation: Callable[[str], None] | None = field(default=None, repr=False)
    #: The token total of the conversation after its last stored turn, for a harness that counts
    #: the conversation and not the turn.
    thread_usage: Mapping[str, Any] | None = None


#: The id becomes a word of the next command line, so it never starts with ``-``.
_CONVERSATION_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")


def conversation_id(value: Any) -> str | None:
    """``value`` when it is the id of a conversation, else None."""
    return value if isinstance(value, str) and _CONVERSATION_ID.fullmatch(value) else None


def opened_conversation(request: SendRequest, value: Any) -> str | None:
    """The conversation id a record of the harness names, told to ``request.on_conversation``.

    None, and nothing is told, for a value that is not an id.
    """
    named = conversation_id(value)
    if named is not None and request.on_conversation is not None:
        request.on_conversation(named)
    return named


def _own_group(proc: subprocess.Popen[Any]) -> int | None:
    """The process group ``proc`` leads (``start_new_session``), also right after it exited.

    None once its exit was read: the number may belong to somebody else by then.
    """
    if sys.platform == "win32" or proc.returncode is not None:
        return None
    try:
        group = os.getpgid(proc.pid)
    except OSError:
        return None
    return group if group == proc.pid else None


def _group_runs(group: int) -> bool:
    if sys.platform == "win32":
        return False
    try:
        os.killpg(group, 0)
    except OSError:
        return False
    return True


def terminate_process_tree(proc: subprocess.Popen[Any]) -> None:
    """Terminate a process and its child processes cleanly across platforms.

    A child the program started outlives it when it ignores the first signal, and it may also be
    left behind by a program that exited on its own, so the wait is for the whole group.
    """
    group = _own_group(proc)
    if proc.poll() is not None and (group is None or not _group_runs(group)):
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
            os.killpg(group or os.getpgid(pid), signal.SIGTERM)
        except Exception:
            with contextlib.suppress(Exception):
                proc.terminate()

        deadline = time.time() + 1.0
        while time.time() < deadline:
            if proc.poll() is not None and (group is None or not _group_runs(group)):
                return
            time.sleep(0.05)

        try:
            os.killpg(group or os.getpgid(pid), signal.SIGKILL)
        except Exception:
            with contextlib.suppress(Exception):
                proc.kill()


def choose_default_model(
    listed: list[str], fallback: str, prefer: Callable[[str], bool] | None = None
) -> str:
    """The default model of a harness out of the models its own CLI lists.

    The constant ``fallback`` when the CLI still lists it, else the first listed model that
    ``prefer`` accepts, else the first listed model. An empty list gives ``fallback``.
    """
    if fallback in listed:
        return fallback
    if prefer is not None:
        for model in listed:
            if prefer(model):
                return model
    return listed[0] if listed else fallback


#: How long a failed ``models`` call is remembered before the CLI is asked again.
_LIST_RETRY_SECONDS = 60.0
_LIVE_LOCK = threading.Lock()
#: The live model ids per process: (driver name, binary path, mtime) -> (ids or None, asked at).
_LIVE_IDS: dict[tuple[str, str, int], tuple[list[str] | None, float]] = {}


class Driver(ABC):
    """Abstract interface for an agent CLI harness driver."""

    name: str
    display_name: str
    binary_names: list[str]
    default_model: str

    # The file the harness reads from its working directory by its own rules; generated from
    # AGENT.md before each turn. Some programs name it after themselves.
    instruction_file: str = "AGENTS.md"

    #: True when the default model is read from the CLI's own model list at run time.
    live_default: bool = False

    #: True when the models are known without starting the program.
    static_models: bool = False

    #: True when the driver hands ``SendRequest.files`` to its harness.
    accepts_files: bool = False

    #: True when the driver can point its harness at a custom provider (``SendRequest.provider``).
    accepts_provider: bool = False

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

    def live_model_ids(
        self,
        binary_path: str,
        stop: Callable[[], bool] | None = None,
        *,
        ask: bool = True,
        fresh: bool = False,
    ) -> list[str] | None:
        """The ids of ``<cli> models``, asked once per process for one program.

        A list is kept for the life of the process. A call that failed is asked again after a
        minute, so one bad moment does not hide the list for good and a hung CLI is not asked on
        every turn. With ``ask`` false the CLI is never run: only a list already known is given.
        With ``fresh`` a known list is asked again.
        """
        if not self.live_default:
            return None
        try:
            stamp = Path(binary_path).stat().st_mtime_ns
        except OSError:
            stamp = 0
        key = (self.name, binary_path, stamp)
        now = time.monotonic()
        with _LIVE_LOCK:
            known = None if fresh else _LIVE_IDS.get(key)
            if known is not None and (known[0] is not None or now - known[1] < _LIST_RETRY_SECONDS):
                return known[0]
        if not ask:
            return None
        ids = self._ask_model_ids(binary_path, stop)
        with _LIVE_LOCK:
            _LIVE_IDS[key] = (ids, now)
        return ids

    @abstractmethod
    def _ask_model_ids(
        self, binary_path: str, stop: Callable[[], bool] | None = None
    ) -> list[str] | None:
        """The ids the program lists now, or None when it gives no list."""

    def at_home(self, home: Path | None) -> Driver:
        """This driver for a harness whose settings folder is ``home`` (Spec 29 section 3 rule 6).

        The same driver for a harness whose lists do not depend on that folder.
        """
        return self

    def models_cache_key(self, binary_path: str, version: str | None) -> str:
        """The key of this harness's model list in ``models_cache.json``."""
        return make_cache_key(self.name, binary_path, version, kind="models")

    def prefers_model(self, model: str) -> bool:
        """True for a model to take as the default when the fallback is no longer listed."""
        return False

    def default_model_for(self, binary_path: str, *, ask: bool = True) -> str:
        """The default model of this harness: the CLI's own list first, the constant after it.

        With ``ask`` false the CLI is not run; the list of an earlier call in this process is
        used when there is one, else the constant.
        """
        listed = self.live_model_ids(binary_path, ask=ask)
        if listed is None:
            return self.default_model
        return choose_default_model(listed, self.default_model, self.prefers_model)

    def resolve_model(
        self, binary_path: str, requested: str | None, stop: Callable[[], bool] | None = None
    ) -> str:
        """The model a turn runs on.

        No model named takes the default. A named model (this turn's, or one saved on the
        session, the bot or the harness) that the CLI does not list, asked once more in case the
        kept list is old, is ``ModelNotOffered``: the turn never runs on another model than the
        one named. With no list from the CLI the named model, else the constant, is used as it is:
        the CLI answers for itself. ``stop`` ends the wait for the list.
        """
        listed = self.live_model_ids(binary_path, stop)
        if listed is None:
            return requested or self.default_model
        if not requested:
            return choose_default_model(listed, self.default_model, self.prefers_model)
        if requested.split("#", 1)[0] in listed:
            return requested
        again = self.live_model_ids(binary_path, stop, fresh=True)
        if again is None or requested.split("#", 1)[0] in again:
            return requested
        raise ModelNotOffered(self.not_offered_message(requested))

    def not_offered_message(self, model: str) -> str:
        """The sentence of ``ModelNotOffered``: the model and how to choose another."""
        return (
            f"The model '{model}' is not offered by {self.display_name}. See the models it "
            f"offers with: vth chat models {self.name} --refresh"
        )

    @abstractmethod
    def send(self, binary_path: str, request: SendRequest) -> Iterator[dict[str, Any]]:
        """Stream reply events for a prompt."""

    @abstractmethod
    def cancel(self) -> None:
        """Cancel an in-flight send command."""
