"""Tests for scopes.py: table-driven whole-registry coverage, forbidden commands, and option tricks."""

import pytest

from vector_trading.cli import runner
from vector_trading.cli.main import root_command
from vector_trading.services.remote import scopes
from vector_trading.services.remote.errors import ForbiddenCommandError


@pytest.fixture(autouse=True)
def init_registry() -> None:
    root_command()


def test_table_driven_whole_registry_allow_or_reject() -> None:
    """Every registered command in the CLI runner is either explicitly allowed or rejected with 403."""
    for name, _spec in sorted(runner.REGISTRY.items()):
        argv = name.split()
        if name in scopes.MOBILE_COMMANDS:
            resolved = scopes.check(argv)
            assert resolved == name
        else:
            with pytest.raises(ForbiddenCommandError) as exc_info:
                scopes.check(argv)
            assert exc_info.value.kind == "FORBIDDEN_COMMAND"
            assert exc_info.value.status_code == 403
            assert exc_info.value.command == name


def test_forbidden_command_classes_rejected() -> None:
    forbidden = [
        ["backtest", "--alpha", "mom"],
        ["compare", "--alpha", "mom"],
        ["optimize", "--alpha", "mom"],
        ["check", "--alpha", "mom"],
        ["data", "download", "--symbols", "BTCUSDT"],
        ["data", "refresh", "sample_panel"],
        ["data", "import", "foo.csv"],
        ["data", "delete", "sample_panel"],
        ["data", "merge", "p1,p2"],
        ["data", "live", "sample_panel"],
        ["data", "sample"],
        ["alphas", "new", "test_alpha"],
        ["alphas", "save", "test_alpha", "file.py"],
        ["alphas", "delete", "test_alpha"],
        ["alphas", "lint", "file.py"],
        ["editor", "complete", "file.py"],
        ["ohlcv", "catalog"],
        ["paper", "start", "--alpha", "mom"],
        ["chat", "harnesses", "set", "agy"],
        ["doctor"],
        ["config", "show"],
        ["serve"],
        ["ui"],
        ["tui"],
    ]
    for cmd in forbidden:
        with pytest.raises(ForbiddenCommandError) as exc_info:
            scopes.check(cmd)
        assert exc_info.value.status_code == 403


def test_home_and_db_options_always_rejected() -> None:
    cases = [
        ["runs", "list", "--home", "/var/custom"],
        ["runs", "list", "--home=/var/custom"],
        ["version", "--home", "/etc"],
        ["paper", "status", "--db", "/var/other.sqlite3"],
        ["paper", "status", "--db=/var/other.sqlite3"],
        ["paper", "table", "orders", "--db", "/var/p.db"],
        ["chat", "sessions", "list", "--home", "/var/custom"],
    ]
    for cmd in cases:
        with pytest.raises(ForbiddenCommandError) as exc_info:
            scopes.check(cmd)
        assert exc_info.value.status_code == 403


def test_path_valued_and_unlisted_options_rejected() -> None:
    # --risk on signal is a path-valued option and must be rejected
    with pytest.raises(ForbiddenCommandError):
        scopes.check(["signal", "--alpha", "mom", "--risk", "/var/risk.json"])

    # unlisted option on runs list
    with pytest.raises(ForbiddenCommandError):
        scopes.check(["runs", "list", "--unknown-opt", "123"])

    # unlisted option on chat send
    with pytest.raises(ForbiddenCommandError):
        scopes.check(["chat", "send", "--extra-args", "malicious", "hi"])


def test_abbreviations_and_equal_sign_tricks_rejected() -> None:
    # Click abbreviation: --al for --alpha
    with pytest.raises(ForbiddenCommandError):
        scopes.check(["runs", "list", "--al", "mom"])

    # Prefix trick on option
    with pytest.raises(ForbiddenCommandError):
        scopes.check(["runs", "list", "--ho=/tmp"])

    # Equal sign with unlisted option
    with pytest.raises(ForbiddenCommandError):
        scopes.check(["runs", "list", "--forbidden=trick"])


def test_allowed_commands_with_valid_options_pass() -> None:
    valid = [
        ["runs", "list", "--alpha", "mom", "--sort", "created", "--page", "2"],
        ["runs", "list", "-a", "mom", "--page-size", "10"],
        ["runs", "show", "r_12345678"],
        ["runs", "series", "r_12345678", "--max-points", "100"],
        ["runs", "steps", "r_12345678"],
        ["runs", "compare", "r_1,r_2"],
        ["alphas", "list"],
        ["alphas", "show", "mom"],
        ["alphas", "source", "mom"],
        ["profiles", "list"],
        ["profiles", "show", "binance_spot"],
        ["data", "list"],
        ["data", "show", "sample_panel"],
        ["data", "preview", "sample_panel", "--limit", "5"],
        ["data", "stats", "sample_panel"],
        ["paper", "status"],
        ["paper", "table", "positions", "--limit", "20"],
        ["paper", "pause"],
        ["paper", "resume", "--clear-breaker"],
        ["paper", "stop", "--flatten"],
        ["signal", "--alpha", "mom", "--dataset", "sample_panel"],
        ["chat", "harnesses"],
        ["chat", "harnesses", "list"],
        ["chat", "models", "agy", "--refresh"],
        ["chat", "reasoning", "agy", "--model", "gemini-3.8-flash-high"],
        ["chat", "sessions", "list", "-n", "10"],
        ["chat", "sessions", "show", "s_123"],
        ["chat", "sessions", "new", "--harness", "agy", "--model", "m", "--title", "test"],
        ["chat", "sessions", "rename", "s_123", "new title"],
        ["chat", "sessions", "delete", "s_123"],
        ["chat", "search", "query", "-n", "5"],
        ["chat", "send", "s_123", "hello world"],
        ["chat", "send", "--new", "--harness", "agy", "--model", "m", "--reasoning", "high"],
        ["chat", "send", "s_123", "--", "-starts-with-dash"],
        ["version"],
    ]
    for cmd in valid:
        resolved = scopes.check(cmd)
        assert resolved in scopes.MOBILE_COMMANDS
