"""``bots needs``, ``bots shared-skills request|pending|approve|deny`` and the ``bots list``
status fields (UX11-12)."""

from __future__ import annotations

import contextlib
import json
import os
import sqlite3
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.cli.conftest import Out
from tests.cli.test_head_guard import _error, _run_pbt, _setup_org
from tests.python.fake_harness_plugin import made_harnesses
from vector_trading.server.app import create_app
from vector_trading.server.remote import RemoteConfig, RemoteState
from vector_trading.services.bots.audit import BotAudit
from vector_trading.services.bots.schedule_store import ScheduleStore
from vector_trading.services.chat import ChatStore, get_db_path
from vector_trading.services.settings import load_settings

__all__ = ["made_harnesses"]
pytestmark = pytest.mark.usefixtures("made_harnesses")

NEW_COMMANDS = (
    ["bots", "needs", "analyst"],
    ["bots", "shared-skills", "request", "analyst", "notes"],
    ["bots", "shared-skills", "pending"],
    ["bots", "shared-skills", "approve", "sr_000000000000"],
    ["bots", "shared-skills", "deny", "sr_000000000000"],
)


def _ok(out: Out) -> dict[str, Any]:
    assert out.code == 0, out.stderr + out.stdout
    envelope = out.json()
    assert envelope["ok"] is True
    return envelope["data"]


def _err(out: Out) -> dict[str, Any]:
    assert out.code == 1, out.stderr + out.stdout
    return out.json()["error"]


def _skill(name: str, description: str = "Notes.") -> str:
    return f"---\nname: {name}\ndescription: {description}\n---\n\n# Notes\n"


def _fail_a_run(home: Path) -> None:
    ScheduleStore(home, lambda: datetime.now(UTC)).append_run(
        {
            "run_id": "daily.20261122T040000Z",
            "bot_id": "analyst",
            "schedule_id": "daily",
            "trigger": "schedule",
            "actor": "scheduler",
            "due_at": "2026-11-22T04:00:00Z",
            "started_at": "2026-11-22T04:00:00Z",
            "finished_at": "2026-11-22T04:05:00Z",
            "status": "timeout",
            "reason": None,
            "late_seconds": 0,
            "missed_count": 0,
            "session_id": None,
            "message_id": None,
            "error": None,
            "duration_ms": 300000,
        }
    )


def test_needs_lists_closes_and_counts(pbt: Callable[..., Out], home: Path) -> None:
    _ok(pbt("bots", "create", "analyst", "--json"))
    assert _ok(pbt("bots", "needs", "analyst", "--json")) == {
        "bot_id": "analyst",
        "items": [],
        "total": 0,
        "closed": 0,
        "marked": 0,
    }
    _fail_a_run(home)
    BotAudit(home / "bots", lambda: datetime.now(UTC)).write(
        kind="refused", actor="bot:analyst", command="paper start", ok=False,
        code="BOT_CONFIRM_REQUIRED",
    )  # fmt: skip
    _ok(pbt("bots", "skills", "set", "analyst", "notes", "-", "--json", input=_skill("notes")))
    _ok(pbt("bots", "shared-skills", "request", "analyst", "notes", "--json"))

    listed = _ok(pbt("bots", "needs", "analyst", "--json"))
    assert sorted(item["kind"] for item in listed["items"]) == ["confirmation", "failed", "share"]
    failed = next(item for item in listed["items"] if item["kind"] == "failed")
    assert failed["title"] == "Schedule daily timeout"
    assert failed["at"] == "2026-11-22T04:05:00Z"

    text = pbt("bots", "needs", "analyst")
    assert text.code == 0
    assert "Run vth paper start" in text.stdout and "Share skill notes" in text.stdout

    seen = _ok(pbt("bots", "needs", "analyst", "--seen", "--json"))
    assert [item["kind"] for item in seen["items"]] == ["share"]
    assert (seen["closed"], seen["marked"]) == (2, 2)

    request_id = _ok(pbt("bots", "shared-skills", "pending", "--json"))["items"][0]["id"]
    _ok(pbt("bots", "shared-skills", "deny", request_id, "--json"))
    after = _ok(pbt("bots", "needs", "analyst", "--json"))
    assert (after["total"], after["closed"]) == (0, 3)
    assert _err(pbt("bots", "needs", "nobody", "--json"))["code"] == "BOT_NOT_FOUND"


