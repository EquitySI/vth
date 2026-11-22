"""Bot scope and Father scope rules and enforcement (Spec 31 section 5)."""

from __future__ import annotations

import shlex
from collections.abc import Mapping
from typing import Any

from vector_trading.cli import runner
from vector_trading.services.bots.errors import BotConfirmRequired, BotForbidden
from vector_trading.services.remote.errors import CommandForbidden
from vector_trading.services.remote.scopes import MOBILE, Parsed, Rule, parse

#: Rules a non-Father bot may always run on its own bot id and its own chats (Spec 31 section 5.2).
BOT_SELF: Mapping[str, Rule] = {
    "bots show": Rule("bots show", 1, 1, {}, bound_positional=0),
    "bots agent show": Rule("bots agent show", 1, 1, {}, bound_positional=0),
    "bots skills list": Rule("bots skills list", 1, 1, {}, bound_positional=0),
    "bots skills show": Rule("bots skills show", 2, 2, {}, bound_positional=0),
    "bots skills set": Rule(
        "bots skills set",
        3,
        3,
        {"--if-match": "str"},
        bound_positional=0,
    ),
    "bots skills delete": Rule("bots skills delete", 2, 2, {}, bound_positional=0),
    "bots memory list": Rule("bots memory list", 1, 1, {}, bound_positional=0),
    "bots memory show": Rule("bots memory show", 1, 2, {}, bound_positional=0),
    "bots memory set": Rule(
        "bots memory set",
        3,
        3,
        {"--if-match": "str"},
        bound_positional=0,
    ),
    "bots memory append": Rule(
        "bots memory append",
        2,
        2,
        {"--file": "str"},
        bound_positional=0,
    ),
    "bots memory delete": Rule("bots memory delete", 2, 2, {}, bound_positional=0),
    "bots files list": Rule(
        "bots files list",
        1,
        1,
        {"--path": "str"},
        bound_positional=0,
    ),
    "bots files read": Rule(
        "bots files read",
        2,
        2,
        {"--base64": "flag"},
        bound_positional=0,
    ),
    "bots files write": Rule(
        "bots files write",
        3,
        3,
        {"--base64": "flag", "--if-match": "str"},
        bound_positional=0,
    ),
    "bots files delete": Rule(
        "bots files delete",
        2,
        2,
        {"--recursive": "flag"},
        bound_positional=0,
    ),
    "chat sessions list": Rule(
        "chat sessions list",
        0,
        0,
        {"--limit": "int", "--bot": "str"},
        bound_option="--bot",
    ),
    "chat sessions show": Rule("chat sessions show", 1, 1, {}),
}

_MOBILE_PLATFORM_PATHS: tuple[str, ...] = (
    "version",
    "runs list",
    "runs show",
    "runs series",
    "runs steps",
    "runs compare",
    "alphas list",
    "alphas library",
    "alphas show",
    "alphas source",
    "profiles list",
    "profiles show",
    "data list",
    "data show",
    "data preview",
    "data stats",
    "paper status",
    "paper table",
)

#: Read-only platform rules available when ``platform_access == "read"`` (Spec 31 section 5.2).
PLATFORM_READ: Mapping[str, Rule] = {
    **{path: MOBILE[path] for path in _MOBILE_PLATFORM_PATHS},
    "ta list": Rule("ta list", 0, 0, {"--query": "str"}),
    "series-api": Rule("series-api", 0, 0, {}),
    "metrics list": Rule("metrics list", 0, 0, {}),
}

#: Complete bot scope when ``platform_access == "read"`` (Spec 31 section 5.2).
BOT: Mapping[str, Rule] = {**BOT_SELF, **PLATFORM_READ}

#: Commands the Father is never allowed to run (Spec 31 section 5.3).
FATHER_DENY: frozenset[str] = frozenset(
    {
        "serve",
        "ui",
        "tui",
        "remote pair",
        "remote devices",
        "remote revoke",
        "remote status",
        "chat harnesses set",
        "data inspect",
        "data validate",
        "bots schedules daemon",
        "bots schedules run-due",
    }
)

