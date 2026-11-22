"""The ``pbt`` entry-point guard for bot and Father scopes (Spec 31 section 5.4).

This module imports only the standard library, ``cli.runner``, ``services.remote.scopes``,
``services.bots.scopes``, ``services.bots.errors`` and ``services.bots.audit`` so CLI start-up
stays fast.
"""

from __future__ import annotations

import json
import re
import sys
import time
import unicodedata
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from vector_trading.cli import runner
from vector_trading.services.bots.audit import BotAudit
from vector_trading.services.bots.errors import BotConfirmRequired, BotError, BotForbidden
from vector_trading.services.bots.scopes import (
    bot_forbidden,
    check_father,
    parse_bot,
    resolve_command_path,
)
from vector_trading.services.remote import scopes as _remote_scopes  # noqa: F401

FIX_FORBIDDEN: Final = "bots work only on their own directory; ask the Father or the user"
FIX_CONFIRM: Final = "ask the user to run the command shown above"

_ID_RE: Final = re.compile(r"\A(?!.*--)[a-z][a-z0-9-]{0,30}[a-z0-9]\Z", re.ASCII)
_RESERVED_NON_FATHER: Final = frozenset(
    {
        "all",
        "none",
        "new",
        "self",
        "default",
        "trash",
        "audit",
        "bots",
        "departments",
        "system",
        "admin",
        "root",
        "user",
        "unassigned",
        "con",
        "prn",
        "aux",
        "nul",
        *(f"com{i}" for i in range(1, 10)),
        *(f"lpt{i}" for i in range(1, 10)),
    }
)
_KNOWN_HARNESSES: Final = frozenset(
    {"agy", "claude", "codex", "devin", "grok", "omp", "opencode", "qwen"}
)
_TOP_LEVEL_FIELDS: Final = frozenset(
    {
        "schema",
        "id",
        "name",
        "description",
        "kind",
        "enabled",
        "harness",
        "platform_access",
        "created_at",
        "updated_at",
    }
)
_REQUIRED_TOP_FIELDS: Final = _TOP_LEVEL_FIELDS - {"platform_access"}
_HARNESS_FIELDS: Final = frozenset({"name", "model", "reasoning", "extra_args"})
_TIMESTAMP_RE: Final = re.compile(r"\A\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\Z", re.ASCII)
_SECRET_RE: Final = re.compile(r"(?i)(api[_-]?key|secret|password|passwd|token)\s*=")
_SECRET_PREFIXES: Final = ("sk-", "xoxb-", "xoxp-", "ghp_", "github_pat_", "AKIA")

_TARGET_POS0_COMMANDS: Final = frozenset(
    {
        "bots show",
        "bots create",
        "bots edit",
        "bots enable",
        "bots disable",
        "bots delete",
        "bots move",
        "bots agent show",
        "bots agent set",
        "bots agent reset",
        "bots skills list",
        "bots skills show",
        "bots skills set",
        "bots skills delete",
        "bots memory list",
        "bots memory show",
        "bots memory set",
        "bots memory append",
        "bots memory delete",
        "bots files list",
        "bots files read",
        "bots files write",
        "bots files delete",
        "departments show",
        "departments create",
        "departments edit",
        "departments delete",
    }
)
_TARGET_BOT_OPT_COMMANDS: Final = frozenset(
    {"chat send", "chat sessions new", "chat sessions list"}
)


def _clock() -> datetime:
    return datetime.now(UTC)


def _valid_bot_id(value: str) -> bool:
    return bool(_ID_RE.match(value)) and value not in _RESERVED_NON_FATHER


