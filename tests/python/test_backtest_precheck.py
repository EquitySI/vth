"""The automatic look-ahead pre-check of ``backtest`` (Spec 06 section 3, Spec 10 sections 3 and
6.1): it runs before simulating, refuses a leaky alpha with exit code 3 and records whether it
ran."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from typer.testing import CliRunner

from vector_trading import _core, ta
from vector_trading.cli.main import app
from vector_trading.errors import ConfigError, LookaheadBiasError
from vector_trading.host import registry
from vector_trading.services import backtest as backtest_service
from vector_trading.services import check as check_service
from vector_trading.services import data as data_service
from vector_trading.services import profiles as profile_service
from vector_trading.services import window as window_service
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.store import Store

BARS = 300
SYMBOLS = 2
PASSED_LINE = "Look-ahead pre-check: PASS on 5 bars."
NOT_RUN_LINE = "Look-ahead pre-check: not run."

HEADER = "from vector_trading import DataFrame, Series, register_alpha, ta\n\n"

CAUSAL = HEADER + (
    "@register_alpha(name='sma_ratio')\n"
    "def sma_ratio(df: DataFrame) -> Series:\n"
    "    return df['close'] / ta.ts_sma(df['close'], 20) - 1\n"
)

# The weight is the number of rows the operator sees, so it changes when later bars exist.
LEAKY = HEADER + (
    "def row_count(x: Series) -> Series:\n"
    "    return x * 0.0 + float(len(x))\n\n"
    "if 'ts_row_count' not in ta.CUSTOM:\n"
    "    ta.register_ta('ts_row_count')(row_count)\n\n"
    "@register_alpha(name='leaky')\n"
    "def leaky(df: DataFrame) -> Series:\n"
    "    return ta.ts_row_count(df['close'])\n"
)


@pytest.fixture(autouse=True)
def _clean_registries() -> Any:
    yield
    ta.clear_custom()
    registry.clear()


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    (tmp_path / "alphas").mkdir()
    (tmp_path / "alphas" / "sma_ratio.py").write_text(CAUSAL)
    (tmp_path / "alphas" / "leaky.py").write_text(LEAKY)
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    data_service.generate_sample(settings, symbols=SYMBOLS, bars_per_symbol=BARS)
    return settings


@pytest.fixture
def store(settings: Settings) -> Store:
    return Store(settings.db_path)


@pytest.fixture
def simulated(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """Every result of the Rust simulation during the test."""
    results: list[Any] = []
    simulate = _core.simulate

    def spy(*args: Any, **kwargs: Any) -> Any:
        result = simulate(*args, **kwargs)
        results.append(result)
        return result

    monkeypatch.setattr(backtest_service._core, "simulate", spy)
    return results


@pytest.fixture
def checks(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """The request of every call of the check service during the test."""
    requests: list[dict[str, Any]] = []
    run_check = check_service.run_check

    def spy(settings: Settings, request: dict[str, Any]) -> check_service.CheckReport:
        requests.append(request)
        return run_check(settings, request)

    monkeypatch.setattr(check_service, "run_check", spy)
    return requests


def request(source: str, **config: Any) -> dict[str, Any]:
    return {"alpha": None, "source": source, "dataset": "sample_panel", "config": config}


def runs(store: Store) -> list[dict[str, Any]]:
    _, rows = store.list_runs()
    return rows


def check_states(result: Any) -> list[Any]:
    """The pre-check state as every view of a result shows it."""
    as_dict = result.to_dict()
    return [
        result.diagnostics["checked"],
        result.diagnostics["check_bars"],
        as_dict["diagnostics"]["checked"],
        as_dict["diagnostics"]["check_bars"],
        PASSED_LINE in result.assumptions(),
        PASSED_LINE in result.summary().splitlines(),
    ]


# ---- the binding -----------------------------------------------------------------------------


def simulate(settings: Settings, **kwargs: Any) -> Any:
    df, _ = window_service.load_window(settings, "sample_panel", {})
    profile = profile_service.get_profile(settings, "binance_spot")
    return _core.simulate(df, df["close"] * 0.0 + 0.5, profile, **kwargs)


def test_simulate_records_a_pre_check_the_caller_ran(settings: Settings) -> None:
    result = simulate(settings, check_bars=5)

    assert check_states(result) == [True, 5, True, 5, True, True]
    assert NOT_RUN_LINE not in result.assumptions()


def test_simulate_without_check_bars_says_not_run(settings: Settings) -> None:
    result = simulate(settings)

    assert check_states(result) == [False, 0, False, 0, False, False]
    assert NOT_RUN_LINE in result.assumptions()
    assert NOT_RUN_LINE in result.summary().splitlines()


def test_simulate_refuses_zero_check_bars(settings: Settings) -> None:
    with pytest.raises(ConfigError, match="check_bars"):
        simulate(settings, check_bars=0)


# ---- the service -----------------------------------------------------------------------------


def test_a_passing_run_is_checked_on_five_bars(
    settings: Settings, store: Store, checks: list[dict[str, Any]], simulated: list[Any]
) -> None:
    out = backtest_service.run_backtest(settings, store, request(CAUSAL))

    (check,) = checks
    assert check["check"] == {"samples": 5, "lookback": False}
    (result,) = simulated
    assert check_states(result) == [True, 5, True, 5, True, True]
    assert out["assumptions"] == result.assumptions()
    assert out["diagnostics"]["checked"] is True
    assert out["diagnostics"]["check_bars"] == 5
    assert PASSED_LINE in out["assumptions"]
    assert NOT_RUN_LINE not in out["assumptions"]
    stored = store.get_run(out["run_id"]) or {}
    assert stored["state"] == "succeeded"
    assert stored["diagnostics"]["checked"] is True
    assert stored["diagnostics"]["check_bars"] == 5


def test_check_samples_sets_the_sampled_bars(
    settings: Settings, store: Store, checks: list[dict[str, Any]]
) -> None:
    out = backtest_service.run_backtest(settings, store, request(CAUSAL, check_samples=8))

    (check,) = checks
    assert check["check"]["samples"] == 8
    assert out["diagnostics"]["check_bars"] == 8
    assert "Look-ahead pre-check: PASS on 8 bars." in out["assumptions"]


def test_check_false_skips_the_pre_check(
    settings: Settings, store: Store, checks: list[dict[str, Any]]
) -> None:
    out = backtest_service.run_backtest(settings, store, request(LEAKY, check=False))

    assert checks == []
    assert out["diagnostics"]["checked"] is False
    assert out["diagnostics"]["check_bars"] == 0
    assert NOT_RUN_LINE in out["assumptions"]
    stored = store.get_run(out["run_id"]) or {}
    assert stored["state"] == "succeeded"
    assert stored["diagnostics"]["checked"] is False


def test_a_leaky_alpha_is_refused_before_simulating(
    settings: Settings, store: Store, simulated: list[Any]
) -> None:
    with pytest.raises(LookaheadBiasError) as raised:
        backtest_service.run_backtest(settings, store, request(LEAKY))

    assert simulated == []
    message = str(raised.value)
    assert "Look-ahead pre-check: FAIL" in message
    assert "future data" in message
    (run,) = runs(store)
    assert run["state"] == "failed"
    assert run["error"].startswith("LookaheadBiasError:")
    assert not run.get("metrics")


def test_a_refused_unsaved_run_stores_nothing(
    settings: Settings, store: Store, simulated: list[Any]
) -> None:
    unsaved = {**request(LEAKY), "save": False}
    with pytest.raises(LookaheadBiasError):
        backtest_service.run_backtest(settings, store, unsaved)

    assert simulated == []
    assert runs(store) == []


# ---- the command -----------------------------------------------------------------------------


@pytest.fixture
def backtest(settings: Settings) -> Callable[..., Any]:
    runner = CliRunner()

    def run(*args: str) -> Any:
        return runner.invoke(
            app, ["backtest", "-d", "sample_panel", *args, "--home", str(settings.home)]
        )

    return run


def test_the_command_exits_3_on_a_leaky_alpha_and_simulates_nothing(
    backtest: Callable[..., Any], store: Store, simulated: list[Any]
) -> None:
    out = backtest("-a", "leaky", "--json")

    assert out.exit_code == 3, out.stdout + out.stderr
    assert '"LOOKAHEAD"' in out.stdout
    assert simulated == []
    assert [run["state"] for run in runs(store)] == ["failed"]


def test_no_check_runs_a_leaky_alpha_and_stores_checked_false(
    backtest: Callable[..., Any], store: Store, checks: list[dict[str, Any]]
) -> None:
    out = backtest("-a", "leaky", "--no-check", "--json")

    assert out.exit_code == 0, out.stdout + out.stderr
    assert checks == []
    (run,) = runs(store)
    assert run["state"] == "succeeded"
    stored = store.get_run(run["id"]) or {}
    assert stored["diagnostics"]["checked"] is False


def test_a_passing_command_stores_checked_true_and_says_pass(
    backtest: Callable[..., Any], store: Store
) -> None:
    out = backtest("-a", "sma_ratio")

    assert out.exit_code == 0, out.stdout + out.stderr
    assert PASSED_LINE in out.stdout.splitlines()
    (run,) = runs(store)
    stored = store.get_run(run["id"]) or {}
    assert stored["diagnostics"]["checked"] is True
    assert stored["diagnostics"]["check_bars"] == 5


def test_the_help_lists_no_check(backtest: Callable[..., Any]) -> None:
    out = CliRunner().invoke(app, ["backtest", "--help"])

    assert out.exit_code == 0
    assert "--no-check" in out.stdout
