"""``pbt live run`` (Spec 33 D12): one shot, the Rust limits, the guard and idempotency."""

import json
import os
import shutil
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from exec_algos import EvenSteps, installed

from vector_trading.connectors import fake
from vector_trading.services import data as data_service
from vector_trading.services import live as live_service
from vector_trading.services import paper
from vector_trading.services.execution import profile_choice
from vector_trading.services.execution.profiles import store
from vector_trading.services.settings import load_settings

ALPHAS = Path(__file__).resolve().parents[2] / "alphas"
BARS = "240"
MARKER = "MARKER-live-s3cr3t-91c2"
CREDENTIALS = json.dumps({"api_key": "key-live-0123456789", "api_secret": MARKER})
#: The sample panel's newest bar is 2024-01-11T00:00Z; one interval later is still current.
NOW = datetime(2024, 1, 11, 1, 0, tzinfo=UTC)
KEYS = {
    "bar",
    "alpha",
    "account",
    "dry_run",
    "limits",
    "intents",
    "accepted",
    "rejected",
    "orders",
    "errors",
    "at",
    "strategy",
    "members",
    "switch_deferred",
    "run_mode",
}

Out = Any
Pbt = Callable[..., Out]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch, home: Path) -> None:
    """The fake keeps its order book under ``$VT_HOME``; the CLI home must be the same one.

    The sample panel ends in 2024, so the live service's clock is pinned one interval after its
    newest bar. The staleness regression replaces this with the real clock.
    """
    for name in list(os.environ):
        if name.startswith("VT_CONNECTORS") or name == "VT_CANCEL_FILE":
            monkeypatch.delenv(name)
    monkeypatch.setenv("VT_HOME", str(home))
    monkeypatch.setattr(live_service, "utc_now", lambda: NOW)


@pytest.fixture
def ready(pbt: Pbt, home: Path) -> Pbt:
    shutil.copy(ALPHAS / "sample_momentum.py", home / "alphas" / "sample_momentum.py")
    assert pbt("data", "sample", "--symbols", "2", "--bars", BARS).code == 0
    return pbt


#: An account cap above the fake's 0.5 BTC sell at its 30999.95 bid (15499.975).
TOUCH_CAP = "20000"


def add_account(pbt: Pbt, *, auth: bool = True, enable: bool = False, cap: str = "1000") -> None:
    out = pbt(
        "connectors", "add", "fake", "--account", "main", "--env", "sandbox",
        "--fields-file", "-", "--json", input=CREDENTIALS,
    )  # fmt: skip
    assert out.code == 0, out.stdout + out.stderr
    if auth:
        assert pbt("connectors", "auth", "fake:main", "--json").code == 0
    if enable:
        flags = ("--max-order-value", cap, "--caps-currency", "USDT", "--json")
        assert pbt("connectors", "enable", "fake:main", *flags).code == 0


def live(pbt: Pbt, *extra: str, send: bool = False) -> Out:
    args = [
        "live", "run", "--connector", "fake:main", "--alpha", "sample_momentum",
        "--dataset", "sample_panel", "--json", *extra,
    ]  # fmt: skip
    if send:
        args.append("--live")
    return pbt(*args)


def data_of(out: Out) -> dict[str, Any]:
    document = json.loads(out.stdout)
    assert out.code == 0, out.stdout + out.stderr
    assert document["ok"] is True
    return document["data"]


def refused_run(out: Out, exit_code: int) -> dict[str, Any]:
    """A run that reached the service and reported a submit failure in ``errors``."""
    document = json.loads(out.stdout)
    assert out.code == exit_code, out.stdout + out.stderr
    assert document["ok"] is True and document["schema"] == "vt.live.run.v1"
    return document["data"]


def failed(out: Out, code: str) -> dict[str, Any]:
    document = json.loads(out.stdout)
    assert document["ok"] is False, out.stdout + out.stderr
    assert document["error"]["code"] == code, document
    return document["error"]


