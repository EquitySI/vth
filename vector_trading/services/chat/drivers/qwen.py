"""Qwen Code (qwen) driver for coding agent chat.

Implements CLI discovery, the models of its settings file, and streaming non-interactive print mode
via ``qwen -p "<text>" [--model <m>] [--resume <id>] --output-format stream-json
--include-partial-messages``.
"""

from __future__ import annotations

import dataclasses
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
    window_of,
)
from vector_trading.services.chat.drivers.qwen_parts import (
    QwenReply,
    is_error_text,
    read_settings,
)
from vector_trading.services.chat.redact import error_detail

__all__ = [
    "DEFAULT_QWEN_MODELS",
    "QwenCodeDriver",
    "QwenDriver",
]

#: The model of a turn that names none, when Qwen Code's settings name none either.
DEFAULT_QWEN_MODEL = "coder-model"

DEFAULT_QWEN_MODELS: list[ModelInfo] = [
    ModelInfo(
        id=DEFAULT_QWEN_MODEL,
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


def _retry_notice(data: Any) -> str:
    """What a ``retry`` record says to the person, with the attempt when it names one."""
    said = "Qwen Code got no answer and is trying again"
    attempt, most = (
        window_of(data.get(name)) if isinstance(data, dict) else None
        for name in ("attempt", "maxRetries")
    )
    return f"{said} (attempt {attempt} of {most})" if attempt and most else said


class QwenDriver(Driver):
    """Driver for the Qwen Code (qwen) agent CLI."""

    instruction_file = "QWEN.md"

    def __init__(self) -> None:
        self.name = "qwen"
        self.display_name = "Qwen Code"
        self.binary_names = ["qwen", "qwen-code"]
        self._default_model: str | None = None
        self._active_proc: subprocess.Popen[Any] | None = None
        self._active_cancel: threading.Event | None = None
        self._lock = threading.Lock()

    @property
    def default_model(self) -> str:
        """The model Qwen Code's settings choose, else the built-in default."""
        return self._default_model or read_settings().default or DEFAULT_QWEN_MODEL

    @default_model.setter
    def default_model(self, model: str) -> None:
        self._default_model = model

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
        """The models of Qwen Code's settings file, else the built-in list.

        The CLI has no command that lists models: ``qwen models`` sends the word to the model as
        a prompt. So nothing is run here, and no list an older vth cached from it is read.
        """
        settings = read_settings()
        default = self.default_model
        if settings.models:
            return ListResult(
                items=[
                    ModelInfo(id=model, name=model, is_default=model == default)
                    for model in settings.models
                ],
                source="live",
                note="from Qwen Code's settings.json",
            )
        why = (
            "Qwen Code's settings.json names no model"
            if settings.readable
            else "Qwen Code's settings.json cannot be read"
        )
        return ListResult(
            items=[
                dataclasses.replace(model, is_default=model.id == default)
                for model in DEFAULT_QWEN_MODELS
            ],
            source="static",
            note=f"{why}; falling back to static list",
        )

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
        if request.conversation_id:
            argv.extend(["--resume", request.conversation_id])
        argv.extend(["--output-format", "stream-json", "--include-partial-messages"])
        if request.extra_args:
            argv.extend(request.extra_args)
        return argv

    def send(self, binary_path: str, request: SendRequest) -> Iterator[dict[str, Any]]:
        """Stream reply events for a prompt."""
        if request.reasoning:
            raise ConfigError(
                f"Harness '{self.name}' error: Qwen Code has no reasoning level; "
                "remove it from this chat"
            )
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
        reply = QwenReply()
        #: The text of the first whole message, for a CLI that sent no pieces.
        whole_text = ""
        final_usage: dict[str, Any] | None = None
        status = "SUCCESS"
        is_error = False
        error_message = ""
        retried = read_any = ended = False

        try:
            if proc.stdout is not None:
                for line in proc.stdout:
                    if cancelled.is_set():
                        break
                    data = read_record(line)
                    if data is None:
                        continue
                    read_any = True

                    if not opened or data.get("type") == "result":
                        named = opened_conversation(request, data.get("session_id"))
                        opened = opened or named is not None
                        conversation_id = named or conversation_id

                    ev_type = data.get("type")
                    if ev_type == "stream_event":
                        ev = data.get("event")
                        kind = ev.get("type") if isinstance(ev, dict) else None
                        if kind in ("message_start", "content_block_start"):
                            yield from reply.block()
                        elif isinstance(ev, dict) and kind == "content_block_delta":
                            delta = ev.get("delta")
                            if isinstance(delta, dict) and delta.get("type") == "text_delta":
                                text = delta.get("text")
                                if text and isinstance(text, str):
                                    yield from reply.delta(text)
                    elif ev_type == "system" and data.get("subtype") == "retry":
                        reply.retry()
                        if not retried:
                            retried = True
                            yield {
                                "event": "notice",
                                "key": "retry",
                                "message": _retry_notice(data.get("data")),
                            }
                    elif ev_type == "assistant":
                        msg = data.get("message")
                        if isinstance(msg, dict):
                            content = msg.get("content")
                            if isinstance(content, list) and not whole_text:
                                whole_text = "".join(
                                    str(b.get("text") or "")
                                    for b in content
                                    if isinstance(b, dict) and b.get("type") == "text"
                                )
                            if (
                                "usage" in msg
                                and isinstance(msg["usage"], dict)
                                and not final_usage
                            ):
                                final_usage = dict(msg["usage"])
                    elif ev_type == "result":
                        ended = True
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
                            yield from reply.done()
                            if not reply.text:
                                yield from reply.whole(whole_text or str(res_text or ""))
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

        if not ended and not is_error:
            # No ``result`` came: an error that was sent as text is one, any other text is not.
            unsent = reply.held or (whole_text if is_error_text(whole_text) else "")
            if unsent:
                is_error = True
                error_message = unsent
            elif proc.returncode == 0:
                yield from reply.done()
                if not reply.text:
                    yield from reply.whole(whole_text)
                if read_any and not reply.text:
                    raise ConfigError(
                        f"Harness '{self.name}' failed: Qwen Code ended without a reply"
                    )

        if proc.returncode != 0 or is_error:
            err_output = proc.stderr.read() if proc.stderr else ""
            err_detail = error_detail(error_message or err_output or reply.text or whole_text)
            msg = f"Harness '{self.name}' exited with code {proc.returncode}"
            if err_detail:
                msg = f"{msg}: {err_detail}"
            raise ConfigError(msg)

        yield {
            "event": "result",
            "conversation_id": conversation_id,
            "response": reply.text,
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
