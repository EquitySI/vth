"""The caller rule on ``runs export --out``, ``profiles init --output`` and ``tui --binary``.

Each option works only on a command a person types on their own terminal, the rule of ``chat
harnesses set --path`` (``runner._typed_local``): no gateway call, no ``VT_BOT_ID``, the value
typed in this process's own argv (as ``-o FILE``, ``--out=FILE`` or ``-oFILE``) and this process
in the foreground of its terminal. Every other caller gets a ``CONFIG_ERROR`` before any file is
written or any program starts, and the message repeats no path. A person on their own terminal
sees the same output and exit code as before; ``runs export`` to stdout and ``tui`` without
``--binary`` keep working for every caller.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

import vector_trading
from vector_trading.cli import runner
from vector_trading.cli.main import app, root_command
from vector_trading.host import registry
from vector_trading.product import TUI_PROG
from vector_trading.services import backtest as backtest_service
from vector_trading.services import data as data_service
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.store import Store

pytestmark = pytest.mark.integration

PROFILES = Path(vector_trading.__file__).resolve().parent / "profiles"
DATASET = "caller_panel"
ALPHA = """from vector_trading import register_alpha


@register_alpha(name="plain")
def plain(df, lookback: int = 10):
    return (df["close"].pct_change(lookback) > 0.0) * 1.0
"""
REFUSED = "only on a command a person types on their own terminal"


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    registry.clear()
    root = tmp_path / "home"
    (root / "alphas").mkdir(parents=True)
    (root / "alphas" / "plain.py").write_text(ALPHA)
    (root / "profiles").mkdir()
    shutil.copy(PROFILES / "binance_spot.yaml", root / "profiles" / "binance_spot.yaml")
    monkeypatch.delenv("VT_BOT_ID", raising=False)
    monkeypatch.delenv("VT_HOME", raising=False)
    monkeypatch.chdir(tmp_path)
    yield root
    registry.clear()


def _settings(home: Path) -> Settings:
    return load_settings({"VT_HOME": str(home)}).ensure()


@pytest.fixture
def run_id(home: Path) -> str:
    settings = _settings(home)
    data_service.generate_sample(settings, DATASET, symbols=2, bars_per_symbol=60)
    store = Store(settings.db_path)
    try:
        request = {"alpha": "plain", "dataset": DATASET}
        return str(backtest_service.run_backtest(settings, store, request)["run_id"])
    finally:
        store.close()


@pytest.fixture
def tui_program(tmp_path: Path) -> Path:
    """A stand-in for the terminal UI: it records its arguments and exits 7."""
    folder = tmp_path / "bin"
    folder.mkdir()
    program = folder / TUI_PROG
    program.write_text(f'#!/bin/sh\necho "$@" > "{tmp_path}/tui-ran"\nexit 7\n')
    program.chmod(program.stat().st_mode | stat.S_IXUSR)
    return program


Call = Callable[..., Any]


@pytest.fixture
def cli(home: Path, monkeypatch: pytest.MonkeyPatch) -> Call:
    """``vth`` in process. ``typed=True`` makes the call a person's own command line on a terminal
    it leads; ``bot=True`` adds ``VT_BOT_ID``; ``argv`` replaces the process's command line."""
    invoke = CliRunner().invoke

    def run(
        *args: str, typed: bool = False, bot: bool = False, argv: list[str] | None = None
    ) -> Any:
        full = [*args, "--home", str(home)]
        monkeypatch.setattr(sys, "argv", ["vth", *(full if argv is None else argv)])
        monkeypatch.setattr(runner, "_leads_terminal", lambda: typed)
        if bot:
            monkeypatch.setenv("VT_BOT_ID", "father")
        else:
            monkeypatch.delenv("VT_BOT_ID", raising=False)
        return invoke(app, full)

    return run


def _gateway(home: Path, *argv: str) -> dict[str, Any]:
    shared = runner.Shared(_settings(home))
    out: dict[str, Any] = runner.run_in_process(
        root_command(), [*argv, "--home", str(home), "--json"], shared=shared, stdin=""
    )
    return out


def _refused(result: Any, *hidden: str) -> None:
    assert result.exit_code == 1, result.stdout + result.stderr
    assert REFUSED in result.stderr
    for text in hidden:
        assert text not in result.stdout + result.stderr


# ---- runs export --out ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "spelling",
    [("-o", "out.csv"), ("--out", "out.csv"), ("--out=out.csv",), ("-oout.csv",),
     ("-o", "./out.csv"), ("--out", "sub//../out.csv")],
    ids=["short", "long", "long_eq", "short_joined", "dot_slash", "dotdot"],
)  # fmt: skip
def test_runs_export_out_on_a_persons_terminal_writes_as_before(
    cli: Call, run_id: str, tmp_path: Path, spelling: tuple[str, ...]
) -> None:
    if "sub" in spelling[-1]:
        (tmp_path / "sub").mkdir()
    result = cli("runs", "export", run_id, "--what", "trades", *spelling, typed=True)
    assert result.exit_code == 0, result.stdout + result.stderr
    written = Path(spelling[-1].removeprefix("--out=").removeprefix("-o"))
    assert result.stdout == f"Wrote {written}\n"
    assert (tmp_path / written).read_text().startswith("datetime,")
    data = json.loads(
        cli(
            "runs", "export", run_id, *spelling[:-1], spelling[-1] + ".json", "--json", typed=True
        ).stdout
    )
    assert data["ok"] is True and data["data"]["what"] == "equity"


