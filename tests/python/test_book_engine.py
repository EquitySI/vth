"""Books through ``_core.simulate_book`` and ``_core.check_book`` (Spec 10, section 13).

Every number is worked by hand in the Rust unit tests of ``crates/vt-core/src/book``; these tests
prove the Python face: the same files as ``simulate`` for a book of one ``spot`` leg, the result of
section 13.6 for a stock leg hedged by a futures leg, the refusals of section 13.7 as problems with
their field, determinism and cancellation. The panels are built in memory (``_panel_from_bytes``
keeps the ``contract`` column); nothing reads a file but the files the tests write themselves, and
the home is a temporary one.
"""

from __future__ import annotations

import copy
import os
import struct
from collections.abc import Iterator
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading import _core
from vector_trading._core import errors

pytestmark = pytest.mark.golden

CLOSE_HOUR = 15

SPOT: dict[str, Any] = {
    "market_id": "t_spot",
    "currency": "USD",
    "timezone": "UTC",
    "trading_sessions": ["09:00-15:00"],
    "weekmask": "1111111",
    "trading_days_per_year": 365,
    "allow_short": False,
    "max_leverage": 1.0,
    "lot_size": 1,
    "min_notional": 0,
    "taker_fee_bps": 5.0,
}
STOCK: dict[str, Any] = {
    "market_id": "t_stock",
    "kind": "stock",
    "currency": "USD",
    "timezone": "UTC",
    "trading_sessions": ["09:00-15:00"],
    "weekmask": "1111111",
    "trading_days_per_year": 365,
    "allow_short": False,
    "lot_size": 1,
    "min_notional": 0,
    "taker_fee_bps": 10,
    "settlement_days": 2,
    "sell_tax_bps": 10,
}
FUTURE: dict[str, Any] = {
    "market_id": "t_future",
    "kind": "future",
    "currency": "USD",
    "timezone": "UTC",
    "trading_sessions": ["09:00-15:00"],
    "weekmask": "1111111",
    "trading_days_per_year": 365,
    "allow_short": True,
    "max_leverage": 20,
    "lot_size": 1,
    "taker_fee_bps": 0,
    "fee_per_contract": 5,
    "contract_multiplier": 10,
    "initial_margin_pct": 0.1,
    "maintenance_margin_pct": 0.05,
    "at_expiry": "roll",
}

BOOK_KEYS = {
    "currency",
    "common_days",
    "days_per_year",
    "metrics",
    "events",
    "legs",
    "assumptions",
}
LEG_KEYS = {
    "id",
    "profile",
    "profile_hash",
    "kind",
    "currency",
    "dataset",
    "dataset_fingerprint",
    "alpha",
    "params",
    "hedge",
    "weight",
    "days",
    "fills",
    "metrics",
    "rejections",
    "events",
    "hedge_ratio",
}

Bars = list[tuple[int, float, float]]


def encode(rows: int, columns: list[tuple[str, str, list[Any]]]) -> bytes:
    """The bytes of ``_panel_from_bytes`` (Spec 06, section 3.5) for ``(name, kind, values)``."""
    out = bytearray(b"VTPANEL1")
    out += struct.pack("<QI", rows, len(columns))
    for name, kind, values in columns:
        raw = name.encode()
        out += struct.pack("<I", len(raw)) + raw
        out += struct.pack("<B", {"datetime": 1, "float": 2, "text": 5}[kind])
        out += bytes(1 for _ in values)
        if kind == "text":
            offsets, blob = [0], b""
            for value in values:
                blob += value.encode()
                offsets.append(len(blob))
            out += b"".join(struct.pack("<Q", offset) for offset in offsets) + blob
        elif kind == "datetime":
            out += b"".join(struct.pack("<q", int(v.timestamp()) * 1_000_000_000) for v in values)
        else:
            out += b"".join(struct.pack("<d", value) for value in values)
    return bytes(out)


