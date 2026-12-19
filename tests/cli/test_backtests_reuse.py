"""``vth backtest --unsafe-imports`` as a person types it: the run is never reused.

Each call is the person's own command line on a terminal it leads (the only caller the flag
works for). A run with the flag says on stderr that it is not reused next time, and why; the
same command again runs again, and so does the same command without the flag. Without the flag,
the second call reuses the first, as before.
"""

from __future__ import annotations

import json
import shutil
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
from vector_trading.cli.main import app
from vector_trading.host import registry
from vector_trading.services import data as data_service
from vector_trading.services.settings import load_settings
from vector_trading.ta import clear_custom

pytestmark = pytest.mark.integration

PROFILES = Path(vector_trading.__file__).resolve().parent / "profiles"
DATASET = "cli_reuse_panel"
WHY = "started with --unsafe-imports"

PLAIN = """from vector_trading import register_alpha


@register_alpha(name="plain")
def plain(df, lookback: int = 10):
    return (df["close"].pct_change(lookback) > 0.0) * 1.0
"""

IMPORTS = """import json

from vector_trading import register_alpha


@register_alpha(name="imports")
def imports(df, lookback: int = 10):
    lookback = json.loads(json.dumps(lookback))
    return (df["close"].pct_change(lookback) > 0.0) * 1.0
"""


@pytest.fixture
def home(tmp_path: Path) -> Iterator[Path]:
    registry.clear()
    clear_custom()
    (tmp_path / "alphas").mkdir()
    (tmp_path / "alphas" / "plain.py").write_text(PLAIN)
    (tmp_path / "alphas" / "imports.py").write_text(IMPORTS)
    (tmp_path / "profiles").mkdir()
    shutil.copy(PROFILES / "binance_spot.yaml", tmp_path / "profiles" / "binance_spot.yaml")
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    data_service.generate_sample(settings, DATASET, symbols=3, bars_per_symbol=200)
    yield tmp_path
    registry.clear()
    clear_custom()


@pytest.fixture
def typed(home: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Any]:
    """Run ``vth`` in process as a person's own command line on a terminal it leads."""
    cli = CliRunner()
    monkeypatch.delenv("VT_BOT_ID", raising=False)
    monkeypatch.delenv("VT_UNSAFE_IMPORTS", raising=False)
    monkeypatch.setattr(runner, "_leads_terminal", lambda: True)
    monkeypatch.setattr(registry, "_unsafe_granted", False)

    def run(*args: str) -> Any:
        argv = [*args, "--home", str(home)]
        monkeypatch.setattr(sys, "argv", ["vth", *argv])
        registry.clear()  # each call is a new process
        clear_custom()
        return cli.invoke(app, argv)

    return run


def _data(result: Any) -> dict[str, Any]:
    assert result.exit_code == 0, result.stdout + result.stderr
    data: dict[str, Any] = json.loads(result.stdout)["data"]
    return data


BACKTEST = ("backtest", "-a", "plain", "-d", DATASET)


def test_a_run_with_unsafe_imports_runs_again_and_says_why(typed: Callable[..., Any]) -> None:
    first = typed(*BACKTEST, "--unsafe-imports")
    assert first.exit_code == 0, first.stdout + first.stderr
    assert "not reused next time" in first.stderr and WHY in first.stderr
    second = typed(*BACKTEST, "--unsafe-imports")
    assert second.exit_code == 0, second.stdout + second.stderr
    assert "reused run" not in second.stderr
    assert first.stdout.split()[-1] != second.stdout.split()[-1]
    data = _data(typed(*BACKTEST, "--unsafe-imports", "--json"))
    assert "reused" not in data and WHY in data["not_reused"]
    assert WHY in data["diagnostics"]["reuse"]


def test_without_the_flag_it_runs_once_after_an_unsafe_run_then_reuses(
    typed: Callable[..., Any],
) -> None:
    unsafe = _data(typed(*BACKTEST, "--unsafe-imports", "--json"))
    safe = _data(typed(*BACKTEST, "--json"))
    assert "reused" not in safe and safe["run_id"] != unsafe["run_id"]
    assert "not_reused" not in safe
    again = _data(typed(*BACKTEST, "--json"))
    assert again["reused"] is True and again["run_id"] == safe["run_id"]
    text = typed(*BACKTEST)
    assert text.exit_code == 0 and "not reused" not in text.stderr


def test_an_alpha_that_imports_a_module_runs_every_time(typed: Callable[..., Any]) -> None:
    args = ("backtest", "-a", "imports", "-d", DATASET, "--unsafe-imports", "--json")
    runs = [_data(typed(*args)) for _ in range(2)]
    assert all("reused" not in r and WHY in r["not_reused"] for r in runs)
    assert runs[0]["run_id"] != runs[1]["run_id"]
    shown = _data(typed("runs", "show", runs[0]["run_id"], "--json"))
    assert shown["run"]["request"]["unsafe_imports"] is True
    assert WHY in shown["run"]["diagnostics"]["reuse"]
