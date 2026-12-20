"""A paper session that restarts keeps its stored fills equal to the fills of its replay.

Fill ids are positional (``F000001``, ``F000002``, ...). A restart steps a fresh simulator through
the stored bars and decisions, and a build or a setting that sizes orders differently makes other
fills than the file holds. The new fills then take stored ids, and ``INSERT OR IGNORE`` dropped
them with no event. These tests restart a session whose replay makes other fills and check that
the stored rows become the replay's, that one event counts them, and that a restart with the same
fills, a finished session started again and redelivered bars change nothing.

Everything is local: made-up bars, the weights of a recorded session in place of the alpha, and a
fake feed. No venue and no real account are involved.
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

from vector_trading import _core
from vector_trading.errors import CancelledError
from vector_trading.services import data, paper
from vector_trading.services.settings import Settings, load_settings

ALPHAS = Path(__file__).resolve().parents[2] / "alphas"
STOP_AFTER = 10
OPEN = (
    181.8252, 181.1834, 176.5517, 177.1576, 173.3162, 173.6288, 178.1652, 174.5257, 175.6349,
    177.841, 179.6644, 184.9372, 186.921, 191.0297, 189.1586, 191.3408, 189.4258, 191.6343,
    189.8926, 191.86, 185.4953, 183.3145, 184.4907, 183.8494, 184.6958, 187.4778, 188.6846,
    184.9122, 188.2413, 188.7613, 182.5189, 185.3551, 179.1289, 174.996, 180.3341, 184.3496,
    188.2696, 189.0782, 186.9446, 184.7162,
)  # fmt: skip
CLOSE = (
    183.9443, 178.2567, 177.0485, 174.0931, 171.3564, 174.7975, 176.7556, 174.9213, 174.5705,
    179.1816, 182.7233, 188.1549, 189.9409, 188.0934, 191.3732, 191.5289, 190.3848, 193.2699,
    190.9596, 188.5896, 182.7037, 181.4156, 185.4254, 185.7642, 186.7552, 189.1598, 188.1388,
    188.3594, 188.8461, 185.4774, 184.8759, 182.6955, 177.3331, 178.083, 181.5592, 187.5274,
    191.4472, 189.2264, 185.952, 186.1839,
)  # fmt: skip
WEIGHTS = (
    0.0, 3.582639087209754e-6, 0.26335412179183304, 0.26335412179183304, 0.0, 0.0,
    -0.20480486970237222, 2.634411559432032e-6, 2.634411559432032e-6, 0.0, -0.220498947939963,
    0.29004720459551525, 0.0, -0.25425808977706627, -0.25425808977706627, 4.543629524630969e-6,
    0.0, 6.470812791749356e-6, 0.0, 0.0, 0.0, -0.4974647998186959, -0.01470755126401313, 0.0,
    0.0, 0.3579984679450988, 0.3579984679450988, 0.0, -0.08510347995020129, 0.28157086570603307,
    0.15437615328197474, 0.25011053247435633, 0.2142109604619904, 0.2142109604619904,
    8.092076892758162e-6, -0.26550016494041284, 0.10767322657561951, 0.0, 0.0, 0.0,
)  # fmt: skip
FIRST_BAR = datetime(2024, 1, 2, tzinfo=UTC)
PROFILE = """\
market_id: lot001
description: Lot 0.01, minimum notional 5, shorting, leverage 2
currency: USD
timezone: UTC
trading_sessions: ["00:00-24:00"]
weekmask: "1111111"
trading_days_per_year: 365
allow_short: true
max_leverage: 2.0
lot_size: 0.01
min_notional: 5.0
taker_fee_bps: 10.0
maker_fee_bps: 10.0
"""
#: The sizing settings of a restart: ``(config, max_order_value)``.
EAGER = ({"initial_cash": 1e9, "slippage_bps": 5.0, "rebalance_tolerance_pct": 0.0}, 1e15)
LAZY = ({"initial_cash": 1e9, "slippage_bps": 5.0, "rebalance_tolerance_pct": 0.05}, 1e15)
CAPPED = ({"initial_cash": 1e9, "slippage_bps": 5.0, "rebalance_tolerance_pct": 0.0}, 2e4)
WIDE = ({"initial_cash": 1e9, "slippage_bps": 250.0, "rebalance_tolerance_pct": 0.0}, 1e15)
TABLES = {
    "bars": "SELECT * FROM bars ORDER BY rowid",
    "decisions": "SELECT * FROM decisions ORDER BY rowid",
    "fills": "SELECT * FROM fills ORDER BY rowid",
    "equity": "SELECT * FROM equity ORDER BY rowid",
    "account": "SELECT * FROM account ORDER BY rowid",
}


class ListFeed(paper.DatasetFeed):
    """The made-up bars, one batch per day; ``repeat`` delivers every batch that many times."""

    def __init__(self, settings: Settings, repeat: int = 1) -> None:
        super().__init__(settings, "sample_panel")
        self.repeat = repeat

    def describe(self) -> str:
        return "dataset:sample_panel"

    def history(self) -> list[paper.Batch]:
        return []

    def batches(self, cancel: Any) -> Iterator[paper.Batch]:
        for t, (o, c) in enumerate(zip(OPEN, CLOSE, strict=True)):
            row = ("AAA", o, max(o, c), min(o, c), c, 1e12)
            for _ in range(self.repeat):
                yield paper.Batch(FIRST_BAR + timedelta(days=t), [row])


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    for sub in ("alphas", "profiles"):
        (tmp_path / sub).mkdir()
    shutil.copy(ALPHAS / "sample_momentum.py", tmp_path / "alphas" / "sample_momentum.py")
    (tmp_path / "profiles" / "lot001.yaml").write_text(PROFILE)
    found = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    data.generate_sample(found, "sample_panel", 1, 40, "1d", 7)

    def recorded(
        spec: Any, buffer: Any, when: datetime, params: Any, interval: str, profile: Any = None
    ) -> dict[str, float]:
        return {"AAA": WEIGHTS[(when - FIRST_BAR).days]}

    monkeypatch.setattr(paper, "_alpha_weights", recorded)
    return found


Sizing = tuple[dict[str, Any], float]


def run(
    settings: Settings,
    db: Path,
    sizing: Sizing = EAGER,
    stop_after: int | None = None,
    repeat: int = 1,
) -> dict[str, Any] | None:
    """Run the session on ``db``; with ``stop_after`` cancel it after that many new bars."""
    config, cap = sizing
    options = paper.PaperOptions(
        alpha="sample_momentum",
        dataset="sample_panel",
        profile="lot001",
        config=config,
        max_order_value=cap,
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

    feed = ListFeed(settings, repeat)
    if stop_after is None:
        return paper.run_paper(settings, options, feed, token, emit)
    with pytest.raises(CancelledError):
        paper.run_paper(settings, options, feed, token, emit)
    return None


def tables(db: Path) -> dict[str, list[tuple[Any, ...]]]:
    """Every table that holds the session's history, rows in file order."""
    with sqlite3.connect(db) as conn:
        return {name: conn.execute(query).fetchall() for name, query in TABLES.items()}


