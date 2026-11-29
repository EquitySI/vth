"""The read-only drift report of ``vector_trading.services.drift`` (issue 250).

Audit rows are written with the connector service's own ``OrderAudit.write``, so the fixtures have
the shape the service stores. The paper state is a file made by ``paper.connect``.
"""

from __future__ import annotations

import hashlib
import sqlite3
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from vector_trading.connectors.errors import ConnectorConfigError, ConstraintViolation
from vector_trading.connectors.models import Environment, OrderRequest, OrderType, Side
from vector_trading.connectors.service import AccountRef, ConnectorService, OrderAudit
from vector_trading.errors import ConfigError
from vector_trading.services import drift, paper

BAR = datetime(2024, 1, 11, tzinfo=UTC)
EPOCH = int(BAR.timestamp())
AT = datetime(2024, 1, 11, 0, 0, 5, tzinfo=UTC)
NOW = datetime(2024, 1, 11, 1, 0, tzinfo=UTC)
REF = AccountRef("fake", "main")


def _audit(home: Path) -> OrderAudit:
    return OrderAudit(drift.audit_path(home, REF))


def submit(
    home: Path,
    symbol: str,
    side: Side,
    qty: str,
    *,
    index: int = 1,
    bid: str | None = "99",
    ask: str | None = "101",
    price_source: str = "ask",
    price: str = "101",
    sent: bool = True,
    dry_run: bool = False,
    status: str = "FILLED",
    duplicate: bool = False,
    error: Exception | None = None,
    latency_ms: int = 40,
    client_order_id: str | None = None,
    at: datetime = AT,
) -> None:
    order_id = client_order_id or f"fake-main-{EPOCH}-{symbol}-{index}"
    quote = None if bid is None and ask is None else {"bid": bid, "ask": ask, "at": "x"}
    result: dict[str, Any] | None = None
    if error is None:
        result = (
            {"would_submit": True}
            if dry_run
            else {"client_order_id": order_id, "status": status, "duplicate": duplicate}
        )
    _audit(home).write(
        at=at,
        action="submit",
        account=REF.key,
        environment=Environment.SANDBOX,
        dry_run=dry_run,
        client_order_id=order_id,
        request=OrderRequest(
            client_order_id=order_id,
            symbol=symbol,
            side=side,
            type=OrderType.MARKET,
            qty=Decimal(qty),
        ),
        risk={"ok": True, "price": price, "price_source": price_source, "quote": quote},
        sent=sent,
        result=result,
        error=error,  # type: ignore[arg-type]
        latency_ms=latency_ms,
    )


def paper_db(home: Path, closes: dict[str, float]) -> Path:
    path = home / "data" / "paper.sqlite3"
    with paper.connect(path) as conn:
        conn.executemany(
            "INSERT INTO bars VALUES (?,?,?,?,?,?,?)",
            [("2024-01-11T00:00:00Z", s, c, c, c, c, 1.0) for s, c in closes.items()],
        )
    return path


def report(home: Path, **kwargs: Any) -> dict[str, Any]:
    kwargs.setdefault("paper_db", home / "data" / "paper.sqlite3")
    return drift.drift_report(home, "fake:main", clock=lambda: NOW, **kwargs)


def digest(root: Path) -> dict[str, str]:
    """Every file under ``root`` with its SHA-256: names, sizes and bytes."""
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


# -- the metrics -----------------------------------------------------------------------------------


def test_buy_and_sell_slippage_are_signed_as_a_cost(tmp_path: Path) -> None:
    paper_db(tmp_path, {"BTCUSDT": 100.0, "ETHUSDT": 100.0})
    submit(tmp_path, "BTCUSDT", Side.BUY, "1", ask="101")  # pays 1 above: +100 bps
    submit(tmp_path, "ETHUSDT", Side.SELL, "1", bid="99.5", price_source="bid", price="99.5")
    data = report(tmp_path)
    rows = {row["symbol"]: row for row in data["orders"]}
    assert rows["BTCUSDT"]["arrival_slippage_bps"] == 100.0
    assert rows["ETHUSDT"]["arrival_slippage_bps"] == 50.0
    assert rows["BTCUSDT"]["decision_source"] == "paper_bar"
    assert rows["BTCUSDT"]["decision_price"] == "100.0"
    assert rows["BTCUSDT"]["arrival_price"] == "101"
    assert data["summary"]["arrival_slippage_bps"] == {
        "measured": 2,
        "mean_bps": 75.0,
        "weighted_bps": 75.0,
        "worst_bps": 100.0,
    }


def test_a_favourable_sell_is_negative(tmp_path: Path) -> None:
    paper_db(tmp_path, {"ETHUSDT": 100.0})
    submit(tmp_path, "ETHUSDT", Side.SELL, "1", bid="101", price_source="bid", price="101")
    assert report(tmp_path)["orders"][0]["arrival_slippage_bps"] == -100.0