def fake_orders(home: Path, connector: str = "fake", account: str = "main") -> dict[str, Any]:
    path = home / "connectors" / f"{connector}-{account}.fake.json"
    return json.loads(path.read_text(encoding="utf-8"))


def audit_rows(home: Path, connector: str = "fake", account: str = "main") -> list[dict[str, Any]]:
    path = home / "connectors" / f"{connector}-{account}.orders.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


#: Trading ends at 06:00 in Vietnam, before the daily bar of a market that never closes, 00:00 UTC.
EARLY = """\
schema: vt.exec.profile.v1
id: early
version: 1.0.0
title: Early
summary: Hours that no daily bar fits.
algorithm: {name: even-steps, version: "1", options: {}}
timing:
  hours: {timezone: Asia/Ho_Chi_Minh, days: [mon, tue, wed, thu, fri], sessions: ["01:00-06:00"]}
  window: 10m
  pace: 1m
  latest_end: {after: 30m, before_close: 10m}
  pauses: none
  at_end: cancel
  last_order_before: none
price: {first: passive, rest_for: 1m, cross_when_behind: none}
size: {largest_slice: {share_of_order: 1, value: none}, volume_share: none}
data: {max_quote_age: 5s}
"""


def test_a_run_by_a_profile_whose_hours_no_bar_fits_is_refused(ready: Pbt, home: Path) -> None:
    """Spec 44 section 15: refused again when a ``live run`` starts."""
    assert ready("data", "sample", "--symbols", "2", "--bars", "20", "--interval", "1d").code == 0
    add_account(ready, enable=True, cap=TOUCH_CAP)
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    store.publish(settings, store.LOCAL, EARLY.encode(), source={"kind": "file"})
    with installed(EvenSteps()):
        profile_choice.pick(settings, "fake:main", "local/early", NOW)
        error = failed(live(ready, "--max-order-value", "1000"), "EXEC_PROFILE_BAR")
    assert error["details"]["bar"] == {
        "interval": "1d",
        "closes": "07:00",
        "trading_ends": "05:50",
        "timezone": "Asia/Ho_Chi_Minh",
    }
    assert fake_orders(home)["orders"] == {} and audit_rows(home) == []


# -- the dry run ----------------------------------------------------------------------------------


def test_a_dry_run_reports_every_key_and_sends_nothing(ready: Pbt, home: Path) -> None:
    add_account(ready, enable=True, cap=TOUCH_CAP)
    out = live(ready, "--max-order-value", "1000")
    data = data_of(out)
    assert set(data) == KEYS
    assert data["dry_run"] is True
    assert data["bar"].endswith("Z") and data["at"].endswith("Z")
    assert data["account"] == "fake:main" and data["alpha"] == "sample_momentum"
    assert data["limits"]["max_order_value"] == 1000.0
    assert data["limits"]["max_orders_per_bar"] == 50
    assert data["limits"]["environment"] == "SANDBOX"
    assert data["orders"] and all(row["would_submit"] for row in data["orders"])
    assert all(all(check["ok"] for check in row["checks"]) for row in data["orders"])
    assert all(row["reference_price"] and row["order_value"] for row in data["orders"])
    assert all(row["duplicate"] is None for row in data["orders"])
    assert all(row["dry_run"] is True for row in data["orders"])
    assert MARKER not in out.stdout and MARKER not in out.stderr
    assert not fake_orders(home)["orders"]
    rows = audit_rows(home)
    assert rows and all(row["sent"] is False and row["dry_run"] is True for row in rows)
    assert MARKER not in json.dumps(rows)


def test_the_connector_account_is_the_seed_not_a_cash_flag(ready: Pbt) -> None:
    """The BTC sell can only come from the connector's 0.5 BTC; --cash has no holdings."""
    add_account(ready, enable=True)
    data = data_of(live(ready, "--max-order-value", "100000000"))
    btc = [row for row in data["intents"] if row["symbol"] == "BTCUSDT"]
    assert btc and btc[0]["delta_qty"] == -0.5
    assert btc[0]["reason"] == "REBALANCE"
    accepted = {(row["symbol"], row["side"]) for row in data["accepted"]}
    assert ("BTCUSDT", "SELL") in accepted


