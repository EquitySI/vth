"""Assign a strategy version to an account (Spec 40 sections 10 and 11.5): the gates of 10.3 in
their order, the preview that changes nothing, the confirm that must still hold, roll back,
unassign and the history. Every connector here is an in-memory fake: no venue, no credential
and no network."""

from __future__ import annotations

import asyncio
import json
import shutil
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from exec_algos import EvenSteps, installed
from test_strategy_fit import alone, make_home, small_request

import vector_trading
from tests.python import venue_double
from vector_trading.connectors.credentials import AccountDocument
from vector_trading.connectors.errors import (
    ConnectorConfigError,
    ConnectorError,
    ConstraintViolation,
    VenueUnavailable,
)
from vector_trading.connectors.models import Environment
from vector_trading.host import registry
from vector_trading.services import check, paper, plugin_needs, strategy_run
from vector_trading.services import data as data_service
from vector_trading.services.execution import profile_choice
from vector_trading.services.execution.errors import (
    ExecutionProfileAlgo,
    ExecutionProfileBar,
    ExecutionProfileInvalid,
    ExecutionProfileMissing,
)
from vector_trading.services.execution.profiles import store
from vector_trading.services.plugin_sources.removal import uses_of_removal
from vector_trading.services.settings import load_settings
from vector_trading.services.strategies import (
    assign,
    choice,
    db,
    decide,
    evidence,
    reproduce,
    versions,
)
from vector_trading.services.strategies.errors import (
    StrategyGate,
    StrategyInvalid,
    StrategyNotFound,
)
from vector_trading.services.strategies.fit import Job, run_fit
from vector_trading.services.strategies.holdout import run_holdout

#: A moment inside the sample data, 12 hours into 2024-09-10: the next daily bar ends the next
#: midnight.
NOW = datetime(2024, 9, 10, 12, 0, tzinfo=UTC)
NEXT_BAR = "2024-09-11T00:00:00Z"
GATES = ("reproducible", "results_shown", "paper_stage", "sandbox_stage", "shadow_stage",
         "holdout_looked_at", "trade_diff", "limits", "no_open_orders")  # fmt: skip


#: The fit of a strategy of two members. Each candidate costs a look-ahead check, the slow part.
TWO: dict[str, Any] = {
    "end": "2024-08-20",
    "candidates": [{"alpha": "fit_trend"}, {"alpha": "fit_dip"}],
}

#: The fit of a strategy of one member: the alpha fit_trend alone, weighted 1.
SOLO: dict[str, Any] = {
    "candidates": [{"alpha": "fit_trend"}],
    "weights": {"method": "equal", "cap": 1.0, "floor": 0.0},
}


@pytest.fixture(autouse=True)
def clean_registry() -> Iterator[None]:
    alone()
    yield
    registry.clear()


# -- a connector that is only a few lists -----------------------------------------------------------


class Journal:
    def __init__(self, fills: list[dict[str, Any]]) -> None:
        self.fills = fills

    def read(self) -> tuple[list[dict[str, Any]], int]:
        return self.fills, 0


class Quiet:
    """The reads a switch makes of one account: nothing here can send an order."""

    def __init__(
        self,
        *,
        environment: str = "SANDBOX",
        connector: str = "fake",
        account: str = "main",
        symbols: tuple[str, ...] = (),
        cash: str = "100000",
        positions: list[dict[str, str]] | None = None,
        cap: str | None = None,
    ) -> None:
        self.key = f"{connector}:{account}"
        self.environment, self.connector, self.cap = environment, connector, cap
        self.cash, self.positions = cash, positions or []
        self.open: list[dict[str, Any]] = []
        self.symbols = symbols
        self.others: list[dict[str, Any]] = []
        self.fills: dict[str, list[dict[str, Any]]] = {}
        self.reads = 0
        #: The one stored account, as the proof of a demo account reads it.
        self.store = SimpleNamespace(load=self._document)
        #: The symbols a person asked for, and what the venue answers instead of an instrument.
        self.asked: list[str] = []
        self.refusal: Exception | None = None

    def _document(self, connector: str, account: str) -> AccountDocument:
        assert f"{connector}:{account}" == self.key
        return AccountDocument(
            connector=connector, account=account, environment=Environment(self.environment),
            created_at=NOW, updated_at=NOW,
        )  # fmt: skip

    async def instrument(self, target: str, symbol: str) -> dict[str, Any]:
        self.asked.append(symbol)
        if self.refusal is not None:
            raise self.refusal
        return {"symbol": symbol}

    def view(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "connector": self.connector,
            "environment": self.environment,
            "max_order_value": self.cap,
            "caps_currency": "USDT",
            "halted": False,
        }

    def get_account(self, target: str) -> dict[str, Any]:
        return self.view()

    def accounts(self) -> list[dict[str, Any]]:
        return [self.view(), *self.others]

    async def account_snapshot(self, target: str) -> dict[str, Any]:
        self.reads += 1
        return {"cash": self.cash, "currency": "USDT", "positions": self.positions}

    async def open_orders(self, target: str) -> list[dict[str, Any]]:
        return self.open

    def supports_quote(self, target: str) -> bool:
        return False

    async def quote(self, target: str, symbol: str, *, at: datetime | None = None) -> Any:
        raise AssertionError("this fake has no touch")

    def fill_journal(self, target: str) -> Journal:
        return Journal(self.fills.get(target, []))


# -- a home with versions saved and reproduced ------------------------------------------------------


@contextmanager
def each_check_once() -> Iterator[None]:
    """The look-ahead check takes nearly all the time of a fit, and the fits of ``template`` ask it
    again and again for two alphas on two sets of rows. Here it runs once for each alpha and set,
    and its report and weights are given again. Every fit still evaluates and trades by itself."""
    run_check, done = check.run_check, {}

    def once(settings: Any, request: Any, cancel: Any = None, keep: Any = None) -> Any:
        frame, fingerprint = check._LOADED.get()
        bars = frame["datetime"].to_list()
        key = (json.dumps(request, sort_keys=True), fingerprint, len(bars), min(bars), max(bars))
        if key not in done:
            kept: dict[str, Any] = {}
            done[key] = (run_check(settings, request, cancel, kept), kept)
        report, kept = done[key]
        keep.update(kept)
        return report

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(check, "run_check", once)
        yield