def _valid_bot_payload(bot_id: str, payload: dict[str, Any]) -> str | None:
    """Validate ``bot.json`` payload (Spec 31 section 2.3) and return ``platform_access``."""
    if payload.get("schema") != "vt.bot.v1":
        return None
    if set(payload) - _TOP_LEVEL_FIELDS:
        return None
    if not (set(payload) >= _REQUIRED_TOP_FIELDS):
        return None
    if payload.get("id") != bot_id:
        return None

    name = payload.get("name")
    if not isinstance(name, str):
        return None
    trimmed_name = name.strip()
    if not (1 <= len(trimmed_name) <= 64) or any(
        unicodedata.category(ch) == "Cc" for ch in trimmed_name
    ):
        return None

    description = payload.get("description")
    if (
        not isinstance(description, str)
        or len(description) > 500
        or any(unicodedata.category(ch) == "Cc" and ch != "\n" for ch in description)
    ):
        return None

    expected_kind = "father" if bot_id == "father" else "bot"
    if payload.get("kind") != expected_kind:
        return None

    enabled = payload.get("enabled")
    if not isinstance(enabled, bool) or (bot_id == "father" and not enabled):
        return None

    harness = payload.get("harness")
    if not isinstance(harness, dict) or set(harness) != _HARNESS_FIELDS:
        return None
    h_name = harness.get("name")
    if h_name is not None and (not isinstance(h_name, str) or h_name not in _KNOWN_HARNESSES):
        return None
    h_model = harness.get("model")
    if h_model is not None and (
        not isinstance(h_model, str) or not (1 <= len(h_model) <= 200) or h_model.startswith("-")
    ):
        return None
    h_reasoning = harness.get("reasoning")
    if h_reasoning is not None and (
        not isinstance(h_reasoning, str)
        or not (1 <= len(h_reasoning) <= 32)
        or h_reasoning.startswith("-")
    ):
        return None
    extra_args = harness.get("extra_args")
    if not isinstance(extra_args, list) or len(extra_args) > 16:
        return None
    for item in extra_args:
        if not isinstance(item, str) or len(item) > 256:
            return None
        if _SECRET_RE.search(item) is not None or item.startswith(_SECRET_PREFIXES):
            return None

    platform_access = payload.get("platform_access", "read")
    if platform_access not in ("read", "none"):
        return None
    if bot_id == "father" and platform_access != "read":
        return None

    for ts_key in ("created_at", "updated_at"):
        ts_val = payload.get(ts_key)
        if not isinstance(ts_val, str) or _TIMESTAMP_RE.match(ts_val) is None:
            return None

    return str(platform_access)


def _load_bot_record(home: Path, bot_id: str) -> dict[str, str] | None:
    """Read and validate ``<home>/bots/<bot_id>/bot.json`` without heavy imports."""
    if not _valid_bot_id(bot_id):
        return None
    bot_json = home / "bots" / bot_id / "bot.json"
    try:
        raw = bot_json.read_bytes()
        payload = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    access = _valid_bot_payload(bot_id, payload)
    if access is None:
        return None
    return {"id": bot_id, "platform_access": access}


def _extract_target(command: str | None, argv: list[str]) -> str | None:
    """Extract the target bot or department id named by ``argv`` (Spec 31 section 12.3)."""
    if not command:
        return None
    k = len(command.split())
    tail = argv[k:]

    if command in _TARGET_BOT_OPT_COMMANDS:
        i = 0
        while i < len(tail):
            elem = tail[i]
            if elem == "--":
                break
            if elem == "--bot" and i + 1 < len(tail):
                candidate = tail[i + 1]
                return candidate if _ID_RE.match(candidate) else None
            if elem.startswith("--bot="):
                candidate = elem[len("--bot=") :]
                return candidate if _ID_RE.match(candidate) else None
            i += 1
        return None

    if command in _TARGET_POS0_COMMANDS:
        after_dd = False
        i = 0
        while i < len(tail):
            elem = tail[i]
            if after_dd:
                return elem if _ID_RE.match(elem) else None
            if elem == "--":
                after_dd = True
                i += 1
                continue
            if elem.startswith("-"):
                i += 1
                continue
            return elem if _ID_RE.match(elem) else None
    return None


