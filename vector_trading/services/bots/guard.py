"""The ``vth`` entry-point guard for the worker, head and chief scopes (Spec 32 section 5.6).

The guard resolves the caller's role from ``departments.json`` on every call, so a changed head
or a demoted head takes effect on the next command. This module imports only the standard
library, ``cli.runner``, ``services.remote.scopes``, ``services.bots.{authority,scopes,errors,
audit}`` and ``services.bots.departments`` so CLI start-up stays fast. The chat store, which a
refused command's need goes to, is imported only then.
"""

from __future__ import annotations

import contextlib
import json
import re
import sqlite3
import sys
import time
import unicodedata
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from vector_trading.cli import runner
from vector_trading.services.bots.audit import BotAudit
from vector_trading.services.bots.authority import origin_of, role_of
from vector_trading.services.bots.errors import BotConfirmRequired, BotError, BotForbidden
from vector_trading.services.bots.scopes import (
    BOT_SELF,
    HEAD,
    PLATFORM_READ,
    bot_forbidden,
    check_bot,
    check_father,
    check_head,
    lacks_demo_account,
    order_help,
    resolve_command_path,
)
from vector_trading.services.remote import scopes as _remote_scopes  # noqa: F401

FIX_FORBIDDEN: Final = "bots work only on their own directory; ask the chief of staff or the user"
FIX_FORBIDDEN_HEAD: Final = (
    "a head works only on its own department; ask the chief of staff or the user"
)
FIX_CONFIRM: Final = "ask the user to run the command shown above"
FIX_ACCOUNT: Final = "read the form with: vth {command} --help"

#: Added to the refusal of an order command whose line names no account (FINAL-58).
NAME_ACCOUNT: Final = "the line must name a demo account as <connector>:<account>"

_SESSION_RE: Final = re.compile(r"\As_[0-9a-f]{12}\Z", re.ASCII)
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
#: The form of a harness name. Whether something serves it is not asked here: a bot whose harness
#: plugin is not installed is read and kept.
_HARNESS_NAME: Final = re.compile(r"[a-z0-9][a-z0-9-]{0,63}", re.ASCII)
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
        "bots schedules list",
        "bots schedules show",
        "bots schedules add",
        "bots schedules edit",
        "bots schedules pause",
        "bots schedules resume",
        "bots schedules delete",
        "bots schedules run",
        "bots schedules runs",
        "bots schedules log",
        "bots commands add",
        "bots commands list",
        "bots commands remove",
        "bots secrets set",
        "bots secrets list",
        "bots secrets delete",
        "departments show",
        "departments create",
        "departments edit",
        "departments delete",
    }
)
_TARGET_BOT_OPT_COMMANDS: Final = frozenset(
    {"chat send", "chat sessions new", "chat sessions list"}
)
#: Commands whose target is the value of one option (Spec 32 section 5.6).
_TARGET_OPTION_COMMANDS: Final = {
    "bots audit": "--target",
    "bots list": "--department",
    "bots schedules list": "--department",
}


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
    if h_name is not None and (not isinstance(h_name, str) or not _HARNESS_NAME.fullmatch(h_name)):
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


def _option_value(tail: list[str], name: str) -> str | None:
    """The value of ``--name value`` or ``--name=value`` before ``--``, when it is a valid id."""
    i = 0
    while i < len(tail):
        elem = tail[i]
        if elem == "--":
            break
        if elem == name and i + 1 < len(tail):
            candidate = tail[i + 1]
            return candidate if _ID_RE.match(candidate) else None
        if elem.startswith(f"{name}="):
            candidate = elem[len(name) + 1 :]
            return candidate if _ID_RE.match(candidate) else None
        i += 1
    return None


def _option_kinds(command: str) -> dict[str, str]:
    """The option kinds a target command takes, so values are not read as positionals."""
    kinds: dict[str, str] = {"--json": "flag", "--quiet": "flag", "--home": "str"}
    for table in (BOT_SELF, PLATFORM_READ):
        rule = table.get(command)
        if rule is not None:
            kinds.update(rule.options)
    row = HEAD.get(command)
    if row is not None:
        kinds.update(row.rule.options)
    return kinds


def _first_positional(tail: list[str], kinds: Mapping[str, str]) -> str | None:
    """The first positional argument of ``tail`` that is a valid id (options skipped)."""
    i = 0
    while i < len(tail):
        elem = tail[i]
        if elem == "--":
            candidate = tail[i + 1] if i + 1 < len(tail) else None
            return candidate if candidate is not None and _ID_RE.match(candidate) else None
        if elem.startswith("--"):
            i += 2 if kinds.get(elem) in ("str", "int") else 1
            continue
        if elem.startswith("-") and len(elem) > 1:
            i += 1
            continue
        return elem if _ID_RE.match(elem) else None
    return None


def _extract_target(command: str | None, argv: list[str]) -> str | None:
    """Extract the target bot or department id named by ``argv`` (Spec 32 section 5.6)."""
    if not command:
        return None
    k = len(command.split())
    tail = argv[k:]

    if command in _TARGET_BOT_OPT_COMMANDS:
        return _option_value(tail, "--bot")

    if command in _TARGET_POS0_COMMANDS:
        candidate = _first_positional(tail, _option_kinds(command))
        if candidate is not None:
            return candidate
        option = _TARGET_OPTION_COMMANDS.get(command)
        return None if option is None else _option_value(tail, option)

    option = _TARGET_OPTION_COMMANDS.get(command)
    return None if option is None else _option_value(tail, option)


def _actor_of(bot_id: str) -> str:
    return "father" if bot_id == "father" else f"bot:{bot_id}"