def events(db: Path, code: str) -> list[dict[str, Any]]:
    with sqlite3.connect(db) as conn:
        rows = conn.execute("SELECT details FROM events WHERE code = ? ORDER BY id", (code,))
        return [json.loads(row[0]) for row in rows.fetchall()]


def held(db: Path) -> tuple[float, float]:
    """The stored fills added up, and the position the stored account says."""
    with sqlite3.connect(db) as conn:
        rows = conn.execute("SELECT side, qty FROM fills").fetchall()
        snapshot = json.loads(conn.execute("SELECT json FROM account").fetchone()[0])
    added = sum(qty if side.upper() == "BUY" else -qty for side, qty in rows)
    position = snapshot["positions"].get("AAA", {}).get("qty", 0.0)
    return added, position


def unbroken(settings: Settings, db: Path, sizing: Sizing) -> dict[str, list[tuple[Any, ...]]]:
    run(settings, db, sizing)
    return tables(db)


def test_the_made_up_session_makes_fills_that_differ_between_settings(
    settings: Settings, tmp_path: Path
) -> None:
    eager = unbroken(settings, tmp_path / "eager.sqlite3", EAGER)["fills"]
    lazy = unbroken(settings, tmp_path / "lazy.sqlite3", LAZY)["fills"]
    assert len(eager) > 10
    assert eager != lazy


