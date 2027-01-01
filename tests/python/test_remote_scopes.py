"""Tests for scope definitions and argv allow-list enforcement (Spec 30 §4.6, §8.1)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from vector_trading.cli import runner
from vector_trading.cli.main import root_command
from vector_trading.services.remote.audit_command import audit_command, resolve
from vector_trading.services.remote.errors import CommandForbidden
from vector_trading.services.remote.scopes import (
    GLOBAL_FLAGS,
    MOBILE,
    REFUSED,
    Parsed,
    Rule,
    check,
    parse,
)
from vector_trading.services.store import Store


def _find_command(root: Any, path: str) -> Any:
    cmd = root
    for part in path.split():
        cmd = cmd.commands[part]
    return cmd


def test_registry_coverage_and_disjointness() -> None:
    """1. set(REGISTRY) <= set(MOBILE) | REFUSED, set(MOBILE) <= set(REGISTRY),

    and the two sets are disjoint (Spec 30 §4.6).
    """
    root_command()
    reg = set(runner.REGISTRY.keys())
    mob = set(MOBILE.keys())
    ref = set(REFUSED)

    # All registered commands are either in MOBILE or REFUSED
    assert reg <= (mob | ref)
    # All MOBILE commands exist in REGISTRY
    assert mob <= reg
    # MOBILE and REFUSED are strictly disjoint
    assert (mob & ref) == set()


def test_rule_options_and_positionals_reflection() -> None:
    """2. Options exist on real command, flags match kind, positionals in valid range (Spec 30 §4.6)."""
    root = root_command()

    for path, rule in MOBILE.items():
        cmd = _find_command(root, path)

        # Map option name to (is_flag) using duck typing (Spec 30 §4.6)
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
                f"Flag mismatch for {opt_name} in {path}: expected {expected_flag}, got {real_options[opt_name]}"
            )

        # Check argument positionals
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


def test_unlisted_options_are_refused() -> None:
    """3. Every real option not in the rule (e.g. --home, --db, --help, short opts) is refused (Spec 30 §4.6)."""
    root = root_command()

    for path, rule in MOBILE.items():
        cmd = _find_command(root, path)
        # Dummy positionals if required
        pos = [
            "dummy_id" if "show" in path or "series" in path or "steps" in path else "arg"
        ] * rule.min_positionals

        # Test global options that mobile forbids: --home, --help, -h
        with pytest.raises(CommandForbidden) as exc:
            check(path.split() + ["--home", "/nonexistent"] + (["--", *pos] if pos else []))
        assert exc.value.reason == "option"
        assert exc.value.option == "--home"

        with pytest.raises(CommandForbidden) as exc:
            check(path.split() + ["--help"] + (["--", *pos] if pos else []))
        assert exc.value.reason == "option"

        with pytest.raises(CommandForbidden) as exc:
            check(path.split() + ["-h"] + (["--", *pos] if pos else []))
        assert exc.value.reason == "syntax"

        # Check every real option of the command not explicitly in rule.options
        for param in getattr(cmd, "params", []):
            opts = getattr(param, "opts", None)
            if opts:
                for opt in opts:
                    if opt in rule.options or opt in GLOBAL_FLAGS:
                        continue
                    if opt.startswith("--"):
                        with pytest.raises(CommandForbidden) as exc_opt:
                            check(path.split() + [opt, "val"] + (["--", *pos] if pos else []))
                        assert exc_opt.value.reason in ("option", "syntax")
                    elif opt.startswith("-") and len(opt) > 1:
                        with pytest.raises(CommandForbidden) as exc_opt:
                            check(path.split() + [opt, "val"] + (["--", *pos] if pos else []))
                        assert exc_opt.value.reason == "syntax"


@pytest.mark.parametrize(
    ("argv", "expected_path", "expected_reason", "expected_option"),
    [
        # Accepted cases
        (["runs", "list", "--page-size", "20"], "runs list", None, None),
        (["runs", "show", "--", "r_67341871"], "runs show", None, None),
        (
            [
                "chat",
                "send",
                "--ndjson",
                "--new",
                "--harness",
                "claude",
                "--",
                "new",
                "- a list item",
            ],
            "chat send",
            None,
            None,
        ),
        (
            [
                "chat",
                "send",
                "--ndjson",
                "--new",
                "--bot",
                "analyst",
                "--",
                "new",
                "hello bot",
            ],
            "chat send",
            None,
            None,
        ),
        (
            ["chat", "sessions", "new", "--bot", "analyst", "--title", "Weekly"],
            "chat sessions new",
            None,
            None,
        ),
        (
            ["chat", "sessions", "list", "--limit", "50", "--bot", "analyst"],
            "chat sessions list",
            None,
            None,
        ),
        (
            ["bots", "list", "--department", "research", "--unassigned"],
            "bots list",
            None,
            None,
        ),
        (["bots", "show", "--", "analyst"], "bots show", None, None),
        (["bots", "memory", "list", "--", "analyst"], "bots memory list", None, None),
        (
            ["bots", "memory", "show", "--", "analyst", "MEMORY.md"],
            "bots memory show",
            None,
            None,
        ),
        (["departments", "list"], "departments list", None, None),
        # 403 command
        (["runs", "delete", "r_1"], None, "command", None),
        (["chat", "harnesses", "set", "agy", "--arg", "--yolo"], None, "command", None),
        (["chat", "harnesses"], None, "command", None),
        (["runs", "--json", "list"], None, "command", None),
        (["nonsense"], None, "command", None),
        # a command word is exactly one word: no joined spellings
        (["runs list"], None, "command", None),
        (["runs", "list show"], None, "command", None),
        (["runs\tlist"], None, "command", None),
        # 403 option
        (["bots", "create", "analyst"], None, "positional", None),
        (["bots", "edit", "analyst", "--name", "A"], "bots edit", None, None),
        (["bots", "delete", "analyst"], "bots delete", None, None),
        (["bots", "agent", "show", "analyst"], None, "command", None),
        (["bots", "skills", "list", "analyst"], "bots skills list", None, None),
        (["bots", "files", "list", "analyst"], None, "command", None),
        (["bots", "audit"], None, "command", None),
        (["departments", "create", "research"], None, "command", None),
        (["departments", "show", "research"], None, "command", None),
        (["paper", "status", "--db", "/nonexistent/x.sqlite3"], None, "option", "--db"),
        (["runs", "show", "r_1", "--home", "/nonexistent"], None, "option", "--home"),
        (["runs", "list", "--pa", "1"], None, "option", "--pa"),
        (["runs", "list", "--ndjson"], None, "option", "--ndjson"),
        # 403 syntax
        (["runs", "list", "--page-size=5"], None, "syntax", None),
        (["chat", "send", "-h", "claude", "--", "new", "hi"], None, "syntax", None),
        # 403 repeated
        (["runs", "list", "--page", "1", "--page", "2"], None, "repeated", "--page"),
        # 403 value
        (["runs", "list", "--alpha", "--json"], None, "value", "--alpha"),
        # 403 positional
        (["runs", "list", "show"], None, "positional", None),
    ],
)
def test_spec_table_4_4(
    argv: list[str],
    expected_path: str | None,
    expected_reason: str | None,
    expected_option: str | None,
) -> None:
    """4. The adversarial test table of Spec 30 §4.4 as a parametrized test."""
    if expected_path is not None:
        assert check(argv) == expected_path
    else:
        with pytest.raises(CommandForbidden) as exc:
            check(argv)
        assert exc.value.reason == expected_reason
        if expected_option is not None:
            assert exc.value.option == expected_option


def test_subset_property_no_click_usage_errors(tmp_path: Path) -> None:
    """5. Subset property: accepted argvs never trigger click usage error (Spec 30 §4.6)."""
    from vector_trading.services.settings import load_settings

    root = root_command()
    cfg = load_settings({"VT_HOME": str(tmp_path / "home")}).ensure()
    store = Store(cfg.db_path)
    shared = runner.Shared(cfg, store, None, extra={})

    test_cases: list[list[str]] = [
        ["version", "--json"],
        ["runs", "list", "--page-size", "5", "--page", "1", "--asc"],
        ["runs", "list", "--sort", "total_return"],
        ["alphas", "list", "--json"],
        ["alphas", "library"],
        ["data", "list"],
        ["paper", "status"],
        ["chat", "harnesses", "list"],
        ["bots", "list", "--json"],
        ["departments", "list", "--json"],
        ["chat", "sessions", "list", "--limit", "10", "--bot", "father"],
    ]
    for argv in test_cases:
        # 1. Must pass check
        path = check(argv)
        assert path

        # 2. When run in process, should not produce usage errors
        res = runner.run_in_process(root, argv, shared=shared)
        if not res.get("ok"):
            # Should NOT be a click usage error about options
            msg = res.get("error", {}).get("message", "")
            assert "No such option" not in msg
            assert "requires an argument" not in msg


def test_parse_returns_parsed_positionals_and_options() -> None:
    """parse() returns Parsed with canonical path, positionals tuple, and options mapping."""
    rule = Rule(
        "bots files write",
        3,
        3,
        {"--base64": "flag", "--if-match": "str"},
        bound_positional=0,
    )
    assert rule.bound_positional == 0
    assert rule.bound_option is None

    parsed = parse(
        [
            "bots",
            "files",
            "write",
            "--base64",
            "--if-match",
            "deadbeef",
            "--json",
            "--",
            "analyst",
            "notes/a.txt",
            "-",
        ],
        {"bots files write": rule},
    )
    assert isinstance(parsed, Parsed)
    assert parsed.path == "bots files write"
    assert parsed.positionals == ("analyst", "notes/a.txt", "-")
    assert parsed.options == {"--base64": True, "--if-match": "deadbeef", "--json": True}


_REPO = Path(__file__).resolve().parents[2]

#: The paths a paired phone may run that touch the network or the PC install (Spec 30 §4.1).
_UPDATE_AND_CONNECTOR_PATHS = (
    "update check",
    "update install",
    "connectors list",
    "connectors accounts",
    "connectors show",
    "connectors doctor",
    "connectors account",
    "connectors instruments",
    "connectors orders",
    "connectors fills",
    "connectors halt",
)


def _app_argv(name: str) -> list[str]:
    """The argv constant ``name`` the phone app sends (``updateControl.ts``)."""
    source = (_REPO / "apps/mobile/src/features/settings/updateControl.ts").read_text()
    found = re.search(rf"export const {name} = \[([^\]]*)\] as const;", source)
    assert found is not None, name
    return re.findall(r'"([^"]*)"', found.group(1))


def test_phone_update_rules_take_only_the_options_the_app_sends() -> None:
    """A pre-release is chosen at the PC: the phone's update rules have no ``--prerelease``."""
    assert dict(MOBILE["update check"].options) == {"--force": "flag"}
    assert dict(MOBILE["update install"].options) == {"--force": "flag", "--ndjson": "flag"}
    assert check(_app_argv("PC_CHECK_ARGV")) == "update check"
    assert check(_app_argv("PC_INSTALL_ARGV")) == "update install"


