"""Recorded runs of the real submit in two processes that are really killed, against the runs that the
TLA+ model accepted (``saved/send``). No TLA+ checker is needed here."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections import Counter
from decimal import Decimal
from functools import partial
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

from logic.caps_cases import RUN, SYMBOL, TARGET, Desk
from logic.saved import ADVICE
from logic.send_record import MOMENTS, PROCESSES, STORIES, play
from logic.send_world import Event, World, steps
from vector_trading.connectors.errors import ConnectorError
from vector_trading.connectors.models import OrderRequest, OrderType, Side

TESTS = Path(__file__).resolve().parents[1]
SAVED = Path(__file__).parent / "saved" / "send"
Events = list[Event]


def recorder(what: str) -> str:
    """It runs on its own, because it forks."""
    path = os.pathsep.join([str(TESTS), str(TESTS.parent)])
    command = [sys.executable, "-m", "logic.send_record", what]
    environment = {**os.environ, "PYTHONPATH": path}
    run = partial(subprocess.run, check=True, timeout=100, stdout=subprocess.PIPE, text=True)
    return run(command, cwd=TESTS.parent, env=environment).stdout


@pytest.fixture(scope="module")
def recorded(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Events]:
    """What the recorder writes for the gate."""
    folder = tmp_path_factory.mktemp("runs")
    recorder(str(folder))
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


def test_saved_send_runs(recorded: dict[str, Events]) -> None:
    saved = {file.stem: json.loads(file.read_text("utf-8")) for file in SAVED.glob("*.json")}
    assert sorted(saved) == sorted(recorded) == sorted(STORIES), ADVICE
    for name, events in recorded.items():
        wrong = difference(saved[name], events)
        assert not wrong, f"the run {name}, {wrong}. {ADVICE}"


def test_a_raised_death_tells_the_story_of_a_killed_sender(recorded: dict[str, Events]) -> None:
    """The drawn stories raise their deaths; the recorded runs are killed. Both tell the same."""
    with steps():
        world = World(PROCESSES)
        try:
            for name, events in recorded.items():
                wrong = difference(events, play(world, name))
                assert not wrong, f"the run {name}, {wrong}"
                assert not world.wrong, f"the run {name}, {world.wrong}"
        finally:
            world.close()


def test_the_send_dies_at_every_step(recorded: dict[str, Events]) -> None:
    """The first order of a calm run dies after its ask and after each step but the last one."""
    calm = recorded["calm"]
    told = [event["event"] for event in calm].index("told")
    before_a_death = [
        event
        for name, events in recorded.items()
        if name.startswith("dies_before_")
        for event, after in pairwise(events)
        if after == {"event": "crash", "process": 1, "cut": False}
    ]
    assert Counter(map(str, before_a_death)) == Counter(map(str, calm[1 : told - 1]))


@pytest.fixture(scope="module")
def deaths() -> dict[str, Event]:
    """What became of one order of two processes, for each step before which one was killed."""
    return json.loads(recorder("--deaths"))


@pytest.mark.parametrize("moment", MOMENTS)
def test_two_processes_and_a_death_at_any_step_give_the_venue_one_write(
    deaths: dict[str, Event], moment: str
) -> None:
    """Both submit ``p-0001``; the first one is killed before the step, comes back and asks again."""
    done = deaths[moment]
    assert not done["wrong"], done["wrong"]
    # Its line was in the journal and it had not left: it never leaves, and the answer says so.
    lost = moment in ("sync", "folder", "submit")
    sent = [] if lost else ["p-0001"]
    assert (done["requests"], done["then"]) == (sent, [*sent, "p-0002"])
    if lost or moment == "row":  # the answer of the venue died with the process
        assert done["said"] == ["unknown", "unknown"]
    else:
        assert done["said"] == ["duplicate" if moment == "leave" else "acked", "duplicate"]


@pytest.mark.parametrize("fault", [None, "rejected", "unavailable", "rate_limited", "halted"])
def test_one_submit_call_of_the_connector_is_one_venue_write_at_most(fault: str | None) -> None:
    """The guard of A-CON-1 on the core's fake; a plugin has the contract suite for it."""
    desk = Desk()
    try:
        venue: Any = desk.service._open[TARGET]
        order = OrderRequest("a-1", SYMBOL, Side.BUY, OrderType.LIMIT, Decimal(1), Decimal(10))
        if fault is not None:
            venue.transport.inject(fault)
        before = venue.transport.writes
        try:
            RUN(venue.submit(order))
        except ConnectorError:
            assert fault is not None
        first = venue.transport.writes - before
        assert first <= 1
        if fault is None:
            assert (first, RUN(venue.submit(order)).duplicate) == (1, True)
            assert venue.transport.writes == before + 1
    finally:
        desk.close()
