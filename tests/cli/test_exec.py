"""``pbt exec run`` (Spec 35 section 13): the flags, the dry-run default and the report.

Every test drives the command in process against the fake connector with a fake clock and a
fake sleeper, so no test sleeps and no test touches a network.
"""

import json
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from vector_trading.cli.commands import exec as exec_cmd
from vector_trading.services.execution import FakeClock

NOW = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)
START = "2026-01-05T09:00:00Z"
END = "2026-01-05T10:00:00Z"
CREDENTIALS = json.dumps(
    {"api_key": "key-exec-0123456789", "api_secret": "MARKER-exec-s3cr3t-4c1d"}
)
REPORT_KEYS = {
    "schema",
    "parent_id",
    "attempt",
    "state",
    "algo",
    "profile",
    "connector",
    "account",
    "symbol",
    "side",
    "qty",
    "window",
    "filled_qty",
    "unfilled_qty",
    "reference_price",
    "halted",
    "dry_run",
    "slices",
    "totals",
    "errors",
    "journal",
}
SLICE_KEYS = {
    "index",
    "client_order_id",
    "due_at",
    "qty",
    "price_rule",
    "price",
    "reference_price",
    "plan_status",
    "order_status",
    "filled_qty",
    "duplicate",
    "would_submit",
    "error",
}
Out = Any
Pbt = Any


@pytest.fixture(autouse=True)
def clock(monkeypatch: pytest.MonkeyPatch, home: Path) -> FakeClock:
    """One fake clock for the service, the runtime and the journal; no sleep."""
    for name in list(os.environ):
        if name.startswith("VT_CONNECTORS") or name == "VT_CANCEL_FILE":
            monkeypatch.delenv(name)
    monkeypatch.setenv("VT_HOME", str(home))
    fake = FakeClock(NOW)
    monkeypatch.setattr(exec_cmd, "_clock", fake)
    monkeypatch.setattr(exec_cmd, "_sleep_until", fake.sleep_until)
    return fake


def add_account(pbt: Pbt, *, cap: str | None = None) -> None:
    out = pbt(
        "connectors", "add", "fake", "--account", "main", "--env", "sandbox",
        "--fields-file", "-", "--json", input=CREDENTIALS,
    )  # fmt: skip
    assert out.code == 0, out.stdout + out.stderr
    assert pbt("connectors", "auth", "fake:main", "--json").code == 0
    if cap is not None:
        flags = ("--max-order-value", cap, "--caps-currency", "USDT", "--json")
        enabled = pbt("connectors", "enable", "fake:main", *flags)
        assert enabled.code == 0, enabled.stdout + enabled.stderr


def run(
    pbt: Pbt,
    *,
    algo: str = "twap",
    qty: str = "0.301",
    interval: str | None = "30m",
    extra: tuple[str, ...] = (),
    live: bool = False,
) -> Out:
    args = [
        "exec", "run", "--account", "fake:main", "--symbol", "BTCUSDT",
        "--side", "buy", "--qty", qty, "--algo", algo,
        "--window", f"{START}/{END}", "--json", *extra,
    ]  # fmt: skip
    if interval is not None:
        args.extend(["--interval", interval])
    if live:
        args.append("--live")
    return pbt(*args)


def help_text(out: Out) -> str:
    """The help with the box borders and the wrapping removed."""
    return " ".join(out.stdout.replace("│", " ").split())


def envelope(out: Out) -> dict[str, Any]:
    assert out.stdout, out.stderr
    return json.loads(out.stdout)


def audit_rows(home: Path) -> list[dict[str, Any]]:
    path = home / "connectors" / "fake-main.orders.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def fake_orders(home: Path) -> dict[str, Any]:
    path = home / "connectors" / "fake-main.fake.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def journal_rows(report: dict[str, Any]) -> list[dict[str, Any]]:
    text = Path(report["journal"]["path"]).read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line]


