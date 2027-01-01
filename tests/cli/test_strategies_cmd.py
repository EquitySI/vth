"""``vth strategies`` and ``alphas versions`` on a temporary home with the sample panel (Spec 40
section 11): the flow from a fit to versions, and the three errors."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from exec_algos import EvenSteps, installed
from typer.testing import CliRunner

from vector_trading import _core, ta
from vector_trading.cli import runner
from vector_trading.cli.main import app
from vector_trading.host import registry
from vector_trading.services import check as check_service
from vector_trading.services import live as live_service
from vector_trading.services import paper, strategy_run
from vector_trading.services.execution.profiles import store
from vector_trading.services.settings import load_settings
from vector_trading.services.strategies import db as strategy_db
from vector_trading.services.strategies import decide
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


@pytest.fixture
def one_check_per_alpha(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Check each alpha once on the same rows, and give that answer again to a later fit.

    A check starts about 60 processes, and every fit, holdout look and reproduction checks each
    of its members: the same source on the same rows, for most of the time of a flow. The first
    check of a source on a panel is the real one. The returned list names the real checks.
    """
    real = check_service.run_check
    known: dict[tuple[Any, ...], tuple[Any, dict[str, Any]]] = {}
    checked: list[str] = []

    def run_check(
        settings: Any, request: dict[str, Any], cancel: Any = None, keep: Any = None
    ) -> Any:
        loaded = check_service._LOADED.get()
        assert loaded is not None and keep is not None, "a member is checked on its loaded panel"
        panel, fingerprint = loaded
        rows = hashlib.sha256(_core._panel_to_bytes(panel)).hexdigest()
        key = (json.dumps(request, sort_keys=True), fingerprint, rows)
        if key not in known:
            weights: dict[str, Any] = {}
            known[key] = (real(settings, request, cancel, weights), weights)
            checked.append(request["alpha"])
        report, weights = known[key]
        keep.update(weights)
        return report

    monkeypatch.setattr(check_service, "run_check", run_check)
    return checked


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


def test_the_flow_from_a_fit_to_versions(
    home: Path, pbt: Callable[..., Any], one_check_per_alpha: list[str]
) -> None:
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
    assert len(one_check_per_alpha) == 3 * len(SAMPLES)  # two periods and the changed rows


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


# -- an account takes a version: assign, confirm, live run ------------------------------------------

#: The sample panel's newest bar. The marks of the sandbox fake are 31000 and 2000, so the
#: panel's prices are scaled to them: the switch is sized at the prices the fake quotes.
LAST = datetime(2024, 11, 16, tzinfo=UTC)
MARKS = {"BTCUSDT": 31000.0, "ETHUSDT": 2000.0}
CREDENTIALS = json.dumps({"api_key": "key-assign-0123456789", "api_secret": "MARKER-assign-4f1c"})
#: A spot profile whose lot is a multiple of the fake's two step sizes (0.001 and 0.01).
LOTS = """market_id: crypto_lot
description: Spot with lots of 0.01
currency: USDT
timezone: UTC
trading_sessions: ["00:00-24:00"]
weekmask: "1111111"
trading_days_per_year: 365
allow_short: false
max_leverage: 1.0
lot_size: 0.01
min_qty: 0.01
min_notional: 5.0
tick_size: 0.01
taker_fee_bps: 10.0
maker_fee_bps: 10.0
"""


class Clock:
    """The time of ``strategies assign`` and of ``live run``: set it, then run."""

    def __init__(self) -> None:
        self.assign = LAST - timedelta(hours=12)
        self.run = LAST + timedelta(hours=1)


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    held = Clock()
    monkeypatch.setattr(strategy_db, "now", lambda: held.assign)
    monkeypatch.setattr(live_service, "utc_now", lambda: held.run)
    return held