@pytest.mark.parametrize("stopped_on", [LAZY, CAPPED, WIDE])
def test_a_restart_that_replays_other_fills_rewrites_the_stored_rows(
    settings: Settings, tmp_path: Path, stopped_on: Sizing
) -> None:
    whole = unbroken(settings, tmp_path / "whole.sqlite3", EAGER)
    db = tmp_path / "halves.sqlite3"
    run(settings, db, stopped_on, stop_after=STOP_AFTER)
    before = tables(db)["fills"]
    assert before != whole["fills"][: len(before)]

    run(settings, db, EAGER)

    after = tables(db)
    assert after["fills"] == whole["fills"]
    assert after["equity"] == whole["equity"]
    assert after["account"] == whole["account"]
    added, position = held(db)
    assert added == pytest.approx(position, abs=1e-9)
    ids = [row[0] for row in after["fills"]]
    assert len(ids) == len(set(ids))
    [event] = events(db, "HISTORY_RECONCILED")
    assert event["fills_added"] + event["fills_rewritten"] + event["fills_removed"] > 0
    assert event["equity_rows"] > 0


def test_a_restart_with_more_stored_fills_than_replayed_removes_the_extra_rows(
    settings: Settings, tmp_path: Path
) -> None:
    db = tmp_path / "eager.sqlite3"
    run(settings, db, EAGER, stop_after=STOP_AFTER)
    stored = len(tables(db)["fills"])
    other = tmp_path / "lazy.sqlite3"
    run(settings, other, LAZY, stop_after=STOP_AFTER)
    assert len(tables(other)["fills"]) < stored  # the file below holds more fills than it replays

    run(settings, db, LAZY)

    assert tables(db)["fills"] == unbroken(settings, tmp_path / "w.sqlite3", LAZY)["fills"]
    [event] = events(db, "HISTORY_RECONCILED")
    assert event["fills_removed"] > 0
    added, position = held(db)
    assert added == pytest.approx(position, abs=1e-9)


def test_a_session_with_no_new_bars_still_stores_the_fills_of_its_replay(
    settings: Settings, tmp_path: Path
) -> None:
    db = tmp_path / "done.sqlite3"
    run(settings, db, LAZY)
    summary = run(settings, db, EAGER)
    assert summary is not None and summary["bars_processed"] == 0

    after = tables(db)
    assert after["fills"] == unbroken(settings, tmp_path / "w.sqlite3", EAGER)["fills"]
    added, position = held(db)
    assert added == pytest.approx(position, abs=1e-9)
    assert paper.status(db)["counts"]["fills"] == len(after["fills"])


def test_a_second_restart_after_a_rewrite_changes_nothing(
    settings: Settings, tmp_path: Path
) -> None:
    db = tmp_path / "halves.sqlite3"
    run(settings, db, LAZY, stop_after=STOP_AFTER)
    run(settings, db, EAGER, stop_after=STOP_AFTER)
    settled = tables(db)
    assert len(events(db, "HISTORY_RECONCILED")) == 1

    run(settings, db, EAGER, stop_after=STOP_AFTER)

    after = tables(db)
    for name in ("bars", "decisions", "fills", "equity"):
        assert after[name][: len(settled[name])] == settled[name]
    assert len(events(db, "HISTORY_RECONCILED")) == 1


