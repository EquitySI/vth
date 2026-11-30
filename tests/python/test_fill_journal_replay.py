"""The recorded day of fill pages replays to its golden journal, also when pages repeat (DRIFT-03).

The runtime's reads are run alone, with every page delivered twice, and with the reads of two
other readers (the web panel's page 1 and a command from another cursor) interleaved. Each must
give the golden fills (every key but ``read_at``) and the golden state, one line per fill, and a
``read_through`` equal to the clock of the last empty page read at the stored cursor.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / "tests" / "golden" / "fill_journal"
GOLDEN_NAME = "fill_journal/day.golden.json"
ENTRYPOINT = Path(__file__).resolve().with_name("fill_journal_replay.py")


def _pages() -> list[str]:
    text = (FOLDER / "day.pages.jsonl").read_text(encoding="utf-8")
    return [line for line in text.splitlines() if line.strip()]


def _runtime() -> list[str]:
    return [line for line in _pages() if json.loads(line)["reader"] == "runtime"]


def _replay(pages: list[str]) -> Any:
    run = subprocess.run(
        [sys.executable, str(ENTRYPOINT)],
        input="\n".join(pages) + "\n",
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert run.returncode == 0, run.stderr[-2000:]
    return json.loads(run.stdout)


def _last_empty_read_at(pages: list[str], cursor: str | None) -> str:
    """The clock of the last empty page read at ``cursor``, from the recording itself."""
    times = [
        event["at"]
        for event in map(json.loads, pages)
        if not event["page"]["fills"] and event["cursor"] == cursor
    ]
    return str(times[-1])


@pytest.mark.golden
@pytest.mark.parametrize("delivery", ["once", "twice", "two readers interleaved"])
def test_the_recorded_day_replays_to_the_golden_journal(delivery: str, golden: Any) -> None:
    if delivery == "once":
        pages = _runtime()
    elif delivery == "twice":
        pages = [page for page in _runtime() for _ in range(2)]
    else:
        pages = _pages()
        assert {json.loads(line)["reader"] for line in pages} == {"runtime", "panel", "cli"}
    state = _replay(pages)
    golden.check_json(GOLDEN_NAME, state)
    assert state["mismatches"] == []
    assert state["lines"] == len(state["fills"]) == 7
    cursor = state["state"]["cursor"]
    assert state["state"]["read_through"] == _last_empty_read_at(pages, cursor)


def test_the_recorded_day_has_three_symbols_partial_fills_and_a_base_asset_fee() -> None:
    fills = [row for line in _pages() for row in json.loads(line)["page"]["fills"]]
    unique = {row["fill_id"]: row for row in fills}
    assert len(unique) == 7
    assert {row["symbol"] for row in unique.values()} == {"BTCUSDT", "ETHUSDT", "SOLUSDT"}
    orders = [row["client_order_id"] for row in unique.values()]
    assert any(orders.count(order) > 1 for order in orders)
    assert any(row["symbol"].startswith(row["fee_currency"]) for row in unique.values())