#: Commands the Father must ask the user to run (Spec 31 section 5.3).
FATHER_CONFIRM: frozenset[str] = frozenset(
    {
        "paper start",
        "data download",
        "data refresh",
        "data live",
        "data quotes",
        "data import",
        "data delete",
        "runs delete",
        "alphas delete",
        "ohlcv delete",
        "ohlcv sync",
    }
)

#: Explicit set of every registered command path allowed for the Father (Spec 31 section 5.3).
FATHER_ALLOWED: frozenset[str] = frozenset(
    {
        "alphas library",
        "alphas lint",
        "alphas list",
        "alphas new",
        "alphas pool",
        "alphas save",
        "alphas show",
        "alphas source",
        "alphas suggest-name",
        "alphas validate",
        "backtest",
        "bots agent reset",
        "bots agent set",
        "bots agent show",
        "bots audit",
        "bots create",
        "bots delete",
        "bots disable",
        "bots edit",
        "bots enable",
        "bots files delete",
        "bots files list",
        "bots files read",
        "bots files write",
        "bots list",
        "bots memory append",
        "bots memory delete",
        "bots memory list",
        "bots memory set",
        "bots memory show",
        "bots move",
        "bots schedules add",
        "bots schedules config",
        "bots schedules delete",
        "bots schedules edit",
        "bots schedules list",
        "bots schedules pause",
        "bots schedules preview",
        "bots schedules resume",
        "bots schedules run",
        "bots schedules runs",
        "bots schedules show",
        "bots schedules status",
        "bots show",
        "bots skills delete",
        "bots skills list",
        "bots skills set",
        "bots skills show",
        "chat harnesses",
        "chat harnesses list",
        "chat models",
        "chat reasoning",
        "chat search",
        "chat send",
        "chat sessions delete",
        "chat sessions list",
        "chat sessions new",
        "chat sessions rename",
        "chat sessions show",
        "check",
        "compare",
        "config show",
        "data bars",
        "data list",
        "data merge",
        "data preview",
        "data query",
        "data sample",
        "data show",
        "data stats",
        "data values",
        "departments create",
        "departments delete",
        "departments edit",
        "departments list",
        "departments show",
        "doctor",
        "editor complete",
        "editor hover",
        "editor signature",
        "metrics list",
        "ohlcv bars",
        "ohlcv catalog",
        "ohlcv panel",
        "ohlcv query",
        "optimize",
        "paper pause",
        "paper resume",
        "paper status",
        "paper stop",
        "paper table",
        "profiles calendar",
        "profiles list",
        "profiles show",
        "profiles validate",
        "runs compare",
        "runs export",
        "runs list",
        "runs series",
        "runs show",
        "runs steps",
        "series-api",
        "signal",
        "sources groups",
        "sources list",
        "sources symbols",
        "ta list",
        "version",
    }
)

#: Commands the Father may run when ``VT_BOT_ORIGIN == "remote"`` (Spec 31 section 5.3 step 7).
REMOTE_ALLOWED: frozenset[str] = frozenset(
    {
        *MOBILE.keys(),
        "bots agent show",
        "bots skills list",
        "bots skills show",
        "bots files list",
        "bots files read",
        "departments show",
        "bots audit",
        "bots schedules list",
        "bots schedules pause",
        "bots schedules resume",
        "bots schedules run",
        "bots schedules runs",
        "bots schedules show",
        "bots schedules status",
    }
)

_FATHER_DELEGATE_MESSAGE = (
    'the Father delegates only to another bot: pbt chat send --bot <id> --new -- new "<text>"'
)

_BOTS_EDIT_FORBIDDEN_OPTIONS: frozenset[str] = frozenset(
    {"--arg", "--clear-args", "--platform-access"}
)
_BOTS_CREATE_FORBIDDEN_OPTIONS: frozenset[str] = frozenset({"--arg", "--platform-access"})


def _ensure_registry() -> None:
    """Ensure ``runner.REGISTRY`` is populated."""
    if not runner.REGISTRY:
        from vector_trading.cli.main import root_command

        root_command()


