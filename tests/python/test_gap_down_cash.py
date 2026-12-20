"""A purchase funded by a sale that filled below the decision price is cut to the cash left.

Spot, long only, leverage 1: the account rotates from A to B on day 5's close. The reconciler sizes
B with the proceeds of A at the decision price (100). A opens day 6 at 90, so the sale brings
8,973 instead of 9,970 and B at 99.50 would cost 9,959.95: cash would be -975.893. The fill model
checks the buying power of every increase, not only of a dearer fill, so B is cut to 89.57 and
the cash stays at 18.10 (the arithmetic is in ``crates/vt-core/tests/gap_down_cash.rs``).

The same stream is the replay of the money-path check: through the binding, and through the paper
loop run twice, restarted, and fed every bar twice and three times, which must give the same
fills, equity rows and account. Everything is local: made-up bars and a fake feed; no venue, no
account and no credential.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-core)"
)

from vector_trading import _core
from vector_trading.errors import CancelledError
from vector_trading.services import data, paper
from vector_trading.services.settings import Settings, load_settings

ALPHAS = Path(__file__).resolve().parents[2] / "alphas"
FIRST_BAR = datetime(2026, 1, 1, tzinfo=UTC)
DAYS = 8
#: A gaps from 100 to 90 at the open of day 6 and stays there; B stays at 100.
PRICE = {"A": [100.0] * 5 + [90.0] * 3, "B": [100.0] * DAYS}
#: The weights of the recorded stream: hold A, then rotate into B on day 5's close.
WEIGHTS = {
    "A": [1.0, 1.0, 1.0, 1.0, 0.0, 0.0, 0.0, 0.0],
    "B": [0.0, 0.0, 0.0, 0.0, 1.0, 1.0, 1.0, 1.0],
}
PROFILE = {
    "market_id": "spot_l1",
    "currency": "USDT",
    "timezone": "UTC",
    "trading_sessions": ["00:00-24:00"],
    "trading_days_per_year": 365,
    "allow_short": False,
    "max_leverage": 1.0,
    "lot_size": 0.01,
    "min_notional": 5.0,
    "taker_fee_bps": 10.0,
}
YAML = "".join(f"{k}: {json.dumps(v)}\n" for k, v in PROFILE.items())
TABLES = {
    "bars": "SELECT * FROM bars ORDER BY rowid",
    "decisions": "SELECT * FROM decisions ORDER BY rowid",
    "fills": "SELECT * FROM fills ORDER BY rowid",
    "equity": "SELECT * FROM equity ORDER BY rowid",
    "account": "SELECT * FROM account ORDER BY rowid",
}


def panel() -> _core.DataFrame:
    rows = sorted(
        (symbol, day, PRICE[symbol][day], WEIGHTS[symbol][day])
        for symbol in PRICE
        for day in range(DAYS)
    )
    px = [r[2] for r in rows]
    return _core._panel_from_columns(
        {
            "datetime": [FIRST_BAR + timedelta(days=r[1]) for r in rows],
            "symbol": [r[0] for r in rows],
            "open": px,
            "high": px,
            "low": px,
            "close": px,
            "volume": [1e9] * len(rows),
            "weight": [r[3] for r in rows],
        },
        "1d",
    )


def test_the_engine_cuts_the_purchase_to_the_cash_the_sale_left() -> None:
    frame = panel()
    result = _core.simulate(
        frame,
        frame["weight"] * 1.0,
        _core.MarketProfile(**PROFILE),
        config=_core.BacktestConfig(slippage_bps=0.0, check=False),
    )

    cash = result.equity["cash"]
    assert min(cash) >= 0.0, cash
    assert cash[5] == pytest.approx(18.1, abs=1e-6)
    day6 = {
        (when, symbol): qty
        for when, symbol, qty in zip(
            result.trades["datetime"], result.trades["symbol"], result.trades["qty"], strict=True
        )
    }
    day = FIRST_BAR + timedelta(days=5)
    assert day6[day, "A"] == pytest.approx(99.7)
    assert day6[day, "B"] == pytest.approx(89.57)
    cut = [
        (r, w, a)
        for r, w, a, c in zip(
            result.rejections["datetime"],
            result.rejections["wanted_qty"],
            result.rejections["allowed_qty"],
            result.rejections["code"],
            strict=True,
        )
        if c == "NO_CASH" and r == day
    ]
    assert cut == [(day, pytest.approx(99.5), pytest.approx(89.57))]


# -- the replay through the paper loop ------------------------------------------------------------


class RecordedFeed(paper.DatasetFeed):
    """The made-up bars, one batch per day; ``repeat`` delivers every batch that many times."""

    def __init__(self, settings: Settings, repeat: int = 1) -> None:
        super().__init__(settings, "sample_panel")
        self.repeat = repeat

    def describe(self) -> str:
        return "dataset:sample_panel"

    def history(self) -> list[paper.Batch]:
        return []

    def batches(self, cancel: Any) -> Iterator[paper.Batch]:
        for day in range(DAYS):
            rows = [
                (s, PRICE[s][day], PRICE[s][day], PRICE[s][day], PRICE[s][day], 1e12) for s in PRICE
            ]
            for _ in range(self.repeat):
                yield paper.Batch(FIRST_BAR + timedelta(days=day), rows)


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    for sub in ("alphas", "profiles"):
        (tmp_path / sub).mkdir()
    shutil.copy(ALPHAS / "sample_momentum.py", tmp_path / "alphas" / "sample_momentum.py")
    (tmp_path / "profiles" / "spot_l1.yaml").write_text(YAML)
    found = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    data.generate_sample(found, "sample_panel", 1, 40, "1d", 7)

    def recorded(
        spec: Any, buffer: Any, when: datetime, params: Any, interval: str, profile: Any = None
    ) -> dict[str, float]:
        day = (when - FIRST_BAR).days
        return {symbol: WEIGHTS[symbol][day] for symbol in WEIGHTS}

    monkeypatch.setattr(paper, "_alpha_weights", recorded)
    return found


def run(
    settings: Settings, db: Path, stop_after: int | None = None, repeat: int = 1
) -> dict[str, Any] | None:
    options = paper.PaperOptions(
        alpha="sample_momentum",
        dataset="sample_panel",
        profile="spot_l1",
        config={"initial_cash": 10_000.0, "slippage_bps": 0.0},
        max_order_value=1e15,
        buffer_bars=5000,
        min_bars=1,
        db=db,
    )
    token = _core.CancelToken()
    seen = {"bars": 0}

    def emit(kind: str, payload: dict[str, Any]) -> None:
        if kind == "bar":
            seen["bars"] += 1
            if seen["bars"] == stop_after:
                token.cancel()

    feed = RecordedFeed(settings, repeat)
    if stop_after is None:
        return paper.run_paper(settings, options, feed, token, emit)
    with pytest.raises(CancelledError):
        paper.run_paper(settings, options, feed, token, emit)
    return None


def tables(db: Path) -> dict[str, list[tuple[Any, ...]]]:
    with sqlite3.connect(db) as conn:
        return {name: conn.execute(query).fetchall() for name, query in TABLES.items()}


def test_the_paper_loop_never_goes_below_zero_cash(settings: Settings, tmp_path: Path) -> None:
    db = tmp_path / "clean.sqlite3"
    run(settings, db)

    stored = tables(db)
    with sqlite3.connect(db) as conn:
        cash = [row[0] for row in conn.execute("SELECT cash FROM equity ORDER BY rowid")]
        fills = conn.execute("SELECT symbol, side, qty FROM fills ORDER BY rowid").fetchall()
    assert len(cash) == DAYS and min(cash) >= 0.0, cash
    assert cash[5] == pytest.approx(18.1, abs=1e-6)
    assert [(s, side.upper(), q) for s, side, q in fills] == [
        ("A", "BUY", pytest.approx(99.7)),
        ("A", "SELL", pytest.approx(99.7)),
        ("B", "BUY", pytest.approx(89.57)),
    ]
    assert json.loads(stored["account"][0][1])["cash"] == pytest.approx(18.1, abs=1e-6)


def test_the_same_events_twice_give_the_same_positions_cash_and_pnl(
    settings: Settings, tmp_path: Path
) -> None:
    run(settings, tmp_path / "one.sqlite3")
    run(settings, tmp_path / "two.sqlite3")
    assert tables(tmp_path / "one.sqlite3") == tables(tmp_path / "two.sqlite3")


def test_duplicated_and_redelivered_bars_and_a_restart_change_nothing(
    settings: Settings, tmp_path: Path
) -> None:
    run(settings, tmp_path / "clean.sqlite3")
    clean = tables(tmp_path / "clean.sqlite3")

    run(settings, tmp_path / "dup.sqlite3", repeat=2)
    assert tables(tmp_path / "dup.sqlite3") == clean

    restarted = tmp_path / "restarted.sqlite3"
    run(settings, restarted, stop_after=6, repeat=2)  # stops the day the sale gaps down
    run(settings, restarted, repeat=3)
    assert tables(restarted) == clean