@pytest.fixture(scope="module")
def template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A home with ``blend@1`` and ``other@1``, a refit ``blend@2`` of ``blend@1``, the
    one-member ``solo@1`` (fit_trend alone), every one reproduced on today's engine, and one
    look at the holdouts of ``blend@1`` and ``solo@1``."""
    registry.clear()
    root = tmp_path_factory.mktemp("assign")
    settings, store = make_home(root)
    with each_check_once():
        first = run_fit(settings, store, Job(small_request(**TWO)))
        versions.save(settings, store, first["run"], "blend", "", "terminal:t")
        run_holdout(settings, store, first["run"], "terminal:t")
        equal = run_fit(
            settings,
            store,
            Job(small_request(**TWO, weights={"method": "equal", "cap": 0.8})),
        )
        versions.save(settings, store, equal["run"], "other", "", "terminal:t")
        again = reproduce.refit(settings, store, "blend@1", "2024-09-02")
        versions.save(settings, store, again["run"], "blend", "refit", "terminal:t")
        for ref in ("blend@1", "other@1", "blend@2"):
            assert reproduce.reproduce(settings, store, ref)["reproduced"]["ok"]
        # An alpha placed on an account: a strategy of one member (UX-08k).
        solo = run_fit(settings, store, Job(small_request(end="2024-08-20", **SOLO)))
        versions.save(settings, store, solo["run"], "solo", "fit_trend alone", "terminal:t")
        run_holdout(settings, store, solo["run"], "terminal:t")
        assert reproduce.reproduce(settings, store, "solo@1")["reproduced"]["ok"]
    store.close()
    registry.clear()
    return root


@pytest.fixture
def home(template: Path, tmp_path: Path) -> Any:
    root = tmp_path / "home"
    shutil.copytree(template, root)
    return load_settings({"VT_HOME": str(root)})


def symbols_of(settings: Any) -> tuple[str, ...]:
    return tuple(sorted(set(data_service.load_panel(settings, "daily")["symbol"].to_list())))


def fake(settings: Any, **kwargs: Any) -> Quiet:
    return Quiet(symbols=symbols_of(settings), **kwargs)


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def preview(settings: Any, service: Quiet, target: assign.Target, *, now: datetime = NOW) -> Any:
    return run(assign.preview(settings, service, service.key, target, clock=lambda: now))


def confirm(
    settings: Any, service: Quiet, target: assign.Target, ident: str, *, now: datetime = NOW
) -> Any:
    return run(
        assign.confirm(
            settings, service, service.key, target, ident, "terminal:t", clock=lambda: now
        )
    )


def to(ref: str) -> assign.Target:
    return assign.Target(assign.ASSIGN, ref)


#: ``blend@1`` without a choice: the row of a command without ``--mode`` and ``--symbol``.
BLEND = {"strategy": "blend", "version": 1, "run_mode": None, "symbols": None}


def names(document: dict[str, Any]) -> list[str]:
    return [gate["gate"] for gate in document["gates"]]


def gate(document: dict[str, Any], name: str) -> dict[str, Any]:
    return next(g for g in document["gates"] if g["gate"] == name)


def rows(settings: Any) -> list[sqlite3.Row]:
    with db.connect(settings) as conn:
        return conn.execute("SELECT * FROM account_assignments ORDER BY seq").fetchall()


# -- evidence a test gives the home -----------------------------------------------------------------


def paper_session(settings: Any, ref: str, bars: int, *, feed: str = "dataset:daily:follow",
                  skew: float = 0.0) -> None:  # fmt: skip
    """A paper state file of ``ref`` that decided ``bars`` bars, every raw weight the version's
    own backtest, plus ``skew`` on one of them."""
    run_ = strategy_run.load(settings, ref)
    held = decide.targets_by_bar(settings, run_)
    chosen = sorted(held)[60 : 60 + bars]
    name, number = versions.parse_ref(ref)
    with paper.connect(paper.default_db(settings)) as conn:
        conn.execute(
            "INSERT INTO sessions (id, started_at, alpha, feed, strategy, version) "
            "VALUES (?,?,?,?,?,?)",
            ("p_test0001", chosen[0].strftime("%Y-%m-%dT%H:%M:%SZ"), ref, feed, name, number),
        )
        for index, moment in enumerate(chosen):
            stamp = moment.strftime("%Y-%m-%dT%H:%M:%SZ")
            for symbol, weight in held[moment].items():
                shown = weight + (skew if index == 0 else 0.0)
                conn.execute(
                    "INSERT INTO decisions VALUES (?,?,?,?,?)", (stamp, symbol, shown, 0.0, "NONE")
                )
                conn.execute(
                    "INSERT INTO member_targets VALUES (?,?,?,?)", (stamp, "member", symbol, weight)
                )


def decisions(settings: Any, account: str, ref: str, count: int, *, dry_run: bool,
              errors: int = 0, skew: float = 0.0) -> None:  # fmt: skip
    """``count`` decisions of ``ref`` on ``account``, on the last bars of its dataset."""
    run_ = strategy_run.load(settings, ref)
    held = decide.targets_by_bar(settings, run_)
    chosen = [moment for moment in sorted(held) if moment <= NOW][-count:]
    name, number = versions.parse_ref(ref)
    with db.connect(settings) as conn:
        for index, moment in enumerate(chosen):
            targets = {s: w + (skew if index == 0 else 0.0) for s, w in held[moment].items()}
            db.add_decision(conn, account, db.stamp(moment), dry_run, (name, number), targets,
                            {}, 1, errors, db.stamp(NOW))  # fmt: skip


def assigned(settings: Any, account: str, ref: str, since: datetime) -> None:
    """``ref`` active on ``account`` from ``since`` (an earlier confirmed change)."""
    name, number = versions.parse_ref(ref)
    with db.connect(settings) as conn:
        db.add_assignment(conn, account, "assign", (name, number), db.stamp(since), "ap_seed", [],
                          "terminal:t", db.stamp(since))  # fmt: skip


def meet_sandbox_gates(settings: Any, service: Quiet, ref: str = "blend@1") -> None:
    """The evidence a sandbox assign needs: a paper session of 20 days on a live feed."""
    paper_session(settings, ref, 20)


# -- the preview -------------------------------------------------------------------------------------


def test_a_preview_changes_nothing_and_names_the_sandbox_gates_in_order(home: Any) -> None:
    service = fake(home)

    shown = preview(home, service, to("blend@1"))

    assert names(shown) == ["reproducible", "results_shown", "paper_stage", "trade_diff", "limits",
                            "no_open_orders"]  # fmt: skip
    assert shown["account"] == "fake:main" and shown["environment"] == "SANDBOX"
    assert (shown["action"], shown["from"], shown["to"]) == (
        "assign", None, BLEND,
    )  # fmt: skip
    assert shown["preview_id"].startswith("ap_") and len(shown["preview_id"]) == 19
    assert shown["effective_from"] == NEXT_BAR
    assert shown["confirmed"] is None and rows(home) == []
    assert set(shown["results"]) == {"metrics", "warnings"}
    assert set(shown["results"]["metrics"]) == {"out_of_sample", "in_sample", "equal_weight"}
    assert shown["trades"] and all(
        set(t) == {"symbol", "side", "qty", "value", "est_cost"} for t in shown["trades"]
    )
    assert shown["currency"] == "USDT" and float(shown["est_cost"]) > 0


def test_a_live_account_asks_for_every_gate_in_order(home: Any) -> None:
    shown = preview(home, fake(home, environment="LIVE", connector="binance"), to("blend@1"))

    assert names(shown) == ["reproducible", "results_shown", "paper_stage", "sandbox_stage",
                            "holdout_looked_at", "trade_diff", "limits", "no_open_orders"]  # fmt: skip
    assert shown["environment"] == "LIVE" and shown["ok"] is False


def test_a_refit_adds_the_shadow_stage_before_the_holdout_look(home: Any) -> None:
    shown = preview(home, fake(home, environment="LIVE", connector="binance"), to("blend@2"))

    assert names(shown) == list(GATES)
    plain = preview(home, fake(home), to("blend@2"))
    assert names(plain) == ["reproducible", "results_shown", "paper_stage", "shadow_stage",
                            "trade_diff", "limits", "no_open_orders"]  # fmt: skip


def test_each_gate_message_says_what_is_missing(home: Any) -> None:
    shown = preview(home, fake(home, environment="LIVE", connector="binance"), to("blend@1"))

    assert gate(shown, "reproducible")["ok"] and "engine" in gate(shown, "reproducible")["detail"]
    assert gate(shown, "results_shown")["ok"]
    assert gate(shown, "paper_stage")["detail"].startswith("Paper stage: no paper session")
    assert gate(shown, "sandbox_stage")["detail"].startswith("Sandbox stage: blend@1 has not run")
    assert gate(shown, "holdout_looked_at")["ok"]  # the template looked once
    assert "1 look" in gate(shown, "holdout_looked_at")["detail"]
    assert gate(shown, "trade_diff")["ok"] and "orders" in gate(shown, "trade_diff")["detail"]
    assert gate(shown, "no_open_orders") == {
        "gate": "no_open_orders", "ok": True, "detail": "no open orders",
    }  # fmt: skip


def test_the_reproduce_gate_needs_a_pass_on_todays_engine(home: Any, monkeypatch: Any) -> None:
    service = fake(home)
    monkeypatch.setattr(vector_trading, "__version__", "9.9.9")

    shown = preview(home, service, to("blend@1"))

    detail = gate(shown, "reproducible")
    assert detail["ok"] is False
    assert "reproduced on engine" in detail["detail"] and "9.9.9" in detail["detail"]
    never = preview(home, fake(home), to("blend@1"))
    with db.connect(home) as conn:
        conn.execute("UPDATE runs SET request_json = REPLACE(request_json, 'reproduce_of', 'x')")
    assert (
        "never reproduced" in gate(preview(home, service, to("blend@1")), "reproducible")["detail"]
    )
    assert never["gates"]


# -- the paper stage ---------------------------------------------------------------------------------


def test_the_paper_gate_passes_with_a_live_session_of_enough_days(home: Any) -> None:
    paper_session(home, "blend@1", 20)

    shown = preview(home, fake(home), to("blend@1"))

    stage = gate(shown, "paper_stage")
    assert stage["ok"] and "p_test0001 of blend@1" in stage["detail"]
    assert "20 decided bars" in stage["detail"]
    assert shown["ok"] is True


def test_the_paper_gate_counts_days_and_for_a_live_account_bars(home: Any) -> None:
    paper_session(home, "blend@1", 6)

    sandbox = gate(preview(home, fake(home), to("blend@1")), "paper_stage")
    live = gate(
        preview(home, fake(home, environment="LIVE", connector="binance"), to("blend@1")),
        "paper_stage",
    )

    assert sandbox["ok"] is False
    assert sandbox["detail"] == "Paper stage: 6 of 14 days (session p_test0001 of blend@1)."
    assert live["detail"] == (
        "Paper stage: 6 of 14 days and 6 of 100 decided bars (session p_test0001 of blend@1)."
    )


def test_a_replay_is_not_a_paper_stage(home: Any) -> None:
    paper_session(home, "blend@1", 20, feed="dataset:daily")

    stage = gate(preview(home, fake(home), to("blend@1")), "paper_stage")

    assert stage["ok"] is False and "not a live feed" in stage["detail"]


def test_one_decision_that_differs_from_the_backtest_fails_the_paper_gate(home: Any) -> None:
    paper_session(home, "blend@1", 20, skew=0.05)

    stage = gate(preview(home, fake(home), to("blend@1")), "paper_stage")

    assert stage["ok"] is False and "1 of 20 checked decisions differ" in stage["detail"]


# -- the sandbox stage, the shadow stage and the holdout look ---------------------------------------


def seeded_sandbox(
    settings: Any, ref: str, *, days: int, fills: int, errors: int = 0,
    connector: str = "binance-sandbox",
) -> Quiet:  # fmt: skip
    """A live account of ``binance`` and an account of ``connector`` that ran ``ref``."""
    service = fake(settings, environment="LIVE", connector="binance")
    key = f"{connector}:t"
    sandbox = {**service.view(), "key": key, "connector": connector, "environment": "SANDBOX"}
    service.others = [sandbox]
    since = NOW - timedelta(days=days)
    assigned(settings, key, ref, since)
    decisions(settings, key, ref, 3, dry_run=False, errors=errors)
    service.fills[key] = [
        {"fill_id": f"f{i}", "at": db.stamp(since + timedelta(hours=i + 1))} for i in range(fills)
    ]
    return service


def test_the_sandbox_gate_needs_days_fills_and_no_decision_in_error(home: Any) -> None:
    short = gate(preview(home, seeded_sandbox(home, "blend@1", days=3, fills=4), to("blend@1")),
                 "sandbox_stage")  # fmt: skip
    assert short["ok"] is False
    assert short["detail"] == (
        "Sandbox stage: 3 of 7 days, 4 of 10 fills, 0 decisions that ended in an error "
        "on binance-sandbox:t."
    )


def test_the_sandbox_gate_passes_with_days_and_fills_and_no_error(home: Any) -> None:
    service = seeded_sandbox(home, "blend@1", days=9, fills=12)

    good = gate(preview(home, service, to("blend@1")), "sandbox_stage")

    assert good["ok"] is True
    assert "9 days and 12 fills on binance-sandbox:t" in good["detail"]


def test_the_sandbox_gate_counts_the_second_test_system_of_its_venue_only(home: Any) -> None:
    """``binance-demo`` is Binance's second test system: its fills count for ``binance`` once each,
    and a test account of another venue counts for nothing."""
    demo = seeded_sandbox(home, "blend@1", days=9, fills=12, connector="binance-demo")
    other = seeded_sandbox(home, "blend@1", days=9, fills=12, connector="okx-sandbox")

    good = gate(preview(home, demo, to("blend@1")), "sandbox_stage")
    bad = gate(preview(home, other, to("blend@1")), "sandbox_stage")

    assert good["ok"] is True
    assert "9 days and 12 fills on binance-demo:t" in good["detail"]
    assert bad["ok"] is False


def test_one_decision_that_ended_in_an_error_fails_the_sandbox_gate(home: Any) -> None:
    service = seeded_sandbox(home, "blend@1", days=9, fills=12, errors=1)

    bad = gate(preview(home, service, to("blend@1")), "sandbox_stage")

    assert bad["ok"] is False and "3 decisions that ended in an error" in bad["detail"]


def test_a_sandbox_account_of_another_venue_does_not_count(home: Any) -> None:
    service = seeded_sandbox(home, "blend@1", days=9, fills=12)
    service.connector = "okx"

    stage = gate(preview(home, service, to("blend@1")), "sandbox_stage")

    assert stage["ok"] is False and "has not run on a sandbox account of okx" in stage["detail"]


def test_a_refit_needs_five_matching_dry_run_decisions(home: Any) -> None:
    service = fake(home)
    none = gate(preview(home, service, to("blend@2")), "shadow_stage")
    assert none["ok"] is False
    assert none["detail"].startswith("Shadow stage: 0 of 5 dry-run decisions of blend@2")
    decisions(home, service.key, "blend@2", 4, dry_run=True)
    assert "4 of 5" in gate(preview(home, service, to("blend@2")), "shadow_stage")["detail"]
    with db.connect(home) as conn:
        conn.execute("DELETE FROM strategy_decisions")
    decisions(home, service.key, "blend@2", 5, dry_run=True)

    enough = gate(preview(home, service, to("blend@2")), "shadow_stage")

    assert enough["ok"] is True and "5 of 5 dry-run decisions matched" in enough["detail"]


def test_a_shadow_decision_that_differs_from_its_backtest_fails(home: Any) -> None:
    service = fake(home)
    decisions(home, service.key, "blend@2", 5, dry_run=True, skew=0.05)

    stage = gate(preview(home, service, to("blend@2")), "shadow_stage")

    assert stage["ok"] is False and "1 of 5 differ from the backtest" in stage["detail"]


def test_a_wet_decision_is_not_a_shadow_decision(home: Any) -> None:
    service = fake(home)
    decisions(home, service.key, "blend@2", 5, dry_run=False)

    assert gate(preview(home, service, to("blend@2")), "shadow_stage")["ok"] is False


def test_a_refit_inherits_the_paper_stage_and_the_holdout_look(home: Any) -> None:
    paper_session(home, "blend@1", 20)
    service = fake(home, environment="LIVE", connector="binance")

    shown = preview(home, service, to("blend@2"))

    assert "p_test0001 of blend@1" in gate(shown, "paper_stage")["detail"]  # the version it refits
    assert gate(shown, "paper_stage")["ok"] is False  # 20 bars of 100 for a live account
    assert gate(shown, "holdout_looked_at")["ok"] is True


def test_a_version_that_nobody_looked_at_has_no_holdout_look(home: Any) -> None:
    service = fake(home, environment="LIVE", connector="binance")

    stage = gate(preview(home, service, to("other@1")), "holdout_looked_at")

    assert stage["ok"] is False and stage["detail"].startswith("Holdout looked at: no look")


# -- the switch's orders and the limits ----------------------------------------------------------------


def test_the_trade_diff_is_the_difference_to_the_positions(home: Any) -> None:
    symbol = symbols_of(home)[0]
    held = fake(home, positions=[{"symbol": symbol, "qty": "1000000", "avg_price": "1"}])

    flat = preview(home, fake(home), to("blend@1"))
    big = preview(home, held, to("blend@1"))

    assert {t["symbol"] for t in flat["trades"]} != set()
    sold = [t for t in big["trades"] if t["symbol"] == symbol]
    assert sold and sold[0]["side"] == "SELL"
    assert flat["est_cost"] != "0" and sum_of(flat["trades"], "est_cost") == float(flat["est_cost"])


def sum_of(trades: list[dict[str, str]], key: str) -> float:
    return round(sum(float(t[key]) for t in trades), 2)


def test_an_order_above_the_account_cap_fails_the_limits_gate(home: Any) -> None:
    shown = preview(home, fake(home, cap="5000"), to("blend@1"))

    limits = gate(shown, "limits")
    assert limits["ok"] is False and "is above max_order_value 5000" in limits["detail"]
    assert shown["ok"] is False


def test_an_account_without_the_cash_fails_the_limits_gate(home: Any) -> None:
    shown = preview(home, fake(home, cash="10"), to("blend@1"))

    assert gate(shown, "limits")["ok"] is False
    assert "the order was dropped (BELOW_MIN_NOTIONAL)" in gate(shown, "limits")["detail"]


def test_an_open_order_fails_the_last_gate(home: Any) -> None:
    service = fake(home)
    service.open = [{"client_order_id": "c1"}]

    stage = gate(preview(home, service, to("blend@1")), "no_open_orders")

    assert stage["ok"] is False and "waits for a bar without one" in stage["detail"]


# -- the confirm ---------------------------------------------------------------------------------------


def ready(settings: Any, ref: str = "blend@1") -> tuple[Quiet, dict[str, Any]]:
    """An account for which every gate of a sandbox assign passes, and its preview."""
    paper_session(settings, ref, 20)
    service = fake(settings)
    shown = preview(settings, service, to(ref))
    assert shown["ok"], shown["gates"]
    return service, shown


def test_a_confirm_records_the_change_with_who_when_and_the_gates(home: Any) -> None:
    service, shown = ready(home)

    done = confirm(home, service, to("blend@1"), shown["preview_id"])

    assert done["confirmed"] == {"by": "terminal:t", "at": "2024-09-10T12:00:00Z"}
    (row,) = rows(home)
    assert (row["account"], row["action"], row["strategy"], row["version"]) == (
        "fake:main", "assign", "blend", 1,
    )  # fmt: skip
    assert (row["effective_from"], row["preview_id"], row["by"], row["at"]) == (
        NEXT_BAR, shown["preview_id"], "terminal:t", "2024-09-10T12:00:00Z",
    )  # fmt: skip
    assert [g["gate"] for g in json.loads(row["gates_json"])] == names(shown)
    assert service.reads >= 2  # the account was read again


def test_a_confirm_sends_no_order(home: Any) -> None:
    service, shown = ready(home)

    # The stand-in service has no submit: a confirm that tried to send one would raise.
    done = confirm(home, service, to("blend@1"), shown["preview_id"])

    assert done["confirmed"] is not None
    assert not hasattr(service, "submit")


def test_a_confirm_with_another_preview_id_is_refused(home: Any) -> None:
    service, _ = ready(home)

    with pytest.raises(StrategyGate, match="has changed since the preview"):
        confirm(home, service, to("blend@1"), "ap_0000000000000000")

    assert rows(home) == []


def test_a_confirm_after_the_positions_changed_is_refused(home: Any) -> None:
    service, shown = ready(home)
    service.positions = [{"symbol": symbols_of(home)[0], "qty": "1", "avg_price": "1"}]

    with pytest.raises(StrategyGate, match="has changed since the preview"):
        confirm(home, service, to("blend@1"), shown["preview_id"])

    assert rows(home) == []


def test_a_confirm_after_the_decision_bar_passed_is_refused(home: Any) -> None:
    service, shown = ready(home)

    with pytest.raises(StrategyGate, match="has changed since the preview"):
        confirm(home, service, to("blend@1"), shown["preview_id"], now=NOW + timedelta(days=1))

    assert rows(home) == []


def test_a_confirm_after_the_version_changed_is_refused(home: Any) -> None:
    service, shown = ready(home)
    assigned(home, service.key, "other@1", NOW - timedelta(days=1))

    with pytest.raises(StrategyGate, match="has changed since the preview"):
        confirm(home, service, to("blend@1"), shown["preview_id"])

    assert len(rows(home)) == 1  # only the one the test seeded


def test_a_prices_tick_does_not_stale_a_preview(home: Any) -> None:
    service, shown = ready(home)

    again = preview(home, service, to("blend@1"))

    assert again["preview_id"] == shown["preview_id"]


def test_a_failing_gate_refuses_the_confirm_and_names_it(home: Any) -> None:
    service = fake(home)
    shown = preview(home, service, to("blend@1"))

    with pytest.raises(StrategyGate, match="Paper stage: no paper session") as caught:
        confirm(home, service, to("blend@1"), shown["preview_id"])

    assert [p["field"] for p in caught.value.problems] == ["paper_stage"]
    assert rows(home) == []


def test_an_open_order_at_the_confirm_refuses_it(home: Any) -> None:
    service, shown = ready(home)
    service.open = [{"client_order_id": "c1"}]

    with pytest.raises(StrategyGate, match="open"):
        confirm(home, service, to("blend@1"), shown["preview_id"])


def test_an_unknown_version_is_not_found(home: Any) -> None:
    with pytest.raises(StrategyNotFound, match="has no version 7"):
        preview(home, fake(home), to("blend@7"))
    with pytest.raises(StrategyInvalid, match="NAME@V"):
        preview(home, fake(home), to("blend"))


def test_the_same_version_is_not_a_change(home: Any) -> None:
    service, shown = ready(home)
    confirm(home, service, to("blend@1"), shown["preview_id"])

    with pytest.raises(StrategyInvalid, match="already runs blend@1"):
        preview(home, service, to("blend@1"))


# -- roll back, unassign and the history -------------------------------------------------------------


def two_versions(settings: Any) -> Quiet:
    """``blend@1`` then ``other@1`` assigned, each by a confirm."""
    paper_session(settings, "blend@1", 20)
    service = fake(settings)
    for ref, moment in (("blend@1", NOW), ("other@1", NOW + timedelta(days=2))):
        if ref == "other@1":
            with sqlite3.connect(paper.default_db(settings)) as conn:
                conn.execute(
                    "UPDATE sessions SET strategy = 'other', version = 1, alpha = 'other@1'"
                )
                conn.execute("DELETE FROM decisions")
                conn.execute("DELETE FROM member_targets")
            paper_session_rows(settings, "other@1")
        shown = preview(settings, service, to(ref), now=moment)
        assert shown["ok"], shown["gates"]
        confirm(settings, service, to(ref), shown["preview_id"], now=moment)
    return service


def paper_session_rows(settings: Any, ref: str) -> None:
    paper_db = paper.default_db(settings)
    paper_db.unlink()
    paper_session(settings, ref, 20)


def test_roll_back_takes_the_version_before(home: Any) -> None:
    service = two_versions(home)
    later = NOW + timedelta(days=4)

    shown = preview(home, service, assign.Target(assign.ROLLBACK), now=later)

    assert shown["action"] == "rollback"
    assert shown["from"] == {**BLEND, "strategy": "other"}
    assert shown["to"] == BLEND
    assert names(shown) == [
        "reproducible",
        "results_shown",
        "trade_diff",
        "limits",
        "no_open_orders",
    ]
    done = confirm(home, service, assign.Target(assign.ROLLBACK), shown["preview_id"], now=later)
    assert done["confirmed"] is not None
    last = rows(home)[-1]
    assert (last["action"], last["strategy"], last["version"]) == ("rollback", "blend", 1)
    assert len(rows(home)) == 3  # nothing was deleted: every earlier version can be rolled back to


def test_there_is_nothing_to_roll_back_to_before_the_first_version(home: Any) -> None:
    service, shown = ready(home)
    confirm(home, service, to("blend@1"), shown["preview_id"])

    with pytest.raises(StrategyInvalid, match="no earlier version"):
        preview(home, service, assign.Target(assign.ROLLBACK))
    with pytest.raises(StrategyInvalid, match="no earlier version"):
        preview(home, fake(home, account="none"), assign.Target(assign.ROLLBACK))


def test_unassign_keeps_the_positions_and_sends_no_orders(home: Any) -> None:
    service, shown = ready(home)
    confirm(home, service, to("blend@1"), shown["preview_id"])
    service.positions = [{"symbol": symbols_of(home)[0], "qty": "5", "avg_price": "10"}]
    later = NOW + timedelta(days=3)

    gone = preview(home, service, assign.Target(assign.UNASSIGN), now=later)

    assert gone["action"] == "unassign" and gone["to"] is None and gone["results"] is None
    assert gone["trades"] == [] and gone["est_cost"] == "0"
    assert names(gone) == ["trade_diff"]
    assert "positions stay as they are" in gate(gone, "trade_diff")["detail"]
    done = confirm(home, service, assign.Target(assign.UNASSIGN), gone["preview_id"], now=later)
    assert done["confirmed"] is not None
    last = rows(home)[-1]
    assert (last["action"], last["strategy"], last["version"]) == ("unassign", None, None)
    assert service.positions[0]["qty"] == "5"


def test_an_account_without_a_version_has_nothing_to_unassign(home: Any) -> None:
    with pytest.raises(StrategyInvalid, match="runs no version"):
        preview(home, fake(home), assign.Target(assign.UNASSIGN))


def test_the_history_only_grows_and_names_who_and_when(home: Any) -> None:
    service = two_versions(home)
    first = rows(home)
    later = NOW + timedelta(days=4)
    shown = preview(home, service, assign.Target(assign.ROLLBACK), now=later)
    confirm(home, service, assign.Target(assign.ROLLBACK), shown["preview_id"], now=later)

    now_rows = rows(home)
    document = versions.history(home, service.key, 50)

    assert [tuple(r) for r in now_rows[: len(first)]] == [tuple(r) for r in first]
    assert [i["action"] for i in document["items"]] == ["rollback", "assign", "assign"]
    assert all(i["by"] == "terminal:t" and i["at"] for i in document["items"])
    assert [g["gate"] for g in document["items"][0]["gates"]] == names(shown)


# -- Paper or Live, and the symbol (section 10.6) --------------------------------------------------

DEMO = "binance-demo"  # a demo account: a change to live needs a proved one


@pytest.fixture
def demo(home: Any, monkeypatch: pytest.MonkeyPatch) -> Quiet:
    venue_double.serve(monkeypatch, *venue_double.CLASSES.values())
    return fake(home, connector=DEMO)


def on(ref: str, mode: str | None = None, *symbols: str) -> assign.Target:
    return assign.Target(assign.ASSIGN, ref, mode, symbols or None)


def ran(settings: Any, account: str, *rows_: tuple[int, str, str | None, Any]) -> None:
    """Earlier confirmed changes: ``(days ago, version, mode, symbols)``."""
    for days, ref, mode, symbols in rows_:
        name, number = versions.parse_ref(ref)
        since = db.stamp(NOW - timedelta(days=days))
        with db.connect(settings) as conn:
            db.add_assignment(conn, account, "assign", (name, number), since, "ap_seed", [],
                              "terminal:t", since, run_mode=mode, symbols=symbols)  # fmt: skip


def choices_of(settings: Any) -> list[tuple[str | None, str | None]]:
    return [(row["run_mode"], row["symbols_json"]) for row in rows(settings)]


def test_paper_asks_for_three_gates_and_is_stored_as_paper(home: Any, demo: Quiet) -> None:
    demo.open = [{"client_order_id": "c1"}]  # it sends nothing, so an open order is no gate
    demo.cap = "1"  # nor is a limit of its orders

    shown = preview(home, demo, on("blend@1", "paper"))

    assert names(shown) == ["reproducible", "results_shown", "trade_diff"] and shown["ok"]
    assert shown["to"] == {**BLEND, "run_mode": "paper"}
    assert "it would send, on paper none is sent" in gate(shown, "trade_diff")["detail"]
    confirm(home, demo, on("blend@1", "paper"), shown["preview_id"])
    assert choices_of(home) == [("paper", None)]
    (item,) = versions.history(home, demo.key, 10)["items"]
    assert (item["run_mode"], item["symbols"]) == ("paper", None)


def test_paper_runs_on_a_real_account_too(home: Any) -> None:
    shown = preview(
        home, fake(home, environment="LIVE", connector="binance"), on("blend@1", "paper")
    )

    assert names(shown) == ["reproducible", "results_shown", "trade_diff"] and shown["ok"]


def test_paper_needs_a_reproduced_version(home: Any, demo: Quiet, monkeypatch: Any) -> None:
    monkeypatch.setattr(vector_trading, "__version__", "9.9.9")
    shown = preview(home, demo, on("blend@1", "paper"))

    assert shown["ok"] is False
    with pytest.raises(StrategyGate, match="reproduced on engine"):
        confirm(home, demo, on("blend@1", "paper"), shown["preview_id"])
    assert rows(home) == []


def test_live_asks_for_the_gates_of_a_change_without_a_mode(home: Any, demo: Quiet) -> None:
    old, new = preview(home, demo, to("blend@1")), preview(home, demo, on("blend@1", "live"))

    assert new["gates"] == old["gates"] and new["ok"] is False
    assert new["preview_id"] != old["preview_id"]
    with pytest.raises(StrategyGate, match="Paper stage: no paper session"):
        confirm(home, demo, on("blend@1", "live"), new["preview_id"])
    paper_session(home, "blend@1", 20)
    confirm(
        home, demo, on("blend@1", "live"), preview(home, demo, on("blend@1", "live"))["preview_id"]
    )
    assert choices_of(home) == [("live", None)]


def test_live_is_refused_on_a_real_account_with_every_gate_passed(home: Any) -> None:
    service = seeded_sandbox(home, "solo@1", days=9, fills=12)
    paper_session(home, "solo@1", 120)
    assert preview(home, service, to("solo@1"))["ok"] is True
    before = len(rows(home))

    with pytest.raises(ConnectorError, match="is not proved to be a demo account") as caught:
        preview(home, service, on("solo@1", "live"))
    with pytest.raises(ConnectorError) as again:
        confirm(home, service, on("solo@1", "live"), "ap_0123456789abcdef")

    assert caught.value.code == again.value.code == "LIVE_SESSION_DEMO_ONLY"
    assert len(rows(home)) == before


def test_a_mode_nobody_knows_is_refused(home: Any, demo: Quiet) -> None:
    with pytest.raises(StrategyInvalid, match="'wet' is not paper or live"):
        preview(home, demo, on("blend@1", "wet"))


def test_a_chosen_symbol_is_the_only_one_with_a_target(home: Any, demo: Quiet) -> None:
    whole = preview(home, demo, to("solo@1"))
    picked = next(t for t in whole["trades"])
    symbol = picked["symbol"]

    shown = preview(home, demo, on("solo@1", "paper", symbol, symbol))

    assert shown["to"]["symbols"] == [symbol] and demo.asked == [symbol]
    assert shown["trades"] == [picked]  # the same order: the weight stays
    confirm(home, demo, on("solo@1", "paper", symbol), shown["preview_id"])
    assert choices_of(home) == [("paper", json.dumps([symbol]))]


def test_symbols_keep_one_order_whatever_the_command_says(home: Any, demo: Quiet) -> None:
    first, second = symbols_of(home)[:2]

    one = preview(home, demo, on("solo@1", "paper", first, second))
    other = preview(home, demo, on("solo@1", "paper", second, first))

    assert one["preview_id"] == other["preview_id"]
    assert one["to"]["symbols"] == [first, second]


def test_a_symbol_is_refused_where_the_version_fixes_its_own(home: Any, demo: Quiet) -> None:
    with pytest.raises(StrategyInvalid, match="blend@1 has its symbols fixed") as caught:
        preview(home, demo, on("blend@1", "paper", symbols_of(home)[0]))
    assert [p["field"] for p in caught.value.problems] == ["--symbol"]
    assert demo.asked == []


@pytest.mark.parametrize("declared", ['targets=["SYM"]', 'legs={"y": "SYM", "x": "OTHER"}'])
def test_a_source_that_names_its_symbols_leaves_none_open(home: Any, declared: str) -> None:
    held = list(symbols_of(home))
    with db.connect(home) as conn:
        pins = db.version(conn, "solo", 1)["pins"]
        assert choice.leaves_open(conn, pins, held)
        assert not choice.leaves_open(conn, pins, held[:1])  # one symbol is no choice
        assert not choice.leaves_open(conn, {"members": pins["members"] * 2}, held)
        named = declared.replace("OTHER", held[1]).replace("SYM", held[0])
        source = db.source(conn, pins["members"][0]["source_hash"])["source"]
        changed = source.replace('description="a test alpha"', f'description="a", {named}')
        assert changed != source
        conn.execute("UPDATE alpha_sources SET source = ?", (changed,))
        assert not choice.leaves_open(conn, pins, held)
        conn.execute("UPDATE alpha_sources SET source = 'def ('")
        assert not choice.leaves_open(conn, pins, held)  # a source nobody can read fixes them


def test_a_symbol_that_the_dataset_does_not_hold_is_refused(home: Any, demo: Quiet) -> None:
    with pytest.raises(StrategyInvalid, match="'NOPE' is not in the dataset 'daily' of solo@1"):
        preview(home, demo, on("solo@1", "paper", "NOPE"))
    assert demo.asked == [] and rows(home) == []


@pytest.mark.parametrize(
    "refusal",
    [
        ConstraintViolation("the venue lists no such symbol."),
        ConnectorConfigError("it is no spot."),
    ],
)
def test_a_symbol_the_account_cannot_trade_is_refused_with_its_words(
    home: Any, demo: Quiet, refusal: Exception
) -> None:
    demo.refusal, symbol = refusal, symbols_of(home)[0]

    with pytest.raises(StrategyInvalid) as caught:
        preview(home, demo, on("solo@1", "live", symbol))

    assert str(refusal) in str(caught.value) and f"cannot trade '{symbol}'" in str(caught.value)
    assert rows(home) == []


def test_a_venue_that_is_away_is_no_word_about_the_symbol(home: Any, demo: Quiet) -> None:
    demo.refusal = VenueUnavailable("no answer.")

    with pytest.raises(VenueUnavailable):
        preview(home, demo, on("solo@1", "paper", symbols_of(home)[0]))


def test_a_confirm_with_another_choice_than_its_preview_is_refused(home: Any, demo: Quiet) -> None:
    first, second = symbols_of(home)[:2]
    paper_session(home, "solo@1", 20)
    held = {
        target: preview(home, demo, target)["preview_id"]
        for target in (
            on("solo@1"), on("solo@1", "live"), on("solo@1", "paper"),
            on("solo@1", "live", first), on("solo@1", "paper", first), on("solo@1", "paper", second),
        )
    }  # fmt: skip
    assert len(set(held.values())) == len(held)

    for target in held:
        for other, ident in held.items():
            if other != target:
                with pytest.raises(StrategyGate, match="the mode, the symbols"):
                    confirm(home, demo, target, ident)
    assert rows(home) == []


def test_only_a_change_of_what_runs_is_a_change(home: Any, demo: Quiet) -> None:
    ran(home, demo.key, (3, "solo@1", None, None))
    first = symbols_of(home)[0]

    for same in (on("solo@1"), on("solo@1", "live")):  # a row without a mode runs live
        with pytest.raises(StrategyInvalid, match="already runs solo@1"):
            preview(home, demo, same)
    for other in (on("solo@1", "paper"), on("solo@1", "live", first), on("solo@1", None, first)):
        assert preview(home, demo, other)["from"] == {
            "strategy": "solo", "version": 1, "run_mode": None, "symbols": None,
        }  # fmt: skip


def test_the_change_from_paper_to_live_asks_for_every_gate_again(home: Any, demo: Quiet) -> None:
    ran(home, demo.key, (30, "blend@1", "paper", None))

    shown = preview(home, demo, on("blend@1", "live"))

    assert names(shown) == ["reproducible", "results_shown", "paper_stage", "trade_diff", "limits",
                            "no_open_orders"]  # fmt: skip
    assert gate(shown, "paper_stage")["ok"] is False  # 30 days on paper are no `vth paper start`


def test_a_roll_back_gives_the_mode_and_the_symbols_of_its_row(home: Any, demo: Quiet) -> None:
    first = symbols_of(home)[0]
    ran(home, demo.key, (5, "solo@1", "paper", [first]), (3, "blend@1", "live", None))
    back = assign.Target(assign.ROLLBACK)

    shown = preview(home, demo, back)
    confirm(home, demo, back, shown["preview_id"])

    assert shown["to"] == {
        "strategy": "solo", "version": 1, "run_mode": "paper", "symbols": [first],
    }  # fmt: skip
    last = rows(home)[-1]
    assert (last["action"], last["run_mode"], last["symbols_json"]) == (
        "rollback", "paper", json.dumps([first]),
    )  # fmt: skip


@pytest.mark.parametrize("extra", [{"run_mode": "live"}, {"symbols": ("BTCUSDT",)}])
def test_a_roll_back_and_an_unassign_take_no_choice(home: Any, demo: Quiet, extra: Any) -> None:
    ran(home, demo.key, (5, "solo@1", "paper", None), (3, "blend@1", None, None))

    for action in (assign.ROLLBACK, assign.UNASSIGN):
        with pytest.raises(StrategyInvalid, match=f"do not go with --{action}"):
            preview(home, demo, assign.Target(action, **extra))


def test_a_confirm_that_ends_after_the_decision_bar_records_nothing(home: Any, demo: Quiet) -> None:
    """The reads of a confirm take time. A row for a bar that the row before may have decided by now
    would change what is said of its orders."""
    target = on("blend@1", "paper")
    ident = preview(home, demo, target)["preview_id"]
    times = iter([NOW, NOW + timedelta(hours=12)])

    with pytest.raises(StrategyGate, match=r"\(the decision bar\)"):
        run(assign.confirm(home, demo, demo.key, target, ident, "terminal:t",
                           clock=lambda: next(times)))  # fmt: skip

    assert rows(home) == []


def sandbox_days(settings: Any, service: Quiet, target: assign.Target) -> str:
    return str(gate(preview(settings, service, target), "sandbox_stage")["detail"])


def test_the_sandbox_stage_counts_the_time_that_ran_live_on_the_symbols(home: Any) -> None:
    first, second = symbols_of(home)[:2]
    service = seeded_sandbox(home, "solo@1", days=20, fills=12)
    key = service.others[0]["key"]
    with db.connect(home) as conn:
        conn.execute("DELETE FROM account_assignments")
    ran(home, key, (20, "solo@1", None, None), (15, "solo@1", "paper", None),
        (10, "solo@1", "live", [first]), (6, "solo@1", "live", [first, second]))  # fmt: skip

    assert "5 of 7 days" in sandbox_days(home, service, to("solo@1"))
    assert "15 days" in sandbox_days(home, service, on("solo@1", None, first))
    assert "11 days" in sandbox_days(home, service, on("solo@1", None, second))


def test_the_shadow_stage_compares_the_chosen_symbols_only(home: Any, demo: Quiet) -> None:
    """A refit on one symbol: its shadow decisions hold that symbol's targets alone."""
    first, second = symbols_of(home)[:2]
    held = decide.targets_by_bar(home, strategy_run.load(home, "solo@1"))
    with db.connect(home) as conn:
        for bar in [moment for moment in sorted(held) if moment <= NOW][-5:]:
            chosen = {s: w if s == first else 0.0 for s, w in held[bar].items()}
            db.add_decision(conn, demo.key, db.stamp(bar), True, ("solo", 1), chosen, {}, 0, 0,
                            db.stamp(NOW))  # fmt: skip
    with db.connect(home) as conn:
        ctx = evidence.Context(home, NOW, demo.accounts(), lambda key: [])

        assert evidence.shadow_stage(ctx, conn, demo.key, "solo", 1, (first,))[0] is True
        assert evidence.shadow_stage(ctx, conn, demo.key, "solo", 1, (second,))[0] is False
        assert evidence.shadow_stage(ctx, conn, demo.key, "solo", 1)[0] is False