@pytest.mark.parametrize(
    ("argv", "reason", "option"),
    [
        (["update", "install", "--prerelease"], "option", "--prerelease"),
        (["update", "install", "--force", "--ndjson", "--prerelease"], "option", "--prerelease"),
        (["update", "install", "--prerelease", "--force", "--ndjson"], "option", "--prerelease"),
        (["update", "install", "--json", "--prerelease"], "option", "--prerelease"),
        (["update", "install", "--pre"], "option", "--pre"),
        (["update", "install", "--prerelease=true"], "syntax", None),
        (["update", "install", "--force", "--prerelease=1"], "syntax", None),
        (["update", "install", "--", "--prerelease"], "positional", None),
        (["update", "install", "--force", "--force"], "repeated", "--force"),
        (["update", "check", "--prerelease"], "option", "--prerelease"),
        (["update", "check", "--force", "--prerelease"], "option", "--prerelease"),
        (["update", "check", "--prerelease=yes"], "syntax", None),
    ],
)
def test_phone_cannot_ask_for_a_prerelease(
    argv: list[str], reason: str, option: str | None
) -> None:
    with pytest.raises(CommandForbidden) as exc:
        check(argv)
    assert exc.value.command == " ".join(argv[:2])
    assert exc.value.reason == reason
    assert exc.value.option == option


def _spec_4_1_rows() -> dict[str, str]:
    """Command path -> allowed options cell of the Spec 30 §4.1 table."""
    text = (_REPO / "specs/30_MOBILE_REMOTE.md").read_text()
    section = text.split("### 4.1 ", 1)[1].split("### 4.2 ", 1)[0]
    rows: dict[str, str] = {}
    for line in section.splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) == 4 and cells[0].startswith("`"):
            rows[cells[0].strip("`")] = cells[2]
    return rows


def test_spec_4_1_lists_the_update_and_connector_rules() -> None:
    """Spec 30 §4.1 and ``MOBILE`` are one list for the PC update and the connector reads."""
    rows = _spec_4_1_rows()
    for path in _UPDATE_AND_CONNECTOR_PATHS:
        assert path in rows, path
        written = set(re.findall(r"`(--[a-z-]+) (?:flag|int|str)`", rows[path]))
        assert written == set(MOBILE[path].options), path


