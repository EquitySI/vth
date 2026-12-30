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
from typing import Any

import pytest
from test_strategy_fit import alone, make_home, small_request

import vector_trading
from vector_trading.host import registry
from vector_trading.services import check, paper, strategy_run
from vector_trading.services import data as data_service
from vector_trading.services.settings import load_settings
from vector_trading.services.strategies import assign, db, decide, evidence, reproduce, versions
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
        "assign", None, {"strategy": "blend", "version": 1},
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
    assert shown["from"] == {"strategy": "other", "version": 1}
    assert shown["to"] == {"strategy": "blend", "version": 1}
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
