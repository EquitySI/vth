"""``strategies returns``: the Returns view of alphas that trade one target symbol.

Every test seeds a store in a temporary home with backtest runs whose request names the symbols
they trade (``range.symbols``) and whose equity is stored; nothing is computed by the engine but
the day bucketing of the returns, and nothing is downloaded.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from vector_trading.services.settings import load_settings
from vector_trading.services.store import Store
from vector_trading.services.strategies import returns_view

START = datetime(2025, 1, 1, tzinfo=UTC)
CASH = 1000.0


def _equity(seed: float, days: int) -> list[float]:
    level, out = CASH, []
    for k in range(days):
        level *= 1 + 0.01 * math.sin(seed * (k + 1)) + 0.0002
        out.append(level)
    return out


def _run(
    store: Store,
    run_id: str,
    alpha: str,
    symbols: list[str] | None,
    *,
    dataset: str = "d1",
    timezone: str = "UTC",
    first: int = 0,
    days: int = 150,
    seed: float = 1.0,
    state: str = "succeeded",
) -> None:
    """A daily backtest of ``alpha`` on ``symbols`` from day ``first`` for ``days`` days."""
    times = [
        (START + timedelta(days=first + k + 1)).strftime("%Y-%m-%dT%H:%M:%SZ") for k in range(days)
    ]
    inputs = {
        "profile": {"timezone": timezone, "currency": "USDT"},
        "config": {"initial_cash": CASH},
    }
    request = {
        "alpha": alpha,
        "dataset": dataset,
        "range": {"symbols": symbols},
        "source": "x" * 50,
    }
    store.create_run(
        run_id, "backtest", request, alpha=alpha, dataset=dataset, profile="p1",
        config_json=json.dumps(inputs),
    )  # fmt: skip
    store.finish_run(
        run_id,
        state,
        1,
        metrics={"sharpe_ratio": 1.0},
        series={"equity": {"datetime": times, "equity": _equity(seed, days)}},
    )


@pytest.fixture
def store(home: Path) -> Any:
    found = Store(load_settings({"VT_HOME": str(home)}).db_path)
    yield found
    found.close()


def _ok(out: Any) -> dict[str, Any]:
    assert out.code == 0, out.stdout + out.stderr
    data: dict[str, Any] = out.json()["data"]
    return data


def _refused(out: Any, reason: str) -> dict[str, Any]:
    assert out.code == 1, out.stdout + out.stderr
    error: dict[str, Any] = out.json()["error"]
    assert error["code"] == "STRATEGY_INVALID"
    assert error["details"]["reason"] == reason
    assert error["details"]["problems"]
    assert all(p["code"] == reason for p in error["details"]["problems"])
    return error


def returns(pbt: Callable[..., Any], *candidates: str, target: str = "BTCUSDT", extra: tuple[str, ...] = ()) -> Any:  # fmt: skip
    argv = ["strategies", "returns", "--target", target]
    for name in candidates:
        argv += ["--candidates", name]
    return pbt(*argv, *extra, "--json")


def test_the_returns_view_is_research_only_with_no_profile(
    store: Store, pbt: Callable[..., Any]
) -> None:
    _run(store, "aaaa000000000001", "mom", ["BTCUSDT"], seed=1.0)
    _run(store, "aaaa000000000002", "rev", ["BTCUSDT"], seed=2.3)

    data = _ok(returns(pbt, "mom", "rev"))

    assert data["kind"] == "returns" and data["research_only"] is True
    assert data["profile"] is None and data["assignable"] is False
    assert data["id"].startswith("rv_") and len(data["id"]) == 19
    assert (data["target"], data["dataset"], data["timezone"]) == ("BTCUSDT", "d1", "UTC")
    # a bar that ends at midnight UTC closes the day before it
    assert data["period"] == {"start": "2025-01-01", "end": "2025-05-30", "days": 150}
    assert [m["candidate"] for m in data["candidates"]] == ["mom", "rev"]
    assert [m["run"] for m in data["candidates"]] == ["aaaa000000000001", "aaaa000000000002"]
    assert len(data["dates"]) == len(data["returns"]["mom"]) == 150
    first = _equity(1.0, 1)[0] / CASH - 1
    assert data["returns"]["mom"][0] == pytest.approx(first)
    matrix = data["correlation"]["matrix"]
    assert matrix[0][0] == pytest.approx(1.0) and matrix[0][1] == pytest.approx(matrix[1][0])
    assert any("Research only" in note for note in data["notes"])
    # the same candidates give the same id; the text says it is research only
    assert _ok(returns(pbt, "mom", "rev"))["id"] == data["id"]
    text = pbt("strategies", "returns", "--target", "BTCUSDT", "--candidates", "mom,rev")
    assert text.code == 0 and "research only" in text.stdout and data["id"] in text.stdout


def test_an_alpha_is_read_as_its_newest_backtest_of_the_target_alone(
    store: Store, pbt: Callable[..., Any]
) -> None:
    _run(store, "bbbb000000000001", "mom", ["BTCUSDT"], seed=1.0)
    _run(store, "bbbb000000000002", "mom", ["BTCUSDT"], seed=1.7)
    _run(store, "bbbb000000000003", "mom", ["BTCUSDT", "ETHUSDT"], seed=2.0)  # newest: two
    _run(store, "bbbb000000000004", "mom", ["BTCUSDT"], seed=3.0, state="failed")
    _run(store, "bbbb000000000005", "rev", ["BTCUSDT"], seed=2.3)

    data = _ok(returns(pbt, "mom", "rev"))

    assert data["candidates"][0]["run"] == "bbbb000000000002"


def test_a_run_id_is_a_candidate_too(store: Store, pbt: Callable[..., Any]) -> None:
    _run(store, "cccc000000000001", "mom", ["BTCUSDT"], seed=1.0)
    _run(store, "cccc000000000002", "mom", ["BTCUSDT"], seed=1.7)

    data = _ok(returns(pbt, "cccc000000000001", "cccc000000000002"))

    assert [m["alpha"] for m in data["candidates"]] == ["mom", "mom"]
    assert [m["run"] for m in data["candidates"]] == ["cccc000000000001", "cccc000000000002"]


def test_mixed_targets_are_refused(store: Store, pbt: Callable[..., Any]) -> None:
    _run(store, "dddd000000000001", "mom", ["BTCUSDT"])
    _run(store, "dddd000000000002", "eth", ["ETHUSDT"])
    _run(store, "dddd000000000003", "both", ["BTCUSDT", "ETHUSDT"])
    _run(store, "dddd000000000004", "every", None)

    error = _refused(returns(pbt, "mom", "eth", "both", "every"), "mixed_targets")

    fields = [p["field"] for p in error["details"]["problems"]]
    assert fields == ["candidates[1]", "candidates[2]", "candidates[3]"]
    assert "share one target" in error["message"] and "ETHUSDT" in error["message"]
    assert "every symbol of its dataset" in error["message"]
    _refused(returns(pbt, "dddd000000000003"), "mixed_targets")  # a run id that trades two


def test_fewer_shared_days_than_min_days_are_refused(store: Store, pbt: Callable[..., Any]) -> None:
    _run(store, "eeee000000000001", "mom", ["BTCUSDT"], first=0, days=150)
    _run(store, "eeee000000000002", "rev", ["BTCUSDT"], first=50, days=150)  # 100 shared

    error = _refused(returns(pbt, "mom", "rev"), "too_few_days")

    assert "share 100 days, fewer than min_days 120" in error["message"]
    assert returns_view.MIN_DAYS == 120
    data = _ok(returns(pbt, "mom", "rev", extra=("--min-days", "100")))
    assert data["period"]["days"] == 100 and data["min_days"] == 100


def test_different_datasets_are_refused(store: Store, pbt: Callable[..., Any]) -> None:
    _run(store, "ffff000000000001", "mom", ["BTCUSDT"], dataset="binance_1d")
    _run(store, "ffff000000000002", "rev", ["BTCUSDT"], dataset="okx_1d")

    error = _refused(returns(pbt, "mom", "rev"), "mixed_datasets")

    assert error["details"]["problems"][0]["field"] == "candidates[1]"
    assert "okx_1d" in error["message"] and "one dataset" in error["message"]


def test_different_time_zones_are_refused(store: Store, pbt: Callable[..., Any]) -> None:
    _run(store, "abab000000000001", "mom", ["BTCUSDT"])
    _run(store, "abab000000000002", "rev", ["BTCUSDT"], timezone="Asia/Ho_Chi_Minh")

    error = _refused(returns(pbt, "mom", "rev"), "mixed_timezones")

    assert "Asia/Ho_Chi_Minh" in error["message"]


def test_a_candidate_without_a_backtest_is_refused(store: Store, pbt: Callable[..., Any]) -> None:
    _run(store, "acac000000000001", "mom", ["BTCUSDT"])
    _run(store, "acac000000000002", "rev", ["BTCUSDT"], state="failed")

    _refused(returns(pbt, "mom", "rev"), "no_backtest")
    _refused(returns(pbt, "mom", "nope"), "no_backtest")


@pytest.mark.parametrize(
    ("candidates", "extra"),
    [
        ((), ()),
        (tuple(f"a{k}" for k in range(41)), ()),
        (("mom", "mom"), ()),
        (("mom",), ("--min-days", "19")),
        (("mom",), ("--min-days", "2521")),
    ],
)
def test_a_bad_request_is_refused_before_any_read(
    store: Store, pbt: Callable[..., Any], candidates: tuple[str, ...], extra: tuple[str, ...]
) -> None:
    _run(store, "adad000000000001", "mom", ["BTCUSDT"])
    if not candidates:
        out = pbt("strategies", "returns", "--target", "BTCUSDT", "--candidates", " , ", "--json")
    else:
        out = returns(pbt, *candidates, extra=extra)
    _refused(out, "candidates")


def test_a_blank_target_is_refused(store: Store, pbt: Callable[..., Any]) -> None:
    _run(store, "aeae000000000001", "mom", ["BTCUSDT"])
    _refused(returns(pbt, "mom", target="  "), "candidates")


def test_a_returns_view_cannot_be_assigned_run_or_paper_traded(
    store: Store, pbt: Callable[..., Any], home: Path
) -> None:
    _run(store, "afaf000000000001", "mom", ["BTCUSDT"], seed=1.0)
    _run(store, "afaf000000000002", "rev", ["BTCUSDT"], seed=2.3)
    view = _ok(returns(pbt, "mom", "rev"))["id"]
    credentials = json.dumps({"api_key": "key-returns-0123", "api_secret": "returns-s3cr3t"})
    added = pbt(
        "connectors", "add", "fake", "--account", "main", "--env", "sandbox",
        "--fields-file", "-", "--json", input=credentials,
    )  # fmt: skip
    assert added.code == 0, added.stdout

    for argv in (
        ("strategies", "assign", "fake:main", view),
        ("strategies", "assign", "fake:main", view, "--confirm", "ap_0123456789abcdef"),
        ("strategies", "show", view),
    ):
        out = pbt(*argv, "--json")
        if argv[1] == "show":
            assert out.code == 1 and out.json()["error"]["code"] in (
                "STRATEGY_INVALID",
                "STRATEGY_NOT_FOUND",
            )
            continue
        error = _refused(out, "research_only")
        assert (
            "research only" in error["message"] and "cannot run on an account" in error["message"]
        )
    from vector_trading.services.strategies import db

    with db.connect(load_settings({"VT_HOME": str(home)})) as conn:
        assert conn.execute("SELECT COUNT(*) FROM account_assignments").fetchone()[0] == 0


def test_the_symbol_lookup_reads_only_succeeded_backtests_of_the_alpha(store: Store) -> None:
    _run(store, "baba000000000001", "mom", ["BTCUSDT"])
    _run(store, "baba000000000002", "mom", None)
    _run(store, "baba000000000003", "mom", ["ETHUSDT"], state="failed")
    _run(store, "baba000000000004", "rev", ["BTCUSDT"])

    found = store.succeeded_backtests("mom")

    assert [(r["id"], r["symbols"]) for r in found] == [
        ("baba000000000002", None),
        ("baba000000000001", ["BTCUSDT"]),
    ]
    assert set(found[0]) == {"id", "dataset", "profile", "created", "symbols"}


# ------------------------------------------------------------------ a combination of the candidates


#: Five candidates whose daily returns do not move together.
FIVE = {"aa": 1.0, "bb": 2.3, "cc": 0.7, "dd": 1.7, "ee": 2.9}


def _five(store: Store, days: int = 400, **over: Any) -> list[str]:
    for k, (name, seed) in enumerate(FIVE.items()):
        _run(store, f"caca00000000000{k}", name, ["BTCUSDT"], days=days, seed=seed, **over)
    return list(FIVE)


def _daily(seed: float, days: int) -> list[float]:
    """The daily returns of ``_equity``."""
    levels = [CASH, *_equity(seed, days)]
    return [b / a - 1 for a, b in zip(levels, levels[1:], strict=False)]


def test_equal_weights_of_five_uncorrelated_candidates(
    store: Store, pbt: Callable[..., Any]
) -> None:
    names = _five(store)

    combined = _ok(returns(pbt, *names, extra=("--method", "equal")))["combined"]

    assert [f["fold"] for f in combined["folds"]] == [0, 1]
    for fold in combined["folds"]:
        assert fold["train"]["days"] == 252 and fold["test"]["days"] == 63
        assert [m["candidate"] for m in fold["members"]] == names
        assert all(m["weight"] == pytest.approx(0.2) for m in fold["members"])
    # the 126 test days are the last of the 400, and a day's return is the mean of the five
    daily = [_daily(seed, 400)[-126:] for seed in FIVE.values()]
    level, expected = 10_000.0, []
    for row in zip(*daily, strict=True):
        level *= 1 + sum(row) / 5
        expected.append(level)
    assert combined["series"]["equity"] == pytest.approx(expected)