def test_father_from_a_phone_may_check_but_never_installs_a_prerelease() -> None:
    """The Father in a phone chat (Spec 31 §5.3 step 7) takes ``MOBILE``'s paths, not its options.

    So it may still run ``update check --prerelease``, a check only; ``update install`` with any
    options is refused by its confirm gate before the origin rule, and the user's phone cannot
    send ``--prerelease`` (Spec 30 §4.3).
    """
    from vector_trading.services.bots.errors import BotConfirmRequired
    from vector_trading.services.bots.scopes import REMOTE_ALLOWED, check_father

    assert {"update check", "update install"} <= REMOTE_ALLOWED
    assert check_father(["update", "check", "--prerelease"], "remote") == "update check"
    for argv in (
        ["update", "install", "--prerelease"],
        ["update", "install", "--force", "--ndjson"],
    ):
        with pytest.raises(BotConfirmRequired) as exc:
            check_father(argv, "remote")
        assert exc.value.details == {"command": "update install", "reason": "confirm"}
    with pytest.raises(CommandForbidden):
        check(["update", "install", "--prerelease"])


_REMOTE_COMMANDS = (
    ["remote", "pair"],
    ["remote", "devices"],
    ["remote", "revoke", "d_8f9a2b1c3d"],
    ["remote", "status"],
)


@pytest.mark.parametrize("argv", _REMOTE_COMMANDS, ids=lambda argv: argv[1])
def test_remote_commands_stay_refused_for_the_phone_and_the_bots(argv: list[str]) -> None:
    """The four commands are gateway commands, yet no phone or bot runs them (Spec 30 §5.6)."""
    from vector_trading.services.bots.errors import BotForbidden
    from vector_trading.services.bots.scopes import check_bot, check_father, check_head

    root_command()
    path = " ".join(argv[:2])
    assert runner.REGISTRY[path].gateway is True
    assert path in REFUSED
    assert path not in MOBILE
    with pytest.raises(CommandForbidden) as phone:
        check(argv)
    assert phone.value.reason == "command"

    for origin in ("local", "remote", "schedule"):
        with pytest.raises(BotForbidden):
            check_father(argv, origin)
        with pytest.raises(BotForbidden):
            check_head(argv, "lead", "research", ["analyst"], origin)
        for access in ("none", "read"):
            with pytest.raises(BotForbidden):
                check_bot(argv, "analyst", platform_access=access, origin=origin)


# -- alerts (Spec 30 section 14.8) ----------------------------------------------------------------


def test_the_phone_lists_and_marks_alerts() -> None:
    root_command()
    assert dict(MOBILE["alerts list"].options) == {
        "--unread": "flag",
        "--limit": "int",
        "--before": "str",
    }
    assert dict(MOBILE["alerts read"].options) == {"--through": "flag"}
    for argv in (
        ["alerts", "list"],
        ["alerts", "list", "--limit", "0"],
        ["alerts", "list", "--unread", "--before", "al_9"],
        ["alerts", "read", "al_1047"],
        ["alerts", "read", "--through", "--", "al_1047"],
    ):
        check(argv)


@pytest.mark.parametrize(
    "argv",
    [
        ["alerts", "read"],
        ["alerts", "read", "al_1", "al_2"],
        ["alerts", "read", "al_1", "--before", "al_2"],
        ["alerts", "read", "al_1", "--home", "/x"],
        ["alerts", "list", "al_1"],
        ["alerts", "list", "--through"],
        ["alerts", "delete", "al_1"],
    ],
)
def test_the_phone_gets_nothing_more_of_the_alerts(argv: list[str]) -> None:
    with pytest.raises(CommandForbidden):
        check(argv)


def test_spec_4_1_lists_the_alerts_rules() -> None:
    rows = _spec_4_1_rows()
    for path in ("alerts list", "alerts read"):
        written = set(re.findall(r"`(--[a-z-]+) (?:flag|int|str)`", rows[path]))
        assert written == set(MOBILE[path].options), path


# -- activity and usage (Spec 30 section 14.14) ---------------------------------------------------


def test_the_phone_lists_and_marks_the_activity_and_reads_the_usage() -> None:
    root_command()
    assert {
        path: (
            MOBILE[path].min_positionals,
            MOBILE[path].max_positionals,
            dict(MOBILE[path].options),
        )
        for path in ("activity list", "activity read", "usage summary")
    } == {
        "activity list": (0, 0, {"--unread": "flag", "--limit": "int", "--agent": "str"}),
        "activity read": (1, 2, {"--through": "flag"}),
        "usage summary": (0, 0, {"--by": "str", "--since": "str", "--until": "str"}),
    }
    for argv in (
        ["activity", "list", "--unread", "--limit", "50", "--agent", "analyst"],
        ["activity", "read", "--", "ev_31"],
        ["activity", "read", "--through", "--", "al_9", "ev_31"],
        ["usage", "summary", "--by", "day", "--since", "2026-12-01T00:00:00Z"],
    ):
        assert check(argv) == " ".join(argv[:2])


@pytest.mark.parametrize(
    "argv",
    [
        ["activity", "list", "ev_1"],
        ["activity", "list", "--home", "/x"],
        ["activity", "list", "--ndjson"],
        ["activity", "read"],
        ["activity", "read", "al_1", "ev_1", "ev_2"],
        ["activity", "read", "ev_1", "--agent", "analyst"],
        ["activity", "delete", "ev_1"],
        ["usage", "summary", "claude"],
        ["usage", "summary", "--by", "day", "--home", "/x"],
        ["usage", "limits"],
    ],
)
def test_the_phone_gets_nothing_more_of_activity_and_usage(argv: list[str]) -> None:
    root_command()
    with pytest.raises(CommandForbidden):
        check(argv)


def test_spec_4_1_lists_the_activity_and_usage_rules() -> None:
    rows = _spec_4_1_rows()
    for path in ("activity list", "activity read", "usage summary"):
        written = set(re.findall(r"`(--[a-z-]+) (?:flag|int|str)`", rows[path]))
        assert written == set(MOBILE[path].options), path


# -- the live halt from the phone (Spec 30 section 13.2, D-111) ----------------------------------

#: What the app sends: the reason first, the account after ``--`` (section 6.4).
HALT_ARGV = ["connectors", "halt", "--reason", "halted from work phone", "--", "binance:main"]


def test_the_phone_may_halt_an_account_with_a_reason() -> None:
    assert check(HALT_ARGV) == "connectors halt"
    assert check(["connectors", "halt", "--", "binance:main"]) == "connectors halt"
    assert check(["connectors", "halt", "--json", "--", "binance:main"]) == "connectors halt"
    rule = MOBILE["connectors halt"]
    assert (rule.min_positionals, rule.max_positionals) == (1, 1)
    assert dict(rule.options) == {"--reason": "str"}
    assert "connectors halt" not in REFUSED


