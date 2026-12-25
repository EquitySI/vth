"""oh-my-pi (omp) driver for coding agent chat.

Implements CLI discovery, model enumeration, and streaming non-interactive print mode
via ``omp -p --mode json [--model <m>] [--resume <id>] <prompt>``.
"""

from __future__ import annotations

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
    opened_conversation,
    prompt_word,
    read_record,
    spawn_options,
    terminate_process_tree,
    window_of,
)
from vector_trading.services.chat.drivers.connection import CONNECT_LIMIT_SECONDS, ConnectionClock
from vector_trading.services.chat.drivers.usage import add_usage
from vector_trading.services.chat.items import omp_events
from vector_trading.services.chat.modelcache import (
    get_model_cache_path,
    load_cached,
    make_cache_key,
    resolve_cache_dir,
    save_cached,
)
from vector_trading.services.chat.redact import error_detail

__all__ = ["DEFAULT_OMP_MODELS", "DEFAULT_OMP_REASONING", "OhMyPiDriver", "OmpDriver"]

logger = logging.getLogger(__name__)

ANSI_ESCAPE = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")

DEFAULT_OMP_REASONING: list[str] = [
    "off",
    "minimal",
    "low",
    "medium",
    "high",
    "xhigh",
    "max",
    "auto",
]

DEFAULT_OMP_MODELS = [
    ModelInfo(
        "gemini-2.5-flash",
        "Gemini 2.5 Flash",
        is_default=True,
        reasoning_levels=list(DEFAULT_OMP_REASONING),
    ),
    ModelInfo(
        "gemini-2.5-pro",
        "Gemini 2.5 Pro",
        reasoning_levels=list(DEFAULT_OMP_REASONING),
    ),
    ModelInfo(
        "claude-sonnet-4-6",
        "Claude Sonnet 4.6 (Thinking)",
        reasoning_levels=list(DEFAULT_OMP_REASONING),
    ),
    ModelInfo(
        "claude-opus-4-6-thinking",
        "Claude Opus 4.6 (Thinking)",
        reasoning_levels=list(DEFAULT_OMP_REASONING),
    ),
    ModelInfo(
        "gpt-5.2",
        "GPT-5.2",
        reasoning_levels=list(DEFAULT_OMP_REASONING),
    ),
    ModelInfo(
        "gpt-4o",
        "GPT-4o",
        reasoning_levels=list(DEFAULT_OMP_REASONING),
    ),
    ModelInfo(
        "gpt-4o-mini",
        "GPT-4o Mini",
        reasoning_levels=list(DEFAULT_OMP_REASONING),
    ),
]


#: The seconds ``omp models`` may take: a first call in a cold container needed ten.
LIST_TIMEOUT_SECONDS = 20.0
#: How omp's own retry names a service it cannot connect to.
CONNECTION_FAILURES = ("Couldn't connect to", "No internet connection")
#: Said once a turn, without the CLI's text: it can hold an address.
RETRY_NOTICE = "oh-my-pi got no answer from the model service and is trying again"


def _levels(item: dict[str, Any]) -> list[str]:
    """The thinking levels ``omp models`` gives for a model; every level when it names none."""
    if item.get("reasoning") is False:
        return []
    named = item.get("thinking")
    if not isinstance(named, list):
        return list(DEFAULT_OMP_REASONING)
    return [level for level in named if isinstance(level, str) and level]


def _cached_models(entry: dict[str, Any]) -> list[ModelInfo]:
    """The models of an entry of ``models_cache.json``."""
    return [
        ModelInfo(
            id=str(item.get("id", "")),
            name=str(item.get("name", "")),
            description=str(item.get("description", "")),
            is_default=bool(item.get("is_default", False)),
            reasoning_levels=list(item.get("reasoning_levels", DEFAULT_OMP_REASONING)),
            context_window=window_of(item.get("context_window")),
        )
        for item in entry.get("items", [])
        if isinstance(item, dict) and item.get("id")
    ]


def _text_of(message: dict[str, Any]) -> str:
    content = message.get("content")
    return "".join(
        str(block["text"])
        for block in (content if isinstance(content, list) else [])
        if isinstance(block, dict) and block.get("type") == "text" and block.get("text")
    )


