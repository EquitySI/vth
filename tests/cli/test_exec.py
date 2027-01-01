"""``pbt exec run`` (Spec 35 section 13): the flags, the dry-run default and the report.

Every test drives the command in process against the fake connector with a fake clock and a
fake sleeper, so no test sleeps and no test touches a network.
"""

import json
import os
import sys
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from exec_algos import KINDS, stand_in
from exec_algos import installed as install

from vector_trading.cli.commands import exec as exec_cmd
from vector_trading.connectors.fake import FakeConnector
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
    "execution_profile",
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


@pytest.fixture(autouse=True)
def _plugins(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The three slicing algorithms are installed as packages; the core has ``market`` and ``limit``."""
    with install(*map(stand_in, KINDS)):
        yield
        monkeypatch.undo()  # a test patches the same names on top: its patches go first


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


def test_the_journal_is_named_from_the_account_stem_and_moves_with_its_files(
    pbt: Pbt, home: Path
) -> None:
    out = pbt(
        "connectors", "add", "fake", "--account", "Desk-1", "--env", "sandbox",
        "--fields-file", "-", "--json", input=CREDENTIALS,
    )  # fmt: skip
    assert out.code == 0, out.stdout + out.stderr
    assert pbt("connectors", "auth", "fake:Desk-1", "--json").code == 0
    args = (
        "exec", "run", "--account", "fake:Desk-1", "--symbol", "BTCUSDT", "--side", "buy",
        "--qty", "0.301", "--algo", "twap", "--window", f"{START}/{END}", "--interval", "30m",
        "--json",
    )  # fmt: skip
    root = home / "connectors"
    stem = "fake-%44esk%2D1"
    first = envelope(pbt(*args))["data"]
    assert first["journal"]["path"] == str(root / f"{stem}.exec.jsonl")
    written = journal_rows(first)
    assert [row["row"] for row in written] == ["plan", "run_started"]
    assert (root / f"{stem}.fake.json").is_file()
    for path in sorted(root.glob(f"{stem}.*")):
        path.rename(root / ("fake-Desk-1" + path.name[len(stem) :]))

    second = envelope(pbt(*args))["data"]
    assert second["journal"]["path"] == first["journal"]["path"]
    assert journal_rows(second)[: len(written)] == written
    # Only the fake book's empty lock file keeps its earlier name; the lock is taken by name.
    assert [path.name for path in root.glob("fake-Desk-1.*")] == ["fake-Desk-1.fake.json.lock"]
    assert (root / f"{stem}.fake.json").is_file()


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


def notices(document: dict[str, Any]) -> list[str]:
    """The sentences about ``supports_quote`` that a run prints."""
    return [text for text in document.get("warnings", []) if "supports_quote" in text]


@pytest.mark.parametrize("live", [False, True], ids=["dry-run", "live"])
def test_a_connector_with_quotes_that_has_none_for_the_symbol_prints_only_the_reason(
    pbt: Pbt, home: Path, monkeypatch: pytest.MonkeyPatch, live: bool
) -> None:
    """FINAL-7405: "reads that half's published touch" is not true beside ``EXEC_NO_QUOTE``."""

    async def none(self: FakeConnector, symbol: str, *, at: Any = None) -> None:
        return None

    monkeypatch.setattr(FakeConnector, "quote", none)
    add_account(pbt, cap="100000")
    out = run(pbt, algo="best-bid-ask", live=live)
    document = envelope(out)
    assert document["data"]["state"] == ("STOPPED" if live else "PLANNED")
    (error,) = document["data"]["errors"]
    assert error["code"] == "EXEC_NO_QUOTE" and error["details"]["reason"] == "missing"
    assert notices(document) == []
    assert "supports_quote" not in out.stderr
    assert audit_rows(home) == []


def test_a_connector_that_states_no_quotes_keeps_its_notice(
    pbt: Pbt, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The notice says why there is no quote and where to look: it stays beside the reason."""
    capabilities = replace(FakeConnector.capabilities, supports_quote=False)
    monkeypatch.setattr(FakeConnector, "capabilities", capabilities)
    add_account(pbt, cap="100000")
    document = envelope(run(pbt, algo="best-bid-ask"))
    (error,) = document["data"]["errors"]
    assert error["code"] == "EXEC_NO_QUOTE" and error["details"]["reason"] == "unsupported"
    (notice,) = notices(document)
    assert "does not declare supports_quote" in notice
    assert audit_rows(home) == []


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

    # The algorithm is asked for its touch, and one that cannot be asked costs no report.
    for silent in ("twap", "market", "nobody-has-this"):
        other = SimpleNamespace(account="binance:main", algo=silent)
        assert exec_cmd._touch_warning(_Service("LIVE", False), other) is None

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
        entries = []
        for index, value in enumerate(values):
            entry = EntryPoint(name=f"ep{index}", value=value, group=plugins.ENTRY_POINT_GROUP)
            module = value.partition(":")[0]
            files = [path for f in sys.path if (path := Path(f) / f"{module}.py").is_file()]
            vars(entry)["dist"] = SimpleNamespace(name=module, files=files, locate_file=Path)
            entries.append(entry)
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


@pytest.mark.parametrize("mode", ["--dry-run", "--live"])
def test_a_quantity_off_the_step_is_exec_param_whatever_the_algorithm(
    pbt: Pbt, home: Path, installed: Any, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    """1.05 at step 0.1 through an installed algorithm that never looks at the step."""
    from vector_trading.connectors import fake

    tenth = tuple(replace(item, step_size=Decimal("0.1")) for item in fake._INSTRUMENTS)
    monkeypatch.setattr(fake, "_INSTRUMENTS", tenth)
    installed("xp_good:algorithms")
    add_account(pbt, cap="100000")
    on_step = run(pbt, algo="xp-halves", qty="1.0", interval=None)
    assert on_step.code == 0, on_step.stdout + on_step.stderr
    assert [row["qty"] for row in envelope(on_step)["data"]["slices"]] == ["0.5", "0.5"]

    before = tree(home)
    out = run(pbt, algo="xp-halves", qty="1.05", interval=None, extra=(mode,))
    assert out.code == 1, out.stdout + out.stderr
    error = envelope(out)["error"]
    assert (error["code"], error["details"]) == ("EXEC_PARAM", {"field": "qty", "value": "1.05"})
    # No plan row, no other journal row, no audit row, no venue order: the home is unchanged.
    assert tree(home) == before
    assert fake_orders(home).get("orders", {}) == {}


def test_a_broken_installed_package_is_exec_plugin_with_no_traceback(
    pbt: Pbt, home: Path, installed: Any
) -> None:
    installed("xp_good:algorithms", "xp_bad_raises:anything")
    add_account(pbt, cap="100000")
    out = run(pbt, algo="ep1", interval=None, live=True)
    assert out.code == 1, out.stdout + out.stderr
    document = envelope(out)
    assert document["ok"] is False and document["error"]["code"] == "EXEC_PLUGIN"
    assert document["error"]["details"] == {"package": "xp_bad_raises", "reason": "import"}
    for marker in ("MARKER-plugin-s3cr3t-9f2e", "MARKER-exec-s3cr3t-4c1d", "Traceback"):
        assert marker not in out.stdout + out.stderr
    assert audit_rows(home) == [] and fake_orders(home).get("orders", {}) == {}
    # A built-in run and a run of a healthy package are untouched by the broken one.
    assert run(pbt, algo="market").code == 0
    assert run(pbt, algo="xp-halves", interval=None).code == 0


def test_market_closes_a_position_while_three_packages_are_broken(
    pbt: Pbt, home: Path, installed: Any
) -> None:
    """The long position of the fake account is sold in one filled child, and no package is imported.

    The fake reports fixed positions, so what closed is read from the order that it filled."""
    from vector_trading.connectors import fake

    long = next(row for row in fake._POSITIONS if row.symbol == "BTCUSDT")
    assert long.qty > 0
    add_account(pbt, cap="1000000")
    installed("xp_bad_raises:anything", "xp_bad_builtin:FakeTwap", "xp_missing_module:Algo")

    def close(algo: str) -> Out:
        return pbt(
            "exec", "run", "--account", "fake:main", "--symbol", "BTCUSDT", "--side", "sell",
            "--qty", str(long.qty), "--algo", algo, "--window", f"{START}/{END}", "--live", "--json",
        )  # fmt: skip

    out = close("market")
    assert out.code == 0, out.stdout + out.stderr
    data = envelope(out)["data"]
    assert (data["state"], data["side"]) == ("DONE", "SELL")
    assert Decimal(data["filled_qty"]) == long.qty and Decimal(data["unfilled_qty"]) == 0
    assert len(data["slices"]) == 1
    (order,) = fake_orders(home)["orders"].values()
    assert (order["status"], order["side"], Decimal(order["qty"])) == ("FILLED", "SELL", long.qty)
    assert not [name for name in sys.modules if name.startswith("xp_")]

    # The name of a broken package sends nothing.
    refused = close("ep0")
    assert (refused.code, envelope(refused)["error"]["code"]) == (1, "EXEC_PLUGIN")
    assert len(fake_orders(home)["orders"]) == 1


BROKEN = ("xp_bad_raises:anything", "xp_missing_module:Algo")


@pytest.fixture
def filled(monkeypatch: pytest.MonkeyPatch) -> None:
    """The venue fills a resting order before the next reading of the market."""
    make = exec_cmd._market_source

    def source(service: Any, settings: Any, max_quote_age_seconds: int) -> Any:
        market = make(service, settings, max_quote_age_seconds)
        read = market.snapshot

        async def snapshot(target: str, symbol: str, at: datetime) -> Any:
            venue = service._open.get(target)
            for order in [] if venue is None else await venue.open_orders():
                venue.transport.fill_one([order.client_order_id])
            return await read(target, symbol, at)

        market.snapshot = snapshot
        return market

    monkeypatch.setattr(exec_cmd, "_market_source", source)


@pytest.mark.parametrize("packages", [(), BROKEN], ids=["no plugin", "beside broken ones"])
@pytest.mark.parametrize("algo", ["market", "limit"])
def test_market_and_limit_open_and_close_a_position(
    pbt: Pbt, home: Path, installed: Any, filled: None, algo: str, packages: tuple[str, ...]
) -> None:
    installed(*packages)
    add_account(pbt, cap="1000000")
    price = {"buy": "31000.00", "sell": "30990.50"}
    for side in ("buy", "sell"):
        limit = ("--limit-price", price[side]) if algo == "limit" else ()
        out = pbt(
            "exec", "run", "--account", "fake:main", "--symbol", "BTCUSDT", "--side", side,
            "--qty", "0.301", "--algo", algo, "--window", f"{START}/{END}", *limit,
            "--live", "--json",
        )  # fmt: skip
        assert out.code == 0, out.stdout + out.stderr
        data = envelope(out)["data"]
        assert (data["state"], data["filled_qty"], len(data["slices"])) == ("DONE", "0.301", 1)
    orders = [
        (order["side"], order["status"], order["qty"], order["limit_price"])
        for order in fake_orders(home)["orders"].values()
    ]
    asked = price if algo == "limit" else {"buy": None, "sell": None}
    assert orders == [
        ("BUY", "FILLED", "0.301", asked["buy"]),
        ("SELL", "FILLED", "0.301", asked["sell"]),
    ]
    assert not [name for name in sys.modules if name.startswith("xp_")]


@pytest.mark.parametrize("packages", [(), BROKEN], ids=["no plugin", "beside broken ones"])
@pytest.mark.parametrize("live", [False, True], ids=["dry", "live"])
@pytest.mark.parametrize("algo", sorted(KINDS))
def test_a_moved_algorithm_without_its_plugin_sends_nothing(
    pbt: Pbt, home: Path, installed: Any, algo: str, live: bool, packages: tuple[str, ...]
) -> None:
    installed(*packages)
    add_account(pbt, cap="100000")
    before = tree(home)
    out = run(pbt, algo=algo, live=live)
    assert out.code == 1, out.stdout + out.stderr
    error = envelope(out)["error"]
    assert (error["code"], error["message"]) == (
        "EXEC_PARAM",
        f"The algorithm '{algo}' is in the plugin 'equitysi/{algo}'. "
        f"Run: vth plugins install equitysi/{algo}",
    )
    assert error["details"]["plugin"] == f"equitysi/{algo}"
    # No plan row, no other journal row, no audit row, no venue order: the home is unchanged.
    assert tree(home) == before
    assert audit_rows(home) == [] and fake_orders(home).get("orders", {}) == {}


# ---------------------------------------------------------------------- --param


def tree(home: Path) -> dict[str, bytes]:
    """Every file under the home with its bytes: a refused run leaves it unchanged."""
    return {
        str(path.relative_to(home)): path.read_bytes()
        for path in sorted(home.rglob("*"))
        if path.is_file()
    }


@pytest.fixture
def iceberg(
    installed: Any, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An installed ``iceberg`` algorithm that declares ``clip_qty`` (a decimal), outside the home."""
    from tests.python.test_exec_plugins import ICEBERG

    folder = tmp_path_factory.mktemp("packages")
    (folder / "xp_iceberg.py").write_text(ICEBERG, encoding="utf-8")
    monkeypatch.syspath_prepend(str(folder))
    installed("xp_iceberg:IcebergAlgo")


def test_param_clip_qty_sets_the_iceberg_slice_size(pbt: Pbt, home: Path, iceberg: None) -> None:
    add_account(pbt, cap="100000")
    default = run(pbt, algo="iceberg", interval=None)
    assert default.code == 0, default.stdout + default.stderr
    plain = envelope(default)["data"]
    assert [row["qty"] for row in plain["slices"]] == ["0.1", "0.1", "0.1", "0.001"]

    out = run(pbt, algo="iceberg", interval=None, extra=("--param", "clip_qty=0.15"))
    assert out.code == 0, out.stdout + out.stderr
    data = envelope(out)["data"]
    assert [row["qty"] for row in data["slices"]] == ["0.15", "0.15", "0.001"]
    assert [row["due_at"] for row in data["slices"]] == [
        START,
        "2026-01-05T09:20:00Z",
        "2026-01-05T09:40:00Z",
    ]
    # The option is part of the parent: another clip is another parent id and plan row.
    assert data["parent_id"] != plain["parent_id"]
    plans = [row for row in journal_rows(data) if row["row"] == "plan"]
    assert [row["options"] for row in plans] == [{}, {"clip_qty": "0.15"}]
    assert plans[1]["parent_id"] == data["parent_id"]
    assert fake_orders(home).get("orders", {}) == {}
    assert not any(row["sent"] for row in audit_rows(home))


@pytest.mark.parametrize(
    ("params", "code", "field", "words"),
    [
        (("depth=3",), "EXEC_PARAM", "depth", "has no option 'depth'"),
        (("clip_qty=abc",), "EXEC_PARAM", "clip_qty", "is not a decimal"),
        (("clip_qty=Infinity",), "EXEC_PARAM", "clip_qty", "finite"),
        (("clip_qty=0",), "EXEC_PARAM", "clip_qty", "above 0"),
        (("clip_qty=5",), "EXEC_PARAM", "clip_qty", "at most 0.301"),
        (("clip_qty=0.0005",), "EXEC_PARAM", "clip_qty", "multiple of 0.001"),
        (("clip_qty=0.1", "clip_qty=0.2"), "EXEC_PARAM", "clip_qty", "more than once"),
        (("clip_qty",), "CONFIG_ERROR", None, "must look like name=value"),
    ],
)
@pytest.mark.parametrize("live", [False, True])
def test_a_refused_param_plans_writes_and_sends_nothing(
    pbt: Pbt,
    home: Path,
    iceberg: None,
    params: tuple[str, ...],
    code: str,
    field: str | None,
    words: str,
    live: bool,
) -> None:
    add_account(pbt, cap="100000")
    before = tree(home)
    extra = tuple(word for item in params for word in ("--param", item))
    out = run(pbt, algo="iceberg", interval=None, extra=extra, live=live)
    assert out.code == 1, out.stdout + out.stderr
    document = envelope(out)
    assert document["ok"] is False and document["error"]["code"] == code
    assert words in document["error"]["message"]
    if field is not None:
        assert document["error"]["details"]["field"] == field
    # No journal, no plan row, no audit row, no venue order: the home is byte for byte the same.
    assert tree(home) == before
    assert audit_rows(home) == [] and fake_orders(home).get("orders", {}) == {}


@pytest.mark.parametrize(
    ("algo", "extra", "field", "words"),
    [
        ("twap", ("--param", "touch=join"), "touch", "Known options: none"),
        ("vwap", ("--param", "lookback_days=five"), "lookback_days", "must be an int"),
        (
            "vwap",
            ("--fallback", "twap", "--param", "lookback_days=99"),
            "lookback_days",
            "between 1 and 20",
        ),
        (
            "vwap",
            ("--lookback-days", "5", "--param", "lookback_days=6"),
            "lookback_days",
            "more than once",
        ),
    ],
)
def test_an_algorithm_refuses_a_param_before_any_slice(
    pbt: Pbt, home: Path, algo: str, extra: tuple[str, ...], field: str, words: str
) -> None:
    add_account(pbt, cap="100000")
    before = tree(home)
    out = run(pbt, algo=algo, extra=extra, live=True)
    assert out.code == 1, out.stdout + out.stderr
    document = envelope(out)
    assert document["error"]["code"] == "EXEC_PARAM"
    assert words in document["error"]["message"]
    assert document["error"]["details"]["field"] == field
    after = tree(home)
    # vwap reads its closed bars before validate, and the first read of the data store writes
    # the store's one-time format marker; the run itself writes nothing.
    after.pop("data/.dataset-v2.json", None)
    assert after == before


def test_a_param_and_its_own_flag_make_the_same_parent(pbt: Pbt) -> None:
    add_account(pbt, cap="100000")
    flags = ("--lookback-days", "5", "--fallback", "twap")
    params = ("--param", "lookback_days=5", "--param", "fallback=twap")
    by_flag = run(pbt, algo="vwap", extra=flags)
    by_param = run(pbt, algo="vwap", extra=params)
    assert by_flag.code == by_param.code == 0, by_flag.stdout + by_param.stdout
    first, second = envelope(by_flag)["data"], envelope(by_param)["data"]
    assert second["parent_id"] == first["parent_id"]
    assert second["journal"]["plan_hash"] == first["journal"]["plan_hash"]
    assert second["slices"] == first["slices"]


FLAGS = [
    ("best-bid-ask", "--touch", "touch", "take"),
    ("vwap", "--lookback-days", "lookback_days", "7"),
    ("vwap", "--fallback", "fallback", "twap"),
]


@pytest.mark.parametrize(("algo", "flag", "option", "value"), FLAGS)
def test_a_flag_reaches_the_installed_algorithm_that_declares_it(
    pbt: Pbt, algo: str, flag: str, option: str, value: str
) -> None:
    add_account(pbt, cap="100000")
    equal = ("--fallback", "twap") if option == "lookback_days" else ()  # there is no old volume
    out = run(pbt, algo=algo, extra=(flag, value, *equal))
    assert out.code == 0, out.stdout + out.stderr
    data = envelope(out)["data"]
    (plan,) = [row for row in journal_rows(data) if row["row"] == "plan"]
    assert str(plan["options"][option]) == value
    if option == "touch":
        assert {row["price_rule"] for row in data["slices"]} == {"touch-take"}


@pytest.mark.parametrize("live", [False, True], ids=["dry", "live"])
@pytest.mark.parametrize(("algo", "flag", "option", "value"), FLAGS)
def test_a_flag_that_the_algorithm_does_not_declare_is_refused(
    pbt: Pbt, home: Path, installed: Any, algo: str, flag: str, option: str, value: str, live: bool
) -> None:
    """``xp-halves`` never looks at its options, so nobody else would say it."""
    installed("xp_good:algorithms")
    add_account(pbt, cap="100000")
    before = tree(home)
    for other in ("market", "xp-halves"):
        out = run(pbt, algo=other, extra=(flag, value), live=live)
        assert out.code == 1, out.stdout + out.stderr
        error = envelope(out)["error"]
        assert (error["code"], error["details"]["field"]) == ("EXEC_PARAM", option)
        assert f"algorithm '{other}' has no option '{option}'" in error["message"]
    assert tree(home) == before


def test_the_help_names_the_plugin_of_each_flag(pbt: Pbt) -> None:
    text = help_text(pbt("exec", "run", "--help"))
    for algo, _flag, option, _value in FLAGS:
        assert f"{algo} of the plugin equitysi/{algo}; the same as --param {option}=" in text
    assert "twap, vwap and best-bid-ask are in the plugins equitysi/twap" in text


def test_the_help_names_param(pbt: Pbt) -> None:
    out = pbt("exec", "run", "--help")
    assert out.code == 0
    text = help_text(out)
    assert "--param" in text and "KEY=VALUE" in text
    assert "An option the algorithm declares" in text


# The reports of runs without --param, as the command printed them before it took --param (the
# home folder written as <home>); the text in full, the others as the sha256 of their bytes.
TWAP_TEXT = (
    "parent           x-5d57f3f2cebf\n"
    "attempt          1\n"
    "state            PLANNED\n"
    "algo             twap (uniform)\n"
    "account          fake:main\n"
    "symbol           BTCUSDT\n"
    "side             BUY\n"
    "qty              0.301\n"
    "window           2026-01-05T09:00:00Z to 2026-01-05T10:00:00Z, every 1800s\n"
    "reference price  31000.00\n"
    "filled           0 of 0.301 (0.301 left)\n"
    "halted           no\n"
    "mode             dry run\n"
    "journal          <home>/connectors/fake-main.exec.jsonl\n"
    "\n"
    "Slices\n"
    "#  Due                     Qty  Price rule  Price  Reference  Plan          Order  Filled  Dup  Would send\n"
    "0  2026-01-05T09:00:00Z  0.150  market          -   31000.00  would_submit  -           0  no   yes\n"
    "1  2026-01-05T09:30:00Z  0.151  market          -   31000.00  would_submit  -           0  no   yes\n"
    "\n"
    "Totals\n"
    "planned       2\n"
    "sent          0\n"
    "would_submit  2\n"
    "duplicate     0\n"
    "skipped       0\n"
    "failed        0\n"
    "not_sent      0\n"
    "\n"
    "Dry run: nothing was sent. Add --live to send the plan.\n"
)
NEW_KEY = ',"execution_profile":null'
UNCHANGED_SHA256 = {
    "twap_json": "46e3adb4bc0fcadd07607576399b176aa6ef01f9f839dbe75b7933905ff913b8",
    "vwap_text": "24de7ca418e655d8aac4eed5a076590761830f89d896b131c7c9ce233b01491e",
    "bba_json": "b27f3a37b8b8bc7a4a0046e6c64f56c09e1ec4aee45f6029ff822b08adbb7123",
}


def test_runs_without_param_print_the_same_bytes(pbt: Pbt, home: Path) -> None:
    import hashlib

    add_account(pbt, cap="100000")
    base = (
        "exec", "run", "--account", "fake:main", "--symbol", "BTCUSDT", "--side", "buy",
        "--qty", "0.301", "--window", f"{START}/{END}", "--interval", "30m",
    )  # fmt: skip
    cases = {
        "twap_text": (*base, "--algo", "twap"),
        "twap_json": (*base, "--algo", "twap", "--json"),
        "vwap_text": (*base, "--algo", "vwap", "--lookback-days", "5", "--fallback", "twap"),
        "bba_json": (*base, "--algo", "best-bid-ask", "--touch", "take", "--json"),
    }
    printed = {}
    for name, args in cases.items():
        out = pbt(*args)
        assert out.code == 0 and out.stderr == "", out.stdout + out.stderr
        printed[name] = out.stdout.replace(str(home), "<home>")
    assert printed.pop("twap_text") == TWAP_TEXT
    # EXP-R3: the report of a run without an execution profile has one new key, null, and every other
    # byte is what it was.
    new = [name for name, text in printed.items() if NEW_KEY in text]
    assert new == ["twap_json", "bba_json"]
    printed = {name: text.replace(NEW_KEY, "", 1) for name, text in printed.items()}
    digests = {
        name: hashlib.sha256(text.encode("utf-8")).hexdigest() for name, text in printed.items()
    }
    assert digests == UNCHANGED_SHA256


def test_the_phone_and_the_bots_refuse_exec_run_with_param() -> None:
    """``--param`` rides on ``exec run``: the phone refuses it and a bot is refused as for the run."""
    from vector_trading.cli.main import root_command
    from vector_trading.services.bots.errors import BotForbidden
    from vector_trading.services.bots.scopes import (
        FATHER_DENY,
        check_bot,
        check_father,
        check_head,
    )
    from vector_trading.services.remote.errors import CommandForbidden
    from vector_trading.services.remote.scopes import REFUSED, check
    from vector_trading.services.remote.scopes_nodes import OPERATOR_NEVER

    root_command()
    assert "exec run" in REFUSED and "exec run" in FATHER_DENY and "exec run" in OPERATOR_NEVER
    argv = [
        "exec", "run", "--account", "fake:main", "--symbol", "BTCUSDT", "--side", "buy",
        "--qty", "0.301", "--algo", "iceberg", "--window", f"{START}/{END}",
        "--param", "clip_qty=0.15", "--live",
    ]  # fmt: skip
    for scope in ("mobile", "operator"):
        with pytest.raises(CommandForbidden):
            check(argv, scope)
    for origin in ("local", "remote", "schedule"):
        with pytest.raises(BotForbidden):
            check_father(argv, origin)
        with pytest.raises(BotForbidden):
            check_head(argv, "lead", "research", ["analyst"], origin)
        for access in ("none", "read"):
            with pytest.raises(BotForbidden):
                check_bot(argv, "analyst", platform_access=access, origin=origin)