def resolve_command_path(argv: list[str]) -> tuple[str | None, int]:
    """Resolve the canonical command path and word count as in Spec 30 section 4.4 step 2."""
    _ensure_registry()
    words: list[str] = []
    for elem in argv:
        if elem.startswith("-") or any(ch.isspace() for ch in elem):
            break
        words.append(elem)
        if len(words) == 3:
            break

    for length in range(len(words), 0, -1):
        candidate = " ".join(words[:length])
        if candidate in runner.REGISTRY:
            return candidate, length
    return None, 0


def _platform_access_of(bot: Any) -> str:
    """Extract ``platform_access`` from a ``Bot``, mapping, or access string."""
    if bot is None:
        return "read"
    if isinstance(bot, str):
        return bot if bot in ("read", "none") else "read"
    if isinstance(bot, Mapping):
        return str(bot.get("platform_access", "read"))
    return str(getattr(bot, "platform_access", "read"))


def _bot_id_of(bot: Any) -> str:
    """Extract ``id`` from a ``Bot``, mapping, or bot id string."""
    if isinstance(bot, str):
        return bot
    if isinstance(bot, Mapping):
        return str(bot["id"])
    return str(bot.id)


def bot_rules(bot: Any = None) -> Mapping[str, Rule]:
    """Return the active rule table for ``bot`` based on its ``platform_access`` (Spec 31 5.2)."""
    if _platform_access_of(bot) == "none":
        return BOT_SELF
    return BOT


def bot_forbidden(
    bot_id: str,
    command: str | None,
    reason: str,
    *,
    option: str | None = None,
) -> BotForbidden:
    """Build a :class:`BotForbidden` with the exact message and details of Spec 31 section 5.4."""
    resolved = command if command else ""
    if resolved:
        message = f"'{resolved}' is not allowed for bot '{bot_id}' ({reason})"
    else:
        message = f"this command is not allowed for bot '{bot_id}' ({reason})"
    details: dict[str, str] = {
        "command": resolved,
        "reason": reason,
        "bot": bot_id,
    }
    if reason == "option" and option is not None:
        details["option"] = option
    return BotForbidden(message, details=details)


def parse_bot(
    argv: list[str],
    bot: Any,
    *,
    platform_access: str | None = None,
) -> Parsed:
    """Parse and authorize ``argv`` in the bot scope for ``bot`` (Spec 31 sections 5.2 and 5.4)."""
    bot_id = _bot_id_of(bot)
    access = platform_access if platform_access is not None else _platform_access_of(bot)
    rules = bot_rules(access)
    try:
        parsed = parse(argv, rules)
    except CommandForbidden as exc:
        if exc.reason == "command" and exc.command in PLATFORM_READ and access == "none":
            raise bot_forbidden(bot_id, exc.command, "access") from None
        resolved = exc.command if exc.command in runner.REGISTRY else ""
        raise bot_forbidden(bot_id, resolved, exc.reason, option=exc.option) from None

    rule = rules[parsed.path]
    if rule.bound_positional is not None:
        idx = rule.bound_positional
        if idx >= len(parsed.positionals) or parsed.positionals[idx] != bot_id:
            raise bot_forbidden(bot_id, parsed.path, "bound")

    if rule.bound_option is not None and parsed.options.get(rule.bound_option) != bot_id:
        raise bot_forbidden(bot_id, parsed.path, "bound")

    return parsed


def check_bot(
    argv: list[str],
    bot: Any,
    *,
    platform_access: str | None = None,
) -> str:
    """Validate ``argv`` in the bot scope and return the canonical command path."""
    return parse_bot(argv, bot, platform_access=platform_access).path


def confirm_message(path: str, argv: list[str]) -> str:
    """Format the exact ``BOT_CONFIRM_REQUIRED`` confirmation message (Spec 31 section 5.3)."""
    quoted = " ".join(shlex.quote(elem) for elem in argv)
    return f"'{path}' needs the user's confirmation; ask the user to run: pbt {quoted}"


def _option_before_dd(tail: list[str], names: frozenset[str]) -> str | None:
    """Return the first matching option name from ``names`` (or its ``=`` form) before ``--``."""
    for elem in tail:
        if elem == "--":
            break
        if elem in names:
            return elem
        if elem.startswith("--") and "=" in elem:
            opt_name = elem.split("=", 1)[0]
            if opt_name in names:
                return opt_name
    return None