def test_a_twap_dry_run_reports_the_plan_and_writes_nothing(pbt: Pbt, home: Path) -> None:
    add_account(pbt, cap="100000")
    out = run(pbt)
    assert out.code == 0, out.stdout + out.stderr
    document = envelope(out)
    assert document["ok"] is True and document["schema"] == "vt.exec.run.v1"
    data = document["data"]
    assert data["dry_run"] is True and data["state"] == "PLANNED"
    assert data["algo"] == "twap" and data["profile"] == "uniform"
    assert data["connector"] == "fake" and data["account"] == "main"
    assert data["parent_id"].startswith("x-") and len(data["parent_id"]) == 14
    assert data["window"] == {"start": START, "end": END, "interval": 1800}
    assert [row["due_at"] for row in data["slices"]] == [START, "2026-01-05T09:30:00Z"]
    # floor_to_step(0.301 / 2) is 0.150; the remainder rides the last slice.
    assert [row["qty"] for row in data["slices"]] == ["0.150", "0.151"]
    assert all(row["price_rule"] == "market" for row in data["slices"])
    assert all(row["price"] is None for row in data["slices"])
    assert all(row["plan_status"] == "would_submit" for row in data["slices"])
    assert all(row["would_submit"] is True for row in data["slices"])
    assert all(row["order_status"] is None for row in data["slices"])
    assert all(row["filled_qty"] == "0" and row["duplicate"] is False for row in data["slices"])
    assert data["reference_price"] == "31000.00"
    assert data["totals"] == {
        "planned": 2,
        "sent": 0,
        "would_submit": 2,
        "duplicate": 0,
        "skipped": 0,
        "failed": 0,
        "not_sent": 0,
    }
    assert data["errors"] == []

    # A dry run writes no venue order and no sent audit row; the journal has plan and start only.
    rows = audit_rows(home)
    assert len(rows) == 2 and not any(row["sent"] for row in rows)
    # The fake counts an accepted order in ``sequence``; zero venue writes leave it at zero.
    store = fake_orders(home)
    assert store.get("orders", {}) == {} and store.get("sequence", 0) == 0
    assert [row["row"] for row in journal_rows(data)] == ["plan", "run_started"]


def test_a_live_limit_writes_the_audit_and_reports_the_slice(
    pbt: Pbt, home: Path, clock: FakeClock
) -> None:
    add_account(pbt, cap="100000")
    out = run(
        pbt,
        algo="limit",
        qty="0.01",
        interval=None,
        extra=("--limit-price", "31000"),
        live=True,
    )
    assert out.code == 1, out.stdout + out.stderr
    document = envelope(out)
    # A live limit rests, so the window ends unfilled: exit 1, ok false, the report in details.
    assert document["ok"] is False and document["schema"] == "vt.error.v1"
    assert document["error"]["code"] == "EXEC_UNFILLED"
    report = document["error"]["details"]
    assert report["state"] == "EXPIRED" and report["dry_run"] is False
    assert report["filled_qty"] == "0" and report["unfilled_qty"] == "0.01"
    assert report["errors"][0]["code"] == "EXEC_UNFILLED"
    row = report["slices"][0]
    assert row["plan_status"] == "sent" and row["order_status"] == "CANCELED"
    assert row["price"] == "31000" and row["price_rule"] == "limit"
    assert row["duplicate"] is False and row["filled_qty"] == "0"
    assert report["totals"]["sent"] == 1 and report["totals"]["not_sent"] == 0

    rows = audit_rows(home)
    assert [item["action"] for item in rows] == ["submit", "cancel"]
    assert rows[0]["sent"] is True and rows[0]["dry_run"] is False
    assert rows[1]["sent"] is True
    orders = fake_orders(home)["orders"]
    assert len(orders) == 1
    assert next(iter(orders.values()))["status"] == "CANCELED"
    # The runtime waited for the window end through the fake clock, never through a sleep.
    assert clock.now == NOW + timedelta(hours=1)