def _actor_of(bot_id: str) -> str:
    return "father" if bot_id == "father" else f"bot:{bot_id}"


def _origin_of(environ: Mapping[str, str]) -> str:
    origin = environ.get("VT_BOT_ORIGIN", "local")
    return "remote" if origin == "remote" else "local"


def _write_refused_audit(
    home_raw: str,
    bot_id: str,
    origin: str,
    command: str | None,
    target: str | None,
    code: str,
    duration_ms: int,
) -> None:
    if not home_raw:
        return
    audit = BotAudit(Path(home_raw) / "bots", _clock)
    audit.write(
        kind="refused",
        actor=_actor_of(bot_id),
        origin=origin,
        command=command or None,
        target=target,
        ok=False,
        code=code,
        exit=None,
        duration_ms=duration_ms,
    )


def _print_refusal_and_exit(argv: list[str], exc: BotError) -> None:
    error: dict[str, Any] = {
        "code": exc.code,
        "message": str(exc),
        "details": dict(exc.details),
    }
    envelope = runner.error_envelope(error)
    if "--ndjson" in argv:
        sys.stdout.write(runner.dumps({"event": "error", **envelope}) + "\n")
        sys.stdout.flush()
    elif "--json" in argv:
        sys.stdout.write(runner.dumps(envelope) + "\n")
        sys.stdout.flush()
    else:
        fix = FIX_CONFIRM if isinstance(exc, BotConfirmRequired) else FIX_FORBIDDEN
        sys.stderr.write(f"Error [{error['code']}]: {error['message']}\nFix: {fix}\n")
        sys.stderr.flush()
    raise SystemExit(1)


def enforce(argv: list[str], environ: Mapping[str, str]) -> None:
    """Enforce the bot or Father scope when ``VT_BOT_ID`` is set (Spec 31 section 5.4)."""
    bot_id = environ.get("VT_BOT_ID", "")
    if not bot_id:
        return

    t0 = time.perf_counter()
    origin = _origin_of(environ)
    home_raw = environ.get("VT_HOME", "").strip()
    resolved_cmd, _ = resolve_command_path(argv)

    try:
        if not home_raw:
            raise bot_forbidden(bot_id, resolved_cmd, "home")

        bot = _load_bot_record(Path(home_raw), bot_id)
        if bot is None:
            raise bot_forbidden(bot_id, resolved_cmd, "unknown-bot")

        if bot_id == "father":
            check_father(argv, origin)
        else:
            parse_bot(argv, bot)
    except (BotForbidden, BotConfirmRequired) as exc:
        cmd_name = exc.details.get("command") or resolved_cmd or None
        target = _extract_target(cmd_name, argv)
        duration_ms = int((time.perf_counter() - t0) * 1000)
        _write_refused_audit(home_raw, bot_id, origin, cmd_name, target, exc.code, duration_ms)
        _print_refusal_and_exit(argv, exc)


def record_command(
    argv: list[str],
    environ: Mapping[str, str],
    exit_code: int,
    started_at: float,
) -> None:
    """Write one ``kind='command'`` audit line after a bot's ``pbt`` call finishes (Spec 31 5.4)."""
    bot_id = environ.get("VT_BOT_ID", "")
    if not bot_id:
        return
    home_raw = environ.get("VT_HOME", "").strip()
    if not home_raw:
        return
    resolved_cmd, _ = resolve_command_path(argv)
    target = _extract_target(resolved_cmd, argv)
    duration_ms = max(0, int((time.perf_counter() - started_at) * 1000))
    audit = BotAudit(Path(home_raw) / "bots", _clock)
    audit.write(
        kind="command",
        actor=_actor_of(bot_id),
        origin=_origin_of(environ),
        command=resolved_cmd,
        target=target,
        ok=exit_code == 0,
        code=None,
        exit=exit_code,
        duration_ms=duration_ms,
    )


__all__ = ["FIX_CONFIRM", "FIX_FORBIDDEN", "enforce", "record_command"]
