"""Codex driver for coding agent chat.

Implements CLI discovery, model enumeration, and streaming non-interactive execution
via ``codex exec --json --skip-git-repo-check`` and ``codex exec resume``.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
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
    opened_conversation,
    prompt_word,
    read_record,
    spawn_options,
    terminate_process_tree,
)
from vector_trading.services.chat.drivers.codex_parts import (
    CodexReply,
    cached_catalog,
    codex_home,
    configured_model,
)
from vector_trading.services.chat.drivers.connection import CONNECT_LIMIT_SECONDS, ConnectionClock
from vector_trading.services.chat.drivers.usage import turn_usage
from vector_trading.services.chat.items import codex_events
from vector_trading.services.chat.modelcache import (
    get_model_cache_path,
    load_cached,
    make_cache_key,
    resolve_cache_dir,
    save_cached,
)
from vector_trading.services.chat.redact import error_detail

__all__ = ["DEFAULT_CODEX_MODELS", "DEFAULT_CODEX_REASONING", "CodexDriver"]

logger = logging.getLogger(__name__)

DEFAULT_CODEX_REASONING: list[str] = [
    "low",
    "medium",
    "high",
    "xhigh",
    "max",
    "ultra",
]

#: The model of a turn that names none, when codex's own ``config.toml`` names none either.
DEFAULT_CODEX_MODEL = "gpt-6.1-sol"

# The context windows are those of the codex model catalog (codex 0.163.0).
DEFAULT_CODEX_MODELS = [
    ModelInfo(
        DEFAULT_CODEX_MODEL,
        "GPT-6.1 Sol",
        "Latest workhorse model for coding and everyday work.",
        is_default=True,
        reasoning_levels=list(DEFAULT_CODEX_REASONING),
        context_window=500_000,
    ),
    ModelInfo(
        "gpt-6-astra",
        "GPT-6 Astra",
        "Flagship model with deep reasoning",
        reasoning_levels=list(DEFAULT_CODEX_REASONING),
        context_window=272_000,
    ),
    ModelInfo(
        "gpt-6-sol",
        "GPT-6 Sol",
        "Workhorse model",
        reasoning_levels=list(DEFAULT_CODEX_REASONING),
        context_window=272_000,
    ),
    ModelInfo(
        "gpt-6-luna",
        "GPT-6 Luna",
        "Fast and affordable model",
        reasoning_levels=list(DEFAULT_CODEX_REASONING),
        context_window=272_000,
    ),
    ModelInfo(
        "gpt-5.6-sol",
        "GPT-5.6 Sol",
        "Previous generation workhorse",
        reasoning_levels=list(DEFAULT_CODEX_REASONING),
        context_window=272_000,
    ),
    ModelInfo(
        "gpt-5.6-terra",
        "GPT-5.6 Terra",
        "Previous generation balanced",
        reasoning_levels=list(DEFAULT_CODEX_REASONING),
        context_window=272_000,
    ),
    ModelInfo(
        "gpt-5.6-luna",
        "GPT-5.6 Luna",
        "Previous generation fast",
        reasoning_levels=list(DEFAULT_CODEX_REASONING),
        context_window=272_000,
    ),
    ModelInfo(
        "gpt-5.4",
        "GPT-5.4",
        "Legacy model",
        reasoning_levels=list(DEFAULT_CODEX_REASONING),
    ),
    ModelInfo(
        "gpt-5.4-mini",
        "GPT-5.4 Mini",
        "Legacy fast model",
        reasoning_levels=list(DEFAULT_CODEX_REASONING),
    ),
    ModelInfo(
        "gpt-5.3-codex-spark",
        "GPT-5.3 Codex Spark",
        "Legacy spark model",
        reasoning_levels=list(DEFAULT_CODEX_REASONING),
    ),
]

#: The ``item`` frames of ``codex exec --json`` that carry a transcript item.
ITEM_FRAMES = frozenset(
    {"item.started", "item_started", "item.updated", "item.completed", "item_completed"}
)

#: The frames that carry a piece of a message.
DELTA_FRAMES = frozenset(
    {"item/agentMessage/delta", "agent_message_delta", "item.delta", "text_delta", "delta"}
)
#: The frames whose id is the thread this turn runs on, also when another one was asked for.
THREAD_FRAMES = frozenset({"thread.started", "session_meta"})


def _window(value: Any) -> int | None:
    """A model's ``context_window`` from the catalog: a positive whole number, else None."""
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return None


