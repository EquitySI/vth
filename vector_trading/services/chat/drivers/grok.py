"""Grok Build (grok) driver for coding agent chat.

Implements CLI discovery, model enumeration, and streaming non-interactive print mode
via ``grok -p --output-format streaming-json [-m <model>] [--reasoning-effort <effort>]
[--resume <session_id>] [extra_args...] [--] <prompt>``.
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
    "DEFAULT_GROK_MODELS",
    "DEFAULT_GROK_REASONING",
    "GrokBuildDriver",
    "GrokDriver",
]

logger = logging.getLogger(__name__)

# Canonical reasoning effort levels supported by Grok reasoning models.
DEFAULT_GROK_REASONING: list[str] = [
    "none",
    "minimal",
    "low",
    "medium",
    "high",
    "xhigh",
    "max",
]

DEFAULT_GROK_MODELS = [
    ModelInfo(
        "grok-4.6",
        "grok-4.6",
        is_default=True,
        reasoning_levels=list(DEFAULT_GROK_REASONING),
    ),
    ModelInfo(
        "grok-4.5",
        "grok-4.5",
        reasoning_levels=list(DEFAULT_GROK_REASONING),
    ),
    ModelInfo(
        "grok-build",
        "grok-build",
        reasoning_levels=list(DEFAULT_GROK_REASONING),
    ),
]


class GrokDriver(Driver):
    """Driver for the Grok Build (grok) agent CLI from xAI."""

    def __init__(self) -> None:
        self.name = "grok"
        self.display_name = "Grok Build"
        self.binary_names = ["grok"]
        self.default_model = "grok-4.6"
        self._active_proc: subprocess.Popen[Any] | None = None
        self._active_cancel: threading.Event | None = None
        self._lock = threading.Lock()

    def _candidate_paths(self) -> list[Path]:
        candidates: list[Path] = []
        which_path = shutil.which("grok")
        if which_path:
            candidates.append(Path(which_path))

        home = Path.home()
        candidates.extend(
            [
                home / ".grok" / "bin" / "grok",
                home / ".local" / "bin" / "grok",
                home / ".cargo" / "bin" / "grok",
                home / ".npm-global" / "bin" / "grok",
                Path("/usr/local/bin/grok"),
                Path("/opt/homebrew/bin/grok"),
                Path.cwd() / ".tools" / "grok" / "node_modules" / ".bin" / "grok",
            ]
        )

        if sys.platform == "win32":
            local_app_data = os.environ.get("LOCALAPPDATA")
            if local_app_data:
                candidates.append(Path(local_app_data) / "Programs" / "grok" / "grok.exe")
            app_data = os.environ.get("APPDATA")
            if app_data:
                candidates.append(Path(app_data) / "npm" / "grok.cmd")
            candidates.append(home / ".grok" / "bin" / "grok.exe")
            candidates.append(home / ".cargo" / "bin" / "grok.exe")

        seen: set[str] = set()
        unique: list[Path] = []
        for path in candidates:
            resolved = str(path.resolve()) if path.exists() else str(path)
            if resolved not in seen:
                seen.add(resolved)
                unique.append(path)
        return unique

    def detect(self, configured_path: str | None = None) -> tuple[str | None, str | None]:
        """Detect grok path and version. Configured path overrides auto-detection."""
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
        """Query available models for Grok Build."""
        return self.list_models(binary_path).items

    def list_models(
        self,
        binary_path: str,
        refresh: bool = False,
        cache_dir: Path | None = None,
    ) -> ListResult:
        """Query available models from ``grok models`` with caching and fallback."""
        c_dir = resolve_cache_dir(cache_dir)
        c_path = get_model_cache_path(c_dir)
        version = self._probe_version(binary_path)
        cache_key = make_cache_key("grok", binary_path, version, kind="models")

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
                            item.get("reasoning_levels") or DEFAULT_GROK_REASONING
                        ),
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
            if res.returncode == 0:
                lines = res.stdout.splitlines()
                parsed = []
                default_id: str | None = None
                for line in lines:
                    sline = line.strip()
                    if sline.startswith("Default model:"):
                        default_id = sline.split(":", 1)[1].strip()
                    elif sline.startswith(("* ", "- ")):
                        raw_id = sline[2:].strip()
                        is_def = False
                        if "(default)" in raw_id:
                            raw_id = raw_id.replace("(default)", "").strip()
                            is_def = True
                        if raw_id:
                            parsed.append(
                                ModelInfo(
                                    id=raw_id,
                                    name=raw_id,
                                    is_default=is_def
                                    or (raw_id == default_id)
                                    or (raw_id == self.default_model),
                                    reasoning_levels=list(DEFAULT_GROK_REASONING),
                                )
                            )

                if not parsed:
                    for line in lines:
                        sline = line.strip()
                        if not sline or sline.startswith(
                            ("You are", "Default model", "Available models")
                        ):
                            continue
                        m_id = sline.split()[0]
                        parsed.append(
                            ModelInfo(
                                id=m_id,
                                name=m_id,
                                is_default=(m_id == default_id) or (m_id == self.default_model),
                                reasoning_levels=list(DEFAULT_GROK_REASONING),
                            )
                        )

                if parsed:
                    save_cached(
                        c_path,
                        cache_key,
                        [m.to_dict() for m in parsed],
                        source="live",
                    )
                    return ListResult(items=parsed, source="live")
                err_msg = "grok models returned no models"
            else:
                err_msg = (
                    f"grok models failed with code {res.returncode}: "
                    f"{error_detail(res.stderr, limit=100)}"
                )
        except Exception as exc:
            err_msg = f"Failed to run grok models: {exc}"
            logger.debug("Failed to query models from %s: %s", binary_path, exc)

        # Fallback to stale cache
        cached, _ = load_cached(c_path, cache_key, ttl=float("inf"))
        if cached:
            items_data = cached.get("items", [])
            parsed = [
                ModelInfo(
                    id=str(item.get("id", "")),
                    name=str(item.get("name", "")),
                    description=str(item.get("description", "")),
                    is_default=bool(item.get("is_default", False)),
                    reasoning_levels=list(item.get("reasoning_levels") or DEFAULT_GROK_REASONING),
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
            items=[
                ModelInfo(
                    id=m.id,
                    name=m.name,
                    description=m.description,
                    is_default=(m.id == self.default_model),
                    reasoning_levels=list(m.reasoning_levels),
                )
                for m in DEFAULT_GROK_MODELS
            ],
            source="static",
            note=err_msg or "static fallback",
        )

    def reasoning_levels(
        self,
        binary_path: str,
        model: str | None = None,
        refresh: bool = False,
        cache_dir: Path | None = None,
    ) -> ListResult:
        """List reasoning levels supported by grok."""
        return ListResult(
            items=list(DEFAULT_GROK_REASONING),
            source="static",
            note="from the grok --reasoning-effort flag",
        )

    def _build_argv(self, binary_path: str, request: SendRequest) -> list[str]:
        argv = [binary_path, "-p", "--output-format", "streaming-json"]
        model = request.model or self.default_model
        if model:
            argv.extend(["-m", model])
        if request.reasoning:
            argv.extend(["--reasoning-effort", request.reasoning])
        if request.conversation_id:
            argv.extend(["--resume", request.conversation_id])
        if request.extra_args:
            argv.extend(request.extra_args)
        argv.extend(["--", request.prompt])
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
            target=watch_cancel, args=(proc,), name="grok-cancel-watch", daemon=True
        )
        watcher_thread.start()

        conversation_id: str | None = request.conversation_id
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

                    sid = data.get("sessionId") or data.get("session_id") or data.get("sessionID")
                    if sid and not conversation_id:
                        conversation_id = str(sid)

                    ev_type = data.get("type")
                    if ev_type == "text":
                        d = str(data.get("data") or data.get("text") or "")
                        if d:
                            accumulated_text += d
                            deltas_emitted += 1
                            yield {"event": "delta", "text": d}
                    elif ev_type in ("delta", "text_delta"):
                        d = str(data.get("data") or data.get("text") or data.get("delta") or "")
                        if d:
                            accumulated_text += d
                            deltas_emitted += 1
                            yield {"event": "delta", "text": d}
                    elif ev_type == "thought":
                        # Internal chain-of-thought, skipped from user-facing text
                        pass
                    elif ev_type == "usage":
                        if "usage" in data and isinstance(data["usage"], dict):
                            if final_usage is None:
                                final_usage = {}
                            final_usage.update(data["usage"])
                    elif ev_type == "end":
                        if sid := (
                            data.get("sessionId") or data.get("session_id") or data.get("sessionID")
                        ):
                            conversation_id = str(sid)
                        if "usage" in data and isinstance(data["usage"], dict):
                            if final_usage is None:
                                final_usage = {}
                            final_usage.update(data["usage"])
                        if "total_cost_usd" in data:
                            if final_usage is None:
                                final_usage = {}
                            final_usage["cost"] = data["total_cost_usd"]
                        if data.get("error"):
                            is_error = True
                            error_message = str(data["error"])
                        if data.get("stopReason") == "cancelled":
                            cancelled.set()
                    elif ev_type == "error":
                        is_error = True
                        status = "ERROR"
                        err_obj = data.get("message") or data.get("error")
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


GrokBuildDriver = GrokDriver