def panel(
    symbol: str,
    bars: Bars,
    *,
    contracts: list[str] | None = None,
    weights: list[float] | None = None,
    adj: list[float] | None = None,
    hour: int = CLOSE_HOUR,
) -> _core.DataFrame:
    """One symbol's daily bars ``(day, open, close)`` of January 2026, each ending at ``hour``."""
    n = len(bars)
    columns: list[tuple[str, str, list[Any]]] = [
        ("datetime", "datetime", [datetime(2026, 1, 5 + d, hour, tzinfo=UTC) for d, _, _ in bars]),
        ("symbol", "text", [symbol] * n),
        ("open", "float", [o for _, o, _ in bars]),
        ("high", "float", [max(o, c) for _, o, c in bars]),
        ("low", "float", [min(o, c) for _, o, c in bars]),
        ("close", "float", [c for _, _, c in bars]),
        ("volume", "float", [1.0e9] * n),
    ]
    if contracts is not None:
        columns.append(("contract", "text", contracts))
    if weights is not None:
        columns.append(("weight", "float", weights))
    if adj is not None:
        columns.append(("adj_factor", "float", adj))
    return _core._panel_from_bytes(encode(n, columns), "1d")


def flat(price: float, days: int) -> Bars:
    return [(d, price, price) for d in range(days)]


def book_map(days: int, **extra: Any) -> dict[str, Any]:
    book: dict[str, Any] = {
        "currency": "USD",
        "initial_cash": 100_000.0,
        "interval": "1d",
        "start": "2026-01-05",
        "end": f"2026-01-{4 + days:02d}",
        "fill_at": "NEXT_OPEN",
        "slippage_bps": 0.0,
        "cash_buffer_pct": 0.0,
        "rebalance_tolerance_pct": 0.05,
        "max_volume_pct": 1.0,
    }
    book.update(extra)
    return book


def alpha_leg(
    leg_id: str, profile: dict[str, Any], df: _core.DataFrame, weight: float, **extra: Any
) -> dict[str, Any]:
    leg: dict[str, Any] = {
        "id": leg_id,
        "profile": profile,
        "data": df,
        "weights": df["weight"] * 1.0,
        "hedge": None,
        "weight": weight,
    }
    leg.update(extra)
    return leg


def hedge_leg(
    leg_id: str, profile: dict[str, Any], df: _core.DataFrame, rule: dict[str, Any], weight: float
) -> dict[str, Any]:
    return {
        "id": leg_id,
        "profile": profile,
        "data": df,
        "weights": None,
        "hedge": rule,
        "weight": weight,
    }


def hedged_book(
    days: int = 8,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """A stock leg that holds half of its cash and a futures leg that hedges it fully."""
    stock = panel("A", flat(100.0, days), weights=[0.5] * days)
    contracts = ["F1"] * 5 + ["F2"] * (days - 5)
    bars = [(d, 97.0, 97.0) if d < 5 else (d, 99.0, 99.0) for d in range(days)]
    future = panel("F", bars, contracts=contracts)
    legs = [
        alpha_leg(
            "stocks",
            STOCK,
            stock,
            0.8,
            dataset="members_1d",
            alpha_name="half",
            params={"w": 0.5},
            data_fingerprint="7d1e0c9a55b2f310",
        ),
        {
            **hedge_leg(
                "hedge", FUTURE, future, {"leg": "stocks", "ratio": 1.0, "symbol": "F"}, 0.2
            ),
            "dataset": "front_1d",
            "data_fingerprint": "e4c2a1907f3d5b68",
        },
    ]
    return book_map(days), legs


@pytest.fixture(autouse=True)
def temporary_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))


# ---------------------------------------------------------------------------- one spot leg


def spot_panel() -> _core.DataFrame:
    bars = [(d, 100.0 + d, 100.0 + d + (d % 3)) for d in range(10)]
    return panel("A", bars, weights=[0.3, 0.3, 0.6, 0.0, 0.2, 0.2, 0.2, 0.5, 0.5, 0.5])