def test_live_without_a_cap_refuses_and_sends_nothing(pbt: Pbt, home: Path) -> None:
    add_account(pbt)  # no cap
    out = run(
        pbt,
        algo="limit",
        qty="0.01",
        interval=None,
        extra=("--limit-price", "31000"),
        live=True,
    )
    assert out.code == 1, out.stdout + out.stderr
    document = envelope(out)
    # A STOPPED run still produced its report; the exit carries the guard's own code.
    assert document["ok"] is True and document["schema"] == "vt.exec.run.v1"
    report = document["data"]
    assert report["state"] == "STOPPED"
    error = report["errors"][-1]
    assert error["code"] == "CONNECTOR_CONFIG"
    assert error["details"]["field"] == "max_order_value"
    assert report["slices"][0]["plan_status"] == "failed"
    rows = audit_rows(home)
    assert len(rows) == 1 and rows[0]["sent"] is False
    assert rows[0]["error"]["code"] == "CONNECTOR_CONFIG"
    assert fake_orders(home).get("orders", {}) == {}


def test_the_json_report_has_the_documented_shape(pbt: Pbt) -> None:
    add_account(pbt, cap="100000")
    document = envelope(run(pbt))
    assert set(document) == {"ok", "schema", "data"}
    data = document["data"]
    assert set(data) == REPORT_KEYS
    assert data["schema"] == "vt.exec.run.v1"
    assert set(data["window"]) == {"start", "end", "interval"}
    assert set(data["journal"]) == {"path", "plan_hash"}
    assert set(data["totals"]) == {
        "planned",
        "sent",
        "would_submit",
        "duplicate",
        "skipped",
        "failed",
        "not_sent",
    }
    assert data["slices"] and all(set(row) == SLICE_KEYS for row in data["slices"])
    assert data["slices"][0]["client_order_id"] == f"{data['parent_id']}-0000"


def test_the_parent_id_is_derived_or_given(pbt: Pbt) -> None:
    add_account(pbt, cap="100000")
    first = envelope(run(pbt))["data"]
    second = envelope(run(pbt))["data"]
    assert first["parent_id"] == second["parent_id"]
    assert second["attempt"] == 2
    given = envelope(run(pbt, extra=("--parent-id", "exe-03-parent")))["data"]
    assert given["parent_id"] == "exe-03-parent"
    assert given["slices"][0]["client_order_id"] == "exe-03-parent-0000"


