"""``vth`` is the command and ``pbt`` an alias with a notice until 0.3.0 (Spec 36 section 3.1)."""

import os
import pty
import signal
import subprocess
import sys
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from vector_trading.cli import main as cli_main

REPO_ROOT = Path(__file__).resolve().parents[2]
NOTICE = "pbt is now vth; the pbt command stops working in 0.3.0."


@pytest.fixture(autouse=True)
def keep_signal_handlers(monkeypatch: pytest.MonkeyPatch) -> None:
    """``main()`` installs cancel handlers; keep them out of the test process."""
    monkeypatch.setattr(signal, "signal", lambda *_args: None)


@pytest.fixture
def main_calls(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """Replace ``main()`` with a recorder of the arguments it would run."""
    calls: list[list[str]] = []
    monkeypatch.setattr(cli_main, "main", lambda: calls.append(sys.argv[1:]))
    return calls


def stderr_is_terminal(monkeypatch: pytest.MonkeyPatch, value: bool) -> None:
    monkeypatch.setattr(sys.stderr, "isatty", lambda: value)


def run_help(monkeypatch: pytest.MonkeyPatch, entry: Callable[[], None], argv0: str) -> int:
    monkeypatch.setattr(sys, "argv", [argv0, "--help"])
    with pytest.raises(SystemExit) as exc:
        entry()
    code = exc.value.code
    return code if isinstance(code, int) else 1


def first_line(text: str) -> str:
    return next(line.strip() for line in text.splitlines() if line.strip())


def test_pyproject_declares_both_scripts() -> None:
    with (REPO_ROOT / "pyproject.toml").open("rb") as fh:
        scripts = tomllib.load(fh)["project"]["scripts"]
    assert scripts == {
        "vth": "vector_trading.cli.main:main",
        "pbt": "vector_trading.cli.main:legacy_main",
    }


def test_main_usage_names_vth_whatever_argv0(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run_help(monkeypatch, cli_main.main, "/usr/local/bin/pbt") == 0
    out = capsys.readouterr().out
    assert first_line(out).startswith("Usage: vth ")
    assert "Vector Trading Harness: backtest alphas" in out


def test_legacy_main_usage_names_vth(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    stderr_is_terminal(monkeypatch, False)
    assert run_help(monkeypatch, cli_main.legacy_main, "pbt") == 0
    captured = capsys.readouterr()
    assert first_line(captured.out).startswith("Usage: vth ")
    assert captured.err == ""


def test_legacy_main_writes_the_notice_once_on_a_terminal(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    main_calls: list[list[str]],
) -> None:
    stderr_is_terminal(monkeypatch, True)
    monkeypatch.setattr(sys, "argv", ["pbt", "runs", "list"])
    cli_main.legacy_main()
    assert capsys.readouterr().err == NOTICE + "\n"
    assert main_calls == [["runs", "list"]]


@pytest.mark.parametrize("flag", ["--json", "--ndjson"])
def test_legacy_main_is_quiet_for_machine_output(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    main_calls: list[list[str]],
    flag: str,
) -> None:
    stderr_is_terminal(monkeypatch, True)
    monkeypatch.setattr(sys, "argv", ["pbt", "runs", "list", flag])
    cli_main.legacy_main()
    assert capsys.readouterr().err == ""
    assert main_calls == [["runs", "list", flag]]


def test_legacy_main_is_quiet_when_stderr_is_not_a_terminal(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    main_calls: list[list[str]],
) -> None:
    stderr_is_terminal(monkeypatch, False)
    monkeypatch.setattr(sys, "argv", ["pbt", "runs", "list"])
    cli_main.legacy_main()
    assert capsys.readouterr().err == ""
    assert main_calls == [["runs", "list"]]


def test_main_writes_no_notice_on_a_terminal(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    stderr_is_terminal(monkeypatch, True)
    assert run_help(monkeypatch, cli_main.main, "vth") == 0
    assert NOTICE not in capsys.readouterr().err


def installed_script(name: str) -> Path:
    path = Path(sys.executable).parent / name
    assert path.is_file(), f"{path} is missing: install the package (make install)"
    return path


def run_script(name: str, args: list[str], home: Path, terminal: bool) -> tuple[int, str, str]:
    """Run an installed script; stderr goes to a pseudo-terminal when ``terminal``."""
    env = {**os.environ, "VT_HOME": str(home)}
    env.pop("VT_BOT_ID", None)
    cmd = [str(installed_script(name)), *args]
    if not terminal:
        proc = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=120)
        return proc.returncode, proc.stdout, proc.stderr
    leader, follower = pty.openpty()
    try:
        proc = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=follower,
            env=env,
            timeout=120,
        )
    finally:
        os.close(follower)
    chunks: list[bytes] = []
    try:
        while chunk := os.read(leader, 4096):
            chunks.append(chunk)
    except OSError:
        pass
    finally:
        os.close(leader)
    err = b"".join(chunks).decode().replace("\r\n", "\n")
    return proc.returncode, proc.stdout.decode(), err


@pytest.mark.integration
@pytest.mark.parametrize("name", ["vth", "pbt"])
def test_installed_script_runs_version(name: str, tmp_path: Path) -> None:
    code, out, err = run_script(name, ["version"], tmp_path, terminal=False)
    assert code == 0, err
    assert out.startswith("vector-trading ")
    assert err == ""


@pytest.mark.integration
def test_installed_pbt_writes_the_notice_on_a_terminal(tmp_path: Path) -> None:
    code, out, err = run_script("pbt", ["version"], tmp_path, terminal=True)
    assert code == 0, err
    assert out.startswith("vector-trading ")
    assert err.count(NOTICE) == 1


@pytest.mark.integration
def test_installed_pbt_json_stays_quiet_on_a_terminal(tmp_path: Path) -> None:
    code, out, err = run_script("pbt", ["version", "--json"], tmp_path, terminal=True)
    assert code == 0, err
    assert '"vt.version.v1"' in out
    assert NOTICE not in err


@pytest.mark.integration
def test_installed_vth_writes_no_notice_on_a_terminal(tmp_path: Path) -> None:
    code, _, err = run_script("vth", ["version"], tmp_path, terminal=True)
    assert code == 0, err
    assert NOTICE not in err


@pytest.mark.integration
def test_installed_pbt_usage_error_names_vth(tmp_path: Path) -> None:
    code, _, err = run_script("pbt", ["no-such-command"], tmp_path, terminal=False)
    assert code == 2
    assert "vth" in err
    assert "pbt" not in err


@pytest.mark.parametrize(
    ("installed", "started"),
    [
        ({"vth-tui", "pbt-tui"}, "/bin/vth-tui"),
        ({"pbt-tui"}, "/bin/pbt-tui"),
    ],
)
def test_tui_looks_for_vth_tui_then_pbt_tui(
    monkeypatch: pytest.MonkeyPatch,
    pbt: Callable[..., Any],
    installed: set[str],
    started: str,
) -> None:
    from vector_trading.cli.commands import serve

    calls: list[list[str]] = []
    monkeypatch.setattr(
        serve.shutil, "which", lambda name: f"/bin/{name}" if name in installed else None
    )
    monkeypatch.setattr(serve.subprocess, "call", lambda argv: calls.append(argv) or 0)
    out = pbt("tui", "--json")
    assert out.code == 0, out.stdout
    assert calls[0][0] == started
