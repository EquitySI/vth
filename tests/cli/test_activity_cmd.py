"""``vth activity`` and the rows ``chat send`` and the guard write (Spec 30 section 14.14)."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from tests.cli.conftest import Out
from tests.cli.test_bots_guard import _run_pbt, _setup_home
from tests.cli.test_chat import PROMPT, _fake_cli, posix_only
from tests.cli.test_harness_program_caller import seed_harness
from tests.python.fake_harness_plugin import made_harnesses
from vector_trading.services import agent_events
from vector_trading.services.agent_events import AgentEvents
from vector_trading.services.chat.records import TurnWork, need_confirm

__all__ = ["made_harnesses"]
pytestmark = pytest.mark.usefixtures("made_harnesses")


def _record(home: Path, *args: Any, **fields: Any) -> None:
    events = AgentEvents(home, home / "data" / "vt.sqlite", lambda: datetime.now(UTC))
    assert events.record(*args, **fields) is not None


def _items(pbt: Callable[..., Out], *args: str) -> list[dict[str, Any]]:
    out = pbt("activity", "list", *args, "--json")
    assert out.code == 0, out.stderr + out.stdout
    items: list[dict[str, Any]] = out.json()["data"]["items"]
    return items


def test_list_and_read_in_text_and_json(pbt: Callable[..., Out], home: Path) -> None:
    _record(home, "failed", "scout", session="s_1")
    _record(home, "finished", "scout", session="s_1")

    text = pbt("activity", "list")
    assert text.code == 0
    assert "scout finished" in text.stdout
    assert "unread  2  total  2" in text.stdout
    listed = pbt("activity", "list", "--unread", "--limit", "1", "--agent", "scout", "--json")
    assert listed.json()["schema"] == "vt.activity.list.v1"
    assert [item["id"] for item in listed.json()["data"]["items"]] == ["ev_2"]

    read = pbt("activity", "read", "ev_1", "--through", "--json")
    assert read.json() == {
        "ok": True,
        "schema": "vt.activity.read.v1",
        "data": {"marked": 1, "unread": 1},
    }


@pytest.mark.parametrize(
    ("argv", "code"),
    [
        (("read", "ev_7"), "ACTIVITY_NOT_FOUND"),
        (("read", "ev_1", "ev_2"), "CONFIG_ERROR"),
        (("read", "nope"), "CONFIG_ERROR"),
        (("list", "--limit", "201"), "CONFIG_ERROR"),
    ],
)
def test_the_error_codes(pbt: Callable[..., Out], argv: tuple[str, ...], code: str) -> None:
    out = pbt("activity", *argv, "--json")
    assert out.code == 1
    assert out.json()["error"]["code"] == code


@posix_only
def test_a_failed_turn_and_a_long_one_are_told_once(
    pbt: Callable[..., Out], home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = _fake_cli(home, "claude")
    seed_harness(home, "claude", fake)
    sent = pbt("chat", "send", "--harness", "claude", "--new", "--json", "new", PROMPT)
    session = sent.json()["data"]["session"]["id"]
    assert _items(pbt) == []  # a short turn that ended well is not news

    monkeypatch.setattr(agent_events, "MIN_TURN_SECONDS", 0.0)
    pbt("chat", "send", session, PROMPT)
    (fake.parent / "mode").write_text("stderr", encoding="utf-8")
    pbt("chat", "send", session, PROMPT)

    items = _items(pbt)
    assert [(i["kind"], i["session"]) for i in items] == [
        ("failed", session),
        ("finished", session),
    ]
    assert [i["title"] for i in items] == ["A chat failed", "A chat finished"]
    assert PROMPT not in json.dumps(items)


@posix_only
@pytest.mark.parametrize("mode", ["", "stderr"])
def test_a_turn_another_agent_started_writes_no_row(
    pbt: Callable[..., Out], home: Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    seed_harness(home, "claude", _fake_cli(home, "claude", mode))
    monkeypatch.setattr(agent_events, "MIN_TURN_SECONDS", 0.0)
    monkeypatch.setenv("VT_BOT_ID", "father")
    pbt("chat", "send", "--harness", "claude", "--new", "new", PROMPT)
    monkeypatch.delenv("VT_BOT_ID")

    assert _items(pbt) == []


@posix_only
def test_a_long_turn_that_waits_for_a_confirmation_is_not_told_as_finished(
    pbt: Callable[..., Out], home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The guard's row told it when the command was refused."""
    seed_harness(home, "claude", _fake_cli(home, "claude"))
    monkeypatch.setattr(agent_events, "MIN_TURN_SECONDS", 0.0)
    needs = need_confirm("data download", datetime.now(UTC))

    class Waiting(TurnWork):
        def __enter__(self) -> TurnWork:
            work = super().__enter__()
            self._write(needs)
            return work

    monkeypatch.setattr("vector_trading.services.chat.records.TurnWork", Waiting)
    pbt("chat", "send", "--harness", "claude", "--new", "new", PROMPT)

    assert _items(pbt) == []


@pytest.mark.parametrize(("origin", "rows"), [("local", 1), ("remote", 1), ("schedule", 0)])
def test_a_refused_command_to_confirm_writes_one_row(
    tmp_path: Path, origin: str, rows: int
) -> None:
    """In a scheduled turn the schedule runner writes the row, so the guard writes none."""
    home, _ = _setup_home(tmp_path)
    argv = ("paper", "start", "--alpha", "my_secret_alpha", "--feed", "replay:x", "--json")

    refused = _run_pbt(*argv, home=home, bot_id="father", origin=origin)

    assert json.loads(refused.stdout)["error"]["code"] == "BOT_CONFIRM_REQUIRED"
    listed = _run_pbt("activity", "list", "--json", home=home, bot_id=None)
    items = json.loads(listed.stdout)["data"]["items"]
    assert [i["kind"] for i in items] == ["confirm"] * rows
    for item in items:
        assert item["details"] == {"command": "paper start"}
        assert "my_secret_alpha" not in json.dumps(item)


@pytest.mark.parametrize("argv", [("activity", "list"), ("activity", "read", "ev_1")])
def test_an_agent_cannot_read_or_mark_the_activity(tmp_path: Path, argv: tuple[str, ...]) -> None:
    home, _ = _setup_home(tmp_path)
    for bot_id in ("father", "analyst"):
        refused = _run_pbt(*argv, "--json", home=home, bot_id=bot_id)
        assert json.loads(refused.stdout)["error"]["code"] == "BOT_FORBIDDEN"
