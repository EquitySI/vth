"""Profit and loss of a connector account: ``services/connector_figures.py`` (Spec 33 section 10.3).

Every figure comes from the venue's snapshot or the fill journal; one that cannot be known is
``None`` with its reason. The journal is the real one, the venue a list in memory; no socket opens.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from vector_trading.connectors.credentials import MemoryStore
from vector_trading.connectors.errors import AuthRequired, VenueUnavailable
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.service import ConnectorService, utc_now
from vector_trading.services import connector_figures as figures
from vector_trading.services.remote.errors import CommandForbidden
from vector_trading.services.remote.scopes import check

AT = datetime(2026, 12, 31, 3, 0, tzinfo=UTC)


def position(
    symbol: str = "HPG",
    qty: str = "100",
    avg: str = "25000",
    price: str | None = "25400",
    value: str | None = "2540000",
) -> dict[str, Any]:
    return {
        "symbol": symbol,
        "qty": qty,
        "avg_price": avg,
        "market_price": price,
        "market_value": value,
    }


def snapshot(
    *positions: dict[str, Any], currency: str = "VND", at: datetime = AT
) -> dict[str, Any]:
    return {
        "currency": currency,
        "positions": list(positions),
        "at": at.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def test_a_gain_is_the_quantity_times_the_mark_less_the_average() -> None:
    data = figures.with_figures("dnse:main", snapshot(position()), AT)
    assert data["positions"][0]["unrealized_pnl"] == "40000"


# -- the figures of a snapshot ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("key", "own", "late", "reason"),
    [
        ("dnse:main", position(price=None, value=None), 0, "no_mark"),
        ("dnse:main", position(price="0", value="0"), 0, "bad_mark"),
        ("dnse:main", position(price="NaN"), 0, "bad_mark"),
        ("dnse:main", position(), 6, "stale_mark"),
        ("dnse:main", position(), -6, "stale_mark"),
        ("dnse:main", position(avg="0"), 0, "no_average_price"),
        ("binance-demo:main", position("BTCUSDT"), 0, "no_average_price"),
        ("okx:main", position("BTC"), 0, "no_average_price"),
        ("dnse:main", position(value="254000000"), 0, "other_value"),
        ("dnse:main", position(value=None), 0, "other_value"),
    ],
)
def test_an_unrealized_figure_that_is_not_known_says_why(
    key: str, own: dict[str, Any], late: int, reason: str
) -> None:
    data = figures.with_figures(key, snapshot(own), AT + timedelta(seconds=late))
    (row,) = data["positions"]
    assert row["unrealized_pnl"] is None and row["unknown"]["unrealized_pnl"] == reason
    assert data["totals"]["unrealized_pnl"] is None
    assert data["totals"]["unknown"]["unrealized_pnl"] == reason
    assert {name: row[name] for name in own} == own  # no field of the venue changes


def test_a_venue_without_a_cost_still_shows_its_mark_and_notional() -> None:
    data = figures.with_figures(
        "binance-demo:main", snapshot(position("BTCUSDT", "-100", value="-2540000")), AT
    )
    (row,) = data["positions"]
    assert (row["mark_source"], row["mark_at"]) == ("venue", "2026-12-31T03:00:00Z")
    assert row["notional"] == data["totals"]["notional"] == "2540000"
    assert row["average_source"] is None and row["avg_price"] == "25000"
    assert row["unknown"] == {
        "unrealized_pnl": "no_average_price",
        "average_source": "no_average_price",
    }


def test_an_account_with_no_position_has_the_totals_zero() -> None:
    data = figures.with_figures("binance-demo:main", snapshot(), AT)
    assert data["totals"] == {"notional": "0", "unrealized_pnl": "0", "unknown": {}}


# -- the day ---------------------------------------------------------------------------------------


def fill(
    side: str,
    qty: str,
    price: str,
    at: datetime = AT - timedelta(hours=1),
    fee: str = "0",
    paid: str = "VND",
    symbol: str = "HPG",
    number: int = 1,
) -> dict[str, Any]:
    return {
        "fill_id": f"f{number}",
        "symbol": symbol,
        "side": side,
        "qty": qty,
        "price": price,
        "fee": fee,
        "fee_currency": paid,
        "at": at.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def day(
    own: list[dict[str, Any]], *rows: dict[str, Any], key: str = "dnse:main", currency: str = "VND"
) -> dict[str, Any]:
    """Every fill since the start of the day is claimed: 00:00 on 31 December in Vietnam."""
    since = datetime(2026, 12, 30, 17, tzinfo=UTC)
    claimed = figures.DayFills(rows, None if key.startswith("fake") else since, AT)
    return figures.day_figures(key, snapshot(*own, currency=currency), AT, claimed)


BOUGHT = fill("BUY", "100", "25000", fee="2500")
SOLD = fill("SELL", "40", "25500", at=AT - timedelta(minutes=30), fee="1020", number=2)


def test_a_partial_close_is_realized_after_its_fees() -> None:
    got = day([position(qty="60", value="1524000")], BOUGHT, SOLD)
    assert (got["realized_pnl"], got["fees"], got["fees_included"]) == ("16480", "3520", True)
    assert (got["total_pnl"], got["unknown"]) == ("40480", {})
    assert (got["date"], got["timezone"]) == ("2026-12-31", "Asia/Ho_Chi_Minh")
    assert (got["start"], got["read_through"]) == ("2026-12-30T17:00:00Z", "2026-12-31T03:00:00Z")


def test_a_turn_from_long_to_short_realizes_what_it_closed() -> None:
    rows = [
        fill("BUY", "1", "100", paid="USDT", symbol="BTCUSDT"),
        fill("SELL", "3", "110", AT, paid="USDT", symbol="BTCUSDT", number=2),
    ]
    own = [position("BTCUSDT", "-2", "110", "105", "-210")]
    got = day(own, *rows, key="fake:main", currency="USDT")
    assert (got["realized_pnl"], got["total_pnl"]) == ("10", "20")


def test_a_position_closed_today_needs_no_mark() -> None:
    got = day([], BOUGHT, fill("SELL", "100", "25400", AT, number=2))
    assert (got["realized_pnl"], got["total_pnl"]) == ("37500", "37500")
    assert [row["symbol"] for row in got["symbols"]] == ["HPG"]


def test_a_day_that_only_sells_uses_the_average_of_the_venue() -> None:
    got = day([position(qty="60", value="1524000")], SOLD)
    assert got["realized_pnl"] == "18980"  # 40 x (25,500 - 25,000) - 1,020
    assert got["unknown"] == {"total_pnl": "open_at_day_start"}


def test_a_day_that_sold_it_all_does_not_know_the_older_cost() -> None:
    got = day([], SOLD)
    assert got["unknown"] == {"realized_pnl": "older_position", "total_pnl": "open_at_day_start"}


def test_a_fee_in_another_currency_is_said() -> None:
    sold = {**SOLD, "fee_currency": "USD"}
    got = day([position(qty="60", value="1524000")], fill("BUY", "100", "25000"), sold)
    assert (got["realized_pnl"], got["fees"], got["fees_included"]) == ("20000", None, False)
    assert got["unknown"] == {"fees": "other_currency"}


def test_a_fee_in_the_asset_leaves_no_figure() -> None:
    bought = fill("BUY", "1", "100", fee="0.001", paid="BTC", symbol="BTCUSDT")
    own = [position("BTCUSDT", "0.999", "100", "105", "104.895")]
    got = day(own, bought, key="fake:main", currency="USDT")
    assert got["unknown"] == dict.fromkeys(("realized_pnl", "fees", "total_pnl"), "fee_in_asset")


@pytest.mark.parametrize(
    ("minute", "total", "realized"),
    [
        (-1, "open_at_day_start", None),  # 23:59 in Vietnam: the position is from yesterday
        (1, None, "-2500"),  # 00:01
    ],
)
def test_the_day_of_dnse_starts_at_midnight_in_vietnam(
    minute: int, total: str | None, realized: str | None
) -> None:
    midnight = datetime(2026, 12, 30, 17, tzinfo=UTC)
    bought = fill("BUY", "100", "25000", midnight + timedelta(minutes=minute), fee="2500")
    claimed = figures.DayFills([bought], midnight - timedelta(days=1), AT)
    got = figures.day_figures("dnse-sandbox:main", snapshot(position()), AT, claimed)
    assert got["unknown"].get("total_pnl") == total
    assert got["total_pnl"] == (None if total else "37500")
    assert got["realized_pnl"] == (realized or "0")


def test_a_multiplier_hides_what_was_realized_too() -> None:
    own = [position("VN30F1M", "1", "1900", "1910", "191000000")]
    rows = [
        fill("BUY", "2", "1900", symbol="VN30F1M"),
        fill("SELL", "1", "1905", AT, symbol="VN30F1M", number=2),
    ]
    assert day(own, *rows)["unknown"] == {
        "realized_pnl": "other_value",
        "total_pnl": "other_value",
    }


@pytest.mark.parametrize("pair", ["BTC-USDT", "BTCUSDT", "ETH-BTC"])
def test_a_pair_that_moved_a_coin_is_no_figure_of_an_account_in_dollars(pair: str) -> None:
    """OKX and Bybit name a position by its coin, in USD, and its fills by their pair."""
    own = [position("BTC", "1", "100", "105", "105"), position("SOL", "1", "10", "11", "11")]
    row = fill("SELL", "1", "110", paid="USDT", symbol=pair)
    got = day(own, row, key="okx:main", currency="USD")
    rows = {row["symbol"]: row for row in got["symbols"]}
    for name in ("BTC", pair):
        assert rows[name]["unknown"]["realized_pnl"] == "other_currency"
    assert rows["SOL"]["realized_pnl"] == "0"
    assert got["realized_pnl"] is None and got["unknown"]["total_pnl"] == "other_currency"


def test_a_day_with_no_position_and_no_fill_is_zero() -> None:
    got = day([])
    assert (got["realized_pnl"], got["fees"], got["fees_included"]) == ("0", "0", True)
    assert (got["total_pnl"], got["symbols"], got["unknown"]) == ("0", [], {})


# -- the reads, with the real service on the test connector ----------------------------------------


@pytest.fixture
def service(tmp_path: Path) -> ConnectorService:
    made = ConnectorService(tmp_path, store=MemoryStore(), connectors={"fake": FakeConnector})
    made.add_account("fake:main", fields={"api_key": "a-key", "api_secret": "a-secret"})
    return made


def read(service: ConnectorService) -> dict[str, Any]:
    async def work() -> dict[str, Any]:
        async with service:
            await service.auth("fake:main")
            return await figures.read_account(service, "fake:main", utc_now, day=True)

    return asyncio.run(work())


def test_the_test_connector_shows_its_gain_and_no_day_total(service: ConnectorService) -> None:
    got = read(service)
    assert [row["unrealized_pnl"] for row in got["positions"]] == ["500", "200"]
    assert got["totals"] == {"notional": "19500", "unrealized_pnl": "700", "unknown": {}}
    assert (got["day"]["realized_pnl"], got["day"]["fees"]) == ("0", "0")
    assert got["day"]["unknown"] == {"total_pnl": "open_at_day_start"}


def test_a_failed_fill_read_keeps_the_positions(
    service: ConnectorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def down(self: FakeConnector, cursor: str | None) -> Any:
        raise VenueUnavailable("the fills cannot be read")

    monkeypatch.setattr(FakeConnector, "fills_since", down)
    got = read(service)
    assert got["totals"]["unrealized_pnl"] == "700"
    assert got["day"]["unknown"]["total_pnl"] == "fills_not_complete"
    assert set(got["day"]["unknown"]) == {
        "realized_pnl",
        "fees",
        "fees_included",
        "total_pnl",
        "read_through",
    }


def test_too_many_pages_are_no_complete_day(
    service: ConnectorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = []

    async def endless(target: str, cursor: str | None = None) -> dict[str, Any]:
        asked.append(cursor)
        return {"fills": [BOUGHT], "cursor": str(len(asked))}

    monkeypatch.setattr(service, "fills", endless)
    assert read(service)["day"]["unknown"]["fees"] == "fills_not_complete"
    assert len(asked) == 50


def test_an_account_that_needs_a_sign_in_answers_as_before(service: ConnectorService) -> None:
    async def work() -> None:
        async with service:
            await figures.read_account(service, "fake:main", utc_now, day=True)

    with pytest.raises(AuthRequired):
        asyncio.run(work())


def test_the_phone_reads_an_account_without_options() -> None:
    check(["connectors", "account", "--", "fake:main"])
    with pytest.raises(CommandForbidden) as refused:
        check(["connectors", "account", "--day", "--", "fake:main"])
    assert (refused.value.reason, refused.value.option) == ("option", "--day")


def test_every_reason_is_one_of_the_list() -> None:
    assert len(set(figures.REASONS)) == len(figures.REASONS) == 12