def _asked(home: Path, answer: str, *, bot: str = "analyst", by_agent: bool = False) -> str:
    """A chat of the agent whose newest message is ``answer``; its session id."""
    store = ChatStore(get_db_path(home))
    session = store.create_session("claude", "haiku", title="Private title", bot_id=bot).id
    store.add_message(session, "user", "Look at VN30", files=[], by_agent=by_agent)
    store.add_message(session, "assistant", answer)
    return session


def _questions(pbt: Callable[..., Out], *options: str) -> list[dict[str, Any]]:
    items = _ok(pbt("bots", "needs", "analyst", *options, "--json"))["items"]
    return [item for item in items if item["kind"] == "question"]


def test_an_answer_that_ends_with_a_question_is_a_need_until_someone_writes(
    pbt: Callable[..., Out], home: Path
) -> None:
    _ok(pbt("bots", "create", "analyst", "--json"))
    assert _questions(pbt) == []  # no chat database yet, and none is made
    assert not get_db_path(home).exists()
    session = _asked(home, "VN30 has gaps.\n\nShall I fill them?  \n\n")
    _asked(home, "Whose chat?", bot="scout")
    store = ChatStore(get_db_path(home))
    answer = store.get_messages(session)[-1]

    [row] = _questions(pbt)
    text = pbt("bots", "needs", "analyst")

    assert row == {
        "id": f"question:{answer.id}",
        "kind": "question",
        "title": "Asks you something",
        "detail": "Shall I fill them?",
        "at": f"{answer.created_at[:19]}Z",
        "session": session,
        "command": None,
    }
    assert "Asks you something" in text.stdout
    store.add_message(session, "user", "Yes", files=[], by_agent=False)
    assert _questions(pbt) == []


def test_a_question_goes_when_it_is_seen_and_a_new_one_comes(
    pbt: Callable[..., Out], home: Path
) -> None:
    _ok(pbt("bots", "create", "analyst", "--json"))
    session = _asked(home, "Shall I start?")

    seen = _ok(pbt("bots", "needs", "analyst", "--seen", "--json"))
    assert (seen["items"], seen["marked"], seen["closed"]) == ([], 1, 1)
    assert _questions(pbt) == []

    store = ChatStore(get_db_path(home))
    store.add_message(session, "user", "Yes", files=[], by_agent=False)
    store.add_message(session, "assistant", "Started. Shall I stop at noon?")
    assert [row["detail"] for row in _questions(pbt)] == ["Started. Shall I stop at noon?"]


@pytest.mark.parametrize(
    ("answer", "detail"),
    [
        ("Go on\uff1f", "Go on\uff1f"),  # the full-width question mark
        ("Done.\nIs it right?\n```\nx = 1\n```\n", "Is it right?"),
        (f"{'a' * 300}?", "a" * 200),
        ("Is it right?\nI think so.", None),
        ("Look:\n```sql\nSELECT 1\n-- right?\n```", None),
        ("Look:\n~~~\n```\nright?\n~~~", None),
        ("Look:\n```\nnever closed?", None),
        ("Look:\n````\n```\nstill code?\n````\nDone.", None),
        ("", None),
    ],
)
def test_the_last_line_outside_a_code_block_decides(
    pbt: Callable[..., Out], home: Path, answer: str, detail: str | None
) -> None:
    _ok(pbt("bots", "create", "analyst", "--json"))
    _asked(home, answer)
    assert [row["detail"] for row in _questions(pbt)] == ([] if detail is None else [detail])