@pytest.mark.parametrize(
    ("argv", "reason", "option"),
    [
        (["connectors", "halt"], "positional", None),
        (["connectors", "halt", "--", "a:b", "c:d"], "positional", None),
        (["connectors", "halt", "--reason=x", "--", "a:b"], "syntax", None),
        (["connectors", "halt", "--reason"], "syntax", "--reason"),
        (["connectors", "halt", "--reason", "--json", "--", "a:b"], "value", "--reason"),
        (
            ["connectors", "halt", "--reason", "a", "--reason", "b", "--", "a:b"],
            "repeated",
            "--reason",
        ),
        (["connectors", "halt", "--home", "x", "--", "a:b"], "option", "--home"),
        (["connectors", "halt", "--db", "x", "--", "a:b"], "option", "--db"),
        (["connectors", "halt", "--yes", "--", "a:b"], "option", "--yes"),
        (["connectors", "halt", "-r", "x", "--", "a:b"], "syntax", None),
    ],
)
def test_the_halt_row_takes_one_account_and_only_a_reason(
    argv: list[str], reason: str, option: str | None
) -> None:
    with pytest.raises(CommandForbidden) as exc:
        check(argv)
    assert exc.value.reason == reason
    assert exc.value.option == option


@pytest.mark.parametrize(
    "path",
    ["resume", "enable", "disable", "add", "auth", "remove", "submit", "cancel"],
)
def test_the_phone_can_stop_an_account_and_never_start_one(path: str) -> None:
    """Stopping is the one write: ``resume`` and the rest stay refused, by name (D-111)."""
    full = f"connectors {path}"
    assert full in REFUSED
    assert full not in MOBILE
    with pytest.raises(CommandForbidden) as exc:
        check(["connectors", path, "--", "binance:main"])
    assert exc.value.reason == "command"
    assert exc.value.command == full


def test_the_phone_is_refused_the_account_trail() -> None:
    """``connectors log`` is a gateway command for the PC, and no phone may read it (D-134)."""
    root_command()
    assert runner.REGISTRY["connectors log"].gateway is True
    assert "connectors log" in REFUSED
    assert "connectors log" not in MOBILE
    with pytest.raises(CommandForbidden) as exc:
        check(["connectors", "log", "--", "binance:main"])
    assert (exc.value.reason, exc.value.command) == ("command", "connectors log")


def test_the_connector_writes_of_the_phone_are_halt_alone() -> None:
    writes = {p for p in (*MOBILE, *REFUSED) if p.startswith("connectors ")} - {
        "connectors list",
        "connectors show",
        "connectors accounts",
        "connectors doctor",
        "connectors account",
        "connectors instruments",
        "connectors orders",
        "connectors fills",
        "connectors log",  # a read, refused to the phone by name (CCR-33-7)
        "connectors watch",  # a read, refused to the phone by name (FINAL-7202)
        "connectors positions",  # reads, refused to the phone by name until it has a screen
        "connectors venues",
    }
    assert writes & set(MOBILE) == {"connectors halt"}
    assert writes - set(MOBILE) == {
        f"connectors {name}"
        for name in (
            "add",
            "auth",
            "enable",
            "disable",
            "resume",
            "remove",
            "submit",
            "cancel",
            "test",
        )
    }


def test_spec_4_2_names_the_connector_commands_the_phone_cannot_run() -> None:
    text = (_REPO / "specs/30_MOBILE_REMOTE.md").read_text()
    section = text.split("### 4.2 ", 1)[1].split("### 4.3 ", 1)[0]
    for name in ("add", "auth", "enable", "disable", "resume", "remove", "submit", "cancel"):
        assert f"`connectors {name}`" in section, name


def test_the_father_in_a_phone_chat_still_confirms_a_halt() -> None:
    """``halt`` joined ``MOBILE`` and so ``REMOTE_ALLOWED``; the Father's confirm gate stays."""
    from vector_trading.services.bots.errors import BotConfirmRequired
    from vector_trading.services.bots.scopes import FATHER_CONFIRM, REMOTE_ALLOWED, check_father

    assert "connectors halt" in REMOTE_ALLOWED
    assert "connectors halt" in FATHER_CONFIRM
    for origin in ("local", "remote"):
        with pytest.raises(BotConfirmRequired) as exc:
            check_father(HALT_ARGV, origin)
        assert exc.value.details["command"] == "connectors halt"
        assert exc.value.details["reason"] == "confirm"


# -- the runs board (Spec 32 section 11.1) --------------------------------------------------------


def test_the_phone_is_refused_the_runs_board() -> None:
    root_command()
    assert runner.REGISTRY["bots schedules board"].gateway is True
    assert "bots schedules board" in REFUSED
    assert "bots schedules board" not in MOBILE
    with pytest.raises(CommandForbidden):
        check(["bots", "schedules", "board"])
    with pytest.raises(CommandForbidden):
        check(["bots", "schedules", "board", "--range", "7d"])


# -- generate examples (Spec 18 section 8.3) ------------------------------------------------------


@pytest.mark.parametrize(
    "argv",
    [
        ["examples", "generate"],
        ["examples", "generate", "--force"],
        ["examples", "generate", "--ndjson"],
        ["examples", "status"],
        ["examples", "list"],
        ["examples", "setup"],
        ["examples", "setup", "--ndjson"],
        ["examples", "undo"],
    ],
)
def test_the_phone_is_refused_every_examples_command(argv: list[str]) -> None:
    root_command()
    path = " ".join(argv[:2])
    assert runner.REGISTRY[path].gateway is True
    assert path in REFUSED
    assert path not in MOBILE
    for scope in ("mobile", "operator", "worker"):
        with pytest.raises(CommandForbidden):
            check(argv, scope)


STRATEGY_PATHS = (
    "strategies fit",
    "strategies holdout",
    "strategies save",
    "strategies list",
    "strategies show",
    "strategies diff",
    "strategies reproduce",
    "strategies history",
    "strategies assign",
    "strategies unassign",
    "strategies method-check",
    "strategies methods",
    "strategies returns",
    "live slot",
    "alphas versions",
)


@pytest.mark.parametrize(
    "argv",
    [
        ["strategies", "fit", "--request-json", "{}"],
        ["strategies", "holdout", "0123456789abcdef"],
        ["strategies", "save", "0123456789abcdef", "--name", "core"],
        ["strategies", "list"],
        ["strategies", "show", "core"],
        ["strategies", "diff", "core@1", "core@2"],
        ["strategies", "reproduce", "core@1"],
        ["strategies", "history", "binance:main"],
        ["strategies", "assign", "binance:main", "core@1"],
        ["strategies", "assign", "binance:main", "--rollback"],
        ["strategies", "assign", "binance:main", "core@1", "--confirm", "ap_0123456789abcdef"],
        ["strategies", "unassign", "binance:main"],
        ["strategies", "unassign", "binance:main", "--confirm", "ap_0123456789abcdef"],
        ["strategies", "returns", "--target", "BTCUSDT", "--candidates", "mom"],
        ["strategies", "methods"],
        ["strategies", "method-check", "-"],
        ["live", "slot", "binance:main"],
        ["alphas", "versions", "mom"],
        ["alphas", "source", "mom", "--hash", "0123456789abcdef"],
    ],
)
def test_the_phone_reaches_no_strategy_command_and_no_stored_source(argv: list[str]) -> None:
    with pytest.raises(CommandForbidden):
        check(argv)


