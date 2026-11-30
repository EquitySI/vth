"""The `make check` gate: the build slot wraps only the heavy Rust steps, pytest runs in workers.

Reads the commands `make -n check` would run, so nothing is built or tested here.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SLOT = "/opt/slot/swe-build-slot"
MAKE = shutil.which("make")

pytestmark = pytest.mark.skipif(MAKE is None, reason="make is not installed")


def planned(*assignments: str) -> list[str]:
    """The command lines of `make -n check` with the given variable assignments."""
    assert MAKE is not None
    result = subprocess.run(
        [MAKE, "--no-print-directory", "-n", "check", *assignments],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return [
        line.strip() for line in result.stdout.splitlines() if not line.strip().startswith("echo")
    ]


def lines_with(lines: list[str], word: str) -> list[str]:
    return [line for line in lines if word in line]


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


def test_pytest_runs_four_workers_by_default() -> None:
    (line,) = lines_with(planned(), "pytest")
    assert "pytest -n 4 " in line


@pytest.mark.parametrize("workers", ["2", "6"])
def test_the_worker_count_is_overridable(workers: str) -> None:
    (line,) = lines_with(planned(f"PYTEST_WORKERS={workers}"), "pytest")
    assert f"pytest -n {workers} " in line


@pytest.mark.parametrize("workers", ["0", "1", "serial"])
def test_one_worker_or_serial_runs_in_one_process(workers: str) -> None:
    (line,) = lines_with(planned(f"PYTEST_WORKERS={workers}"), "pytest")
    assert "pytest -p no:xdist " in line
    assert " -n " not in line
