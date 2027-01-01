"""Tests for bot, head and chief scopes (Spec 31 5.2-5.3, Spec 32 5.2-5.5, 14.2)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from venue_double import CLASSES, serve

from vector_trading.cli import runner
from vector_trading.cli.main import root_command
from vector_trading.connectors.credentials import AccountDocument, FileStore
from vector_trading.connectors.models import Environment
from vector_trading.services.bots.departments import Departments
from vector_trading.services.bots.errors import BotConfirmRequired, BotForbidden
from vector_trading.services.bots.model import Bot, HarnessSettings
from vector_trading.services.bots.scopes import (
    BOT,
    BOT_SELF,
    FATHER_ALLOWED,
    FATHER_CONFIRM,
    FATHER_DENY,
    HEAD,
    PLATFORM_READ,
    REMOTE_ALLOWED,
    bot_rules,
    check_bot,
    check_father,
    check_head,
    confirm_message,
    head_rules,
    parse_bot,
)
from vector_trading.services.bots.store import BotStore
from vector_trading.services.remote.errors import CommandForbidden
from vector_trading.services.remote.scopes import GLOBAL_FLAGS, MOBILE, REFUSED, Rule
from vector_trading.services.settings import load_settings


def _find_command(root: Any, path: str) -> Any:
    cmd = root
    for part in path.split():
        cmd = cmd.commands[part]
    return cmd


def _make_bot(bot_id: str = "analyst", platform_access: str = "read") -> Bot:
    return Bot(
        id=bot_id,
        name=bot_id.capitalize(),
        description="Test bot",
        kind="bot",
        enabled=True,
        harness=HarnessSettings(name="claude", model="sonnet"),
        platform_access=platform_access,
        created_at="2026-11-22T05:00:00Z",
        updated_at="2026-11-22T05:00:00Z",
    )


def test_bot_rules_reflection_against_cli_registry() -> None:
    """Every rule in BOT exists in the registry with real options and valid positional counts."""
    root = root_command()
    reg = set(runner.REGISTRY.keys())
    assert set(BOT.keys()) <= reg
    assert set(BOT_SELF.keys()) & set(PLATFORM_READ.keys()) == set()
    assert set(BOT.keys()) == set(BOT_SELF.keys()) | set(PLATFORM_READ.keys())

    for path, rule in BOT.items():
        cmd = _find_command(root, path)

        real_options: dict[str, bool] = {}
        for param in getattr(cmd, "params", []):
            opts = getattr(param, "opts", None)
            if opts:
                is_flag = bool(getattr(param, "is_flag", False))
                for opt in opts:
                    if opt.startswith("--"):
                        real_options[opt] = is_flag

        for opt_name, opt_kind in rule.options.items():
            assert opt_name in real_options, f"Option {opt_name} not found in real command {path}"
            expected_flag = opt_kind == "flag"
            assert real_options[opt_name] == expected_flag, (
                f"Flag mismatch for {opt_name} in {path}: expected {expected_flag}, "
                f"got {real_options[opt_name]}"
            )

        if rule.bound_option is not None:
            assert rule.bound_option in rule.options

        args = [
            p for p in getattr(cmd, "params", []) if getattr(p, "param_type_name", "") == "argument"
        ]
        if not args:
            assert rule.min_positionals == 0
            assert rule.max_positionals == 0
        else:
            total_min = sum(
                1 for a in args if getattr(a, "required", False) and getattr(a, "nargs", 1) == 1
            )
            assert rule.min_positionals >= total_min
            if rule.bound_positional is not None:
                assert 0 <= rule.bound_positional < rule.min_positionals


def test_bot_unlisted_options_are_refused() -> None:
    """Every real option not in a BOT rule (including --home, --help, short opts) is refused."""
    root = root_command()
    bot = _make_bot("analyst", platform_access="read")

    for path, rule in BOT.items():
        cmd = _find_command(root, path)
        pos = ["analyst"] + ["arg"] * max(0, rule.min_positionals - 1)
        pos = pos[: rule.min_positionals]
        base_opts = ["--bot", "analyst"] if rule.bound_option == "--bot" else []

        with pytest.raises(BotForbidden) as exc:
            check_bot(
                [
                    *path.split(),
                    *base_opts,
                    "--home",
                    "/nonexistent",
                    *(["--", *pos] if pos else []),
                ],
                bot,
            )
        assert exc.value.reason == "option"
        assert exc.value.details["option"] == "--home"

        with pytest.raises(BotForbidden) as exc:
            check_bot([*path.split(), *base_opts, "--help", *(["--", *pos] if pos else [])], bot)
        assert exc.value.reason == "option"
        assert exc.value.details["option"] == "--help"

        with pytest.raises(BotForbidden) as exc:
            check_bot([*path.split(), *base_opts, "-h", *(["--", *pos] if pos else [])], bot)
        assert exc.value.reason == "syntax"

        for param in getattr(cmd, "params", []):
            opts = getattr(param, "opts", None)
            if not opts:
                continue
            for opt in opts:
                if opt in rule.options or opt in GLOBAL_FLAGS:
                    continue
                if opt.startswith("--"):
                    with pytest.raises(BotForbidden) as exc_opt:
                        check_bot(
                            [*path.split(), *base_opts, opt, "val", *(["--", *pos] if pos else [])],
                            bot,
                        )
                    assert exc_opt.value.reason in ("option", "syntax")
                elif opt.startswith("-") and len(opt) > 1:
                    with pytest.raises(BotForbidden) as exc_opt:
                        check_bot(
                            [*path.split(), *base_opts, opt, "val", *(["--", *pos] if pos else [])],
                            bot,
                        )
                    assert exc_opt.value.reason == "syntax"


@pytest.mark.parametrize(
    ("argv", "expected_path"),
    [
        (["bots", "show", "analyst"], "bots show"),
        (["bots", "agent", "show", "--", "analyst"], "bots agent show"),
        (["bots", "skills", "list", "analyst"], "bots skills list"),
        (["bots", "skills", "show", "analyst", "weekly"], "bots skills show"),
        (
            ["bots", "skills", "set", "--if-match", "abc", "--", "analyst", "weekly", "-"],
            "bots skills set",
        ),
        (["bots", "skills", "delete", "analyst", "weekly"], "bots skills delete"),
        (["bots", "memory", "list", "analyst"], "bots memory list"),
        (["bots", "memory", "show", "analyst"], "bots memory show"),
        (["bots", "memory", "show", "analyst", "notes.md"], "bots memory show"),
        (
            ["bots", "memory", "set", "--if-match", "abc", "--", "analyst", "notes.md", "-"],
            "bots memory set",
        ),
        (
            ["bots", "memory", "append", "--file", "notes.md", "--", "analyst", "remember this"],
            "bots memory append",
        ),
        (["bots", "memory", "delete", "analyst", "notes.md"], "bots memory delete"),
        (["bots", "files", "list", "--path", "reports", "--", "analyst"], "bots files list"),
        (
            ["bots", "files", "read", "--base64", "--", "analyst", "reports/a.txt"],
            "bots files read",
        ),
        (
            [
                "bots",
                "files",
                "write",
                "--base64",
                "--if-match",
                "abc",
                "--",
                "analyst",
                "reports/a.txt",
                "-",
            ],
            "bots files write",
        ),
        (
            ["bots", "files", "delete", "--recursive", "--", "analyst", "reports"],
            "bots files delete",
        ),
        (["chat", "sessions", "list", "--limit", "20", "--bot", "analyst"], "chat sessions list"),
        (["chat", "sessions", "show", "s_123"], "chat sessions show"),
        (["version", "--json"], "version"),
        (["runs", "list", "--page-size", "10"], "runs list"),
        (["ta", "list", "--query", "ema"], "ta list"),
        (["series-api"], "series-api"),
        (["metrics", "list"], "metrics list"),
    ],
)
def test_bot_scope_allows_own_and_platform_read_commands(
    argv: list[str],
    expected_path: str,
) -> None:
    """A bot with platform_access='read' may run all own-bot commands and PLATFORM_READ commands."""
    bot = _make_bot("analyst", platform_access="read")
    parsed = parse_bot(argv, bot)
    assert parsed.path == expected_path
    assert check_bot(argv, bot) == expected_path


@pytest.mark.parametrize(
    ("argv", "expected_command"),
    [
        (["bots", "show", "other"], "bots show"),
        (["bots", "show", "father"], "bots show"),
        (["bots", "agent", "show", "other"], "bots agent show"),
        (["bots", "skills", "list", "other"], "bots skills list"),
        (["bots", "skills", "show", "other", "weekly"], "bots skills show"),
        (["bots", "skills", "set", "other", "weekly", "-"], "bots skills set"),
        (["bots", "skills", "delete", "other", "weekly"], "bots skills delete"),
        (["bots", "memory", "list", "other"], "bots memory list"),
        (["bots", "memory", "show", "other"], "bots memory show"),
        (["bots", "memory", "set", "other", "notes.md", "-"], "bots memory set"),
        (["bots", "memory", "append", "other", "hi"], "bots memory append"),
        (["bots", "memory", "delete", "other", "notes.md"], "bots memory delete"),
        (["bots", "files", "list", "other"], "bots files list"),
        (["bots", "files", "read", "other", "a.txt"], "bots files read"),
        (["bots", "files", "write", "other", "a.txt", "-"], "bots files write"),
        (["bots", "files", "delete", "other", "a.txt"], "bots files delete"),
        (["chat", "sessions", "list"], "chat sessions list"),
        (["chat", "sessions", "list", "--limit", "10"], "chat sessions list"),
        (["chat", "sessions", "list", "--bot", "other"], "chat sessions list"),
        (["chat", "sessions", "list", "--bot", "father"], "chat sessions list"),
    ],
)
def test_bot_scope_bound_checks(argv: list[str], expected_command: str) -> None:
    """Commands bound to pos 0 or --bot refuse any other bot id or missing --bot with 'bound'."""
    bot = _make_bot("analyst", platform_access="read")
    with pytest.raises(BotForbidden) as exc:
        check_bot(argv, bot)
    assert exc.value.code == "BOT_FORBIDDEN"
    assert exc.value.reason == "bound"
    assert exc.value.details == {
        "command": expected_command,
        "reason": "bound",
        "bot": "analyst",
    }
    assert str(exc.value) == f"'{expected_command}' is not allowed for bot 'analyst' (bound)"


@pytest.mark.parametrize(
    "argv",
    [
        ["version"],
        ["runs", "list"],
        ["runs", "show", "r_1"],
        ["runs", "series", "r_1"],
        ["runs", "steps", "r_1"],
        ["runs", "compare", "r_1", "r_2"],
        ["alphas", "list"],
        ["alphas", "library"],
        ["alphas", "show", "sample_momentum"],
        ["alphas", "source", "sample_momentum"],
        ["profiles", "list"],
        ["profiles", "show", "binance_spot"],
        ["exec", "profiles", "list"],
        ["exec", "profiles", "show", "futures-even@1.0.0"],
        ["exec", "profiles", "check", "-"],
        ["data", "list"],
        ["data", "show", "sample_panel"],
        ["data", "preview", "sample_panel"],
        ["data", "stats", "sample_panel"],
        ["paper", "status"],
        ["paper", "table", "orders"],
        ["ta", "list"],
        ["series-api"],
        ["metrics", "list"],
    ],
)
def test_bot_scope_platform_access_none_refuses_with_access(argv: list[str]) -> None:
    """When platform_access is 'none', every PLATFORM_READ command is refused with reason 'access'."""
    bot = _make_bot("analyst", platform_access="none")
    assert set(bot_rules(bot).keys()) == set(BOT_SELF.keys())
    with pytest.raises(BotForbidden) as exc:
        check_bot(argv, bot)
    words = [" ".join(argv[:count]) for count in (3, 2, 1)]
    expected_cmd = next(path for path in words if path in PLATFORM_READ)
    assert exc.value.reason == "access"
    assert exc.value.details == {
        "command": expected_cmd,
        "reason": "access",
        "bot": "analyst",
    }
    assert str(exc.value) == f"'{expected_cmd}' is not allowed for bot 'analyst' (access)"


@pytest.mark.parametrize(
    ("argv", "expected_cmd", "expected_reason", "expected_msg"),
    [
        ([], "", "command", "this command is not allowed for bot 'analyst' (command)"),
        (["nonsense"], "", "command", "this command is not allowed for bot 'analyst' (command)"),
        (["--help"], "", "command", "this command is not allowed for bot 'analyst' (command)"),
        (["bots"] + ["x"] * 65, "", "size", "this command is not allowed for bot 'analyst' (size)"),
        (
            ["bots", "list"],
            "bots list",
            "command",
            "'bots list' is not allowed for bot 'analyst' (command)",
        ),
        (
            ["departments", "list"],
            "departments list",
            "command",
            "'departments list' is not allowed for bot 'analyst' (command)",
        ),
        (
            ["bots", "create", "scout"],
            "bots create",
            "command",
            "'bots create' is not allowed for bot 'analyst' (command)",
        ),
        (
            ["bots", "edit", "analyst", "--name", "New"],
            "bots edit",
            "command",
            "'bots edit' is not allowed for bot 'analyst' (command)",
        ),
        (
            ["bots", "agent", "set", "analyst", "-"],
            "bots agent set",
            "command",
            "'bots agent set' is not allowed for bot 'analyst' (command)",
        ),
        (
            ["bots", "agent", "reset", "analyst"],
            "bots agent reset",
            "command",
            "'bots agent reset' is not allowed for bot 'analyst' (command)",
        ),
        (
            ["chat", "send", "--new", "--", "new", "hi"],
            "chat send",
            "command",
            "'chat send' is not allowed for bot 'analyst' (command)",
        ),
        (
            ["chat", "search", "query"],
            "chat search",
            "command",
            "'chat search' is not allowed for bot 'analyst' (command)",
        ),
        (
            ["chat", "sessions", "home", "--bot", "analyst"],
            "chat sessions home",
            "command",
            "'chat sessions home' is not allowed for bot 'analyst' (command)",
        ),
        (
            ["chat", "sessions", "renew", "--bot", "analyst"],
            "chat sessions renew",
            "command",
            "'chat sessions renew' is not allowed for bot 'analyst' (command)",
        ),
        (
            ["chat", "sessions", "harness", "s_1", "--harness", "qwen"],
            "chat sessions harness",
            "command",
            "'chat sessions harness' is not allowed for bot 'analyst' (command)",
        ),
        (
            ["runs", "delete", "r_1"],
            "runs delete",
            "command",
            "'runs delete' is not allowed for bot 'analyst' (command)",
        ),
        (
            ["bots", "show"],
            "bots show",
            "positional",
            "'bots show' is not allowed for bot 'analyst' (positional)",
        ),
        (
            ["bots", "files", "list", "analyst", "--path=sub"],
            "bots files list",
            "syntax",
            "'bots files list' is not allowed for bot 'analyst' (syntax)",
        ),
        (
            ["bots", "files", "list", "analyst", "--path", "a", "--path", "b"],
            "bots files list",
            "repeated",
            "'bots files list' is not allowed for bot 'analyst' (repeated)",
        ),
        (
            ["bots", "files", "list", "analyst", "--path", "--json"],
            "bots files list",
            "value",
            "'bots files list' is not allowed for bot 'analyst' (value)",
        ),
    ],
)
def test_bot_scope_refusal_reasons_and_messages(
    argv: list[str],
    expected_cmd: str,
    expected_reason: str,
    expected_msg: str,
) -> None:
    """Every refusal path in the bot scope formats the exact error message and details."""
    bot = _make_bot("analyst", platform_access="read")
    with pytest.raises(BotForbidden) as exc:
        check_bot(argv, bot)
    assert exc.value.reason == expected_reason
    assert exc.value.details["command"] == expected_cmd
    assert exc.value.details["bot"] == "analyst"
    assert str(exc.value) == expected_msg


#: What the chief of staff may run while the person writes from a phone, written out: a row the
#: phone gains later is not an agent's (Spec 31 section 5.3 step 7).
AGENTS_REMOTE = {
    "activity list",
    "activity read",
    "alerts list",
    "alerts read",
    "alphas library",
    "alphas list",
    "alphas show",
    "alphas source",
    "bots agent show",
    "bots audit",
    "bots commands list",
    "bots files list",
    "bots files read",
    "bots list",
    "bots memory list",
    "bots memory show",
    "bots schedules board",
    "bots schedules config",
    "bots schedules list",
    "bots schedules log",
    "bots schedules pause",
    "bots schedules preview",
    "bots schedules resume",
    "bots schedules run",
    "bots schedules runs",
    "bots schedules show",
    "bots schedules status",
    "bots show",
    "bots skills list",
    "bots skills show",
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
    "connectors account",
    "connectors accounts",
    "connectors doctor",
    "connectors fills",
    "connectors halt",
    "connectors instruments",
    "connectors list",
    "connectors orders",
    "connectors show",
    "data list",
    "data preview",
    "data show",
    "data stats",
    "departments list",
    "departments show",
    "live drift",
    "paper pause",
    "paper resume",
    "paper status",
    "paper stop",
    "paper table",
    "exec profiles check",
    "exec profiles list",
    "exec profiles show",
    "exec profiles use",
    "profiles list",
    "profiles show",
    "runs compare",
    "runs list",
    "runs series",
    "runs show",
    "runs steps",
    "update check",
    "update install",
    "usage summary",
    "version",
}


def test_father_sets_partition_registry_and_remote_allowed_is_subset() -> None:
    """FATHER_ALLOWED, FATHER_CONFIRM, FATHER_DENY partition runner.REGISTRY; REMOTE_ALLOWED <= REGISTRY."""
    root_command()
    reg = set(runner.REGISTRY.keys())

    assert not (FATHER_ALLOWED & FATHER_CONFIRM)
    assert not (FATHER_ALLOWED & FATHER_DENY)
    assert not (FATHER_CONFIRM & FATHER_DENY)
    assert reg == (FATHER_ALLOWED | FATHER_CONFIRM | FATHER_DENY)

    assert reg >= REMOTE_ALLOWED
    assert set(REMOTE_ALLOWED) == AGENTS_REMOTE


@pytest.mark.parametrize(
    ("argv", "origin", "expected_path"),
    [
        (["bots", "list", "--json"], "local", "bots list"),
        (["bots", "create", "analyst", "--name", "Analyst"], "local", "bots create"),
        (["bots", "edit", "analyst", "--name", "New"], "local", "bots edit"),
        (["bots", "delete", "analyst"], "local", "bots delete"),
        (["departments", "create", "research"], "local", "departments create"),
        (["runs", "export", "r_1"], "local", "runs export"),
        (["backtest", "--alpha", "sample_momentum"], "local", "backtest"),
        (
            ["chat", "send", "--bot", "analyst", "--new", "--", "new", "run report"],
            "local",
            "chat send",
        ),
        (
            ["chat", "send", "--bot=analyst", "--new", "--", "new", "run report"],
            "local",
            "chat send",
        ),
        (["bots", "list", "--json"], "remote", "bots list"),
        (["bots", "agent", "show", "analyst"], "remote", "bots agent show"),
        (["bots", "skills", "list", "analyst"], "remote", "bots skills list"),
        (["bots", "skills", "show", "analyst", "weekly"], "remote", "bots skills show"),
        (["bots", "files", "list", "analyst"], "remote", "bots files list"),
        (["bots", "files", "read", "analyst", "a.txt"], "remote", "bots files read"),
        (["departments", "show", "research"], "remote", "departments show"),
        (["bots", "audit", "--limit", "20"], "remote", "bots audit"),
    ],
)
def test_father_scope_allowed_commands(
    argv: list[str],
    origin: str,
    expected_path: str,
) -> None:
    """Commands allowed for the Father return the canonical command path."""
    assert check_father(argv, origin) == expected_path


@pytest.mark.parametrize(
    ("argv", "expected_cmd", "expected_reason", "expected_opt", "expected_msg"),
    [
        # Step 1: unresolved command
        ([], "", "command", None, "this command is not allowed for bot 'father' (command)"),
        (
            ["unknown"],
            "",
            "command",
            None,
            "this command is not allowed for bot 'father' (command)",
        ),
        (["--help"], "", "command", None, "this command is not allowed for bot 'father' (command)"),
        # Step 2: --home or --home=
        (
            ["bots", "list", "--home", "/nonexistent"],
            "bots list",
            "option",
            "--home",
            "'bots list' is not allowed for bot 'father' (option)",
        ),
        (
            ["runs", "list", "--home=/nonexistent"],
            "runs list",
            "option",
            "--home",
            "'runs list' is not allowed for bot 'father' (option)",
        ),
        # Step 3: bots edit forbidden options
        (
            ["bots", "edit", "analyst", "--arg", "--yolo"],
            "bots edit",
            "option",
            "--arg",
            "'bots edit' is not allowed for bot 'father' (option)",
        ),
        (
            ["bots", "edit", "analyst", "--arg=--yolo"],
            "bots edit",
            "option",
            "--arg",
            "'bots edit' is not allowed for bot 'father' (option)",
        ),
        (
            ["bots", "edit", "analyst", "--clear-args"],
            "bots edit",
            "option",
            "--clear-args",
            "'bots edit' is not allowed for bot 'father' (option)",
        ),
        (
            ["bots", "edit", "analyst", "--platform-access", "none"],
            "bots edit",
            "option",
            "--platform-access",
            "'bots edit' is not allowed for bot 'father' (option)",
        ),
        (
            ["bots", "edit", "analyst", "--platform-access=none"],
            "bots edit",
            "option",
            "--platform-access",
            "'bots edit' is not allowed for bot 'father' (option)",
        ),
        # Step 3: bots create forbidden options
        (
            ["bots", "create", "analyst", "--arg", "--yolo"],
            "bots create",
            "option",
            "--arg",
            "'bots create' is not allowed for bot 'father' (option)",
        ),
        (
            ["bots", "create", "analyst", "--arg=--yolo"],
            "bots create",
            "option",
            "--arg",
            "'bots create' is not allowed for bot 'father' (option)",
        ),
        (
            ["bots", "create", "analyst", "--platform-access", "none"],
            "bots create",
            "option",
            "--platform-access",
            "'bots create' is not allowed for bot 'father' (option)",
        ),
        (
            ["bots", "create", "analyst", "--platform-access=none"],
            "bots create",
            "option",
            "--platform-access",
            "'bots create' is not allowed for bot 'father' (option)",
        ),
        # Step 3: runs export --out
        (
            ["runs", "export", "r_1", "--out", "/nonexistent/out.json"],
            "runs export",
            "option",
            "--out",
            "'runs export' is not allowed for bot 'father' (option)",
        ),
        (
            ["runs", "export", "r_1", "--out=/nonexistent/out.json"],
            "runs export",
            "option",
            "--out",
            "'runs export' is not allowed for bot 'father' (option)",
        ),
        # Step 4: chat send delegation rules
        (
            ["chat", "send", "--new", "--", "new", "hi"],
            "chat send",
            "option",
            "--bot",
            'the chief of staff delegates only to another bot: vth chat send --bot <id> --new -- new "<text>"',
        ),
        (
            ["chat", "send", "--bot", "father", "--new", "--", "new", "hi"],
            "chat send",
            "option",
            "--bot",
            'the chief of staff delegates only to another bot: vth chat send --bot <id> --new -- new "<text>"',
        ),
        (
            ["chat", "send", "--bot=father", "--new", "--", "new", "hi"],
            "chat send",
            "option",
            "--bot",
            'the chief of staff delegates only to another bot: vth chat send --bot <id> --new -- new "<text>"',
        ),
        (
            ["chat", "send", "--bot"],
            "chat send",
            "option",
            "--bot",
            'the chief of staff delegates only to another bot: vth chat send --bot <id> --new -- new "<text>"',
        ),
        (
            ["chat", "send", "--bot", "--new"],
            "chat send",
            "option",
            "--bot",
            'the chief of staff delegates only to another bot: vth chat send --bot <id> --new -- new "<text>"',
        ),
        # Step 6: FATHER_DENY
        (["serve"], "serve", "command", None, "'serve' is not allowed for bot 'father' (command)"),
        (["ui"], "ui", "command", None, "'ui' is not allowed for bot 'father' (command)"),
        (["tui"], "tui", "command", None, "'tui' is not allowed for bot 'father' (command)"),
        (
            ["remote", "pair"],
            "remote pair",
            "command",
            None,
            "'remote pair' is not allowed for bot 'father' (command)",
        ),
        (
            ["remote", "devices"],
            "remote devices",
            "command",
            None,
            "'remote devices' is not allowed for bot 'father' (command)",
        ),
        (
            ["remote", "revoke", "d_1"],
            "remote revoke",
            "command",
            None,
            "'remote revoke' is not allowed for bot 'father' (command)",
        ),
        (
            ["remote", "status"],
            "remote status",
            "command",
            None,
            "'remote status' is not allowed for bot 'father' (command)",
        ),
        (
            ["chat", "harnesses", "set", "claude", "--path", "/bin/echo"],
            "chat harnesses set",
            "command",
            None,
            "'chat harnesses set' is not allowed for bot 'father' (command)",
        ),
        (
            ["chat", "sessions", "home", "--bot", "analyst"],
            "chat sessions home",
            "command",
            None,
            "'chat sessions home' is not allowed for bot 'father' (command)",
        ),
        (
            ["chat", "sessions", "renew", "--bot", "analyst", "--if-home", "s_1"],
            "chat sessions renew",
            "command",
            None,
            "'chat sessions renew' is not allowed for bot 'father' (command)",
        ),
        (
            ["chat", "sessions", "harness", "s_1", "--harness", "qwen"],
            "chat sessions harness",
            "command",
            None,
            "'chat sessions harness' is not allowed for bot 'father' (command)",
        ),
        (
            ["data", "inspect", "/nonexistent/a.parquet"],
            "data inspect",
            "command",
            None,
            "'data inspect' is not allowed for bot 'father' (command)",
        ),
        (
            ["data", "validate", "sample_panel"],
            "data validate",
            "command",
            None,
            "'data validate' is not allowed for bot 'father' (command)",
        ),
    ],
)
def test_father_scope_forbidden_steps_1_to_4_and_6(
    argv: list[str],
    expected_cmd: str,
    expected_reason: str,
    expected_opt: str | None,
    expected_msg: str,
) -> None:
    """Steps 1 to 4 and step 6 (FATHER_DENY) raise BotForbidden with exact message and details."""
    with pytest.raises(BotForbidden) as exc:
        check_father(argv, "local")
    assert exc.value.code == "BOT_FORBIDDEN"
    assert exc.value.reason == expected_reason
    assert exc.value.details["command"] == expected_cmd
    assert exc.value.details["bot"] == "father"
    if expected_opt is not None:
        assert exc.value.details["option"] == expected_opt
    assert str(exc.value) == expected_msg


@pytest.mark.parametrize(
    ("argv", "expected_cmd"),
    [
        # Step 5: bots delete --purge
        (["bots", "delete", "analyst", "--purge"], "bots delete"),
        (["bots", "delete", "--purge", "analyst"], "bots delete"),
        # Step 6: every path in FATHER_CONFIRM
        (["paper", "start", "--alpha", "momentum", "--feed", "replay:sample_panel"], "paper start"),
        (["data", "download", "--source", "binance"], "data download"),
        (["data", "refresh", "sample_panel"], "data refresh"),
        (["data", "live"], "data live"),
        (["data", "quotes"], "data quotes"),
        (["data", "import", "my_data"], "data import"),
        (["data", "delete", "sample_panel"], "data delete"),
        (["runs", "delete", "r_1"], "runs delete"),
        (["alphas", "delete", "demo"], "alphas delete"),
        (["ohlcv", "delete", "--source", "binance"], "ohlcv delete"),
        (["ohlcv", "sync", "sample_panel"], "ohlcv sync"),
    ],
)
def test_father_scope_confirm_required_steps_5_and_6(
    argv: list[str],
    expected_cmd: str,
) -> None:
    """Step 5 (bots delete --purge) and step 6 (FATHER_CONFIRM) raise BotConfirmRequired."""
    with pytest.raises(BotConfirmRequired) as exc:
        check_father(argv, "local")
    assert exc.value.code == "BOT_CONFIRM_REQUIRED"
    assert exc.value.details == {"command": expected_cmd, "reason": "confirm"}
    assert str(exc.value) == confirm_message(expected_cmd, argv)


def test_confirm_message_exact_text_and_quoting() -> None:
    """BOT_CONFIRM_REQUIRED formats exact confirmation text with shlex.quote on each element."""
    argv = ["paper", "start", "--alpha", "momentum", "--feed", "replay:sample_panel"]
    assert confirm_message("paper start", argv) == (
        "'paper start' needs the user's confirmation; ask the user to run: "
        "vth paper start --alpha momentum --feed replay:sample_panel"
    )
    spaced = ["bots", "delete", "--purge", "my bot"]
    assert confirm_message("bots delete", spaced) == (
        "'bots delete' needs the user's confirmation; ask the user to run: "
        "vth bots delete --purge 'my bot'"
    )


@pytest.mark.parametrize(
    ("argv", "expected_cmd"),
    [
        (["bots", "create", "analyst"], "bots create"),
        (["bots", "edit", "analyst", "--name", "Analyst"], "bots edit"),
        (["bots", "enable", "analyst"], "bots enable"),
        (["bots", "disable", "analyst"], "bots disable"),
        (["bots", "delete", "analyst"], "bots delete"),
        (["bots", "move", "analyst", "--unassigned"], "bots move"),
        (["bots", "agent", "set", "analyst", "-"], "bots agent set"),
        (["bots", "agent", "reset", "analyst"], "bots agent reset"),
        (["bots", "skills", "set", "analyst", "weekly", "-"], "bots skills set"),
        (["bots", "skills", "delete", "analyst", "weekly"], "bots skills delete"),
        (["bots", "memory", "set", "analyst", "MEMORY.md", "-"], "bots memory set"),
        (["bots", "memory", "append", "analyst", "hi"], "bots memory append"),
        (["bots", "memory", "delete", "analyst", "notes.md"], "bots memory delete"),
        (["bots", "files", "write", "analyst", "a.txt", "-"], "bots files write"),
        (["bots", "files", "delete", "analyst", "a.txt"], "bots files delete"),
        (["departments", "create", "research"], "departments create"),
        (["departments", "edit", "research", "--name", "R"], "departments edit"),
        (["departments", "delete", "research"], "departments delete"),
        (["backtest", "--alpha", "sample_momentum"], "backtest"),
    ],
)
def test_father_scope_remote_origin_refuses_non_remote_allowed(
    argv: list[str],
    expected_cmd: str,
) -> None:
    """Step 7: when origin is 'remote', paths outside REMOTE_ALLOWED raise BotConfirmRequired."""
    with pytest.raises(BotConfirmRequired) as exc:
        check_father(argv, "remote")
    assert exc.value.code == "BOT_CONFIRM_REQUIRED"
    assert exc.value.details == {"command": expected_cmd, "reason": "remote"}
    assert str(exc.value) == (
        f"'{expected_cmd}' is not available while the user chats from a phone; "
        "ask the user to run it at the PC"
    )


#: The rows with which a phone sets up agents, and what the chief, a head and a worker answered to
#: them in a phone's chat before the phone had them.
PHONE_SETUP = (
    (
        "bots soul show scout",
        "BOT_CONFIRM_REQUIRED:remote",
        "BOT_CONFIRM_REQUIRED:remote",
        "allowed",
    ),
    (
        "bots soul set -- scout -",
        "BOT_CONFIRM_REQUIRED:remote",
        "BOT_CONFIRM_REQUIRED:remote",
        "BOT_FORBIDDEN:command",
    ),
    ("bots schedules preview --every 1h", "allowed", "allowed", "allowed"),
    (
        "bots schedules add --name A --every 1h -- scout -",
        "BOT_CONFIRM_REQUIRED:remote",
        "BOT_CONFIRM_REQUIRED:remote",
        "BOT_CONFIRM_REQUIRED:remote",
    ),
    ("bots templates list", "BOT_CONFIRM_REQUIRED:remote", "allowed", "allowed"),
    (
        "bots create --name Scout",
        "BOT_CONFIRM_REQUIRED:remote",
        "BOT_FORBIDDEN:bound",
        "BOT_FORBIDDEN:command",
    ),
    (
        "bots edit --name New -- scout",
        "BOT_CONFIRM_REQUIRED:remote",
        "BOT_CONFIRM_REQUIRED:remote",
        "BOT_FORBIDDEN:command",
    ),
    (
        "bots enable scout",
        "BOT_CONFIRM_REQUIRED:remote",
        "BOT_CONFIRM_REQUIRED:remote",
        "BOT_FORBIDDEN:command",
    ),
    (
        "bots disable scout",
        "BOT_CONFIRM_REQUIRED:remote",
        "BOT_CONFIRM_REQUIRED:remote",
        "BOT_FORBIDDEN:command",
    ),
    (
        "bots delete scout",
        "BOT_CONFIRM_REQUIRED:remote",
        "BOT_CONFIRM_REQUIRED:confirm",
        "BOT_FORBIDDEN:command",
    ),
    (
        "bots avatar --style 1 -- scout",
        "BOT_CONFIRM_REQUIRED:remote",
        "BOT_FORBIDDEN:command",
        "BOT_FORBIDDEN:command",
    ),
    ("bots skills list scout", "allowed", "allowed", "allowed"),
    ("bots skills show scout notes", "allowed", "allowed", "allowed"),
    (
        "bots skills enable scout notes",
        "BOT_CONFIRM_REQUIRED:remote",
        "BOT_FORBIDDEN:command",
        "BOT_FORBIDDEN:command",
    ),
    (
        "bots skills disable scout notes",
        "BOT_CONFIRM_REQUIRED:remote",
        "BOT_FORBIDDEN:command",
        "BOT_FORBIDDEN:command",
    ),
    (
        "chat sessions home --bot scout",
        "BOT_FORBIDDEN:command",
        "BOT_FORBIDDEN:command",
        "BOT_FORBIDDEN:command",
    ),
    (
        "chat sessions renew --bot scout",
        "BOT_FORBIDDEN:command",
        "BOT_FORBIDDEN:command",
        "BOT_FORBIDDEN:command",
    ),
    ("bots schedules pause --all", "allowed", "BOT_FORBIDDEN:option", "BOT_FORBIDDEN:option"),
    (
        "bots schedules resume --all",
        "BOT_CONFIRM_REQUIRED:confirm",
        "BOT_FORBIDDEN:option",
        "BOT_FORBIDDEN:option",
    ),
)


@pytest.mark.parametrize(("line", "chief", "head", "worker"), PHONE_SETUP, ids=lambda v: v[:24])
def test_an_agent_in_a_phones_chat_gains_no_row_of_the_phone(
    line: str, chief: str, head: str, worker: str
) -> None:
    """PHR-R1: the phone runs these rows itself; the answers to an agent stay the same."""
    argv = line.split()
    root_command()

    def answer(check: Callable[[], object]) -> str:
        try:
            check()
        except (BotForbidden, BotConfirmRequired) as refused:
            return f"{refused.code}:{refused.details['reason']}"
        return "allowed"

    assert answer(lambda: check_father(argv, "remote")) == chief
    assert answer(lambda: check_head(argv, "lead", "research", ["scout"], "remote")) == head
    assert (
        answer(lambda: check_bot(argv, "scout", platform_access="read", origin="remote")) == worker
    )


def test_head_rules_reflection_against_cli_registry() -> None:
    """Every HEAD row is a real command with real options and valid positional counts."""
    root = root_command()
    reg = set(runner.REGISTRY.keys())
    assert set(HEAD.keys()) <= reg

    for path, head in HEAD.items():
        assert head.rule.path == path
        assert 0 <= head.rule.min_positionals <= head.rule.max_positionals
        cmd = _find_command(root, path)

        real_options: dict[str, bool] = {}
        for param in getattr(cmd, "params", []):
            opts = getattr(param, "opts", None)
            if opts:
                is_flag = bool(getattr(param, "is_flag", False))
                for opt in opts:
                    if opt.startswith("--"):
                        real_options[opt] = is_flag

        for opt_name, opt_kind in head.rule.options.items():
            assert opt_name in real_options, f"Option {opt_name} not found in real command {path}"
            assert real_options[opt_name] == (opt_kind == "flag"), (
                f"Flag mismatch for {opt_name} in {path}"
            )

        for opt_name, _relation in head.option_binds:
            assert opt_name in head.rule.options
        for opt_name in head.required:
            assert opt_name in head.rule.options
        if head.exactly_one:
            assert head.positional is not None
            assert len(head.option_binds) == 1

        args = [
            p for p in getattr(cmd, "params", []) if getattr(p, "param_type_name", "") == "argument"
        ]
        if not args:
            assert head.rule.min_positionals == 0
        total_min = sum(
            1 for a in args if getattr(a, "required", False) and getattr(a, "nargs", 1) == 1
        )
        assert head.rule.min_positionals >= total_min
        if head.positional is not None and not head.exactly_one:
            assert head.rule.min_positionals >= 1


@pytest.mark.parametrize(
    ("argv", "expected_path"),
    [
        (["bots", "schedules", "list", "analyst"], "bots schedules list"),
        (["bots", "schedules", "show", "analyst", "daily"], "bots schedules show"),
        (
            [
                "bots",
                "schedules",
                "add",
                "analyst",
                "daily",
                "--every",
                "2h",
                "--prompt-file",
                "p.md",
            ],
            "bots schedules add",
        ),
        (
            [
                "bots",
                "schedules",
                "add",
                "--at",
                "2026-11-23 09:00",
                "--tz",
                "UTC",
                "--name",
                "Daily",
                "--paused",
                "--",
                "analyst",
                "daily",
            ],
            "bots schedules add",
        ),
        (
            [
                "bots",
                "schedules",
                "edit",
                "analyst",
                "daily",
                "--every",
                "1h",
                "--clear-model",
            ],
            "bots schedules edit",
        ),
        (["bots", "schedules", "pause", "analyst", "daily"], "bots schedules pause"),
        (["bots", "schedules", "resume", "analyst", "daily"], "bots schedules resume"),
        (["bots", "schedules", "delete", "analyst", "daily"], "bots schedules delete"),
        (["bots", "schedules", "run", "analyst", "daily", "--ndjson"], "bots schedules run"),
        (["bots", "schedules", "runs", "analyst"], "bots schedules runs"),
        (
            ["bots", "schedules", "runs", "analyst", "daily", "--limit", "10", "--status", "ok"],
            "bots schedules runs",
        ),
        (
            ["bots", "schedules", "preview", "--every", "2h", "--count", "3"],
            "bots schedules preview",
        ),
        (["bots", "schedules", "status"], "bots schedules status"),
        (["bots", "schedules", "config"], "bots schedules config"),
    ],
)
def test_worker_scope_allows_its_own_schedules(argv: list[str], expected_path: str) -> None:
    """A worker runs every schedules management row of Spec 32 5.3 on its own bot id."""
    bot = _make_bot("analyst", platform_access="read")
    assert parse_bot(argv, bot).path == expected_path
    assert check_bot(argv, bot) == expected_path


@pytest.mark.parametrize(
    "argv",
    [
        ["bots", "schedules", "list", "other"],
        ["bots", "schedules", "show", "other", "daily"],
        ["bots", "schedules", "add", "other", "daily", "--every", "2h"],
        ["bots", "schedules", "edit", "other", "daily", "--every", "2h"],
        ["bots", "schedules", "pause", "other", "daily"],
        ["bots", "schedules", "resume", "other", "daily"],
        ["bots", "schedules", "delete", "other", "daily"],
        ["bots", "schedules", "run", "other", "daily"],
        ["bots", "schedules", "runs", "other"],
    ],
)
def test_worker_scope_schedule_rows_are_bound_to_its_own_id(argv: list[str]) -> None:
    """Every worker schedule row that names a bot refuses another bot id with reason 'bound'."""
    bot = _make_bot("analyst", platform_access="read")
    with pytest.raises(BotForbidden) as exc:
        check_bot(argv, bot)
    assert exc.value.code == "BOT_FORBIDDEN"
    assert exc.value.reason == "bound"
    assert exc.value.details["bot"] == "analyst"


@pytest.mark.parametrize(
    ("argv", "origin", "expected_code", "expected_reason"),
    [
        (["bots", "schedules", "run", "analyst", "daily"], "schedule", "BOT_FORBIDDEN", "schedule"),
        (
            ["bots", "schedules", "add", "analyst", "daily", "--every", "2h"],
            "schedule",
            "BOT_CONFIRM_REQUIRED",
            "schedule",
        ),
        (
            ["bots", "schedules", "edit", "analyst", "daily", "--every", "2h"],
            "schedule",
            "BOT_CONFIRM_REQUIRED",
            "schedule",
        ),
        (
            ["bots", "schedules", "delete", "analyst", "daily"],
            "schedule",
            "BOT_CONFIRM_REQUIRED",
            "schedule",
        ),
        (
            ["bots", "schedules", "resume", "analyst", "daily"],
            "schedule",
            "BOT_CONFIRM_REQUIRED",
            "schedule",
        ),
        (
            ["bots", "schedules", "add", "analyst", "daily", "--every", "2h"],
            "remote",
            "BOT_CONFIRM_REQUIRED",
            "remote",
        ),
        (
            ["bots", "schedules", "edit", "analyst", "daily", "--every", "2h"],
            "remote",
            "BOT_CONFIRM_REQUIRED",
            "remote",
        ),
        (
            ["bots", "schedules", "delete", "analyst", "daily"],
            "remote",
            "BOT_CONFIRM_REQUIRED",
            "remote",
        ),
    ],
)
def test_worker_scope_origin_rules(
    argv: list[str],
    origin: str,
    expected_code: str,
    expected_reason: str,
) -> None:
    """Origin 'schedule' and 'remote' refuse the schedule rows of Spec 32 5.3."""
    bot = _make_bot("analyst", platform_access="read")
    with pytest.raises((BotForbidden, BotConfirmRequired)) as exc:
        check_bot(argv, bot, origin=origin)
    assert exc.value.code == expected_code
    assert exc.value.reason == expected_reason
    assert exc.value.details["command"] == " ".join(argv[:3])


@pytest.mark.parametrize(
    ("argv", "origin", "expected_path"),
    [
        (["bots", "schedules", "list", "analyst"], "schedule", "bots schedules list"),
        (
            ["bots", "schedules", "show", "analyst", "daily"],
            "schedule",
            "bots schedules show",
        ),
        (
            ["bots", "schedules", "pause", "analyst", "daily"],
            "schedule",
            "bots schedules pause",
        ),
        (["bots", "schedules", "runs", "analyst"], "schedule", "bots schedules runs"),
        (
            ["bots", "schedules", "preview", "--every", "2h"],
            "schedule",
            "bots schedules preview",
        ),
        (["bots", "schedules", "status"], "schedule", "bots schedules status"),
        (["bots", "schedules", "config"], "schedule", "bots schedules config"),
        (
            ["bots", "schedules", "run", "analyst", "daily"],
            "remote",
            "bots schedules run",
        ),
        (
            ["bots", "schedules", "resume", "analyst", "daily"],
            "remote",
            "bots schedules resume",
        ),
        (
            ["bots", "schedules", "pause", "analyst", "daily"],
            "remote",
            "bots schedules pause",
        ),
        (["bots", "schedules", "preview"], "remote", "bots schedules preview"),
    ],
)
def test_worker_scope_origins_allow_reads_and_stops(
    argv: list[str],
    origin: str,
    expected_path: str,
) -> None:
    """Scheduled runs may read and pause; a phone may run, resume and pause a schedule."""
    bot = _make_bot("analyst", platform_access="read")
    assert check_bot(argv, bot, origin=origin) == expected_path


@pytest.mark.parametrize(
    ("argv", "expected_code", "expected_reason", "expected_option"),
    [
        (
            ["chat", "send", "--bot", "scout", "--new", "--schedule", "s_1", "--", "new", "hi"],
            "BOT_FORBIDDEN",
            "option",
            "--schedule",
        ),
        (
            ["chat", "send", "--bot", "scout", "--new", "--schedule=s_1", "--", "new", "hi"],
            "BOT_FORBIDDEN",
            "option",
            "--schedule",
        ),
    ],
)
def test_father_scope_step_5a_refuses_chat_send_schedule(
    argv: list[str],
    expected_code: str,
    expected_reason: str,
    expected_option: str,
) -> None:
    """Step 5a: the chief never starts a scheduled turn."""
    with pytest.raises(BotForbidden) as exc:
        check_father(argv, "local")
    assert exc.value.code == expected_code
    assert exc.value.reason == expected_reason
    assert exc.value.details["option"] == expected_option


@pytest.mark.parametrize(
    "argv",
    [
        ["bots", "schedules", "config", "--max-concurrent", "4"],
        ["bots", "schedules", "config", "--max-concurrent=4"],
        ["bots", "schedules", "config", "--timezone", "UTC"],
        ["bots", "schedules", "config", "--timezone=UTC"],
        ["bots", "schedules", "resume", "--all"],
    ],
)
def test_father_scope_steps_5b_and_5c_require_confirmation(argv: list[str]) -> None:
    """Steps 5b and 5c: changing the scheduler or resuming everything needs the user."""
    with pytest.raises(BotConfirmRequired) as exc:
        check_father(argv, "local")
    assert exc.value.code == "BOT_CONFIRM_REQUIRED"
    assert exc.value.details == {
        "command": " ".join(argv[:3]),
        "reason": "confirm",
    }
    assert str(exc.value) == confirm_message(" ".join(argv[:3]), argv)


def test_father_scope_schedule_commands_without_options_are_allowed() -> None:
    """The read-only scheduler commands and a single resume stay allowed for the chief."""
    assert check_father(["bots", "schedules", "config"], "local") == "bots schedules config"
    assert check_father(["bots", "schedules", "status"], "local") == "bots schedules status"
    assert (
        check_father(["bots", "schedules", "resume", "analyst", "daily"], "local")
        == "bots schedules resume"
    )
    assert check_father(["bots", "schedules", "pause", "--all"], "local") == "bots schedules pause"


@pytest.mark.parametrize(
    ("argv", "expected_path"),
    [
        (["bots", "schedules", "pause", "--all"], "bots schedules pause"),
        (["bots", "schedules", "pause", "analyst", "daily"], "bots schedules pause"),
        (["bots", "schedules", "preview", "--every", "2h"], "bots schedules preview"),
        (["bots", "schedules", "status"], "bots schedules status"),
        (["bots", "schedules", "config"], "bots schedules config"),
        (["runs", "list"], "runs list"),
    ],
)
def test_father_scope_schedule_origin_allows_safe_commands(
    argv: list[str],
    expected_path: str,
) -> None:
    """Step 6a only refuses chaining and schedule changes; stopping stays safe."""
    assert check_father(argv, "schedule") == expected_path


@pytest.mark.parametrize(
    ("argv", "expected_code", "expected_reason", "expected_message"),
    [
        (
            ["chat", "send", "--bot", "scout", "--new", "--", "new", "t"],
            "BOT_FORBIDDEN",
            "schedule",
            "'chat send' is not allowed in a scheduled run (schedule)",
        ),
        (
            ["bots", "schedules", "run", "analyst", "daily"],
            "BOT_FORBIDDEN",
            "schedule",
            "'bots schedules run' is not allowed in a scheduled run (schedule)",
        ),
        (
            ["bots", "schedules", "add", "analyst", "daily", "--every", "2h"],
            "BOT_CONFIRM_REQUIRED",
            "schedule",
            "'bots schedules add' is not available in a scheduled run; "
            "ask the user to run: vth bots schedules add analyst daily --every 2h",
        ),
        (
            ["bots", "schedules", "edit", "analyst", "daily", "--every", "2h"],
            "BOT_CONFIRM_REQUIRED",
            "schedule",
            "'bots schedules edit' is not available in a scheduled run; "
            "ask the user to run: vth bots schedules edit analyst daily --every 2h",
        ),
        (
            ["bots", "schedules", "delete", "analyst", "daily"],
            "BOT_CONFIRM_REQUIRED",
            "schedule",
            "'bots schedules delete' is not available in a scheduled run; "
            "ask the user to run: vth bots schedules delete analyst daily",
        ),
        (
            ["bots", "schedules", "resume", "analyst", "daily"],
            "BOT_CONFIRM_REQUIRED",
            "schedule",
            "'bots schedules resume' is not available in a scheduled run; "
            "ask the user to run: vth bots schedules resume analyst daily",
        ),
    ],
)
def test_father_scope_step_6a_schedule_origin(
    argv: list[str],
    expected_code: str,
    expected_reason: str,
    expected_message: str,
) -> None:
    """Step 6a: a scheduled run cannot chain or change schedules without the user."""
    with pytest.raises((BotForbidden, BotConfirmRequired)) as exc:
        check_father(argv, "schedule")
    assert exc.value.code == expected_code
    assert exc.value.reason == expected_reason
    assert str(exc.value) == expected_message
    resolved = " ".join(argv[:2]) if argv[0] == "chat" else " ".join(argv[:3])
    assert exc.value.details["command"] == resolved


# ----- SOUL.md, the profile and the migration (Spec 39 section 5) -----

SOUL_READ = ("bots soul show", "bots profile show")
SOUL_WRITE = ("bots soul set", "bots soul reset")
PROFILE_COMMANDS = (*SOUL_READ, *SOUL_WRITE, "bots migrate")


def test_every_soul_profile_and_migrate_command_is_classified_in_every_scope() -> None:
    root_command()
    registry = set(runner.REGISTRY)
    assert set(PROFILE_COMMANDS) <= registry

    # a worker shows its own soul and profile; it never writes them or migrates
    assert set(SOUL_READ) <= set(BOT_SELF)
    assert not {*SOUL_WRITE, "bots migrate"} & (set(BOT_SELF) | set(PLATFORM_READ))
    for path in SOUL_READ:
        assert BOT_SELF[path].bound_positional == 0

    # a head shows its own and its members', writes only its members'; it never migrates
    assert HEAD["bots soul show"].positional == "self-or-member"
    assert HEAD["bots profile show"].positional == "self-or-member"
    assert HEAD["bots soul set"].positional == "member"
    assert HEAD["bots soul reset"].positional == "member"
    assert HEAD["bots soul set"].rule.options == {"--if-match": "str"}
    assert "bots migrate" not in HEAD

    # the chief runs them all but migrate, which only a person at a terminal runs
    assert {*SOUL_READ, *SOUL_WRITE} <= FATHER_ALLOWED
    assert "bots migrate" in FATHER_DENY
    assert "bots migrate" not in FATHER_ALLOWED | FATHER_CONFIRM

    # a person at a paired phone reads and writes a soul; the chief in its chat gets none of them
    phone = {"bots soul show", "bots soul set"}
    assert set(PROFILE_COMMANDS) & set(MOBILE) == phone
    assert set(PROFILE_COMMANDS) - phone <= set(REFUSED)
    assert not set(PROFILE_COMMANDS) & set(REMOTE_ALLOWED)

    # only migrate stays out of the gateway and so out of the desktop allow-list
    assert runner.REGISTRY["bots migrate"].gateway is False
    assert all(runner.REGISTRY[path].gateway for path in (*SOUL_READ, *SOUL_WRITE))


@pytest.mark.parametrize(
    ("argv", "expected_path"),
    [
        (["bots", "soul", "show", "analyst"], "bots soul show"),
        (["bots", "soul", "show", "--", "analyst"], "bots soul show"),
        (["bots", "profile", "show", "analyst"], "bots profile show"),
    ],
)
def test_a_bot_may_show_its_own_soul_and_profile_even_without_platform_access(
    argv: list[str], expected_path: str
) -> None:
    for access in ("read", "none"):
        bot = _make_bot("analyst", platform_access=access)
        assert check_bot(argv, bot) == expected_path


@pytest.mark.parametrize(
    ("argv", "expected_command", "reason"),
    [
        (["bots", "soul", "show", "other"], "bots soul show", "bound"),
        (["bots", "soul", "show", "father"], "bots soul show", "bound"),
        (["bots", "profile", "show", "other"], "bots profile show", "bound"),
        (["bots", "soul", "set", "analyst", "-"], "bots soul set", "command"),
        (
            ["bots", "soul", "set", "--if-match", "abc", "--", "analyst", "-"],
            "bots soul set",
            "command",
        ),
        (["bots", "soul", "reset", "analyst"], "bots soul reset", "command"),
        (["bots", "migrate"], "bots migrate", "command"),
        (["bots", "migrate", "--dry-run"], "bots migrate", "command"),
        (["bots", "migrate", "--rollback"], "bots migrate", "command"),
    ],
)
def test_a_bot_is_refused_other_bots_and_every_write_and_migrate(
    argv: list[str], expected_command: str, reason: str
) -> None:
    bot = _make_bot("analyst", platform_access="read")
    with pytest.raises(BotForbidden) as exc:
        check_bot(argv, bot)
    assert exc.value.reason == reason
    assert exc.value.details["command"] == expected_command
    assert str(exc.value) == f"'{expected_command}' is not allowed for bot 'analyst' ({reason})"


@pytest.mark.parametrize(
    ("argv", "expected_path"),
    [
        (["bots", "soul", "show", "scout"], "bots soul show"),
        (["bots", "soul", "show", "lead"], "bots soul show"),
        (["bots", "soul", "set", "scout", "-"], "bots soul set"),
        (["bots", "soul", "set", "--if-match", "abc", "--", "scout", "-"], "bots soul set"),
        (["bots", "soul", "reset", "quant"], "bots soul reset"),
        (["bots", "profile", "show", "scout"], "bots profile show"),
        (["bots", "profile", "show", "lead"], "bots profile show"),
    ],
)
def test_a_head_runs_the_soul_and_profile_commands_on_its_members(
    argv: list[str], expected_path: str
) -> None:
    bot = _make_bot("lead")
    assert check_head(argv, bot, "research", ("lead", "scout", "quant")) == expected_path


@pytest.mark.parametrize(
    ("argv", "expected_command", "reason"),
    [
        (["bots", "soul", "set", "lead", "-"], "bots soul set", "self"),
        (["bots", "soul", "reset", "lead"], "bots soul reset", "self"),
        (["bots", "soul", "set", "runner", "-"], "bots soul set", "department"),
        (["bots", "soul", "set", "father", "-"], "bots soul set", "department"),
        (["bots", "soul", "show", "runner"], "bots soul show", "department"),
        (["bots", "profile", "show", "father"], "bots profile show", "department"),
        (["bots", "migrate"], "bots migrate", "command"),
        (["bots", "migrate", "--rollback"], "bots migrate", "command"),
    ],
)
def test_a_head_is_refused_itself_other_departments_and_migrate(
    argv: list[str], expected_command: str, reason: str
) -> None:
    bot = _make_bot("lead")
    with pytest.raises(BotForbidden) as exc:
        check_head(argv, bot, "research", ("lead", "scout", "quant"))
    assert exc.value.reason == reason
    assert exc.value.details["command"] == expected_command


@pytest.mark.parametrize(
    ("argv", "expected_path"),
    [
        (["bots", "soul", "show", "analyst"], "bots soul show"),
        (["bots", "soul", "set", "analyst", "-"], "bots soul set"),
        (["bots", "soul", "set", "--if-match", "abc", "--", "father", "-"], "bots soul set"),
        (["bots", "soul", "reset", "analyst"], "bots soul reset"),
        (["bots", "profile", "show", "analyst"], "bots profile show"),
    ],
)
def test_the_chief_runs_the_soul_and_profile_commands_at_the_pc(
    argv: list[str], expected_path: str
) -> None:
    assert check_father(argv, "local") == expected_path


@pytest.mark.parametrize(
    "argv",
    [["bots", "migrate"], ["bots", "migrate", "--dry-run"], ["bots", "migrate", "--rollback"]],
)
def test_the_chief_may_never_migrate(argv: list[str]) -> None:
    with pytest.raises(BotForbidden) as exc:
        check_father(argv, "local")
    assert exc.value.reason == "command"
    assert str(exc.value) == "'bots migrate' is not allowed for bot 'father' (command)"
    with pytest.raises(BotForbidden):
        check_father(argv, "remote")


@pytest.mark.parametrize(
    "argv",
    [
        ["bots", "soul", "show", "analyst"],
        ["bots", "soul", "set", "analyst", "-"],
        ["bots", "soul", "reset", "analyst"],
        ["bots", "profile", "show", "analyst"],
    ],
)
def test_the_chief_is_sent_to_the_pc_when_the_user_is_on_a_phone(argv: list[str]) -> None:
    with pytest.raises(BotConfirmRequired) as exc:
        check_father(argv, "remote")
    assert exc.value.details["reason"] == "remote"


# -- alerts (Spec 30 section 14.8) ----------------------------------------------------------------


@pytest.mark.parametrize(
    "argv",
    [
        ["alerts", "list"],
        ["alerts", "list", "--limit", "0"],
        ["alerts", "read", "al_1"],
        ["alerts", "read", "--through", "--", "al_1"],
        ["activity", "list"],
        ["activity", "list", "--agent", "analyst"],
        ["activity", "read", "ev_1"],
        ["activity", "read", "--through", "--", "al_1", "ev_1"],
    ],
)
def test_no_bot_head_or_father_runs_an_alerts_or_activity_command(argv: list[str]) -> None:
    """A bot that marked an alert or its own event read would hide it from the person."""
    path = " ".join(argv[:2])
    root_command()
    assert path in FATHER_DENY
    assert path not in FATHER_ALLOWED | FATHER_CONFIRM
    for origin in ("local", "remote", "schedule"):
        with pytest.raises(BotForbidden):
            check_father(argv, origin)
        with pytest.raises(BotForbidden):
            check_head(argv, "lead", "research", ["analyst"], origin)
        for access in ("none", "read"):
            with pytest.raises(BotForbidden):
                check_bot(argv, "analyst", platform_access=access, origin=origin)


def test_no_scope_table_of_a_bot_or_a_head_holds_an_alerts_command() -> None:
    tables = (PLATFORM_READ, BOT_SELF, bot_rules(_make_bot("analyst", platform_access="read")))
    for table in (*tables, head_rules()):
        assert not [path for path in table if path.startswith(("alerts", "activity", "usage"))]


def test_the_usage_sums_are_the_chiefs_alone() -> None:
    argv = ["usage", "summary", "--by", "harness"]
    root_command()
    for origin in ("local", "remote", "schedule"):
        assert check_father(argv, origin) == "usage summary"
        with pytest.raises(BotForbidden):
            check_head(argv, "lead", "research", ["analyst"], origin)
        with pytest.raises(BotForbidden):
            check_bot(argv, "analyst", platform_access="read", origin=origin)


# -- the runs board, ids from names and the repeat options (D-129, D-130) ------------------------


def test_the_board_is_the_chiefs_alone_at_every_origin() -> None:
    argv = ["bots", "schedules", "board", "--range", "7d", "--bot", "analyst"]
    assert "bots schedules board" not in {*BOT, *BOT_SELF, *HEAD}
    for origin in ("local", "remote", "schedule"):
        assert check_father(argv, origin) == "bots schedules board"
        with pytest.raises(BotForbidden):
            check_bot(argv, _make_bot(), origin=origin)
        with pytest.raises(BotForbidden):
            check_head(argv, _make_bot("lead"), "research", ["lead", "analyst"], origin)


@pytest.mark.parametrize(
    "argv",
    [
        ["bots", "schedules", "add", "analyst", "--name", "Daily", "--every", "2h"],
        ["bots", "schedules", "add", "--name", "Daily", "--every", "2h", "--", "analyst", "-"],
        [
            "bots", "schedules", "add", "analyst", "weekly",
            "--repeat", "weekly", "--time", "09:00", "--days", "mon,wed",
        ],
        [
            "bots", "schedules", "edit", "analyst", "weekly",
            "--repeat", "monthly", "--time", "09:00", "--month-day", "15",
        ],
        ["bots", "schedules", "preview", "--repeat", "daily", "--time", "09:00"],
    ],
)  # fmt: skip
def test_a_worker_and_a_head_add_without_an_id_and_with_repeat(argv: list[str]) -> None:
    path = " ".join(argv[:3])
    assert check_bot(argv, _make_bot()) == path
    assert check_head(argv, _make_bot("lead"), "research", ["lead", "analyst"]) == path


@pytest.mark.parametrize(
    "argv",
    [
        ["bots", "schedules", "add", "--name", "Daily", "--every", "2h"],
        ["bots", "schedules", "add", "other", "--name", "Daily", "--every", "2h"],
        ["bots", "schedules", "add", "--name", "Daily", "--every", "2h", "--", "-"],
        ["bots", "schedules", "add", "--name", "Daily", "--", "other", "-"],
    ],
)
def test_adding_without_an_id_stays_bound_to_the_bot(argv: list[str]) -> None:
    with pytest.raises(BotForbidden):
        check_bot(argv, _make_bot())
    with pytest.raises(BotForbidden):
        check_head(argv, _make_bot("lead"), "research", ["lead", "analyst"])


def test_a_head_creates_a_bot_without_an_id_only_in_its_department() -> None:
    head = _make_bot("lead")
    argv = ["bots", "create", "--department", "research", "--name", "Scout"]
    assert check_head(argv, head, "research", ["lead"]) == "bots create"
    for refused in (
        ["bots", "create", "--name", "Scout"],
        ["bots", "create", "--department", "ops", "--name", "Scout"],
        ["bots", "create", "one", "two", "--department", "research"],
    ):
        with pytest.raises(BotForbidden):
            check_head(refused, head, "research", ["lead"])
    with pytest.raises(BotForbidden):
        check_bot(argv, _make_bot())
    with pytest.raises(BotConfirmRequired):
        check_head(argv, head, "research", ["lead"], "remote")


# -- the examples (Spec 18 sections 8.3 and 8.9) --------------------------------------------------


@pytest.mark.parametrize(
    "argv",
    [
        ["examples", "generate"],
        ["examples", "generate", "--force"],
        ["examples", "status"],
        ["examples", "list"],
        ["examples", "setup"],
        ["examples", "undo"],
    ],
)
def test_no_bot_or_head_runs_an_examples_command(argv: list[str]) -> None:
    """It creates bots and runs heavy work, which start at the PC."""
    root_command()
    assert " ".join(argv[:2]) in runner.REGISTRY
    for origin in ("local", "remote", "schedule"):
        with pytest.raises(BotForbidden):
            check_head(argv, _make_bot("lead"), "research", ["analyst"], origin)
        for access in ("none", "read"):
            with pytest.raises(BotForbidden):
                check_bot(argv, _make_bot(platform_access=access), origin=origin)


def test_the_chief_reads_the_examples_and_hands_setup_and_undo_to_the_person() -> None:
    for argv in (["examples", "generate"], ["examples", "generate", "--force"]):
        for origin in ("local", "remote", "schedule"):
            with pytest.raises(BotForbidden):
                check_father(argv, origin)
    for word in ("list", "status"):
        for origin in ("local", "schedule"):
            assert check_father(["examples", word, "--json"], origin) == f"examples {word}"
        with pytest.raises(BotConfirmRequired) as caught:
            check_father(["examples", word], "remote")
        assert caught.value.details["reason"] == "remote"
    for word in ("setup", "undo"):
        for origin in ("local", "remote", "schedule"):
            with pytest.raises(BotConfirmRequired) as caught:
                check_father(["examples", word], origin)
            assert str(caught.value).endswith(f"ask the user to run: vth examples {word}")


def test_no_scope_table_of_a_bot_or_a_head_holds_an_examples_command() -> None:
    reader = bot_rules(_make_bot("analyst", platform_access="read"))
    for table in (PLATFORM_READ, BOT_SELF, reader, head_rules()):
        assert not [path for path in table if path.startswith("examples")]


@pytest.mark.parametrize(
    "argv",
    [["strategies", "diff", "core@1", "core@2"], ["alphas", "versions", "mom"]],
)
def test_a_bot_with_platform_read_reads_a_diff_and_the_versions_of_an_alpha(
    argv: list[str],
) -> None:
    path = " ".join(argv[:2])
    assert check_bot(argv, _make_bot("analyst", platform_access="read")) == path
    with pytest.raises(BotForbidden):
        check_bot(argv, _make_bot("analyst", platform_access="none"))
    root_command()
    assert path in FATHER_ALLOWED
    check_father(argv, "local")
    with pytest.raises(BotConfirmRequired):
        check_father(argv, "remote")


@pytest.mark.parametrize(
    "argv",
    [
        ["strategies", "fit", "--request-json", "{}"],
        ["strategies", "holdout", "0123456789abcdef"],
        ["strategies", "save", "0123456789abcdef", "--name", "core"],
        ["strategies", "list"],
        ["strategies", "show", "core"],
        ["strategies", "reproduce", "core@1"],
        ["strategies", "history", "binance:main"],
        ["strategies", "assign", "binance:main", "core@1"],
        ["strategies", "assign", "binance:main", "--rollback", "--confirm", "ap_0123456789abcdef"],
        ["strategies", "unassign", "binance:main"],
        ["strategies", "returns", "--target", "BTCUSDT", "--candidates", "mom"],
        ["strategies", "methods"],
        ["strategies", "method-check", "-"],
        ["live", "slot", "binance:main", "--choices", "alpha"],
    ],
)
def test_no_bot_head_or_father_runs_the_other_strategy_commands(argv: list[str]) -> None:
    root_command()
    assert " ".join(argv[:2]) in FATHER_DENY
    for origin in ("local", "remote", "schedule"):
        with pytest.raises(BotForbidden):
            check_father(argv, origin)
        with pytest.raises(BotForbidden):
            check_head(argv, "lead", "research", ["analyst"], origin)
        for access in ("none", "read"):
            with pytest.raises(BotForbidden):
                check_bot(argv, "analyst", platform_access=access, origin=origin)


@pytest.mark.parametrize(
    "argv",
    [
        ["paper", "start", "--strategy", "core@1"],
        ["paper", "start", "--strategy=core@1", "--feed", "dataset:daily"],
        ["paper", "start", "--feed", "dataset:daily", "--strategy", "core@1"],
    ],
)
def test_the_father_cannot_run_paper_start_with_a_strategy(argv: list[str]) -> None:
    root_command()
    for origin in ("local", "remote", "schedule"):
        with pytest.raises(BotForbidden) as caught:
            check_father(argv, origin)
        assert caught.value.details["option"] == "--strategy"


def test_paper_start_without_a_strategy_still_asks_the_user() -> None:
    root_command()
    with pytest.raises(BotConfirmRequired):
        check_father(["paper", "start", "--alpha", "mom", "--feed", "dataset:daily"], "local")


# -- the data cache (Spec 27 section 12.7) ---------------------------------------------------------


@pytest.mark.parametrize(
    "argv",
    [
        ["data", "cache", "status"],
        ["data", "cache", "set", "--budget-mb", "0"],
        ["data", "cache", "clear"],
    ],
    ids=lambda argv: argv[2],
)
def test_no_bot_head_or_father_runs_a_data_cache_command(argv: list[str]) -> None:
    path = " ".join(argv[:3])
    root_command()
    assert path in FATHER_DENY
    assert path not in FATHER_ALLOWED | FATHER_CONFIRM
    for origin in ("local", "remote", "schedule"):
        with pytest.raises(BotForbidden):
            check_father(argv, origin)
        with pytest.raises(BotForbidden):
            check_head(argv, "lead", "research", ["analyst"], origin)
        for access in ("none", "read"):
            with pytest.raises(BotForbidden):
                check_bot(argv, "analyst", platform_access=access, origin=origin)


# -- SQL over a dataset and its export (Spec 27 sections 13 and 11.7) ------------------------------


@pytest.mark.parametrize(
    "argv",
    [
        ["data", "sql", "majors", "SELECT 1"],
        ["data", "export", "majors", "--stdout", "--base64"],
        ["data", "export", "majors", "--to", "elsewhere"],
    ],
    ids=["sql", "export-stdout", "export-to"],
)
def test_no_bot_head_or_father_runs_data_sql_or_export(argv: list[str]) -> None:
    path = " ".join(argv[:2])
    root_command()
    assert path in FATHER_DENY
    assert path not in FATHER_ALLOWED | FATHER_CONFIRM
    for origin in ("local", "remote", "schedule"):
        with pytest.raises(BotForbidden):
            check_father(argv, origin)
        with pytest.raises(BotForbidden):
            check_head(argv, "lead", "research", ["analyst"], origin)
        for access in ("none", "read"):
            with pytest.raises(BotForbidden):
                check_bot(argv, "analyst", platform_access=access, origin=origin)


# -- the symbol lists of the broker markets (Spec 27 section 15.6) ---------------------------------

LIST_READS = [
    ["data", "markets", "list"],
    ["data", "markets", "find", "binance_spot", "btc"],
]
LIST_CHANGES = [
    ["data", "markets", "set", "binance_spot", "BTCUSDT,ETHUSDT"],
    ["data", "markets", "reset", "binance_spot"],
]


@pytest.mark.parametrize("argv", LIST_READS, ids=lambda argv: argv[2])
def test_a_bot_with_read_access_and_the_chief_run_list_and_find(argv: list[str]) -> None:
    root_command()
    path = " ".join(argv[:3])
    assert path in PLATFORM_READ and path in BOT and path not in BOT_SELF
    assert path in FATHER_ALLOWED and path not in FATHER_CONFIRM | FATHER_DENY
    assert check_bot(argv, _make_bot("analyst", platform_access="read")) == path
    assert check_head(argv, _make_bot("lead"), "research", ["analyst"]) == path
    assert check_father(argv, "local") == path
    assert check_father(argv, "schedule") == path
    with pytest.raises(BotForbidden) as none:
        check_bot(argv, _make_bot("analyst", platform_access="none"))
    assert none.value.reason == "access"
    with pytest.raises(BotConfirmRequired) as remote:  # the user chats from a phone
        check_father(argv, "remote")
    assert remote.value.details["reason"] == "remote"


@pytest.mark.parametrize("argv", LIST_READS, ids=lambda argv: argv[2])
def test_list_and_find_take_no_option_and_the_exact_arguments(argv: list[str]) -> None:
    bot = _make_bot("analyst", platform_access="read")
    for extra in (["--home", "/elsewhere"], ["--db", "x"], ["--out", "x"]):
        with pytest.raises(BotForbidden) as refused:
            check_bot([*argv, *extra], bot)
        assert refused.value.reason == "option"
    with pytest.raises(BotForbidden):
        check_bot([*argv, "more", "words"], bot)
    with pytest.raises(BotForbidden):
        check_bot(argv[:-1] if len(argv) > 3 else [*argv, "x"], bot)


@pytest.mark.parametrize("argv", LIST_CHANGES, ids=lambda argv: argv[2])
def test_set_and_reset_need_the_user_and_no_other_bot_runs_them(argv: list[str]) -> None:
    root_command()
    path = " ".join(argv[:3])
    assert path in FATHER_CONFIRM and path not in FATHER_ALLOWED | FATHER_DENY
    assert path not in PLATFORM_READ and path not in BOT
    for origin in ("local", "remote", "schedule"):
        with pytest.raises(BotConfirmRequired) as asked:
            check_father(argv, origin)
        assert asked.value.details["reason"] == "confirm"
        assert str(asked.value) == confirm_message(path, argv)
        with pytest.raises(BotForbidden):
            check_head(argv, _make_bot("lead"), "research", ["analyst"], origin)
        for access in ("none", "read"):
            with pytest.raises(BotForbidden) as refused:
                check_bot(argv, "analyst", platform_access=access, origin=origin)
            assert refused.value.reason == "command"


# -- the desktop app's worker (Spec 28 APP-08) -------------------------------------------------------


@pytest.mark.parametrize("argv", [["worker"], ["worker", "--stdio"]], ids=["bare", "stdio"])
def test_no_bot_head_or_father_runs_the_desktop_worker(argv: list[str]) -> None:
    root_command()
    assert runner.REGISTRY["worker"].gateway is False
    assert "worker" in FATHER_DENY
    assert "worker" not in FATHER_ALLOWED | FATHER_CONFIRM
    for origin in ("local", "remote", "schedule"):
        with pytest.raises(BotForbidden):
            check_father(argv, origin)
        with pytest.raises(BotForbidden):
            check_head(argv, "lead", "research", ["analyst"], origin)
        for access in ("none", "read"):
            with pytest.raises(BotForbidden):
                check_bot(argv, "analyst", platform_access=access, origin=origin)


# -- the account trail (Spec 33 section 14.6, CCR-33-7) ---------------------------------------------


def test_the_father_reads_the_account_trail_as_it_reads_connectors_show() -> None:
    """``connectors log`` is a read for the Father alone: no bot scope, no phone."""
    root_command()
    assert runner.REGISTRY["connectors log"].gateway is True
    assert "connectors log" in FATHER_ALLOWED
    for other in (FATHER_CONFIRM, FATHER_DENY, PLATFORM_READ, REMOTE_ALLOWED):
        assert "connectors log" not in other
    assert "connectors show" in FATHER_ALLOWED
    assert check_father(["connectors", "log", "fake:main"], "local") == "connectors log"
    assert check_father(["connectors", "show", "fake"], "local") == "connectors show"


@pytest.mark.parametrize("access", ["none", "read"])
def test_no_bot_or_head_reads_the_account_trail(access: str) -> None:
    argv = ["connectors", "log", "fake:main"]
    with pytest.raises(BotForbidden):
        check_bot(argv, _make_bot("analyst", platform_access=access))
    with pytest.raises(BotForbidden):
        check_head(argv, "lead", "research", ["analyst"], "local")


# -- command schedules, run logs and registration (Spec 32 sections 5.3, 5.5, 10.16, 10.17) -------

TERMINAL_ARGVS = [
    ["bots", "commands", "add", "analyst", "login", "--program", "/bin/true"],
    ["bots", "commands", "add", "analyst", "login", "--program=/bin/true", "--json"],
    ["bots", "secrets", "set", "analyst", "API_KEY"],
]


@pytest.mark.parametrize("origin", ["local", "remote", "schedule"])
@pytest.mark.parametrize("argv", TERMINAL_ARGVS)
def test_no_bot_registers_a_command_or_a_secret(argv: list[str], origin: str) -> None:
    """Worker and chief alike: BOT_CONFIRM_REQUIRED reason terminal, with the command to type."""
    path = " ".join(argv[:3])
    for check in (
        lambda: check_bot(argv, _make_bot("analyst"), origin=origin),
        lambda: check_bot(argv, _make_bot("analyst", platform_access="none"), origin=origin),
        lambda: check_father(argv, origin),
    ):
        with pytest.raises(BotConfirmRequired) as caught:
            check()
        assert caught.value.details == {"command": path, "reason": "terminal"}
        assert str(caught.value).endswith(f"ask the user to type: vth {' '.join(argv)}")


def test_the_chief_reads_commands_and_logs_and_asks_for_removals() -> None:
    root_command()
    assert {"bots commands list", "bots schedules log"} <= FATHER_ALLOWED & REMOTE_ALLOWED
    assert "bots secrets list" in FATHER_DENY
    assert {
        "bots commands add",
        "bots commands remove",
        "bots secrets set",
        "bots secrets delete",
    } <= FATHER_CONFIRM
    assert check_father(["bots", "commands", "list", "analyst"]) == "bots commands list"
    log = ["bots", "schedules", "log", "analyst", "r.20260105T090000Z", "--tail", "9"]
    assert check_father(log, "remote") == "bots schedules log"
    add = ["bots", "schedules", "add", "analyst", "login", "--command", "x-y", "--every", "1d"]
    assert check_father(add) == "bots schedules add"
    for argv, origin, reason in (
        (["bots", "commands", "remove", "analyst", "login"], "local", "confirm"),
        (["bots", "secrets", "delete", "analyst", "API_KEY"], "local", "confirm"),
        (add, "remote", "remote"),
        (add, "schedule", "schedule"),
    ):
        with pytest.raises(BotConfirmRequired) as caught:
            check_father(argv, origin)
        assert caught.value.details["reason"] == reason
    with pytest.raises(BotForbidden):
        check_father(["bots", "secrets", "list", "analyst"])


def test_a_worker_adds_a_command_schedule_only_for_itself_and_only_at_the_pc() -> None:
    bot = _make_bot("analyst")
    add = ["bots", "schedules", "add", "analyst", "login", "--command", "x-y", "--every", "1d"]
    assert check_bot(add, bot) == "bots schedules add"
    assert check_bot([*add, "--dry-run"], bot) == "bots schedules add"
    edit = ["bots", "schedules", "edit", "analyst", "login", "--command", "x-z"]
    assert check_bot(edit, bot) == "bots schedules edit"
    with pytest.raises(BotForbidden) as caught:
        check_bot(["bots", "schedules", "add", "scout", "login", "--command", "x-y"], bot)
    assert caught.value.details["reason"] == "bound"
    for origin in ("remote", "schedule"):
        for argv in (add, [*add, "--dry-run"]):
            with pytest.raises(BotConfirmRequired) as confirm:
                check_bot(argv, bot, origin=origin)
            assert confirm.value.details["reason"] == origin


def test_a_worker_reads_its_own_commands_and_logs_only() -> None:
    bot = _make_bot("analyst", platform_access="none")
    log = ["bots", "schedules", "log", "analyst", "r.20260105T090000Z", "--tail", "3"]
    assert check_bot(log, bot) == "bots schedules log"
    assert check_bot(log, bot, origin="remote") == "bots schedules log"
    assert check_bot(["bots", "commands", "list", "analyst"], bot) == "bots commands list"
    for argv in (
        ["bots", "schedules", "log", "scout", "r.20260105T090000Z"],
        ["bots", "commands", "list", "scout"],
    ):
        with pytest.raises(BotForbidden) as caught:
            check_bot(argv, bot)
        assert caught.value.details["reason"] == "bound"
    for argv in (
        ["bots", "commands", "remove", "analyst", "login"],
        ["bots", "secrets", "list", "analyst"],
        ["bots", "secrets", "delete", "analyst", "API_KEY"],
    ):
        with pytest.raises(BotForbidden) as caught:
            check_bot(argv, bot)
        assert caught.value.details["reason"] == "command"


def test_the_new_paths_are_classified_in_every_scope() -> None:
    root_command()
    new = {
        "bots schedules log",
        "bots commands add",
        "bots commands list",
        "bots commands remove",
        "bots secrets set",
        "bots secrets list",
        "bots secrets delete",
    }
    assert new <= set(runner.REGISTRY)
    assert new <= set(REFUSED)
    assert not new & set(MOBILE)
    assert all(runner.REGISTRY[path].gateway for path in new)
    assert {"bots schedules log", "bots commands list"} <= set(BOT_SELF) & set(HEAD)


# -- the order commands of a demo account (FINAL-54) -------------------------------------------------

DEMO = "binance-demo:main"
TRADES = {
    "connectors submit": ["{}", "--order", "-", "--live"],
    "connectors cancel": ["{}", "--client-order-id", "c1"],
    "connectors halt": ["{}", "--reason", "news"],
    "live run": ["--connector", "{}", "--alpha", "a", "--dataset", "d", "--live"],
    "exec run": ["--account", "{}", "--symbol", "S", "--side", "buy", "--qty", "1"],
}


#: The commands that read what became of an order, and their options.
READS = {
    "connectors orders": ["{}", "--open"],
    "connectors fills": ["{}", "--since", "0"],
    "connectors positions": ["{}"],
    "connectors account": ["{}"],
    "connectors log": ["{}", "--limit", "5"],
}


def _trade(path: str, account: str) -> list[str]:
    return [*path.split(), *(word.format(account) for word in {**TRADES, **READS}[path])]


@pytest.fixture
def accounts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home with a demo account, a live one, and one of a connector nobody knows."""
    serve(monkeypatch, CLASSES["binance-demo"])
    at = datetime(2026, 12, 24, tzinfo=UTC)
    store = FileStore(tmp_path / "connectors", env={})
    for connector, environment in (
        ("binance-demo", Environment.SANDBOX),
        ("binance", Environment.LIVE),
        ("nobody", Environment.SANDBOX),
    ):
        store.save(AccountDocument(connector, "main", environment, created_at=at, updated_at=at))
    monkeypatch.setenv("VT_HOME", str(tmp_path))
    return tmp_path