def test_assign_and_unassign_run_at_the_pc_and_never_on_the_phone() -> None:
    """Spec 40 section 10.4: the phone only halts; the gateway in local mode serves the PC."""
    root_command()
    for path in ("strategies assign", "strategies unassign"):
        assert runner.REGISTRY[path].gateway is True
        assert path in REFUSED and path not in MOBILE


def test_the_strategy_commands_are_all_refused() -> None:
    root_command()
    assert set(STRATEGY_PATHS) <= REFUSED
    assert {p for p in runner.REGISTRY if p.startswith("strategies ")} <= REFUSED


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
def test_the_data_cache_commands_are_refused_to_the_phone(argv: list[str]) -> None:
    root_command()
    path = " ".join(argv[:3])
    assert runner.REGISTRY[path].gateway is True
    assert path in REFUSED
    assert path not in MOBILE
    with pytest.raises(CommandForbidden) as phone:
        check(argv)
    assert phone.value.reason == "command"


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
def test_data_sql_and_export_are_refused_to_the_phone(argv: list[str]) -> None:
    root_command()
    path = " ".join(argv[:2])
    assert runner.REGISTRY[path].gateway is True
    assert path in REFUSED
    assert path not in MOBILE
    with pytest.raises(CommandForbidden) as phone:
        check(argv)
    assert phone.value.reason == "command"


# -- the symbol lists of the broker markets (Spec 27 section 15.6) ---------------------------------

MARKET_LIST_COMMANDS = [
    ["data", "markets", "list"],
    ["data", "markets", "set", "binance_spot", "BTCUSDT,ETHUSDT"],
    ["data", "markets", "reset", "binance_spot"],
    ["data", "markets", "find", "binance_spot", "btc"],
]


@pytest.mark.parametrize("argv", MARKET_LIST_COMMANDS, ids=lambda argv: argv[2])
def test_the_phone_is_refused_all_four_commands_over_the_symbol_lists(argv: list[str]) -> None:
    root_command()
    path = " ".join(argv[:3])
    assert runner.REGISTRY[path].gateway is True
    assert path in REFUSED
    assert path not in MOBILE
    with pytest.raises(CommandForbidden) as phone:
        check(argv)
    assert phone.value.reason == "command"


def test_every_command_of_the_data_markets_group_has_a_scope() -> None:
    root_command()
    found = {p for p in runner.REGISTRY if p.startswith("data markets ")}
    assert found == {" ".join(argv[:3]) for argv in MARKET_LIST_COMMANDS}
    assert found <= REFUSED
    assert runner.REGISTRY["data markets list"].schema == "vt.data.markets.v1"
    assert runner.REGISTRY["data markets set"].schema == "vt.data.markets.market.v1"
    assert runner.REGISTRY["data markets reset"].schema == "vt.data.markets.market.v1"
    assert runner.REGISTRY["data markets find"].schema == "vt.data.markets.find.v1"


def test_the_phone_is_refused_the_desktop_worker() -> None:
    """``worker --stdio`` is the desktop app's pipe, not a gateway command (Spec 28 APP-08)."""
    root_command()
    assert runner.REGISTRY["worker"].gateway is False
    assert "worker" in REFUSED
    assert "worker" not in MOBILE
    for argv in (["worker"], ["worker", "--stdio"], ["worker", "--stdio", "--json"]):
        with pytest.raises(CommandForbidden) as phone:
            check(argv)
        assert phone.value.reason == "command"


# -- distributed mode: jobs, nodes, the operator and worker scopes (Spec 28 3.1, 3.2) -------------

_DISTRIBUTED = (
    ["jobs", "list"],
    ["jobs", "show", "jb_0123456789ab"],
    ["jobs", "cancel", "jb_0123456789ab"],
    ["jobs", "retry", "jb_0123456789ab"],
    ["jobs", "places", "setup", "--alpha", "x", "--dataset", "d"],
    ["nodes", "pair-code"],
    ["nodes", "add", "https://192.168.1.20:8765", "--code", "ABCD-EFGH"],
    ["nodes", "list"],
    ["nodes", "status"],
    ["nodes", "revoke", "n_0123456789abcdef"],
    ["nodes", "ready"],
)


@pytest.mark.parametrize("argv", _DISTRIBUTED, ids=lambda argv: " ".join(argv[:2]))
def test_jobs_and_nodes_are_refused_to_the_phone(argv: list[str]) -> None:
    root_command()
    path = " ".join(argv[:2])
    assert runner.REGISTRY[path].gateway is True
    assert path in REFUSED and path not in MOBILE
    with pytest.raises(CommandForbidden) as phone:
        check(argv)
    assert phone.value.reason == "command"


def test_the_bots_read_jobs_ask_to_cancel_and_never_retry_or_pair() -> None:
    from vector_trading.services.bots.scopes import FATHER_ALLOWED, FATHER_CONFIRM, FATHER_DENY

    assert {"jobs list", "jobs places", "jobs show"} <= FATHER_ALLOWED
    assert "jobs cancel" in FATHER_CONFIRM
    assert "jobs retry" in FATHER_DENY
    assert {p for p in runner.REGISTRY if p.startswith("nodes ")} <= FATHER_DENY


# -- setting up agents from the phone (Spec 30 section 4.1, D-150) --------------------------------

#: When a schedule fires, in the words a person fills in; never a cron expression.
TRIGGER = {"--at", "--every", "--repeat", "--time", "--days", "--month-day", "--tz"}

#: Path -> positionals, options with a value, options without one.
AGENT_ROWS: dict[str, tuple[tuple[int, int], set[str], set[str]]] = {
    "bots templates list": ((0, 0), set(), set()),
    "bots create": (
        (0, 0),
        {"--name", "--description", "--harness", "--model", "--reasoning", "--template"},
        set(),
    ),
    "bots edit": (
        (1, 1),
        {"--name", "--description", "--harness", "--model", "--reasoning"},
        {"--clear-model", "--clear-reasoning"},
    ),
    "bots enable": ((1, 1), set(), set()),
    "bots disable": ((1, 1), set(), set()),
    "bots delete": ((1, 1), set(), set()),
    "bots avatar": ((1, 1), {"--style", "--tint"}, {"--read"}),
    "bots skills list": ((1, 1), set(), set()),
    "bots skills show": ((2, 2), set(), set()),
    "bots skills enable": ((2, 2), set(), set()),
    "bots skills disable": ((2, 2), set(), set()),
    "bots soul show": ((1, 1), set(), set()),
    "bots soul set": ((2, 2), {"--if-match"}, set()),
    "chat sessions home": ((0, 0), {"--bot"}, set()),
    "chat sessions renew": ((0, 0), {"--bot", "--if-home"}, set()),
    "bots schedules preview": ((0, 0), {*TRIGGER, "--count"}, set()),
    "bots schedules add": ((2, 2), {*TRIGGER, "--name"}, {"--paused"}),
    "bots schedules pause": ((0, 2), set(), {"--all"}),
    "bots schedules resume": ((0, 2), set(), {"--all"}),
}


