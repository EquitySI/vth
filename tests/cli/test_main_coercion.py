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
from typing import Annotated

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
        ["runs", "list", "--json", "--page", "1"],
        ["jobs", "list", "--json"],
        ["jobs", "list", "--json", "--limit", "0"],
        ["alerts", "list", "--json"],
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
    for args in (["runs", "list", "--json"], ["jobs", "list", "--json"]):
        defaults = run_python(code.format(args=args), tmp_path)
        assert defaults["last"] == {"code": 0, "pydantic": False}, args
    typed = run_python(code.format(args=["runs", "list", "--json", "--page", "1"]), tmp_path)
    assert typed["last"] == {"code": 0, "pydantic": True}


# -- a plain default skips the adapter only where Typer would hand it back unchanged ---------

plain_app = typer.Typer(add_completion=False)


@plain_app.command()
def _plain_case(
    whole: int = 1,
    ratio: float = 1,
    exact: float = 0.5,
    text: str = "x",
    ranged: Annotated[int, typer.Option(min=1, max=9)] = 5,
    below: Annotated[int, typer.Option(min=5, clamp=True)] = 1,
    folder: Path = Path("."),
    parsed: Annotated[str, typer.Option(parser=str.upper)] = "x",
) -> None:
    """Options with defaults of every kind the check tells apart."""


PLAIN_EXPECTED = {
    "whole": True,
    "ratio": False,  # an int default of a float option: Typer makes it 1.0
    "exact": True,
    "text": True,
    "ranged": True,
    "below": False,  # out of its range: Typer clamps it
    "folder": False,
    "parsed": False,
}


def test_only_a_plain_default_inside_its_range_skips_the_adapter() -> None:
    from vector_trading.cli import main

    command = typer.main.get_command(plain_app)
    with command.make_context("case", []) as ctx:
        found = {p.name: main._plain_default(p, p.default, ctx) for p in command.params}
    assert found == PLAIN_EXPECTED
    with command.make_context("case", ["--whole", "1", "--text", "x"]) as ctx:
        typed = {p.name: main._plain_default(p, p.default, ctx) for p in command.params}
    assert typed["whole"] is False
    assert typed["text"] is False
    assert typed["exact"] is True


def test_a_plain_default_is_what_typer_would_make_of_it() -> None:
    from vector_trading.cli import main

    internals = main._typer_internals()
    assert internals is not None
    build = internals[0]
    command = typer.main.get_command(plain_app)
    with command.make_context("case", []) as ctx:
        for param in command.params:
            if PLAIN_EXPECTED[param.name]:
                own = build(param.type_descriptor).coerce(param.default, param=param, ctx=ctx)
                assert own == param.default
                assert type(own) is type(param.default)


# -- a Typer whose internals differ keeps its own coercion ----------------------------------

#: A good value, bad values of an int option and a run with only unset options.
SIMULATED_ARGS = [
    ["version", "--json"],
    ["runs", "list", "--json", "--page", "2"],
    ["runs", "list", "--json", "--page", "two"],
    ["runs", "list", "--json", "--page-size", "1001"],
]


def deferred_parameters() -> int:
    """How many parameters of a newly built tree hold a ``_FirstValue``."""
    group = typer.main.get_command(app)
    seen = 0

    def walk(node: object) -> None:
        nonlocal seen
        for param in node.params:  # type: ignore[attr-defined]
            seen += type(vars(param).get("_runtime_param")).__name__ == "_FirstValue"
        for sub in getattr(node, "commands", {}).values():
            walk(sub)

    walk(group)
    return seen


def no_coercion_module(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "typer._coercion", None)


def build_takes_two_arguments(monkeypatch: pytest.MonkeyPatch) -> None:
    import typer._coercion as coercion

    real = coercion.build_runtime_param
    monkeypatch.setattr(coercion, "build_runtime_param", lambda d, extra=None: real(d))


def none_is_coerced(monkeypatch: pytest.MonkeyPatch) -> None:
    from typer._coercion import RuntimeParam

    def coerce(self: RuntimeParam, value: object, param: object, ctx: object) -> object:
        return self._coerce_value(value, param=param, ctx=ctx)  # type: ignore[arg-type]

    monkeypatch.setattr(RuntimeParam, "coerce", coerce)