class OmpDriver(Driver):
    """Driver for the oh-my-pi (omp) coding agent CLI."""

    def __init__(self, connect_limit: float = CONNECT_LIMIT_SECONDS) -> None:
        self.name = "omp"
        self.display_name = "oh-my-pi"
        self.binary_names = ["omp"]
        self.default_model = "gemini-2.5-flash"
        self.connect_limit = connect_limit
        self._active_proc: subprocess.Popen[Any] | None = None
        self._active_cancel: threading.Event | None = None
        self._lock = threading.Lock()

    def _candidate_paths(self) -> list[Path]:
        candidates: list[Path] = []
        which_path = shutil.which("omp")
        if which_path:
            candidates.append(Path(which_path))

        home = Path.home()
        candidates.extend(
            [
                home / ".local" / "bin" / "omp",
                home / ".cargo" / "bin" / "omp",
                home / ".npm-global" / "bin" / "omp",
                Path("/usr/local/bin/omp"),
                Path("/opt/homebrew/bin/omp"),
            ]
        )

        if sys.platform == "win32":
            local_app_data = os.environ.get("LOCALAPPDATA")
            if local_app_data:
                candidates.append(Path(local_app_data) / "Programs" / "omp" / "omp.exe")
            app_data = os.environ.get("APPDATA")
            if app_data:
                candidates.append(Path(app_data) / "npm" / "omp.cmd")
            candidates.append(home / ".cargo" / "bin" / "omp.exe")

        seen: set[str] = set()
        unique: list[Path] = []
        for path in candidates:
            resolved = str(path.resolve()) if path.exists() else str(path)
            if resolved not in seen:
                seen.add(resolved)
                unique.append(path)
        return unique

    def detect(self, configured_path: str | None = None) -> tuple[str | None, str | None]:
        """Detect omp path and version. Configured path overrides auto-detection."""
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
        """Query available models from ``omp models --json``."""
        return self.list_models(binary_path).items

    def list_models(
        self,
        binary_path: str,
        refresh: bool = False,
        cache_dir: Path | None = None,
    ) -> ListResult:
        """Query available models from ``omp models --json`` with caching and fallback."""
        c_dir = resolve_cache_dir(cache_dir)
        c_path = get_model_cache_path(c_dir)
        version = self._probe_version(binary_path)
        cache_key = make_cache_key("omp", binary_path, version, kind="models")

        if not refresh:
            cached, is_stale = load_cached(c_path, cache_key)
            if cached and not is_stale:
                parsed = _cached_models(cached)
                if parsed:
                    return ListResult(items=parsed, source="live", note=cached.get("note"))

        err_msg: str | None = None
        try:
            res = subprocess.run(  # noqa: S603
                [binary_path, "models", "--json"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=LIST_TIMEOUT_SECONDS,
                check=False,
            )
            if res.returncode == 0 and res.stdout.strip():
                data = json.loads(res.stdout)
                if isinstance(data, dict):
                    items = data.get("models")
                    if isinstance(items, list) and items:
                        parsed = []
                        for item in items:
                            if not isinstance(item, dict):
                                continue
                            m_id = str(
                                item.get("selector") or item.get("id") or item.get("name") or ""
                            ).strip()
                            if not m_id:
                                continue
                            m_name = str(item.get("name") or m_id).strip()
                            desc = str(item.get("description") or "").strip()
                            parsed.append(
                                ModelInfo(
                                    id=m_id,
                                    name=m_name,
                                    description=desc,
                                    is_default=(m_id == self.default_model),
                                    reasoning_levels=_levels(item),
                                    context_window=window_of(item.get("contextWindow")),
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
                        err_msg = "omp models returned an empty model list"
                    else:
                        err_msg = "omp models returned no models (no API keys configured)"
            else:
                err_msg = (
                    f"omp models failed with code {res.returncode}: "
                    f"{error_detail(res.stderr, limit=100)}"
                )
        except Exception as exc:
            err_msg = f"Failed to run omp models: {exc}"
            logger.debug("Failed to query models from %s: %s", binary_path, exc)

        # Fallback to stale cache
        cached, _ = load_cached(c_path, cache_key, ttl=float("inf"))
        if cached:
            parsed = _cached_models(cached)
            if parsed:
                return ListResult(
                    items=parsed,
                    source="live",
                    note=f"cached, refresh failed: {err_msg}",
                )

        return ListResult(
            items=list(DEFAULT_OMP_MODELS),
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
        """The levels of ``model`` when omp lists it, else those of the ``--thinking`` flag."""
        if model:
            listed = self.list_models(binary_path, refresh=refresh, cache_dir=cache_dir)
            for known in listed.items:
                if known.id == model and listed.source == "live":
                    return ListResult(list(known.reasoning_levels), "live", listed.note)
        return ListResult(
            items=list(DEFAULT_OMP_REASONING),
            source="static",
            note="from omp --thinking CLI flag",
        )

    def send(self, binary_path: str, request: SendRequest) -> Iterator[dict[str, Any]]:
        """Stream reply events for a prompt."""
        argv = [binary_path, "-p", "--mode", "json"]
        model = request.model or self.default_model
        if model:
            argv.extend(["--model", model])
        if request.reasoning:
            argv.extend([f"--thinking={request.reasoning}"])
        if request.conversation_id:
            argv.extend(["--resume", request.conversation_id])
        if request.extra_args:
            argv.extend(request.extra_args)
        argv.append(prompt_word(request.prompt))

        cancelled = threading.Event()
        stop_watcher = threading.Event()
        cancel_file = os.environ.get("VT_CANCEL_FILE")
        clock = ConnectionClock(self.connect_limit)

        def watch_cancel(proc: subprocess.Popen[Any]) -> None:
            while not stop_watcher.wait(0.05):
                file_cancelled = bool(cancel_file and os.path.exists(cancel_file))
                token_cancelled = request.cancel_token is not None and getattr(
                    request.cancel_token, "cancelled", False
                )
                if cancelled.is_set() or file_cancelled or token_cancelled:
                    cancelled.set()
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
            target=watch_cancel, args=(proc,), name="omp-cancel-watch", daemon=True
        )
        watcher_thread.start()

        conversation_id: str | None = request.conversation_id
        accumulated_text = ""
        deltas_emitted = 0
        final_usage: dict[str, Any] | None = None
        status = "SUCCESS"
        error_message: str | None = None
        #: Why the last message of the model failed; None after a good one.
        failed: str | None = None
        retried = read_any = ended = False
        #: The assistant message that ``turn_end`` repeats was read already.
        counted = False
        agents: set[str] = set()

        try:
            if proc.stdout is not None:
                for line in proc.stdout:
                    if cancelled.is_set() or clock.ran_out():
                        break
                    data = read_record(line)
                    if data is None:
                        continue
                    read_any = True

                    if data.get("type") == "session":
                        named = opened_conversation(request, data.get("id"))
                        conversation_id = named or conversation_id
                    elif "conversation_id" in data and not conversation_id:
                        conversation_id = opened_conversation(request, data["conversation_id"])

                    ev_type = data.get("type") or data.get("event")
                    yield from omp_events(data, agents)
                    if ev_type == "auto_retry_start":
                        reason = str(data.get("errorMessage") or "")
                        if any(words in reason for words in CONNECTION_FAILURES):
                            clock.fail(reason)
                        else:
                            clock.clear()  # the service answered, if only with a refusal
                        if not retried:
                            retried = True
                            yield {"event": "notice", "key": "retry", "message": RETRY_NOTICE}
                    elif ev_type == "auto_retry_end":
                        if data.get("success") is False:
                            failed = failed or str(data.get("finalError") or "omp gave up")
                    elif ev_type == "message_update":
                        clock.clear()
                        ame = data.get("assistantMessageEvent")
                        delta_text: str | None = None
                        if isinstance(ame, dict) and ame.get("type") == "text_delta":
                            val = ame.get("delta")
                            if isinstance(val, str):
                                delta_text = val
                        elif isinstance(data.get("delta"), str):
                            delta_text = str(data["delta"])
                        elif isinstance(data.get("text_delta"), str):
                            delta_text = str(data["text_delta"])

                        if delta_text:
                            accumulated_text += delta_text
                            deltas_emitted += 1
                            yield {"event": "delta", "text": delta_text}

                    elif ev_type in ("turn_end", "message_end"):
                        msg = data.get("message")
                        repeated = ev_type == "turn_end" and counted
                        counted = ev_type == "message_end" and counted
                        if (
                            not repeated
                            and isinstance(msg, dict)
                            and msg.get("role") == "assistant"
                        ):
                            counted = ev_type == "message_end"
                            ended = True
                            final_usage = add_usage(final_usage, msg.get("usage"))
                            stop = msg.get("stopReason")
                            if stop in ("error", "aborted"):
                                failed = str(
                                    msg.get("errorMessage") or f"omp stopped the reply ({stop})"
                                )
                            else:
                                failed = None
                                clock.clear()
                            if not accumulated_text:
                                accumulated_text = _text_of(msg)

                    elif ev_type == "result":
                        ended = True
                        res = data.get("result", {})
                        if isinstance(res, dict):
                            conv = res.get("conversation_id")
                            if conv:
                                named = opened_conversation(request, conv)
                                conversation_id = named or conversation_id
                            res_text = res.get("response", "")
                            if "usage" in res and isinstance(res["usage"], dict):
                                final_usage = res["usage"]
                            if "status" in res:
                                status = str(res["status"])
                            if not accumulated_text and res_text:
                                accumulated_text = str(res_text)
                                deltas_emitted += 1
                                yield {"event": "delta", "text": str(res_text)}
                    elif data.get("errorMessage"):
                        error_message = str(data["errorMessage"])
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

        if clock.ran_out():
            raise ConfigError(clock.message(self.name))

        if proc.returncode != 0:
            detail = error_detail(proc.stderr.read() if proc.stderr else "")
            shown = error_detail(failed or error_message or "")
            if shown and shown not in detail:
                detail = f"{detail} ({shown})" if detail else shown
            raise ConfigError(f"Harness '{self.name}' exited with code {proc.returncode}: {detail}")

        # omp can end with code 0 after a message that failed, also when it had sent some text.
        failed = failed or (None if accumulated_text else error_message)
        if failed is None and read_any and not ended and not accumulated_text:
            failed = "omp ended without a reply"
        if failed is not None:
            raise ConfigError(f"Harness '{self.name}' error: {error_detail(failed)}")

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


OhMyPiDriver = OmpDriver