def test_the_weighted_mean_uses_the_decision_notional(tmp_path: Path) -> None:
    paper_db(tmp_path, {"BTCUSDT": 100.0})
    submit(tmp_path, "BTCUSDT", Side.BUY, "3", index=1, ask="101")  # +100 bps on 300
    submit(tmp_path, "BTCUSDT", Side.BUY, "1", index=2, ask="100")  # 0 bps on 100
    stats = report(tmp_path)["symbols"][0]
    assert stats["mean_bps"] == 50.0
    assert stats["weighted_bps"] == 75.0


def test_the_alert_compares_the_weighted_slippage_with_the_threshold(tmp_path: Path) -> None:
    paper_db(tmp_path, {"BTCUSDT": 100.0, "ETHUSDT": 100.0})
    submit(tmp_path, "BTCUSDT", Side.BUY, "1", ask="101")  # 100 bps
    submit(tmp_path, "ETHUSDT", Side.BUY, "1", ask="100.1")  # 10 bps
    data = report(tmp_path, threshold_bps=50)
    assert data["alert"] == {"state": "alert", "threshold_bps": 50, "symbols": ["BTCUSDT"]}
    flags = {row["symbol"]: row["alert"] for row in data["symbols"]}
    assert flags == {"BTCUSDT": True, "ETHUSDT": False}
    assert report(tmp_path, threshold_bps=200)["alert"]["state"] == "ok"


def test_latency_counts_only_submits_that_reached_the_venue(tmp_path: Path) -> None:
    paper_db(tmp_path, {"BTCUSDT": 100.0})
    for index, latency in enumerate((10, 20, 30, 1000), start=1):
        submit(tmp_path, "BTCUSDT", Side.BUY, "1", index=index, latency_ms=latency)
    refused = ConstraintViolation("cap", field="max_order_value")
    submit(tmp_path, "BTCUSDT", Side.BUY, "1", index=9, sent=False, error=refused, latency_ms=5)
    latency = report(tmp_path)["summary"]["latency"]
    assert latency == {"median_ms": 25, "p95_ms": 1000, "max_ms": 1000}


# -- missing, partial, refused: unknown, never zero ------------------------------------------------


def test_fill_metrics_are_unknown_never_zero(tmp_path: Path) -> None:
    paper_db(tmp_path, {"BTCUSDT": 100.0})
    submit(tmp_path, "BTCUSDT", Side.BUY, "1", status="PARTIALLY_FILLED")
    fills = report(tmp_path)["fills"]
    assert fills == {
        "state": "unknown",
        "reason": "unknown: fills not stored",
        "implementation_shortfall_bps": None,
        "fill_rate": None,
        "fee_delta": None,
        "tracking_error_bps": None,
    }


def test_no_quote_no_decision_or_a_zero_price_is_unknown(tmp_path: Path) -> None:
    paper_db(tmp_path, {"BTCUSDT": 100.0, "ETHUSDT": 0.0})
    submit(tmp_path, "BTCUSDT", Side.BUY, "1", index=1, bid=None, ask=None)
    submit(tmp_path, "ETHUSDT", Side.BUY, "1", index=2)  # a close of 0 is not a price
    submit(tmp_path, "SOLUSDT", Side.BUY, "1", index=3)  # no bar stored for it
    submit(tmp_path, "BTCUSDT", Side.BUY, "1", client_order_id="manual-1")  # not a live run id
    data = report(tmp_path)
    reasons = {row["client_order_id"]: row["unknown_reason"] for row in data["orders"]}
    assert reasons[f"fake-main-{EPOCH}-BTCUSDT-1"] == "no venue quote recorded at submit"
    assert reasons[f"fake-main-{EPOCH}-ETHUSDT-2"].startswith("no decision price")
    assert reasons[f"fake-main-{EPOCH}-SOLUSDT-3"].startswith("no decision price")
    assert reasons["manual-1"].startswith("no decision price")
    assert all(row["arrival_slippage_bps"] is None for row in data["orders"])
    assert data["summary"]["arrival_slippage_bps"] == {
        "measured": 0,
        "mean_bps": None,
        "weighted_bps": None,
        "worst_bps": None,
    }
    assert data["alert"]["state"] == "unknown"
    assert all(row["alert"] is None for row in data["symbols"])


def test_the_recorded_reference_floor_is_the_decision_without_paper_state(tmp_path: Path) -> None:
    submit(
        tmp_path, "BTCUSDT", Side.BUY, "1", ask="100", price_source="reference_price", price="102"
    )
    data = report(tmp_path)
    row = data["orders"][0]
    assert (row["decision_source"], row["decision_price"]) == ("reference_price", "102")
    assert row["arrival_slippage_bps"] == pytest.approx(-196.0784, abs=1e-4)
    assert data["paper_found"] is False
    assert "no paper state" in data["notes"][0]