# -- which version an account runs, and when --------------------------------------------------------


def test_a_change_is_pending_until_its_decision_bar(home: Any) -> None:
    service, shown = ready(home)
    confirm(home, service, to("blend@1"), shown["preview_id"])

    with db.connect(home) as conn:
        before = db.assigned(conn, service.key, "2024-09-10T23:00:00Z")
        at = db.assigned(conn, service.key, NEXT_BAR)

    assert before["active"] is None and before["pending"]["version"] == 1
    assert at["active"]["version"] == 1 and at["pending"] is None


def test_an_earlier_version_stays_active_until_the_new_bar(home: Any) -> None:
    service = two_versions(home)

    with db.connect(home) as conn:
        state = db.assigned(conn, service.key, "2024-09-12T00:00:00Z")
        later = db.assigned(conn, service.key, "2024-09-13T00:00:00Z")

    assert state["active"]["strategy"] == "blend" and state["pending"]["strategy"] == "other"
    assert later["active"]["strategy"] == "other"


# -- the gate numbers -------------------------------------------------------------------------------------


def test_the_gate_numbers_can_be_raised_and_never_lowered(home: Any) -> None:
    defaults = evidence.numbers(home)
    assert defaults == {"paper_days": 14, "paper_bars": 100, "sandbox_days": 7,
                        "sandbox_fills": 10, "shadow_decisions": 5, "match_tolerance": 0.001}  # fmt: skip
    (home.data_dir / "settings.json").write_text(json.dumps({
        "strategies": {"gates": {"paper_days": 30, "paper_bars": 5, "sandbox_days": "x",
                                 "shadow_decisions": 5, "sandbox_fills": True}}}))  # fmt: skip

    found = evidence.numbers(home)

    assert found["paper_days"] == 30
    assert found["paper_bars"] == 100  # 5 is below the default: ignored
    assert found["sandbox_days"] == 7 and found["sandbox_fills"] == 10  # not numbers
    assert found["shadow_decisions"] == 5