def _has_valid_chat_send_bot(tail: list[str]) -> bool:
    """Check Spec 31 section 5.3 step 4: ``--bot X`` (or ``--bot=X``) with ``X != 'father'``."""
    bot_values: list[str] = []
    i = 0
    n = len(tail)
    while i < n:
        elem = tail[i]
        if elem == "--":
            break
        if elem == "--bot":
            if i + 1 >= n:
                return False
            val = tail[i + 1]
            if not val or val.startswith("-"):
                return False
            bot_values.append(val)
            i += 2
            continue
        if elem.startswith("--bot="):
            val = elem[len("--bot=") :]
            if not val:
                return False
            bot_values.append(val)
        i += 1
    return bool(bot_values) and all(val != "father" for val in bot_values)


def check_father(argv: list[str], origin: str = "local") -> str:
    """Validate ``argv`` under the Father scope and ``origin`` (Spec 31 section 5.3).

    Returns the canonical command path or raises :class:`BotForbidden` or
    :class:`BotConfirmRequired`.
    """
    # 1. Resolve the command path as in Spec 30 4.4 step 2.
    path, k = resolve_command_path(argv)
    if path is None:
        raise bot_forbidden("father", "", "command")

    tail = argv[k:]

    # 2. Any element --home or starting with --home=: BOT_FORBIDDEN reason option.
    if _option_before_dd(tail, frozenset({"--home"})) is not None:
        raise bot_forbidden("father", path, "option", option="--home")

    # 3. Path-specific forbidden options.
    if path == "bots edit":
        bad_opt = _option_before_dd(tail, _BOTS_EDIT_FORBIDDEN_OPTIONS)
        if bad_opt is not None:
            raise bot_forbidden("father", path, "option", option=bad_opt)
    elif path == "bots create":
        bad_opt = _option_before_dd(tail, _BOTS_CREATE_FORBIDDEN_OPTIONS)
        if bad_opt is not None:
            raise bot_forbidden("father", path, "option", option=bad_opt)
    elif path == "runs export":
        bad_opt = _option_before_dd(tail, frozenset({"--out"}))
        if bad_opt is not None:
            raise bot_forbidden("father", path, "option", option=bad_opt)

    # 4. Path chat send: must contain --bot X (or --bot=X) with X != "father".
    if path == "chat send" and not _has_valid_chat_send_bot(tail):
        raise BotForbidden(
            _FATHER_DELEGATE_MESSAGE,
            details={
                "command": path,
                "reason": "option",
                "bot": "father",
                "option": "--bot",
            },
        )

    # 5. Path bots delete with --purge: BOT_CONFIRM_REQUIRED.
    if path == "bots delete" and _option_before_dd(tail, frozenset({"--purge"})) is not None:
        raise BotConfirmRequired(
            confirm_message(path, argv),
            details={"command": path, "reason": "confirm"},
        )

    # 6. Path in FATHER_DENY: forbidden; in FATHER_CONFIRM: confirm required.
    if path in FATHER_DENY:
        raise bot_forbidden("father", path, "command")
    if path in FATHER_CONFIRM:
        raise BotConfirmRequired(
            confirm_message(path, argv),
            details={"command": path, "reason": "confirm"},
        )

    # 7. Origin remote and path not in REMOTE_ALLOWED: BOT_CONFIRM_REQUIRED reason remote.
    if origin == "remote" and path not in REMOTE_ALLOWED:
        raise BotConfirmRequired(
            f"'{path}' is not available while the user chats from a phone; "
            "ask the user to run it at the PC",
            details={"command": path, "reason": "remote"},
        )

    # 8. Return the path.
    return path


__all__ = [
    "BOT",
    "BOT_SELF",
    "FATHER_ALLOWED",
    "FATHER_CONFIRM",
    "FATHER_DENY",
    "PLATFORM_READ",
    "REMOTE_ALLOWED",
    "bot_forbidden",
    "bot_rules",
    "check_bot",
    "check_father",
    "confirm_message",
    "parse_bot",
    "resolve_command_path",
]
