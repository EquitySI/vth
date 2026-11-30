"""The recorded day of submits and repeats replays to its golden end state (CAP-02).

The stream is run plain, with every event delivered twice, and with the three events up to each
one delivered again after it. The plain run must match the reviewed golden state, and the other two
must end in the plain state: a repeated id reaches the venue once, the caps count it once, and a
redelivered event decides as it did the first time.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / "tests" / "golden" / "connector_one_send"
GOLDEN_NAME = "connector_one_send/day.golden.json"
ENTRYPOINT = Path(__file__).resolve().with_name("connector_one_send_replay.py")


def _events() -> list[str]:
    text = (FOLDER / "day.events.jsonl").read_text(encoding="utf-8")
    return [line for line in text.splitlines() if line.strip()]


def _duplicate(events: list[str]) -> list[str]:
    return [event for event in events for _ in range(2)]


def _redeliver(events: list[str], back: int = 3) -> list[str]:
    out: list[str] = []
    for index, event in enumerate(events):
        out.append(event)
        out.extend(events[max(0, index - back + 1) : index + 1])
    return out


def _replay(events: list[str]) -> Any:
    run = subprocess.run(
        [sys.executable, str(ENTRYPOINT)],
        input="\n".join(events) + "\n",
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert run.returncode == 0, run.stderr[-2000:]
    return json.loads(run.stdout)


@pytest.fixture(scope="module")
def plain_state() -> Any:
    return _replay(_events())


@pytest.mark.golden
@pytest.mark.parametrize("mutation", ["none", "duplicate", "redeliver:3"])
def test_the_recorded_day_replays_to_the_golden_state(
    mutation: str, plain_state: Any, golden: Any
) -> None:
    if mutation == "none":
        golden.check_json(GOLDEN_NAME, plain_state)
        return
    events = _duplicate(_events()) if mutation == "duplicate" else _redeliver(_events())
    assert _replay(events) == plain_state
