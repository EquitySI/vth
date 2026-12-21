"""OpenCode (opencode) driver for coding agent chat.

Implements CLI discovery, model enumeration, and streaming non-interactive run mode
via ``opencode run --format json [-m <model>] [--session <id>] [--] <prompt>``.

A model of the harness's custom provider (Spec 29 section 2.4) runs with ``--standalone``: the
provider block goes in ``OPENCODE_CONFIG_CONTENT`` and the key in ``VT_PROVIDER_API_KEY``, both
only in the environment of that run's own private server, which ends with the run.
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
    ProviderEndpoint,
    SendRequest,
    choose_default_model,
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
from vector_trading.services.chat.redact import REDACTED, error_detail

__all__ = [
    "DEFAULT_OPENCODE_MODELS",
    "DEFAULT_OPENCODE_REASONING",
    "FALLBACK_OPENCODE_MODEL",
    "PROVIDER_CONFIG_VARIABLE",
    "PROVIDER_KEY_VARIABLE",
    "OpenCodeDriver",
    "OpencodeDriver",
    "provider_config",
]

logger = logging.getLogger(__name__)

DEFAULT_OPENCODE_REASONING: list[str] = ["low", "medium", "high"]

#: The model a chat takes when the installed ``opencode`` does not list a better one: a name its
#: ``opencode models`` lists today. The default is read from that list at run time; this constant
#: answers only when the CLI gave no list or no longer holds it.
FALLBACK_OPENCODE_MODEL = "opencode/big-pickle"


def _model(model_id: str) -> ModelInfo:
    return ModelInfo(
        model_id,
        model_id,
        is_default=(model_id == FALLBACK_OPENCODE_MODEL),
        reasoning_levels=list(DEFAULT_OPENCODE_REASONING),
    )


#: The list shown when ``opencode models`` cannot be read: names of the CLI release this was
#: written for.
DEFAULT_OPENCODE_MODELS = [
    _model("opencode/big-pickle"),
    _model("opencode/deepseek-v4.1-flash-free"),
    _model("opencode/flint-v1.1-free"),
    _model("opencode/hy4-flash-free"),
    _model("opencode/iceman-free"),
    _model("opencode/mimo-v2.6-flash-free"),
]


#: The variable opencode reads an inline configuration from.
PROVIDER_CONFIG_VARIABLE = "OPENCODE_CONFIG_CONTENT"
#: The variable that holds the provider key; the configuration names it, never its value.
PROVIDER_KEY_VARIABLE = "VT_PROVIDER_API_KEY"
#: The error types of an opencode ``retry`` event that are safe to repeat in an error.
_ERROR_TYPE = re.compile(r"[a-z][a-z0-9._-]{0,39}")


def provider_config(endpoint: ProviderEndpoint, model: str) -> str:
    """The ``OPENCODE_CONFIG_CONTENT`` of a turn on ``model`` (``<name>/<id>[#variant]``).

    One OpenAI-compatible provider named ``endpoint.name`` at ``endpoint.base_url`` that offers
    the one model id. The key is ``{env:VT_PROVIDER_API_KEY}``: opencode reads it from its own
    environment, so the value is in no file and no argument.
    """
    model_id = model.split("#", 1)[0].split("/", 1)[1]
    options: dict[str, Any] = {"baseURL": endpoint.base_url}
    if endpoint.key:
        options["apiKey"] = "{env:" + PROVIDER_KEY_VARIABLE + "}"
    block = {
        "npm": "@ai-sdk/openai-compatible",
        "name": endpoint.name,
        "options": options,
        "models": {model_id: {"name": model_id}},
    }
    return json.dumps({"provider": {endpoint.name: block}}, sort_keys=True)


def _uses_provider(request: SendRequest) -> bool:
    """True when the turn's model is one of the custom provider's (``<name>/<id>``)."""
    endpoint = request.provider
    if endpoint is None or not request.model:
        return False
    name, _, model_id = request.model.partition("/")
    return name == endpoint.name and model_id.split("#", 1)[0] != ""


class OpencodeDriver(Driver):
    """Driver for the OpenCode (opencode) agent CLI."""

    live_default = True
    accepts_provider = True

    def __init__(self) -> None:
        self.name = "opencode"
        self.display_name = "opencode"
        self.binary_names = ["opencode"]
        self.default_model = FALLBACK_OPENCODE_MODEL
        self._active_proc: subprocess.Popen[Any] | None = None
        self._active_cancel: threading.Event | None = None
        self._lock = threading.Lock()

    def prefers_model(self, model: str) -> bool:
        """The free models of the ``opencode`` provider come before the paid providers."""
        return model.startswith("opencode/")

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
        return self.list_models(binary_path).items

    def list_models(
        self,
        binary_path: str,
        refresh: bool = False,
        cache_dir: Path | None = None,
    ) -> ListResult:
        """Query available models from ``opencode models`` with caching and fallback."""
        c_dir = resolve_cache_dir(cache_dir)
        c_path = get_model_cache_path(c_dir)
        version = self._probe_version(binary_path)
        cache_key = make_cache_key("opencode", binary_path, version, kind="models")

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
                            item.get("reasoning_levels") or DEFAULT_OPENCODE_REASONING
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
                for line in lines:
                    m_id = line.strip()
                    if not m_id:
                        continue
                    parsed.append(
                        ModelInfo(
                            id=m_id,
                            name=m_id,
                            reasoning_levels=list(DEFAULT_OPENCODE_REASONING),
                        )
                    )
                if parsed:
                    live_default = choose_default_model(
                        [m.id for m in parsed], self.default_model, self.prefers_model
                    )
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
                err_msg = "opencode models returned no models"
            else:
                err_msg = (
                    f"opencode models failed with code {res.returncode}: "
                    f"{error_detail(res.stderr, limit=100)}"
                )
        except Exception as exc:
            err_msg = f"Failed to run opencode models: {exc}"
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
                    reasoning_levels=list(
                        item.get("reasoning_levels") or DEFAULT_OPENCODE_REASONING
                    ),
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
                for m in DEFAULT_OPENCODE_MODELS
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
        """List reasoning levels supported by opencode."""
        return ListResult(
            items=list(DEFAULT_OPENCODE_REASONING),
            source="static",
            note="opencode model variant suffix (#low, #medium, #high)",
        )

    def _build_argv(self, binary_path: str, request: SendRequest) -> list[str]:
        argv = [binary_path, "run", "--format", "json"]
        if _uses_provider(request):
            argv.append("--standalone")
        model = request.model or self.default_model
        if request.reasoning:
            if "#" in model:
                base_model = model.split("#")[0]
                model = f"{base_model}#{request.reasoning}"
            else:
                model = f"{model}#{request.reasoning}"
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
        cancelled = threading.Event()
        stop_watcher = threading.Event()

        def stopped() -> bool:
            cancel_file = os.environ.get("VT_CANCEL_FILE")
            return (
                cancelled.is_set()
                or bool(cancel_file and os.path.exists(cancel_file))
                or bool(
                    request.cancel_token is not None
                    and getattr(request.cancel_token, "cancelled", False)
                )
            )

        # The cancel flag is known to ``cancel`` before the model list is asked, so a Stop never
        # waits for it.
        with self._lock:
            self._active_cancel = cancelled
        endpoint = request.provider if _uses_provider(request) else None
        try:
            # The provider's own models are offered by the configuration this turn writes.
            if endpoint is not None and request.model:
                model = request.model
            else:
                model = self.resolve_model(binary_path, request.model, stopped)
        except BaseException:
            with self._lock:
                if self._active_cancel is cancelled:
                    self._active_cancel = None
            raise
        run_request = dataclasses.replace(
            request, model=model, provider=endpoint, env=self._run_env(request, endpoint, model)
        )
        argv = self._build_argv(binary_path, run_request)
        key = endpoint.key if endpoint is not None else None

        def hide(text: str) -> str:
            return text.replace(key, REDACTED) if key else text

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

        try:
            proc = subprocess.Popen(  # noqa: S603
                argv,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
                start_new_session=(sys.platform != "win32"),
                **spawn_options(run_request),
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
        unreachable: str | None = None
        seen_parts: dict[str, str] = {}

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
                                yield {"event": "delta", "text": hide(d)}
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
                                    yield {"event": "delta", "text": hide(d)}
                        elif data.get("delta"):
                            d = str(data["delta"])
                            accumulated_text += d
                            deltas_emitted += 1
                            yield {"event": "delta", "text": hide(d)}
                        elif "text" in data and data["text"] is not None:
                            d = str(data["text"])
                            accumulated_text += d
                            deltas_emitted += 1
                            yield {"event": "delta", "text": hide(d)}
                    elif ev_type in ("delta", "text_delta"):
                        d = str(data.get("text") or data.get("delta") or "")
                        if d:
                            accumulated_text += d
                            deltas_emitted += 1
                            yield {"event": "delta", "text": hide(d)}
                    elif ev_type == "stream_event":
                        ev = data.get("event")
                        if isinstance(ev, dict) and ev.get("type") == "content_block_delta":
                            delta = ev.get("delta")
                            if isinstance(delta, dict) and delta.get("type") == "text_delta":
                                d = str(delta.get("text") or "")
                                if d:
                                    accumulated_text += d
                                    deltas_emitted += 1
                                    yield {"event": "delta", "text": hide(d)}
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
                    elif ev_type == "retry" and endpoint is not None:
                        # opencode retries an unreachable provider for minutes; the turn ends
                        # at the first retry instead.
                        err_obj = data.get("error")
                        err_type = err_obj.get("type") if isinstance(err_obj, dict) else None
                        ok_type = isinstance(err_type, str) and _ERROR_TYPE.fullmatch(err_type)
                        unreachable = err_type if ok_type else "unknown"
                        terminate_process_tree(proc)
                        break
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
                if self._active_cancel is cancelled:
                    self._active_cancel = None

        proc.wait()

        if cancelled.is_set() or (
            request.cancel_token is not None and getattr(request.cancel_token, "cancelled", False)
        ):
            raise CancelledError("Chat send was cancelled")

        if unreachable is not None and endpoint is not None:
            raise ConfigError(
                f"Harness '{self.name}' failed: the provider '{endpoint.name}' did not answer at "
                f"its base URL ({unreachable})"
            )

        if proc.returncode != 0 or is_error:
            err_output = proc.stderr.read() if proc.stderr else ""
            err_detail = error_detail(hide(err_output or error_message or accumulated_text))
            msg = f"Harness '{self.name}' exited with code {proc.returncode}"
            if err_detail:
                msg = f"{msg}: {err_detail}"
            raise ConfigError(msg)

        if deltas_emitted == 0 and accumulated_text:
            yield {"event": "delta", "text": hide(accumulated_text)}

        yield {
            "event": "result",
            "conversation_id": conversation_id,
            "response": hide(accumulated_text),
            "usage": final_usage,
            "status": status,
            "model": model,
        }

    @staticmethod
    def _run_env(
        request: SendRequest, endpoint: ProviderEndpoint | None, model: str
    ) -> dict[str, str] | None:
        """The variables of the run: the request's, plus the provider block and key, if any."""
        if endpoint is None:
            return dict(request.env) if request.env is not None else None
        added = {PROVIDER_CONFIG_VARIABLE: provider_config(endpoint, model)}
        if endpoint.key:
            added[PROVIDER_KEY_VARIABLE] = endpoint.key
        return {**(request.env or {}), **added}

    def cancel(self) -> None:
        """Cancel the active process."""
        with self._lock:
            if self._active_cancel is not None:
                self._active_cancel.set()
            if self._active_proc is not None:
                terminate_process_tree(self._active_proc)


OpenCodeDriver = OpencodeDriver