def test_a_book_of_one_spot_leg_writes_the_files_of_a_backtest(tmp_path: Path) -> None:
    df = spot_panel()
    config = {
        "fill_at": "NEXT_OPEN",
        "slippage_bps": 5.0,
        "rebalance_tolerance_pct": 0.01,
        "cash_buffer_pct": 0.002,
        "max_volume_pct": 0.5,
        "check": False,
    }
    alone = _core.simulate(
        df,
        df["weight"] * 1.0,
        SPOT,
        _core.BacktestConfig(initial_cash=50_000.0, **config),
        {"max_gross_leverage": 1.0, "max_asset_weight": 0.5},
    )
    book = book_map(10, initial_cash=50_000.0, **config)
    leg = alpha_leg(
        "only", SPOT, df, 1.0, risk={"max_gross_leverage": 1.0, "max_asset_weight": 0.5}
    )
    booked = _core.simulate_book(book, [leg]).leg("only")
    assert booked.to_dict() == alone.to_dict()
    one, other = tmp_path / "alone", tmp_path / "booked"
    alone.to_parquet(one)
    booked.to_parquet(other)
    files = sorted(p.name for p in one.iterdir())
    assert files == ["equity.parquet", "positions.parquet", "result.json", "trades.parquet"]
    assert sorted(p.name for p in other.iterdir()) == files
    for name in files:
        assert (one / name).read_bytes() == (other / name).read_bytes(), name


def test_the_book_rows_of_one_leg_are_the_rows_of_the_leg() -> None:
    df = spot_panel()
    result = _core.simulate_book(book_map(10), [alpha_leg("only", SPOT, df, 1.0)])
    leg = result.leg("only")
    assert result.equity["datetime"] == leg.equity["datetime"]
    assert result.equity["equity"] == leg.equity["equity"]
    assert result.legs == ["only"]


def test_a_date_works_as_the_start_and_the_end() -> None:
    df = spot_panel()
    book = book_map(10, start=date(2026, 1, 5), end=datetime(2026, 1, 14, 12, tzinfo=UTC))
    result = _core.simulate_book(book, [alpha_leg("only", SPOT, df, 1.0)])
    assert len(result.equity["equity"]) == 10


# ---------------------------------------------------------------------------- the result


def test_a_stock_leg_hedged_by_a_futures_leg_gives_the_result_of_the_spec() -> None:
    book, legs = hedged_book()
    result = _core.simulate_book(book, legs)
    summary = result.summary
    assert set(summary) == BOOK_KEYS
    assert summary["currency"] == "USD"
    assert summary["common_days"] == 8
    assert isinstance(summary["days_per_year"], int)
    assert len(result.equity["datetime"]) == 8
    stocks, hedge = summary["legs"]
    assert set(stocks) == LEG_KEYS == set(hedge)
    assert (stocks["id"], stocks["kind"], stocks["profile"]) == ("stocks", "stock", "t_stock")
    assert (hedge["id"], hedge["kind"], hedge["profile"]) == ("hedge", "future", "t_future")
    assert stocks["profile_hash"] == _core.MarketProfile(**STOCK).profile_hash
    assert hedge["profile_hash"] == _core.MarketProfile(**FUTURE).profile_hash
    assert (stocks["dataset"], stocks["dataset_fingerprint"]) == ("members_1d", "7d1e0c9a55b2f310")
    assert (stocks["alpha"], stocks["params"], stocks["hedge"]) == ("half", {"w": 0.5}, None)
    assert (hedge["alpha"], hedge["params"]) == (None, None)
    assert hedge["hedge"] == {"leg": "stocks", "ratio": 1.0, "symbol": "F"}
    assert (stocks["weight"], hedge["weight"]) == (0.8, 0.2)
    assert (stocks["days"], hedge["days"]) == (8, 8)
    assert stocks["hedge_ratio"] is None
    # E = 0.5 x 80 000 = 40 000 USD against a contract of 970 USD: 41 lots, a ratio of 0.99425.
    ratio = hedge["hedge_ratio"]
    assert set(ratio) == {"target", "mean", "min", "max"}
    assert ratio["target"] == 1.0
    assert ratio["mean"] == pytest.approx(41 * 970 / 40_000, abs=1e-3)
    assert ratio["min"] <= ratio["mean"] <= ratio["max"]
    trades = result.leg("hedge").trades
    assert (trades["side"][0], trades["qty"][0], trades["price"][0]) == ("SELL", 41.0, 97.0)
    roll = [e for e in hedge["events"] if e["kind"] == "ROLL"]
    assert len(roll) == 1
    assert (roll[0]["t"], roll[0]["detail"]["from"], roll[0]["detail"]["to"]) == (
        "2026-01-10T15:00:00Z",
        "F1",
        "F2",
    )
    assert set(summary["metrics"]) == set(result.leg("stocks").metrics)
    assert summary["assumptions"][0].startswith("book of 2 legs in USD; decisions on 8 common")
    assert any("settlement T+2, sell tax 10.0 bps" in line for line in summary["assumptions"])
    assert any("daily settlement, margin 10.0 %" in line for line in summary["assumptions"])
    assert summary["assumptions"][-1].startswith("no currency conversion")
    text = result.summary_text()
    assert "Leg stocks (stock, t_stock)" in text and "Leg hedge (future, t_future)" in text