def test_the_flag_is_required_finite_and_positive(ready: Pbt) -> None:
    add_account(ready, enable=True)
    for value in (None, "0", "-1", "inf", "-inf", "nan"):
        extra = () if value is None else ("--max-order-value", value)
        error = failed(live(ready, *extra), "CONFIG_ERROR")
        assert "--max-order-value" in error["message"]


# -- the clock and the decision bar ---------------------------------------------------------------


def test_a_two_year_old_dataset_is_refused_at_the_default_bar(
    ready: Pbt, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The default (newest) bar is not exempt: age is measured against the clock."""
    add_account(ready, enable=True)
    monkeypatch.setattr(live_service, "utc_now", lambda: datetime.now(UTC))
    error = failed(live(ready, "--max-order-value", "1000"), "CONFIG_ERROR")
    assert "older than now" in error["message"]
    assert "more than 2 x 60m" in error["message"]
    assert not fake_orders(home)["orders"]
    assert not audit_rows(home)


def test_a_bar_older_than_two_intervals_is_refused(ready: Pbt) -> None:
    add_account(ready, enable=True)
    error = failed(
        live(ready, "--max-order-value", "1000", "--bar", "2024-01-01T01:00:00Z"),
        "CONFIG_ERROR",
    )
    assert "more than 2 x 60m" in error["message"]


def test_a_bar_that_is_not_a_bar_end_is_refused(ready: Pbt) -> None:
    add_account(ready, enable=True)
    error = failed(
        live(ready, "--max-order-value", "1000", "--bar", "2024-01-10T23:30:00Z"),
        "CONFIG_ERROR",
    )
    assert "not a bar end" in error["message"]


# -- the Rust limits ------------------------------------------------------------------------------


def test_max_orders_per_bar_is_the_rust_limit(ready: Pbt) -> None:
    add_account(ready, enable=True)
    data = data_of(live(ready, "--max-order-value", "100000000", "--max-orders-per-bar", "1"))
    assert len(data["intents"]) == 1
    # The signal path itself has both intents: the cap came from the Rust simulator.
    signal = data_of(
        ready(
            "signal", "-a", "sample_momentum", "-d", "sample_panel",
            "--cash", "100000", "--holdings", "-", "--json",
            input="BTCUSDT,0.5,30000\nETHUSDT,2,1900\n",
        )
    )  # fmt: skip
    assert len(signal["intents"]) == 2


def test_max_order_value_reduces_an_intent(ready: Pbt, home: Path) -> None:
    add_account(ready, enable=True)
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    uncapped = paper.signal_bar(
        settings,
        alpha="sample_momentum",
        dataset="sample_panel",
        cash=100_000.0,
        holdings={"BTCUSDT": (0.5, 30_000.0), "ETHUSDT": (2.0, 1_900.0)},
        max_order_value=1e9,
        max_orders_per_bar=50,
    )
    data = data_of(live(ready, "--max-order-value", "1000"))
    closes = uncapped.closes
    assert data["intents"]
    for row in data["intents"]:
        value = abs(row["delta_qty"]) * closes[row["symbol"]]
        assert value <= 1000.0 * 1.000001, (row, value)


# -- the reference price and the cap --------------------------------------------------------------


def test_the_account_cap_uses_the_touch_not_the_decision_close(ready: Pbt, home: Path) -> None:
    """The sample close is ~139; the fake's BTCUSDT touch is 30999.95 / 31000.05.

    The run sizes and passes the close, but the service values the order at the touch, so the
    BTCUSDT sell of 0.5 is worth 15499.975, above the account cap of 500, and is not sent. That cap
    is the smaller one: a refusal by it stops the run, and no order is cut.
    """
    add_account(ready, enable=True, cap="500")
    run = refused_run(live(ready, "--max-order-value", "1000", send=True), 1)
    intent = next(row for row in run["intents"] if row["symbol"] == "BTCUSDT")
    assert Decimal(intent["reference_price"]) < Decimal("1000")
    assert intent["delta_qty"] == -0.5
    btc = next(row for row in audit_rows(home) if row["request"]["symbol"] == "BTCUSDT")
    assert btc["sent"] is False
    assert btc["error"]["code"] == "ORDER_CONSTRAINT"
    assert btc["risk"]["order_value"] == "15499.975"
    assert (btc["risk"]["price"], btc["risk"]["price_source"]) == ("30999.95", "bid")
    error = next(row for row in run["errors"] if row["client_order_id"] == btc["client_order_id"])
    assert error["details"]["guard"] == "order_value"
    assert "15499.975" in error["message"]
    assert error["details"]["problems"][0]["of"] == "account"
    assert all("status" not in row for row in run["rejected"])  # refused before the hand-over
    assert all(order["symbol"] != "BTCUSDT" for order in fake_orders(home)["orders"].values())


def test_the_reference_price_comes_from_the_requested_bar(ready: Pbt, home: Path) -> None:
    """An explicit bar uses that bar's close, not the newest dataset close."""
    add_account(ready, enable=True)
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    chosen = datetime(2024, 1, 10, 23, 0, tzinfo=UTC)
    expected = paper.signal_bar(
        settings,
        alpha="sample_momentum",
        dataset="sample_panel",
        cash=100_000.0,
        holdings={"BTCUSDT": (0.5, 30_000.0), "ETHUSDT": (2.0, 1_900.0)},
        bar=chosen,
        max_order_value=1e9,
        max_orders_per_bar=50,
    )
    data = data_of(live(ready, "--max-order-value", "1000", "--bar", "2024-01-10T23:00:00Z"))
    assert data["bar"] == "2024-01-10T23:00:00Z"
    assert data["intents"]
    for row in data["intents"]:
        assert Decimal(row["reference_price"]) == Decimal(str(expected.closes[row["symbol"]]))


def told(run: dict[str, Any]) -> list[tuple[str, str, str, str, Any]]:
    """What a run says of each order: the same words in a dry run and in a real one."""
    return [
        (row["symbol"], row["qty"], row["order_value"], row["trusted_price"], row["reduced"])
        for row in run["orders"]
    ]


def ten_thousand(home: Path, monkeypatch: pytest.MonkeyPatch, bid: str) -> None:
    """A dataset ``feed`` of BTCUSDT that closes at 10,000.00, an alpha that sells, and this bid."""
    (home / "alphas" / "seller.py").write_text(
        "from vector_trading import register_alpha\n\n\n"
        '@register_alpha(name="seller", description="Sells", lookback=1)\n'
        "def seller(df):\n"
        '    return (df["close"] > 0) * 0.01\n',
        encoding="utf-8",
    )
    ends = [NOW - timedelta(hours=1 + n) for n in range(3, -1, -1)]
    names = ["datetime", "symbol", "open", "high", "low", "close", "volume"]
    rows = [(end, "BTCUSDT", 1e4, 1e4, 1e4, 1e4, 10.0) for end in ends]
    frame = pl.DataFrame(rows, schema=names, orient="row")
    frame = frame.with_columns(pl.col("datetime").cast(pl.Datetime("ns", "UTC")))
    data_dir = load_settings({"VT_HOME": str(home)}).ensure().data_dir
    data_service.write_parquet_atomic(frame, data_dir / "feed.parquet")
    marks = {"BTCUSDT": Decimal(bid) + Decimal("0.05"), "ETHUSDT": Decimal("2000")}
    monkeypatch.setattr(fake, "_MARK_PRICES", marks)


@pytest.mark.parametrize("send", [False, True], ids=["dry", "live"])
def test_the_max_order_value_of_a_run_holds_at_the_price_of_the_venue(
    ready: Pbt, home: Path, monkeypatch: pytest.MonkeyPatch, send: bool
) -> None:
    """SELL MARKET 0.001 with a close of 10,000.00 and ``--max-order-value 10``. At the bid 9,990.00 it
    is worth 10.00 and goes out. At 10,010.00 it is worth 10.01, and the step of the fake is the whole
    order, so nothing fits: the row names the cap that refused, and that is no error."""
    add_account(ready, enable=True, cap=TOUCH_CAP)
    options = ("--alpha", "seller", "--dataset", "feed", "--max-order-value", "10")
    ten_thousand(home, monkeypatch, "10010.00")
    run = data_of(live(ready, *options, send=send))
    assert (run["orders"], run["errors"]) == ([], [])
    (row,) = run["rejected"]
    assert (row["symbol"], row["delta_qty"], row["status"]) == ("BTCUSDT", -0.001, "rejected")
    first = row["problems"][0]
    assert {key: first[key] for key in ("field", "of", "price", "value")} == {
        "field": "max_order_value",
        "of": "run",
        "price": "10010.00",
        "value": "10.01000",
    }
    assert fake_orders(home)["orders"] == {}
    ten_thousand(home, monkeypatch, "9990.00")
    run = data_of(live(ready, *options, send=send))
    assert (run["rejected"], run["errors"]) == ([], [])
    (row,) = run["orders"]
    assert (row["qty"], Decimal(row["order_value"]), row["reduced"]) == ("0.001", 10, None)
    assert Decimal(row["trusted_price"]) == 10_000
    assert len(fake_orders(home)["orders"]) == send


def test_a_run_cuts_an_order_above_its_cap_the_same_dry_and_live(ready: Pbt, home: Path) -> None:
    """BTCUSDT at the bid 30999.95 with a step of 0.001: three steps are worth 92.99985."""
    add_account(ready, enable=True, cap=TOUCH_CAP)
    dry = data_of(live(ready, "--max-order-value", "100"))
    real = data_of(live(ready, "--max-order-value", "100", send=True))
    assert told(dry) == told(real)
    btc = next(row for row in real["orders"] if row["symbol"] == "BTCUSDT")
    assert (btc["qty"], btc["order_value"], btc["trusted_price"]) == (
        "0.003",
        "92.99985",
        "30999.95",
    )
    asked = next(row for row in real["intents"] if row["symbol"] == "BTCUSDT")["delta_qty"]
    assert btc["reduced"] == {
        "code": "ORDER_REDUCED",
        "asked_qty": str(abs(asked)),
        "trusted_price": "30999.95",
    }
    assert all(Decimal(row["order_value"]) <= 100 for row in real["orders"])
    assert dry["rejected"] == real["rejected"] and real["errors"] == []
    book = fake_orders(home)["orders"]
    assert {(row["client_order_id"], row["qty"]) for row in real["orders"]} == {
        (key, order["qty"]) for key, order in book.items()
    }
    rows = [row for row in audit_rows(home) if row["client_order_id"] == btc["client_order_id"]]
    assert [(row["dry_run"], row["sent"]) for row in rows] == [
        (True, False), (True, False), (False, False), (False, True),
    ]  # fmt: skip


def test_a_second_run_with_a_cut_order_sends_nothing_more(ready: Pbt, home: Path) -> None:
    add_account(ready, enable=True, cap=TOUCH_CAP)
    first = data_of(live(ready, "--max-order-value", "100", send=True))
    second = data_of(live(ready, "--max-order-value", "100", send=True))
    assert told(first) == told(second)
    assert second["orders"] and all(row["duplicate"] is True for row in second["orders"])
    assert set(fake_orders(home)["orders"]) == {row["client_order_id"] for row in first["orders"]}


# -- parity with the signal path ------------------------------------------------------------------


def test_signal_and_dry_run_agree_on_weights_and_quantities(ready: Pbt, home: Path) -> None:
    """A non-binding cap isolates the seed/weights parity from the Rust order reduction.

    The same cap's reduction is proved by ``test_max_order_value_reduces_an_intent``.
    """
    add_account(ready, enable=True)
    snapshot = data_of(ready("connectors", "account", "fake:main", "--json"))
    holdings = {
        position["symbol"]: (float(position["qty"]), float(position["avg_price"]))
        for position in snapshot["positions"]
    }
    held_text = "".join(
        f"{position['symbol']},{position['qty']},{position['avg_price']}\n"
        for position in snapshot["positions"]
    )
    signal = data_of(
        ready(
            "signal", "-a", "sample_momentum", "-d", "sample_panel",
            "--cash", snapshot["cash"], "--holdings", "-", "--json", input=held_text,
        )
    )  # fmt: skip
    run = data_of(live(ready, "--max-order-value", "100000000"))

    # Same inputs through the service the command calls: the live target weights.
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    seeded = paper.signal_bar(
        settings,
        alpha="sample_momentum",
        dataset="sample_panel",
        cash=float(snapshot["cash"]),
        holdings=holdings,
        max_order_value=1e9,
        max_orders_per_bar=50,
    )
    assert [(row["symbol"], row["target_weight"]) for row in seeded.targets] == [
        (row["symbol"], row["target_weight"]) for row in signal["targets"]
    ]
    assert [(row["symbol"], row["delta_qty"]) for row in run["intents"]] == [
        (row["symbol"], row["delta_qty"]) for row in signal["intents"]
    ]
    assert all(
        Decimal(row["reference_price"]) == Decimal(str(seeded.closes[row["symbol"]]))
        for row in run["intents"]
    )
    by_id = {row["client_order_id"]: row for row in run["intents"]}
    for order in run["accepted"]:
        assert Decimal(order["qty"]) == Decimal(
            str(abs(by_id[order["client_order_id"]]["delta_qty"]))
        )


# -- idempotency ----------------------------------------------------------------------------------


def test_live_run_sends_market_orders_valued_at_the_close(ready: Pbt, home: Path) -> None:
    """LIV-R23: the LIMIT price of a live session is not for ``live run``: a dry run and a real one keep
    their MARKET orders, on a demo account too."""
    add_account(ready, enable=True, cap=TOUCH_CAP)
    for send in (False, True):
        data = data_of(live(ready, "--max-order-value", "1000", send=send))
        assert data["orders"] and data["errors"] == []
        for order in (*data["accepted"], *data["orders"]):
            assert (order["type"], order["limit_price"]) == ("MARKET", None)
        assert all(Decimal(order["reference_price"]) > 0 for order in data["orders"])
    kept = fake_orders(home)["orders"]
    assert {row["type"] for row in (kept.values() if isinstance(kept, dict) else kept)} == {
        "MARKET"
    }


def test_a_second_live_run_reports_duplicate_and_does_not_grow_the_book(
    ready: Pbt, home: Path
) -> None:
    add_account(ready, enable=True, cap=TOUCH_CAP)
    first = data_of(live(ready, "--max-order-value", "1000", send=True))
    second = data_of(live(ready, "--max-order-value", "1000", send=True))
    assert first["orders"] and second["orders"]
    assert [row["client_order_id"] for row in first["orders"]] == [
        row["client_order_id"] for row in second["orders"]
    ]
    assert all(row["duplicate"] is False for row in first["orders"])
    assert all(row["duplicate"] is True for row in second["orders"])
    assert all(row["status"] == "FILLED" for row in second["orders"])
    assert set(fake_orders(home)["orders"]) == {row["client_order_id"] for row in first["orders"]}


def test_a_client_order_id_names_connector_account_bar_symbol_and_index(
    ready: Pbt, home: Path
) -> None:
    add_account(ready, enable=True)
    first = data_of(live(ready, "--max-order-value", "100000000"))
    second = data_of(live(ready, "--max-order-value", "100000000"))
    assert [row["client_order_id"] for row in first["intents"]] == [
        row["client_order_id"] for row in second["intents"]
    ]
    epoch = int(datetime.fromisoformat(first["bar"].replace("Z", "+00:00")).timestamp())
    for index, row in enumerate(first["intents"], start=1):
        assert row["client_order_id"] == f"fake-main-{epoch}-{row['symbol']}-{index}"


# -- refusals -------------------------------------------------------------------------------------


def test_a_missing_account_is_refused(ready: Pbt) -> None:
    failed(live(ready, "--max-order-value", "1000"), "CONNECTOR_CONFIG")


def test_an_unauthenticated_account_is_refused(ready: Pbt) -> None:
    add_account(ready, auth=False, enable=True)
    failed(live(ready, "--max-order-value", "1000"), "CONNECTOR_AUTH_REQUIRED")


def test_the_halt_file_is_decided_by_the_service(ready: Pbt, home: Path) -> None:
    add_account(ready, enable=True)
    assert ready("connectors", "halt", "fake:main", "--json").code == 0
    dry = data_of(live(ready, "--max-order-value", "1000"))
    assert dry["orders"] and not any(row["would_submit"] for row in dry["orders"])
    halt = next(
        check for row in dry["orders"] for check in row["checks"] if check["name"] == "halt"
    )
    assert halt["ok"] is False and "halt" in halt["detail"]

    run = refused_run(live(ready, "--max-order-value", "1000", send=True), 1)
    assert [error["code"] for error in run["errors"]] == ["CONNECTOR_HALTED"]
    assert run["errors"][0]["details"]["reason"] == "halt"
    assert run["orders"] == []
    assert not fake_orders(home)["orders"]
    rows = audit_rows(home)
    assert [row["dry_run"] for row in rows] == [True, False]
    assert all(row["sent"] is False for row in rows)
    assert rows[1]["error"]["code"] == "CONNECTOR_HALTED"


def test_the_missing_account_cap_is_decided_by_the_service(ready: Pbt, home: Path) -> None:
    add_account(ready, enable=False)
    dry = data_of(live(ready, "--max-order-value", "1000"))
    assert dry["limits"]["account_max_order_value"] is None
    assert dry["orders"] and not any(row["would_submit"] for row in dry["orders"])
    cap = next(
        check
        for row in dry["orders"]
        for check in row["checks"]
        if check["name"] == "max_order_value"
    )
    assert cap["ok"] is False

    run = refused_run(live(ready, "--max-order-value", "1000", send=True), 1)
    error = run["errors"][0]
    assert error["code"] == "CONNECTOR_CONFIG"
    assert error["details"]["field"] == "max_order_value"
    assert not fake_orders(home)["orders"]


def test_a_live_account_without_live_enabled_is_decided_by_the_service(
    ready: Pbt, home: Path
) -> None:
    out = ready(
        "connectors", "add", "fake", "--account", "live", "--env", "live",
        "--fields-file", "-", "--json", input=CREDENTIALS,
    )  # fmt: skip
    assert out.code == 0, out.stdout + out.stderr
    assert ready("connectors", "auth", "fake:live", "--json").code == 0
    run = refused_run(
        ready(
            "live", "run", "--connector", "fake:live", "--alpha", "sample_momentum",
            "--dataset", "sample_panel", "--max-order-value", "1000", "--live", "--json",
        ),
        1,
    )  # fmt: skip
    error = run["errors"][0]
    assert error["code"] == "CONNECTOR_CONFIG"
    assert error["details"].get("guard") == "live_enabled" or (
        error["details"].get("field") == "live_enabled"
    )
    assert not fake_orders(home, "fake", "live")["orders"]


def test_a_symbol_absent_from_instruments_is_rejected_not_sent(pbt: Pbt, home: Path) -> None:
    shutil.copy(ALPHAS / "sample_momentum.py", home / "alphas" / "sample_momentum.py")
    assert pbt("data", "sample", "--symbols", "5", "--bars", BARS).code == 0
    add_account(pbt, enable=True)
    data = data_of(pbt(
        "live", "run", "--connector", "fake:main", "--alpha", "sample_momentum",
        "--dataset", "sample_panel", "--max-order-value", "100000000", "--json",
    ))  # fmt: skip
    absent = {
        row["symbol"]
        for row in data["rejected"]
        if any("is not listed by connector" in item["message"] for item in row["problems"])
    }
    assert absent and absent <= {"SOLUSDT", "BNBUSDT", "XRPUSDT"}
    assert all(row["symbol"] not in absent for row in data["accepted"])
    assert not [row for row in data["orders"] if row["symbol"] in absent]
