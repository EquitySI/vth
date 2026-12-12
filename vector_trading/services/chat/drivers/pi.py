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

_SIGN_IN_COMMAND = "Sign pi in on this PC: pi auth login {provider}"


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


# pi's own sign-in sentences in the order they are tried. Group 1 is the provider id; a sentence
# without one has an empty group, which reads as ``<provider>``.
_SIGN_IN_SENTENCES: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern), sentence)
    for pattern, sentence in (
        (r"OAuth refresh failed for ([^\s:,;\"']+)", "OAuth refresh failed for {p}"),
        (r'Authentication failed for "([^"\n]*)"', 'Authentication failed for "{p}"'),
        (r"No API key found for (\S+?)\.(?=\s|$)", "No API key found for {p}"),
        (r"No API key found for the selected model\.()", "No API key found for the selected model"),
        (r"No models available\.()", "No models available"),
        (r"No model selected\.()", "No model selected"),
    )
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
    for pattern, sentence in _SIGN_IN_SENTENCES:
        match = pattern.search(text)
        if match is None:
            continue
        provider = match.group(1).rstrip(".")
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


def _number(value: Any) -> int | float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return 0
    return value


_USAGE_FIELDS = (
    ("input", "input_tokens"),
    ("output", "output_tokens"),
    ("cacheRead", "cache_read_tokens"),
    ("cacheWrite", "cache_write_tokens"),
    ("totalTokens", "total_tokens"),
)


def _add_usage(total: dict[str, Any] | None, usage: Any) -> dict[str, Any] | None:
    """Add one assistant message's usage to the turn's total, under vth's key names.

    ``total`` is None until a message has usage; ``reasoning_tokens`` appears when pi gives it.
    """
    if not isinstance(usage, dict):
        return total
    total = total or {"total_cost_usd": 0.0, **{out: 0 for _, out in _USAGE_FIELDS}}
    for source, out in _USAGE_FIELDS:
        total[out] += int(_number(usage.get(source)))
    cost = usage.get("cost")
    if isinstance(cost, dict):
        total["total_cost_usd"] = round(
            total["total_cost_usd"] + float(_number(cost.get("total"))), 12
        )
    if "reasoning" in usage:
        total["reasoning_tokens"] = total.get("reasoning_tokens", 0) + int(
            _number(usage["reasoning"])
        )
    return total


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

    def _candidate_paths(self) -> list[Path]:
        home = Path.home()
        found: list[str | Path | None] = [
            shutil.which("pi"),
            home / ".local" / "bin" / "pi",
            home / ".cargo" / "bin" / "pi",
            home / ".npm-global" / "bin" / "pi",
            "/usr/local/bin/pi",
            "/opt/homebrew/bin/pi",
        ]
        if sys.platform == "win32":
            for variable, tail in (
                ("LOCALAPPDATA", "Programs/pi/pi.exe"),
                ("APPDATA", "npm/pi.cmd"),
            ):
                if os.environ.get(variable):
                    found.append(Path(os.environ[variable]) / tail)
            found.append(home / ".cargo" / "bin" / "pi.exe")
        return list(dict.fromkeys(Path(item).resolve() for item in found if item))

    def detect(self, configured_path: str | None = None) -> tuple[str | None, str | None]:
        """Detect pi's path and version. A configured path overrides auto-detection."""
        paths = [Path(configured_path).resolve()] if configured_path else self._candidate_paths()
        for path in paths:
            if path.is_file() and os.access(path, os.X_OK):
                version = self._probe_version(str(path))
                if version is not None:
                    return (str(path), version)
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

    def send(self, binary_path: str, request: SendRequest) -> Iterator[dict[str, Any]]:
        """Stream reply events for a prompt: ``delta`` events and one ``result``."""
        if request.reasoning and request.reasoning not in PI_REASONING:
            raise ConfigError(
                f"Harness 'pi' error: reasoning level '{request.reasoning}' is not one of "
                f"{', '.join(PI_REASONING)}"
            )
        if request.conversation_id and not session_id_ok(request.conversation_id):
            raise ConfigError(
                "Harness 'pi' error: this chat's pi session id is not valid; start a new chat"
            )

        argv = [binary_path, "--mode", "json"]
        for flag, value in (
            ("--model", request.model),
            ("--thinking", request.reasoning),
            ("--session", request.conversation_id),
        ):
            if value:
                argv.extend([flag, value])
        argv.extend([*request.extra_args, "--", _pi_prompt_word(request.prompt)])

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
            kept = 0
            while proc.stderr is not None and (data := proc.stderr.read1(65536)):  # type: ignore[attr-defined]
                stderr_chunks.append(data[: _STDERR_KEEP - kept])
                kept += len(stderr_chunks[-1])

        watcher = threading.Thread(
            target=watch_cancel, args=(proc,), name="pi-cancel-watch", daemon=True
        )
        stderr_reader = threading.Thread(target=drain_stderr, name="pi-stderr", daemon=True)
        watcher.start()
        stderr_reader.start()

        conversation_id: str | None = request.conversation_id
        parts: list[str] = []
        usage: dict[str, Any] | None = None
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
                            usage = _add_usage(usage, message.get("usage"))
                            if not streamed and (text := _text_of(message)):
                                yield from text_events(text)
                            prior_text, streamed = prior_text or streamed, False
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

        stop_reason = (last_assistant or {}).get("stopReason")
        error_message = str((last_assistant or {}).get("errorMessage") or "")

        if proc.returncode != 0:
            detail = _detail(stderr_text.strip() or error_message)
            suffix = f": {detail}" if detail else ""
            raise ConfigError(f"Harness '{self.name}' exited with code {proc.returncode}{suffix}")

        if last_assistant is None:
            # pi asks "fork this session into the current folder?" nobody can answer, and exits 0.
            if "Session found in different project" in stderr_text:
                raise ConfigError(
                    "Harness 'pi' error: this chat's pi session belongs to another folder; "
                    "send from that folder or start a new chat"
                )
            raise ConfigError("Harness 'pi' error: pi ended without a reply")

        if stop_reason in ("error", "aborted"):
            detail = _detail(error_message) or f"pi stopped the reply ({stop_reason})"
            raise ConfigError(f"Harness '{self.name}' error: {detail}")

        yield {
            "event": "result",
            "conversation_id": conversation_id,
            "response": "".join(parts),
            "status": "SUCCESS",
            "usage": usage,
        }

    def cancel(self) -> None:
        """Cancel the active process."""
        with self._lock:
            if self._active_cancel is not None:
                self._active_cancel.set()
            if self._active_proc is not None:
                terminate_process_tree(self._active_proc)