def _write_refused_audit(
    home_raw: str,
    bot_id: str,
    origin: str,
    command: str | None,
    target: str | None,
    code: str,
    duration_ms: int,
    session: str | None,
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
        session=session,
    )


def _session_of(environ: Mapping[str, str]) -> str | None:
    """The chat this process answers in (``VT_CHAT_SESSION``, set by ``chat send``)."""
    value = environ.get("VT_CHAT_SESSION", "")
    return value if _SESSION_RE.match(value) else None


def _store_need(
    home: Path, bot_id: str, session: str | None, command: str, environ: Mapping[str, str]
) -> None:
    """Keep that the person must confirm ``command``: as an event (Spec 30 section 14.14) and on
    the bot's chat (Spec 29 section 5.4). In a scheduled turn the runner writes the event.

    It only tells the person: the refusal is the same whether this works or not.
    """
    if origin_of(environ) != "schedule":
        from vector_trading.services.agent_events import AgentEvents
        from vector_trading.services.settings import load_settings

        with contextlib.suppress(Exception):
            AgentEvents(home, load_settings(dict(environ)).db_path, _clock).record(
                "confirm", bot_id, session=session, details={"command": command}
            )
    if session is None:
        return
    from vector_trading.services.chat.harnesses import get_db_path
    from vector_trading.services.chat.records import need_confirm
    from vector_trading.services.chat.store import ChatStore

    db_path = get_db_path(home)
    if not db_path.is_file():
        return
    with contextlib.suppress(sqlite3.Error, OSError):
        ChatStore(db_path).change_work(session, need_confirm(command, _clock()), bot_id=bot_id)


def _fix_text(role: str, exc: BotError) -> str:
    """The ``Fix:`` line of a refusal by the caller's role (Spec 32 section 4.1)."""
    if isinstance(exc, BotConfirmRequired):
        return FIX_CONFIRM
    if role == "head":
        return FIX_FORBIDDEN_HEAD
    if role == "chief":
        return FIX_CONFIRM
    return FIX_FORBIDDEN


def _audited(command: str | None, argv: list[str]) -> str | None:
    """The command path of an audit line. A line that asks for the help of an order command says so:
    it is no order, and the schedule runner looks for orders (Spec 32 section 8.7)."""
    return command if order_help(argv) is None else f"{command} --help"


def _print_refusal_and_exit(
    argv: list[str], exc: BotError, role: str, needs_account: str | None
) -> None:
    message = str(exc) if needs_account is None else f"{exc}: {NAME_ACCOUNT}"
    error: dict[str, Any] = {
        "code": exc.code,
        "message": message,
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
        fix = (
            _fix_text(role, exc)
            if needs_account is None
            else FIX_ACCOUNT.format(command=needs_account)
        )
        sys.stderr.write(f"Error [{error['code']}]: {error['message']}\nFix: {fix}\n")
        sys.stderr.flush()
    raise SystemExit(1)


def enforce(argv: list[str], environ: Mapping[str, str]) -> None:
    """Enforce the resolved role's scope when ``VT_BOT_ID`` is set (Spec 32 section 5.6)."""
    bot_id = environ.get("VT_BOT_ID", "")
    if not bot_id:
        return

    t0 = time.perf_counter()
    origin = origin_of(environ)
    home_raw = environ.get("VT_HOME", "").strip()
    resolved_cmd, _ = resolve_command_path(argv)
    role = "chief" if bot_id == "father" else "worker"
    bot: dict[str, str] | None = None

    try:
        if not home_raw:
            raise bot_forbidden(bot_id, resolved_cmd, "home")

        bot = _load_bot_record(Path(home_raw), bot_id)
        if bot is None:
            raise bot_forbidden(bot_id, resolved_cmd, "unknown-bot")

        if bot_id == "father":
            check_father(argv, origin)
        else:
            info = role_of(Path(home_raw) / "bots", bot_id)
            role = info.role
            if info.role == "head":
                check_head(argv, bot, info.department or "", info.members, origin=origin)
            else:
                check_bot(argv, bot, origin=origin)
    except (BotForbidden, BotConfirmRequired) as exc:
        cmd_name = exc.details.get("command") or resolved_cmd or None
        target = _extract_target(cmd_name, argv)
        duration_ms = int((time.perf_counter() - t0) * 1000)
        session = _session_of(environ)
        _write_refused_audit(
            home_raw,
            bot_id,
            origin,
            _audited(cmd_name, argv),
            target,
            exc.code,
            duration_ms,
            session,
        )
        if isinstance(exc, BotConfirmRequired) and resolved_cmd:
            _store_need(Path(home_raw), bot_id, session, resolved_cmd, environ)
        needs_account = (
            lacks_demo_account(argv, bot, origin)
            if isinstance(exc, BotForbidden) and bot is not None
            else None
        )
        _print_refusal_and_exit(argv, exc, role, needs_account)


def record_command(
    argv: list[str],
    environ: Mapping[str, str],
    exit_code: int,
    started_at: float,
) -> None:
    """Write one ``kind='command'`` audit line after a bot's ``vth`` call finishes (Spec 32 5.6)."""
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
        origin=origin_of(environ),
        command=_audited(resolved_cmd, argv),
        target=target,
        ok=exit_code == 0,
        code=None,
        exit=exit_code,
        duration_ms=duration_ms,
        session=_session_of(environ),
    )


__all__ = [
    "FIX_ACCOUNT",
    "FIX_CONFIRM",
    "FIX_FORBIDDEN",
    "FIX_FORBIDDEN_HEAD",
    "NAME_ACCOUNT",
    "enforce",
    "record_command",
]
