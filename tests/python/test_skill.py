"""The agent skill teaches the ``vth`` that exists (Spec 18 sections 3.2 to 3.4).

Every fenced ``bash`` block of ``skills/vector-trading/SKILL.md`` holds one ``vth`` command; the
test runs each one, in file order, through the Typer app in a temporary home that holds the
sample panel and the skill's own strategy files. Every fenced ``python`` block is a strategy file
(first line ``# alphas/<name>.py``) and must import. Anything the test would not run fails it: an
other fence language, a prefix, a continuation, a second command, an inline ``vth`` command that
does not resolve, a command outside the lists below. No network: a connection to anything but
loopback raises.
"""

from __future__ import annotations

import json
import re
import shlex
import socket
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
import typer
from typer.testing import CliRunner

from vector_trading.cli.main import app
from vector_trading.cli.runner import ERROR_CODES
from vector_trading.examples.book import PERP_PROFILE
from vector_trading.host import registry
from vector_trading.product import LEGACY_PROG, PROG
from vector_trading.services import examples_book, lint
from vector_trading.services.settings import load_settings

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILL = REPO_ROOT / "skills" / "vector-trading" / "SKILL.md"
MAX_LINES = 250

#: The sections of Spec 18 section 3.2, in this order.
SECTIONS = (
    "Workflow",
    "Alpha rules",
    "Semantics in three lines",
    "Patterns",
    "Mistakes to avoid",
    "Choosing a profile",
    "Reading results",
    "Error handling",
    "Honesty rules",
)

#: Commands a ``bash`` block may hold: local, short, no server, no network, no order.
RUN = {
    "version",
    "doctor",
    "data sample",
    "data list",
    "data show",
    "data preview",
    "data inspect",
    "data validate",
    "data stats",
    "sources list",
    "alphas list",
    "alphas show",
    "alphas lint",
    "alphas validate",
    "profiles list",
    "profiles show",
    "profiles validate",
    "ta list",
    "metrics list",
    "check",
    "backtest",
    "compare",
    "optimize",
    "runs list",
    "runs show",
    "runs steps",
}

#: Commands the skill may name in prose but the test never runs, with the reason.
PROSE_ONLY = {
    "data download": "downloads history from a data source over the network",
    "data refresh": "downloads the newest bars of a dataset over the network",
    "examples generate": "fills a whole home; tests/cli/test_examples_cmd.py runs it",
}

#: Words the skill must not contain (Spec 18 section 3.3): flags that skip a check or a
#: confirmation, or that reach a live account.
FORBIDDEN = (
    "--no-check",
    "--unsafe-imports",
    "VT_UNSAFE_IMPORTS",
    "--i-understand-live-risk",
    "--yes",
    "--force",
    "--live",
)

#: A result-like number: a percentage anywhere, or a metric name followed by a number in prose.
PERCENT = re.compile(r"\d\s*%")
METRIC_NUMBER = re.compile(
    r"\b(sharpe|sortino|calmar|return|cagr|drawdown|volatility|win rate|profit)\w*\b"
    r"[^.\n]{0,30}?[-+]?\d+(\.\d+)?",
    re.IGNORECASE,
)

#: Placeholders a ``bash`` command may hold, filled in before it runs.
RUN_ID = "RUN_ID"

FENCE = re.compile(r"^(\s*)(`{3,}|~{3,})(.*)$")
INLINE = re.compile(r"`([^`\n]+)`")
STRATEGY_MARK = re.compile(r"^# alphas/([a-z][a-z0-9_]*)\.py$")


@dataclass(frozen=True)
class Block:
    language: str
    line: int  # 1-based line of the opening fence
    body: list[str]


def read_skill() -> str:
    return SKILL.read_text(encoding="utf-8")