def _decisions(argv: list[str], origin: str) -> list[str]:
    """What a worker, a head and the chief of staff get: ``allowed`` or the refusal's code."""
    bot = _make_bot("analyst")
    found = []
    for check in (
        lambda: check_bot(argv, bot, origin=origin),
        lambda: check_head(argv, bot, "desk", frozenset({"junior"}), origin=origin),
        lambda: check_father(argv, origin),
    ):
        try:
            check()
        except (BotForbidden, BotConfirmRequired) as refused:
            found.append(refused.code)
        else:
            found.append("allowed")
    return found


@pytest.mark.parametrize("mode", [None, "0", "1"])
@pytest.mark.parametrize("path", TRADES)
def test_every_agent_trades_a_demo_account_and_no_other(
    accounts: Path, monkeypatch: pytest.MonkeyPatch, path: str, mode: str | None
) -> None:
    if mode is None:
        monkeypatch.delenv("VT_DEMO_ONLY", raising=False)
    else:
        monkeypatch.setenv("VT_DEMO_ONLY", mode)
    asks = path in ("connectors cancel", "connectors halt")
    chief = "BOT_CONFIRM_REQUIRED" if asks else "BOT_FORBIDDEN"
    today = ["BOT_FORBIDDEN", "BOT_FORBIDDEN", chief]
    for origin in ("local", "schedule"):
        assert _decisions(_trade(path, DEMO), origin) == ["allowed"] * 3
        for other in ("binance:main", "nobody:main", "binance-demo:gone"):
            assert _decisions(_trade(path, other), origin) == today, (other, origin)
    assert "allowed" not in _decisions(_trade(path, DEMO), "remote")
    blind = _make_bot("analyst", platform_access="none")
    with pytest.raises(BotForbidden):
        check_bot(_trade(path, DEMO), blind)
    changed = {Environment.SANDBOX: "https://api.binance.com"}
    monkeypatch.setattr(CLASSES["binance-demo"], "base_urls", changed)
    assert _decisions(_trade(path, DEMO), "local") == today


