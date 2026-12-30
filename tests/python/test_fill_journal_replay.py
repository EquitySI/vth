"""The recorded days of fill pages replay to their golden journal, also when pages repeat (DRIFT-03).

The runtime's reads are run alone, with every page delivered twice, and with the reads of two
other readers (the web panel's page 1 and a command from another cursor) interleaved. Each must
give the golden fills (every key but ``read_at``) and the golden state, one line per fill, and a
``read_through`` equal to the clock of the last empty page read at the stored cursor.

``dnse_days`` are 28 and 29 December of a made-up ``dnse-sandbox`` account (FINAL-7001). DNSE uses its
order numbers again, so 1001-100, 1001-300 and 1002-100 are fills of both days: 3 and 4 fills, 1,300
shares in 7 lines. The reads are those of the runtime, from the start to the end each time, two fills a
page. The end state is worked out from the pages: ``since`` is 00:00 UTC+7 of 29 December.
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


def _pages(name: str = "day") -> list[str]:
    text = (FOLDER / f"{name}.pages.jsonl").read_text(encoding="utf-8")
    return [line for line in text.splitlines() if line.strip()]


def _runtime() -> list[str]:
    return [line for line in _pages() if json.loads(line)["reader"] == "runtime"]


def _replay(pages: list[str], *options: str) -> Any:
    run = subprocess.run(
        [sys.executable, str(ENTRYPOINT), *options],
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


DNSE = ("--connector", "dnse-sandbox")


def _with_the_day_before(pages: list[str]) -> list[str]:
    """The same reads when each page of 29 December from the start lists 28 December's fills, too."""
    events = [json.loads(line) for line in pages]
    before = {
        fill["fill_id"]: fill
        for event in events
        for fill in event["page"]["fills"]
        if fill["at"] < "2026-12-28T17:00:00Z"
    }
    changed = 0
    for event in events:
        if event["at"] > "2026-12-28T17:00:00Z" and event["cursor"] is None:
            page = event["page"]
            page["fills"] = [*before.values(), *page["fills"]]
            last = page["fills"][-1]
            page["cursor"] = f"dnse1|{last['at'][:-1]}.000000Z|{last['fill_id']}"
            changed += 1
    assert (len(before), changed) == (3, 5)
    return [json.dumps(event) for event in events]


@pytest.mark.golden
@pytest.mark.parametrize(
    "delivery", ["once", "twice", "a new process for each page", "with the day before"]
)
def test_two_dnse_days_replay_to_the_golden_journal(
    delivery: str, golden: Any, tmp_path: Path
) -> None:
    pages = _pages("dnse_days")
    if delivery == "a new process for each page":
        states = [_replay([page], *DNSE, "--home", str(tmp_path)) for page in pages]
        assert [state["mismatches"] for state in states] == [[]] * len(pages)
        state = states[-1]
    elif delivery == "twice":
        state = _replay([page for page in pages for _ in range(2)], *DNSE)
    else:
        state = _replay(_with_the_day_before(pages) if "before" in delivery else pages, *DNSE)
    golden.check_json("fill_journal/dnse_days.golden.json", state)
    assert state["mismatches"] == []
    assert state["lines"] == len(state["fills"]) == 7
    assert sum(int(fill["qty"]) for fill in state["fills"]) == 1_300
    assert state["state"]["read_through"] == _last_empty_read_at(pages, state["state"]["cursor"])


def _with_another_price(pages: list[str], at: str) -> list[str]:
    """The same reads when the page read at ``at`` has its first fill, a known one, at one more."""
    events = [json.loads(line) for line in pages]
    (event,) = [event for event in events if event["at"] == at]
    fill = event["page"]["fills"][0]
    fill["price"] = str(int(fill["price"]) + 1)
    return [json.dumps(event) for event in events]


@pytest.mark.parametrize(
    ("at", "last_claim"),
    [
        # On 28 December: the 29th moves as before, and the end state is the golden one.
        ("2026-12-28T07:46:00Z", "2026-12-29T07:46:02Z"),
        # On 29 December: no later empty page of that day moves the claim.
        ("2026-12-29T03:05:00Z", "2026-12-29T02:17:01Z"),
    ],
)
def test_a_dnse_day_with_other_content_is_not_moved_over_in_the_replay(
    at: str, last_claim: str, tmp_path: Path
) -> None:
    golden = json.loads((FOLDER / "dnse_days.golden.json").read_text(encoding="utf-8"))
    pages = _with_another_price(_pages("dnse_days"), at)
    golden["state"]["read_through"] = last_claim
    assert _replay(pages, *DNSE) == golden
    # The same with a new process for the pages behind it.
    behind = 1 + next(n for n, line in enumerate(pages) if json.loads(line)["at"] == at)
    _replay(pages[:behind], *DNSE, "--home", str(tmp_path))
    assert _replay(pages[behind:], *DNSE, "--home", str(tmp_path)) == golden


def test_the_two_dnse_days_use_the_same_fill_ids() -> None:
    days: dict[str, set[str]] = {}
    for event in map(json.loads, _pages("dnse_days")):
        for fill in event["page"]["fills"]:
            days.setdefault(fill["at"][:10], set()).add(fill["fill_id"])
    assert sorted(days) == ["2026-12-28", "2026-12-29"]
    assert days["2026-12-28"] & days["2026-12-29"] == {"1001-100", "1001-300", "1002-100"}