def test_a_raised_gate_number_is_asked_for(home: Any) -> None:
    paper_session(home, "blend@1", 20)
    (home.data_dir / "settings.json").write_text(
        json.dumps({"strategies": {"gates": {"paper_days": 30}}})
    )

    stage = gate(preview(home, fake(home), to("blend@1")), "paper_stage")

    assert stage["ok"] is False and "20 of 30 days" in stage["detail"]


def test_the_next_bar_follows_the_bar_size() -> None:
    assert assign.next_bar(NOW, "1d") == datetime(2024, 9, 11, tzinfo=UTC)
    assert assign.next_bar(NOW, "60m") == datetime(2024, 9, 10, 13, tzinfo=UTC)
    assert assign.next_bar(datetime(2024, 9, 11, tzinfo=UTC), "1d") == datetime(
        2024, 9, 12, tzinfo=UTC
    )


def test_a_preview_reads_and_never_writes(home: Any) -> None:
    service, _ = ready(home)
    with db.connect(home) as conn:
        before = conn.execute("SELECT COUNT(*) FROM account_assignments").fetchone()[0]
        runs = conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0]

    preview(home, service, to("blend@1"))

    with db.connect(home) as conn:
        assert conn.execute("SELECT COUNT(*) FROM account_assignments").fetchone()[0] == before
        assert conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == runs


