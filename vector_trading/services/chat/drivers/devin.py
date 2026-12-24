"""Devin (Windsurf) driver for coding agent chat.

Implements CLI discovery, model enumeration, and streaming non-interactive print mode
via ``devin -p --respect-workspace-trust false [--model <m>] [-r <id>] -- <prompt>``.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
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
    "DEFAULT_DEVIN_MODELS",
    "DEFAULT_DEVIN_REASONING",
    "DevinDriver",
]

logger = logging.getLogger(__name__)

# Devin CLI does not expose a reasoning or thinking effort parameter.
DEFAULT_DEVIN_REASONING: list[str] = []

DEFAULT_DEVIN_MODELS = [
    ModelInfo(
        "claude-sonnet-4",
        "Claude Sonnet 4",
        "Balanced intelligence and speed for coding tasks",
        is_default=True,
        reasoning_levels=[],
    ),
    ModelInfo(
        "claude-opus-4.6",
        "Claude Opus 4.6",
        "Deep reasoning and complex architecture tasks",
        reasoning_levels=[],
    ),
    ModelInfo(
        "opus",
        "Claude Opus (alias)",
        "Alias for latest Claude Opus",
        reasoning_levels=[],
    ),
    ModelInfo(
        "codex",
        "Codex",
        "Specialized coding model",
        reasoning_levels=[],
    ),
]


class DevinDriver(Driver):
    """Driver for the Devin / Windsurf (devin) agent CLI."""

    def __init__(self) -> None:
        self.name = "devin"
        self.display_name = "Devin"
        self.binary_names = ["devin"]
        self.default_model = "claude-sonnet-4"
        self._active_proc: subprocess.Popen[Any] | None = None
        self._active_cancel: threading.Event | None = None
        self._lock = threading.Lock()

    def _candidate_paths(self) -> list[Path]:
        candidates: list[Path] = []
        which_path = shutil.which("devin")
        if which_path:
            candidates.append(Path(which_path))

        home = Path.home()
        candidates.extend(
            [
                home / ".local" / "bin" / "devin",
                home / ".cargo" / "bin" / "devin",
                home / ".npm-global" / "bin" / "devin",
                Path("/usr/local/bin/devin"),
                Path("/opt/homebrew/bin/devin"),
            ]
        )

        if sys.platform == "win32":
            local_app_data = os.environ.get("LOCALAPPDATA")
            if local_app_data:
                candidates.append(Path(local_app_data) / "Programs" / "devin" / "devin.exe")
            app_data = os.environ.get("APPDATA")
            if app_data:
                candidates.append(Path(app_data) / "npm" / "devin.cmd")
            candidates.append(home / ".cargo" / "bin" / "devin.exe")

        seen: set[str] = set()
        unique: list[Path] = []
        for path in candidates:
            resolved = str(path.resolve()) if path.exists() else str(path)
            if resolved not in seen:
                seen.add(resolved)
                unique.append(path)
        return unique

    def detect(self, configured_path: str | None = None) -> tuple[str | None, str | None]:
        """Detect devin path and version. Configured path overrides auto-detection."""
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
        """Query available models from ``devin models list``."""
        return self.list_models(binary_path).items

    def _parse_models_json(self, raw_data: Any) -> list[ModelInfo]:
        """Parse raw JSON output from ``devin models list --format json``."""
        items: list[Any]
        if isinstance(raw_data, list):
            items = raw_data
        elif isinstance(raw_data, dict):
            items = (
                raw_data.get("models")
                or raw_data.get("items")
                or raw_data.get("client_model_configs")
                or []
            )
        else:
            return []

        parsed: list[ModelInfo] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            m_id = str(item.get("model_uid") or item.get("id") or item.get("name") or "").strip()
            if not m_id:
                continue
            m_name = str(item.get("label") or item.get("name") or m_id).strip()
            desc = str(item.get("description") or "").strip()
            parsed.append(
                ModelInfo(
                    id=m_id,
                    name=m_name,
                    description=desc,
                    is_default=(m_id == self.default_model),
                    reasoning_levels=[],
                )
            )
        return parsed

    def list_models(
        self,
        binary_path: str,
        refresh: bool = False,
        cache_dir: Path | None = None,
    ) -> ListResult:
        """Query available models with caching and fallback."""
        c_dir = resolve_cache_dir(cache_dir)
        c_path = get_model_cache_path(c_dir)
        version = self._probe_version(binary_path)
        cache_key = make_cache_key("devin", binary_path, version, kind="models")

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
                        reasoning_levels=[],
                    )
                    for item in items_data
                    if isinstance(item, dict) and item.get("id")
                ]
                if parsed:
                    return ListResult(items=parsed, source="live", note=cached.get("note"))

        err_msg: str | None = None
        try:
            res = subprocess.run(  # noqa: S603
                [binary_path, "models", "list", "--format", "json"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=10.0,
                check=False,
            )
            if res.returncode == 0 and res.stdout.strip():
                try:
                    data = json.loads(res.stdout)
                    parsed = self._parse_models_json(data)
                    if parsed:
                        save_cached(
                            c_path,
                            cache_key,
                            [m.to_dict() for m in parsed],
                            source="live",
                        )
                        return ListResult(items=parsed, source="live")
                    err_msg = "devin models list returned an empty model list"
                except json.JSONDecodeError:
                    # Fallback: attempt text parsing if output was not JSON
                    lines = res.stdout.splitlines()
                    text_parsed: list[ModelInfo] = []
                    for line in lines:
                        clean = line.strip()
                        if not clean or clean.startswith(("-", "#", "Available", "Aliases")):
                            continue
                        parts = clean.split()
                        if parts:
                            m_id = parts[0]
                            text_parsed.append(
                                ModelInfo(
                                    id=m_id,
                                    name=m_id,
                                    is_default=(m_id == self.default_model),
                                    reasoning_levels=[],
                                )
                            )
                    if text_parsed:
                        save_cached(
                            c_path,
                            cache_key,
                            [m.to_dict() for m in text_parsed],
                            source="live",
                        )
                        return ListResult(items=text_parsed, source="live")
                    err_msg = "Failed to parse devin models list output"
            else:
                stderr_text = res.stderr.strip()
                stdout_text = res.stdout.strip()
                combined = stderr_text or stdout_text  # raw: only searched, never shown
                if "Not logged in" in combined or "auth login" in combined:
                    err_msg = "Devin CLI is not logged in (run 'devin auth login' to authenticate)"
                else:
                    err_msg = (
                        f"devin models list failed with code {res.returncode}: "
                        f"{error_detail(combined, limit=100)}"
                    )
        except Exception as exc:
            err_msg = f"Failed to run devin models list: {exc}"
            logger.debug("Failed to query models from %s: %s", binary_path, exc)

        # Fallback to stale cache if available
        cached, _ = load_cached(c_path, cache_key, ttl=float("inf"))
        if cached:
            items_data = cached.get("items", [])
            parsed = [
                ModelInfo(
                    id=str(item.get("id", "")),
                    name=str(item.get("name", "")),
                    description=str(item.get("description", "")),
                    is_default=bool(item.get("is_default", False)),
                    reasoning_levels=[],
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
                    reasoning_levels=[],
                )
                for m in DEFAULT_DEVIN_MODELS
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
        """List reasoning levels supported by Devin.

        Devin CLI provides no reasoning/effort knob, so an empty list is returned.
        The UI hides the reasoning picker when items is empty.
        """
        return ListResult(items=[], source="static")

    def _resolve_cwd(self) -> Path:
        """Resolve a neutral working directory for running Devin child processes.

        Devin runs in the current directory: we execute the child in its own data directory
        (or a temporary folder) so it does not read, index, or edit a user workspace project.
        """
        data_dir = Path.home() / ".local" / "share" / "devin"
        if not data_dir.exists():
            with contextlib.suppress(Exception):
                data_dir.mkdir(parents=True, exist_ok=True)
        if data_dir.is_dir():
            return data_dir
        return Path(tempfile.gettempdir())

    def _build_argv(self, binary_path: str, request: SendRequest) -> list[str]:
        argv = [binary_path, "-p", "--respect-workspace-trust", "false"]
        model = request.model or self.default_model
        if model:
            argv.extend(["--model", model])
        if request.conversation_id:
            argv.extend(["-r", request.conversation_id])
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

        cwd = request.cwd or self._resolve_cwd()
        options = spawn_options(request)
        options["cwd"] = str(cwd)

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
                **options,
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
            target=watch_cancel, args=(proc,), name="devin-cancel-watch", daemon=True
        )
        watcher_thread.start()

        start_time = time.time()
        conversation_id: str | None = request.conversation_id
        accumulated_text = ""
        deltas_emitted = 0
        final_usage: dict[str, Any] | None = None
        status = "SUCCESS"
        is_error = False
        error_message = ""

        try:
            if proc.stdout is not None:
                for raw_line in proc.stdout:
                    if cancelled.is_set():
                        break
                    line = raw_line.strip()
                    if not line:
                        continue

                    # Detect authentication prompt / login required
                    if (
                        "How would you like to log in" in line
                        or "Run `devin auth login`" in line
                        or "Run devin auth login" in line
                    ):
                        is_error = True
                        error_message = (
                            "Devin is not logged in. Run 'devin auth login' to authenticate."
                        )
                        terminate_process_tree(proc)
                        break

                    # Check for line-delimited JSON
                    try:
                        data = json.loads(line)
                    except json.JSONDecodeError:
                        data = None

                    if isinstance(data, dict):
                        # Capture session id
                        sid = data.get("session_id") or data.get("sessionID") or data.get("id")
                        if sid and not conversation_id and not str(sid).startswith("prt_"):
                            conversation_id = str(sid)

                        ev_type = data.get("type") or data.get("event")
                        if ev_type == "error":
                            is_error = True
                            err = data.get("error")
                            if isinstance(err, dict):
                                error_message = str(err.get("message") or err)
                            else:
                                error_message = str(err or "Devin execution error")

                        # Extract deltas from streaming JSON events
                        chunk: str | None = None
                        if "text" in data and isinstance(data["text"], str):
                            chunk = data["text"]
                        elif "delta" in data and isinstance(data["delta"], str):
                            chunk = data["delta"]
                        elif isinstance(data.get("part"), dict):
                            part = data["part"]
                            if part.get("type") == "text" and "text" in part:
                                chunk = str(part["text"])

                        if chunk:
                            accumulated_text += chunk
                            deltas_emitted += 1
                            yield {"event": "delta", "text": chunk}

                        # Extract usage
                        if "usage" in data and isinstance(data["usage"], dict):
                            final_usage = data["usage"]
                        elif isinstance(data.get("part"), dict) and "tokens" in data["part"]:
                            t = data["part"]["tokens"]
                            final_usage = {
                                "input_tokens": t.get("input", 0),
                                "output_tokens": t.get("output", 0),
                                "total_tokens": t.get("input", 0) + t.get("output", 0),
                            }
                    else:
                        # Plain text output line
                        # Check for session ID output patterns
                        sess_match = re.search(
                            r"(?:Session ID|Session id|Session):\s*([a-zA-Z0-9_\-]+)",
                            line,
                            re.IGNORECASE,
                        )
                        if sess_match and not conversation_id:
                            conversation_id = sess_match.group(1).strip()

                        # Emit line chunk as delta
                        chunk = line + "\n"
                        accumulated_text += chunk
                        deltas_emitted += 1
                        yield {"event": "delta", "text": chunk}

            # Collect remaining stderr and wait for exit
            stderr_out = ""
            if proc.stderr is not None:
                with contextlib.suppress(Exception):
                    stderr_out = proc.stderr.read()

            with contextlib.suppress(subprocess.TimeoutExpired):
                proc.wait(timeout=2.0)

        finally:
            stop_watcher.set()
            watcher_thread.join(timeout=1.0)
            with self._lock:
                if self._active_cancel is cancelled:
                    self._active_proc = None
                    self._active_cancel = None

        if cancelled.is_set():
            raise CancelledError("Devin execution was cancelled.")

        if is_error:
            raise ConfigError(error_detail(error_message))

        if proc.returncode is not None and proc.returncode != 0:
            combined_err = (stderr_out + "\n" + error_message).strip()
            if (
                "Not logged in" in combined_err
                or "auth login" in combined_err
                or "Login canceled" in combined_err
            ):
                raise ConfigError("Devin is not logged in. Run 'devin auth login' to authenticate.")
            raise ConfigError(
                f"Devin CLI exited with code {proc.returncode}: "
                f"{error_detail(combined_err) or 'unknown error'}"
            )

        duration = round(time.time() - start_time, 3)
        clean_response = accumulated_text.strip()

        if deltas_emitted == 0 and clean_response:
            yield {"event": "delta", "text": clean_response}

        yield {
            "event": "result",
            "conversation_id": conversation_id,
            "response": clean_response,
            "status": status,
            "duration_seconds": duration,
            "usage": final_usage,
        }

    def cancel(self) -> None:
        """Cancel an in-flight send command."""
        with self._lock:
            if self._active_cancel is not None:
                self._active_cancel.set()
            if self._active_proc is not None:
                terminate_process_tree(self._active_proc)