def test_refused_dry_run_and_duplicate_submits_are_counted_not_measured(tmp_path: Path) -> None:
    paper_db(tmp_path, {"BTCUSDT": 100.0})
    submit(tmp_path, "BTCUSDT", Side.BUY, "1", index=1)
    submit(tmp_path, "BTCUSDT", Side.BUY, "1", index=1, duplicate=True)
    refused = ConstraintViolation("cap", field="max_order_value")
    submit(tmp_path, "BTCUSDT", Side.BUY, "1", index=2, sent=False, error=refused)
    submit(tmp_path, "BTCUSDT", Side.BUY, "1", index=3, dry_run=True)
    data = report(tmp_path)
    assert data["outcomes"] == {
        "submits": 3,
        "dry_run": 1,
        "sent": 2,
        "not_sent": 1,
        "duplicate": 1,
        "statuses": {"FILLED": 2},
        "errors": {"ORDER_CONSTRAINT": 1},
    }
    assert data["summary"]["orders"] == 2
    assert data["summary"]["sent"] == 1
    not_sent = next(row for row in data["orders"] if not row["sent"])
    assert not_sent["unknown_reason"] == "not sent"
    assert not_sent["arrival_slippage_bps"] is None


def test_no_audit_is_an_empty_unknown_report(tmp_path: Path) -> None:
    data = report(tmp_path)
    assert data["audit_found"] is False
    assert data["orders"] == [] and data["symbols"] == []
    assert data["alert"]["state"] == "unknown"
    assert data["summary"]["latency"] == {"median_ms": None, "p95_ms": None, "max_ms": None}
    assert data["at"] == "2024-01-11T01:00:00Z"
    assert any("no order audit" in note for note in data["notes"])


def test_since_and_limit(tmp_path: Path) -> None:
    paper_db(tmp_path, {"BTCUSDT": 100.0})
    early = datetime(2024, 1, 1, tzinfo=UTC)
    submit(tmp_path, "BTCUSDT", Side.BUY, "1", index=1, at=early)
    submit(tmp_path, "BTCUSDT", Side.BUY, "1", index=2)
    submit(tmp_path, "BTCUSDT", Side.BUY, "1", index=3)
    assert report(tmp_path, since=BAR)["summary"]["orders"] == 2
    newest = report(tmp_path, limit=1)["orders"]
    assert [row["client_order_id"] for row in newest] == [f"fake-main-{EPOCH}-BTCUSDT-3"]


@pytest.mark.parametrize(
    ("kwargs", "error"),
    [
        ({"threshold_bps": -1.0}, ConfigError),
        ({"threshold_bps": float("nan")}, ConfigError),
        ({"threshold_bps": float("inf")}, ConfigError),
        ({"limit": 0}, ConfigError),
        ({"limit": drift.MAX_LIMIT + 1}, ConfigError),
    ],
)
def test_bad_arguments_are_refused(tmp_path: Path, kwargs: dict[str, Any], error: type) -> None:
    with pytest.raises(error):
        report(tmp_path, **kwargs)


@pytest.mark.parametrize("target", ["fake", "fake:", "../x:main", "fake:../../etc"])
def test_a_bad_account_is_refused_before_any_read(tmp_path: Path, target: str) -> None:
    with pytest.raises(ConnectorConfigError):
        drift.drift_report(tmp_path, target, paper_db=None)


# -- read only -------------------------------------------------------------------------------------


def test_the_report_leaves_every_store_byte_for_byte(tmp_path: Path) -> None:
    db = paper_db(tmp_path, {"BTCUSDT": 100.0})
    submit(tmp_path, "BTCUSDT", Side.BUY, "1")
    before = digest(tmp_path)
    times = {p: p.stat().st_mtime_ns for p in tmp_path.rglob("*") if p.is_file()}
    with sqlite3.connect(db) as conn:
        changes = conn.total_changes
    report(tmp_path)
    report(tmp_path, since=BAR, threshold_bps=0)
    assert digest(tmp_path) == before
    assert {p: p.stat().st_mtime_ns for p in tmp_path.rglob("*") if p.is_file()} == times
    assert changes == 0


def test_a_missing_paper_file_is_not_created(tmp_path: Path) -> None:
    submit(tmp_path, "BTCUSDT", Side.BUY, "1")
    before = digest(tmp_path)
    data = report(tmp_path)
    assert not (tmp_path / "data").exists()
    assert digest(tmp_path) == before
    assert data["paper_found"] is False


def test_a_file_that_is_not_paper_state_is_reported_and_left_alone(tmp_path: Path) -> None:
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "paper.sqlite3").write_bytes(b"not a database at all")
    empty = tmp_path / "empty.sqlite3"
    sqlite3.connect(empty).close()
    submit(tmp_path, "BTCUSDT", Side.BUY, "1")
    before = digest(tmp_path)
    data = report(tmp_path)
    assert data["paper_found"] is False
    assert "could not be read" in data["notes"][0]
    assert report(tmp_path, paper_db=empty)["paper_found"] is False
    assert digest(tmp_path) == before


def test_no_connector_service_is_built(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The report needs no service, so it cannot reach a venue or a credential."""

    def refuse(*_: Any, **__: Any) -> None:
        raise AssertionError("drift built a ConnectorService")

    monkeypatch.setattr(ConnectorService, "__init__", refuse)
    submit(tmp_path, "BTCUSDT", Side.BUY, "1")
    assert report(tmp_path)["summary"]["orders"] == 1