# -- an alpha placed through a one-member strategy, and the Returns view (UX-08k) -------------------


def test_an_alpha_placed_through_a_one_member_strategy_passes_every_gate(home: Any) -> None:
    """The run slot places an alpha as the strategy of one member: on a live account it asks for
    every gate a strategy does, and with the evidence each one passes and the confirm records."""
    service = seeded_sandbox(home, "solo@1", days=9, fills=12)
    paper_session(home, "solo@1", 120)

    shown = preview(home, service, to("solo@1"))

    assert names(shown) == ["reproducible", "results_shown", "paper_stage", "sandbox_stage",
                            "holdout_looked_at", "trade_diff", "limits", "no_open_orders"]  # fmt: skip
    assert [g["gate"] for g in shown["gates"] if not g["ok"]] == []
    assert shown["ok"] is True
    version = versions.show(home, "solo", 1, [])["version"]
    assert [m["alpha"] for m in version["members"]] == ["fit_trend"]
    assert version["members"][0]["weight"] == pytest.approx(1.0)
    done = confirm(home, service, to("solo@1"), shown["preview_id"])
    assert done["confirmed"] == {"by": "terminal:t", "at": db.stamp(NOW)}
    stored = rows(home)[-1]
    assert (stored["strategy"], stored["version"]) == ("solo", 1)
    assert all(g["ok"] for g in json.loads(stored["gates_json"]))


