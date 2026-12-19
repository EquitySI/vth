"""The main's 30 s check of its workers (UX11-02): checking, reconnecting, unverifiable.

The unit tests drive :class:`NodeWatch` with a stand-in for the ``nodes ready`` call; the last
one pairs a real worker served over loopback (``two_homes``), stops it and watches the state.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tests.services.two_homes import TwoHomes
from vector_trading.services.remote import nodes, remote_dir
from vector_trading.services.remote.node_watch import LINKED, NodeWatch

NODE = "n_00000000000000ab"


def _home(tmp_path: Path, state: str = "connected") -> Path:
    home = tmp_path / "main"
    store = nodes.node_store(home)
    store.add(
        {
            "id": NODE,
            "name": "box",
            "url": "http://127.0.0.1:9",
            "fingerprint": None,
            "public_key": "k",
            "device_id": "d_1",
            "version": "0.1.0",
            "protocol": 1,
        },
        "t" * 43,
    )
    if state != "connected":
        store.checked(NODE, state, "set by the test")
    return home


class Asker:
    """Answers each ``nodes ready`` from a list and notes the stored state while it asks."""

    def __init__(self, home: Path, answers: list[str]) -> None:
        self.home = home
        self.answers = answers
        self.seen: list[str] = []

    def __call__(
        self, home: Path, node: dict[str, Any]
    ) -> tuple[str, str | None, dict[str, Any] | None]:
        stored = nodes.node_store(self.home).get(node["id"])
        self.seen.append(stored["state"] if stored else "-")
        answer = self.answers.pop(0)
        if answer == "connected":
            report = {"node_id": node["id"], "version": "0.1.0", "protocol": 1, "os": "Linux 6"}
            return "connected", None, report
        return answer, "did not answer (ConnectError)", None


def _state(home: Path) -> tuple[str, str | None]:
    found = nodes.node_store(home).get(NODE)
    assert found is not None
    return found["state"], found["reason"]


def test_a_connected_worker_that_stops_answering_reconnects_then_is_unverifiable(
    tmp_path: Path,
) -> None:
    home = _home(tmp_path)
    asker = Asker(home, ["connected"] + ["unverifiable"] * 5 + ["connected"])
    watch = NodeWatch(home, tries=5, asker=asker)
    watch.tick()
    assert _state(home) == ("connected", None)
    states = []
    for _ in range(5):
        watch.tick()
        states.append(_state(home))
    assert [s for s, _ in states] == ["reconnecting"] * 4 + ["unverifiable"]
    assert [r.split(":")[0] for _, r in states if r] == [
        "no answer to try 1 of 5",
        "no answer to try 2 of 5",
        "no answer to try 3 of 5",
        "no answer to try 4 of 5",
        "no answer to 5 tries",
    ]
    # Linked workers are asked as they are; an unverifiable one reads checking while asked.
    assert asker.seen[:6] == ["connected", "connected"] + ["reconnecting"] * 4
    watch.tick()
    assert asker.seen[6] == "checking"
    assert _state(home) == ("connected", None)


def test_a_worker_that_answers_again_starts_its_tries_over(tmp_path: Path) -> None:
    home = _home(tmp_path)
    answers = ["unverifiable", "unverifiable", "connected", "unverifiable"]
    watch = NodeWatch(home, tries=3, asker=Asker(home, answers))
    for _ in range(4):
        watch.tick()
    state, reason = _state(home)
    assert state == "reconnecting" and reason is not None
    assert reason.startswith("no answer to try 1 of 3")


def test_checking_ends_as_what_the_worker_answered(tmp_path: Path) -> None:
    home = _home(tmp_path, state="incompatible")
    asker = Asker(home, ["unverifiable", "incompatible"])
    watch = NodeWatch(home, asker=asker)
    watch.tick()
    assert _state(home)[0] == "unverifiable"
    watch.tick()
    assert asker.seen == ["checking", "checking"]
    assert _state(home)[0] == "incompatible"
    assert "checking" not in LINKED


def test_a_revoked_worker_is_not_asked_and_a_home_without_a_store_gets_none(
    tmp_path: Path,
) -> None:
    home = _home(tmp_path)
    nodes.node_store(home).revoke(NODE)
    asker = Asker(home, [])
    assert NodeWatch(home, asker=asker).tick() == []
    assert asker.seen == []
    empty = tmp_path / "empty"
    empty.mkdir()
    assert NodeWatch(empty, asker=asker).tick() == []
    assert not (empty / "remote").exists()


def test_the_thread_asks_at_once_and_stops(tmp_path: Path) -> None:
    home = _home(tmp_path)
    asker = Asker(home, ["connected"] * 50)
    watch = NodeWatch(home, interval=0.05, asker=asker)
    watch.start()
    try:
        deadline = 200
        while len(asker.seen) < 2 and deadline:
            deadline -= 1
            watch._stop.wait(0.05)
    finally:
        watch.stop()
    assert len(asker.seen) >= 2
    assert watch._thread is not None and not watch._thread.is_alive()


# -- a real worker over loopback ------------------------------------------------------------------


@pytest.fixture
def homes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TwoHomes]:
    made = TwoHomes(tmp_path, monkeypatch)
    try:
        yield made
    finally:
        made.stop()


def test_a_stopped_loopback_worker_reads_reconnecting_then_unverifiable(homes: TwoHomes) -> None:
    watch = NodeWatch(homes.main_home, tries=3)
    first = watch.tick()
    assert [(n["id"], n["state"]) for n in first] == [(homes.node["id"], "connected")]
    facts = first[0]["last_ready"]
    assert facts["os"] == nodes.os_name() and facts["capacity"] == 1
    seen_at = first[0]["last_ready_at"]

    homes.stop()
    states = [watch.tick()[0] for _ in range(3)]
    assert [n["state"] for n in states] == ["reconnecting", "reconnecting", "unverifiable"]
    assert "try 1 of 3" in states[0]["reason"] and "did not answer" in states[0]["reason"]
    # The facts stay as of the last good report; "verified" does not move.
    assert all(n["last_ready_at"] == seen_at for n in states)
    assert all(n["verified"] == first[0]["verified"] for n in states)
    listed = nodes.view(states[-1])
    assert listed["facts_current"] is False and listed["facts"]["os"] == nodes.os_name()
    assert (remote_dir(homes.main_home) / "remote.sqlite3").is_file()
