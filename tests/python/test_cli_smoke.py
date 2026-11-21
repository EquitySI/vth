"""The first `pbt` (version, alphas, sample, backtest, serve guard) runs end to end."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading.cli.main import app

ALPHAS = Path(__file__).resolve().parents[2] / "alphas"


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "alphas").mkdir()
    shutil.copy(ALPHAS / "sample_momentum.py", tmp_path / "alphas" / "sample_momentum.py")
    monkeypatch.setenv("VT_HOME", str(tmp_path))
    return tmp_path


def test_version_alphas_sample_and_backtest(home: Path) -> None:
    runner = CliRunner()
    assert "vector-trading" in runner.invoke(app, ["version"]).stdout
    assert "sample_momentum" in runner.invoke(app, ["alphas"]).stdout
    sample = runner.invoke(app, ["sample", "--bars", "800"])
    assert sample.exit_code == 0 and (home / "data" / "sample_panel.parquet").exists()
    out = home / "metrics.json"
    run = runner.invoke(app, ["backtest", "sample_momentum", "--output", str(out)])
    assert run.exit_code == 0, run.stdout
    assert "total_return" in json.loads(out.read_text())


def test_serve_refuses_a_remote_address_without_the_flag(home: Path) -> None:
    out = CliRunner().invoke(app, ["serve", "--host", "192.0.2.1"])
    assert out.exit_code != 0