def test_the_equity_of_the_book_is_the_sum_of_its_legs() -> None:
    book, legs = hedged_book()
    result = _core.simulate_book(book, legs)
    parts = [result.leg("stocks").equity["equity"], result.leg("hedge").equity["equity"]]
    for row, (a, b) in enumerate(zip(*parts, strict=True)):
        assert result.equity["equity"][row] == pytest.approx(a + b)
    hedge = result.leg("hedge").equity
    assert hedge["positions_value"] == [0.0] * 8
    assert hedge["cash"] == hedge["equity"]


def test_a_leg_is_a_backtest_result_with_its_own_files(tmp_path: Path) -> None:
    book, legs = hedged_book()
    result = _core.simulate_book(book, legs)
    leg = result.leg("hedge")
    assert isinstance(leg, _core.BacktestResult)
    leg.to_parquet(tmp_path / "hedge")
    assert (tmp_path / "hedge" / "trades.parquet").is_file()
    with pytest.raises(errors.ConfigError, match="no leg 'x'"):
        result.leg("x")


def test_a_book_run_twice_gives_the_same_result() -> None:
    book, legs = hedged_book()
    first = _core.simulate_book(book, legs)
    second = _core.simulate_book(copy.deepcopy(book), legs)
    assert first.summary == second.summary
    assert first.equity == second.equity
    for leg_id in first.legs:
        assert first.leg(leg_id).to_dict() == second.leg(leg_id).to_dict()


def test_a_cancelled_book_raises_the_cancel_error() -> None:
    book, legs = hedged_book()
    token = _core.CancelToken()
    token.cancel()
    with pytest.raises(errors.CancelledError):
        _core.simulate_book(book, legs, token)


# ---------------------------------------------------------------------------- refusals


def problems_of(book: dict[str, Any], legs: list[dict[str, Any]]) -> dict[str, list[str]]:
    found = _core.check_book(book, legs)
    assert all(set(item) == {"field", "message"} for item in found)
    by_field: dict[str, list[str]] = {}
    for item in found:
        by_field.setdefault(item["field"], []).append(item["message"])
    return by_field


def test_a_complete_book_has_no_problem() -> None:
    book, legs = hedged_book()
    assert _core.check_book(book, legs) == []


def refuse_three_legs(book: dict[str, Any], legs: list[dict[str, Any]]) -> None:
    legs.append(dict(legs[0], id="third"))


def refuse_weights(book: dict[str, Any], legs: list[dict[str, Any]]) -> None:
    legs[0]["weight"] = 0.7


def refuse_currency(book: dict[str, Any], legs: list[dict[str, Any]]) -> None:
    legs[1]["profile"] = {**FUTURE, "currency": "EUR"}


def refuse_hedge_leg(book: dict[str, Any], legs: list[dict[str, Any]]) -> None:
    legs[1]["hedge"] = {"leg": "stock", "ratio": 1.0, "symbol": "F"}


