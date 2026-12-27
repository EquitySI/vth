"""What agents did or ask (Spec 30 section 14.14): where each kind is written, once, and the list
and the read marks shared with the alerts."""

from __future__ import annotations

import functools
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from tests.python.test_schedule_runner import (
    FakeChild,
    FakeSpawn,
    add_schedule,
    make_bot,
    request,
    result_event,
    running_line,
    session_event,
    start_and_finish,
)
from vector_trading.errors import ConfigError
from vector_trading.services.agent_events import ActivityNotFound, AgentEvents
from vector_trading.services.alerts import KEEP, AlertStore
from vector_trading.services.bots.content import BotContent
from vector_trading.services.bots.schedule_runner import Runner
from vector_trading.services.bots.schedule_store import ScheduleStore
from vector_trading.services.bots.share_requests import ShareRequests
from vector_trading.services.bots.store import BotStore
from vector_trading.services.chat.harnesses import get_db_path
from vector_trading.services.chat.records import TurnWork, need_confirm
from vector_trading.services.chat.store import ChatStore

NOW = datetime(2026, 12, 26, 5, 0, tzinfo=UTC)


class Clock:
    def __init__(self) -> None:
        self.value = NOW

    def __call__(self) -> datetime:
        return self.value


@pytest.fixture(autouse=True)
def _no_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("VT_DB_PATH", "VT_DATA_DIR", "VT_BOT_ID", "VT_BOT_ORIGIN"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def home(tmp_path: Path) -> Path:
    make_bot(tmp_path / "bots", "analyst")
    return tmp_path


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def events(home: Path, clock: Clock) -> AgentEvents:
    return AgentEvents(home, home / "data" / "vt.sqlite", clock)


def alert(home: Path, clock: Clock, name: str, bot: str | None = None) -> str:
    """One stored alert whose object is ``name``."""
    details = {} if bot is None else {"bot": bot}
    made = AlertStore(home / "data" / "vt.sqlite", clock).record(
        "run_failed", "warning", name, name, "/runs", f"{name} failed", "It failed.", details
    )
    assert made is not None
    return made


def kinds(events: AgentEvents) -> list[tuple[str, int]]:
    return [(item["kind"], item["count"]) for item in events.list()["items"]]


# -- one unread row per kind and object ----------------------------------------------------------


def test_an_event_is_a_fixed_sentence_with_the_agents_name(events: AgentEvents) -> None:
    made = events.record("confirm", "analyst", session="s_1", details={"command": "data download"})

    assert made == "ev_1"
    assert events.list() == {
        "unread": 1,
        "total": 1,
        "items": [
            {
                "type": "agent",
                "id": "ev_1",
                "kind": "confirm",
                "agent_id": "analyst",
                "session": "s_1",
                "title": "Analyst needs your confirmation",
                "details": {"command": "data download"},
                "at": "2026-12-26T05:00:00Z",
                "read": False,
                "count": 1,
            }
        ],
    }


def test_a_second_event_of_a_chat_replaces_the_unread_one_and_counts(events: AgentEvents) -> None:
    events.record("failed", "analyst", session="s_1")
    events.record("failed", "analyst", session="s_2")
    events.record("finished", "analyst", session="s_1")
    again = events.record("failed", "analyst", session="s_1")

    assert again == "ev_4"
    assert kinds(events) == [("failed", 2), ("finished", 1), ("failed", 1)]

    events.mark_read([str(again)])
    events.record("failed", "analyst", session="s_1")
    assert kinds(events)[0] == ("failed", 1)


def test_the_clean_up_is_the_one_of_the_alerts(events: AgentEvents, clock: Clock) -> None:
    events.record("failed", "analyst", session="read")
    events.mark_read(["ev_1"])
    events.record("failed", "analyst", session="unread")
    clock.value = NOW + timedelta(days=31)
    events.record("finished", "analyst", session="new")
    assert [item["session"] for item in events.list()["items"]] == ["new", "unread"]

    clock.value = NOW + timedelta(days=91)
    events.record("finished", "analyst", session="newest")
    assert [item["session"] for item in events.list()["items"]] == ["newest", "new"]


def test_at_most_500_events_are_kept(
    home: Path, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert KEEP == 500
    monkeypatch.setattr("vector_trading.services.agent_events.KEEP", 5)
    events = AgentEvents(home, home / "data" / "vt.sqlite", clock)
    for i in range(8):
        events.record("failed", "analyst", session=f"s_{i}")

    assert [item["id"] for item in events.list()["items"]] == [f"ev_{i}" for i in range(8, 3, -1)]


def test_a_write_that_fails_never_reaches_its_producer(home: Path, clock: Clock) -> None:
    (home / "file").write_text("x")
    assert AgentEvents(home, home / "file" / "vt.sqlite", clock).record("failed", "a1") is None


# -- the list and the read marks -----------------------------------------------------------------


def test_the_list_joins_alerts_and_events_newest_first(
    home: Path, clock: Clock, events: AgentEvents
) -> None:
    alert(home, clock, "one")
    clock.value += timedelta(minutes=1)
    events.record("finished", "analyst", session="s_1")
    clock.value += timedelta(minutes=1)
    alert(home, clock, "two", bot="analyst")
    events.mark_read(["al_1"])

    found = events.list()
    assert [item["id"] for item in found["items"]] == ["al_2", "ev_1", "al_1"]
    assert (found["unread"], found["total"]) == (2, 3)
    assert [i["id"] for i in events.list(unread=True)["items"]] == ["al_2", "ev_1"]
    assert [i["id"] for i in events.list(agent="analyst")["items"]] == ["al_2", "ev_1"]
    first = events.list(limit=1)
    assert ([i["id"] for i in first["items"]], first["total"]) == (["al_2"], 3)
    assert events.list(limit=0)["items"] == []
    for limit in (-1, 201):
        with pytest.raises(ConfigError):
            events.list(limit=limit)


def test_mark_all_read_stops_at_the_newest_shown_of_each_series(
    home: Path, clock: Clock, events: AgentEvents
) -> None:
    for i in range(3):
        alert(home, clock, f"run{i}")
        events.record("failed", "analyst", session=f"s_{i}")

    # Shown were al_2 and ev_1; al_3, ev_2 and ev_3 came later.
    assert events.mark_read(["al_2", "ev_1"], through=True) == {"marked": 3, "unread": 3}
    unread = [item["id"] for item in events.list(unread=True)["items"]]
    assert sorted(unread) == ["al_3", "ev_2", "ev_3"]
    assert events.mark_read(["ev_3"]) == {"marked": 1, "unread": 2}


def test_mark_all_read_works_when_the_newest_shown_was_replaced(events: AgentEvents) -> None:
    events.record("failed", "analyst", session="s_1")
    events.record("finished", "analyst", session="s_1")
    events.record("finished", "analyst", session="s_1")  # ev_2 is ev_3 now

    assert events.mark_read(["ev_2"], through=True) == {"marked": 1, "unread": 1}
    for ids, through in ((["ev_2"], False), (["ev_9"], True), (["al_1"], True)):
        with pytest.raises(ActivityNotFound):
            events.mark_read(ids, through=through)


@pytest.mark.parametrize("ids", [["ev_1", "ev_2"], ["x_1"], ["ev_"], ["ev_1 "], ["1"]])
def test_ids_of_another_form_are_refused(events: AgentEvents, ids: list[str]) -> None:
    with pytest.raises(ConfigError):
        events.mark_read(ids)


# -- the producers -------------------------------------------------------------------------------


def run_schedule(home: Path, clock: Clock, child: FakeChild) -> dict[str, Any]:
    return start_and_finish(Runner(home, clock, spawn=FakeSpawn(child)), request(home))


def test_a_schedules_run_writes_one_row(home: Path, clock: Clock, events: AgentEvents) -> None:
    add_schedule(home)
    ran = run_schedule(home, clock, FakeChild([session_event("s_9"), result_event("s_9", "m_9")]))

    assert ran["status"] == "ok"
    (item,) = events.list()["items"]
    assert (item["kind"], item["agent_id"], item["session"]) == ("finished", "analyst", "s_9")
    assert item["title"] == "Analyst: a scheduled run finished"
    assert item["details"] == {"schedule": "daily"}


def test_a_failed_schedules_run_writes_one_row(
    home: Path, clock: Clock, events: AgentEvents
) -> None:
    add_schedule(home)
    error = {"event": "error", "ok": False, "error": {"code": "CONFIG_ERROR", "message": "my text"}}
    ran = run_schedule(
        home, clock, FakeChild([session_event("s_9"), json.dumps(error)], exit_code=1)
    )

    assert ran["status"] == "failed"
    (item,) = events.list()["items"]
    assert (item["type"], item["kind"]) == ("agent", "failed")
    assert item["details"] == {"schedule": "daily", "code": "CONFIG_ERROR"}
    assert "my text" not in json.dumps(item)


def test_a_run_an_alert_tells_already_has_no_second_row(
    home: Path, clock: Clock, events: AgentEvents
) -> None:
    ran = run_schedule(home, clock, FakeChild())  # the schedule does not exist: nothing starts

    assert ran["status"] == "failed"
    assert [item["type"] for item in events.list()["items"]] == ["alert"]


def test_a_scheduled_turn_with_a_command_to_confirm_writes_that_one_row(
    home: Path, clock: Clock, events: AgentEvents
) -> None:
    add_schedule(home)
    store = ChatStore(get_db_path(home))
    session = store.create_session("claude", "haiku", bot_id="analyst", schedule_id="daily").id
    with TurnWork(functools.partial(store.change_work, session), "m_1"):
        store.change_work(session, need_confirm("data download", NOW))

    run_schedule(home, clock, FakeChild([session_event(session), result_event(session, "m_9")]))

    (item,) = events.list()["items"]
    assert (item["kind"], item["session"]) == ("confirm", session)
    assert item["details"] == {"schedule": "daily", "command": "data download"}


def test_an_interrupted_run_writes_one_row(home: Path, clock: Clock, events: AgentEvents) -> None:
    """The row is its alert (section 14.5), so there is no event beside it."""
    add_schedule(home)
    ScheduleStore(home, clock).append_run(running_line("daily.20261122T050000Z"))

    assert Runner(home, clock).repair() == 1
    (item,) = events.list()["items"]
    assert (item["type"], item["kind"], item["count"]) == ("alert", "run_failed", 1)
    assert item["details"]["schedule"] == "daily"
    assert item["details"]["code"] == "SCHEDULE_INTERRUPTED"


SKILL = "---\nname: notes\ndescription: My private words.\n---\nMore of my words.\n"


@pytest.mark.parametrize(("actor", "rows"), [("bot:analyst", 1), ("user", 0)])
def test_an_agents_share_request_writes_one_row(tmp_path: Path, actor: str, rows: int) -> None:
    store = BotStore(tmp_path, lambda: NOW, actor=actor)
    store.create("analyst", name="Analyst")
    BotContent(store).skills_set("analyst", "notes", SKILL)

    ShareRequests(store).request("analyst", "notes")

    items = AgentEvents(tmp_path, tmp_path / "data" / "vt.sqlite", lambda: NOW).list()["items"]
    assert len(items) == rows
    for item in items:
        assert item["kind"] == "share"
        assert item["title"] == "Analyst asks to share a skill"
        assert item["details"] == {"skill": "notes", "action": "add"}
