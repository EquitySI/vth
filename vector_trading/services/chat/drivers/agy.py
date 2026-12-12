"""Antigravity (agy) driver for coding agent chat.

Implements CLI discovery, model enumeration, and streaming non-interactive print mode
via ``agy -p "<text>" --model <m> [--conversation <id>] --output-format stream-json``.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import os
import re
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
    choose_default_model,
    prompt_word,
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
    "DEFAULT_AGY_MODELS",
    "DEFAULT_AGY_REASONING",
    "FALLBACK_AGY_MODEL",
    "AntigravityDriver",
]

logger = logging.getLogger(__name__)

ANSI_ESCAPE = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")

SPINNER_CHARS = ("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏")

DEFAULT_AGY_REASONING: list[str] = ["low", "medium", "high", "xhigh", "max"]

#: The model a chat takes when the installed ``agy`` does not list a better one: a name its
#: ``agy models`` lists today. The default is read from that list at run time; this constant
#: answers only when the CLI gave no list or no longer holds it.
FALLBACK_AGY_MODEL = "gemini-4-hydrogen-low"


def _model(model_id: str, name: str) -> ModelInfo:
    return ModelInfo(
        model_id,
        name,
        is_default=(model_id == FALLBACK_AGY_MODEL),
        reasoning_levels=list(DEFAULT_AGY_REASONING),
    )


#: The list shown when ``agy models`` cannot be read: names of the CLI release this was written for.
DEFAULT_AGY_MODELS = [
    _model("gemini-4-hydrogen-low", "Gemini 4 Hydrogen (Low)"),
    _model("gemini-4-hydrogen-medium", "Gemini 4 Hydrogen (Medium)"),
    _model("gemini-4-hydrogen-high", "Gemini 4 Hydrogen (High)"),
    _model("gemini-4-neon-low", "Gemini 4 Neon (Low)"),
    _model("claude-sonnet-5-5-low", "Claude Sonnet 5.5 (Low)"),
    _model("claude-opus-5-5-low", "Claude Opus 5.5 (Low)"),
]


class AntigravityDriver(Driver):
    """Driver for the Antigravity (agy) coding agent CLI."""

    live_default = True

    def __init__(self) -> None:
        self.name = "agy"
        self.display_name = "Antigravity"
        self.binary_names = ["agy"]
        self.default_model = FALLBACK_AGY_MODEL
        self._active_proc: subprocess.Popen[Any] | None = None
        self._active_cancel: threading.Event | None = None
        self._lock = threading.Lock()

    def _candidate_paths(self) -> list[Path]:
        candidates: list[Path] = []
        which_path = shutil.which("agy")
        if which_path:
            candidates.append(Path(which_path))

        home = Path.home()
        candidates.extend(
            [
                home / ".local" / "bin" / "agy",
                home / ".cargo" / "bin" / "agy",
                home / ".npm-global" / "bin" / "agy",
                Path("/usr/local/bin/agy"),
                Path("/opt/homebrew/bin/agy"),
            ]
        )

        if sys.platform == "win32":
            local_app_data = os.environ.get("LOCALAPPDATA")
            if local_app_data:
                candidates.append(Path(local_app_data) / "Programs" / "agy" / "agy.exe")
            app_data = os.environ.get("APPDATA")
            if app_data:
                candidates.append(Path(app_data) / "npm" / "agy.cmd")
            candidates.append(home / ".cargo" / "bin" / "agy.exe")

        seen: set[str] = set()
        unique: list[Path] = []
        for path in candidates:
            resolved = str(path.resolve()) if path.exists() else str(path)
            if resolved not in seen:
                seen.add(resolved)
                unique.append(path)
        return unique

    def detect(self, configured_path: str | None = None) -> tuple[str | None, str | None]:
        """Detect agy path and version. Configured path overrides auto-detection."""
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
        """Query available models from agy models."""
        return self.list_models(binary_path).items

    def list_models(
        self,
        binary_path: str,
        refresh: bool = False,
        cache_dir: Path | None = None,
    ) -> ListResult:
        """Query available models from agy models with caching and fallback."""
        c_dir = resolve_cache_dir(cache_dir)
        c_path = get_model_cache_path(c_dir)
        version = self._probe_version(binary_path)
        cache_key = make_cache_key("agy", binary_path, version, kind="models")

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
                        reasoning_levels=list(
                            item.get("reasoning_levels") or DEFAULT_AGY_REASONING
                        ),
                    )
                    for item in items_data
                    if isinstance(item, dict) and item.get("id")
                ]
                if parsed:
                    return ListResult(items=parsed, source="live", note=cached.get("note"))

        # Attempt live query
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
            if res.returncode == 0:
                lines = res.stdout.splitlines()
                parsed = []
                for line in lines:
                    clean = ANSI_ESCAPE.sub("", line).strip()
                    if not clean or clean.startswith(SPINNER_CHARS):
                        continue
                    parts = clean.split(None, 1)
                    if parts:
                        m_id = parts[0]
                        m_name = parts[1] if len(parts) > 1 else m_id
                        parsed.append(
                            ModelInfo(
                                id=m_id,
                                name=m_name,
                                reasoning_levels=list(DEFAULT_AGY_REASONING),
                            )
                        )
                if parsed:
                    live_default = choose_default_model([m.id for m in parsed], self.default_model)
                    parsed = [
                        dataclasses.replace(m, is_default=(m.id == live_default)) for m in parsed
                    ]
                    save_cached(
                        c_path,
                        cache_key,
                        [m.to_dict() for m in parsed],
                        source="live",
                    )
                    return ListResult(items=parsed, source="live")
            err_msg = (
                f"agy models exited with code {res.returncode}: "
                f"{error_detail(res.stderr, limit=100)}"
            )
        except Exception as exc:
            err_msg = f"Failed to run agy models: {exc}"
            logger.debug("Failed to query models from %s: %s", binary_path, exc)

        # On failure, attempt stale cache
        cached, _ = load_cached(c_path, cache_key, ttl=float("inf"))
        if cached:
            items_data = cached.get("items", [])
            parsed = [
                ModelInfo(
                    id=str(item.get("id", "")),
                    name=str(item.get("name", "")),
                    description=str(item.get("description", "")),
                    is_default=bool(item.get("is_default", False)),
                    reasoning_levels=list(item.get("reasoning_levels") or DEFAULT_AGY_REASONING),
                )
                for item in items_data
                if isinstance(item, dict) and item.get("id")
            ]
            if parsed:
                return ListResult(
                    items=parsed,
                    source="live",
                    note=f"cached, refresh failed: {err_msg}",
                )

        return ListResult(
            items=list(DEFAULT_AGY_MODELS),
            source="static",
            note=err_msg or "live model listing unavailable",
        )

    def reasoning_levels(
        self,
        binary_path: str,
        model: str | None = None,
        refresh: bool = False,
        cache_dir: Path | None = None,
    ) -> ListResult:
        """List reasoning levels supported by agy."""
        return ListResult(
            items=list(DEFAULT_AGY_REASONING),
            source="static",
            note="from agy --effort CLI flag",
        )

    def send(self, binary_path: str, request: SendRequest) -> Iterator[dict[str, Any]]:
        """Stream reply events for a prompt."""
        cancelled = threading.Event()
        stop_watcher = threading.Event()

        def stopped() -> bool:
            return cancelled.is_set() or (
                request.cancel_token is not None
                and getattr(request.cancel_token, "cancelled", False)
            )

        # The cancel flag is known to ``cancel`` before the model list is asked, so a Stop never
        # waits for it.
        with self._lock:
            self._active_cancel = cancelled
        try:
            model, notice = self.resolve_model(binary_path, request.model, stopped)
        except BaseException:
            with self._lock:
                if self._active_cancel is cancelled:
                    self._active_cancel = None
            raise

        argv = [binary_path, "-p", prompt_word(request.prompt), "--model", model]
        if request.reasoning:
            argv.extend(["--effort", request.reasoning])
        if request.conversation_id:
            argv.extend(["--conversation", request.conversation_id])
        argv.extend(["--output-format", "stream-json"])
        if request.extra_args:
            argv.extend(request.extra_args)

        if notice is not None:
            yield {"event": "notice", "message": notice}

        def watch_cancel(proc: subprocess.Popen[Any]) -> None:
            while not stop_watcher.wait(0.05):
                if cancelled.is_set() or (
                    request.cancel_token is not None
                    and getattr(request.cancel_token, "cancelled", False)
                ):
                    cancelled.set()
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
                **spawn_options(request),
            )
        except Exception as exc:
            with self._lock:
                if self._active_cancel is cancelled:
                    self._active_cancel = None
            raise ConfigError(f"Failed to start harness '{binary_path}': {exc}") from exc

        with self._lock:
            self._active_proc = proc
            self._active_cancel = cancelled

        watcher_thread = threading.Thread(
            target=watch_cancel, args=(proc,), name="agy-cancel-watch", daemon=True
        )
        watcher_thread.start()

        conversation_id: str | None = request.conversation_id
        accumulated_text = ""
        deltas_emitted = 0
        final_usage: dict[str, Any] | None = None
        status = "SUCCESS"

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

                    if "conversation_id" in data and not conversation_id:
                        conversation_id = str(data["conversation_id"])

                    ev_type = data.get("event")
                    if ev_type == "step_update":
                        step = data.get("step_update", {})
                        if isinstance(step, dict):
                            conv = step.get("conversation_id")
                            if conv and not conversation_id:
                                conversation_id = str(conv)
                            text_delta = step.get("text_delta")
                            if text_delta:
                                accumulated_text += text_delta
                                deltas_emitted += 1
                                yield {"event": "delta", "text": text_delta}
                            if "usage" in step and isinstance(step["usage"], dict):
                                final_usage = step["usage"]
                    elif ev_type == "result":
                        res = data.get("result", {})
                        if isinstance(res, dict):
                            conv = res.get("conversation_id")
                            if conv:
                                conversation_id = str(conv)
                            res_text = res.get("response", "")
                            if "usage" in res and isinstance(res["usage"], dict):
                                final_usage = res["usage"]
                            if "status" in res:
                                status = str(res["status"])
                            if not accumulated_text and res_text:
                                accumulated_text = res_text
                                deltas_emitted += 1
                                yield {"event": "delta", "text": res_text}
                    elif "response" in data and "status" in data:
                        # Plain JSON response fallback
                        conv = data.get("conversation_id")
                        if conv:
                            conversation_id = str(conv)
                        res_text = data.get("response", "")
                        if "usage" in data and isinstance(data["usage"], dict):
                            final_usage = data["usage"]
                        status = str(data.get("status", "SUCCESS"))
                        if not accumulated_text and res_text:
                            accumulated_text = res_text
                            deltas_emitted += 1
                            yield {"event": "delta", "text": res_text}
        finally:
            stop_watcher.set()
            watcher_thread.join(timeout=0.5)
            with self._lock:
                self._active_proc = None
                if self._active_cancel is cancelled:
                    self._active_cancel = None

        proc.wait()

        if cancelled.is_set() or (
            request.cancel_token is not None and getattr(request.cancel_token, "cancelled", False)
        ):
            raise CancelledError("Chat send was cancelled")

        if proc.returncode != 0:
            err_output = proc.stderr.read() if proc.stderr else ""
            detail = error_detail(err_output)
            raise ConfigError(f"Harness '{self.name}' exited with code {proc.returncode}: {detail}")

        if deltas_emitted == 0 and accumulated_text:
            yield {"event": "delta", "text": accumulated_text}

        yield {
            "event": "result",
            "conversation_id": conversation_id,
            "response": accumulated_text,
            "usage": final_usage,
            "status": status,
            "model": model,
        }

    def cancel(self) -> None:
        """Cancel the active process."""
        with self._lock:
            if self._active_cancel is not None:
                self._active_cancel.set()
            if self._active_proc is not None:
                terminate_process_tree(self._active_proc)