def refuse_hedge_symbol(book: dict[str, Any], legs: list[dict[str, Any]]) -> None:
    legs[1]["hedge"] = {"leg": "stocks", "ratio": 1.0, "symbol": "G"}


def refuse_interval(book: dict[str, Any], legs: list[dict[str, Any]]) -> None:
    book["interval"] = "1h"


def refuse_late_start(book: dict[str, Any], legs: list[dict[str, Any]]) -> None:
    book["start"] = "2025-12-20"
    legs[0]["data"] = panel("A", [(d, 100.0, 100.0) for d in range(1, 8)], weights=[0.5] * 7)
    legs[0]["weights"] = legs[0]["data"]["weight"] * 1.0


def refuse_no_contract(book: dict[str, Any], legs: list[dict[str, Any]]) -> None:
    legs[1]["data"] = panel("F", flat(97.0, 8))


REFUSALS = [
    (refuse_three_legs, "legs", "A book has one or two legs in this version."),
    (refuse_weights, "legs", "Leg weights add up to 0.9; they must add up to 1.0."),
    (
        refuse_currency,
        "legs[1].currency",
        "Leg 'hedge' trades in EUR; this book is in USD. Every leg uses the book currency in "
        "this version.",
    ),
    (
        refuse_hedge_leg,
        "legs[1].hedge.leg",
        "Leg 'hedge' hedges 'stock', which is not an alpha leg of this book.",
    ),
    (
        refuse_hedge_symbol,
        "legs[1].hedge.symbol",
        "Symbol 'G' is not in dataset 'front_1d'.",
    ),
    (refuse_interval, "interval", "Books take daily bars (1d) in this version."),
    (
        refuse_late_start,
        "legs[0].dataset",
        "Dataset 'members_1d' starts on 2026-01-06, after the book's start 2025-12-20.",
    ),
    (
        refuse_no_contract,
        "legs[1].dataset",
        "Dataset 'front_1d' has no contract column; a futures leg needs one.",
    ),
]


@pytest.mark.parametrize(("mutate", "field", "message"), REFUSALS)
def test_each_refusal_of_a_book_names_its_field_and_says_why(
    mutate: Any, field: str, message: str
) -> None:
    book, legs = hedged_book()
    mutate(book, legs)
    assert message in problems_of(book, legs).get(field, [])


def test_simulate_book_raises_every_problem_at_once_before_computing() -> None:
    book, legs = hedged_book()
    book["interval"] = "1h"
    legs[0]["weight"] = 0.7
    legs[1]["profile"] = {**FUTURE, "currency": "EUR"}
    with pytest.raises(errors.ConfigError) as caught:
        _core.simulate_book(book, legs)
    fields = {field for field, _ in caught.value.problems}
    assert {"interval", "legs", "legs[1].currency"} <= fields


def test_a_mapping_that_cannot_be_read_is_a_problem_not_a_crash() -> None:
    book, legs = hedged_book()
    other = panel("A", flat(100.0, 8), weights=[0.5] * 8)
    legs[0]["weights"] = other["weight"] * 1.0
    legs[0]["colour"] = "red"
    del legs[1]["weight"]
    del book["currency"]
    found = problems_of(book, legs)
    assert found["currency"]
    assert "same rows" in found["legs[0].weights"][0]
    assert "is not a leg field" in found["legs[0].colour"][0]
    assert found["legs[1].weight"] == ["is required."]


def test_an_unknown_profile_field_is_a_problem_of_that_leg() -> None:
    book, legs = hedged_book()
    legs[1]["profile"] = {**FUTURE, "contract_multiplier": None}
    found = problems_of(book, legs)
    assert any(field.startswith("legs[1].profile") for field in found)


# ---------------------------------------------------------------------------- backtest_book()

TREND = (
    "from vector_trading import DataFrame, Series, register_alpha, ta\n\n"
    "@register_alpha(name='trend')\n"
    "def trend(df: DataFrame, window: int = 5) -> Series:\n"
    "    return (df['close'] > ta.ts_sma(df['close'], window)) * 0.5\n"
)


