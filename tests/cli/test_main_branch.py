"""``vth`` builds only the command a run names (``app_for``): the same output and exit code as
the whole tree; help, a leading option or an unknown name get the root alone, whose words stand
in from the index."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import typer
from typer.testing import CliRunner

from vector_trading.cli import main as cli_main
from vector_trading.cli import runner
from vector_trading.cli.main import app, app_for


def top_level_names() -> list[str]:
    commands = [
        c.name or typer.main.get_command_name(c.callback.__name__)  # type: ignore[union-attr]
        for c in app.registered_commands
    ]
    return [*commands, *(g.name for g in app.registered_groups if g.name)]


def run(target: typer.Typer, args: list[str]) -> tuple[int, str, str]:
    result = CliRunner().invoke(target, args)
    return result.exit_code, result.stdout, result.stderr


@pytest.mark.parametrize("name", top_level_names())
def test_every_top_level_name_gets_a_group_of_only_that_name(name: str) -> None:
    group = typer.main.get_command(app_for([name, "--help"]))
    assert isinstance(group, typer.core.TyperGroup)
    assert list(group.commands) == [name]


@pytest.mark.parametrize(
    "argv",
    [[], ["--help"], ["-h"], ["no-such-command"], ["versio"], ["--json"], ["--home", "x"]],
)
def test_help_an_option_first_or_an_unknown_name_get_the_root_alone(argv: list[str]) -> None:
    branch = app_for(argv)
    assert branch is not app
    assert branch.registered_commands == []
    assert branch.registered_groups == []
    group = typer.main.get_command(branch)
    assert isinstance(group, cli_main._LazyRootGroup)
    whole = typer.main.get_command(app)
    assert list(group.commands) == list(whole.commands)  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    ("argv", "word"),
    [
        (["version"], "version"),
        (["--json", "runs", "list"], "runs"),
        (["--home", "x", "data", "list"], "data"),
        (["--home=x", "--quiet", "bots"], "bots"),
        (["--ndjson", "--help"], None),
        (["--", "version"], None),
        (["--home"], None),
        ([], None),
    ],
)
def test_the_command_word_skips_the_options_every_command_takes(
    argv: list[str], word: str | None
) -> None:
    assert cli_main.command_word(argv) == word


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["--help"],
        ["-h"],
        ["versio"],
        ["no-such-command"],
        ["--json"],
        ["--json", "version"],
        ["--home", "x", "runs", "list"],
        ["--", "version", "--json"],
    ],
)
def test_the_root_alone_answers_as_the_whole_tree(args: list[str]) -> None:
    assert run(app_for(args), args) == run(app, args)


@pytest.mark.parametrize(
    "args",
    [
        ["version", "--json"],
        ["version"],
        ["version", "--help"],
        ["runs", "--help"],
        ["runs", "list", "--json"],
        ["alphas", "list", "--json"],
        ["data", "list", "--json"],
        ["config", "show", "--json"],
        ["backtest", "--json"],
        ["runs", "no-such-leaf"],
    ],
)
def test_a_branch_answers_as_the_whole_tree(args: list[str], tmp_path: Path) -> None:
    (tmp_path / "alphas").mkdir()
    argv = [*args, "--home", str(tmp_path)] if "--help" not in args else args
    assert run(app_for(argv), argv) == run(app, argv)


def test_building_a_branch_registers_nothing_new_and_changes_no_tree() -> None:
    before = dict(runner.REGISTRY)
    commands = list(app.registered_commands)
    groups = list(app.registered_groups)
    info = app.info
    app_for(["version"])
    app_for(["runs", "list"])
    assert before == runner.REGISTRY
    assert app.registered_commands == commands
    assert app.registered_groups == groups
    assert app.info is info
    assert not app.info.callback
    assert len(top_level_names()) == len(set(top_level_names()))


#: Loaded by the bots, departments, schedules, remote and serve commands when they run, not
#: when ``vth`` starts.
RUN_TIME_MODULES = [
    "vector_trading.services.bots.authority",
    "vector_trading.services.bots.departments",
    "vector_trading.services.bots.model",
    "vector_trading.services.bots.schedule_store",
    "vector_trading.services.bots.store",
    "vector_trading.services.chat",
    "vector_trading.services.remote.address",
    "vector_trading.services.remote.link",
    "vector_trading.services.remote.pairing",
    "vector_trading.services.remote.server_json",
    "vector_trading.services.remote.store",
]


def test_starting_registers_every_command_and_loads_no_command_services(tmp_path: Path) -> None:
    """A new process that imports the CLI registers nothing until the registry is read; reading
    it registers every command the bot and remote scopes read, and loads none of the services
    its commands import when they run."""
    code = (
        "import json, sys\n"
        "import vector_trading.cli.main\n"
        "from vector_trading.cli import runner\n"
        "before = (runner.REGISTRY.complete, len(runner.REGISTRY._specs))\n"
        "commands = sorted(runner.REGISTRY)\n"
        f"loaded = [m for m in {RUN_TIME_MODULES!r} if m in sys.modules]\n"
        "print(json.dumps({'before': before, 'complete': runner.REGISTRY.complete,"
        " 'commands': commands, 'loaded': loaded}))\n"
    )
    env = {**os.environ, "HOME": str(tmp_path), "VT_HOME": str(tmp_path)}
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, env=env, check=True
    )
    started = json.loads(done.stdout)
    assert started["before"] == [False, 0]
    assert started["complete"] is True
    assert started["loaded"] == []
    assert started["commands"] == sorted(runner.REGISTRY)
    for name in (
        "remote pair",
        "remote status",
        "serve",
        "bots edit",
        "bots schedules add",
        "bots schedules run",
        "departments create",
    ):
        assert name in started["commands"]


def test_a_run_registers_only_its_word_and_the_registry_fills_when_read(tmp_path: Path) -> None:
    """``vth version`` imports only the module of ``version``; the scopes' flag stays unset
    until something reads the registry, which then holds every command."""
    code = (
        "import json, sys\n"
        "from vector_trading.cli import main, runner\n"
        "sys.argv = ['vth', 'version', '--json']\n"
        "try:\n"
        "    main.main()\n"
        "except SystemExit:\n"
        "    pass\n"
        "mods = sorted(m.rsplit('.', 1)[1] for m in sys.modules"
        " if m.startswith('vector_trading.cli.commands.'))\n"
        "state = {'mods': mods, 'complete': runner.REGISTRY.complete,"
        " 'own': sorted(runner.REGISTRY._specs)}\n"
        "state['read'] = len(runner.REGISTRY)\n"
        "state['after'] = runner.REGISTRY.complete\n"
        "sys.stderr.write('STATE=' + json.dumps(state))\n"
    )
    env = {**os.environ, "HOME": str(tmp_path), "VT_HOME": str(tmp_path)}
    env.pop("VT_BOT_ID", None)
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, env=env, check=False
    )
    state = json.loads(done.stderr.split("STATE=")[-1])
    assert state["mods"] == ["core"]
    assert state["complete"] is False
    assert "version" in state["own"]
    assert "runs list" not in state["own"]
    assert state["after"] is True
    assert state["read"] == len(runner.REGISTRY)


def test_installing_twice_adds_nothing_and_keeps_the_order_of_the_whole_tree() -> None:
    whole = [c.name for c in app.registered_commands] + [g.name for g in app.registered_groups]
    cli_main.install(name for name, _ in cli_main.STEPS)
    cli_main.install(["runs", "core"])
    again = [c.name for c in app.registered_commands] + [g.name for g in app.registered_groups]
    assert again == whole
    assert runner.REGISTRY.complete is True
