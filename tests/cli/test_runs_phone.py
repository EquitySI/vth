"""A strategy fit and a look at its holdout stay off a paired phone or tablet (Spec 40 sections
10.4 and 14)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from test_strategies_cmd import REQUEST, ok, prepare

from vector_trading import ta
from vector_trading.cli import runner
from vector_trading.cli.main import root_command
from vector_trading.host import registry
from vector_trading.services.settings import load_settings
from vector_trading.services.store import Store


@pytest.fixture(autouse=True)
def clean_registry() -> Iterator[None]:
    ta.clear_custom()  # a fit pins every custom operator of the process
    registry.clear()
    yield
    registry.clear()


def _gateway(home: Path, origin: str) -> Callable[..., dict[str, Any]]:
    """A call as the gateway makes it, with the origin of the caller."""
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    shared = runner.Shared(settings, Store(settings.db_path), extra={"origin": origin})

    def call(*argv: str) -> dict[str, Any]:
        return runner.run_in_process(root_command(), list(argv), shared=shared)

    return call


def _process(home: Path) -> Callable[..., dict[str, Any]]:
    """A ``vth`` process of a chat turn that a paired device started."""

    def call(*argv: str) -> dict[str, Any]:
        done = subprocess.run(
            [sys.executable, "-m", "vector_trading.cli.main", *argv, "--json", "--home", str(home)],
            capture_output=True,
            text=True,
            env={**os.environ, "VT_BOT_ORIGIN": "remote"},
        )
        out: dict[str, Any] = json.loads(done.stdout)
        return out

    return call


def test_the_phone_is_shown_no_fit_and_no_look(home: Path, pbt: Callable[..., Any]) -> None:
    prepare(home, pbt)
    backtest = ok(pbt, "backtest", "--alpha", "demo_momentum", "--dataset", "daily")["run_id"]
    fit = ok(pbt, "strategies", "fit", "--request-json", json.dumps(REQUEST))["run"]
    look = ok(pbt, "strategies", "holdout", fit)["run"]

    local = ok(pbt, "runs", "list")
    assert local["total"] == 3
    assert {r["id"] for r in local["items"]} == {backtest, fit, look}
    for run_id in (fit, look):
        assert ok(pbt, "runs", "show", run_id)["run"]["id"] == run_id
        assert ok(pbt, "runs", "series", run_id)["equity"]
    assert ok(pbt, "runs", "compare", fit, backtest)["metrics"][fit]
    near = _gateway(home, "local")
    assert near("runs", "list")["data"]["total"] == 3

    for phone in (_gateway(home, "remote"), _process(home)):
        listed = phone("runs", "list")["data"]
        assert listed["total"] == 1 and [r["id"] for r in listed["items"]] == [backtest]
        for kind in ("strategy_fit", "strategy_holdout"):
            page = phone("runs", "list", "--kind", kind)["data"]
            assert page["total"] == 0 and page["items"] == []
        second = phone("runs", "list", "--page", "2", "--page-size", "1")["data"]
        assert second["total"] == 1 and second["items"] == []
        assert phone("runs", "show", backtest)["ok"]
        for run_id in (fit, look):
            unknown = phone("runs", "show", "f" * 16)["error"]
            for argv in (
                ["show", run_id],
                ["series", run_id],
                ["steps", run_id],
                ["compare", backtest, run_id],
            ):
                answer = phone("runs", *argv)
                assert answer["ok"] is False
                assert answer["error"] == {
                    **unknown,
                    "message": unknown["message"].replace("f" * 16, run_id),
                }
            assert unknown["code"] == "STORE_ERROR"

    alerts = json.dumps(ok(pbt, "alerts", "list"))
    assert backtest in alerts
    assert fit not in alerts and look not in alerts