@pytest.mark.parametrize("path", AGENT_ROWS)
def test_the_phone_sets_up_agents_with_the_listed_options_only(path: str) -> None:
    """PHR-R2: each row takes its options, and refuses every other option of the command."""
    (low, high), valued, flags = AGENT_ROWS[path]
    root = root_command()
    words = path.split()
    given = [part for name in sorted(valued) for part in (name, "1")]
    for count in range(low, high + 1):
        assert check([*words, *given, *sorted(flags), "--", *["x"] * count]) == path
    for count in {low - 1, high + 1} - {-1}:
        with pytest.raises(CommandForbidden) as refused:
            check([*words, "--", *["x"] * count])
        assert refused.value.reason == "positional"
    real = {name for param in _find_command(root, path).params for name in param.opts}
    named = {name for name in real if name.startswith("--")} | {"--home"}
    assert valued | flags <= named
    for name in named - valued - flags - {"--json", "--quiet"}:
        with pytest.raises(CommandForbidden) as refused:
            check([*words, name, "1", "--", *["x"] * low])
        assert (refused.value.reason, refused.value.option) == ("option", name)


def test_three_rows_take_standard_input() -> None:
    """PHR-R9: exactly the two that set up agents and the check of an execution profile, which
    stores nothing; each up to the limit of its command. A laptop has the last one alone."""
    from vector_trading.services.remote.scopes_nodes import WORKER, operator_rules

    root_command()
    assert {path: rule.stdin_bytes for path, rule in MOBILE.items() if rule.stdin_bytes} == {
        "bots soul set": 16_384,
        "bots schedules add": 32_768,
        "exec profiles check": 128_000,
    }
    laptop = [path for path, rule in operator_rules().items() if rule.stdin_bytes]
    assert laptop == ["exec profiles check"]
    assert not [rule for rule in WORKER.values() if rule.stdin_bytes]


@pytest.mark.parametrize("scope", ["mobile", "operator"])
def test_the_standard_input_of_a_call(tmp_path: Path, scope: str) -> None:
    """PHR-R9 and R10: at the limit and one byte over, with a 4-byte character on the edge."""
    from vector_trading.server.routes.cli_stdin import allowed_call

    root_command()
    argv = ["bots", "schedules", "add", "--every", "1h", "--name", "A", "--", "scout", "-"]

    def refusal(argv: list[str], stdin: str | None) -> tuple[str, str]:
        with pytest.raises(CommandForbidden) as refused:
            allowed_call(argv, stdin, scope, tmp_path)
        return refused.value.command, refused.value.reason

    assert allowed_call(["runs", "list"], None, scope, tmp_path) == ("runs list", "")
    assert refusal(["runs", "list"], "") == ("", "stdin")
    assert refusal(["bots", "move", "scout"], "x") == ("bots move", "command")
    if scope == "operator":  # a laptop's call brings no standard input
        assert refusal(argv, "x") == ("", "stdin")
        return
    edge = "\U0001f600" * 8_192
    assert allowed_call(argv, edge, scope, tmp_path) == ("bots schedules add", edge)
    assert refusal(argv, edge[:-1] + "abcde") == ("bots schedules add", "size")
    assert refusal(argv, None) == ("bots schedules add", "stdin")
    soul = ["bots", "soul", "set", "--", "scout", "-"]
    assert allowed_call(soul, "a" * 16_384, scope, tmp_path)[0] == "bots soul set"
    assert refusal(soul, "a" * 16_385) == ("bots soul set", "size")


#: What a person or a program may write for the chief of staff. The PC takes the first one only.
CHIEF_FORMS = ("father", "Father", "FATHER", " father", "father ", "father\n", "./father", "father/",
    "fa\u0301ther", "\uff46\uff41\uff54\uff48\uff45\uff52")  # fmt: skip


def test_the_chiefs_soul_and_schedules_are_set_at_the_pc(tmp_path: Path) -> None:
    """PHR-R16: the phone sets up the other agents, before any text is looked at."""
    from vector_trading.server.routes.cli_stdin import allowed_call

    root_command()

    def refusal(argv: list[str], stdin: str | None) -> tuple[str, str]:
        with pytest.raises(CommandForbidden) as refused:
            allowed_call(argv, stdin, "mobile", tmp_path)
        return refused.value.command, refused.value.reason

    soul, add = ["bots", "soul", "set"], ["bots", "schedules", "add", "--every", "1h"]
    for form in CHIEF_FORMS:
        for line in (soul, add):
            for text in ("Report.", None, "a" * 40_000):
                for argv in ([*line, "--", form, "-"], [*line, form, "-"]):
                    assert refusal(argv, text) == (" ".join(line[:3]), "agent"), (argv, text)
    # An id that only looks like it is another agent.
    for other in ("fathers", "the-father", "father-2", "fat-her"):
        assert allowed_call([*soul, "--", other, "-"], "x", "mobile", tmp_path)[1] == "x"
    # What the phone read and changed of the chief before stays.
    for argv in (["bots", "soul", "show", "father"], ["bots", "schedules", "list", "father"]):
        assert allowed_call(argv, None, "mobile", tmp_path)[1] == ""


def test_the_agents_of_a_broken_departments_file_are_set_at_the_pc(tmp_path: Path) -> None:
    """PHR-R16: nobody can tell who is a head then."""
    from vector_trading.server.routes.cli_stdin import allowed_call

    root_command()
    argv = ["bots", "soul", "set", "--", "scout", "-"]
    assert allowed_call(argv, "x", "mobile", tmp_path) == ("bots soul set", "x")
    (tmp_path / "departments.json").write_text("{", encoding="utf-8")
    with pytest.raises(CommandForbidden) as refused:
        allowed_call(argv, "x", "mobile", tmp_path)
    assert refused.value.reason == "agent"


def test_the_rows_that_set_up_agents_are_the_tables() -> None:
    from vector_trading.services.remote.scopes_agents import AGENT_SETUP

    changed = {"bots schedules pause", "bots schedules resume"}
    assert set(AGENT_SETUP) == set(AGENT_ROWS) - changed
    assert set(AGENT_SETUP) <= set(MOBILE)
    rows = _spec_4_1_rows()
    for path, rule in AGENT_SETUP.items():
        written = set(re.findall(r"`(--[a-z-]+) (?:flag|int|str)`", rows[path]))
        assert written == set(rule.options), path


