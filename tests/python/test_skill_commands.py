"""Every ``vth`` command in every shipped skill is one that runs as written (Spec 39 section 6).

A bot hands the commands of its skills to a person, so a command that misses an option is a
dead end. The test reads each skill the wheel or the repository ships (the templates' and the
library's ``SKILL.md``, the built-in skills of ``builtin.py`` for each role, and
``skills/vector-trading/SKILL.md``) and parses each command against the real Typer app: the
command path, the arguments, the options and the values the command itself insists on. Nothing
is run, so a command that would use the network or start a session is checked too.
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import typer

from vector_trading.cli.main import app
from vector_trading.product import PROG
from vector_trading.services.bots.builtin import BUILTIN_NAMES, builtins_for

REPO = Path(__file__).resolve().parents[2]
TEMPLATES = REPO / "vector_trading" / "services" / "bots" / "templates"
AGENT_SKILL = "skills/vector-trading/SKILL.md"

#: What a command refuses to run without, although its parser takes the line: one of the sets.
NEEDS: dict[str, tuple[frozenset[str], ...]] = {
    "alphas save": (frozenset({"file"}), frozenset({"data"})),
    "backtest": (frozenset({"alpha", "dataset"}),),
    "check": (frozenset({"alpha", "dataset"}),),
    "compare": (frozenset({"alpha", "dataset"}),),
    "data download": (frozenset({"source", "market", "symbols"}), frozenset({"legs"})),
    "optimize": (frozenset({"alpha", "dataset", "grid"}),),
    "paper start": (frozenset({"alpha", "feed", "max_order_value"}),),
}

#: Commands a text names without telling anyone to run them as written: the bare name only.
MENTIONS = {
    AGENT_SKILL: {"alphas lint", "backtest", "check", "compare", "optimize"},
    "builtin:schedules": {"bots commands add", "bots secrets set"},
}

_FENCED = re.compile(r"^\s*```.*?^\s*```\s*$", re.MULTILINE | re.DOTALL)
_SPAN = re.compile(r"`([^`]+)`")
_REDIRECT = re.compile(r"\s<\s+\S+$")
_PLACEHOLDER = re.compile(r"<[^<>]+>")


def commands_in(text: str) -> list[str]:
    """The ``vth ...`` commands of a skill: its code spans and the lines of its code blocks."""
    spans = [" ".join(span.split()) for span in _SPAN.findall(_FENCED.sub("", text))]
    lines = [line.strip() for block in _FENCED.findall(text) for line in block.splitlines()]
    return [found for found in [*spans, *lines] if found.startswith(f"{PROG} ")]


def words_of(command: str) -> list[str]:
    """The words after ``vth``, a value in place of each ``<placeholder>``, no redirection."""
    return shlex.split(_PLACEHOLDER.sub("8", _REDIRECT.sub("", command)))[1:]


def problem_with(command: str, mentions: frozenset[str] | set[str] = frozenset()) -> str | None:
    """Why ``command`` would not run as written, or None."""
    words = words_of(command)
    node: Any = typer.main.get_command(app)
    path: list[str] = []
    while hasattr(node, "commands"):
        name = words[len(path)] if len(path) < len(words) else ""
        if name not in node.commands:
            return f"'{' '.join([*path, name]).strip()}' is not a command"
        node = node.commands[name]
        path.append(name)
    named, rest = " ".join(path), words[len(path) :]
    if rest == ["--help"] or (not rest and named in mentions):
        return None
    try:
        params = node.make_context(named, list(rest)).params
    except Exception as exc:  # the parser's own refusal, whichever class this Typer uses
        shown = getattr(exc, "format_message", None)
        return str(shown() if shown is not None else exc)
    given = {name for name, value in params.items() if value not in (None, "", (), [])}
    needs = NEEDS.get(named)
    if needs is not None and not any(one <= given for one in needs):
        return "needs " + " or ".join(", ".join(sorted(one - given)) for one in needs)
    if named == "runs compare" and len(params["run_ids"]) < 2:
        return "needs two run ids"
    return None


def shipped() -> Iterator[tuple[str, str]]:
    """``(name, text)`` of every shipped skill."""
    for folder in ("vector_trading", "skills"):
        for path in sorted((REPO / folder).rglob("SKILL.md")):
            yield path.relative_to(REPO).as_posix(), path.read_text(encoding="utf-8")
    texts = {
        skill.name: skill.text
        for role in ("chief", "head", "worker")
        for skill in builtins_for(role, "analyst", "research")
    }
    for name in sorted(texts):
        yield f"builtin:{name}", texts[name]


SHIPPED = dict(shipped())


def test_every_shipped_skill_is_read() -> None:
    assert AGENT_SKILL in SHIPPED
    assert {f"builtin:{name}" for name in BUILTIN_NAMES} <= set(SHIPPED)
    templates = [name for name in SHIPPED if "/templates/" in name]
    assert len(templates) == len(list(TEMPLATES.glob("*/skills/*/SKILL.md"))) >= 15


@pytest.mark.parametrize("name", sorted(SHIPPED))
def test_every_command_of_a_skill_runs_as_written(name: str) -> None:
    commands = commands_in(SHIPPED[name])
    assert commands, f"{name} names no command"

    problems = {c: problem_with(c, MENTIONS.get(name, set())) for c in commands}

    assert {c: why for c, why in problems.items() if why} == {}


def test_every_mention_is_still_in_its_text() -> None:
    for name, mentions in MENTIONS.items():
        bare = {c.removeprefix(f"{PROG} ") for c in commands_in(SHIPPED[name])}
        assert mentions <= bare, name


@pytest.mark.parametrize(
    ("old", "why"),
    [
        ("vth data download --source <source> --symbols A,B --interval 1d --start 2020-01-01",
         "--id"),
        ("vth data download --id <dataset> --source <source> --symbols A,B --interval 1d "
         "--start 2020-01-01", "market"),
        ("vth sources symbols <source>", "--market"),
        ("vth paper table --json", "NAME"),
        ("vth data anomalies <id> --json", "--a"),
        ("vth alphas save", "NAME"),
        ("vth runs compare <ids> --json", "two run ids"),
        ("vth paper start", "max_order_value"),
        ("vth paper tables equity", "'paper tables' is not a command"),
        ("vth data list --jsn", "--jsn"),
    ],
)  # fmt: skip
def test_a_command_that_does_not_run_is_found(old: str, why: str) -> None:
    """The first seven are the texts this test was written against."""
    problem = problem_with(old)

    assert problem is not None
    assert why.lower() in problem.lower()