@pytest.mark.parametrize("caller", ["no_terminal", "bot", "not_in_argv"])
def test_runs_export_out_from_another_caller_is_refused_before_writing(
    cli: Call, run_id: str, tmp_path: Path, caller: str
) -> None:
    target = tmp_path / "refused.csv"
    args = ("runs", "export", run_id, "-o", str(target))
    if caller == "no_terminal":
        result = cli(*args)
    elif caller == "bot":
        result = cli(*args, typed=True, bot=True)
    else:
        result = cli(*args, typed=True, argv=["runs", "export", run_id, "-o", "other.csv"])
    _refused(result, str(target), "refused.csv")
    assert "--out FILE" in result.stderr
    assert not target.exists()


def test_runs_export_out_through_the_gateway_is_refused(
    home: Path, run_id: str, tmp_path: Path
) -> None:
    target = tmp_path / "gateway.csv"
    out = _gateway(home, "runs", "export", run_id, "-o", str(target))
    assert out["ok"] is False and out["error"]["code"] == "CONFIG_ERROR"
    assert REFUSED in out["error"]["message"] and str(target) not in out["error"]["message"]
    assert not target.exists()
    to_stdout = _gateway(home, "runs", "export", run_id, "--what", "trades", "--format", "json")
    assert to_stdout["ok"] is True and to_stdout["data"]["content"]


def test_runs_export_to_stdout_works_for_every_caller(cli: Call, run_id: str) -> None:
    typed = cli("runs", "export", run_id, "--what", "trades", typed=True)
    for result in (cli("runs", "export", run_id, "--what", "trades"), typed):
        assert result.exit_code == 0, result.stderr
        assert result.stdout.startswith("datetime,")
    bot = cli("runs", "export", run_id, "--what", "trades", typed=True, bot=True)
    assert bot.exit_code == 0 and bot.stdout == typed.stdout


# ---- profiles init --output ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "spelling",
    [("-o", "mine.yaml"), ("--output", "./mine.yaml"), ("--output=mine.yaml",), ("-omine.yaml",)],
    ids=["short", "long_dot", "long_eq", "short_joined"],
)
def test_profiles_init_output_on_a_persons_terminal_writes_as_before(
    cli: Call, tmp_path: Path, spelling: tuple[str, ...]
) -> None:
    result = cli("profiles", "init", *spelling, "--extends", "binance_spot", typed=True)
    assert result.exit_code == 0, result.stdout + result.stderr
    assert result.stdout == "Wrote mine.yaml.\n"
    assert "binance_spot" in (tmp_path / "mine.yaml").read_text()
    again = cli("profiles", "init", *spelling, typed=True)
    assert again.exit_code != 0 and REFUSED not in again.stderr  # never overwrites, as before


@pytest.mark.parametrize("caller", ["no_terminal", "bot", "not_in_argv"])
def test_profiles_init_output_from_another_caller_is_refused_before_writing(
    cli: Call, tmp_path: Path, caller: str
) -> None:
    target = tmp_path / "refused.yaml"
    args = ("profiles", "init", "-o", str(target))
    if caller == "no_terminal":
        result = cli(*args)
    elif caller == "bot":
        result = cli(*args, typed=True, bot=True)
    else:
        result = cli(*args, typed=True, argv=["profiles", "init", "-o", "other.yaml"])
    _refused(result, str(target), "refused.yaml")
    assert "--output FILE" in result.stderr
    assert not target.exists()


# ---- tui --binary --------------------------------------------------------------------------------


def test_tui_binary_on_a_persons_terminal_runs_it_as_before(
    cli: Call, home: Path, tui_program: Path, tmp_path: Path
) -> None:
    for spelling in (("--binary", str(tui_program)), (f"--binary={tui_program}",)):
        (tmp_path / "tui-ran").unlink(missing_ok=True)
        result = cli("tui", *spelling, "--json", typed=True)
        assert result.exit_code == 0, result.stdout + result.stderr
        assert json.loads(result.stdout)["data"] == {"exit_code": 7}
        assert (tmp_path / "tui-ran").read_text().split() == ["--home", str(home)]


@pytest.mark.parametrize("caller", ["no_terminal", "bot", "not_in_argv"])
def test_tui_binary_from_another_caller_is_refused_before_it_starts(
    cli: Call, tui_program: Path, tmp_path: Path, caller: str
) -> None:
    args = ("tui", "--binary", str(tui_program))
    if caller == "no_terminal":
        result = cli(*args)
    elif caller == "bot":
        result = cli(*args, typed=True, bot=True)
    else:
        result = cli(*args, typed=True, argv=["tui", "--binary", "/bin/true"])
    assert result.exit_code == 1, result.stdout + result.stderr
    assert "tui --binary" in result.stderr and "own terminal" in result.stderr
    assert str(tui_program) not in result.stdout + result.stderr
    assert not (tmp_path / "tui-ran").exists()


def test_tui_without_binary_still_finds_the_program_for_any_caller(
    cli: Call, tui_program: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", f"{tui_program.parent}{os.pathsep}{os.environ.get('PATH', '')}")
    result = cli("tui", "--json")
    assert result.exit_code == 0, result.stdout + result.stderr
    assert json.loads(result.stdout)["data"] == {"exit_code": 7}
    assert (tmp_path / "tui-ran").exists()