@pytest.mark.parametrize(
    "words",
    [
        ["connectors", "submit", DEMO, "binance:main", "--live"],
        ["connectors", "submit", "binance:main", DEMO, "--live"],
        ["connectors", "submit", "--live", "--", "binance:main"],
        ["connectors", "submit", DEMO, "--live", "--live"],
        ["connectors", "submit", DEMO, "--order", "-", "--order", "other.json"],
        ["connectors", "submit", DEMO, "-x"],
        ["connectors", "submit", DEMO, "--account", DEMO],
        ["connectors", "submit", DEMO, "--home", "elsewhere"],
        ["connectors", "submit", DEMO, "--home=elsewhere"],
        ["connectors", "submit", "BINANCE-DEMO:main"],
        ["connectors", "submit", "binance-demo:Main"],
        ["connectors", "submit", f" {DEMO}"],
        ["connectors", "submit", f"{DEMO}\n"],
        ["connectors", "submit", f"'{DEMO}'"],
        ["connectors", "submit", "binance-demo"],
        ["connectors", "submit", "binance-demo:../binance-main"],
        ["connectors", "submit", "../binance-demo:main"],
        ["connectors", "submit", ""],
        ["connectors", "submit"],
        ["live", "run", "--connector", DEMO, "--connector", "binance:main"],
        ["live", "run", "--connector=binance:main", f"--connector={DEMO}"],
        ["live", "run", "--connector", DEMO, "--dry-run", "--live"],
        ["live", "run", "--connector", DEMO, "--strategy", "s@1"],
        ["live", "run", DEMO],
        ["exec", "run", f"--account={DEMO}", "--account=binance:main"],
        ["exec", "run", "--accoun", DEMO],
    ],
)
def test_a_line_that_leaves_the_account_in_doubt_is_decided_as_before(
    accounts: Path, words: list[str]
) -> None:
    for origin in ("local", "schedule"):
        assert "allowed" not in _decisions(words, origin)