def test_a_market_order_without_a_reference_price_is_refused(
    pbt: Pbt, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decimal import Decimal

    from vector_trading.connectors.models import Constraints
    from vector_trading.services.execution import ScriptedSource, Snapshot

    add_account(pbt, cap="10")  # a cap far below the fake's 31000 mark
    constraints = Constraints(
        symbol="BTCUSDT",
        tick_size=Decimal("0.01"),
        step_size=Decimal("0.001"),
        min_qty=Decimal("0.001"),
        max_qty=Decimal("1000"),
        min_notional=Decimal("10"),
    )
    scripted = ScriptedSource(
        [
            Snapshot(
                at=NOW,
                constraints=constraints,
                quote=None,
                history=(),
                reference_price=None,
            )
        ]
    )
    monkeypatch.setattr(exec_cmd, "_market_source", lambda *args, **kwargs: scripted)
    out = run(pbt, algo="market", qty="0.01", interval=None, live=True)
    assert out.code == 1, out.stdout + out.stderr
    document = envelope(out)
    # The runtime returns a report; the refusal is the cause, not a substituted valuation.
    assert document["ok"] is True and document["schema"] == "vt.exec.run.v1"
    report = document["data"]
    assert report["state"] == "STOPPED"
    error = report["errors"][0]
    assert error["code"] == "EXEC_PARAM"
    assert error["details"]["field"] == "reference_price"
    assert error["details"]["value"] is None
    assert report["reference_price"] is None
    assert report["slices"][0]["plan_status"] == "not_sent"
    assert report["totals"]["sent"] == 0
    assert fake_orders(home).get("orders", {}) == {}
    assert audit_rows(home) == []


def test_reference_price_is_not_a_flag(pbt: Pbt) -> None:
    out = run(pbt, extra=("--reference-price", "1000"))
    assert out.code == 2, out.stdout + out.stderr
    assert "No such option" in out.stderr


def test_best_bid_ask_names_the_touch_sources(pbt: Pbt) -> None:
    add_account(pbt, cap="100000")
    out = run(pbt, algo="best-bid-ask")
    assert out.code == 0, out.stdout + out.stderr
    document = envelope(out)
    assert any(
        "SANDBOX" in warning and "fake:main" in warning and "declares supports_quote" in warning
        for warning in document["warnings"]
    )
    data = document["data"]
    assert data["algo"] == "best-bid-ask" and data["profile"] == "touch"
    assert data["slices"][0]["price_rule"] == "touch-join"
    # A buy joins the bid: the mark minus five ticks, rounded down on the tick.
    assert data["slices"][0]["price"] == "30999.95"
    assert data["slices"][0]["would_submit"] is True

    help_out = pbt("exec", "run", "--help")
    assert help_out.code == 0
    text = help_text(help_out)
    assert "best-bid-ask" in text
    assert all(name in text for name in ("SANDBOX", "LIVE", "supports_quote", "EXEC_NO_QUOTE"))
    assert "vth connectors show <id> --json" in text
    # A new venue needs no CLI change: the help names no venue and no task card.
    assert not any(name in text for name in ("CNX-05", "binance", "okx", "dnse"))
    assert "installed package" in text and "vector_trading.execution" in text


def test_the_best_bid_ask_warning_names_a_live_half_that_refuses() -> None:
    """Spec 35 §9: the flag is per half; a LIVE half without it refuses and the warning says so."""

    class _Service:
        def __init__(self, environment: str, supported: bool) -> None:
            self.environment = environment
            self.supported = supported

        def get_account(self, target: str) -> dict[str, str]:
            return {"environment": self.environment}

        def supports_quote(self, target: str) -> bool:
            return self.supported

    parent = SimpleNamespace(account="binance:main", algo="best-bid-ask")
    refused = exec_cmd._touch_warning(_Service("LIVE", False), parent)
    assert refused is not None
    assert "LIVE half serving 'binance:main'" in refused
    assert "does not declare supports_quote" in refused
    assert "EXEC_NO_QUOTE" in refused
    assert "vth connectors show <id> --json" in refused
    assert "CNX-05" not in refused

    served = exec_cmd._touch_warning(_Service("SANDBOX", True), parent)
    assert served is not None
    assert "SANDBOX half serving 'binance:main'" in served
    assert "declares supports_quote" in served
    assert "EXEC_NO_QUOTE" not in served


def test_an_unknown_algo_is_refused_with_the_valid_names(pbt: Pbt) -> None:
    out = run(pbt, algo="twapp")
    assert out.code == 1, out.stdout + out.stderr
    document = envelope(out)
    assert document["ok"] is False and document["error"]["code"] == "EXEC_PARAM"
    message = document["error"]["message"]
    assert "twapp" in message
    assert "is not built in or installed" in message
    for name in ("best-bid-ask", "limit", "market", "twap", "vwap"):
        assert name in message
    assert document["error"]["details"] == {"field": "algo", "value": "twapp"}


def test_exec_errors_keep_their_own_code_and_exit() -> None:
    from vector_trading.cli.runner import error_info
    from vector_trading.services.execution import ExecutionParam, ExecutionUnfilled

    error, code = error_info(ExecutionParam("bad algo", details={"field": "algo"}))
    assert (error["code"], code) == ("EXEC_PARAM", 1)
    report = {"schema": "vt.exec.run.v1", "state": "EXPIRED"}
    error, code = error_info(ExecutionUnfilled("short", details=report))
    assert (error["code"], code) == ("EXEC_UNFILLED", 1)
    assert error["details"] == report


PLAN_FIELDS = (
    "index",
    "client_order_id",
    "due_at",
    "qty",
    "price_rule",
    "price",
    "reference_price",
)


def run_report(out: Out) -> dict[str, Any]:
    document = envelope(out)
    if document["ok"]:
        return document["data"]
    return document["error"]["details"]


def test_a_live_run_repeats_the_dry_run_plan(pbt: Pbt) -> None:
    """Spec 35 §13: a live run of a dry-run parent keeps every slice's plan and the plan hash."""
    add_account(pbt, cap="100000")
    dry_out = run(pbt)
    assert dry_out.code == 0, dry_out.stdout + dry_out.stderr
    dry = run_report(dry_out)
    live = run_report(run(pbt, live=True))
    assert dry["dry_run"] is True and live["dry_run"] is False
    assert live["parent_id"] == dry["parent_id"]
    assert live["journal"]["plan_hash"] == dry["journal"]["plan_hash"]
    assert len(live["slices"]) == len(dry["slices"]) == 2
    for dry_slice, live_slice in zip(dry["slices"], live["slices"], strict=True):
        assert {key: live_slice[key] for key in PLAN_FIELDS} == {
            key: dry_slice[key] for key in PLAN_FIELDS
        }


PLUGINS = Path(__file__).resolve().parents[1] / "python" / "exec_plugins"


@pytest.fixture
def installed(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Install fixture entry points from ``tests/python/exec_plugins`` for one test."""
    from importlib.metadata import EntryPoint

    from vector_trading.services.execution import plugins

    monkeypatch.syspath_prepend(str(PLUGINS))
    monkeypatch.setattr(plugins, "_packages", {})
    before = set(sys.modules)

    def install(*values: str) -> None:
        entries = [
            EntryPoint(name=f"ep{index}", value=value, group=plugins.ENTRY_POINT_GROUP)
            for index, value in enumerate(values)
        ]
        monkeypatch.setattr(plugins, "_entry_points", lambda: entries)

    yield install
    for name in set(sys.modules) - before:
        if name.startswith("xp_"):
            del sys.modules[name]


def test_an_installed_algorithm_dry_runs_like_a_built_in(
    pbt: Pbt, home: Path, installed: Any
) -> None:
    installed("xp_good:algorithms")
    add_account(pbt, cap="100000")
    out = run(pbt, algo="xp-halves", interval=None)
    assert out.code == 0, out.stdout + out.stderr
    data = envelope(out)["data"]
    assert data["algo"] == "xp-halves" and data["dry_run"] is True
    assert data["state"] == "PLANNED"
    parent_id = data["parent_id"]
    assert [row["client_order_id"] for row in data["slices"]] == [
        f"{parent_id}-0000",
        f"{parent_id}-0001",
    ]
    assert [row["due_at"] for row in data["slices"]] == [START, "2026-01-05T09:30:00Z"]
    assert [row["qty"] for row in data["slices"]] == ["0.150", "0.151"]
    assert all(row["would_submit"] is True for row in data["slices"])
    assert fake_orders(home).get("orders", {}) == {}
    assert not any(row["sent"] for row in audit_rows(home))
    # The same command derives the same parent id and the same child ids.
    again = envelope(run(pbt, algo="xp-halves", interval=None))["data"]
    assert again["parent_id"] == parent_id
    assert again["journal"]["plan_hash"] == data["journal"]["plan_hash"]


def test_a_broken_installed_package_is_exec_plugin_with_no_traceback(
    pbt: Pbt, home: Path, installed: Any
) -> None:
    installed("xp_good:algorithms", "xp_bad_raises:anything")
    add_account(pbt, cap="100000")
    out = run(pbt, algo="xp-halves", interval=None, live=True)
    assert out.code == 1, out.stdout + out.stderr
    document = envelope(out)
    assert document["ok"] is False and document["error"]["code"] == "EXEC_PLUGIN"
    assert document["error"]["details"] == {"package": "xp_bad_raises", "reason": "import"}
    for marker in ("MARKER-plugin-s3cr3t-9f2e", "MARKER-exec-s3cr3t-4c1d", "Traceback"):
        assert marker not in out.stdout + out.stderr
    assert audit_rows(home) == [] and fake_orders(home).get("orders", {}) == {}
    # A built-in run is untouched by the broken package.
    assert run(pbt).code == 0
