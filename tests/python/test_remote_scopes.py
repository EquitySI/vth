"""Tests for scope definitions and argv allow-list enforcement (Spec 30 §4.6, §8.1)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from vector_trading.cli import runner
from vector_trading.cli.main import root_command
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


def _unbuilt(root: Any) -> set[str]:
    """MOBILE paths whose CLI command does not exist yet (the CON-03 ``connectors`` group).

    Delete this helper when ``pbt connectors`` lands: the coverage tests then check them too.
    """
    return {p for p in MOBILE if p.startswith("connectors ") and "connectors" not in root.commands}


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
    mob = set(MOBILE.keys()) - _unbuilt(root_command())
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
        if path in _unbuilt(root):
            continue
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
        if path in _unbuilt(root):
            continue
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
        (["bots", "create", "analyst"], None, "command", None),
        (["bots", "edit", "analyst", "--name", "A"], None, "command", None),
        (["bots", "delete", "analyst"], None, "command", None),
        (["bots", "agent", "show", "analyst"], None, "command", None),
        (["bots", "skills", "list", "analyst"], None, "command", None),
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
