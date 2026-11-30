"""``vth live run`` repeats a bar's ids: a stored answer never places an extra order (CAP-02).

The fake keeps its order book under ``$VT_HOME``; each test reads it to count the orders the venue
holds. A repeat of a bar is answered from the audit's stored acknowledgement, with no venue call.
"""

import json
import os
import shutil
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from vector_trading.services import live as live_service

ALPHAS = Path(__file__).resolve().parents[2] / "alphas"
CREDENTIALS = json.dumps({"api_key": "key-live-0123456789", "api_secret": "secret-live-0123456789"})
#: The sample panel's newest bar is 2024-01-11T00:00Z; one interval later is still current.
NOW = datetime(2024, 1, 11, 1, 0, tzinfo=UTC)

Pbt = Callable[..., Any]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch, home: Path) -> None:
    for name in list(os.environ):
        if name.startswith("VT_CONNECTORS") or name == "VT_CANCEL_FILE":
            monkeypatch.delenv(name)
    monkeypatch.setenv("VT_HOME", str(home))
    monkeypatch.setattr(live_service, "utc_now", lambda: NOW)


@pytest.fixture
def ready(pbt: Pbt, home: Path) -> Pbt:
    shutil.copy(ALPHAS / "sample_momentum.py", home / "alphas" / "sample_momentum.py")
    assert pbt("data", "sample", "--symbols", "2", "--bars", "240").code == 0
    out = pbt(
        "connectors", "add", "fake", "--account", "main", "--env", "sandbox",
        "--fields-file", "-", "--json", input=CREDENTIALS,
    )  # fmt: skip
    assert out.code == 0, out.stdout + out.stderr
    assert pbt("connectors", "auth", "fake:main", "--json").code == 0
    enable = (
        "connectors", "enable", "fake:main", "--max-order-value", "20000",
        "--caps-currency", "USDT", "--json",
    )  # fmt: skip
    assert pbt(*enable).code == 0
    return pbt


def live(pbt: Pbt) -> dict[str, Any]:
    out = pbt(
        "live", "run", "--connector", "fake:main", "--alpha", "sample_momentum",
        "--dataset", "sample_panel", "--max-order-value", "1000", "--json", "--live",
    )  # fmt: skip
    document = json.loads(out.stdout)
    assert document["ok"] is True, out.stdout + out.stderr
    data: dict[str, Any] = document["data"]
    return data


def booked(home: Path) -> dict[str, Any]:
    path = home / "connectors" / "fake-main.fake.json"
    orders: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))["orders"]
    return orders


def audit_path(home: Path) -> Path:
    return home / "connectors" / "fake-main.orders.jsonl"


def test_a_repeat_on_a_stored_new_answer_places_no_extra_order(ready: Pbt, home: Path) -> None:
    """The stored answer says NEW and the venue says FILLED: the repeat reports, never sends."""
    first = live(ready)
    assert first["orders"] and all(row["duplicate"] is False for row in first["orders"])
    venue_before = booked(home)
    assert {state["status"] for state in venue_before.values()} == {"FILLED"}
    rows = [json.loads(line) for line in audit_path(home).read_text().splitlines()]
    for row in rows:
        if row.get("result"):
            row["result"]["status"] = "NEW"  # an acknowledgement taken before the fill
    audit_path(home).write_text("".join(json.dumps(row) + "\n" for row in rows))
    second = live(ready)
    assert [row["client_order_id"] for row in second["orders"]] == [
        row["client_order_id"] for row in first["orders"]
    ]
    assert all(row["duplicate"] is True for row in second["orders"])
    assert all(row["status"] == "NEW" for row in second["orders"])
    assert booked(home) == venue_before


def test_a_halted_bar_reserves_nothing_and_sends_after_resume(ready: Pbt, home: Path) -> None:
    assert ready("connectors", "halt", "fake:main", "--json").code == 0
    refused = ready(
        "live", "run", "--connector", "fake:main", "--alpha", "sample_momentum",
        "--dataset", "sample_panel", "--max-order-value", "1000", "--json", "--live",
    )  # fmt: skip
    assert json.loads(refused.stdout)["data"]["errors"][0]["code"] == "CONNECTOR_HALTED"
    assert not (home / "connectors" / "fake-main.sends.jsonl").exists()
    assert ready("connectors", "resume", "fake:main", "--json").code == 0
    sent = live(ready)
    assert sent["orders"] and all(row["duplicate"] is False for row in sent["orders"])
    assert set(booked(home)) == {row["client_order_id"] for row in sent["orders"]}