def fenced_blocks(text: str) -> list[Block]:
    """Every fenced block with its language; an unclosed fence is an error."""
    blocks: list[Block] = []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        opening = FENCE.match(lines[i])
        if not opening:
            i += 1
            continue
        fence, language = opening.group(2), opening.group(3).strip()
        body: list[str] = []
        j = i + 1
        while j < len(lines) and not lines[j].strip().startswith(fence):
            body.append(lines[j])
            j += 1
        assert j < len(lines), f"SKILL.md:{i + 1}: the fence is never closed"
        blocks.append(Block(language, i + 1, body))
        i = j + 1
    return blocks


def prose(text: str) -> str:
    """The text outside fenced blocks."""
    out: list[str] = []
    inside: str | None = None
    for line in text.splitlines():
        match = FENCE.match(line)
        if match and inside is None:
            inside = match.group(2)
        elif inside is not None and line.strip().startswith(inside):
            inside = None
        elif inside is None:
            out.append(line)
    return "\n".join(out)


def section(text: str, title: str) -> str:
    """The body of the ``## title`` section."""
    match = re.search(rf"^## {re.escape(title)}\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    assert match, f"SKILL.md has no '## {title}' section"
    return match.group(1)


def command_of(words: list[str]) -> tuple[str, Any]:
    """The command path (``data list``) that ``words`` name, and its command object."""
    node: Any = typer.main.get_command(app)
    path: list[str] = []
    for word in words:
        if word.startswith("-") or not hasattr(node, "commands"):
            break
        child = node.commands.get(word)
        assert child is not None, f"'{PROG} {' '.join([*path, word])}' is not a command"
        node = child
        path.append(word)
    assert path, f"'{PROG} {' '.join(words)}' names no command"
    assert not hasattr(node, "commands"), f"'{PROG} {' '.join(path)}' needs a subcommand"
    return " ".join(path), node


def options_of(command: Any) -> set[str]:
    names = {name for param in command.params for name in param.opts + param.secondary_opts}
    return names | {"--help"}


def unknown_options(words: list[str], command: Any) -> list[str]:
    known = options_of(command)
    return [w.split("=")[0] for w in words if w.startswith("-") and w.split("=")[0] not in known]


def bash_commands(text: str) -> list[tuple[int, str]]:
    """``(line, command)`` of every ``bash`` block; each holds exactly one plain command."""
    found: list[tuple[int, str]] = []
    for block in fenced_blocks(text):
        if block.language != "bash":
            continue
        lines = [b for b in block.body if b.strip()]
        where = f"SKILL.md:{block.line}"
        assert len(lines) == 1, f"{where}: a bash block holds exactly one command, found {lines}"
        line = lines[0].strip()
        assert line.startswith(f"{PROG} "), f"{where}: '{line}' does not start with '{PROG} '"
        assert not line.endswith("\\"), f"{where}: a continuation line is not run"
        for token in ("&&", "||", ";", "|", "$(", "`", ">", "<", "#"):
            assert token not in line, f"{where}: '{token}' in '{line}': one command, no shell"
        found.append((block.line, line))
    return found


def strategy_files(text: str) -> dict[str, str]:
    """``{alpha name: source}`` of every ``python`` block."""
    files: dict[str, str] = {}
    for block in fenced_blocks(text):
        if block.language != "python":
            continue
        mark = STRATEGY_MARK.match(block.body[0] if block.body else "")
        assert mark, f"SKILL.md:{block.line}: a python block starts with '# alphas/<name>.py'"
        assert mark.group(1) not in files, f"SKILL.md:{block.line}: {mark.group(1)} twice"
        files[mark.group(1)] = "\n".join(block.body) + "\n"
    return files


# -- the file ----------------------------------------------------------------------------------


def test_front_matter_names_the_skill_and_the_command() -> None:
    text = read_skill()
    match = re.match(r"---\n(.*?)\n---\n", text, re.S)
    assert match, "SKILL.md starts with YAML front matter"
    head = match.group(1)
    assert re.search(r"^name: vector-trading$", head, re.M)
    assert re.search(rf"^description: .*\b{PROG}\b", head, re.M)


def test_shorter_than_the_limit() -> None:
    assert len(read_skill().splitlines()) < MAX_LINES


def test_has_every_required_section_in_order() -> None:
    headings = re.findall(r"^## (.+)$", read_skill(), re.M)
    missing = [s for s in SECTIONS if s not in headings]
    assert not missing, f"missing sections: {missing}"
    assert [h for h in headings if h in SECTIONS] == list(SECTIONS)


def test_semantics_take_three_lines() -> None:
    body = section(read_skill(), "Semantics in three lines").splitlines()
    assert len([line for line in body if line.strip()]) == 3


def test_nothing_forbidden_and_no_old_name() -> None:
    text = read_skill()
    for word in FORBIDDEN:
        assert word not in text, f"SKILL.md contains '{word}' (Spec 18 section 3.3)"
    assert not re.search(rf"\b{LEGACY_PROG}\b", text), f"SKILL.md names '{LEGACY_PROG}'"


def test_no_result_like_number() -> None:
    text = read_skill()
    assert not PERCENT.search(text), PERCENT.search(text)
    hit = METRIC_NUMBER.search(prose(text))
    assert not hit, f"result-like number in SKILL.md: '{hit.group(0) if hit else ''}'"


def test_points_to_the_operator_list() -> None:
    assert f"`{PROG} ta list`" in read_skill()


def test_only_bash_and_python_fences() -> None:
    for block in fenced_blocks(read_skill()):
        assert block.language in ("bash", "python"), (
            f"SKILL.md:{block.line}: fence '{block.language}' is not run by this test"
        )


def test_every_inline_command_exists() -> None:
    for span in INLINE.findall(prose(read_skill())):
        words = span.split()
        if len(words) < 2 or words[0] not in (PROG, LEGACY_PROG):
            continue  # not a command; the bare name is fine
        assert words[0] == PROG, f"'{span}' uses the old command name"
        path, command = command_of(words[1:])
        assert path in RUN or path in PROSE_ONLY, f"'{span}': '{path}' is not on a list"
        assert not unknown_options(words, command), f"'{span}': {unknown_options(words, command)}"


def test_profiles_are_the_built_in_ones() -> None:
    builtin = {p.stem for p in (REPO_ROOT / "vector_trading" / "profiles").glob("*.yaml")}
    body = section(read_skill(), "Choosing a profile")
    named = re.findall(r"^- `([a-z0-9_]+)`", body, re.M)
    assert sorted(named) == sorted(builtin), "one line per built-in profile, no other"


def test_error_codes_exist() -> None:
    body = section(read_skill(), "Error handling")
    codes = set(re.findall(r"^\| `([A-Z][A-Z_]+)` \|", body, re.M))
    real = {code for code, _ in ERROR_CODES.values()} | {"INTERNAL"}
    assert codes, "the error section names no error code"
    assert codes <= real, f"not error codes: {sorted(codes - real)}"
    assert "LOOKAHEAD" in codes


def test_strategy_blocks_import_and_lint_clean() -> None:
    files = strategy_files(read_skill())
    assert files, "SKILL.md has no strategy file"
    for name, source in files.items():
        found = registry.load_source(source, filename=f"alphas/{name}.py")
        assert [spec.name for spec in found] == [name], f"{name}.py registers {found}"
        problems = [d for d in lint.lint(source) if d["severity"] == "error"]
        assert not problems, f"{name}.py: {problems}"


# -- the commands ------------------------------------------------------------------------------


def _loopback(address: Any) -> bool:
    host = address[0] if isinstance(address, tuple) else address
    return isinstance(host, str) and (
        host in ("localhost", "::1") or host.startswith("127.") or host.startswith("/")
    )


@pytest.fixture
def no_network(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Fail every connection and name lookup that is not loopback; returns the attempts."""
    attempts: list[str] = []
    connect = socket.socket.connect
    connect_ex = socket.socket.connect_ex
    getaddrinfo = socket.getaddrinfo

    def guard(address: Any) -> None:
        if not _loopback(address):
            attempts.append(repr(address))
            raise OSError(f"test_skill: network access to {address!r} is not allowed")

    def guarded_connect(self: socket.socket, address: Any) -> None:
        guard(address)
        connect(self, address)

    def guarded_connect_ex(self: socket.socket, address: Any) -> int:
        guard(address)
        return connect_ex(self, address)

    def guarded_getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
        guard((host,))
        return getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", guarded_connect_ex)
    monkeypatch.setattr(socket, "getaddrinfo", guarded_getaddrinfo)
    return attempts


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A temporary home, user directory and working folder; no inherited data settings."""
    home = tmp_path / "home"
    (home / "alphas").mkdir(parents=True)
    user = tmp_path / "user"
    user.mkdir()
    monkeypatch.setenv("HOME", str(user))
    monkeypatch.setenv("VT_HOME", str(home))
    for name in (
        "VT_ALPHAS_DIR",
        "VT_CONNECTORS",
        "VT_DATA_DIR",
        "VT_PROFILES_DIR",
        "VT_DB_PATH",
        "VT_DATABASE",
        "VT_UNSAFE_IMPORTS",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(home)
    return home


def _repo_state() -> set[tuple[str, int]]:
    """Files the commands could write in the repository: its data, alphas and stores."""
    paths = [p for d in ("data", "alphas", "profiles") for p in (REPO_ROOT / d).rglob("*")]
    paths += list(REPO_ROOT.glob("*.sqlite*"))
    return {(str(p), p.stat().st_mtime_ns) for p in paths if p.is_file()}


@pytest.fixture
def vth(home: Path) -> Callable[[str], Any]:
    runner = CliRunner()

    def run(line: str) -> Any:
        return runner.invoke(app, shlex.split(line)[1:])

    sample = run(f"{PROG} data sample sample_panel --seed 7")
    assert sample.exit_code == 0, sample.output
    return run


def _newest_run(vth: Callable[[str], Any]) -> str:
    listed = vth(f"{PROG} runs list --json")
    items = json.loads(listed.stdout)["data"]["items"]
    assert items, f"{RUN_ID} needs a stored run before it"
    return str(items[0]["id"])


def test_every_bash_command_runs(
    home: Path, vth: Callable[[str], Any], no_network: list[str]
) -> None:
    text = read_skill()
    for name, source in strategy_files(text).items():
        (home / "alphas" / f"{name}.py").write_text(source, encoding="utf-8")
    examples_book.copy_profiles(load_settings({"VT_HOME": str(home)}).ensure(), PERP_PROFILE)
    commands = bash_commands(text)
    assert commands, "SKILL.md has no bash block"
    before = _repo_state()
    for line_no, line in commands:
        words = shlex.split(line)
        path, command = command_of(words[1:])
        assert path in RUN, f"SKILL.md:{line_no}: '{path}' is not a command this test runs"
        assert not unknown_options(words, command), f"SKILL.md:{line_no}: {line}"
        if RUN_ID in line:
            line = line.replace(RUN_ID, _newest_run(vth))
        result = vth(line)
        assert result.exit_code == 0, (
            f"SKILL.md:{line_no}: '{line}' exited {result.exit_code}\n"
            f"{result.stdout[-2000:]}\n{result.stderr[-2000:]}\n{result.exception!r}"
        )
    for name in strategy_files(text):
        result = vth(f"{PROG} check -a {name} -d sample_panel")
        assert result.exit_code == 0, f"the pattern {name} fails vth check:\n{result.output}"
    assert not no_network, f"network attempts: {no_network}"
    assert _repo_state() == before, "a command wrote into the repository"
