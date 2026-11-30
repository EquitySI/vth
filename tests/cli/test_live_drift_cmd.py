"""``vth live drift`` (issue 250): read-only, end to end on the fake connector's real audit rows."""

import hashlib
import json
import os
import shutil
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from vector_trading.services import live as live_service
from vector_trading.services import paper

ALPHAS = Path(__file__).resolve().parents[2] / "alphas"
CREDENTIALS = json.dumps({"api_key": "key-drift-0123456789", "api_secret": "s3cr3t-drift-77"})
NOW = datetime(2024, 1, 11, 1, 0, tzinfo=UTC)

Pbt = Callable[..., Any]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch, home: Path) -> None:
    for name in list(os.environ):
        if name.startswith("VT_CONNECTORS") or name in ("VT_CANCEL_FILE", "VT_BOT_ID"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("VT_HOME", str(home))
    monkeypatch.setattr(live_service, "utc_now", lambda: NOW)


@pytest.fixture
def traded(pbt: Pbt, home: Path) -> dict[str, Any]:
    """A real ``live run --live`` on the fake sandbox account, plus its bars in paper state."""
    shutil.copy(ALPHAS / "sample_momentum.py", home / "alphas" / "sample_momentum.py")
    assert pbt("data", "sample", "--symbols", "2", "--bars", "240").code == 0
    steps = [
        (("connectors", "add", "fake", "--account", "main", "--env", "sandbox",
          "--fields-file", "-", "--json"), CREDENTIALS),
        (("connectors", "auth", "fake:main", "--json"), None),
        (("connectors", "enable", "fake:main", "--max-order-value", "20000",
          "--caps-currency", "USDT", "--json"), None),
    ]  # fmt: skip
    for args, stdin in steps:
        out = pbt(*args, input=stdin)
        assert out.code == 0, out.stdout + out.stderr
    out = pbt(
        "live", "run", "--connector", "fake:main", "--alpha", "sample_momentum",
        "--dataset", "sample_panel", "--max-order-value", "1000", "--live", "--json",
    )  # fmt: skip
    run = json.loads(out.stdout)["data"]
    assert run["orders"], out.stdout
    with paper.connect(home / "data" / "paper.sqlite3") as conn:
        conn.executemany(
            "INSERT INTO bars VALUES (?,?,?,?,?,?,?)",
            [
                (run["bar"], row["symbol"], 0, 0, 0, float(row["reference_price"]), 0)
                for row in run["intents"]
            ],
        )
    return run


def digest(home: Path) -> dict[str, str]:
    stores = [*sorted((home / "connectors").rglob("*")), home / "data" / "paper.sqlite3"]
    return {
        str(p.relative_to(home)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in stores
        if p.is_file()
    }


def drift(pbt: Pbt, *args: str) -> dict[str, Any]:
    out = pbt("live", "drift", "fake:main", "--json", *args)
    document = json.loads(out.stdout)
    assert out.code == 0 and document["ok"] is True, out.stdout + out.stderr
    assert document["schema"] == "vt.live.drift.v1"
    return document["data"]


def test_drift_measures_the_real_run_against_the_decision_close(
    pbt: Pbt, home: Path, traded: dict[str, Any]
) -> None:
    before = digest(home)
    data = drift(pbt)
    assert digest(home) == before
    sent = {row["client_order_id"]: row for row in traded["orders"]}
    rows = {row["client_order_id"]: row for row in data["orders"]}
    assert set(rows) == set(sent)
    for order_id, row in rows.items():
        assert row["sent"] is True
        assert row["bar"] == traded["bar"]
        assert row["decision_source"] == "paper_bar"
        assert Decimal(row["decision_price"]) == Decimal(
            str(float(sent[order_id]["reference_price"]))
        )
        decision = Decimal(row["decision_price"])
        arrival = Decimal(row["arrival_price"])
        sign = 1 if row["side"] == "BUY" else -1
        expected = float(round(sign * (arrival - decision) / decision * 10_000, 4))
        assert row["arrival_slippage_bps"] == expected
        assert row["latency_ms"] is not None
    assert data["outcomes"]["sent"] == len(sent)
    assert data["fills"]["reason"] == "unknown: fills not stored"
    assert data["fills"]["fill_rate"] is None


def test_the_text_says_unknown_for_every_fill_metric(pbt: Pbt, traded: dict[str, Any]) -> None:
    out = pbt("live", "drift", "fake:main")
    assert out.code == 0, out.stderr
    for label in ("implementation shortfall", "fill rate", "fee delta", "tracking error"):
        line = next(x for x in out.stdout.splitlines() if label in x)
        assert "unknown: fills not stored" in line


def test_an_account_with_no_orders_is_unknown_and_creates_nothing(pbt: Pbt, home: Path) -> None:
    data = drift(pbt)
    assert data["alert"]["state"] == "unknown"
    assert not (home / "connectors").exists()
    assert not (home / "data" / "paper.sqlite3").exists()


def test_db_names_a_file_only_on_a_typed_terminal_command(pbt: Pbt, home: Path) -> None:
    """In process (no terminal, not in argv) the file is refused before it is opened."""
    target = home / "other.sqlite3"
    out = pbt("live", "drift", "fake:main", "--db", str(target), "--json")
    document = json.loads(out.stdout)
    assert document["ok"] is False
    assert "--db names a file only" in document["error"]["message"]
    assert not target.exists()


def test_bad_options_are_config_errors(pbt: Pbt) -> None:
    for extra in (("--threshold-bps", "-1"), ("--limit", "0"), ("--since", "yesterday")):
        out = pbt("live", "drift", "fake:main", "--json", *extra)
        assert out.code != 0
        assert json.loads(out.stdout)["ok"] is False