def a_coercion_replaces_coerce(monkeypatch: pytest.MonkeyPatch) -> None:
    from typer._coercion import AdapterRuntimeParam, RuntimeParam

    def coerce(self: RuntimeParam, *args: object, **kwargs: object) -> object:
        return RuntimeParam.coerce(self, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(AdapterRuntimeParam, "coerce", coerce, raising=False)


def cache_renamed(monkeypatch: pytest.MonkeyPatch) -> None:
    from typer._coercion import build_runtime_param
    from typer.core import _TyperParameter

    def get_runtime_param(self: _TyperParameter) -> object:
        if getattr(self, "_cached", None) is None:
            self._cached = build_runtime_param(self.type_descriptor)  # type: ignore[attr-defined]
        return self._cached  # type: ignore[attr-defined]

    monkeypatch.setattr(_TyperParameter, "get_runtime_param", get_runtime_param)


def no_get_runtime_param(monkeypatch: pytest.MonkeyPatch) -> None:
    from typer._coercion import build_runtime_param
    from typer.core import _TyperParameter

    def process_value(self: _TyperParameter, ctx: object, value: object) -> object:
        if not (self.type_descriptor.annotation is bool and isinstance(value, bool)):
            coercion = build_runtime_param(self.type_descriptor)
            value = coercion.coerce(value, param=self, ctx=ctx)  # type: ignore[arg-type]
        if self.required and self.value_is_missing(value):
            raise typer.core._click.exceptions.MissingParameter(ctx=ctx, param=self)  # type: ignore[arg-type]
        if self.callback is not None:
            value = self.callback(ctx, self, value)
        return value

    monkeypatch.delattr(_TyperParameter, "get_runtime_param")
    monkeypatch.setattr(_TyperParameter, "process_value", process_value)


def built_up_front(monkeypatch: pytest.MonkeyPatch) -> None:
    from typer.core import TyperArgument, TyperOption

    for kind in (TyperOption, TyperArgument):
        real = kind.__init__

        def init(self: object, *args: object, real: object = real, **kwargs: object) -> None:
            real(self, *args, **kwargs)  # type: ignore[operator]
            self.get_runtime_param()  # type: ignore[attr-defined]

        monkeypatch.setattr(kind, "__init__", init)


@pytest.mark.parametrize(
    "change",
    [
        no_coercion_module,
        build_takes_two_arguments,
        none_is_coerced,
        a_coercion_replaces_coerce,
        cache_renamed,
        no_get_runtime_param,
        built_up_front,
    ],
)
def test_a_changed_typer_keeps_its_own_coercion(
    change: object, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / "alphas").mkdir()
    change(monkeypatch)  # type: ignore[operator]
    assert deferred_parameters() == 0
    for args in SIMULATED_ARGS:
        argv = [*args, "--home", str(tmp_path)]
        mine = answer(app, argv)
        assert mine == answer(plain_tree(), argv)
        if "two" in args or "1001" in args:
            assert mine[0] != 0


def test_this_typer_is_deferred_and_still_refuses_a_bad_value(tmp_path: Path) -> None:
    (tmp_path / "alphas").mkdir()
    assert deferred_parameters() > 0
    refused = answer(app, ["runs", "list", "--json", "--page", "two", "--home", str(tmp_path)])
    assert refused[0] != 0
    assert refused == answer(
        plain_tree(), ["runs", "list", "--json", "--page", "two", "--home", str(tmp_path)]
    )


def bare_option(**fields: object) -> object:
    """A Typer option object with only ``fields`` set, as a parameter of a changed Typer."""
    from typer.core import TyperOption

    option = object.__new__(TyperOption)
    vars(option).update(fields)
    return option


@pytest.mark.parametrize(
    "fields",
    [
        {"multiple": False, "nargs": 1, "_runtime_param": None},
        {"multiple": False, "nargs": 1, "type_descriptor": object()},
        {"multiple": True, "nargs": 1, "_runtime_param": None, "type_descriptor": object()},
        {"multiple": False, "nargs": -1, "_runtime_param": None, "type_descriptor": object()},
        {"multiple": False, "nargs": 1, "_runtime_param": "built", "type_descriptor": object()},
        {"nargs": 1, "_runtime_param": None, "type_descriptor": object()},
    ],
    ids=["no descriptor", "no cache", "multiple", "variadic", "already built", "no multiple"],
)
def test_a_parameter_the_check_cannot_read_is_left_as_it_was(fields: dict[str, object]) -> None:
    from vector_trading.cli import main

    internals = main._typer_internals()
    assert internals is not None
    option = bare_option(**fields)
    before = dict(vars(option))
    main._defer_param(option, *internals)
    assert vars(option) == before