def test_a_one_member_strategy_without_its_evidence_is_refused_like_any_other(home: Any) -> None:
    service = fake(home, environment="LIVE", connector="binance")

    shown = preview(home, service, to("solo@1"))

    assert shown["ok"] is False
    assert {g["gate"] for g in shown["gates"] if not g["ok"]} == {"paper_stage", "sandbox_stage"}
    with pytest.raises(StrategyGate, match="A gate fails"):
        confirm(home, service, to("solo@1"), shown["preview_id"])
    assert rows(home) == []


@pytest.mark.parametrize("environment", ["SANDBOX", "LIVE"])
def test_assign_refuses_a_returns_view_as_research_only(home: Any, environment: str) -> None:
    service = fake(home, environment=environment, connector="binance")
    view = "rv_0123456789abcdef"

    for call in (
        lambda: preview(home, service, to(view)),
        lambda: confirm(home, service, to(view), "ap_0123456789abcdef"),
    ):
        with pytest.raises(StrategyInvalid) as caught:
            call()
        assert caught.value.details == {"reason": "research_only"}
        assert caught.value.problems[0]["code"] == "research_only"
        assert "cannot run on an account" in str(caught.value)
    with pytest.raises(StrategyInvalid, match="Returns view"):
        strategy_run.load(home, view)  # the path of paper start and live run --strategy
    assert rows(home) == []