@pytest.fixture
def user_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A ``VT_HOME`` with a daily dataset of two symbols and one alpha file."""
    from vector_trading.host import registry
    from vector_trading.services import data as data_service
    from vector_trading.services.settings import load_settings

    for name in list(os.environ):
        if name.startswith("VT_"):
            monkeypatch.delenv(name)
    home = tmp_path / "vt"
    monkeypatch.setenv("VT_HOME", str(home))
    settings = load_settings().ensure()
    data_service.generate_sample(settings, "daily", symbols=2, bars_per_symbol=80, interval="1d")
    (settings.alphas_dir / "trend.py").write_text(TREND)
    registry.clear()
    yield home
    registry.clear()


def user_book(**extra: Any) -> dict[str, Any]:
    """A book of one spot leg on the dataset of :func:`user_home`."""
    book: dict[str, Any] = {
        "name": "api_book",
        "currency": "USDT",
        "initial_cash": 10_000.0,
        "interval": "1d",
        "start": "2024-01-20",
        "end": "2024-03-15",
        "legs": [
            {
                "id": "crypto",
                "profile": "binance_spot",
                "dataset": "daily",
                "alpha": "trend",
                "params": {"window": 3},
                "weight": 1.0,
            }
        ],
    }
    book.update(extra)
    return book


def test_backtest_book_runs_the_book_and_returns_its_result(user_home: Path) -> None:
    import vector_trading

    result = vector_trading.backtest_book(user_book())
    assert isinstance(result, _core.BookResult)
    assert result.legs == ["crypto"]
    assert set(result.summary) >= BOOK_KEYS
    assert result.summary["currency"] == "USDT"
    assert result.summary["legs"][0]["alpha"] == "trend"
    assert result.summary["legs"][0]["params"] == {"window": 3}
    assert len(result.equity["equity"]) == result.summary["common_days"] > 0
    assert result.leg("crypto").metrics["trades"] > 0


def test_backtest_book_stores_nothing(user_home: Path) -> None:
    import vector_trading

    vector_trading.backtest_book(user_book())
    assert not (user_home / "data" / "vt.sqlite").exists()


def test_backtest_book_reads_the_book_key_and_a_book_file(user_home: Path) -> None:
    import yaml

    import vector_trading

    plain = vector_trading.backtest_book(user_book())
    wrapped = vector_trading.backtest_book({"book": user_book()})
    file = user_home / "book.yaml"
    file.write_text(yaml.safe_dump({"book": user_book()}))
    from_file = vector_trading.backtest_book(file)
    assert plain.summary == wrapped.summary == from_file.summary
    assert plain.equity == from_file.equity


def test_backtest_book_refuses_a_book_with_every_problem(user_home: Path) -> None:
    import vector_trading

    book = user_book()
    book["legs"][0]["dataset"] = "missing"
    book["legs"][0]["colour"] = "red"
    with pytest.raises(errors.ConfigError) as caught:
        vector_trading.backtest_book(book)
    fields = {p["field"] for p in caught.value.problems}  # type: ignore[attr-defined]
    assert {"legs[0].dataset", "legs[0].colour"} <= fields
    assert not (user_home / "data" / "vt.sqlite").exists()


def test_backtest_book_reports_progress(user_home: Path) -> None:
    import vector_trading

    seen: list[tuple[str, float, str]] = []
    vector_trading.backtest_book(user_book(), progress=lambda *step: seen.append(step))
    assert seen[0][0] == "load"
    assert seen[-1][:2] == ("done", 100.0)


def test_backtest_book_refuses_a_strategy_leg_of_an_unknown_version(user_home: Path) -> None:
    import vector_trading

    book = user_book()
    del book["legs"][0]["alpha"], book["legs"][0]["params"]
    book["legs"][0]["strategy"] = "blend@1"
    with pytest.raises(errors.ConfigError) as caught:
        vector_trading.backtest_book(book)
    problems = caught.value.problems  # type: ignore[attr-defined]
    assert problems == [
        {"field": "legs[0].strategy", "message": "Strategy 'blend' does not exist."}
    ]