def _cli(home: Path) -> Callable[..., Any]:
    runner_ = CliRunner()

    def run(*args: str, input: str | None = None) -> Any:
        return runner_.invoke(app, [*args, "--home", str(home)], input=input)

    return run


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A home with the daily panel at the fake's prices, the lots profile, ``core@1`` (reproduced
    on today's engine) and ``core@2`` from an equal-weight fit."""
    home = tmp_path_factory.mktemp("accounts")
    (home / "alphas").mkdir()
    (home / "profiles").mkdir()
    for name in SAMPLES:
        shutil.copy(ROOT / "alphas" / f"{name}.py", home / "alphas" / f"{name}.py")
    (home / "profiles" / "crypto_lot.yaml").write_text(LOTS)
    run = _cli(home)
    made = run("data", "sample", "daily", "--bars", "320", "--symbols", "2", "--interval", "1d")
    assert made.exit_code == 0, made.stderr
    path = home / "data" / "daily.parquet"
    frame = pl.read_parquet(path)
    last = {
        r[0]: r[1]
        for r in frame.sort("datetime").group_by("symbol").agg(pl.col("close").last()).iter_rows()
    }
    factor = pl.col("symbol").replace_strict({s: MARKS[s] / c for s, c in last.items()})
    frame.with_columns(
        [(pl.col(c) * factor).alias(c) for c in ("open", "high", "low", "close")]
    ).write_parquet(path)
    base = {**REQUEST, "profile": "crypto_lot"}
    for number, weights in ((1, REQUEST["weights"]), (2, {"method": "equal", "cap": 0.9})):
        done = run(
            "strategies",
            "fit",
            "--request-json",
            json.dumps({**base, "weights": weights}),
            "--json",
        )
        assert done.exit_code == 0, done.stdout + done.stderr
        saved = run(
            "strategies", "save", json.loads(done.stdout)["data"]["run"], "--name", "core", "--json"
        )
        assert json.loads(saved.stdout)["data"]["version"] == number
    again = run("strategies", "reproduce", "core@1", "--json")
    assert json.loads(again.stdout)["data"]["reproduced"]["ok"] is True
    return home


