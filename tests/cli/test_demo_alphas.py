"""The four demo alphas earn on the ``factor-sim`` market, through the real ``vth`` commands."""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from tests.cli.conftest import Out
from vector_trading.examples.book import PERP_PROFILE
from vector_trading.services import examples_book
from vector_trading.services.settings import load_settings

ROOT = Path(__file__).resolve().parents[2]
DEMOS = ["demo_momentum", "demo_reversion", "demo_trend", "demo_blend"]
SYMBOLS = "ALPHA,BRAVO,CHARLIE,DELTA,ECHO,FOXTROT,GOLF,HOTEL"


@pytest.fixture
def example(home: Path, pbt: Callable[..., Out]) -> Callable[..., Out]:
    for name in DEMOS:
        shutil.copy(ROOT / "alphas" / f"{name}.py", home / "alphas" / f"{name}.py")
    examples_book.copy_profiles(load_settings({"VT_HOME": str(home)}).ensure(), PERP_PROFILE)
    res = pbt(
        "data", "download", "--id", "example_sim", "-s", "synthetic", "-m", "factor-sim",
        "--symbols", SYMBOLS, "--interval", "1d", "--start", "2021-01-01", "--end", "2024-12-31",
        "--json",
    )  # fmt: skip
    assert res.code == 0, res.stderr
    return pbt


@pytest.mark.parametrize("alpha", DEMOS)
def test_each_demo_alpha_earns_on_the_simulated_market(
    example: Callable[..., Out], alpha: str
) -> None:
    res = example("backtest", "-a", alpha, "-d", "example_sim", "-p", PERP_PROFILE, "--json")
    assert res.code == 0, res.stderr
    metrics: dict[str, Any] = res.json()["data"]["metrics"]
    assert metrics["sharpe_ratio"] > 0.5
    assert metrics["total_return"] > 0.2


def test_the_optimization_shows_a_short_lookback_failing(example: Callable[..., Out]) -> None:
    res = example(
        "optimize", "-a", "demo_momentum", "-d", "example_sim", "-p", PERP_PROFILE,
        "-g", "lookback=[10,40,60]", "--json",
    )  # fmt: skip
    assert res.code == 0, res.stderr
    data = res.json()["data"]
    assert data["best_params"] == {"lookback": 60}
    assert data["summary"]["combinations"] == 3
    assert data["summary"]["best_test"] > 0.5
