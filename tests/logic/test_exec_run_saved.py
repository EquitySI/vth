"""Recorded runs of the real execution runtime, each attempt a process that is really killed, against
the runs that the TLA+ model accepted (``saved/exec_run``). No TLA+ checker is needed here."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections import Counter
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

from logic.exec_record import STORIES, play
from logic.saved import ADVICE

TESTS = Path(__file__).resolve().parents[1]
SAVED = Path(__file__).parent / "saved" / "exec_run"
Events = list[dict[str, Any]]


@pytest.fixture(scope="module")
def recorded(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Events]:
    """What the recorder writes for the gate. It runs on its own, because it forks."""
    folder = tmp_path_factory.mktemp("runs")
    path = os.pathsep.join([str(TESTS), str(TESTS.parent)])
    command = [sys.executable, "-m", "logic.exec_record", str(folder)]
    subprocess.run(
        command, cwd=TESTS.parent, env={**os.environ, "PYTHONPATH": path}, check=True, timeout=100
    )
    return {
        file.stem: [json.loads(line) for line in file.read_text("utf-8").splitlines()]
        for file in folder.glob("*.ndjson")
    }


def difference(saved: Events, now: Events) -> str:
    """The first event that is not as saved."""
    for n in range(max(len(saved), len(now))):
        old, new = saved[n : n + 1], now[n : n + 1]
        if old != new:
            return f"event {n + 1}, expected {old}, got {new}"
    return ""


def test_saved_exec_runs(recorded: dict[str, Events]) -> None:
    saved = {file.stem: json.loads(file.read_text("utf-8")) for file in SAVED.glob("*.json")}
    assert sorted(saved) == sorted(recorded) == sorted(STORIES), ADVICE
    for name, events in recorded.items():
        wrong = difference(saved[name], events)
        assert not wrong, f"the run {name}, {wrong}. {ADVICE}"


def test_a_raised_death_tells_the_story_of_a_killed_process(recorded: dict[str, Events]) -> None:
    """The property tests raise their deaths; the recorded runs are killed. Both tell the same."""
    for name, events in recorded.items():
        wrong = difference(events, play(name, killed=False).events)
        assert not wrong, f"the run {name}, {wrong}"


def test_the_runs_die_at_every_step(recorded: dict[str, Events]) -> None:
    """A calm run of two slices dies after its plan row, after each send and after each other row."""
    calm = [event for event in recorded["calm"] if event["event"] in ("row", "submit")]
    before_a_death = [
        event
        for name, events in recorded.items()
        if name.startswith("dies_after_") and STORIES[name].algo == STORIES["calm"].algo
        for steps in [[event for event in events if event["event"] != "fill"]]
        for event, after in pairwise(steps)
        if after == {"event": "crash", "torn": False}
    ]
    assert Counter(map(str, before_a_death)) == Counter(map(str, calm))