@pytest.mark.parametrize(
    ("path", "reason"),
    [
        *((path, "command") for path in (
            "connectors add", "connectors auth", "connectors enable", "connectors resume",
            "connectors submit", "connectors cancel", "live run", "exec run", "paper start",
            "exec profiles save", "exec profiles remove",
            "export keys create",
        )),
        ("bots secrets set", "terminal"),
        ("bots commands add", "terminal"),
    ],
)  # fmt: skip
def test_keys_orders_and_live_starts_stay_refused_to_the_phone(path: str, reason: str) -> None:
    """PHR-R5."""
    root_command()
    assert path not in MOBILE
    with pytest.raises(CommandForbidden) as refused:
        check([*path.split(), "--", "binance:main"])
    assert refused.value.reason == reason
    assert check(["connectors", "halt", "--", "binance:main"]) == "connectors halt"


def test_the_phone_reads_what_an_account_follows_and_picks_nothing() -> None:
    """Spec 44 section 12: one word reads, a second one would pick an execution profile."""
    root_command()
    path = "exec profiles use"
    assert check([*path.split(), "--", "binance:main"]) == path
    for choice in ("local/try", "none"):
        with pytest.raises(CommandForbidden) as refused:
            check([*path.split(), "--", "binance:main", choice])
        assert refused.value.command == path


#: What a paired laptop may run, written out: a row that sets up agents is the phone's alone.
LAPTOP_PATHS = {
    "activity list",
    "activity read",
    "alerts list",
    "alerts read",
    "alphas library",
    "alphas list",
    "alphas setup",
    "alphas show",
    "alphas source",
    "backtest",
    "bots commands list",
    "bots list",
    "bots memory list",
    "bots memory show",
    "bots schedules add",
    "bots schedules board",
    "bots schedules delete",
    "bots schedules edit",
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
    "connectors account",
    "connectors accounts",
    "connectors doctor",
    "connectors fills",
    "connectors halt",
    "connectors instruments",
    "connectors list",
    "connectors orders",
    "connectors show",
    "data download",
    "data list",
    "data preview",
    "data show",
    "data stats",
    "departments list",
    "jobs cancel",
    "jobs list",
    "jobs places",
    "jobs show",
    "live drift",
    "metrics list",
    "optimize",
    "paper pause",
    "paper resume",
    "paper start",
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


def test_a_laptop_keeps_its_rows() -> None:
    """PHR-R6: the same paths, and the same options of the schedule rows the phone changed."""
    from vector_trading.services.remote.scopes_nodes import operator_rules

    root_command()
    rules = operator_rules()
    assert set(rules) == LAPTOP_PATHS
    for path in ("bots schedules pause", "bots schedules resume"):
        rule = rules[path]
        assert (rule.min_positionals, rule.max_positionals) == (0, 2)
        assert dict(rule.options) == {"--all": "flag"}
    assert check(["bots", "schedules", "list"], "operator") == "bots schedules list"
    with pytest.raises(CommandForbidden) as refused:
        check(["bots", "create", "--name", "Scout"], "operator")
    assert refused.value.reason == "command"


#: The rights of Run on: path -> the options a laptop may give it, written out.
RUN_ON: dict[str, set[str]] = {
    "jobs places": {"--alpha", "--dataset"},
    "alphas setup": {
        "--dataset", "--param", "--grid", "--profile", "--symbol", "--from", "--to", "--bar",
        "--leg-profile", "--leg-leverage", "--mode", "--run", "--confirm", "--lookahead", "--on",
    },
    "data list": {"--all"},
    "metrics list": set(),
}  # fmt: skip


def test_run_on_from_a_laptop_and_never_from_a_phone() -> None:
    """The four rights are the laptop's: a phone keeps `data list` without `--all` and no other."""
    from vector_trading.services.remote.scopes_nodes import WORKER, operator_rules

    root_command()
    rules = operator_rules()
    for path, options in RUN_ON.items():
        assert set(rules[path].options) == options, path
        for refused in ("--home", "--db", "--out"):
            with pytest.raises(CommandForbidden) as forbidden:
                check([*path.split(), refused, "x"], "operator")
            assert forbidden.value.reason == "option"
        assert path not in WORKER
    calls = (
        ["jobs", "places", "setup", "--alpha", "x", "--dataset", "d"],
        ["alphas", "setup", "x", "--dataset", "d", "--run", "--on", "auto"],
        ["metrics", "list"],
        ["data", "list", "--all"],
    )
    for argv in calls:
        path = " ".join(argv[:2])
        assert check(argv, "operator") == path
        with pytest.raises(CommandForbidden) as phone:
            check(argv, "mobile")
        assert phone.value.reason == ("option" if path == "data list" else "command")
    assert dict(MOBILE["data list"].options) == {}
    assert not (set(RUN_ON) - {"data list"}) & set(MOBILE)


#: Where a laptop may repeat `--param` and `--grid`, written out.
REPEATED = {
    "alphas setup": {"--param", "--grid"},
    "backtest": {"--param"},
    "check": {"--param"},
    "compare": {"--param"},
    "optimize": {"--grid"},
    "paper start": {"--param"},
}


def test_a_laptop_repeats_param_and_grid_and_no_other_option() -> None:
    from vector_trading.services.remote.scopes_nodes import operator_rules

    root_command()
    for path, rule in operator_rules().items():
        words = [*path.split(), *["x"] * rule.min_positionals]
        for option, kind in rule.options.items():
            once = [option] if kind == "flag" else [option, "a=1"]
            if option in REPEATED.get(path, set()):
                assert check([*words, *once, *once, *once], "operator") == path
                continue
            with pytest.raises(CommandForbidden) as refused:
                check([*words, *once, *once], "operator")
            assert (refused.value.reason, refused.value.option) == ("repeated", option), path


@pytest.mark.parametrize("place", [0, 1, 2])
@pytest.mark.parametrize("path", ["alphas setup x", "optimize"])
def test_each_value_of_a_repeated_option_is_checked(path: str, place: int) -> None:
    root_command()
    values = ["a=1", "b=2", "c=3"]
    values[place] = "-c=3"
    argv = [*path.split(), *(word for value in values for word in ("--grid", value))]
    with pytest.raises(CommandForbidden) as refused:
        check(argv, "operator")
    assert (refused.value.reason, refused.value.option) == ("value", "--grid")
    # the last one without its value
    with pytest.raises(CommandForbidden) as missing:
        check([*path.split(), "--grid", "a=1", "--grid"], "operator")
    assert missing.value.reason == "syntax"


def test_a_phone_and_an_agent_repeat_no_option() -> None:
    """No rule of a phone, a worker or an agent has the laptop's repeats."""
    from vector_trading.services.bots import scopes as bots
    from vector_trading.services.remote.scopes_nodes import WORKER, LaptopRule

    root_command()
    tables = (MOBILE, WORKER, bots.BOT)
    for rules in tables:
        assert rules
        for path, rule in rules.items():
            assert not isinstance(rule, LaptopRule), path
            words = [*path.split(), *["x"] * rule.min_positionals]
            for option, kind in rule.options.items():
                once = [option] if kind == "flag" else [option, "a=1"]
                with pytest.raises(CommandForbidden) as refused:
                    parse([*words, *once, *once], rules)
                assert refused.value.reason == "repeated", (path, option)


def test_the_worker_scope_is_the_ready_check() -> None:
    from vector_trading.services.remote.scopes_nodes import WORKER

    root_command()
    assert set(WORKER) == {"version", "nodes ready"}
    assert check(["nodes", "ready"], "worker") == "nodes ready"
    for argv in (["nodes", "ready", "n_0123456789abcdef"], ["backtest"], ["runs", "list"]):
        with pytest.raises(CommandForbidden):
            check(argv, "worker")
    with pytest.raises(CommandForbidden):
        check(["version"], "admin")  # an unknown scope allows nothing


def test_the_operator_scope_starts_compute_and_never_trades_or_pairs() -> None:
    from vector_trading.services.remote.scopes_agents import AGENT_SETUP
    from vector_trading.services.remote.scopes_nodes import (
        OPERATOR_COMMANDS,
        OPERATOR_DENIED_OPTIONS,
        OPERATOR_NEVER,
        operator_rules,
    )

    root_command()
    rules = operator_rules()
    # The rows that set up agents are the phone's alone (Spec 28 section 3.2).
    assert set(MOBILE) - set(AGENT_SETUP) <= set(rules)
    assert not (set(AGENT_SETUP) - OPERATOR_COMMANDS) & set(rules)
    for path in ("backtest", "optimize", "data download", "paper start", "connectors halt"):
        assert path in rules, path
    assert not set(rules) & OPERATOR_NEVER
    for path in rules:
        assert not path.startswith(("nodes ", "remote ", "export keys", "plugins "))
        assert not set(rules[path].options) & OPERATOR_DENIED_OPTIONS
        assert path in runner.REGISTRY
    assert check(["backtest", "--alpha", "x", "--dataset", "y"], "operator") == "backtest"
    with pytest.raises(CommandForbidden) as home:
        check(["backtest", "--home", "elsewhere"], "operator")
    assert home.value.reason == "option"
    for argv in (["live", "run"], ["connectors", "submit", "a:b"], ["jobs", "retry", "jb_1"]):
        with pytest.raises(CommandForbidden):
            check(argv, "operator")


# The audit command field (Spec 30 section 3.10): a registered path or null, never argv words.

TYPED_WORD = "r_typed_value_9f3"


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        (["runs", "list", "--page", "2"], ("runs list", 2)),
        (["runs", "show", "r_1"], ("runs show", 2)),
        (["version"], ("version", 1)),
        (["bots", "schedules", "add", "x"], ("bots schedules add", 3)),
        (["version", "nope"], ("version", 1)),
        ([TYPED_WORD, "list"], None),
        (["--json", "runs", "list"], None),
        (["runs list"], None),
        ([], None),
    ],
)
def test_resolve_gives_the_longest_registered_path(
    argv: list[str], expected: tuple[str, int] | None
) -> None:
    root_command()
    assert resolve(argv) == expected


