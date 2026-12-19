"""``live slot``: what runs on an account, the choices and each gate as numbers (UX-08k).

The home is the one of ``test_strategy_assign`` (``blend@1``, ``other@1``, the refit
``blend@2`` and the one-member ``solo@1``); every connector is its in-memory fake: no venue, no
credential and no network. Nothing here writes: the change is ``strategies assign``.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import test_strategy_assign as base
from test_strategy_assign import (
    NOW,
    assigned,
    fake,
    paper_session,
    rows,
    seeded_sandbox,
    symbols_of,
)
from typer.testing import CliRunner

from vector_trading.cli.main import app
from vector_trading.services.strategies import db, slot

# The home of the assign tests, built once for this module too.
template = base.template
home = base.home
clean_registry = base.clean_registry


def read(settings: Any, service: Any, **kwargs: Any) -> dict[str, Any]:
    return asyncio.run(slot.read(settings, service, service.key, clock=lambda: NOW, **kwargs))


def by_name(gates: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {g["gate"]: g for g in gates}


def choice(document: dict[str, Any], name: str) -> dict[str, Any]:
    return next(c for c in document["choices"] if c["name"] == name)


def counts(gate: dict[str, Any]) -> list[tuple[str, int, int]]:
    return [(p["unit"], p["done"], p["total"]) for p in gate["parts"]]


# -- the slot ------------------------------------------------------------------------------------


def test_an_account_that_runs_nothing_has_an_empty_slot_and_three_sources(home: Any) -> None:
    document = read(home, fake(home))

    assert document["account"] == "fake:main" and document["environment"] == "SANDBOX"
    assert document["slot"] is None and document["pending"] is None
    assert document["choices"] == [] and document["source"] is None
    sources = {s["source"]: s for s in document["sources"]}
    assert sources["alpha"]["available"] and sources["strategy"]["available"]
    assert sources["portfolio"] == {
        "source": "portfolio", "available": False, "later": True, "reason": slot.PORTFOLIO_LATER,
    }  # fmt: skip
    assert document["change"] == {
        "assign": "strategies assign", "stop": "strategies unassign", "no_gates": False,
    }  # fmt: skip


def test_the_slot_of_a_strategy_names_its_version_record_and_gates(home: Any) -> None:
    assigned(home, "fake:main", "blend@1", NOW - timedelta(days=3))

    found = read(home, fake(home))["slot"]

    assert found["source"] == "strategy" and found["name"] == "blend"
    assert (found["strategy"], found["version"]) == ("blend@1", 1)
    assert found["members"] == len(found["member_names"]) >= 2
    assert found["mode"] == "paper" and found["later"] is False
    assert found["since"] == db.stamp(NOW - timedelta(days=3))
    assert found["record"] == {
        "preview_id": "ap_seed", "by": "terminal:t", "at": found["since"],
        "gates_passed": 0, "gates_total": 0, "no_gates": False,
    }  # fmt: skip
    assert [g["gate"] for g in found["gates"]] == ["reproduce", "paper"]
    assert found["can_roll_back"] is False and found["last_signal"] is None


def test_a_one_member_version_is_an_alpha_slot(home: Any) -> None:
    assigned(home, "binance:main", "blend@1", NOW - timedelta(days=5))
    assigned(home, "binance:main", "solo@1", NOW - timedelta(days=2))

    found = read(home, fake(home, environment="LIVE", connector="binance"))

    assert found["slot"]["source"] == "alpha" and found["slot"]["name"] == "fit_trend"
    assert found["slot"]["strategy"] == "solo@1" and found["slot"]["members"] == 1
    assert found["slot"]["mode"] == "live" and found["slot"]["can_roll_back"] is True
    assert [g["gate"] for g in found["slot"]["gates"]] == [
        "reproduce", "paper", "bars", "sandbox", "holdout",
    ]  # fmt: skip


def test_a_change_waiting_for_its_bar_is_pending(home: Any) -> None:
    assigned(home, "fake:main", "blend@1", NOW - timedelta(days=5))
    assigned(home, "fake:main", "other@1", NOW + timedelta(hours=12))

    document = read(home, fake(home))

    assert document["slot"]["strategy"] == "blend@1"
    assert document["pending"] == {
        "strategy": "other", "version": 1, "effective_from": db.stamp(NOW + timedelta(hours=12)),
    }  # fmt: skip


# -- the gates as numbers ------------------------------------------------------------------------


def test_gates_not_started_count_zero_of_each_threshold(home: Any) -> None:
    service = fake(home, environment="LIVE", connector="binance")

    gates = by_name(choice(read(home, service, source="strategy"), "other")["gates"])

    assert list(gates) == ["reproduce", "paper", "bars", "sandbox", "holdout"]
    assert gates["reproduce"]["ok"] is True and gates["reproduce"]["parts"] == []
    assert counts(gates["paper"]) == [("days", 0, 14)]
    assert counts(gates["bars"]) == [("bars", 0, 100)]
    assert counts(gates["sandbox"]) == [("days", 0, 7), ("fills", 0, 10)]
    assert gates["holdout"]["ok"] is False and gates["holdout"]["parts"] == []
    for name in ("paper", "bars", "sandbox", "holdout"):
        assert gates[name]["passed_on"] is None
        assert gates[name]["missing"]


def test_gates_partly_done_count_how_far_they_came(home: Any) -> None:
    paper_session(home, "other@1", 6)
    service = seeded_sandbox(home, "other@1", days=3, fills=4)

    gates = by_name(choice(read(home, service, source="strategy"), "other")["gates"])

    assert counts(gates["paper"]) == [("days", 6, 14)] and gates["paper"]["ok"] is False
    assert counts(gates["bars"]) == [("bars", 6, 100)] and gates["bars"]["ok"] is False
    assert counts(gates["sandbox"]) == [("days", 3, 7), ("fills", 4, 10)]
    assert gates["sandbox"]["missing"].startswith("Sandbox stage: 3 of 7 days, 4 of 10 fills")


def test_gates_passed_say_so_with_the_day_they_passed(home: Any) -> None:
    paper_session(home, "solo@1", 120)
    service = seeded_sandbox(home, "solo@1", days=9, fills=12)

    gates = by_name(choice(read(home, service, source="strategy"), "solo")["gates"])

    assert all(g["ok"] for g in gates.values()), gates
    assert counts(gates["paper"])[0][1] >= 14 and counts(gates["bars"]) == [("bars", 120, 100)]
    assert counts(gates["sandbox"]) == [("days", 9, 7), ("fills", 12, 10)]
    assert gates["paper"]["passed_on"] is not None and gates["bars"]["passed_on"] is not None
    assert gates["paper"]["passed_on"] <= gates["bars"]["passed_on"]
    assert all(g["missing"] is None for g in gates.values())


def test_a_sandbox_account_asks_only_for_the_reproduce_and_the_paper_days(home: Any) -> None:
    paper_session(home, "other@1", 20)

    gates = by_name(choice(read(home, fake(home), source="strategy"), "other")["gates"])

    assert list(gates) == ["reproduce", "paper"]
    assert gates["paper"]["ok"] is True and counts(gates["paper"]) == [("days", 20, 14)]


def test_a_paper_session_that_differs_from_the_backtest_fails_the_paper_gate(home: Any) -> None:
    paper_session(home, "other@1", 20, skew=0.05)

    gates = by_name(choice(read(home, fake(home), source="strategy"), "other")["gates"])

    assert counts(gates["paper"]) == [("days", 20, 14)] and gates["paper"]["ok"] is False
    assert "differ" in gates["paper"]["missing"]


# -- the choices ----------------------------------------------------------------------------------


def test_strategy_choices_are_the_newest_version_of_each_strategy(home: Any) -> None:
    document = read(home, fake(home), source="strategy")

    assert [(c["name"], c["version"]) for c in document["choices"]] == [
        ("blend", 2), ("other", 1), ("solo", 1),
    ]  # fmt: skip
    first = document["choices"][0]
    assert first["assign"] == "blend@2" and first["research_only"] is False
    assert set(first["metrics"]) == {"sharpe_ratio", "total_return", "max_drawdown", "win_rate"}
    assert [c["name"] for c in read(home, fake(home), source="strategy", query="OTH")[
        "choices"]] == ["other"]  # fmt: skip


def test_an_alpha_choice_is_its_one_member_version_or_none_saved(home: Any) -> None:
    document = read(
        home,
        fake(home),
        source="alpha",
        alphas=lambda: ["fit_trend", "fit_dip"],
        latest=lambda: {"fit_dip": {"sharpe_ratio": 0.7}},
    )

    placed = choice(document, "fit_trend")
    assert (placed["source"], placed["assign"], placed["version"]) == ("alpha", "solo@1", 1)
    assert placed["members"] == 1 and placed["description"] == "fit_trend alone"
    unsaved = choice(document, "fit_dip")
    assert unsaved["assign"] is None and unsaved["version"] is None
    assert unsaved["metrics"]["sharpe_ratio"] == 0.7
    assert [g["ok"] for g in unsaved["gates"]] == [False, False]
    assert "No strategy of fit_dip alone is saved" in unsaved["gates"][0]["missing"]


def test_each_choice_targets_the_symbols_of_the_dataset_its_version_pins(home: Any) -> None:
    held = list(symbols_of(home))
    strategies = read(home, fake(home), source="strategy")["choices"]
    assert held and all(c["targets"] == {"mode": "fixed", "symbols": held, "futures": False}
                        for c in strategies)  # fmt: skip
    alphas = read(home, fake(home), source="alpha", alphas=lambda: ["fit_trend", "fit_dip"])
    assert choice(alphas, "fit_trend")["targets"]["symbols"] == held
    assert choice(alphas, "fit_dip")["targets"]["symbols"] == [], "no version: no target"
    ctx = SimpleNamespace(settings=home)
    gone = slot._targets(ctx, {"data": {"dataset": "not_here"}}, {})  # type: ignore[arg-type]
    assert gone["symbols"] == [], "a dataset not on this machine gives none"


# -- it only reads, and no path skips the gates ---------------------------------------------------


def test_reading_the_slot_writes_nothing(home: Any) -> None:
    assigned(home, "fake:main", "blend@1", NOW - timedelta(days=3))
    before = len(rows(home))
    service = fake(home, environment="LIVE", connector="binance")

    for source in (None, "alpha", "strategy"):
        read(home, service, source=source)

    assert len(rows(home)) == before
    assert service.reads == 0  # no snapshot of the account was asked for


@pytest.fixture
def vth(home: Any) -> Callable[..., Any]:
    runner = CliRunner()

    def run(*args: str) -> Any:
        return runner.invoke(app, [*args, "--home", str(Path(home.home))])

    return run


@pytest.mark.parametrize(
    "extra",
    [["--no-gates"], ["--assign", "solo@1"], ["--confirm", "ap_0123456789abcdef"], ["--live"]],
)
def test_live_slot_takes_no_option_that_changes_the_account(
    vth: Callable[..., Any], extra: list[str]
) -> None:
    out = vth("live", "slot", "binance:main", *extra, "--json")
    assert out.exit_code == 2 and "No such option" in out.output


def test_live_slot_refuses_a_portfolio_choice(vth: Callable[..., Any]) -> None:
    out = vth("live", "slot", "binance:main", "--choices", "portfolio", "--json")
    assert out.exit_code == 1 and "a portfolio cannot be chosen yet" in out.stdout
