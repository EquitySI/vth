"""Helpers for the CLI tests: run ``pbt`` in process in a temporary home."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from vector_trading.cli.main import app


@dataclass
class Out:
    code: int
    stdout: str
    stderr: str

    def json(self) -> dict[str, Any]:
        return json.loads(self.stdout)

    def lines(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.stdout.splitlines() if line.strip()]


@pytest.fixture
def home(tmp_path: Path) -> Path:
    (tmp_path / "alphas").mkdir()
    return tmp_path


@pytest.fixture
def pbt(home: Path) -> Callable[..., Out]:
    runner = CliRunner()

    def run(*args: str, input: str | None = None) -> Out:
        result = runner.invoke(app, [*args, "--home", str(home)], input=input)
        return Out(result.exit_code, result.stdout, result.stderr)

    return run
