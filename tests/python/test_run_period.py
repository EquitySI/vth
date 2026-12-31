"""``end_zone`` of a stored run (Spec 10 section 3): worked out at each read, never written."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading.services.run_period import end_zone
from vector_trading.services.store import Store

RUN = "aaaa1111bbbb2222"


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "runs.sqlite3"


def zone(
    db: Path,
    inputs: dict[str, Any] | None,
    request: dict[str, Any] | None = None,
    kind: str = "backtest",
    state: str = "succeeded",
) -> str | None:
    """``end_zone`` of a run stored with these inputs; the read leaves its row as it is."""
    store = Store(db)
    text = None if inputs is None else json.dumps(inputs)
    store.create_run(RUN, kind, request or {}, config_json=text)
    if state != "running":
        store.finish_run(RUN, state, 1)
    before = _row(db)
    try:
        return end_zone(store, store.get_run(RUN))
    finally:
        assert _row(db) == before
        store.close()


def _row(db: Path) -> list[Any]:
    conn = sqlite3.connect(db)
    try:
        return conn.execute("SELECT * FROM runs").fetchall()
    finally:
        conn.close()


@pytest.mark.parametrize(
    "end",
    [
        "2024-04-01T00:00:00Z",
        "2024-04-01T00:00:00.500Z",
        "2024-03-31T00:00:00+07:00",
        "2024-03-31 00:00:00+00:00",
    ],
)
def test_an_end_with_an_offset_is_known(db: Path, end: str) -> None:
    assert zone(db, {"kind": "backtest", "to": end}) == "known"


@pytest.mark.parametrize(
    "end",
    [
        "2024-03-31",
        "20240331",
        "2024-03-31T00:00:00",
        "2024-03-31 07:45",
        # Python read these as a time without an offset: 00:00 and seven o'clock
        "2024-03-31Z",
        "2024-03-31+07:00",
    ],
)
def test_an_end_without_an_offset_is_unknown(db: Path, end: str) -> None:
    assert zone(db, {"kind": "backtest", "to": end}) == "unknown"


@pytest.mark.parametrize("kind", ["backtest", "optimization", "optimize", "compare"])
def test_every_kind_with_a_range_is_judged(db: Path, kind: str) -> None:
    assert zone(db, {"to": "2024-03-31"}, kind=kind) == "unknown"


def test_a_run_without_inputs_is_judged_by_its_request(db: Path) -> None:
    assert zone(db, None, {"range": {"to": "2024-03-31"}}) == "unknown"


def test_a_run_without_inputs_and_an_offset_in_its_request_is_known(db: Path) -> None:
    assert zone(db, None, {"range": {"to": "2024-03-31T00:00:00Z"}}) == "known"


def test_the_inputs_win_over_the_request(db: Path) -> None:
    """What a new run stores: the instant in its inputs, the text of the person in its request."""
    request = {"range": {"to": "2024-03-31"}}
    assert zone(db, {"to": "2024-04-01T00:00:00Z"}, request) == "known"


@pytest.mark.parametrize(
    ("inputs", "request_"),
    [
        ({"to": None}, {"range": {"from": "2024-01-01"}}),
        ({"to": ""}, {}),
        (None, {}),
        (None, {"range": None}),
        ({"kind": "book", "book": {}}, {"book": {"name": "pair"}}),
    ],
    ids=["no end", "an empty end", "no inputs, no range", "a null range", "a book"],
)
def test_without_an_end_there_is_nothing_to_say(
    db: Path, inputs: dict[str, Any] | None, request_: dict[str, Any]
) -> None:
    assert zone(db, inputs, request_) is None


@pytest.mark.parametrize("kind", ["strategy_fit", "strategy_holdout"])
def test_a_kind_without_a_range_has_no_zone(db: Path, kind: str) -> None:
    assert zone(db, {"to": "2024-03-31"}, kind=kind) is None


@pytest.mark.parametrize("state", ["running", "failed", "cancelled"])
def test_a_run_that_did_not_succeed_has_no_zone(db: Path, state: str) -> None:
    assert zone(db, {"to": "2024-03-31"}, state=state) is None