def test_the_account_is_read_from_the_home_the_command_uses(
    accounts: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    line = _trade("connectors submit", DEMO)
    assert _decisions([*line[:2], "--json", *line[2:]], "local") == ["allowed"] * 3
    link = tmp_path / "link"
    link.symlink_to(accounts, target_is_directory=True)
    monkeypatch.setenv("VT_HOME", str(link))
    assert _decisions(line, "local") == ["allowed"] * 3
    for home in ("", f"{accounts} ", str(tmp_path / "nowhere")):
        monkeypatch.setenv("VT_HOME", home)
        assert "allowed" not in _decisions(line, "local"), home
    monkeypatch.delenv("VT_HOME")
    assert "allowed" not in _decisions(line, "local")


@pytest.mark.parametrize("home", ["{base}/desk ", " desk"], ids=["after", "before"])
def test_a_home_with_a_space_around_its_name_is_decided_as_before(
    home: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The command opens this home and finds the demo account in it. The guard reads its bot from the
    # stripped name, so from another home.
    monkeypatch.chdir(tmp_path)
    home = home.format(base=tmp_path)
    at = datetime(2026, 12, 24, tzinfo=UTC)
    store = FileStore(Path(home) / "connectors", env={})
    store.save(
        AccountDocument("binance-demo", "main", Environment.SANDBOX, created_at=at, updated_at=at)
    )
    monkeypatch.setenv("VT_HOME", home)
    assert load_settings().home == Path(home).resolve()
    assert store.load("binance-demo", "main").environment is Environment.SANDBOX
    assert "allowed" not in _decisions(_trade("connectors submit", DEMO), "local")


# -- the help of the order commands, and reading a demo account (FINAL-58) ---------------------------


@pytest.mark.parametrize("path", TRADES)
def test_every_agent_reads_the_help_of_an_order_command(accounts: Path, path: str) -> None:
    whole = [_trade(path, account) for account in (DEMO, "binance:main", "nobody:main")]
    for words in (path.split(), *whole):
        for origin in ("local", "schedule"):
            assert _decisions([*words, "--help"], origin) == ["allowed"] * 3, (words, origin)
        assert "allowed" not in _decisions([*words, "--help"], "remote")
    with pytest.raises(BotForbidden):
        check_bot([*path.split(), "--help"], _make_bot("analyst", platform_access="none"))


@pytest.mark.parametrize(
    "words",
    [
        ["connectors", "submit", "binance:main", "--live", "--order", "--help"],
        ["connectors", "cancel", "binance:main", "--client-order-id", "--help"],
        ["connectors", "halt", "binance:main", "--reason", "--help"],
        ["live", "run", "--connector", "binance:main", "--alpha", "--help"],
        ["exec", "run", "--account", "binance:main", "--symbol", "--help"],
        ["connectors", "halt", "--", "--help"],
        ["connectors", "submit", "-h"],
        ["connectors", "resume", "--help"],
        ["connectors", "add", "--help"],
    ],
)
def test_a_line_that_does_not_ask_an_order_command_for_help_is_decided_as_before(
    accounts: Path, words: list[str]
) -> None:
    for origin in ("local", "schedule"):
        assert "allowed" not in _decisions(words, origin)


@pytest.mark.parametrize("path", READS)
def test_every_agent_reads_a_demo_account_and_no_other(accounts: Path, path: str) -> None:
    """``connectors positions`` takes no account, so a worker still cannot run it."""
    before = ["BOT_FORBIDDEN", "BOT_FORBIDDEN", "allowed"]
    names_one = path != "connectors positions"
    for origin in ("local", "schedule"):
        allowed = ["allowed"] * 3 if names_one else before
        assert _decisions(_trade(path, DEMO), origin) == allowed
        for other in ("binance:main", "nobody:main", "binance-demo:gone"):
            assert _decisions(_trade(path, other), origin) == before, (other, origin)
        for words in (path.split(), [*path.split(), "--help"]):
            assert _decisions(words, origin) == before, words
        assert _decisions([*_trade(path, DEMO), "binance:main"], origin) == before
        elsewhere = _decisions([*_trade(path, DEMO), "--home", "elsewhere"], origin)
        assert elsewhere == ["BOT_FORBIDDEN"] * 3
    assert _decisions(_trade(path, DEMO), "remote")[:2] == ["BOT_FORBIDDEN"] * 2
    with pytest.raises(BotForbidden):
        check_bot(_trade(path, DEMO), _make_bot("analyst", platform_access="none"))


# ----- a schedule that a phone adds (Spec 30 section 3.9, D-150) -----

PHONE_ROLES = {"worker": "scout", "head": "lead"}


def _lines_of(rule: Rule, target: str) -> list[list[str]]:
    """Lines the parser takes for ``rule`` that name ``target``: with each option it has, and with
    the options that a scope binds or needs."""
    bot, department = ["--bot", target], ["--department", "research"]
    bases = [[], bot, [*bot, "--new"], ["--target", target], department]
    lines = []
    for base in bases:
        if not {word for word in base if word.startswith("--")} <= set(rule.options):
            continue
        extras: list[list[str]] = [[]]
        for name, kind in rule.options.items():
            if name not in base:
                extras.append([name] if kind == "flag" else [name, "1"])
        for count in range(rule.min_positionals, min(rule.max_positionals, 3) + 1):
            places = [target, "x1", "x2"][:count]
            lines += [[*rule.path.split(), *base, *extra, "--", *places] for extra in extras]
    return lines


def _may_run(role: str, origin: str) -> set[str]:
    """Every command of the registry that ``role`` may run with ``origin``, on a line of its own
    scope for itself or for a member, or on a demo account."""
    bot = _make_bot(PHONE_ROLES[role])
    rules = head_rules(bot) if role == "head" else bot_rules(bot)
    found = set()
    for path in runner.REGISTRY:
        lines = [path.split()]
        if path in rules:
            lines += [line for name in ("lead", "scout") for line in _lines_of(rules[path], name)]
        if path in TRADES or path in READS:
            lines.append(_trade(path, DEMO))
        for line in lines:
            try:
                if role == "head":
                    check_head(line, bot, "research", ["lead", "scout"], origin)
                else:
                    check_bot(line, bot, origin=origin)
            except (BotForbidden, BotConfirmRequired):
                continue
            found.add(path)
            break
    return found


@pytest.mark.parametrize("role", PHONE_ROLES)
def test_a_schedule_from_a_phone_has_the_rights_of_the_agents_phone_chat(
    accounts: Path, role: str
) -> None:
    """PHR-R16: and the orders and reads of a demo account, which every scheduled turn has. The
    phone sets up no schedule of an agent with more: that is done at the PC."""
    from vector_trading.server.routes.cli_stdin import allowed_call

    root_command()
    bots = BotStore(accounts, lambda: datetime(2026, 12, 26, tzinfo=UTC))
    bots.create("lead", name="Lead")
    bots.create("scout", name="Scout")
    desk = Departments(bots.root, lambda: datetime(2026, 12, 26, tzinfo=UTC))
    desk.create("research", name="Research")
    for bot_id in ("lead", "scout"):
        desk.add_member("research", bot_id)
    desk.edit("research", head="lead")

    chat, scheduled = _may_run(role, "remote"), _may_run(role, "schedule")
    assert {"bots show", "runs list"} <= chat & scheduled
    more = scheduled - chat - set(TRADES) - set(READS)
    line = ["bots", "schedules", "add", "--every", "1h", "--", PHONE_ROLES[role], "-"]
    if not more:
        assert allowed_call(line, "Report.", "mobile", bots.root)[0] == "bots schedules add"
        return
    with pytest.raises(CommandForbidden) as refused:
        allowed_call(line, "Report.", "mobile", bots.root)
    assert refused.value.reason == "agent"
