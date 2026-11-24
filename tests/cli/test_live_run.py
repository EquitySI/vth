"""``pbt live run`` (Spec 33 D12): one shot, the Rust limits, the guard and idempotency."""

import json
import os
import shutil
from collections.abc import Callable
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from vector_trading.services import paper
from vector_trading.services.settings import load_settings

ALPHAS = Path(__file__).resolve().parents[2] / "alphas"
BARS = "240"
MARKER = "MARKER-live-s3cr3t-91c2"
CREDENTIALS = json.dumps({"api_key": "key-live-0123456789", "api_secret": MARKER})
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
}

Out = Any
Pbt = Callable[..., Out]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch, home: Path) -> None:
    """The fake keeps its order book under ``$VT_HOME``; the CLI home must be the same one."""
    for name in list(os.environ):
        if name.startswith("VT_CONNECTORS") or name == "VT_CANCEL_FILE":
            monkeypatch.delenv(name)
    monkeypatch.setenv("VT_HOME", str(home))


@pytest.fixture
def ready(pbt: Pbt, home: Path) -> Pbt:
    shutil.copy(ALPHAS / "sample_momentum.py", home / "alphas" / "sample_momentum.py")
    assert pbt("data", "sample", "--symbols", "2", "--bars", BARS).code == 0
    return pbt


def add_account(pbt: Pbt, *, auth: bool = True, enable: bool = False) -> None:
    out = pbt(
        "connectors", "add", "fake", "--account", "main", "--env", "sandbox",
        "--fields-file", "-", "--json", input=CREDENTIALS,
    )  # fmt: skip
    assert out.code == 0, out.stdout + out.stderr
    if auth:
        assert pbt("connectors", "auth", "fake:main", "--json").code == 0
    if enable:
        assert (
            pbt("connectors", "enable", "fake:main", "--max-order-value", "1000", "--json").code
            == 0
        )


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


def failed(out: Out, code: str) -> dict[str, Any]:
    document = json.loads(out.stdout)
    assert document["ok"] is False, out.stdout + out.stderr
    assert document["error"]["code"] == code, document
    return document["error"]


def fake_orders(home: Path) -> dict[str, Any]:
    return json.loads((home / "connectors" / "fake-main.fake.json").read_text(encoding="utf-8"))


# -- the dry run ----------------------------------------------------------------------------------


def test_a_dry_run_reports_every_key_and_sends_nothing(ready: Pbt, home: Path) -> None:
    add_account(ready, enable=True)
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
    assert all(row["duplicate"] is None for row in data["orders"])
    assert all(row["dry_run"] is True for row in data["orders"])
    assert MARKER not in out.stdout and MARKER not in out.stderr
    assert not fake_orders(home)["orders"]
    audit = (home / "connectors" / "fake-main.orders.jsonl").read_text(encoding="utf-8")
    rows = [json.loads(line) for line in audit.splitlines()]
    assert rows and all(row["sent"] is False and row["dry_run"] is True for row in rows)
    assert MARKER not in audit


def test_the_connector_account_is_the_seed_not_a_cash_flag(ready: Pbt) -> None:
    """The BTC sell can only come from the connector's 0.5 BTC; --cash has no holdings."""
    add_account(ready, enable=True)
    data = data_of(live(ready, "--max-order-value", "100000000"))
    btc = [row for row in data["intents"] if row["symbol"] == "BTCUSDT"]
    assert btc and btc[0]["delta_qty"] == -0.5
    assert btc[0]["reason"] == "REBALANCE"
    accepted = {(row["symbol"], row["side"]) for row in data["accepted"]}
    assert ("BTCUSDT", "SELL") in accepted


def test_the_flag_is_required_and_zero_is_refused(ready: Pbt) -> None:
    add_account(ready, enable=True)
    error = failed(live(ready), "CONFIG_ERROR")
    assert "--max-order-value" in error["message"]
    error = failed(live(ready, "--max-order-value", "0"), "CONFIG_ERROR")
    assert "--max-order-value" in error["message"]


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
    by_id = {row["client_order_id"]: row for row in run["intents"]}
    for order in run["accepted"]:
        assert Decimal(order["qty"]) == Decimal(
            str(abs(by_id[order["client_order_id"]]["delta_qty"]))
        )


# -- idempotency ----------------------------------------------------------------------------------


def test_a_second_live_run_reports_duplicate_and_does_not_grow_the_book(
    ready: Pbt, home: Path
) -> None:
    add_account(ready, enable=True)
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


def test_a_halt_file_refuses_even_a_dry_run(ready: Pbt) -> None:
    add_account(ready, enable=True)
    assert ready("connectors", "halt", "fake:main", "--json").code == 0
    error = failed(live(ready, "--max-order-value", "1000"), "CONNECTOR_HALTED")
    assert error["details"]["reason"] == "halt"


def test_live_without_a_cap_is_refused_but_the_dry_run_works(ready: Pbt) -> None:
    add_account(ready, enable=False)
    data = data_of(live(ready, "--max-order-value", "1000"))
    assert data["limits"]["account_max_order_value"] is None
    error = failed(live(ready, "--max-order-value", "1000", send=True), "CONNECTOR_CONFIG")
    assert error["details"]["field"] == "max_order_value"


def test_a_live_account_without_live_enabled_is_refused(ready: Pbt) -> None:
    out = ready(
        "connectors", "add", "fake", "--account", "live", "--env", "live",
        "--fields-file", "-", "--json", input=CREDENTIALS,
    )  # fmt: skip
    assert out.code == 0, out.stdout + out.stderr
    assert ready("connectors", "auth", "fake:live", "--json").code == 0
    error = failed(
        ready(
            "live", "run", "--connector", "fake:live", "--alpha", "sample_momentum",
            "--dataset", "sample_panel", "--max-order-value", "1000", "--live", "--json",
        ),
        "CONNECTOR_CONFIG",
    )  # fmt: skip
    assert error["details"]["field"] == "live_enabled"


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
