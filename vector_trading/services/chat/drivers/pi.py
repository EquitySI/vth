"""pi coding agent driver for chat (Spec 29).

One ``pi`` process runs one turn: ``pi --mode json [--model <m>] [--thinking <level>]
[--session <id>] [extra...] -- <prompt>``. pi writes a session header and then one JSON object per
line (its ``docs/json.md``); this driver maps those records to the chat events ``delta`` and
``result``. pi's models come from ``pi --offline --list-models``. vth never signs pi in and never
runs a login or status command: a signed-out pi fails its turn, and the error text shows pi's own
sign-in sentence and the command that fixes it, and no secret.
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

__all__ = [
    "PI_REASONING",
    "PiDriver",
    "clean_cli_text",
    "parse_model_table",
    "session_id_ok",
    "sign_in_message",
]

logger = logging.getLogger(__name__)

#: The thinking levels ``pi --thinking`` accepts (pi 1.8.0).
PI_REASONING: list[str] = ["off", "minimal", "low", "medium", "high", "xhigh", "max"]

_VERSION = re.compile(r"\d+\.\d+\.\d+(?:[-+.][0-9A-Za-z.-]+)?")
#: pi reads ``/``, ``\`` or ``.jsonl`` in a ``--session`` value as a path to a session file.
_SESSION_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")
_PROVIDER_ID = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
_STDERR_KEEP = 64 * 1024
_LIST_TIMEOUT_SECONDS = 10.0
_VERSION_TIMEOUT_SECONDS = 2.0
_DETAIL_LIMIT = 300

_OTHER_FOLDER = (
    "this chat's pi session belongs to another folder; send from that folder or start a new chat"
)
_NO_REPLY = "pi ended without a reply"
_BAD_SESSION = "this chat's pi session id is not valid; start a new chat"
_SIGN_IN_COMMAND = "Sign pi in on this PC: pi auth login {provider}"

# -- text a person can be shown ----------------------------------------------------------------

_ANSI = re.compile(
    r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"  # an operating system command (a window title)
    r"|\x1b\[[0-?]*[ -/]*[@-~]"  # a control sequence (colours, cursor)
    r"|\x1b[@-Z\\-_]"  # any other two-character escape
)
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
#: ``access_token=...``, ``"api_key": "..."``, ``Authorization: Bearer ...``: the value is secret.
_KEY_VALUE = re.compile(
    r"""([\w.-]*(?:token|secret|password|api_key|authorization)[\w.-]*["']?\s*[:=]\s*)"""
    r"""((?:Bearer\s+)?(?:"[^"]*"|'[^']*'|[^\s,;}\]"']+))""",
    re.IGNORECASE,
)
_BEARER = re.compile(r"\bBearer\s+\S+", re.IGNORECASE)
_PREFIXED = re.compile(r"\b(?:eyJ|sk-|ghp_|github_pat_|xox|AKIA)[\w.+/=-]*")
_LONG_RUN = re.compile(r"[A-Za-z0-9+/=_-]{40,}")
_REDACTED = "[redacted]"


def _redact(text: str) -> str:
    text = _KEY_VALUE.sub(lambda m: m.group(1) + _REDACTED, text)
    text = _BEARER.sub(f"Bearer {_REDACTED}", text)
    text = _PREFIXED.sub(_REDACTED, text)
    return _LONG_RUN.sub(_REDACTED, text)


def clean_cli_text(text: str, limit: int = _DETAIL_LIMIT) -> str:
    """The first real line of a CLI's text, safe to show a person.

    The first line that is not empty and does not start with ``Warning:``, without ANSI codes,
    with every token-shaped word replaced by ``[redacted]``, cut to ``limit`` characters. The cut
    comes after the redaction, so a secret is never cut in half and left.
    """
    plain = _ANSI.sub("", text)
    for raw in plain.split("\n"):
        candidate = _CONTROL.sub("", raw).strip()
        if candidate and not candidate.startswith("Warning:"):
            return _redact(candidate)[:limit]
    return ""


# pi's own sign-in sentences in the order they are tried: (pattern, shown sentence, has provider).
_SIGN_IN_SENTENCES: tuple[tuple[re.Pattern[str], str, bool], ...] = (
    (re.compile(r"OAuth refresh failed for ([^\s:,;\"']+)"), "OAuth refresh failed for {p}", True),
    (
        re.compile(r'Authentication failed for "([^"\n]*)"'),
        'Authentication failed for "{p}"',
        True,
    ),
    (re.compile(r"No API key found for (\S+?)\.(?=\s|$)"), "No API key found for {p}", True),
    (
        re.compile(r"No API key found for the selected model\."),
        "No API key found for the selected model",
        False,
    ),
    (re.compile(r"No models available\."), "No models available", False),
    (re.compile(r"No model selected\."), "No model selected", False),
)
_SIGN_IN_CODE = re.compile(
    r"invalid_refresh_token|invalid_grant|refresh_token_expired|refresh_token_reused"
    r"|refresh_token_invalidated|token_expired|unauthorized",
    re.IGNORECASE,
)
_SIGN_IN_STATUS = re.compile(r"\b(?:400|401|403)\b")


def sign_in_message(text: str) -> str | None:
    """pi's sign-in sentence in ``text``, as a vth sentence, or None when there is none.

    The result holds only pi's sentence, a known error code from the rest of the text when there
    is one, and the command that signs pi in. Nothing else of ``text`` is copied, so a token in
    the cause of the error cannot reach a person. A provider id is shown only when it is
    well formed.
    """
    for pattern, sentence, takes_provider in _SIGN_IN_SENTENCES:
        match = pattern.search(text)
        if match is None:
            continue
        provider = match.group(1).rstrip(".") if takes_provider else ""
        shown = provider if _PROVIDER_ID.fullmatch(provider) else "<provider>"
        message = sentence.format(p=shown)
        code = _SIGN_IN_CODE.search(text) or _SIGN_IN_STATUS.search(text)
        if code is not None:
            message += f" ({code.group(0).lower()})"
        return f"{message}. {_SIGN_IN_COMMAND.format(provider=shown)}"
    return None


def session_id_ok(value: str) -> bool:
    """True when ``value`` is safe as a ``--session`` value: an id, never a path to a file."""
    return _SESSION_ID.fullmatch(value) is not None


def _detail(text: str) -> str:
    """The detail of an error text a person is shown: the sign-in sentence, else its first line."""
    return sign_in_message(text) or clean_cli_text(text)


# -- the model table ---------------------------------------------------------------------------

_TABLE_HEAD = ["provider", "model", "context", "max-out", "thinking", "images"]


def parse_model_table(text: str) -> list[ModelInfo]:
    """The models of ``pi --list-models`` output.

    pi pads every column to its widest value, so a row is cut at the column starts of the header
    line (``provider model context max-out thinking images``). Output without that header gives
    an empty list.
    """
    lines = [raw.rstrip("\r") for raw in text.split("\n")]
    head = next((i for i, ln in enumerate(lines) if ln.split() == _TABLE_HEAD), None)
    if head is None:
        return []
    starts = [m.start() for m in re.finditer(r"\S+", lines[head])]
    models: list[ModelInfo] = []
    for row in lines[head + 1 :]:
        if not row.strip():
            continue
        bounds = [*starts, len(row)]
        cells = [row[bounds[i] : bounds[i + 1]].strip() for i in range(len(starts))]
        provider, model, context, max_out, thinking, _images = cells
        if not provider or not model or " " in provider or " " in model:
            continue
        models.append(
            ModelInfo(
                id=f"{provider}/{model}",
                name=model,
                description=f"{provider}, context {context}, max output {max_out}",
                is_default=False,
                reasoning_levels=list(PI_REASONING) if thinking == "yes" else [],
            )
        )
    return models


def _models_from_cache(entry: dict[str, Any]) -> list[ModelInfo]:
    items = entry.get("items", [])
    return [
        ModelInfo(
            id=str(item.get("id", "")),
            name=str(item.get("name", "")),
            description=str(item.get("description", "")),
            is_default=bool(item.get("is_default", False)),
            reasoning_levels=list(item.get("reasoning_levels") or []),
        )
        for item in items
        if isinstance(item, dict) and item.get("id")
    ]


# -- usage -------------------------------------------------------------------------------------


def _number(value: Any) -> int | float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return 0
    return value


class _Usage:
    """The usage of every assistant message of one turn, added up under vth's key names."""

    def __init__(self) -> None:
        self.seen = False
        self.input = 0
        self.output = 0
        self.cache_read = 0
        self.cache_write = 0
        self.total = 0
        self.cost = 0.0
        self.reasoning: int | None = None

    def add(self, usage: Any) -> None:
        if not isinstance(usage, dict):
            return
        self.seen = True
        self.input += int(_number(usage.get("input")))
        self.output += int(_number(usage.get("output")))
        self.cache_read += int(_number(usage.get("cacheRead")))
        self.cache_write += int(_number(usage.get("cacheWrite")))
        self.total += int(_number(usage.get("totalTokens")))
        cost = usage.get("cost")
        if isinstance(cost, dict):
            self.cost += float(_number(cost.get("total")))
        if "reasoning" in usage:
            self.reasoning = (self.reasoning or 0) + int(_number(usage["reasoning"]))

    def to_dict(self) -> dict[str, Any] | None:
        if not self.seen:
            return None
        usage: dict[str, Any] = {
            "input_tokens": self.input,
            "output_tokens": self.output,
            "cache_read_tokens": self.cache_read,
            "cache_write_tokens": self.cache_write,
            "total_tokens": self.total,
            "total_cost_usd": round(self.cost, 12),
        }
        if self.reasoning is not None:
            usage["reasoning_tokens"] = self.reasoning
        return usage


def _text_of(message: dict[str, Any]) -> str:
    content = message.get("content")
    if not isinstance(content, list):
        return ""
    return "".join(
        str(block["text"])
        for block in content
        if isinstance(block, dict) and block.get("type") == "text" and block.get("text")
    )


def _pi_prompt_word(prompt: str) -> str:
    """The prompt as pi's last word: pi reads a word that starts with ``@`` as a file, even
    after ``--``, so one newline goes in front of it."""
    return "\n" + prompt if prompt.startswith("@") else prompt


class PiDriver(Driver):
    """Driver for the pi coding agent CLI."""

    instruction_file = "AGENTS.md"

    def __init__(self) -> None:
        self.name = "pi"
        self.display_name = "pi"
        self.binary_names = ["pi"]
        # pi's models depend on the person's sign-ins, so vth names none as the default.
        self.default_model = ""
        self._active_proc: subprocess.Popen[bytes] | None = None
        self._active_cancel: threading.Event | None = None
        self._lock = threading.Lock()

    # -- detection -----------------------------------------------------------------------------

    def _candidate_paths(self) -> list[Path]:
        candidates: list[Path] = []
        which_path = shutil.which("pi")
        if which_path:
            candidates.append(Path(which_path))

        home = Path.home()
        candidates.extend(
            [
                home / ".local" / "bin" / "pi",
                home / ".cargo" / "bin" / "pi",
                home / ".npm-global" / "bin" / "pi",
                Path("/usr/local/bin/pi"),
                Path("/opt/homebrew/bin/pi"),
            ]
        )

        if sys.platform == "win32":
            local_app_data = os.environ.get("LOCALAPPDATA")
            if local_app_data:
                candidates.append(Path(local_app_data) / "Programs" / "pi" / "pi.exe")
            app_data = os.environ.get("APPDATA")
            if app_data:
                candidates.append(Path(app_data) / "npm" / "pi.cmd")
            candidates.append(home / ".cargo" / "bin" / "pi.exe")

        seen: set[str] = set()
        unique: list[Path] = []
        for path in candidates:
            resolved = str(path.resolve()) if path.exists() else str(path)
            if resolved not in seen:
                seen.add(resolved)
                unique.append(path)
        return unique

    def detect(self, configured_path: str | None = None) -> tuple[str | None, str | None]:
        """Detect pi's path and version. A configured path overrides auto-detection."""
        if configured_path:
            p = Path(configured_path).resolve()
            if p.is_file() and os.access(p, os.X_OK):
                version = self._probe_version(str(p))
                if version is not None:
                    return (str(p), version)
            return (None, None)

        for candidate in self._candidate_paths():
            if candidate.is_file() and os.access(candidate, os.X_OK):
                version = self._probe_version(str(candidate))
                if version is not None:
                    return (str(candidate.resolve()), version)
        return (None, None)

    def _probe_version(self, path: str) -> str | None:
        """The version ``pi --version`` prints, or None for anything that is not a bare version.

        A program that only happens to be called ``pi`` prints something else.
        """
        try:
            res = subprocess.run(  # noqa: S603
                [path, "--version"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                errors="replace",
                timeout=_VERSION_TIMEOUT_SECONDS,
                check=False,
            )
        except Exception:
            return None
        if res.returncode != 0:
            return None
        lines = res.stdout.strip().splitlines()
        first = lines[0].strip() if lines else ""
        return first if _VERSION.fullmatch(first) else None

    # -- models --------------------------------------------------------------------------------

    def models(self, binary_path: str) -> list[ModelInfo]:
        """The models ``pi --offline --list-models`` prints."""
        return list(self.list_models(binary_path).items)

    def list_models(
        self,
        binary_path: str,
        refresh: bool = False,
        cache_dir: Path | None = None,
    ) -> ListResult:
        """pi's models: the cache while it is fresh, else ``pi --offline --list-models``.

        ``--offline`` keeps the call from installing or downloading anything. A failed call uses
        the stale cache entry with a note, else gives an empty ``static`` list; no model is ever
        invented.
        """
        c_path = get_model_cache_path(resolve_cache_dir(cache_dir))
        cache_key = make_cache_key("pi", binary_path, self._probe_version(binary_path))

        if not refresh:
            cached, is_stale = load_cached(c_path, cache_key)
            if cached and not is_stale:
                items = _models_from_cache(cached)
                if items:
                    return ListResult(items=items, source="live", note=cached.get("note"))

        try:
            res = subprocess.run(  # noqa: S603
                [binary_path, "--offline", "--list-models"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                errors="replace",
                timeout=_LIST_TIMEOUT_SECONDS,
                check=False,
            )
        except Exception as exc:
            logger.debug("Failed to list the models of %s: %s", binary_path, exc)
            err = clean_cli_text(str(exc)) or "pi --list-models failed"
        else:
            if res.returncode != 0:
                err = _detail(res.stderr) or f"pi --list-models exited with code {res.returncode}"
            else:
                parsed = parse_model_table(res.stdout)
                if parsed:
                    save_cached(c_path, cache_key, [m.to_dict() for m in parsed], source="live")
                    return ListResult(items=parsed, source="live")
                if "No models available." in res.stdout:
                    # Nothing is signed in: an answer for now, never kept.
                    return ListResult(items=[], source="live", note=sign_in_message(res.stdout))
                err = "pi printed no model table"

        cached, _ = load_cached(c_path, cache_key, ttl=float("inf"))
        if cached:
            items = _models_from_cache(cached)
            if items:
                return ListResult(items=items, source="live", note=f"cached, refresh failed: {err}")
        return ListResult(items=[], source="static", note=err)

    def reasoning_levels(
        self,
        binary_path: str,
        model: str | None = None,
        refresh: bool = False,
        cache_dir: Path | None = None,
    ) -> ListResult:
        """pi's thinking levels, none for a listed model that pi lists without thinking."""
        if model:
            listed = self.list_models(binary_path, refresh=refresh, cache_dir=cache_dir).items
            matches = [m for m in listed if model in (m.id, m.name)]
            if matches and not any(m.reasoning_levels for m in matches):
                return ListResult(
                    items=[], source="static", note=f"pi lists no thinking for {model}"
                )
        return ListResult(
            items=list(PI_REASONING), source="static", note="from the pi --thinking option"
        )

    # -- a turn --------------------------------------------------------------------------------

    def send(self, binary_path: str, request: SendRequest) -> Iterator[dict[str, Any]]:
        """Stream reply events for a prompt: ``delta`` events and one ``result``."""
        if request.reasoning and request.reasoning not in PI_REASONING:
            raise ConfigError(
                f"Harness 'pi' error: reasoning level '{request.reasoning}' is not one of "
                f"{', '.join(PI_REASONING)}"
            )
        if request.conversation_id and not session_id_ok(request.conversation_id):
            raise ConfigError(f"Harness 'pi' error: {_BAD_SESSION}")

        argv = [binary_path, "--mode", "json"]
        if request.model:
            argv.extend(["--model", request.model])
        if request.reasoning:
            argv.extend(["--thinking", request.reasoning])
        if request.conversation_id:
            argv.extend(["--session", request.conversation_id])
        argv.extend(request.extra_args)
        argv.extend(["--", _pi_prompt_word(request.prompt)])

        cancelled = threading.Event()
        stop_watcher = threading.Event()
        cancel_file = os.environ.get("VT_CANCEL_FILE")

        def watch_cancel(proc: subprocess.Popen[bytes]) -> None:
            while not stop_watcher.wait(0.05):
                file_cancelled = bool(cancel_file and os.path.exists(cancel_file))
                token_cancelled = request.cancel_token is not None and getattr(
                    request.cancel_token, "cancelled", False
                )
                if cancelled.is_set() or file_cancelled or token_cancelled:
                    cancelled.set()
                    terminate_process_tree(proc)
                    return

        try:
            proc = subprocess.Popen(  # noqa: S603
                argv,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=(sys.platform != "win32"),
                **spawn_options(request),
            )
        except Exception as exc:
            raise ConfigError(f"Failed to start harness '{binary_path}': {exc}") from exc

        with self._lock:
            self._active_proc = proc
            self._active_cancel = cancelled

        stderr_chunks: list[bytes] = []

        def drain_stderr() -> None:
            """Read stderr to its end so a full pipe never stalls pi; keep only its start."""
            if proc.stderr is None:
                return
            kept = 0
            while True:
                data = proc.stderr.read1(65536)  # type: ignore[attr-defined]
                if not data:
                    return
                if kept < _STDERR_KEEP:
                    chunk = data[: _STDERR_KEEP - kept]
                    stderr_chunks.append(chunk)
                    kept += len(chunk)

        watcher = threading.Thread(
            target=watch_cancel, args=(proc,), name="pi-cancel-watch", daemon=True
        )
        stderr_reader = threading.Thread(target=drain_stderr, name="pi-stderr", daemon=True)
        watcher.start()
        stderr_reader.start()

        conversation_id: str | None = request.conversation_id
        parts: list[str] = []
        usage = _Usage()
        prior_text = False  # an earlier assistant message of this turn gave text
        streamed = False  # the assistant message in progress has streamed a delta
        last_assistant: dict[str, Any] | None = None

        def text_events(text: str) -> Iterator[dict[str, Any]]:
            """The delta events of ``text``, after a blank line when an earlier message had text."""
            nonlocal streamed
            if prior_text and not streamed:
                parts.append("\n\n")
                yield {"event": "delta", "text": "\n\n"}
            streamed = True
            parts.append(text)
            yield {"event": "delta", "text": text}

        try:
            if proc.stdout is not None:
                for raw in proc.stdout:
                    if cancelled.is_set():
                        break
                    # Lines end at LF only: pi writes U+2028 and U+2029 inside strings.
                    raw = raw.removesuffix(b"\n").removesuffix(b"\r")
                    try:
                        data = json.loads(raw.decode("utf-8", errors="replace"))
                    except ValueError:
                        continue
                    if not isinstance(data, dict):
                        continue
                    kind = data.get("type")

                    if kind == "session":
                        header_id = data.get("id")
                        conversation_id = (
                            header_id
                            if isinstance(header_id, str) and session_id_ok(header_id)
                            else None
                        )
                    elif kind == "message_start":
                        message = data.get("message")
                        if (
                            isinstance(message, dict)
                            and message.get("role") == "assistant"
                            and streamed
                        ):
                            prior_text, streamed = True, False
                    elif kind == "message_update":
                        event = data.get("assistantMessageEvent")
                        if isinstance(event, dict) and event.get("type") == "text_delta":
                            text = event.get("delta")
                            if isinstance(text, str) and text:
                                yield from text_events(text)
                    elif kind == "message_end":
                        message = data.get("message")
                        if isinstance(message, dict) and message.get("role") == "assistant":
                            last_assistant = message
                            usage.add(message.get("usage"))
                            if not streamed:
                                text = _text_of(message)
                                if text:
                                    yield from text_events(text)
                            if streamed:
                                prior_text = True
                            streamed = False
        except BaseException:
            if proc.poll() is None:
                terminate_process_tree(proc)
            raise
        finally:
            stop_watcher.set()
            watcher.join(timeout=0.5)

        proc.wait()
        stderr_reader.join(timeout=2.0)
        with self._lock:
            if self._active_proc is proc:
                self._active_proc = None
            if self._active_cancel is cancelled:
                self._active_cancel = None
        stderr_text = b"".join(stderr_chunks).decode("utf-8", errors="replace")

        if cancelled.is_set() or (
            request.cancel_token is not None and getattr(request.cancel_token, "cancelled", False)
        ):
            raise CancelledError("Chat send was cancelled")

        error_message = ""
        stop_reason = None
        if last_assistant is not None:
            stop_reason = last_assistant.get("stopReason")
            if isinstance(last_assistant.get("errorMessage"), str):
                error_message = last_assistant["errorMessage"]

        if proc.returncode != 0:
            detail = _detail(stderr_text.strip() or error_message)
            suffix = f": {detail}" if detail else ""
            raise ConfigError(f"Harness '{self.name}' exited with code {proc.returncode}{suffix}")

        if last_assistant is None:
            # pi asks "fork this session into the current folder?" nobody can answer, and exits 0.
            if "Session found in different project" in stderr_text:
                raise ConfigError(f"Harness '{self.name}' error: {_OTHER_FOLDER}")
            raise ConfigError(f"Harness '{self.name}' error: {_NO_REPLY}")

        if stop_reason in ("error", "aborted"):
            detail = _detail(error_message) or f"pi stopped the reply ({stop_reason})"
            raise ConfigError(f"Harness '{self.name}' error: {detail}")

        yield {
            "event": "result",
            "conversation_id": conversation_id,
            "response": "".join(parts),
            "status": "SUCCESS",
            "usage": usage.to_dict(),
        }

    def cancel(self) -> None:
        """Cancel the active process."""
        with self._lock:
            if self._active_cancel is not None:
                self._active_cancel.set()
            if self._active_proc is not None:
                terminate_process_tree(self._active_proc)
