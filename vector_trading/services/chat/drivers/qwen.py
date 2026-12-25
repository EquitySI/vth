"""Qwen Code (qwen) driver for coding agent chat.

Implements CLI discovery, model enumeration, and streaming non-interactive print mode
via ``qwen -p "<text>" [--model <m>] [--resume <id>] --output-format stream-json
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
    opened_conversation,
    prompt_word,
    read_record,
    spawn_options,
    terminate_process_tree,
)
from vector_trading.services.chat.modelcache import (
    get_model_cache_path,
    load_cached,
    make_cache_key,
    resolve_cache_dir,
    save_cached,
)
from vector_trading.services.chat.redact import error_detail

__all__ = [
    "DEFAULT_QWEN_MODELS",
    "QwenCodeDriver",
    "QwenDriver",
]

logger = logging.getLogger(__name__)

DEFAULT_QWEN_MODELS: list[ModelInfo] = [
    ModelInfo(
        id="coder-model",
        name="coder-model",
        description="Qwen 3.7 Max hybrid coder model",
        is_default=True,
    ),
    ModelInfo(
        id="qwen3.7-max",
        name="qwen3.7-max",
        description="Qwen 3.7 Max flagship coder model",
    ),
    ModelInfo(
        id="qwen3.8-max",
        name="qwen3.8-max",
        description="Qwen 3.8 Max subscription model",
    ),
    ModelInfo(
        id="qwen3.8-plus",
        name="qwen3.8-plus",
        description="Qwen 3.8 Plus balanced model",
    ),
    ModelInfo(
        id="qwen3.5-plus",
        name="qwen3.5-plus",
        description="Qwen 3.5 Plus standard model",
    ),
]


class QwenDriver(Driver):
    """Driver for the Qwen Code (qwen) agent CLI."""

    instruction_file = "QWEN.md"

    def __init__(self) -> None:
        self.name = "qwen"
        self.display_name = "Qwen Code"
        self.binary_names = ["qwen", "qwen-code"]
        self.default_model = "coder-model"
        self._active_proc: subprocess.Popen[Any] | None = None
        self._active_cancel: threading.Event | None = None
        self._lock = threading.Lock()

    def _candidate_paths(self) -> list[Path]:
        candidates: list[Path] = []
        for name in self.binary_names:
            which_path = shutil.which(name)
            if which_path:
                candidates.append(Path(which_path))

        home = Path.home()
        candidates.extend(
            [
                home / ".qwen" / "bin" / "qwen",
                home / ".local" / "bin" / "qwen",
                home / ".cargo" / "bin" / "qwen",
                home / ".npm-global" / "bin" / "qwen",
                Path("/usr/local/bin/qwen"),
                Path("/opt/homebrew/bin/qwen"),
            ]
        )

        if sys.platform == "win32":
            local_app_data = os.environ.get("LOCALAPPDATA")
            if local_app_data:
                candidates.append(Path(local_app_data) / "Programs" / "qwen" / "qwen.exe")
            app_data = os.environ.get("APPDATA")
            if app_data:
                candidates.append(Path(app_data) / "npm" / "qwen.cmd")
            candidates.append(home / ".qwen" / "bin" / "qwen.exe")
            candidates.append(home / ".cargo" / "bin" / "qwen.exe")

        seen: set[str] = set()
        unique: list[Path] = []
        for path in candidates:
            resolved = str(path.resolve()) if path.exists() else str(path)
            if resolved not in seen:
                seen.add(resolved)
                unique.append(path)
        return unique

    def detect(self, configured_path: str | None = None) -> tuple[str | None, str | None]:
        """Detect qwen path and version. Configured path overrides auto-detection."""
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
        """Query available models for Qwen Code."""
        return self.list_models(binary_path).items

    def list_models(
        self,
        binary_path: str,
        refresh: bool = False,
        cache_dir: Path | None = None,
    ) -> ListResult:
        """Query available models for Qwen Code with caching and fallback."""
        c_dir = resolve_cache_dir(cache_dir)
        c_path = get_model_cache_path(c_dir)
        version = self._probe_version(binary_path)
        cache_key = make_cache_key("qwen", binary_path, version, kind="models")

        if not refresh:
            cached, is_stale = load_cached(c_path, cache_key)
            if cached and not is_stale:
                items_data = cached.get("items", [])
                parsed = [
                    ModelInfo(
                        id=str(item.get("id", "")),
                        name=str(item.get("name", "")),
                        description=str(item.get("description", "")),
                        is_default=bool(item.get("is_default", False)),
                        reasoning_levels=list(item.get("reasoning_levels") or []),
                    )
                    for item in items_data
                    if isinstance(item, dict) and item.get("id")
                ]
                if parsed:
                    return ListResult(items=parsed, source="live", note=cached.get("note"))

        err_msg: str | None = None
        try:
            res = subprocess.run(  # noqa: S603
                [binary_path, "models"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=10.0,
                check=False,
            )
            if res.returncode == 0 and res.stdout.strip():
                parsed = self._parse_models_output(res.stdout)
                if parsed:
                    save_cached(
                        c_path,
                        cache_key,
                        [m.to_dict() for m in parsed],
                        source="live",
                    )
                    return ListResult(items=parsed, source="live")
                err_msg = "qwen models returned no valid models"
            else:
                err_detail = error_detail(res.stderr or res.stdout, limit=100)
                err_msg = f"qwen models exited with code {res.returncode}: {err_detail}"
        except Exception as exc:
            err_msg = f"Failed to run qwen models: {exc}"
            logger.debug("Failed to query models from %s: %s", binary_path, exc)

        fallback_items = [
            ModelInfo(
                id=m.id,
                name=m.name,
                description=m.description,
                is_default=(m.id == self.default_model),
                reasoning_levels=list(m.reasoning_levels),
            )
            for m in DEFAULT_QWEN_MODELS
        ]
        note = (
            f"qwen models failed ({err_msg}); falling back to static list"
            if err_msg
            else "qwen models returned no models; falling back to static list"
        )
        return ListResult(items=fallback_items, source="static", note=note)

    def _parse_models_output(self, stdout: str) -> list[ModelInfo]:
        """Parse models output from stdout (JSON or newline-separated)."""
        clean = stdout.strip()
        try:
            data = json.loads(clean)
            if isinstance(data, dict):
                items = data.get("models") or data.get("items")
                if isinstance(items, list):
                    parsed: list[ModelInfo] = []
                    for item in items:
                        if isinstance(item, dict):
                            m_id = str(item.get("id") or item.get("name") or "").strip()
                            if m_id:
                                parsed.append(
                                    ModelInfo(
                                        id=m_id,
                                        name=str(item.get("name") or m_id).strip(),
                                        description=str(item.get("description") or "").strip(),
                                        is_default=(m_id == self.default_model),
                                        reasoning_levels=list(item.get("reasoning_levels") or []),
                                    )
                                )
                        elif isinstance(item, str) and item.strip():
                            m_id = item.strip()
                            parsed.append(
                                ModelInfo(
                                    id=m_id,
                                    name=m_id,
                                    is_default=(m_id == self.default_model),
                                )
                            )
                    if parsed:
                        return parsed
            elif isinstance(data, list):
                parsed = []
                for item in data:
                    if isinstance(item, dict):
                        m_id = str(item.get("id") or item.get("name") or "").strip()
                        if m_id:
                            parsed.append(
                                ModelInfo(
                                    id=m_id,
                                    name=str(item.get("name") or m_id).strip(),
                                    description=str(item.get("description") or "").strip(),
                                    is_default=(m_id == self.default_model),
                                    reasoning_levels=list(item.get("reasoning_levels") or []),
                                )
                            )
                    elif isinstance(item, str) and item.strip():
                        m_id = item.strip()
                        parsed.append(
                            ModelInfo(
                                id=m_id,
                                name=m_id,
                                is_default=(m_id == self.default_model),
                            )
                        )
                if parsed:
                    return parsed
        except json.JSONDecodeError:
            pass

        parsed_lines: list[ModelInfo] = []
        for line in clean.splitlines():
            line = line.strip()
            if not line:
                continue
            parts = line.split(None, 1)
            m_id = parts[0]
            m_name = parts[1] if len(parts) > 1 else m_id
            parsed_lines.append(
                ModelInfo(
                    id=m_id,
                    name=m_name,
                    is_default=(m_id == self.default_model),
                )
            )
        return parsed_lines

    def reasoning_levels(
        self,
        binary_path: str,
        model: str | None = None,
        refresh: bool = False,
        cache_dir: Path | None = None,
    ) -> ListResult:
        """List reasoning levels (empty list as Qwen CLI has no reasoning knob)."""
        return ListResult(
            items=[],
            source="static",
            note="qwen CLI does not provide a reasoning/effort option",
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
        argv.extend(["--output-format", "stream-json", "--include-partial-messages"])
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
                encoding="utf-8",
                errors="replace",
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
            target=watch_cancel, args=(proc,), name="qwen-cancel-watch", daemon=True
        )
        watcher_thread.start()

        conversation_id: str | None = request.conversation_id
        opened = False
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
                    data = read_record(line)
                    if data is None:
                        continue

                    if not opened or data.get("type") == "result":
                        named = opened_conversation(request, data.get("session_id"))
                        opened = opened or named is not None
                        conversation_id = named or conversation_id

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
                    elif ev_type == "assistant":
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
                            if (
                                "usage" in msg
                                and isinstance(msg["usage"], dict)
                                and not final_usage
                            ):
                                final_usage = dict(msg["usage"])
                    elif ev_type == "result":
                        res_text = data.get("result", "")
                        if "usage" in data and isinstance(data["usage"], dict):
                            final_usage = dict(data["usage"])
                        if data.get("is_error"):
                            is_error = True
                            status = "ERROR"
                            err_val = data.get("error")
                            if isinstance(err_val, dict):
                                error_message = str(err_val.get("message") or err_val)
                            elif err_val:
                                error_message = str(err_val)
                            elif res_text:
                                error_message = str(res_text)
                        else:
                            status = "SUCCESS"
                            if not accumulated_text and res_text:
                                accumulated_text = str(res_text)
        except BaseException:
            # Nobody reads the rest of the reply, so the program must not run on.
            terminate_process_tree(proc)
            raise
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
            err_detail = error_detail(error_message or err_output or accumulated_text)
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


QwenCodeDriver = QwenDriver
