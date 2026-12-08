"""``vth strategies`` and ``alphas versions`` on a temporary home with the sample panel (Spec 40
section 11): the flow from a fit to versions, and the three errors."""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable, Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from vector_trading import ta
from vector_trading.cli import runner
from vector_trading.host import registry
from vector_trading.services.strategies.errors import (
    StrategyGate,
    StrategyInvalid,
    StrategyNotFound,
)

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ("demo_momentum", "demo_reversion", "sample_momentum")
REQUEST = {
    "dataset": "daily",
    "profile": "binance_spot",
    "end": "2024-10-31",
    "candidates": [{"alpha": name} for name in SAMPLES],
    "correlation": {"window_days": 90, "min_days": 30},
    "weights": {"method": "inverse_vol", "cap": 0.9},
    "walk_forward": {"window_days": 90, "step_days": 30},
    "holdout_months": 2,
}


@pytest.fixture(autouse=True)
def clean_registry() -> Iterator[None]:
    ta.clear_custom()  # a fit pins every custom operator of the process
    registry.clear()
    yield
    registry.clear()


def prepare(home: Path, pbt: Callable[..., Any]) -> None:
    """The sample alphas and the daily sample panel in ``home``."""
    for name in SAMPLES:
        shutil.copy(ROOT / "alphas" / f"{name}.py", home / "alphas" / f"{name}.py")
    made = pbt("data", "sample", "daily", "--bars", "320", "--symbols", "6", "--interval", "1d")
    assert made.code == 0, made.stderr


def ok(pbt: Callable[..., Any], *args: str, **kwargs: Any) -> dict[str, Any]:
    done = pbt(*args, "--json", **kwargs)
    assert done.code == 0, done.stdout + done.stderr
    data: dict[str, Any] = done.json()["data"]
    return data


def refused(pbt: Callable[..., Any], *args: str) -> dict[str, Any]:
    done = pbt(*args, "--json")
    assert done.code == 1, done.stdout
    error: dict[str, Any] = json.loads(done.stdout)["error"]
    return error


def _facts(document: dict[str, Any]) -> dict[str, Any]:
    kept = {k: v for k, v in document.items() if k not in ("run", "variants")}
    kept["warnings"] = [w for w in kept["warnings"] if w["code"] != "variants"]
    return kept


def test_the_flow_from_a_fit_to_versions(home: Path, pbt: Callable[..., Any]) -> None:
    prepare(home, pbt)
    request = json.dumps(REQUEST)

    step = ok(pbt, "strategies", "fit", "--request-json", request, "--until", "correlation")
    assert step["until"] == "correlation" and step["next"] is None
    assert sorted(step["correlation"]["alphas"]) == sorted(SAMPLES)

    yaml_text = "strategy_fit: " + request
    fit = ok(pbt, "strategies", "fit", "--file", "-", input=yaml_text)
    again = ok(pbt, "strategies", "fit", "--request-json", request)
    assert _facts(again) == _facts(fit)
    assert fit["metrics"]["out_of_sample"]["total_return"] is not None
    shown = ok(pbt, "runs", "show", fit["run"])
    assert shown["run"]["kind"] == "strategy_fit"
    assert shown["run"]["metrics"]["candidates"] == fit["candidates"]
    for what in ("equity", "equal_weight", "weights", "contributions", "members", "trades"):
        assert ok(pbt, "runs", "series", fit["run"], "--what", what)
    weights = ok(pbt, "runs", "series", fit["run"], "--what", "weights")
    assert list(weights) == ["fold", "first_day", "member", "target", "weight"]

    first = ok(pbt, "strategies", "holdout", fit["run"])
    second = ok(pbt, "strategies", "holdout", fit["run"])
    assert (first["look"]["number"], second["look"]["number"]) == (1, 2)
    assert "holdout_seen" in {w["code"] for w in second["warnings"]}

    version = ok(pbt, "strategies", "save", fit["run"], "--name", "core", "--note", "first")
    assert (version["strategy"], version["version"]) == ("core", 1)
    assert version["created_by"].startswith(("terminal:", "web:"))
    ok(pbt, "strategies", "save", again["run"], "--name", "core")
    listed = ok(pbt, "strategies", "list")["items"]
    assert [(i["name"], i["versions"]) for i in listed] == [("core", 2)]
    detail = ok(pbt, "strategies", "show", "core", "--version", "1")
    assert detail["version"]["note"] == "first" and len(detail["versions"]) == 2
    difference = ok(pbt, "strategies", "diff", "core@1", "core@2")
    assert difference["changes"] == []
    assert all(m["a"] == m["b"] for m in difference["members"])
    assert ok(pbt, "strategies", "history", "binance:main") == {
        "account": "binance:main",
        "items": [],
    }

    reproduced = ok(pbt, "strategies", "reproduce", "core@1")
    assert reproduced["reproduced"] == {"ok": True, "differences": []}

    refit = ok(pbt, "strategies", "fit", "--from-version", "core@1", "--end", "2024-11-15")
    assert refit["from_version"] == "core@1" and refit["periods"]["holdout"] is None
    third = ok(pbt, "strategies", "save", refit["run"], "--name", "core")
    assert (third["version"], third["refit_of"]) == (3, 1)

    held = ok(pbt, "alphas", "versions", "demo_momentum")
    assert held["name"] == "demo_momentum" and len(held["items"]) == 1
    digest = held["items"][0]["source_hash"]
    (home / "alphas" / "demo_momentum.py").write_text("# gone\n")
    source = ok(pbt, "alphas", "source", "demo_momentum", "--hash", digest)
    assert "def demo_momentum" in source["source"] and source["path"] is None

    path = home / "data" / "daily.parquet"
    frame = pl.read_parquet(path)
    early = pl.col("datetime") < frame["datetime"].min() + timedelta(days=100)
    frame.with_columns(
        pl.when(early).then(pl.col("volume") * 2).otherwise(pl.col("volume")).alias("volume")
    ).write_parquet(path)
    changed = ok(pbt, "strategies", "reproduce", "core@1")
    assert not changed["reproduced"]["ok"]
    assert changed["reproduced"]["differences"][0].startswith("rows_fingerprint")


