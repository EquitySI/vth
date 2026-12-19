"""The generated index of top-level words (``cli/command_index.py``) equals the command tree, and
a run that imports only its word's modules answers as the whole tree: every command's ``--help``
text and exit code, argv with only the options every command takes, an unknown word and
``vth --version``."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import typer
from typer.testing import CliRunner

from vector_trading.cli import command_index, runner
from vector_trading.cli import main as cli_main
from vector_trading.cli.main import app, root_command
from vector_trading.product import PROG
from vector_trading.version import __version__

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = "vector_trading.cli.commands."
WIDTH = {"COLUMNS": "120", "TERMINAL_WIDTH": "120", "NO_COLOR": "1"}


def export_module() -> Any:
    spec = importlib.util.spec_from_file_location(
        "export_cli", ROOT / "scripts" / "export_cli_commands.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def child_env(tmp_path: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
    env.update(WIDTH)
    env["HOME"] = str(tmp_path)
    env["VT_HOME"] = str(tmp_path)
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(ROOT), os.environ.get("PYTHONPATH")]))
    return env


def test_the_index_file_is_the_generated_one() -> None:
    committed = (ROOT / "vector_trading" / "cli" / "command_index.py").read_text()
    assert committed == export_module().build_index(), "run: python scripts/export_cli_commands.py"


def test_the_index_has_every_word_of_the_tree_in_its_order() -> None:
    whole = root_command()
    assert list(command_index.COMMANDS) == list(whole.commands)
    for word, entry in command_index.COMMANDS.items():
        command = whole.commands[word]
        assert entry.modules, word
        assert entry.help == command.help
        assert entry.hidden == command.hidden
    assert command_index.COMMANDS["bots"].modules == ("bots", "schedules", "schedule_runs")
    assert command_index.COMMANDS["data"].modules[0] == "data"
    assert set(command_index.ROOT_OPTIONS) == {"--home", "--json", "--ndjson", "--quiet"}
    assert command_index.ROOT_OPTIONS["--home"] is True


def test_every_command_module_of_the_steps_builds_a_word() -> None:
    used = {m for entry in command_index.COMMANDS.values() for m in entry.modules}
    assert used == {name for name, _ in cli_main.STEPS}


def command_paths(command: Any, prefix: list[str]) -> list[list[str]]:
    """Every command and group path under ``command`` (``prefix`` included)."""
    paths = [prefix]
    for name, sub in getattr(command, "commands", {}).items():
        paths.extend(command_paths(sub, [*prefix, name]))
    return paths


_WORD_PROBE = """
import json, sys
from typer.testing import CliRunner
from vector_trading.cli import main, runner
argvs = json.loads(sys.argv[1])
answers = []
for argv in argvs:
    result = CliRunner().invoke(main.app_for(argv), argv, env={width!r})
    answers.append([result.exit_code, result.stdout, result.stderr])