# -- the execution profile with an assignment (section 10.7) ---------------------------------------

#: The hours of the market open all day and all night.
ALWAYS = "  hours: always\n"
#: The hours of ``equitysi/thin-market``: trading ends at 14:20.
THIN = """\
  hours:
    timezone: Asia/Ho_Chi_Minh
    days: [mon, tue, wed, thu, fri]
    sessions: ["09:00-11:30", "13:00-14:30"]
"""
#: Hours that end before the daily bar of a market that never closes, 00:00 UTC (07:00 there).
EARLY = """\
  hours:
    timezone: Asia/Ho_Chi_Minh
    days: [mon, tue, wed, thu, fri]
    sessions: ["01:00-06:00"]
"""
VN = yaml.safe_load(
    (
        Path(__file__).resolve().parents[1] / "fixtures" / "profiles" / "vn_stock_hose.yaml"
    ).read_text(encoding="utf-8")
)


def profile_file(name: str, hours: str = ALWAYS, algo: str = "even-steps") -> bytes:
    before = "none" if hours == ALWAYS else "10m"
    return f"""\
schema: vt.exec.profile.v1
id: {name}
version: 1.0.0
title: {name}
summary: A profile of a test.
algorithm: {{name: {algo}, version: "1", options: {{}}}}
timing:
{hours}  window: 10m
  pace: 1m
  latest_end: {{after: 30m, before_close: {before}}}
  pauses: none
  at_end: cancel
  last_order_before: none
price: {{first: passive, rest_for: 1m, cross_when_behind: none}}
size: {{largest_slice: {{share_of_order: 1, value: none}}, volume_share: none}}
data: {{max_quote_age: 5s}}
""".encode()


def publish(settings: Any, name: str, hours: str = ALWAYS, algo: str = "even-steps") -> None:
    data = profile_file(name, hours, algo)
    store.publish(settings, store.LOCAL, data, source={"kind": "file"})


@pytest.fixture
def profiles(home: Any) -> Iterator[Any]:
    """``local/around``, ``local/early`` and ``local/thin`` are stored, and their algorithm is
    installed."""
    with installed(EvenSteps()):
        publish(home, "around")
        publish(home, "early", EARLY)
        publish(home, "thin", THIN)
        yield home


def by(ref: str, profile: str | None, action: str = assign.ASSIGN) -> assign.Target:
    return assign.Target(action, ref, execution_profile=profile)


def stored_as(settings: Any, name: str) -> dict[str, str]:
    found = store.stored(settings, store.LOCAL, name, "1.0.0")
    assert found is not None
    return {"id": f"local/{name}", "version": "1.0.0", "sha256": found.sha256}


def shown_as(settings: Any, name: str, origin: str) -> dict[str, Any]:
    kept = stored_as(settings, name)
    named = {"id": kept["id"], "version": "1.0.0", "hash": kept["sha256"], "from": origin}
    return named | {"problem": None, "bar": None}


def test_the_preview_names_the_profile_that_would_count(profiles: Any) -> None:
    home = profiles
    paper_session(home, "blend@1", 20)
    service = fake(home)

    plain = preview(home, service, to("blend@1"))
    assert plain["execution_profile"] is None and plain["ok"]
    assert "execution_profile" not in plain["to"]

    profile_choice.pick(home, service.key, "local/around", NOW)
    of_account = preview(home, service, to("blend@1"))
    assert of_account["execution_profile"] == shown_as(home, "around", "account")
    # The choice of the account is not a part of the assignment: the same preview holds.
    assert (of_account["to"], of_account["preview_id"]) == (plain["to"], plain["preview_id"])

    of_strategy = preview(home, service, by("blend@1", "local/early"))
    assert of_strategy["to"]["execution_profile"] == stored_as(home, "early")
    assert of_strategy["execution_profile"]["from"] == "strategy"
    assert of_strategy["preview_id"] != plain["preview_id"]

    none = preview(home, service, by("blend@1", "none"))
    assert none["to"]["execution_profile"] == {"id": "none"}
    assert none["execution_profile"] is None and none["ok"]
    assert none["preview_id"] not in (plain["preview_id"], of_strategy["preview_id"])

    confirm(home, service, to("blend@1"), of_account["preview_id"])
    gone = preview(home, service, assign.Target(assign.UNASSIGN))
    assert gone["execution_profile"] is None  # also when the account has a choice of its own