def test_a_restart_with_the_same_fills_changes_no_row(settings: Settings, tmp_path: Path) -> None:
    whole = unbroken(settings, tmp_path / "whole.sqlite3", EAGER)
    db = tmp_path / "halves.sqlite3"
    run(settings, db, EAGER, stop_after=STOP_AFTER)
    stored = tables(db)

    run(settings, db, EAGER, stop_after=STOP_AFTER)  # replays 10 bars, takes 10 more
    after = tables(db)
    for name in ("bars", "decisions"):
        assert after[name][: len(stored[name])] == stored[name]
    assert after["fills"][: len(stored["fills"])] == stored["fills"]
    assert after["equity"][: len(stored["equity"])] == stored["equity"]
    assert events(db, "HISTORY_RECONCILED") == []

    run(settings, db, EAGER)
    assert tables(db) == whole
    assert events(db, "HISTORY_RECONCILED") == []
    added, position = held(db)
    assert added == pytest.approx(position, abs=1e-9)


def test_a_finished_session_started_again_takes_no_bar_and_changes_nothing(
    settings: Settings, tmp_path: Path
) -> None:
    db = tmp_path / "done.sqlite3"
    run(settings, db, EAGER)
    finished = tables(db)

    for _ in range(2):
        summary = run(settings, db, EAGER)
        assert summary is not None and summary["bars_processed"] == 0
        assert tables(db) == finished
    assert events(db, "HISTORY_RECONCILED") == []


def test_redelivered_bars_change_nothing(settings: Settings, tmp_path: Path) -> None:
    clean = unbroken(settings, tmp_path / "clean.sqlite3", EAGER)
    again = unbroken(settings, tmp_path / "again.sqlite3", EAGER)
    assert again == clean

    twice = tmp_path / "twice.sqlite3"
    run(settings, twice, EAGER, stop_after=STOP_AFTER, repeat=2)
    run(settings, twice, EAGER, repeat=3)
    assert tables(twice) == clean
    added, position = held(twice)
    assert added == pytest.approx(position, abs=1e-9)


@pytest.mark.parametrize("stop", [1, 3, 7, 10, 25, 39])
def test_stored_fills_add_up_to_the_stored_position_after_every_restart_kind(
    settings: Settings, tmp_path: Path, stop: int
) -> None:
    for kind, (first, second) in {
        "same settings": (EAGER, EAGER),
        "other settings": (LAZY, EAGER),
        "other settings, back": (EAGER, WIDE),
    }.items():
        db = tmp_path / f"{kind.replace(' ', '_').replace(',', '')}_{stop}.sqlite3"
        run(settings, db, first, stop_after=stop)
        added, position = held(db)
        assert added == pytest.approx(position, abs=1e-9), kind
        run(settings, db, second)
        added, position = held(db)
        assert added == pytest.approx(position, abs=1e-9), kind
        assert tables(db) == unbroken(settings, tmp_path / f"w_{stop}_{id(second)}.sqlite3", second)


def test_a_fill_that_takes_a_stored_id_fails_the_bar_and_is_not_dropped(tmp_path: Path) -> None:
    trade = {
        "fill_id": "F000001",
        "client_id": "O000001",
        "datetime": "2024-01-03T00:00:00Z",
        "symbol": "AAA",
        "side": "BUY",
        "qty": 1.0,
        "price": 10.0,
        "fee": 0.01,
        "pnl": None,
        "reason": "REBALANCE",
    }
    out = {
        "equity": {"cash": 1.0, "positions_value": 0.0, "equity": 1.0, "drawdown": 0.0},
        "positions": [],
        "trades": [trade],
        "events": [],
    }
    with paper.connect(tmp_path / "ids.sqlite3") as conn:
        paper._persist(conn, "2024-01-03T00:00:00Z", out, {}, decided=True)
        out["trades"] = [{**trade, "qty": 2.0}]
        with pytest.raises(sqlite3.IntegrityError):
            paper._persist(conn, "2024-01-04T00:00:00Z", out, {}, decided=True)