def test_a_question_to_another_agent_or_of_a_running_turn_is_no_need(
    pbt: Callable[..., Out], home: Path
) -> None:
    _ok(pbt("bots", "create", "analyst", "--json"))
    _asked(home, "Shall I tell you more?", by_agent=True)
    session = _asked(home, "Shall I go on?")
    at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    work = {"state": "working", "since": at, "beat": at, "pid": os.getpid(), "turn": "m_1"}
    store = ChatStore(get_db_path(home))
    store.change_work(session, lambda _work: work)
    assert _questions(pbt) == []

    store.change_work(session, lambda _work: {**work, "state": "done"})
    assert [row["session"] for row in _questions(pbt)] == [session]


def test_a_chat_database_from_before_gives_its_questions_and_is_not_changed(
    pbt: Callable[..., Out], home: Path
) -> None:
    _ok(pbt("bots", "create", "analyst", "--json"))
    _asked(home, "Shall I go on?")
    path = get_db_path(home)
    with contextlib.closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("ALTER TABLE messages DROP COLUMN by_agent;")
        conn.execute("ALTER TABLE sessions DROP COLUMN work_json;")
    before = path.read_bytes()

    assert [row["detail"] for row in _questions(pbt)] == ["Shall I go on?"]
    assert path.read_bytes() == before


def test_request_pending_approve_and_deny(pbt: Callable[..., Out], home: Path) -> None:
    _ok(pbt("bots", "create", "analyst", "--json"))
    _ok(pbt("bots", "skills", "set", "analyst", "notes", "-", "--json", input=_skill("notes")))

    made = _ok(pbt("bots", "shared-skills", "request", "analyst", "notes", "--json"))
    assert (made["action"], made["state"], made["bot_id"]) == ("add", "pending", "analyst")
    assert made["id"].startswith("sr_")
    pending = _ok(pbt("bots", "shared-skills", "pending", "--bot", "analyst", "--json"))
    assert [item["id"] for item in pending["items"]] == [made["id"]]
    assert pending["items"][0]["text"] == _skill("notes")
    assert "text" not in made
    assert made["id"] in pbt("bots", "shared-skills", "pending").stdout

    approved = _ok(pbt("bots", "shared-skills", "approve", made["id"], "--json"))
    assert approved["state"] == "approved"
    assert approved["shared"]["name"] == "notes"
    shown = _ok(pbt("bots", "shared-skills", "show", "notes", "--json"))
    assert shown["text"] == _skill("notes")
    assert _err(pbt("bots", "shared-skills", "approve", made["id"], "--json"))["code"] == (
        "BOT_INVALID"
    )

    removal = _ok(pbt("bots", "shared-skills", "request", "analyst", "notes", "--delete", "--json"))
    denied = _ok(pbt("bots", "shared-skills", "deny", removal["id"], "--json"))
    assert denied["state"] == "denied"
    assert _ok(pbt("bots", "shared-skills", "list", "--json"))["total"] == 1
    assert _ok(pbt("bots", "shared-skills", "pending", "--json"))["total"] == 0
    assert _err(pbt("bots", "shared-skills", "request", "analyst", "nope", "--json"))["code"] == (
        "BOT_INVALID"
    )
    assert not list((home / "bots" / ".shared").glob("requests.json.*"))