def test_a_confirm_keeps_the_profile_and_a_roll_back_gives_it_back(profiles: Any) -> None:
    home = profiles
    paper_session(home, "blend@1", 20)
    service = fake(home)
    target = by("blend@1", "local/around")
    shown = preview(home, service, target)
    assert confirm(home, service, target, shown["preview_id"])["confirmed"]
    with sqlite3.connect(paper.default_db(home)) as conn:
        conn.execute("UPDATE sessions SET strategy = 'other', version = 1, alpha = 'other@1'")
        conn.execute("DELETE FROM decisions")
        conn.execute("DELETE FROM member_targets")
    paper_session_rows(home, "other@1")
    later = NOW + timedelta(days=2)
    shown = preview(home, service, to("other@1"), now=later)
    confirm(home, service, to("other@1"), shown["preview_id"], now=later)
    later += timedelta(days=2)

    back = preview(home, service, assign.Target(assign.ROLLBACK), now=later)

    assert back["to"]["execution_profile"] == stored_as(home, "around")
    assert back["execution_profile"] == shown_as(home, "around", "strategy")
    rollback = assign.Target(assign.ROLLBACK)
    assert confirm(home, service, rollback, back["preview_id"], now=later)["confirmed"]
    history = versions.history(home, service.key, 50)["items"]
    assert [item["execution_profile"] for item in history] == [
        stored_as(home, "around"), None, stored_as(home, "around")
    ]  # fmt: skip
    gone = preview(home, service, assign.Target(assign.UNASSIGN), now=later + timedelta(days=2))
    assert gone["execution_profile"] is None


def test_the_same_version_with_another_profile_is_a_change(profiles: Any) -> None:
    home = profiles
    paper_session(home, "blend@1", 20)
    service = fake(home)
    shown = preview(home, service, to("blend@1"))
    confirm(home, service, to("blend@1"), shown["preview_id"])

    with pytest.raises(StrategyInvalid, match="already runs blend@1"):
        preview(home, service, to("blend@1"))
    other = preview(home, service, by("blend@1", "local/around"), now=NOW + timedelta(days=2))
    assert other["from"] == BLEND and "execution_profile" in other["to"]


def vietnam(settings: Any, ref: str) -> None:
    """The version pins the market profile of a stock exchange in Vietnam instead."""
    name, number = versions.parse_ref(ref)
    with db.connect(settings) as conn:
        pins = db.version(conn, name, number)["pins"]
        pins["profile"] = {"id": VN["market_id"], "content": VN}
        # A version never changes; this copy of one is the test's own.
        (trigger,) = conn.execute(
            "SELECT sql FROM sqlite_master WHERE name = 'strategy_versions_no_update'"
        ).fetchone()
        conn.execute("DROP TRIGGER strategy_versions_no_update")
        conn.execute(
            "UPDATE strategy_versions SET pins_json = ? WHERE strategy = ? AND version = ?",
            (json.dumps(pins), name, number),
        )
        conn.execute(trigger)


def test_the_daily_bar_of_vietnam_closes_after_the_hours_of_a_thin_market(profiles: Any) -> None:
    home = profiles
    vietnam(home, "blend@1")
    service = fake(home)

    shown = preview(home, service, by("blend@1", "local/thin"))

    block = shown["execution_profile"]
    assert shown["ok"] is False
    assert (block["id"], block["from"]) == ("local/thin", "strategy")
    assert block["problem"]["code"] == "EXEC_PROFILE_BAR" and block["problem"]["command"] is None
    assert "14:45" in block["problem"]["message"] and "14:20" in block["problem"]["message"]
    assert block["bar"] == {
        "interval": "1d",
        "closes": "14:45",
        "trading_ends": "14:20",
        "timezone": "Asia/Ho_Chi_Minh",
    }
    with pytest.raises(ExecutionProfileBar) as refused:
        confirm(home, service, by("blend@1", "local/thin"), shown["preview_id"])
    assert refused.value.details == block and rows(home) == []


def test_a_roll_back_to_a_version_whose_bars_do_not_fit_is_refused(profiles: Any) -> None:
    home = profiles
    paper_session(home, "blend@1", 20)
    service = fake(home)
    since = db.stamp(NOW - timedelta(days=5))
    with db.connect(home) as conn:
        db.add_assignment(conn, service.key, "assign", ("blend", 1), since, "ap_1", [],
                          "terminal:t", since, execution_profile=stored_as(home, "early"))  # fmt: skip
        after = db.stamp(NOW - timedelta(days=1))
        db.add_assignment(conn, service.key, "assign", ("other", 1), after, "ap_2", [],
                          "terminal:t", after)  # fmt: skip
    target = assign.Target(assign.ROLLBACK)

    back = preview(home, service, target)

    assert back["ok"] is False and all(g["ok"] for g in back["gates"]), back["gates"]
    assert back["execution_profile"]["problem"]["code"] == "EXEC_PROFILE_BAR"
    assert back["execution_profile"]["bar"]["closes"] == "07:00"
    with pytest.raises(ExecutionProfileBar):
        confirm(home, service, target, back["preview_id"])
    assert len(rows(home)) == 2


def changed(settings: Any) -> str:
    found = store.stored(settings, store.LOCAL, "around", "1.0.0")
    assert found is not None
    found.path.write_bytes(found.path.read_bytes() + b"# more\n")
    return "local/around"


def without_its_algorithm(settings: Any) -> str:
    publish(settings, "alone", algo="no-such-algo")
    return "local/alone"


@pytest.mark.parametrize(
    ("make", "error", "command"),
    [
        (lambda s: "local/nope", ExecutionProfileMissing, "vth exec profiles save FILE"),
        (lambda s: "somebody/nope@2.0.0", ExecutionProfileMissing,
         "vth plugins install somebody/nope --version 2.0.0"),
        (changed, ExecutionProfileInvalid, "vth exec profiles show local/around"),
        (without_its_algorithm, ExecutionProfileAlgo, None),
    ],
    ids=["missing", "missing plugin", "changed", "no algorithm"],
)  # fmt: skip
def test_a_profile_that_cannot_be_used_is_said_and_refused(
    profiles: Any, make: Any, error: type[Exception], command: str | None
) -> None:
    home = profiles
    paper_session(home, "blend@1", 20)
    service = fake(home)
    target = by("blend@1", make(home))

    shown = preview(home, service, target)

    block = shown["execution_profile"]
    assert shown["ok"] is False and all(g["ok"] for g in shown["gates"]), shown["gates"]
    assert block["problem"]["code"] == error.code  # type: ignore[attr-defined]
    assert block["problem"]["command"] == command and block["bar"] is None
    assert (block["hash"] is None) == (error is not ExecutionProfileAlgo)  # no file to vouch for
    with pytest.raises(error):
        confirm(home, service, target, shown["preview_id"])
    assert rows(home) == []


def test_a_profile_that_a_strategy_uses_is_named_before_its_removal(profiles: Any) -> None:
    home = profiles
    paper_session(home, "blend@1", 20)
    service = fake(home)
    assert uses_of_removal(home, "execution-profile", "local/around") == []
    target = by("blend@1", "local/around")
    shown = preview(home, service, target)
    confirm(home, service, target, shown["preview_id"])

    assert uses_of_removal(home, "execution-profile", "local/around") == [
        {"kind": "strategy", "name": "blend@1 on fake:main (uses 1.0.0)"}
    ]
    assert uses_of_removal(home, "execution-profile", "local/early") == []
    named = (store.Use("strategy", "blend@1 on fake:main", "1.0.0"),)
    assert store.uses(home, "local", "around") == store.uses(home, "local", "around", "1.0.0")
    assert store.uses(home, "local", "around") == named
    assert store.uses(home, "local", "around", "1.1.0") == store.uses(home, "local", "early") == ()
    assert plugin_needs.uses(home, {"execution": ["even-steps"]}) == (
        (("account", "fake:main"),), (),
    )  # fmt: skip


@pytest.mark.parametrize("action", [assign.ROLLBACK, assign.UNASSIGN])
def test_a_profile_is_chosen_with_an_assign_only(home: Any, action: str) -> None:
    target = assign.Target(action, execution_profile="local/around")

    with pytest.raises(StrategyInvalid, match=f"--execution-profile does not go with --{action}"):
        preview(home, fake(home), target)