mods = sorted(m.removeprefix({package!r}) for m in sys.modules if m.startswith({package!r}))
print(json.dumps({{"answers": answers, "mods": mods, "complete": runner.REGISTRY.complete}}))
"""


@pytest.mark.parametrize("word", list(command_index.COMMANDS))
def test_each_word_alone_answers_every_help_as_the_whole_tree(word: str, tmp_path: Path) -> None:
    """A new process builds only ``word``'s modules, and the ``--help`` text and exit code of
    every command and group under it, and a bad subcommand, equal the whole tree's."""
    whole = root_command()
    argvs = [[*p, "--help"] for p in command_paths(whole.commands[word], [word])]
    if isinstance(whole.commands[word], typer.core.TyperGroup):
        argvs.append([word, "no-such-subcommand"])
    probe = _WORD_PROBE.format(width=WIDTH, package=PACKAGE)
    done = subprocess.run(
        [sys.executable, "-c", probe, json.dumps(argvs)],
        env=child_env(tmp_path),
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    report = json.loads(done.stdout.strip().splitlines()[-1])
    assert report["complete"] is False
    modules = set(report["mods"])
    assert set(command_index.COMMANDS[word].modules) <= modules
    others = {name for name, _ in cli_main.STEPS} - modules
    assert others, "a single word imported every command module"
    for argv, answer in zip(argvs, report["answers"], strict=True):
        expected = CliRunner().invoke(app, argv, env=WIDTH)
        assert answer == [expected.exit_code, expected.stdout, expected.stderr], argv


#: Runs of the real entry point compared with the same entry point over the whole tree: help,
#: no arguments, root options alone or before a word, unknown words and the cheap commands.
MAIN_ARGVS = [
    [],
    ["--help"],
    ["-h"],
    ["--json"],
    ["--json", "version"],
    ["--home", "x"],
    ["--quiet", "--help"],
    ["versio"],
    ["no-such-command", "--json"],
    ["--", "version"],
    ["version"],
    ["version", "--json"],
    ["runs", "list"],
    ["runs", "list", "--json"],
    ["jobs", "list", "--json"],
    ["alerts", "list", "--json"],
    ["alphas", "list", "--json"],
    ["profiles", "list", "--json"],
    ["data", "list", "--json"],
    ["strategies", "list", "--json"],
    ["bots", "list", "--json"],
    ["connectors", "list", "--json"],
    ["config", "show", "--json"],
    ["runs", "show"],
]

_MAIN_PROBE = """
import sys
from vector_trading.cli import main
if sys.argv[1] == "whole":
    main.app_for = lambda argv: main.app
sys.argv = [{prog!r}, *sys.argv[2:]]
main.main()
"""


def run_main(mode: str, argv: list[str], tmp_path: Path) -> tuple[int, str, str]:
    home = tmp_path / mode
    (home / "alphas").mkdir(parents=True, exist_ok=True)
    done = subprocess.run(
        [sys.executable, "-c", _MAIN_PROBE.format(prog=PROG), mode, *argv],
        env=child_env(home),
        cwd=home,
        capture_output=True,
        text=True,
        check=False,
    )
    return done.returncode, done.stdout.replace(str(home), "HOME"), done.stderr


#: The times a run stamps on what it creates (the father bot of ``bots list``), to the second:
#: the two runs may fall on either side of one.
STAMPED = re.compile(r'"(created_at|updated_at)":"[^"]*"')


def unstamped(answer: tuple[int, str, str]) -> tuple[int, str, str]:
    code, out, err = answer
    return code, STAMPED.sub(r'"\1":"TIME"', out), err


@pytest.mark.parametrize("argv", MAIN_ARGVS, ids=lambda a: " ".join(a) or "no-arguments")
def test_the_entry_point_answers_as_the_whole_tree(argv: list[str], tmp_path: Path) -> None:
    lazy = unstamped(run_main("lazy", argv, tmp_path))
    assert lazy == unstamped(run_main("whole", argv, tmp_path))


def test_only_the_times_are_left_out_of_the_comparison() -> None:
    out = '{"id":"father","created_at":"2026-01-01T00:00:00Z","updated_at":"2026-01-01T00:00:01Z"}'
    assert unstamped((0, out, "")) == (
        0,
        '{"id":"father","created_at":"TIME","updated_at":"TIME"}',
        "",
    )


@pytest.mark.parametrize("extra", [[], ["--json"]])
def test_vth_dash_dash_version_is_vth_version(extra: list[str], tmp_path: Path) -> None:
    script = Path(sys.executable).parent / PROG
    assert script.is_file(), f"{script} is missing: install the package (make install)"
    answers = []
    for first in ("--version", "version"):
        done = subprocess.run(
            [str(script), first, *extra],
            env=child_env(tmp_path),
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=False,
        )
        answers.append((done.returncode, done.stdout, done.stderr))
    assert answers[0] == answers[1]
    assert answers[0][0] == 0
    assert __version__ in answers[0][1]
    assert ("vector-trading" in answers[0][1]) is not bool(extra)


def test_an_unknown_word_and_root_options_alone_exit_2_as_before(tmp_path: Path) -> None:
    for argv in (["versio"], ["--json"], ["--home", "x"]):
        code, _out, err = run_main("lazy", argv, tmp_path)
        assert code == 2, argv
        assert "Error" in err, argv
    _code, _out, err = run_main("lazy", ["versio"], tmp_path)
    assert "No such command 'versio'. Did you mean 'version'?" in err


def test_a_registry_read_in_a_run_fills_it_once() -> None:
    root_command()
    assert runner.REGISTRY.complete is True
    assert "version" in runner.REGISTRY
    assert len(runner.REGISTRY) == len(runner.REGISTRY._specs)