def test_audit_command_keeps_only_registered_paths() -> None:
    root_command()
    assert audit_command("runs list") == "runs list"
    assert audit_command("connectors halt") == "connectors halt"
    assert audit_command(f"{TYPED_WORD} list") is None
    assert audit_command(TYPED_WORD) is None
    assert audit_command("") is None
    assert audit_command(None) is None


@pytest.mark.parametrize(
    "argv",
    [
        [TYPED_WORD],
        [TYPED_WORD, "list", "--json"],
        ["no-such", TYPED_WORD, "third", "fourth"],
    ],
)
def test_an_unresolved_command_is_refused_without_its_words(argv: list[str]) -> None:
    with pytest.raises(CommandForbidden) as exc:
        check(argv)
    assert exc.value.reason == "command"
    assert exc.value.command == ""
    assert TYPED_WORD not in str(exc.value)
    assert "no-such" not in str(exc.value)


def test_a_registered_command_outside_the_scope_keeps_its_path() -> None:
    with pytest.raises(CommandForbidden) as exc:
        check(["runs", "delete", TYPED_WORD])
    assert (exc.value.reason, exc.value.command) == ("command", "runs delete")
    assert TYPED_WORD not in str(exc.value)


# -- command schedules, run logs and registration (Spec 32 sections 10.16, 10.17) ----------------


@pytest.mark.parametrize("scope", ["mobile", "operator"])
@pytest.mark.parametrize(
    ("argv", "path"),
    [
        (
            ["bots", "commands", "add", "ops", "login", "--program", "/bin/true"],
            "bots commands add",
        ),
        (["bots", "secrets", "set", "ops", "API_KEY"], "bots secrets set"),
    ],
)
def test_no_device_registers_and_the_refusal_names_the_command(
    argv: list[str], path: str, scope: str
) -> None:
    root_command()
    with pytest.raises(CommandForbidden) as caught:
        check(argv, scope)
    assert (caught.value.command, caught.value.reason) == (path, "terminal")
    assert str(caught.value) == (
        f"'{path}' works only on a command the person types on the PC's own terminal; "
        f"type it there: vth {' '.join(argv)}"
    )


@pytest.mark.parametrize(
    "argv",
    [
        ["bots", "schedules", "log", "ops", "login.20260105T090000Z"],
        ["bots", "commands", "list", "ops"],
        ["bots", "commands", "remove", "ops", "login"],
        ["bots", "secrets", "list", "ops"],
        ["bots", "secrets", "delete", "ops", "API_KEY"],
    ],
)
def test_the_phone_reads_no_log_and_no_command(argv: list[str]) -> None:
    root_command()
    with pytest.raises(CommandForbidden) as caught:
        check(argv)
    assert caught.value.reason == "command"


def test_the_phone_adds_no_command_schedule() -> None:
    root_command()
    with pytest.raises(CommandForbidden) as caught:
        check(["bots", "schedules", "add", "ops", "login", "--command", "x-y", "--every", "1d"])
    assert (caught.value.reason, caught.value.option) == ("option", "--command")


def test_the_operator_adds_a_command_schedule_and_reads_logs_and_commands() -> None:
    root_command()
    add = ["bots", "schedules", "add", "ops", "login", "--command", "x-y", "--every", "1d"]
    assert check(add, "operator") == "bots schedules add"
    assert check([*add, "--dry-run"], "operator") == "bots schedules add"
    edit = ["bots", "schedules", "edit", "ops", "login", "--command", "x-z"]
    assert check(edit, "operator") == "bots schedules edit"
    log = ["bots", "schedules", "log", "ops", "login.20260105T090000Z", "--tail", "5"]
    assert check(log, "operator") == "bots schedules log"
    assert check(["bots", "commands", "list", "ops"], "operator") == "bots commands list"
    for argv in (
        ["bots", "commands", "remove", "ops", "login"],
        ["bots", "secrets", "list", "ops"],
        ["bots", "secrets", "delete", "ops", "API_KEY"],
    ):
        with pytest.raises(CommandForbidden) as caught:
            check(argv, "operator")
        assert caught.value.reason == "command"