#: How the ``error`` of a codex that tries again by itself begins, and of one that cannot connect.
RETRY = "Reconnecting..."
NO_NETWORK = "Reconnecting... waiting for network"
ASSISTANT_ITEM_TYPES = frozenset({"agent_message", "AgentMessage", "assistant_text", "assistant"})
#: Attached files codex takes as ``--image``: the picture types of ``services/chat/files.py``.
_IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp"})


def _image_words(files: list[Path]) -> list[str]:
    """``--image=<path>`` for each attached picture; codex reads other files by their path.

    The ``=`` form keeps the prompt from being read as one more image, and codex splits the
    value at commas, so a path with a comma is refused.
    """
    words = []
    for path in files:
        if path.suffix.lower() not in _IMAGE_SUFFIXES:
            continue
        if "," in str(path):
            raise ConfigError(f"codex cannot take a picture whose path has a comma: {path.name}")
        words.append(f"--image={path}")
    return words


#: Said once a turn, without the CLI's text: it can hold an address or a page of HTML.
RETRY_NOTICE = "Codex got no answer from the model service and is trying again"


class CodexDriver(Driver):
    """Driver for the Codex (codex) coding agent CLI."""

    accepts_files = True

    def __init__(
        self,
        timeout: float | None = None,
        connect_limit: float = CONNECT_LIMIT_SECONDS,
        home: Path | None = None,
    ) -> None:
        self.name = "codex"
        self.display_name = "Codex"
        self.binary_names = ["codex"]
        self.timeout = timeout
        self.connect_limit = connect_limit
        #: The harness home of vth's configuration; None leaves it to ``CODEX_HOME``.
        self.home = home
        self._active_proc: subprocess.Popen[Any] | None = None
        self._active_cancel: threading.Event | None = None
        self._timed_out = False
        self._lock = threading.Lock()

    def at_home(self, home: Path | None) -> Driver:
        if home is None:
            return self
        return CodexDriver(self.timeout, self.connect_limit, home)

    @property
    def default_model(self) -> str:  # type: ignore[override]
        """The model of codex's own ``config.toml``, else the built-in default."""
        return configured_model(codex_home(self.home)) or DEFAULT_CODEX_MODEL

    def models_cache_key(self, binary_path: str, version: str | None) -> str:
        """The list depends on the settings folder too, so another folder has its own entry."""
        home = codex_home(self.home)
        kind = "models" if home == Path.home() / ".codex" else f"models@{home}"
        return make_cache_key(self.name, binary_path, version, kind=kind)

    def _candidate_paths(self) -> list[Path]:
        candidates: list[Path] = []
        which_path = shutil.which("codex")
        if which_path:
            candidates.append(Path(which_path))

        home = Path.home()
        candidates.extend(
            [
                home / ".local" / "bin" / "codex",
                home / ".cargo" / "bin" / "codex",
                home / ".npm-global" / "bin" / "codex",
                Path("/usr/local/bin/codex"),
                Path("/opt/homebrew/bin/codex"),
            ]
        )

        if sys.platform == "win32":
            local_app_data = os.environ.get("LOCALAPPDATA")
            if local_app_data:
                candidates.append(Path(local_app_data) / "Programs" / "codex" / "codex.exe")
            app_data = os.environ.get("APPDATA")
            if app_data:
                candidates.append(Path(app_data) / "npm" / "codex.cmd")
            candidates.append(home / ".cargo" / "bin" / "codex.exe")

        seen: set[str] = set()
        unique: list[Path] = []
        for path in candidates:
            resolved = str(path.resolve()) if path.exists() else str(path)
            if resolved not in seen:
                seen.add(resolved)
                unique.append(path)
        return unique

    def detect(self, configured_path: str | None = None) -> tuple[str | None, str | None]:
        """Detect codex path and version. Configured path overrides auto-detection."""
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
        except Exception as exc:
            logger.debug("Failed to probe version for %s: %s", path, exc)
            return None
        return None

    def models(self, binary_path: str) -> list[ModelInfo]:
        """List models offered by Codex (from cache or built-in list)."""
        return self.list_models(binary_path).items

    def _parse_codex_models_json(self, raw_models: list[Any]) -> list[ModelInfo]:
        parsed: list[ModelInfo] = []
        default = self.default_model
        for item in raw_models:
            if not isinstance(item, dict):
                continue
            m_id = item.get("slug") or item.get("id")
            if not m_id or not isinstance(m_id, str):
                continue
            if item.get("visibility") == "hide":
                continue
            name = item.get("display_name") or item.get("title") or m_id
            desc = item.get("description") or ""
            levels: list[str] = []
            supp = item.get("supported_reasoning_levels")
            if isinstance(supp, list):
                for r in supp:
                    if isinstance(r, dict) and r.get("effort"):
                        levels.append(str(r["effort"]))
                    elif isinstance(r, str):
                        levels.append(r)
            if not levels:
                levels = list(DEFAULT_CODEX_REASONING)
            parsed.append(
                ModelInfo(
                    id=m_id,
                    name=str(name),
                    description=str(desc),
                    is_default=(m_id == default),
                    reasoning_levels=levels,
                    context_window=_window(item.get("context_window")),
                )
            )
        return parsed

    def list_models(
        self,
        binary_path: str,
        refresh: bool = False,
        cache_dir: Path | None = None,
    ) -> ListResult:
        """List models offered by Codex with caching and fallback."""
        c_dir = resolve_cache_dir(cache_dir)
        c_path = get_model_cache_path(c_dir)
        version = self._probe_version(binary_path)
        cache_key = self.models_cache_key(binary_path, version)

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
                            item.get("reasoning_levels") or DEFAULT_CODEX_REASONING
                        ),
                        context_window=_window(item.get("context_window")),
                    )
                    for item in items_data
                    if isinstance(item, dict) and item.get("id")
                ]
                if parsed:
                    return ListResult(items=parsed, source="live", note=cached.get("note"))

        # Attempt live query: codex debug models
        err_msg: str | None = None
        try:
            res = subprocess.run(  # noqa: S603
                [binary_path, "debug", "models"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=10.0,
                check=False,
                env=None if self.home is None else {**os.environ, "CODEX_HOME": str(self.home)},
            )
            if res.returncode == 0 and res.stdout.strip():
                data = json.loads(res.stdout)
                raw_models = data.get("models")
                if isinstance(raw_models, list) and raw_models:
                    parsed = self._parse_codex_models_json(raw_models)
                    if parsed:
                        if not any(m.is_default for m in parsed):
                            parsed.insert(
                                0,
                                ModelInfo(
                                    id=self.default_model,
                                    name=self.default_model,
                                    is_default=True,
                                    reasoning_levels=list(DEFAULT_CODEX_REASONING),
                                ),
                            )
                        save_cached(
                            c_path,
                            cache_key,
                            [m.to_dict() for m in parsed],
                            source="live",
                        )
                        return ListResult(items=parsed, source="live")
            err_msg = (
                f"codex debug models failed with code {res.returncode}: "
                f"{error_detail(res.stderr, limit=100)}"
            )
        except Exception as exc:
            err_msg = f"Failed to run codex debug models: {exc}"
            logger.debug("Failed to query codex debug models from %s: %s", binary_path, exc)

        # Fallback 1: the catalog codex itself cached in its settings folder
        parsed = self._parse_codex_models_json(cached_catalog(codex_home(self.home)))
        if parsed:
            if not any(m.is_default for m in parsed):
                parsed.insert(
                    0,
                    ModelInfo(
                        id=self.default_model,
                        name=self.default_model,
                        is_default=True,
                        reasoning_levels=list(DEFAULT_CODEX_REASONING),
                    ),
                )
            return ListResult(
                items=parsed,
                source="live",
                note="from codex's own models_cache.json (offline fallback)",
            )

        # Fallback 2: check stale cache in models_cache.json
        cached, _ = load_cached(c_path, cache_key, ttl=float("inf"))
        if cached:
            items_data = cached.get("items", [])
            parsed = [
                ModelInfo(
                    id=str(item.get("id", "")),
                    name=str(item.get("name", "")),
                    description=str(item.get("description", "")),
                    is_default=bool(item.get("is_default", False)),
                    reasoning_levels=list(item.get("reasoning_levels") or DEFAULT_CODEX_REASONING),
                    context_window=_window(item.get("context_window")),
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

        # Fallback 3: static models
        default = self.default_model
        models = [
            ModelInfo(
                id=m.id,
                name=m.name,
                description=m.description,
                is_default=(m.id == default),
                reasoning_levels=list(m.reasoning_levels),
                context_window=m.context_window,
            )
            for m in DEFAULT_CODEX_MODELS
        ]
        if not any(m.is_default for m in models):
            models.insert(
                0,
                ModelInfo(
                    id=self.default_model,
                    name=self.default_model,
                    is_default=True,
                    reasoning_levels=list(DEFAULT_CODEX_REASONING),
                ),
            )
        return ListResult(items=models, source="static", note=err_msg or "static fallback")

    def reasoning_levels(
        self,
        binary_path: str,
        model: str | None = None,
        refresh: bool = False,
        cache_dir: Path | None = None,
    ) -> ListResult:
        """List reasoning levels supported by Codex, per model when known."""
        res = self.list_models(binary_path, refresh=refresh, cache_dir=cache_dir)
        target_model = model or self.default_model
        for m in res.items:
            if isinstance(m, ModelInfo) and m.id == target_model and m.reasoning_levels:
                return ListResult(
                    items=list(m.reasoning_levels),
                    source=res.source,
                    note=res.note,
                )
        return ListResult(
            items=list(DEFAULT_CODEX_REASONING),
            source=res.source,
            note=res.note or "default codex reasoning levels",
        )

    def send(self, binary_path: str, request: SendRequest) -> Iterator[dict[str, Any]]:
        """Stream reply events for a prompt via codex exec / codex exec resume."""
        model = request.model or (
            configured_model(codex_home(self.home, request.env)) or DEFAULT_CODEX_MODEL
        )
        images = _image_words(request.files)

        if request.conversation_id:
            argv = [
                binary_path,
                "exec",
                "resume",
                *images,
                "--json",
                "--skip-git-repo-check",
            ]
            if model:
                argv.extend(["-m", model])
            if request.reasoning:
                argv.extend(["-c", f'model_reasoning_effort="{request.reasoning}"'])
            if request.extra_args:
                argv.extend(request.extra_args)
            argv.extend([request.conversation_id, prompt_word(request.prompt)])
        else:
            argv = [binary_path, "exec", *images, "--json", "--skip-git-repo-check"]
            if model:
                argv.extend(["-m", model])
            if request.reasoning:
                argv.extend(["-c", f'model_reasoning_effort="{request.reasoning}"'])
            if request.extra_args:
                argv.extend(request.extra_args)
            argv.append(prompt_word(request.prompt))

        cancelled = threading.Event()
        self._timed_out = False
        stop_watcher = threading.Event()
        start_time = time.time()
        clock = ConnectionClock(self.connect_limit)

        def watch_cancel(proc: subprocess.Popen[Any]) -> None:
            cancel_file = os.environ.get("VT_CANCEL_FILE")
            while not stop_watcher.wait(0.05):
                file_cancelled = bool(cancel_file and os.path.exists(cancel_file))
                token_cancelled = bool(
                    request.cancel_token is not None
                    and getattr(request.cancel_token, "cancelled", False)
                )
                if cancelled.is_set() or file_cancelled or token_cancelled:
                    cancelled.set()
                    terminate_process_tree(proc)
                    return
                if self.timeout is not None and (time.time() - start_time) > self.timeout:
                    self._timed_out = True
                    terminate_process_tree(proc)
                    return
                if clock.ran_out():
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
            target=watch_cancel,
            args=(proc,),
            name="codex-cancel-watch",
            daemon=True,
        )
        watcher_thread.start()

        conversation_id: str | None = request.conversation_id
        reply = CodexReply()
        final_usage: dict[str, Any] | None = None
        fatal_error: str | None = None
        turn_failed_error: str | None = None
        last_retry: str | None = None
        read_any = False
        ended = False
        status = "SUCCESS"

        try:
            if proc.stdout is not None:
                for line in proc.stdout:
                    if cancelled.is_set() or self._timed_out or clock.ran_out():
                        break
                    data = read_record(line)
                    if data is None:
                        continue
                    read_any = True

                    thread_id = (
                        data.get("thread_id")
                        or data.get("conversation_id")
                        or data.get("session_id")
                    )
                    if not thread_id and isinstance(data.get("thread"), dict):
                        thread_id = data["thread"].get("id")
                    if not thread_id and isinstance(data.get("payload"), dict):
                        thread_id = data["payload"].get("thread_id") or data["payload"].get(
                            "session_id"
                        )
                    ev_type = str(data.get("type") or data.get("event") or "")
                    if thread_id and (ev_type in THREAD_FRAMES or not conversation_id):
                        named = opened_conversation(request, thread_id)
                        conversation_id = named or conversation_id

                    # Delta events
                    if ev_type in DELTA_FRAMES:
                        params = data.get("params")
                        source = params if isinstance(params, dict) else {}
                        delta = data.get("delta") or data.get("text") or source.get("delta")
                        if delta and isinstance(delta, str):
                            clock.clear()
                            named_item = data.get("item_id") or source.get("itemId") or ""
                            yield from reply.delta(delta, str(named_item))
                    elif ev_type in ITEM_FRAMES:
                        clock.clear()
                        item = data.get("item") or (
                            data.get("payload", {}).get("item")
                            if isinstance(data.get("payload"), dict)
                            else None
                        )
                        if isinstance(item, dict):
                            yield from codex_events(ev_type, item)
                            completed = ev_type in ("item.completed", "item_completed")
                            if completed and str(item.get("type")) in ASSISTANT_ITEM_TYPES:
                                text = item.get("text") or item.get("content")
                                if isinstance(text, str):
                                    yield from reply.finished(text, str(item.get("id") or ""))
                    elif ev_type in ("turn.completed", "turn_completed"):
                        reported = (
                            data.get("usage")
                            or data.get("tokenUsage")
                            or (
                                data.get("turn", {}).get("usage")
                                if isinstance(data.get("turn"), dict)
                                else None
                            )
                        )
                        if isinstance(reported, dict):
                            final_usage = reported
                        clock.clear()
                        ended = True
                        fatal_error = turn_failed_error = None
                        status = "SUCCESS"
                    elif ev_type in ("turn.failed", "turn_failed"):
                        err = data.get("error")
                        said = err.get("message") if isinstance(err, dict) else err
                        turn_failed_error = str(said or "the turn failed")
                    elif ev_type == "error":
                        msg = str(data.get("message") or "codex gave no reason")
                        if msg.startswith(RETRY):
                            if last_retry is None:
                                yield {"event": "notice", "key": "retry", "message": RETRY_NOTICE}
                            last_retry = msg
                            if msg.startswith(NO_NETWORK):
                                clock.fail(msg)
                        else:
                            fatal_error = msg
                    elif ev_type == "result":
                        res = data.get("result", {})
                        if isinstance(res, dict):
                            conv = res.get("conversation_id")
                            if conv and not conversation_id:
                                conversation_id = opened_conversation(request, conv)
                            res_text = res.get("response", "")
                            if "usage" in res and isinstance(res["usage"], dict):
                                final_usage = res["usage"]
                            if "status" in res:
                                status = str(res["status"])
                            ended = True
                            if not reply.text and res_text:
                                yield from reply.finished(str(res_text))
                    elif "response" in data and "status" in data:
                        res_text = data.get("response", "")
                        if "usage" in data and isinstance(data["usage"], dict):
                            final_usage = data["usage"]
                        status = str(data.get("status", "SUCCESS"))
                        ended = True
                        if not reply.text and res_text:
                            yield from reply.finished(str(res_text))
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

        if self._timed_out:
            raise ConfigError(f"Harness '{self.name}' timed out after {self.timeout}s")

        cancel_file = os.environ.get("VT_CANCEL_FILE")
        file_cancelled = bool(cancel_file and os.path.exists(cancel_file))
        token_cancelled = bool(
            request.cancel_token is not None and getattr(request.cancel_token, "cancelled", False)
        )
        if cancelled.is_set() or token_cancelled or file_cancelled:
            raise CancelledError("Chat send was cancelled")

        if clock.ran_out():
            raise ConfigError(clock.message(self.name))

        failure = fatal_error or turn_failed_error
        if proc.returncode != 0:
            err_output = proc.stderr.read() if proc.stderr else ""
            detail = error_detail(failure or last_retry or err_output) or "unknown error"
            raise ConfigError(f"Harness '{self.name}' exited with code {proc.returncode}: {detail}")

        # Codex can end with code 0 after a turn that failed, also when it had sent some text.
        if failure:
            raise ConfigError(f"Harness '{self.name}' failed: {error_detail(failure)}")
        if read_any and not ended and not reply.text:
            raise ConfigError(f"Harness '{self.name}' failed: codex ended without a reply")

        # ``turn.completed`` counts the whole thread, so a resumed one has the earlier turns in it.
        usage = final_usage
        if final_usage is not None and request.conversation_id is not None:
            same = conversation_id == request.conversation_id
            usage = turn_usage(final_usage, request.thread_usage if same else None)

        yield {
            "event": "result",
            "conversation_id": conversation_id,
            "response": reply.text,
            "usage": usage,
            "thread_usage": final_usage,
            "status": status,
        }

    def cancel(self) -> None:
        """Cancel the active process."""
        with self._lock:
            if self._active_cancel is not None:
                self._active_cancel.set()
            if self._active_proc is not None:
                terminate_process_tree(self._active_proc)