@pytest.fixture
def account(
    built: Path, home: Path, pbt: Callable[..., Any], clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> Callable[..., Any]:
    """The built home, copied, with a sandbox ``fake:main`` account and the paper evidence of
    ``core@1``: thirty decided bars on a followed dataset, each the version's own backtest.
    The fake keeps its order book under ``$VT_HOME``, which must be the CLI's home."""
    for name in list(os.environ):
        if name.startswith("VT_CONNECTORS") or name == "VT_CANCEL_FILE":
            monkeypatch.delenv(name)
    monkeypatch.setenv("VT_HOME", str(home))
    ta.clear_custom()
    registry.clear()
    shutil.copytree(built, home, dirs_exist_ok=True)
    added = pbt("connectors", "add", "fake", "--account", "main", "--env", "sandbox",
                "--fields-file", "-", "--json", input=CREDENTIALS)  # fmt: skip
    assert added.code == 0, added.stdout + added.stderr
    assert pbt("connectors", "auth", "fake:main", "--json").code == 0
    caps = ("--max-order-value", "1000000", "--caps-currency", "USDT", "--json")
    assert pbt("connectors", "enable", "fake:main", *caps).code == 0
    settings = load_settings({"VT_HOME": str(home)})
    held = decide.targets_by_bar(settings, strategy_run.load(settings, "core@1"))
    bars = sorted(held)[-30:]
    with paper.connect(paper.default_db(settings)) as conn:
        conn.execute(
            "INSERT INTO sessions (id, started_at, alpha, feed, strategy, version) "
            "VALUES ('p_acct0001', ?, 'core@1', 'dataset:daily:follow', 'core', 1)",
            (bars[0].strftime("%Y-%m-%dT%H:%M:%SZ"),),
        )
        for moment in bars:
            stamp = moment.strftime("%Y-%m-%dT%H:%M:%SZ")
            for symbol, weight in held[moment].items():
                conn.execute(
                    "INSERT INTO decisions VALUES (?,?,?,?,?)", (stamp, symbol, weight, 0.0, "NONE")
                )
                conn.execute(
                    "INSERT INTO member_targets VALUES (?,?,?,?)", (stamp, "m", symbol, weight)
                )
    registry.clear()
    return pbt


def gates_of(document: dict[str, Any]) -> dict[str, bool]:
    return {g["gate"]: g["ok"] for g in document["gates"]}


def confirmed(pbt: Callable[..., Any], *change: str) -> dict[str, Any]:
    """Preview a change, confirm it with the preview's id and return the confirmed document."""
    shown = ok(pbt, "strategies", *change)
    assert shown["ok"] is True and shown["confirmed"] is None, shown["gates"]
    done = ok(pbt, "strategies", *change, "--confirm", shown["preview_id"])
    assert done["confirmed"] is not None and done["preview_id"] == shown["preview_id"]
    return done


def live_dry(pbt: Callable[..., Any], *extra: str) -> Any:
    return pbt(
        "live", "run", "--connector", "fake:main", "--max-order-value", "1000000", "--json", *extra
    )


def fake_orders(home: Path) -> list[Any]:
    path = home / "connectors" / "fake-main.fake.json"
    return list(json.loads(path.read_text(encoding="utf-8"))["orders"]) if path.exists() else []


def test_assign_confirm_then_a_dry_run_decides_with_the_version(
    account: Callable[..., Any], home: Path, clock: Clock
) -> None:
    pbt = account

    shown = ok(pbt, "strategies", "assign", "fake:main", "core@1")

    assert list(gates_of(shown)) == ["reproducible", "results_shown", "paper_stage", "trade_diff",
                                     "limits", "no_open_orders"]  # fmt: skip
    assert all(gates_of(shown).values()) and shown["ok"] is True
    assert shown["effective_from"] == "2024-11-16T00:00:00Z"
    assert {t["symbol"] for t in shown["trades"]} == {"BTCUSDT", "ETHUSDT"}
    assert ok(pbt, "strategies", "history", "fake:main")["items"] == []  # a preview changes nothing
    waiting = ok(pbt, "connectors", "accounts")["accounts"][0]
    assert waiting["strategy"] == {"active": None, "pending": None}

    done = ok(pbt, "strategies", "assign", "fake:main", "core@1", "--confirm", shown["preview_id"])

    assert done["confirmed"]["by"].startswith("terminal:") and done["ok"] is True
    pending = ok(pbt, "connectors", "accounts")["accounts"][0]["strategy"]
    assert pending == {"active": None, "pending": "core@1"}
    clock.assign = LAST + timedelta(hours=1)
    active = ok(pbt, "connectors", "accounts")["accounts"][0]["strategy"]
    assert active == {"active": "core@1", "pending": None}
    text = pbt("connectors", "accounts").stdout
    assert "core@1" in text

    data = ok_run(live_dry(pbt))

    assert data["dry_run"] is True and data["alpha"] == "core@1"
    assert data["strategy"] == {"name": "core", "version": 1, "pending": None}
    assert data["switch_deferred"] is False
    assert {m["alpha"] for m in data["members"]} == set(
        strategy_run.load(load_settings({"VT_HOME": str(home)}), "core@1").weights
    )
    assert data["orders"] and all(o["would_submit"] for o in data["orders"])
    assert fake_orders(home) == []  # nothing was sent
    (row,) = ok(pbt, "strategies", "history", "fake:main")["items"]
    assert (row["action"], row["strategy"], row["version"]) == ("assign", "core", 1)
    assert row["by"] == done["confirmed"]["by"] and row["gates"]
    with strategy_db.connect(load_settings({"VT_HOME": str(home)})) as conn:
        (decision,) = strategy_db.decisions_of(conn, "fake:main", ("core", 1), dry_run=True)
    assert decision["bar"] == data["bar"] and decision["orders"] == len(data["orders"])


def ok_run(done: Any) -> dict[str, Any]:
    assert done.code == 0, done.stdout + done.stderr
    data: dict[str, Any] = json.loads(done.stdout)["data"]
    return data


def test_alpha_is_refused_on_an_account_with_a_version_until_it_is_unassigned(
    account: Callable[..., Any], clock: Clock
) -> None:
    pbt = account
    confirmed(pbt, "assign", "fake:main", "core@1")

    refused_run = live_dry(pbt, "--alpha", "sample_momentum", "--dataset", "daily")

    error = json.loads(refused_run.stdout)["error"]
    assert refused_run.code == 1 and error["code"] == "CONFIG_ERROR"
    assert error["message"] == "fake:main runs core@1. Unassign it first, or assign a version."
    pins = live_dry(pbt, "--dataset", "daily")
    assert (
        "pins its alphas, data, profile, backtest and risk settings"
        in json.loads(pins.stdout)["error"]["message"]
    )

    gone = ok(pbt, "strategies", "unassign", "fake:main")
    assert gone["to"] is None and gone["trades"] == [] and list(gates_of(gone)) == ["trade_diff"]
    done = ok(pbt, "strategies", "unassign", "fake:main", "--confirm", gone["preview_id"])
    assert done["confirmed"] is not None
    clock.assign = LAST + timedelta(hours=1)
    assert ok(pbt, "connectors", "accounts")["accounts"][0]["strategy"]["active"] is None

    again = ok_run(live_dry(pbt, "--alpha", "sample_momentum", "--dataset", "daily"))

    assert again["strategy"] is None and again["members"] == []
    assert [r["action"] for r in ok(pbt, "strategies", "history", "fake:main")["items"]] == [
        "unassign", "assign",
    ]  # fmt: skip


def test_a_confirm_is_refused_when_the_account_changed_since_the_preview(
    account: Callable[..., Any], home: Path
) -> None:
    pbt = account
    shown = ok(pbt, "strategies", "assign", "fake:main", "core@1")
    order = '{"client_order_id": "open-1", "symbol": "BTCUSDT", "side": "BUY", "type": "LIMIT", "qty": "0.01", "limit_price": "1000"}'
    placed = pbt(
        "connectors", "submit", "fake:main", "--order", "-", "--live", "--json", input=order
    )
    assert placed.code == 0, placed.stdout + placed.stderr

    done = pbt(
        "strategies", "assign", "fake:main", "core@1", "--confirm", shown["preview_id"], "--json"
    )

    error = json.loads(done.stdout)["error"]
    assert done.code == 1 and error["code"] == "STRATEGY_GATE"
    assert "no_open_orders" in [p["field"] for p in error["details"]["problems"]]
    assert ok(pbt, "strategies", "history", "fake:main")["items"] == []
    stale = pbt(
        "strategies", "assign", "fake:main", "core@1", "--confirm", "ap_0000000000000000", "--json"
    )
    assert json.loads(stale.stdout)["error"]["code"] == "STRATEGY_GATE"


def test_an_open_order_defers_the_switch_and_the_old_version_decides_once_more(
    account: Callable[..., Any], home: Path, clock: Clock
) -> None:
    pbt = account
    settings = load_settings({"VT_HOME": str(home)})
    with strategy_db.connect(
        settings
    ) as conn:  # core@2 has run on the account since an earlier bar
        strategy_db.add_assignment(conn, "fake:main", "assign", ("core", 2), "2024-11-10T00:00:00Z",
                                   "ap_seeded", [], "terminal:t", "2024-11-09T12:00:00Z")  # fmt: skip
    clock.assign = LAST - timedelta(days=1) + timedelta(hours=12)
    confirmed(pbt, "assign", "fake:main", "core@1")
    clock.assign = LAST + timedelta(hours=1)
    order = '{"client_order_id": "open-1", "symbol": "BTCUSDT", "side": "BUY", "type": "LIMIT", "qty": "0.01", "limit_price": "1000"}'
    assert (
        pbt(
            "connectors", "submit", "fake:main", "--order", "-", "--live", "--json", input=order
        ).code
        == 0
    )

    held = ok_run(live_dry(pbt))

    assert held["switch_deferred"] is True
    assert held["strategy"] == {"name": "core", "version": 2, "pending": "core@1"}
    assert held["alpha"] == "core@2"
    cancelled = pbt("connectors", "orders", "fake:main", "--open", "--json").json()["data"][
        "open_orders"
    ]
    assert pbt("connectors", "cancel", "fake:main", "--client-order-id",
               cancelled[0]["client_order_id"], "--json").code == 0  # fmt: skip

    switched = ok_run(live_dry(pbt))

    assert switched["switch_deferred"] is False
    assert switched["strategy"]["name"] == "core" and switched["strategy"]["version"] == 1
    assert switched["alpha"] == "core@1"


def test_a_first_version_waits_with_nothing_to_decide_while_an_order_is_open(
    account: Callable[..., Any], clock: Clock
) -> None:
    pbt = account
    confirmed(pbt, "assign", "fake:main", "core@1")
    clock.assign = LAST + timedelta(hours=1)
    order = '{"client_order_id": "open-1", "symbol": "BTCUSDT", "side": "BUY", "type": "LIMIT", "qty": "0.01", "limit_price": "1000"}'
    assert (
        pbt(
            "connectors", "submit", "fake:main", "--order", "-", "--live", "--json", input=order
        ).code
        == 0
    )

    held = ok_run(live_dry(pbt))

    assert held["switch_deferred"] is True and held["strategy"] is None
    assert held["orders"] == [] and held["intents"] == []


def test_strategy_names_the_account_s_version_with_live_and_any_version_without(
    account: Callable[..., Any], home: Path, clock: Clock
) -> None:
    pbt = account
    none = live_dry(pbt, "--strategy", "core@1", "--live")
    assert json.loads(none.stdout)["error"]["message"].startswith(
        "fake:main runs no version: with --live"
    )
    both = live_dry(pbt, "--strategy", "core@1", "--alpha", "sample_momentum")
    assert json.loads(both.stdout)["error"]["message"] == "give --alpha or --strategy, not both."
    shadow = ok_run(live_dry(pbt, "--strategy", "core@1", "--dry-run"))
    assert shadow["strategy"]["version"] == 1 and shadow["dry_run"] is True
    unknown = live_dry(pbt, "--strategy", "core@9")
    assert json.loads(unknown.stdout)["error"]["code"] == "STRATEGY_NOT_FOUND"

    confirmed(pbt, "assign", "fake:main", "core@1")
    clock.assign = LAST + timedelta(hours=1)
    other = live_dry(pbt, "--strategy", "core@2", "--live")
    assert "must name the account's active version" in json.loads(other.stdout)["error"]["message"]
    assert fake_orders(home) == []
    settings = load_settings({"VT_HOME": str(home)})
    with strategy_db.connect(settings) as conn:
        rows = strategy_db.decisions_of(conn, "fake:main", ("core", 1), dry_run=True)
    assert len(rows) == 1  # the shadow run was kept: it is the evidence of a refit's shadow stage


def test_roll_back_through_the_cli_takes_the_version_before(
    account: Callable[..., Any], home: Path, clock: Clock
) -> None:
    pbt = account
    settings = load_settings({"VT_HOME": str(home)})
    with strategy_db.connect(settings) as conn:
        strategy_db.add_assignment(conn, "fake:main", "assign", ("core", 1), "2024-11-10T00:00:00Z",
                                   "ap_seeded", [], "terminal:t", "2024-11-09T12:00:00Z")  # fmt: skip
        strategy_db.add_assignment(conn, "fake:main", "assign", ("core", 2), "2024-11-12T00:00:00Z",
                                   "ap_seeded2", [], "terminal:t", "2024-11-11T12:00:00Z")  # fmt: skip

    back = confirmed(pbt, "assign", "fake:main", "--rollback")

    assert back["action"] == "rollback" and back["to"] == {
        "strategy": "core", "version": 1, "run_mode": None, "symbols": None,
    }  # fmt: skip
    assert (back["from"]["strategy"], back["from"]["version"]) == ("core", 2)
    items = ok(pbt, "strategies", "history", "fake:main")["items"]
    assert [(i["action"], i["version"]) for i in items] == [
        ("rollback", 1),
        ("assign", 2),
        ("assign", 1),
    ]
    both = pbt("strategies", "assign", "fake:main", "core@1", "--rollback", "--json")
    assert json.loads(both.stdout)["error"]["code"] == "STRATEGY_INVALID"
    neither = pbt("strategies", "assign", "fake:main", "--json")
    assert json.loads(neither.stdout)["error"]["code"] == "STRATEGY_INVALID"


def test_the_text_of_a_preview_and_of_a_confirmed_change(account: Callable[..., Any]) -> None:
    pbt = account

    shown = pbt("strategies", "assign", "fake:main", "core@1")

    assert shown.code == 0, shown.stderr
    for part in ("fake:main (SANDBOX)", "assign: no version -> core@1", "preview_id", "Gates",
                 "paper_stage", "Orders at the next decision bar", "Nothing changed. Every gate passed.",
                 "--confirm ap_"):  # fmt: skip
        assert part in shown.stdout
    ident = next(line.split()[-1] for line in shown.stdout.splitlines() if "preview_id" in line)
    done = pbt("strategies", "assign", "fake:main", "core@1", "--confirm", ident)
    assert "Recorded by terminal:" in done.stdout and "no order was sent" in done.stdout


def test_a_version_on_paper_decides_and_sends_no_order_with_live(
    account: Callable[..., Any], home: Path, clock: Clock
) -> None:
    pbt = account
    shown = ok(pbt, "strategies", "assign", "fake:main", "core@1", "--mode", "paper")
    other = pbt("strategies", "assign", "fake:main", "core@1", "--confirm", shown["preview_id"],
                "--json")  # fmt: skip
    assert "the mode, the symbols" in json.loads(other.stdout)["error"]["message"]
    text = pbt("strategies", "assign", "fake:main", "core@1", "--mode", "paper", "--confirm",
               shown["preview_id"])  # fmt: skip
    assert "none is sent while it runs on paper" in text.stdout
    clock.assign = LAST + timedelta(hours=1)

    for _ in range(2):  # the second run of a version decides like the first
        done = ok_run(live_dry(pbt, "--live"))
        assert (done["dry_run"], done["run_mode"]) == (True, "paper")
        assert done["intents"] and all(order["dry_run"] for order in done["orders"])
    assert fake_orders(home) == []
    said = pbt("live", "run", "--connector", "fake:main", "--max-order-value", "1000000", "--live")
    assert "paper: no order is sent" in said.stdout
    (item,) = ok(pbt, "strategies", "history", "fake:main")["items"]
    assert (item["run_mode"], item["symbols"]) == ("paper", None)
    table = pbt("strategies", "history", "fake:main").stdout
    assert "Mode" in table and "paper" in table


def test_a_version_decides_again_on_the_next_run(
    account: Callable[..., Any], home: Path, clock: Clock
) -> None:
    """A plain ``live run`` of a version that has a decision already: it ended in a Python error
    before it decided, so an account that ran without a session decided one bar only."""
    pbt = account
    confirmed(pbt, "assign", "fake:main", "core@1")
    clock.assign = LAST + timedelta(hours=1)

    first, second = ok_run(live_dry(pbt)), ok_run(live_dry(pbt))

    assert first["intents"] == second["intents"] and second["switch_deferred"] is False
    assert second["run_mode"] == "live" and second["dry_run"] is True


def test_the_choice_of_a_command_goes_into_its_preview_and_its_next_command(
    account: Callable[..., Any],
) -> None:
    pbt = account
    text = pbt("strategies", "assign", "fake:main", "core@1", "--mode", "paper").stdout
    assert "assign: no version -> core@1 paper" in text
    assert "vth strategies assign fake:main core@1 --mode paper --confirm ap_" in text

    fixed = pbt("strategies", "assign", "fake:main", "core@1", "--symbol", "BTCUSDT", "--json")
    assert "has its symbols fixed" in json.loads(fixed.stdout)["error"]["message"]
    live = pbt("strategies", "assign", "fake:main", "core@1", "--mode", "live", "--json")
    assert json.loads(live.stdout)["error"]["code"] == "LIVE_SESSION_DEMO_ONLY"
    wrong = pbt("strategies", "assign", "fake:main", "core@1", "--mode", "wet", "--json")
    assert json.loads(wrong.stdout)["error"]["code"] == "STRATEGY_INVALID"
    back = pbt("strategies", "assign", "fake:main", "--rollback", "--mode", "paper", "--json")
    assert "do not go with --rollback" in json.loads(back.stdout)["error"]["message"]


# ---- the execution profile of an assignment (Spec 40 section 10.7) --------------------------------


def _profile(name: str, hours: str) -> bytes:
    before = "none" if hours == "always" else "10m"
    return f"""\
schema: vt.exec.profile.v1
id: {name}
version: 1.0.0
title: {name}
summary: A profile of a test.
algorithm: {{name: even-steps, version: "1", options: {{}}}}
timing:
  hours: {hours}
  window: 10m
  pace: 1m
  latest_end: {{after: 30m, before_close: {before}}}
  pauses: none
  at_end: cancel
  last_order_before: none
price: {{first: passive, rest_for: 1m, cross_when_behind: none}}
size: {{largest_slice: {{share_of_order: 1, value: none}}, volume_share: none}}
data: {{max_quote_age: 5s}}
""".encode()


def test_a_profile_is_chosen_with_an_assignment_and_said_before_the_confirm(
    account: Callable[..., Any], home: Path
) -> None:
    pbt = account
    settings = load_settings({"VT_HOME": str(home)})
    #: Trading ends at 06:00 in Vietnam, before the daily bar of this market, 00:00 UTC.
    early = "{timezone: Asia/Ho_Chi_Minh, days: [mon, tue, wed, thu, fri], sessions: [01:00-06:00]}"
    for name, hours in (("early", early), ("around", "always")):
        store.publish(settings, store.LOCAL, _profile(name, hours), source={"kind": "file"})
    assign = ("strategies", "assign", "fake:main", "core@1", "--execution-profile")

    with installed(EvenSteps()):
        bad = ok(pbt, *assign, "local/early")
        block = bad["execution_profile"]
        assert bad["ok"] is False and all(gates_of(bad).values())
        assert (block["id"], block["from"]) == ("local/early", "strategy")
        assert block["bar"] == {
            "interval": "1d",
            "closes": "07:00",
            "trading_ends": "05:50",
            "timezone": "Asia/Ho_Chi_Minh",
        }
        said = pbt(*assign, "local/early")
        assert said.code == 0, said.stdout
        for part in ("07:00", "05:50", "problem", "EXEC_PROFILE_BAR",
                     "Nothing changed. The execution profile cannot be used"):  # fmt: skip
            assert part in said.stdout
        error = refused(pbt, *assign, "local/early", "--confirm", bad["preview_id"])
        assert (error["code"], error["details"]["bar"]) == ("EXEC_PROFILE_BAR", block["bar"])
        assert ok(pbt, "strategies", "history", "fake:main")["items"] == []

        text = pbt(*assign, "local/around").stdout
        assert "execution profile  local/around@1.0.0 (of the strategy)" in text
        assert "core@1 --execution-profile local/around --confirm ap_" in text
        shown = ok(pbt, *assign, "local/around")
        assert ok(pbt, *assign, "local/around", "--confirm", shown["preview_id"])["confirmed"]

    (item,) = ok(pbt, "strategies", "history", "fake:main")["items"]
    assert item["execution_profile"]["id"] == "local/around"
    table = pbt("strategies", "history", "fake:main").stdout
    assert "Execution profile" in table and "local/around@1.0.0" in table


# ---- UX11-05: strategies list --since --until and method templates -------------------------------


def _pins(warnings: int, refit_due: str, sharpe: float) -> str:
    return json.dumps(
        {
            "data": {"dataset": "daily", "interval": "1d"},
            "profile": {"id": "binance_spot"},
            "members": [{"alpha": "a"}, {"alpha": "b"}],
            "settings": {"weights": {"method": "equal"}},
            "metrics": {"out_of_sample": {"sharpe_ratio": sharpe}},
            "warnings": [{"severity": "warning", "code": "w"}] * warnings
            + [{"severity": "info", "code": "i"}],
            "windows": {"refit_due": refit_due},
        }
    )


def _versions(home: Path) -> None:
    settings = load_settings({"VT_HOME": str(home)})
    with strategy_db.connect(settings) as conn:
        for name, created in (("core", "2026-01-20T00:00:00Z"), ("tail", "2026-02-15T00:00:00Z")):
            conn.execute("INSERT INTO strategies (name, created) VALUES (?, ?)", (name, created))
        for name, number, created, pins in (
            ("core", 1, "2026-01-20T00:00:00Z", _pins(2, "2026-02-20", 0.5)),
            ("core", 2, "2026-02-12T00:00:00Z", _pins(0, "2099-03-12", 1.5)),
            ("tail", 1, "2026-02-15T00:00:00Z", _pins(1, "2026-03-15", 0.9)),
        ):
            conn.execute(
                "INSERT INTO strategy_versions (strategy, version, created, created_by, fit_run, "
                "pins_json) VALUES (?, ?, ?, 'test', 'r1', ?)",
                (name, number, created, pins),
            )


def test_list_in_a_window_gives_the_latest_fit_inside_it(
    home: Path, pbt: Callable[..., Any]
) -> None:
    _versions(home)
    january = ok(pbt, "strategies", "list", "--since", "2026-01-01", "--until", "2026-01-31")
    rows = {item["name"]: item for item in january["items"]}
    core, tail = rows["core"], rows["tail"]
    assert core["fit_in_window"]["version"] == 1 and core["fit_in_window"]["warnings"] == 2
    assert core["fit_in_window"]["refit_due"] == "2026-02-20"
    assert core["fit_in_window"]["metrics"] == {"sharpe_ratio": 0.5}
    assert (core["warnings"], core["refit_due"]) == (2, "2099-03-12")
    assert core["newest"]["version"] == 2 and core["newest"]["refit_due"] == "2099-03-12"
    assert (tail["fit_in_window"], tail["warnings"], tail["refit_due"]) == (None, 0, "2026-03-15")
    february = ok(pbt, "strategies", "list", "--since", "2026-02-01")
    rows = {item["name"]: item for item in february["items"]}
    assert rows["core"]["fit_in_window"]["version"] == 2 and rows["core"]["warnings"] == 0
    assert rows["tail"]["fit_in_window"]["version"] == 1 and rows["tail"]["warnings"] == 1
    assert (february["since"], february["until"]) == ("2026-02-01T00:00:00Z", None)


def test_list_without_a_window_takes_the_newest_fit(home: Path, pbt: Callable[..., Any]) -> None:
    _versions(home)
    every = ok(pbt, "strategies", "list")
    assert all(item["fit_in_window"] == item["newest"] for item in every["items"])
    assert (every["since"], every["until"]) == (None, None)
    text = pbt("strategies", "list", "--until", "2026-01-01")
    assert text.code == 0 and text.stdout.count("No fit in this period") == 2
    assert refused(pbt, "strategies", "list", "--since", "2026-01-01T00:00:00")["code"] == (
        "CONFIG_ERROR"
    )


def test_method_templates_are_text_that_passes_the_check(pbt: Callable[..., Any]) -> None:
    from vector_trading.services.strategies import method_check

    items = ok(pbt, "strategies", "method-templates")["items"]
    assert [(i["id"], i["group"]) for i in items] == [
        ("blank", "templates"),
        ("equal_floor", "templates"),
        ("inverse_shrunk", "templates"),
        ("equal", "built-in"),
        ("inverse_vol", "built-in"),
        ("risk_parity", "built-in"),
    ]
    for item in items:
        assert set(item) == {"id", "name", "group", "summary", "source"}
        assert method_check.check(item["source"])["ok"], item["id"]
    text = pbt("strategies", "method-templates")
    assert text.code == 0 and "Not run: text to start from." in text.stdout
