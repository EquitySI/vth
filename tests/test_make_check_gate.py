"""The `make check` gate: the build slot wraps only the heavy Rust steps, pytest runs in workers.

The plan tests read the commands `make -n` would run. The run tests run `make check` and
`make test` with every tool replaced by a script that logs its arguments, so nothing is built.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SLOT = "/opt/slot/swe-build-slot"
MAKE = shutil.which("make")

pytestmark = pytest.mark.skipif(MAKE is None, reason="make is not installed")


def make(*arguments: str) -> subprocess.CompletedProcess[str]:
    assert MAKE is not None
    return subprocess.run(
        [MAKE, "--no-print-directory", *arguments],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def planned(*assignments: str) -> list[str]:
    """The command lines of `make -n check`, with pytest named `pytest`."""
    result = make("-n", "check", "PYTEST=pytest", *assignments)
    assert result.returncode == 0, result.stderr
    return [line.strip() for line in result.stdout.splitlines()]


def lines_with(lines: list[str], word: str) -> list[str]:
    return [line for line in lines if word in line]


def pytest_runs(lines: list[str]) -> list[str]:
    """The pytest commands, each without its echo and its status handling."""
    runs = []
    for line in lines_with(lines, "pytest"):
        for part in line.split(";"):
            command = part.strip()
            if command.startswith("pytest"):
                runs.append(command.removesuffix("|| status=1").strip())
    return runs


def test_the_slot_wraps_clippy_and_cargo_test_only() -> None:
    lines = planned(f"BUILD_SLOT={SLOT}")
    wrapped = lines_with(lines, SLOT)
    assert len(wrapped) == 2
    assert "clippy --workspace --all-targets" in wrapped[0]
    assert "test --workspace" in wrapped[1]
    for word in ("fmt --all --check", "deny check", "ruff", "mypy", "pytest"):
        for line in lines_with(lines, word):
            assert SLOT not in line, line


def test_an_empty_slot_runs_the_rust_steps_directly() -> None:
    lines = planned("BUILD_SLOT=")
    assert not lines_with(lines, "swe-build-slot")
    assert lines_with(lines, "clippy --workspace --all-targets")


def test_pytest_runs_four_workers_then_the_serial_tests_by_default() -> None:
    assert pytest_runs(planned()) == [
        'pytest -n 4 -m "not slow and not serial"',
        'pytest -p no:xdist -m "serial and not slow"',
    ]


@pytest.mark.parametrize("workers", ["2", "6"])
def test_the_worker_count_is_overridable(workers: str) -> None:
    assert pytest_runs(planned(f"PYTEST_WORKERS={workers}")) == [
        f'pytest -n {workers} -m "not slow and not serial"',
        'pytest -p no:xdist -m "serial and not slow"',
    ]


@pytest.mark.parametrize("workers", ["0", "1", "serial"])
def test_one_worker_or_serial_runs_every_test_in_one_process(workers: str) -> None:
    assert pytest_runs(planned(f"PYTEST_WORKERS={workers}")) == ["pytest -p no:xdist"]


def fake_tools(folder: Path, failing: str) -> dict[str, str]:
    """Scripts for every tool of the gate that log their arguments; `failing` exits 1."""
    log = folder / "calls.log"
    assignments = {}
    for name in ("CARGO", "RUFF", "MYPY", "PYTEST", "BUILD_SLOT", "LOGIC"):
        script = folder / name.lower()
        status = 1 if name == failing else 0
        body = f'echo "{name} $*" >> "{log}"\n'
        if name == "BUILD_SLOT":
            body += '"$@"\nexit $?\n'
        script.write_text(f"#!/bin/sh\n{body}exit {status}\n", encoding="utf-8")
        script.chmod(0o755)
        assignments[name] = str(script)
    return assignments


def run_gate(tmp_path: Path, target: str, failing: str = "") -> tuple[int, list[str]]:
    tools = fake_tools(tmp_path, failing)
    result = make(target, *(f"{name}={path}" for name, path in tools.items()))
    log = tmp_path / "calls.log"
    calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    return result.returncode, calls


@pytest.mark.skipif(os.name != "posix", reason="the fake tools are shell scripts")
def test_check_runs_every_step_with_the_slot_around_the_rust_build(tmp_path: Path) -> None:
    status, calls = run_gate(tmp_path, "check")
    cargo = tmp_path / "cargo"
    assert status == 0
    assert calls == [
        "CARGO fmt --all --check",
        f"BUILD_SLOT {cargo} clippy --workspace --all-targets -- -D warnings",
        "CARGO clippy --workspace --all-targets -- -D warnings",
        f"BUILD_SLOT {cargo} test --workspace",
        "CARGO test --workspace",
        "CARGO deny --version",
        "CARGO deny check bans licenses sources",
        "RUFF format --check .",
        "RUFF check .",
        "MYPY vector_trading",
        "PYTEST -n 4 -m not slow and not serial",
        "PYTEST -p no:xdist -m serial and not slow",
        "LOGIC --quick",
    ]


@pytest.mark.skipif(os.name != "posix", reason="the fake tools are shell scripts")
def test_a_failing_logic_step_fails_check(tmp_path: Path) -> None:
    status, calls = run_gate(tmp_path, "check", failing="LOGIC")
    assert status != 0
    assert calls[-1] == "LOGIC --quick"


@pytest.mark.skipif(os.name != "posix", reason="the fake tools are shell scripts")
@pytest.mark.parametrize("target", ["check", "test"])
def test_a_failing_parallel_pass_still_runs_the_serial_pass_and_fails(
    tmp_path: Path, target: str
) -> None:
    status, calls = run_gate(tmp_path, target, failing="PYTEST")
    assert status != 0
    assert [call for call in calls if call.startswith("PYTEST")] == [
        "PYTEST -n 4 -m not slow and not serial",
        "PYTEST -p no:xdist -m serial and not slow",
    ]