def test_a_worker_asks_for_itself_only_and_the_father_must_ask_to_approve(
    tmp_path: Path,
) -> None:
    home, _store, _departments = _setup_org(tmp_path)
    skill = home / "bots" / "scout" / ".agents" / "skills" / "notes"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(_skill("notes"), encoding="utf-8")

    asked = _run_pbt(
        "bots", "shared-skills", "request", "scout", "notes", "--json", home=home, bot_id="scout"
    )
    assert asked.returncode == 0, asked.stdout + asked.stderr
    request_id = json.loads(asked.stdout)["data"]["id"]
    other = _error(
        _run_pbt(
            "bots", "shared-skills", "request", "quant", "notes", "--json", home=home,
            bot_id="scout",
        )
    )  # fmt: skip
    assert other["code"] == "BOT_FORBIDDEN"
    own = _run_pbt("bots", "needs", "scout", "--json", home=home, bot_id="scout")
    assert own.returncode == 0, own.stdout + own.stderr
    assert json.loads(own.stdout)["data"]["items"][0]["kind"] == "share"
    marked = _error(
        _run_pbt("bots", "needs", "scout", "--seen", "--json", home=home, bot_id="scout")
    )
    assert marked["code"] == "BOT_FORBIDDEN"
    approve = _error(
        _run_pbt(
            "bots", "shared-skills", "approve", request_id, "--json", home=home, bot_id="father"
        )
    )
    assert approve["code"] == "BOT_CONFIRM_REQUIRED"
    denied = _run_pbt(
        "bots", "shared-skills", "deny", request_id, "--json", home=home, bot_id="father"
    )
    assert denied.returncode == 0, denied.stdout + denied.stderr
    assert not (home / "bots" / ".shared" / "skills").exists()


def test_bots_list_gains_replying_paused_and_last_spoke_at(
    pbt: Callable[..., Out], home: Path
) -> None:
    _ok(pbt("bots", "create", "analyst", "--json"))
    _ok(pbt("bots", "create", "helper", "--json"))
    _ok(pbt("bots", "schedules", "add", "helper", "daily", "-", "--cron", "0 8 * * *",
            "--paused", "--json", input="Report.\n"))  # fmt: skip
    _ok(pbt("bots", "disable", "analyst", "--json"))

    items = {item["id"]: item for item in _ok(pbt("bots", "list", "--json"))["items"]}

    assert {key: items["helper"][key] for key in ("replying", "paused", "last_spoke_at")} == {
        "replying": False,
        "paused": True,
        "last_spoke_at": None,
    }
    assert items["analyst"]["paused"] is False
    assert items["father"]["paused"] is False
    text = pbt("bots", "list").stdout
    rows = {line.split()[0]: line for line in text.splitlines()[1:]}
    assert "paused" in rows["helper"] and "off" in rows["analyst"] and "idle" in rows["father"]


@pytest.fixture
def phone(home: Path, pbt: Callable[..., Out]) -> Iterator[tuple[TestClient, dict[str, str]]]:
    _ok(pbt("bots", "create", "analyst", "--json"))
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    remote_app = create_app(settings, remote=RemoteConfig(name="pc", host="127.0.0.1", port=8765))
    with TestClient(remote_app) as client:
        state: RemoteState = remote_app.state.remote
        code = state.store.create_code(ttl_seconds=300)
        paired = client.post(
            "/api/v1/remote/pair",
            json={"code": code.code, "device_name": "Phone", "platform": "ios"},
        )
        assert paired.status_code == 200
        yield client, {"Authorization": f"Bearer {paired.json()['token']}"}


@pytest.mark.parametrize("argv", NEW_COMMANDS, ids=lambda argv: " ".join(argv[:3]))
def test_a_phone_is_refused_every_new_command(
    phone: tuple[TestClient, dict[str, str]], argv: list[str]
) -> None:
    client, headers = phone
    res = client.post("/api/v1/cli", headers=headers, json={"argv": argv})
    assert res.status_code == 403, argv
    assert res.json()["error"]["kind"] == "FORBIDDEN_COMMAND"


def test_the_list_fields_reach_a_phone(phone: tuple[TestClient, dict[str, str]]) -> None:
    client, headers = phone
    listed = client.post("/api/v1/cli", headers=headers, json={"argv": ["bots", "list"]})
    assert listed.status_code == 200
    item = listed.json()["data"]["items"][0]
    assert {"replying", "paused", "last_spoke_at", "description"} <= set(item)
