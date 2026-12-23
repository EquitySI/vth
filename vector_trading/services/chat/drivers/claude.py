"""Claude Code (claude) driver for coding agent chat.

Implements CLI discovery, model enumeration, and streaming non-interactive print mode
via ``claude -p "<text>" [--model <m>] [--resume <id>] --verbose --output-format stream-json
--include-partial-messages``.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from vector_trading.errors import CancelledError, ConfigError
from vector_trading.services.chat.drivers.base import (
    Driver,
    ListResult,
    ModelInfo,
    SendRequest,
    prompt_word,
    spawn_options,
    terminate_process_tree,
)
from vector_trading.services.chat.items import claude_events
from vector_trading.services.chat.redact import error_detail

__all__ = [
    "CLAUDE_CONTEXT_WINDOW",
    "CLAUDE_FAMILY_REASONING",
    "DEFAULT_CLAUDE_MODELS",
    "DEFAULT_CLAUDE_REASONING",
    "ClaudeDriver",
]

logger = logging.getLogger(__name__)

# Effort levels of the current model behind each alias, read from the Claude Code model table
# (Fable 5.2, Opus 5.5, Sonnet 5.5 and Haiku 5.5 all accept low to max). Keyed by family so that
# a family can differ from the others when its capabilities change.
DEFAULT_CLAUDE_REASONING: list[str] = ["low", "medium", "high", "xhigh", "max"]

CLAUDE_FAMILY_REASONING: dict[str, list[str]] = {
    "fable": list(DEFAULT_CLAUDE_REASONING),
    "opus": list(DEFAULT_CLAUDE_REASONING),
    "sonnet": list(DEFAULT_CLAUDE_REASONING),
    "haiku": list(DEFAULT_CLAUDE_REASONING),
}

#: The tokens a model behind each alias reads at most (the window without the 1M option).
CLAUDE_CONTEXT_WINDOW = 200_000

# Smartest first. The aliases always point at the latest model of the family.
DEFAULT_CLAUDE_MODELS = [
    ModelInfo(
        "fable",
        "Claude Fable (smartest)",
        reasoning_levels=list(CLAUDE_FAMILY_REASONING["fable"]),
        context_window=CLAUDE_CONTEXT_WINDOW,
    ),
    ModelInfo(
        "opus",
        "Claude Opus (powerful)",
        reasoning_levels=list(CLAUDE_FAMILY_REASONING["opus"]),
        context_window=CLAUDE_CONTEXT_WINDOW,
    ),
    ModelInfo(
        "sonnet",
        "Claude Sonnet (balanced)",
        reasoning_levels=list(CLAUDE_FAMILY_REASONING["sonnet"]),
        context_window=CLAUDE_CONTEXT_WINDOW,
    ),
    ModelInfo(
        "haiku",
        "Claude Haiku (fast and cheap)",
        is_default=True,
        reasoning_levels=list(CLAUDE_FAMILY_REASONING["haiku"]),
        context_window=CLAUDE_CONTEXT_WINDOW,
    ),
]


def _family_of(model: str | None) -> str | None:
    """The family in a model alias or full id (``opus``, ``claude-sonnet-5-5``), if any."""
    lowered = (model or "").lower()
    for family in CLAUDE_FAMILY_REASONING:
        if family in lowered:
            return family
    return None


class ClaudeDriver(Driver):
    """Driver for the Claude Code (claude) agent CLI."""

    instruction_file = "CLAUDE.md"
    accepts_files = True

    def __init__(self) -> None:
        self.name = "claude"
        self.display_name = "Claude Code"
        self.binary_names = ["claude"]
        self.default_model = "haiku"
        self._active_proc: subprocess.Popen[Any] | None = None
        self._active_cancel: threading.Event | None = None
        self._lock = threading.Lock()

    def _candidate_paths(self) -> list[Path]:
        candidates: list[Path] = []
        which_path = shutil.which("claude")
        if which_path:
            candidates.append(Path(which_path))

        home = Path.home()
        candidates.extend(
            [
                home / ".local" / "bin" / "claude",
                home / ".cargo" / "bin" / "claude",
                home / ".npm-global" / "bin" / "claude",
                Path("/usr/local/bin/claude"),
                Path("/opt/homebrew/bin/claude"),
            ]
        )

        if sys.platform == "win32":
            local_app_data = os.environ.get("LOCALAPPDATA")
            if local_app_data:
                candidates.append(Path(local_app_data) / "Programs" / "claude" / "claude.exe")
            app_data = os.environ.get("APPDATA")
            if app_data:
                candidates.append(Path(app_data) / "npm" / "claude.cmd")
            candidates.append(home / ".cargo" / "bin" / "claude.exe")

        seen: set[str] = set()
        unique: list[Path] = []
        for path in candidates:
            resolved = str(path.resolve()) if path.exists() else str(path)
            if resolved not in seen:
                seen.add(resolved)
                unique.append(path)
        return unique

    def detect(self, configured_path: str | None = None) -> tuple[str | None, str | None]:
        """Detect claude path and version. Configured path overrides auto-detection."""
        if configured_path:
            p = Path(configured_path).resolve()
            if p.is_file() and os.access(p, os.X_OK):
                ver = self._probe_version(str(p))
                if ver is not None:
                    return (str(p), ver)
            return (None, None)

        for candidate in self._candidate_paths():
            if candidate.is_file() and os.access(candidate, os.X_OK):
                ver = self._probe_version(str(candidate))
                if ver is not None:
                    return (str(candidate.resolve()), ver)
        return (None, None)

    def _probe_version(self, path: str) -> str | None:
        try:
            res = subprocess.run(  # noqa: S603
                [path, "--version"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=2.0,
                check=False,
            )
            if res.returncode == 0:
                out = res.stdout.strip()
                if out:
                    return out.splitlines()[0].strip()
                err = res.stderr.strip()
                if err:
                    return err.splitlines()[0].strip()
        except Exception:
            return None
        return None

    def models(self, binary_path: str) -> list[ModelInfo]:
        """Query available models for Claude Code."""
        return self.list_models(binary_path).items

    def list_models(
        self,
        binary_path: str,
        refresh: bool = False,
        cache_dir: Path | None = None,
    ) -> ListResult:
        """Query available models for Claude Code.

        Claude Code does not provide a non-interactive CLI listing command, so static
        aliases are returned.
        """
        return ListResult(
            items=[
                ModelInfo(
                    id=m.id,
                    name=m.name,
                    description=m.description,
                    is_default=(m.id == self.default_model),
                    reasoning_levels=list(m.reasoning_levels),
                    context_window=m.context_window,
                )
                for m in DEFAULT_CLAUDE_MODELS
            ],
            source="static",
            note="claude CLI does not provide a non-interactive model listing command",
        )

    def reasoning_levels(
        self,
        binary_path: str,
        model: str | None = None,
        refresh: bool = False,
        cache_dir: Path | None = None,
    ) -> ListResult:
        """Reasoning levels of the model's family (``--effort``); the default list otherwise."""
        family = _family_of(model or self.default_model)
        levels = CLAUDE_FAMILY_REASONING.get(family or "", DEFAULT_CLAUDE_REASONING)
        return ListResult(
            items=list(levels),
            source="static",
            note="from the claude --effort flag and the model family",
        )

    def _build_argv(self, binary_path: str, request: SendRequest) -> list[str]:
        argv = [binary_path, "-p", prompt_word(request.prompt)]
        model = request.model or self.default_model
        if model:
            argv.extend(["--model", model])
        if request.reasoning:
            argv.extend(["--effort", request.reasoning])
        if request.conversation_id:
            argv.extend(["--resume", request.conversation_id])
        # The folder of the attached files, so the Read tool may open the paths the prompt names.
        for folder in sorted({str(path.parent) for path in request.files}):
            argv.extend(["--add-dir", folder])
        argv.extend(["--verbose", "--output-format", "stream-json", "--include-partial-messages"])
        if request.extra_args:
            argv.extend(request.extra_args)
        return argv

    def send(self, binary_path: str, request: SendRequest) -> Iterator[dict[str, Any]]:
        """Stream reply events for a prompt."""
        argv = self._build_argv(binary_path, request)
        cancelled = threading.Event()
        stop_watcher = threading.Event()

        def watch_cancel(proc: subprocess.Popen[Any]) -> None:
            while not stop_watcher.wait(0.05):
                cancel_file = os.environ.get("VT_CANCEL_FILE")
                file_cancelled = bool(cancel_file and os.path.exists(cancel_file))
                token_cancelled = bool(
                    request.cancel_token is not None
                    and getattr(request.cancel_token, "cancelled", False)
                )
                if cancelled.is_set() or token_cancelled or file_cancelled:
                    cancelled.set()
                    terminate_process_tree(proc)
                    return

        # ``cancel`` finds this send before its process exists, so a Stop right after the start of
        # the process still ends it.
        with self._lock:
            self._active_proc = None
            self._active_cancel = cancelled

        try:
            proc = subprocess.Popen(  # noqa: S603
                argv,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
                start_new_session=(sys.platform != "win32"),
                **spawn_options(request),
            )
        except Exception as exc:
            with self._lock:
                if self._active_cancel is cancelled:
                    self._active_cancel = None
            raise ConfigError(f"Failed to start harness '{binary_path}': {exc}") from exc

        with self._lock:
            if self._active_cancel is cancelled:  # a newer send keeps its own
                self._active_proc = proc

        watcher_thread = threading.Thread(
            target=watch_cancel, args=(proc,), name="claude-cancel-watch", daemon=True
        )
        watcher_thread.start()

        conversation_id: str | None = request.conversation_id
        agents: set[str] = set()
        accumulated_text = ""
        deltas_emitted = 0
        final_usage: dict[str, Any] | None = None
        status = "SUCCESS"
        is_error = False
        error_message = ""

        try:
            if proc.stdout is not None:
                for line in proc.stdout:
                    if cancelled.is_set():
                        break
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        data = json.loads(line)
                    except json.JSONDecodeError:
                        continue

                    if not isinstance(data, dict):
                        continue

                    sid = data.get("session_id")
                    if sid and not conversation_id:
                        conversation_id = str(sid)

                    ev_type = data.get("type")
                    if ev_type == "stream_event":
                        ev = data.get("event")
                        if isinstance(ev, dict) and ev.get("type") == "content_block_delta":
                            delta = ev.get("delta")
                            if isinstance(delta, dict) and delta.get("type") == "text_delta":
                                text = delta.get("text")
                                if text:
                                    accumulated_text += text
                                    deltas_emitted += 1
                                    yield {"event": "delta", "text": text}
                    elif ev_type == "user":
                        yield from claude_events(data, agents)
                    elif ev_type == "assistant":
                        yield from claude_events(data, agents)
                        msg = data.get("message")
                        if isinstance(msg, dict):
                            content = msg.get("content")
                            if isinstance(content, list) and not accumulated_text:
                                parts = [
                                    b.get("text", "")
                                    for b in content
                                    if isinstance(b, dict) and b.get("type") == "text"
                                ]
                                accumulated_text = "".join(parts)
                    elif ev_type == "result":
                        if data.get("session_id"):
                            conversation_id = str(data["session_id"])
                        res_text = data.get("result", "")
                        if "usage" in data and isinstance(data["usage"], dict):
                            final_usage = dict(data["usage"])
                            if "total_cost_usd" in data:
                                final_usage["total_cost_usd"] = data["total_cost_usd"]
                        if data.get("is_error"):
                            is_error = True
                            status = "ERROR"
                            error_message = str(res_text)
                        else:
                            status = "SUCCESS"
                            if not accumulated_text and res_text:
                                accumulated_text = str(res_text)
        finally:
            stop_watcher.set()
            watcher_thread.join(timeout=0.5)
            with self._lock:
                if self._active_cancel is cancelled:
                    self._active_proc = None
                    self._active_cancel = None

        proc.wait()

        if cancelled.is_set() or (
            request.cancel_token is not None and getattr(request.cancel_token, "cancelled", False)
        ):
            raise CancelledError("Chat send was cancelled")

        if proc.returncode != 0 or is_error:
            err_output = proc.stderr.read() if proc.stderr else ""
            err_detail = error_detail(err_output or error_message or accumulated_text)
            msg = f"Harness '{self.name}' exited with code {proc.returncode}"
            if err_detail:
                msg = f"{msg}: {err_detail}"
            raise ConfigError(msg)

        if deltas_emitted == 0 and accumulated_text:
            yield {"event": "delta", "text": accumulated_text}

        yield {
            "event": "result",
            "conversation_id": conversation_id,
            "response": accumulated_text,
            "usage": final_usage,
            "status": status,
        }

    def cancel(self) -> None:
        """Cancel the active process."""
        with self._lock:
            if self._active_cancel is not None:
                self._active_cancel.set()
            if self._active_proc is not None:
                terminate_process_tree(self._active_proc)