def test_the_text_of_a_fit_and_of_a_version(home: Path, pbt: Callable[..., Any]) -> None:
    prepare(home, pbt)

    done = pbt("strategies", "fit", "--request-json", json.dumps(REQUEST))
    assert done.code == 0, done.stderr
    run_id = done.stdout.split()[1]
    for part in ("refit_due", "out of sample", "equal weight", "Risk share", "Warnings"):
        assert part in done.stdout
    saved = pbt("strategies", "save", run_id, "--name", "core")
    assert "core@1" in saved.stdout
    for args in (["list"], ["show", "core"], ["diff", "core@1", "core@1"]):
        assert pbt("strategies", *args).code == 0
    assert "demo_momentum" in pbt("alphas", "versions", "demo_momentum", "--json").stdout


def test_the_errors(home: Path, pbt: Callable[..., Any]) -> None:
    prepare(home, pbt)
    bad = {**REQUEST, "candidates": [{"alpha": "demo_momentum"}, {"alpha": "breakout_2"}]}

    invalid = refused(pbt, "strategies", "fit", "--request-json", json.dumps(bad))
    assert invalid["code"] == "STRATEGY_INVALID"
    assert invalid["details"]["problems"] == [
        {"field": "candidates[1].alpha", "message": "'breakout_2' is not an alpha."}
    ]
    short = {**REQUEST, "walk_forward": {"window_days": 600, "step_days": 30}}
    too_short = refused(pbt, "strategies", "fit", "--request-json", json.dumps(short))
    assert "the walk-forward needs 630" in too_short["message"]
    both = refused(pbt, "strategies", "fit")
    assert both["code"] == "STRATEGY_INVALID"

    for args in (["show", "nope"], ["reproduce", "nope@1"], ["holdout", "0123456789abcdef"]):
        assert refused(pbt, "strategies", *args)["code"] == "STRATEGY_NOT_FOUND"
    missing = refused(pbt, "alphas", "versions", "nope")
    assert missing["code"] == "ALPHA_NOT_FOUND"

    codes = {
        runner.error_info(error("x"))[0]["code"]
        for error in (StrategyInvalid, StrategyNotFound, StrategyGate)
    }
    assert codes == {"STRATEGY_INVALID", "STRATEGY_NOT_FOUND", "STRATEGY_GATE"}
