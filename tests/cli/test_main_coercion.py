"""``vth`` builds a parameter's coercion on its first value (``_RootGroup``): a run whose options
are all unset or flags loads no pydantic, and every value is coerced and refused exactly as
Typer's own tree does it."""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import typer
from typer.testing import CliRunner

from vector_trading.cli.main import app


def plain_tree() -> typer.Typer:
    """The whole app with Typer's own root group, which builds each coercion up front."""
    plain = copy.copy(app)
    plain.info = copy.copy(app.info)
    plain.info.cls = typer.core.TyperGroup
    return plain


def answer(target: typer.Typer, args: list[str]) -> tuple[int, str, str]:
    result = CliRunner().invoke(target, args)
    return result.exit_code, result.stdout, result.stderr


@pytest.mark.parametrize(
    "args",
    [
        ["version"],
        ["version", "--json"],
        ["version", "--help"],
        ["--help"],
        ["runs", "list", "--json"],
        ["runs", "list", "--json", "--page", "2", "--page-size", "5"],
        ["runs", "list", "--json", "--page", "0"],
        ["runs", "list", "--json", "--page-size", "1001"],
        ["runs", "list", "--json", "--page", "two"],
        ["runs", "list", "--page", ""],
        ["runs", "list", "--json", "--sort", "created"],
        ["config", "show", "--json"],
    ],
)
def test_every_value_is_coerced_and_refused_as_typer_does(args: list[str], tmp_path: Path) -> None:
    (tmp_path / "alphas").mkdir()
    argv = [*args, "--home", str(tmp_path)] if "--help" not in args else args
    assert answer(app, argv) == answer(plain_tree(), argv)


def test_the_root_group_defers_every_parameter_and_help_option() -> None:
    group = typer.main.get_command(app)
    plain = typer.main.get_command(plain_tree())
    leaf = group.commands["runs"].commands["list"]  # type: ignore[attr-defined]
    kinds = [type(p._runtime_param).__name__ for p in (*group.params, *leaf.params)]
    for command in (group, leaf):
        with command.make_context("vth", ["--help"], resilient_parsing=True) as ctx:
            kinds.append(type(command.get_help_option(ctx)._runtime_param).__name__)
    assert len(kinds) > 3
    assert set(kinds) == {"_FirstValue"}
    with plain.make_context("vth", ["--help"], resilient_parsing=True) as ctx:
        assert plain.get_help_option(ctx)._runtime_param is None  # type: ignore[union-attr]


def run_python(code: str, home: Path) -> dict[str, object]:
    env = {**os.environ, "HOME": str(home), "VT_HOME": str(home)}
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, env=env, check=False
    )
    lines = done.stdout.strip().splitlines()
    return {"code": done.returncode, "last": json.loads(lines[-1]), "out": lines[:-1]}


def test_vth_version_loads_no_pydantic_and_a_text_option_does(tmp_path: Path) -> None:
    code = (
        "import json, sys\n"
        "from vector_trading.cli.main import main\n"
        "sys.argv = ['vth', *{args!r}]\n"
        "try:\n"
        "    main()\n"
        "except SystemExit as exc:\n"
        "    code = exc.code\n"
        "else:\n"
        "    code = 0\n"
        "print(json.dumps({{'code': code, 'pydantic': 'pydantic' in sys.modules}}))\n"
    )
    version = run_python(code.format(args=["version", "--json"]), tmp_path)
    assert version["last"] == {"code": 0, "pydantic": False}
    assert json.loads(version["out"][0])["data"]["version"]
    sort = run_python(code.format(args=["runs", "list", "--json", "--sort", "created"]), tmp_path)
    assert sort["last"] == {"code": 0, "pydantic": True}
