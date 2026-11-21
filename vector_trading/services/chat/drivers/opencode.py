"""OpenCode (opencode) driver for coding agent chat.

Implements CLI discovery, model enumeration, and streaming non-interactive run mode
via ``opencode run --format json [-m <model>] [--session <id>] [--] <prompt>``.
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
    ModelInfo,
    SendRequest,
    terminate_process_tree,
)

__all__ = ["DEFAULT_OPENCODE_MODELS", "OpenCodeDriver", "OpencodeDriver"]

logger = logging.getLogger(__name__)

DEFAULT_OPENCODE_MODELS = [
    ModelInfo("opencode/beam-free", "opencode/beam-free", is_default=True),
    ModelInfo("opencode/deepseek-v4.1-flash-free", "opencode/deepseek-v4.1-flash-free"),
    ModelInfo("opencode/flint-40b-free", "opencode/flint-40b-free"),
    ModelInfo("opencode/gemini-3.5-flash-lite", "opencode/gemini-3.5-flash-lite"),
    ModelInfo("opencode/claude-sonnet-5-5", "opencode/claude-sonnet-5-5"),
    ModelInfo("opencode/gpt-5-nano", "opencode/gpt-5-nano"),
    ModelInfo("google/antigravity-gemini-3.8-flash-low", "google/antigravity-gemini-3.8-flash-low"),
]


class OpencodeDriver(Driver):
    """Driver for the OpenCode (opencode) agent CLI."""

    def __init__(self) -> None:
        self.name = "opencode"
        self.display_name = "opencode"
        self.binary_names = ["opencode"]
        self.default_model = "opencode/beam-free"
        self._active_proc: subprocess.Popen[Any] | None = None
        self._cancelled = False
        self._lock = threading.Lock()

    def _candidate_paths(self) -> list[Path]:
        candidates: list[Path] = []
        which_path = shutil.which("opencode")
        if which_path:
            candidates.append(Path(which_path))

        home = Path.home()
        candidates.extend(
            [
                home / ".opencode" / "bin" / "opencode",
                home / ".local" / "bin" / "opencode",
                home / ".cargo" / "bin" / "opencode",
                home / ".npm-global" / "bin" / "opencode",
                Path("/usr/local/bin/opencode"),
                Path("/opt/homebrew/bin/opencode"),
            ]
        )

        if sys.platform == "win32":
            local_app_data = os.environ.get("LOCALAPPDATA")
            if local_app_data:
                candidates.append(Path(local_app_data) / "Programs" / "opencode" / "opencode.exe")
            app_data = os.environ.get("APPDATA")
            if app_data:
                candidates.append(Path(app_data) / "npm" / "opencode.cmd")
            candidates.append(home / ".opencode" / "bin" / "opencode.exe")
            candidates.append(home / ".cargo" / "bin" / "opencode.exe")

        seen: set[str] = set()
        unique: list[Path] = []
        for path in candidates:
            resolved = str(path.resolve()) if path.exists() else str(path)
            if resolved not in seen:
                seen.add(resolved)
                unique.append(path)
        return unique

    def detect(self, configured_path: str | None = None) -> tuple[str | None, str | None]:
        """Detect opencode path and version. Configured path overrides auto-detection."""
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
        """Query available models from ``opencode models``."""
        try:
            res = subprocess.run(  # noqa: S603
                [binary_path, "models"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=10.0,
                check=False,
            )
            if res.returncode == 0:
                lines = res.stdout.splitlines()
                parsed: list[ModelInfo] = []
                for line in lines:
                    m_id = line.strip()
                    if not m_id:
                        continue
                    parsed.append(
                        ModelInfo(
                            id=m_id,
                            name=m_id,
                            is_default=(m_id == self.default_model),
                        )
                    )
                if parsed:
                    return parsed
        except Exception as exc:
            logger.debug("Failed to query models from %s: %s", binary_path, exc)

        return [
            ModelInfo(
                id=m.id,
                name=m.name,
                description=m.description,
                is_default=(m.id == self.default_model),
            )
            for m in DEFAULT_OPENCODE_MODELS
        ]

    def _build_argv(self, binary_path: str, request: SendRequest) -> list[str]:
        argv = [binary_path, "run", "--format", "json"]
        model = request.model or self.default_model
        if model:
            argv.extend(["--model", model])
        if request.conversation_id:
            argv.extend(["--session", request.conversation_id])
        if request.extra_args:
            argv.extend(request.extra_args)
        if "--" not in request.extra_args:
            argv.append("--")
        argv.append(request.prompt)
        return argv

    def send(self, binary_path: str, request: SendRequest) -> Iterator[dict[str, Any]]:
        """Stream reply events for a prompt."""
        argv = self._build_argv(binary_path, request)
        self._cancelled = False
        stop_watcher = threading.Event()

        def watch_cancel(proc: subprocess.Popen[Any]) -> None:
            while not stop_watcher.wait(0.05):
                cancel_file = os.environ.get("VT_CANCEL_FILE")
                file_cancelled = bool(cancel_file and os.path.exists(cancel_file))
                token_cancelled = bool(
                    request.cancel_token is not None
                    and getattr(request.cancel_token, "cancelled", False)
                )
                if self._cancelled or token_cancelled or file_cancelled:
                    self._cancelled = True
                    terminate_process_tree(proc)
                    return

        try:
            proc = subprocess.Popen(  # noqa: S603
                argv,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
                start_new_session=(sys.platform != "win32"),
            )
        except Exception as exc:
            raise ConfigError(f"Failed to start harness '{binary_path}': {exc}") from exc

        with self._lock:
            self._active_proc = proc

        watcher_thread = threading.Thread(
            target=watch_cancel, args=(proc,), name="opencode-cancel-watch", daemon=True
        )
        watcher_thread.start()

        conversation_id: str | None = request.conversation_id
        accumulated_text = ""
        deltas_emitted = 0
        final_usage: dict[str, Any] | None = None
        status = "SUCCESS"
        is_error = False
        error_message = ""
        seen_parts: dict[str, str] = {}

        try:
            if proc.stdout is not None:
                for line in proc.stdout:
                    if self._cancelled:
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

                    sid = data.get("sessionID") or data.get("sessionId") or data.get("session_id")
                    part = data.get("part")
                    if not sid and isinstance(part, dict):
                        sid = (
                            part.get("sessionID") or part.get("sessionId") or part.get("session_id")
                        )
                    if sid and not conversation_id:
                        conversation_id = str(sid)

                    ev_type = data.get("type")
                    if ev_type in ("text", "message", "assistant"):
                        if isinstance(part, dict):
                            part_id = str(part.get("id") or "")
                            if part.get("delta"):
                                d = str(part["delta"])
                                accumulated_text += d
                                deltas_emitted += 1
                                yield {"event": "delta", "text": d}
                            elif "text" in part and part["text"] is not None:
                                t = str(part["text"])
                                if part_id:
                                    prev = seen_parts.get(part_id, "")
                                    d = t[len(prev) :] if t.startswith(prev) else t
                                    seen_parts[part_id] = t
                                else:
                                    d = t
                                if d:
                                    accumulated_text += d
                                    deltas_emitted += 1
                                    yield {"event": "delta", "text": d}
                        elif data.get("delta"):
                            d = str(data["delta"])
                            accumulated_text += d
                            deltas_emitted += 1
                            yield {"event": "delta", "text": d}
                        elif "text" in data and data["text"] is not None:
                            d = str(data["text"])
                            accumulated_text += d
                            deltas_emitted += 1
                            yield {"event": "delta", "text": d}
                    elif ev_type in ("delta", "text_delta"):
                        d = str(data.get("text") or data.get("delta") or "")
                        if d:
                            accumulated_text += d
                            deltas_emitted += 1
                            yield {"event": "delta", "text": d}
                    elif ev_type == "stream_event":
                        ev = data.get("event")
                        if isinstance(ev, dict) and ev.get("type") == "content_block_delta":
                            delta = ev.get("delta")
                            if isinstance(delta, dict) and delta.get("type") == "text_delta":
                                d = str(delta.get("text") or "")
                                if d:
                                    accumulated_text += d
                                    deltas_emitted += 1
                                    yield {"event": "delta", "text": d}
                    elif ev_type == "step_finish":
                        if isinstance(part, dict):
                            tokens = part.get("tokens")
                            if isinstance(tokens, dict):
                                if final_usage is None:
                                    final_usage = {}
                                final_usage["input_tokens"] = tokens.get("input", 0)
                                final_usage["output_tokens"] = tokens.get("output", 0)
                                if "reasoning" in tokens:
                                    final_usage["reasoning_tokens"] = tokens["reasoning"]
                                if "cache" in tokens and isinstance(tokens["cache"], dict):
                                    final_usage["cache_read_tokens"] = tokens["cache"].get(
                                        "read", 0
                                    )
                                    final_usage["cache_write_tokens"] = tokens["cache"].get(
                                        "write", 0
                                    )
                            if "cost" in part:
                                if final_usage is None:
                                    final_usage = {}
                                final_usage["cost"] = part["cost"]
                    elif ev_type == "error":
                        is_error = True
                        status = "ERROR"
                        err_obj = data.get("error")
                        if isinstance(err_obj, dict):
                            error_message = str(
                                err_obj.get("message") or err_obj.get("type") or err_obj
                            )
                        elif err_obj:
                            error_message = str(err_obj)

                    if "usage" in data and isinstance(data["usage"], dict):
                        if final_usage is None:
                            final_usage = {}
                        final_usage.update(data["usage"])
        finally:
            stop_watcher.set()
            watcher_thread.join(timeout=0.5)
            with self._lock:
                self._active_proc = None

        proc.wait()

        if self._cancelled or (
            request.cancel_token is not None and getattr(request.cancel_token, "cancelled", False)
        ):
            raise CancelledError("Chat send was cancelled")

        if proc.returncode != 0 or is_error:
            err_output = proc.stderr.read() if proc.stderr else ""
            err_detail = err_output.strip() or error_message or accumulated_text.strip()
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
        self._cancelled = True
        with self._lock:
            if self._active_proc is not None:
                terminate_process_tree(self._active_proc)


OpenCodeDriver = OpencodeDriver
