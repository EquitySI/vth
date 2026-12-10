"""The venue table of Spec 33 section 15 and the ``venues`` array of ``vth connectors list``.

Ten rows in the order of section 15.1, each with its group and its state (section 15.5); a client
labels an account by its row's venue. The array is additive to ``vt.connectors.list.v1``.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from vector_trading.cli.main import app
from vector_trading.connectors import registry
from vector_trading.connectors import venues as venues_package
from vector_trading.connectors.venues import KNOWN_LIVE, VENUES, venue_rows

ORDER = ("dnse", "ssi", "alpaca", "ibkr", "binance", "okx", "bybit", "bitget", "gate", "htx")
BUILT = {"dnse", "ssi", "binance", "okx", "bybit"}
KEYS = {
    "venue",
    "name",
    "group",
    "region",
    "sandbox",
    "live",
    "state",
    "capabilities",
    "market_data",
}


def test_the_table_has_the_ten_rows_in_the_order_of_section_15_1() -> None:
    assert tuple(row.venue for row in VENUES) == ORDER
    assert len(set(ORDER)) == 10


def test_every_row_has_its_group_its_state_and_its_connector_ids() -> None:
    groups = {row.venue: row.group for row in VENUES}
    assert groups == {
        "dnse": "stock_brokers",
        "ssi": "stock_brokers",
        "alpaca": "stock_brokers",
        "ibkr": "stock_brokers",
        "binance": "crypto_exchanges",
        "okx": "crypto_exchanges",
        "bybit": "crypto_exchanges",
        "bitget": "crypto_exchanges",
        "gate": "crypto_exchanges",
        "htx": "crypto_exchanges",
    }
    for row in VENUES:
        assert row.state == ("built" if row.venue in BUILT else "planned"), row.venue
        assert row.live == row.venue
        assert row.sandbox in (None, f"{row.venue}-sandbox"), row.venue
    assert {row.venue for row in VENUES if row.sandbox is None} == {"ssi", "htx"}


def test_a_built_venues_live_connector_is_a_known_live_one() -> None:
    for row in VENUES:
        if row.state == "built":
            assert row.live in KNOWN_LIVE, row.venue


def test_built_sandbox_connectors_are_registered_in_core() -> None:
    ids = {item["id"] for item in registry.describe_all()}
    for row in VENUES:
        if row.state == "built" and row.sandbox is not None:
            assert row.sandbox in ids, row.venue


def test_capabilities_and_market_data_follow_section_15_2() -> None:
    by_name = {row.venue: row for row in VENUES}
    for row in VENUES:
        assert set(row.capabilities) == {"spot", "perpetual", "margin", "short"}
        assert set(row.capabilities.values()) <= {"yes", "later", "no"}
        assert row.capabilities["spot"] == "yes", row.venue
        assert row.capabilities["margin"] == "later"
        assert row.capabilities["short"] == "later"
    assert {name for name, row in by_name.items() if row.capabilities["perpetual"] == "no"} == {
        "dnse",
        "ssi",
        "alpaca",
        "ibkr",
    }
    assert by_name["dnse"].market_data == {"source": "dnse", "public": True}
    assert by_name["ssi"].market_data == {"source": "vietnam", "public": True}
    assert by_name["alpaca"].market_data == {"source": None, "public": False}
    assert by_name["ibkr"].market_data == {"source": None, "public": False}
    for name in ("binance", "okx", "bybit", "bitget", "gate", "htx"):
        assert by_name[name].market_data == {"source": name, "public": True}


def test_the_rows_match_the_examples_of_section_15_5() -> None:
    rows = {row["venue"]: row for row in venue_rows()}
    assert rows["alpaca"] == {
        "venue": "alpaca",
        "name": "Alpaca Markets",
        "group": "stock_brokers",
        "region": "United States",
        "sandbox": "alpaca-sandbox",
        "live": "alpaca",
        "state": "planned",
        "capabilities": {"spot": "yes", "perpetual": "no", "margin": "later", "short": "later"},
        "market_data": {"source": None, "public": False},
    }
    assert rows["htx"] == {
        "venue": "htx",
        "name": "HTX",
        "group": "crypto_exchanges",
        "region": "global",
        "sandbox": None,
        "live": "htx",
        "state": "planned",
        "capabilities": {"spot": "yes", "perpetual": "later", "margin": "later", "short": "later"},
        "market_data": {"source": "htx", "public": True},
    }


def test_the_table_is_data_that_imports_no_venue_distribution() -> None:
    source = (Path(venues_package.__file__).parent / "table.py").read_text()
    imported = {
        node.module.split(".")[0]
        if isinstance(node, ast.ImportFrom) and node.module
        else alias.name
        for node in ast.walk(ast.parse(source))
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in (node.names if isinstance(node, ast.Import) else [None])
    }
    assert imported <= {"__future__", "dataclasses", "typing"}


def test_venue_rows_are_new_copies_each_call() -> None:
    first = venue_rows()
    first[0]["name"] = "changed"
    first[0]["capabilities"]["spot"] = "no"
    again = venue_rows()
    assert again[0]["name"] == "DNSE"
    assert again[0]["capabilities"]["spot"] == "yes"


def _list(*args: str) -> dict[str, Any]:
    result = CliRunner().invoke(app, ["connectors", "list", *args])
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)


@pytest.fixture
def home(tmp_path: Path) -> Path:
    (tmp_path / "alphas").mkdir()
    return tmp_path


def test_connectors_list_adds_the_venues_array_and_keeps_the_rest(home: Path) -> None:
    document = _list("--json", "--home", str(home))
    assert document["schema"] == "vt.connectors.list.v1"
    data = document["data"]
    assert set(data) == {"connectors", "venues"}
    assert [row["venue"] for row in data["venues"]] == list(ORDER)
    assert all(set(row) == KEYS for row in data["venues"])
    assert data["venues"] == venue_rows()
    assert {"fake", "fake-otp", "binance-sandbox", "bybit"} <= {
        item["id"] for item in data["connectors"]
    }


def test_the_venues_array_holds_no_account_data(home: Path) -> None:
    text = json.dumps(_list("--json", "--home", str(home))["data"]["venues"])
    for word in ("api_key", "secret", "session", "authenticated_at", "max_order_value"):
        assert word not in text


def test_the_text_listing_is_unchanged(home: Path) -> None:
    result = CliRunner().invoke(app, ["connectors", "list", "--home", str(home)])
    assert result.exit_code == 0
    assert result.stdout.splitlines()[0].split()[:2] == ["Id", "Name"]
    assert "stock_brokers" not in result.stdout
