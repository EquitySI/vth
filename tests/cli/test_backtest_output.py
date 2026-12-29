"""The backtest output carries the Spec 13 fields and the assumptions block (Spec 13 sections 5
and 6, Spec 10 section 6.1)."""

import re
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import moved_profiles
import pytest

from tests.cli.conftest import Out
from vector_trading import _core
from vector_trading.services import backtest as backtest_service
from vector_trading.services import data as data_service
from vector_trading.services import profiles as profile_service
from vector_trading.services.settings import load_settings
from vector_trading.services.store import Store

ALPHAS = Path(__file__).resolve().parents[2] / "alphas"
NEW_KEYS = {"params", "currency", "period", "trades_count", "assumptions"}
ARGS = ("backtest", "-a", "sample_momentum", "-d", "sample_panel")


@pytest.fixture
def vt_home(home: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A temporary VT_HOME with the sample_momentum alpha."""
    monkeypatch.setenv("VT_HOME", str(home))
    shutil.copy(ALPHAS / "sample_momentum.py", home / "alphas" / "sample_momentum.py")
    return home


@pytest.fixture
def ready(pbt: Callable[..., Out], vt_home: Path) -> Callable[..., Out]:
    assert pbt("data", "sample", "--bars", "600").code == 0
    return pbt


def test_run_backtest_returns_the_five_keys(vt_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = load_settings({"VT_HOME": str(vt_home)}).ensure()
    data_service.generate_sample(settings, bars_per_symbol=600)
    results: list[Any] = []
    simulate = _core.simulate

    def spy(*args: Any, **kwargs: Any) -> Any:
        result = simulate(*args, **kwargs)
        results.append(result)
        return result

    monkeypatch.setattr(backtest_service._core, "simulate", spy)
    request = {
        "alpha": "sample_momentum",
        "dataset": "sample_panel",
        "params": {"lookback": 10},
    }
    out = backtest_service.run_backtest(settings, Store(settings.db_path), request)

    assert set(out) >= NEW_KEYS
    assert "reused" not in out and "equity_curve" in out
    (result,) = results
    assert out["assumptions"] == result.assumptions()
    assert all(isinstance(line, str) for line in out["assumptions"])
    assert out["params"] == {
        "lookback": 10,
        "ema_span": 50,
        "rsi_max": 70.0,
        "top_pct": 0.20,
    }
    profile = profile_service.get_profile(settings, "binance_spot")
    assert out["currency"] == profile.currency
    assert isinstance(out["currency"], str) and out["currency"]
    period = out["period"]
    assert set(period) == {"start", "end", "bars"}
    datetimes = result.equity["datetime"]
    assert period["start"] == datetimes[0].strftime("%Y-%m-%dT%H:%M:%SZ")
    assert period["end"] == datetimes[-1].strftime("%Y-%m-%dT%H:%M:%SZ")
    assert period["bars"] == result.diagnostics["bars"] == len(datetimes)
    assert isinstance(period["bars"], int)
    assert isinstance(out["trades_count"], int)
    assert out["trades_count"] == out["metrics"]["trades"]


def test_backtest_json_has_the_new_keys(ready: Callable[..., Out]) -> None:
    out = ready(*ARGS, "--json")
    assert out.code == 0, out.stderr + out.stdout
    data = out.json()["data"]
    assert set(data) >= NEW_KEYS
    assert "reused" not in data and "equity_curve" in data
    assert data["assumptions"] and all(isinstance(a, str) for a in data["assumptions"])
    assert data["trades_count"] == data["metrics"]["trades"]
    assert data["period"]["bars"] > 0
    assert data["currency"] and data["params"]["lookback"] == 20


def test_backtest_text_ends_with_assumptions_then_run_id(
    ready: Callable[..., Out],
) -> None:
    expected = ready(*ARGS, "--json").json()["data"]["assumptions"]
    out = ready(*ARGS)
    assert out.code == 0, out.stderr + out.stdout
    lines = out.stdout.rstrip("\n").split("\n")
    match = re.fullmatch(r"run ([0-9a-f]{16})", lines[-1])
    assert match, lines[-1]
    block = ["Assumptions", *expected]
    assert lines[-len(block) - 2 : -2] == block
    assert lines[-2] == ""
    shown = ready("runs", "show", match.group(1), "--json")
    assert shown.code == 0, shown.stderr + shown.stdout


def test_unsaved_backtest_text_says_not_saved(ready: Callable[..., Out]) -> None:
    out = ready(*ARGS, "--no-save")
    assert out.code == 0, out.stderr + out.stdout
    lines = out.stdout.rstrip("\n").split("\n")
    assert lines[-1] == "run (not saved)"
    assert "Assumptions" in lines


def _risk_line(assumptions: list[str]) -> str:
    assert not any("not applied" in a for a in assumptions), assumptions
    (line,) = [a for a in assumptions if a.startswith("Risk rules applied:")]
    return line


def test_default_risk_assumptions_name_only_mode_and_leverage(
    ready: Callable[..., Out],
) -> None:
    out = ready(*ARGS, "--json")
    assert out.code == 0, out.stderr + out.stdout
    data = out.json()["data"]
    assert _risk_line(data["assumptions"]) == (
        "Risk rules applied: position mode LONG_ONLY and the leverage limit on the "
        "weights; caps: none; stops: none; breakers: none."
    )
    rules = data["diagnostics"]["rule_counts"]
    assert not {"ASSET_CAP", "SECTOR_CAP", "STOPPED", "HALTED"} & set(rules)


def test_risk_flags_are_named_as_applied_and_the_run_applied_them(
    ready: Callable[..., Out],
) -> None:
    flags = ("--stop-loss", "0.02", "--max-drawdown", "0.1", "--max-asset-weight", "0.1")
    out = ready(*ARGS, *flags, "--json")
    assert out.code == 0, out.stderr + out.stdout
    data = out.json()["data"]
    expected = (
        "Risk rules applied: position mode LONG_ONLY and the leverage limit on the "
        "weights; caps: asset 10%; stops: stop loss 2% (intrabar); "
        "breakers: max drawdown 10% (flatten and halt)."
    )
    assert _risk_line(data["assumptions"]) == expected
    assert data["diagnostics"]["rule_counts"].get("ASSET_CAP", 0) > 0
    text = ready(*ARGS, *flags, "--no-save")
    assert text.code == 0, text.stderr + text.stdout
    assert expected in text.stdout.split("\n")


def _side(assumptions: list[str]) -> str:
    return assumptions[0].split(", ")[4]


@pytest.mark.parametrize(
    ("mode", "side"),
    [((), "long/short"), (("--position-mode", "LONG_ONLY"), "long-only")],
)
def test_line_one_names_the_side_of_the_resolved_position_mode(
    ready: Callable[..., Out], vt_home: Path, mode: tuple[str, ...], side: str
) -> None:
    moved_profiles.put(vt_home / "profiles", "binance_perp")
    out = ready(*ARGS, "-p", "binance_perp", *mode, "--json")
    assert out.code == 0, out.stderr + out.stdout
    assumptions = out.json()["data"]["assumptions"]
    assert assumptions[0].startswith("Assumptions: profile binance_perp, "), assumptions[0]
    assert _side(assumptions) == side, assumptions[0]
    resolved = "LONG_ONLY" if mode else "LONG_SHORT"
    assert f"position mode {resolved} and" in _risk_line(assumptions)


# -- an alpha that prints (BACK-39) -------------------------------------------------------------

LOUD = "loud: evaluating the alpha"
LOUD_SOURCE = f'''from vector_trading import DataFrame, Series, register_alpha


@register_alpha("loud_momentum", description="Prints while it runs")
def loud_momentum(df: DataFrame, lookback: int = 20) -> Series:
    print("{LOUD}")
    return (df["close"].pct_change(lookback) > 0.0) * 1.0
'''
LOUD_ARGS = ("backtest", "-a", "loud_momentum", "-d", "sample_panel")


@pytest.fixture
def loud(ready: Callable[..., Out], vt_home: Path) -> Callable[..., Out]:
    (vt_home / "alphas" / "loud_momentum.py").write_text(LOUD_SOURCE, encoding="utf-8")
    return ready


def test_what_the_alpha_prints_goes_to_stderr_and_json_stays_one_document(
    loud: Callable[..., Out],
) -> None:
    out = loud(*LOUD_ARGS, "--json")
    assert out.code == 0, out.stderr + out.stdout
    assert out.stdout.count("\n") == 1 and out.json()["ok"] is True
    assert LOUD not in out.stdout
    assert LOUD in out.stderr


def test_ndjson_lines_stay_json_when_the_alpha_prints(loud: Callable[..., Out]) -> None:
    out = loud(*LOUD_ARGS, "--ndjson")
    assert out.code == 0, out.stderr + out.stdout
    events = out.lines()
    assert events[-1]["event"] == "result"
    assert LOUD in out.stderr


def test_the_text_output_has_no_printed_line(loud: Callable[..., Out]) -> None:
    out = loud(*LOUD_ARGS, "--no-save")
    assert out.code == 0, out.stderr + out.stdout
    assert LOUD not in out.stdout
    assert out.stdout.rstrip("\n").split("\n")[-1] == "run (not saved)"


def test_stdout_is_restored_after_the_alpha_ran(loud: Callable[..., Out]) -> None:
    import sys

    before = sys.stdout
    assert loud(*LOUD_ARGS, "--json").code == 0
    assert sys.stdout is before


def test_a_real_process_prints_one_json_document(vt_home: Path, loud: Callable[..., Out]) -> None:
    """The whole command in its own process, so file descriptor 1 is the real stdout."""
    import json
    import os
    import subprocess
    import sys

    env = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
    env["VT_HOME"] = str(vt_home)
    done = subprocess.run(
        [sys.executable, "-c", "from vector_trading.cli.main import main; main()",
         *LOUD_ARGS, "--json"],
        capture_output=True, text=True, env=env, timeout=600, check=False,
    )  # fmt: skip
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.count("\n") == 1
    assert json.loads(done.stdout)["schema"] == "vt.backtest.v1"
    assert LOUD in done.stderr
