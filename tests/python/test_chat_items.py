"""Transcript items of a chat turn: what the drivers read, the cap, redaction, order and stop."""

from __future__ import annotations

import contextlib
import json
import sqlite3
import stat
import sys
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from vector_trading.services.chat import ChatStore
from vector_trading.services.chat import items as chat_items
from vector_trading.services.chat.drivers.agy import AntigravityDriver
from vector_trading.services.chat.drivers.base import ModelInfo, SendRequest
from vector_trading.services.chat.drivers.claude import ClaudeDriver
from vector_trading.services.chat.drivers.codex import CodexDriver
from vector_trading.services.chat.items import (
    MAX_ITEM_BYTES,
    MAX_ITEMS,
    STOPPED,
    Transcript,
    session_items,
)
from vector_trading.services.chat.records import activity_of, stamp

SECRET = "sk-live-4f9a8b7c6d5e4f3a2b1c"  # noqa: S105 (a fake key the tests look for)
BEARER = "Bearer 9f8e7d6c5b4a39281706f5e4d3c2b1a0"
HOME = Path("/home/u/vth")

#: A Claude Code ``stream-json`` turn (``--verbose --include-partial-messages``): thinking, a shell
#: call whose output holds a key, a subagent, a call made inside that subagent, then the reply.
CLAUDE_STREAM = [
    {"type": "system", "subtype": "init", "session_id": "c-1", "model": "claude-haiku-5-5"},
    {
        "type": "stream_event",
        "event": {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "thinking_delta", "thinking": "I should list"},
        },
        "parent_tool_use_id": None,
        "session_id": "c-1",
    },
    {
        "type": "assistant",
        "message": {
            "id": "msg_01",
            "role": "assistant",
            "content": [
                {"type": "thinking", "thinking": "I should list the runs.", "signature": "Eq"}
            ],
        },
        "parent_tool_use_id": None,
        "session_id": "c-1",
    },
    {
        "type": "assistant",
        "message": {
            "id": "msg_01",
            "role": "assistant",
            "content": [
                {
                    "type": "tool_use",
                    "id": "toolu_01A",
                    "name": "Bash",
                    "input": {
                        "command": f"curl -H 'Authorization: {BEARER}' {HOME}/runs",
                        "description": "List runs",
                    },
                }
            ],
        },
        "parent_tool_use_id": None,
        "session_id": "c-1",
    },
    {
        "type": "user",
        "message": {
            "role": "user",
            "content": [
                {
                    "tool_use_id": "toolu_01A",
                    "type": "tool_result",
                    "content": f"r_1 ok\nOPENAI_API_KEY={SECRET}\nr_2 ok",
                    "is_error": False,
                }
            ],
        },
        "parent_tool_use_id": None,
        "session_id": "c-1",
    },
    {
        "type": "assistant",
        "message": {
            "id": "msg_02",
            "role": "assistant",
            "content": [
                {
                    "type": "tool_use",
                    "id": "toolu_01B",
                    "name": "Task",
                    "input": {
                        "description": "Check the data",
                        "prompt": "Look at the gaps in VN30.",
                        "subagent_type": "researcher",
                    },
                }
            ],
        },
        "parent_tool_use_id": None,
        "session_id": "c-1",
    },
    {
        "type": "assistant",
        "message": {
            "id": "msg_03",
            "role": "assistant",
            "content": [
                {"type": "tool_use", "id": "toolu_01C", "name": "Read", "input": {"file_path": "x"}}
            ],
        },
        "parent_tool_use_id": "toolu_01B",
        "session_id": "c-1",
    },
    {
        "type": "user",
        "message": {
            "role": "user",
            "content": [
                {
                    "tool_use_id": "toolu_01B",
                    "type": "tool_result",
                    "content": [{"type": "text", "text": "No gaps."}],
                }
            ],
        },
        "parent_tool_use_id": None,
        "session_id": "c-1",
    },
    {
        "type": "stream_event",
        "event": {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "text_delta", "text": "Done."},
        },
        "parent_tool_use_id": None,
        "session_id": "c-1",
    },
    {
        "type": "assistant",
        "message": {"id": "msg_04", "content": [{"type": "text", "text": "Done."}]},
        "parent_tool_use_id": None,
        "session_id": "c-1",
    },
    {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "result": "Done.",
        "session_id": "c-1",
        "usage": {"input_tokens": 10, "output_tokens": 5},
    },
]

#: A ``codex exec --json`` turn: reasoning, a command, a file change, a failed MCP call, a warning
#: item, a message to another vth agent, then the reply.
CODEX_STREAM = [
    {"type": "thread.started", "thread_id": "t-1"},
    {"type": "turn.started"},
    {"type": "item.completed", "item": {"id": "item_0", "type": "reasoning", "text": "**Plan**"}},
    {
        "type": "item.started",
        "item": {
            "id": "item_1",
            "type": "command_execution",
            "command": f"bash -lc 'export api_key={SECRET}; vth runs list'",
            "aggregated_output": "",
            "exit_code": None,
            "status": "in_progress",
        },
    },
    {
        "type": "item.completed",
        "item": {
            "id": "item_1",
            "type": "command_execution",
            "command": f"bash -lc 'export api_key={SECRET}; vth runs list'",
            "aggregated_output": f"r_1 ok\ntoken: {SECRET}\n",
            "exit_code": 0,
            "status": "completed",
        },
    },
    {
        "type": "item.completed",
        "item": {
            "id": "item_2",
            "type": "file_change",
            "changes": [{"path": f"{HOME}/alphas/momo.py", "kind": "update"}],
            "status": "completed",
        },
    },
    {
        "type": "item.started",
        "item": {
            "id": "item_3",
            "type": "mcp_tool_call",
            "server": "docs",
            "tool": "search",
            "arguments": {"q": "momentum"},
            "status": "in_progress",
        },
    },
    {
        "type": "item.completed",
        "item": {
            "id": "item_3",
            "type": "mcp_tool_call",
            "server": "docs",
            "tool": "search",
            "arguments": {"q": "momentum"},
            "error": {"message": "server down"},
            "status": "failed",
        },
    },
    {"type": "item.completed", "item": {"id": "item_4", "type": "error", "message": "Retrying."}},
    {
        "type": "item.completed",
        "item": {
            "id": "item_5",
            "type": "command_execution",
            "command": "bash -lc 'vth chat send --bot researcher --new \"check VN30\"'",
            "aggregated_output": "VN30 has no gaps.",
            "exit_code": 0,
            "status": "completed",
        },
    },
    {"type": "item.completed", "item": {"id": "item_6", "type": "agent_message", "text": "Done."}},
    {"type": "turn.completed", "usage": {"input_tokens": 20, "output_tokens": 4}},
]


def _clock() -> datetime:
    return datetime(2026, 12, 19, 8, 30, tzinfo=UTC)


def _fake_cli(folder: Path, name: str, stream: list[dict[str, Any]]) -> Path:
    """A harness program that prints a recorded stream; ``--version`` prints a version."""
    (folder / "stream.jsonl").write_text(
        "".join(json.dumps(frame) + "\n" for frame in stream), encoding="utf-8"
    )
    fake = folder / name
    fake.write_text(
        f"#!{sys.executable}\n"
        "import sys, pathlib\n"
        "if '--version' in sys.argv:\n"
        "    print('1.0.0')\n"
        "    sys.exit(0)\n"
        "sys.stdout.write((pathlib.Path(__file__).parent / 'stream.jsonl').read_text())\n",
        encoding="utf-8",
    )
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    return fake


def _items_of(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    transcript = Transcript(home=HOME, clock=_clock)
    for event in events:
        if event["event"] in chat_items.ITEM_EVENTS:
            transcript.add(event)
    return transcript.items


@pytest.mark.skipif(sys.platform == "win32", reason="the fake harness is a script")
def test_the_claude_driver_sends_reasoning_tools_and_agents_in_order(tmp_path: Path) -> None:
    fake = _fake_cli(tmp_path, "claude", CLAUDE_STREAM)
    events = list(ClaudeDriver().send(str(fake), SendRequest(prompt="hi", session_id="s")))

    names = [e["event"] for e in events]
    assert names == ["reasoning", "tool", "tool", "agent", "agent", "delta", "result"]
    assert events[-1]["response"] == "Done."
    items = _items_of(events)
    assert [(i["kind"], i.get("state")) for i in items] == [
        ("reasoning", None),
        ("tool", "done"),
        ("agent", "replied"),
    ]
    assert items[0]["text"] == "I should list the runs."
    assert items[1]["name"] == "Bash"
    assert items[1]["output"].startswith("r_1 ok")
    assert items[2]["name"] == "researcher"
    assert items[2]["text"] == "Check the data"
    assert items[2]["reply"] == "No gaps."


@pytest.mark.skipif(sys.platform == "win32", reason="the fake harness is a script")
def test_the_codex_driver_sends_reasoning_tools_notices_and_agents(tmp_path: Path) -> None:
    fake = _fake_cli(tmp_path, "codex", CODEX_STREAM)
    events = list(CodexDriver().send(str(fake), SendRequest(prompt="hi", session_id="s")))

    assert [e["event"] for e in events] == [
        "reasoning", "tool", "tool", "tool", "tool", "tool", "notice", "agent", "delta", "result",
    ]  # fmt: skip
    items = _items_of(events)
    assert [(i["kind"], i.get("name"), i.get("state")) for i in items] == [
        ("reasoning", None, None),
        ("tool", "shell", "done"),
        ("tool", "edit", "done"),
        ("tool", "docs.search", "failed"),
        ("notice", None, None),
        ("agent", "researcher", "replied"),
    ]
    assert items[2]["input"] == "update momo.py"
    assert items[3]["output"] == "server down"
    assert items[4]["text"] == "Retrying."
    assert items[5]["reply"] == "VN30 has no gaps."


@pytest.mark.skipif(sys.platform == "win32", reason="the fake harness is a script")
def test_other_harnesses_send_text_only(tmp_path: Path) -> None:
    stream = [
        {"event": "init", "conversation_id": "c", "init": {"model": "m"}},
        {"event": "step_update", "step_update": {"conversation_id": "c", "text_delta": "hi"}},
        {"event": "result", "result": {"conversation_id": "c", "status": "SUCCESS"}},
    ]
    fake = _fake_cli(tmp_path, "agy", stream)
    request = SendRequest(prompt="hi", session_id="s", model="m")
    events = list(AntigravityDriver().send(str(fake), request))
    assert not [e for e in events if e["event"] in chat_items.ITEM_EVENTS]


def test_a_secret_in_a_tool_input_or_output_is_never_kept_or_streamed() -> None:
    transcript = Transcript(home=HOME, clock=_clock)
    streamed = [
        transcript.add(
            {
                "event": "tool",
                "key": "t1",
                "name": "Bash",
                "input": f"curl -H 'Authorization: {BEARER}' --data api_key={SECRET}",
                "state": "running",
            }
        ),
        transcript.add(
            {
                "event": "tool",
                "key": "t1",
                "state": "done",
                "output": f"line one\nexport OPENAI_KEY={SECRET}\npassword = hunter22",
            }
        ),
        transcript.add({"event": "reasoning", "text": f"The key is {SECRET}."}),
        transcript.add({"event": "agent", "key": "a", "name": "x", "text": BEARER}),
        transcript.add({"event": "notice", "message": f"token={SECRET}"}),
    ]
    kept = json.dumps(transcript.items)
    sent = json.dumps(streamed)
    for text in (kept, sent):
        assert SECRET not in text
        assert "9f8e7d6c5b4a39281706f5e4d3c2b1a0" not in text
        assert "hunter22" not in text
        assert "line one" in text
    assert transcript.items[0]["output"].startswith("line one\n")


def test_absolute_paths_become_plain_like_page_context() -> None:
    transcript = Transcript(home=HOME, clock=_clock)
    item = transcript.add(
        {"event": "tool", "key": "t", "name": "Read", "input": f"{HOME}/alphas/momo.py"}
    )
    other = transcript.add(
        {"event": "tool", "key": "u", "name": "Read", "input": "/etc/vth/private/notes.txt"}
    )
    assert item is not None and other is not None
    assert item["input"] == "alphas/momo.py"
    assert other["input"] == "notes.txt"


def _ticks(*seconds: float) -> Callable[[], float]:
    """A clock that gives these seconds, one a call."""
    moments = iter(seconds)
    return lambda: next(moments)


def test_items_keep_their_order_and_a_tool_is_updated_in_place() -> None:
    transcript = Transcript(home=None, clock=_clock, ticks=_ticks(10.0, 11.2504))
    transcript.add({"event": "reasoning", "text": "first"})
    first = transcript.add({"event": "tool", "key": "t", "name": "Bash", "input": "ls"})
    transcript.add({"event": "notice", "message": "between"})
    done = transcript.add({"event": "tool", "key": "t", "state": "done", "output": "a b"})

    assert first is not None and done is not None
    assert done["id"] == first["id"]
    assert [(i["id"], i["kind"]) for i in transcript.items] == [
        ("1", "reasoning"),
        ("2", "tool"),
        ("3", "notice"),
    ]
    assert transcript.items[1] == {
        "id": "2",
        "kind": "tool",
        "at": "2026-12-19T08:30:00Z",
        "name": "Bash",
        "input": "ls",
        "state": "done",
        "output": "a b",
        "ms": 1250,
    }


def test_the_time_of_a_call_runs_from_its_start_to_its_first_end() -> None:
    transcript = Transcript(home=None, clock=_clock, ticks=_ticks(5.0, 6.0, 6.5, 9.0))
    first = transcript.add({"event": "tool", "key": "a", "name": "Bash"})
    transcript.add({"event": "tool", "key": "b", "name": "Read", "state": "running"})
    transcript.add({"event": "tool", "key": "a", "state": "running", "output": "half"})
    failed = transcript.add({"event": "tool", "key": "a", "state": "failed"})
    again = transcript.add({"event": "tool", "key": "a", "state": "done", "output": "late"})
    done = transcript.add({"event": "tool", "key": "b", "state": "done"})

    assert first is not None and "ms" not in first
    assert failed is not None and failed["ms"] == 1500
    assert again is not None and again["ms"] == 1500
    assert done is not None and done["ms"] == 3000


def test_a_call_whose_start_was_not_seen_and_other_rows_have_no_time() -> None:
    transcript = Transcript(home=None, clock=_clock)
    transcript.add({"event": "tool", "key": "t", "name": "edit", "state": "done"})
    transcript.add({"event": "tool", "key": "t", "state": "done", "output": "again"})
    transcript.add({"event": "agent", "key": "a", "name": "scout", "text": "go"})
    transcript.add({"event": "agent", "key": "a", "state": "done", "reply": "ok"})
    transcript.add({"event": "reasoning", "text": "hm"})
    assert not [item for item in transcript.items if "ms" in item]


def test_at_most_200_items_are_kept_and_later_ones_are_not_streamed() -> None:
    transcript = Transcript(home=None, clock=_clock)
    transcript.add({"event": "tool", "key": "t0", "name": "Bash", "input": "x"})
    for n in range(1, MAX_ITEMS + 20):
        transcript.add({"event": "reasoning", "text": f"step {n}"})
    assert MAX_ITEMS == 200
    assert len(transcript.items) == MAX_ITEMS
    assert transcript.items[-1]["text"] == f"step {MAX_ITEMS - 1}"
    assert transcript.add({"event": "reasoning", "text": "late"}) is None
    # A call kept before the cap still gets its result.
    done = transcript.add({"event": "tool", "key": "t0", "state": "done", "output": "ok"})
    assert done is not None and done["state"] == "done"
    assert transcript.items[0]["state"] == "done"


def test_each_item_is_at_most_4_kib() -> None:
    transcript = Transcript(home=None, clock=_clock)
    huge = "é" * 200_000
    items = [
        transcript.add({"event": "reasoning", "text": huge}),
        transcript.add(
            {"event": "tool", "key": "t", "name": "n" * 5000, "input": huge, "output": huge}
        ),
        transcript.add({"event": "agent", "key": "a", "name": "x", "text": huge, "reply": huge}),
        transcript.add({"event": "notice", "message": huge}),
    ]
    assert MAX_ITEM_BYTES == 4096
    for item in [*items, *transcript.items]:
        assert item is not None
        size = len(json.dumps(item, ensure_ascii=False).encode("utf-8"))
        assert size <= MAX_ITEM_BYTES
    assert transcript.items[0]["text"].endswith("…")


def test_a_stopped_turn_ends_with_stopped_by_you_even_at_the_cap() -> None:
    transcript = Transcript(home=None, clock=_clock)
    transcript.add({"event": "tool", "key": "t", "name": "Bash", "input": "sleep 60"})
    transcript.stop()
    assert transcript.items[-1]["kind"] == "notice"
    assert transcript.items[-1]["text"] == STOPPED == "Stopped by you"
    assert transcript.items[0]["state"] == "running"

    full = Transcript(home=None, clock=_clock)
    for n in range(MAX_ITEMS + 5):
        full.add({"event": "reasoning", "text": str(n)})
    full.stop()
    assert len(full.items) == MAX_ITEMS
    assert full.items[-1]["text"] == STOPPED


def test_items_are_stored_with_the_turn_and_read_back_in_order(tmp_path: Path) -> None:
    db = tmp_path / "chat.sqlite3"
    store = ChatStore(db)
    session = store.create_session(harness="claude", model="haiku", title="t")
    first = store.add_message(session.id, role="user", content="one")
    store.add_message(session.id, role="assistant", content="a")
    second = store.add_message(session.id, role="user", content="two")

    turn_one = Transcript(home=None, clock=_clock)
    turn_one.add({"event": "reasoning", "text": "r1"})
    turn_one.save(db, first.id)
    turn_two = Transcript(home=None, clock=_clock)
    turn_two.add({"event": "tool", "key": "t", "name": "Bash", "input": "ls"})
    turn_two.stop()
    turn_two.save(db, second.id)

    found = session_items(db, session.id)
    assert [(i["message_id"], i["kind"]) for i in found] == [
        (first.id, "reasoning"),
        (second.id, "tool"),
        (second.id, "notice"),
    ]
    assert session_items(db, "missing") == []


def _running_question(tmp_path: Path, **work: Any) -> tuple[Path, str, str]:
    """A stored question whose turn left a call running, and what the chat's work says."""
    store = ChatStore(tmp_path / "chat.sqlite3")
    session = store.create_session(harness="claude", model="haiku", title="t")
    asked = store.add_message(session.id, role="user", content="one")
    transcript = Transcript(home=None, clock=_clock)
    transcript.add({"event": "tool", "key": "d", "name": "Read", "state": "done"})
    transcript.add({"event": "tool", "key": "t", "name": "Bash", "input": "ls"})
    transcript.save(store.db_path, asked.id)
    beat = stamp(_clock())
    stored = {
        "state": "working",
        "beat": beat,
        "pid": 2**30,
        "turn": asked.id,
        "since": beat,
        **work,
    }
    store.change_work(session.id, lambda _work: stored)
    return store.db_path, session.id, asked.id


@pytest.mark.parametrize(
    ("work", "age", "state"),
    [
        ({}, 1, "running"),
        ({}, 31, "failed"),  # killed: no heartbeat and no process
        ({"state": "done"}, 1, "failed"),
        ({"state": "failed"}, 1, "failed"),
        ({"turn": "m_later"}, 1, "failed"),
    ],
)
def test_a_running_call_of_a_turn_that_no_longer_runs_is_given_as_failed(
    tmp_path: Path, work: dict[str, Any], age: int, state: str
) -> None:
    db_path, session, asked = _running_question(tmp_path, **work)

    found = session_items(db_path, session, _clock() + timedelta(seconds=age))

    assert [(i["message_id"], i["state"]) for i in found] == [(asked, "done"), (asked, state)]


def test_rows_are_stored_again_only_after_a_change(tmp_path: Path) -> None:
    store = ChatStore(tmp_path / "chat.sqlite3")
    session = store.create_session(harness="claude", model="haiku", title="t")
    asked = store.add_message(session.id, role="user", content="one")
    transcript = Transcript(home=None, clock=_clock)

    def stored() -> list[str]:
        """The ids of the stored rows, which are then taken away: a new write puts them back."""
        found = [item["id"] for item in session_items(store.db_path, session.id)]
        with contextlib.closing(sqlite3.connect(store.db_path)) as conn, conn:
            conn.execute("UPDATE messages SET items_json = NULL;")
        return found

    transcript.save_changed(store.db_path, asked.id)
    assert stored() == []
    transcript.add({"event": "tool", "key": "t", "name": "Bash"})
    transcript.save_changed(store.db_path, asked.id)
    assert stored() == ["1"]
    transcript.save_changed(store.db_path, asked.id)
    assert stored() == []
    transcript.add({"event": "tool", "key": "t", "state": "done"})
    transcript.save_changed(store.db_path, asked.id)
    assert stored() == ["1"]


def test_a_write_of_the_rows_that_fails_is_done_again(tmp_path: Path) -> None:
    store = ChatStore(tmp_path / "chat.sqlite3")
    session = store.create_session(harness="claude", model="haiku", title="t")
    asked = store.add_message(session.id, role="user", content="one")
    transcript = Transcript(home=None, clock=_clock)
    transcript.add({"event": "reasoning", "text": "r"})

    with pytest.raises(sqlite3.Error):
        transcript.save_changed(tmp_path / "missing" / "chat.sqlite3", asked.id)
    transcript.save_changed(store.db_path, asked.id)

    assert [item["text"] for item in session_items(store.db_path, session.id)] == ["r"]


def test_harness_models_carry_a_context_window(tmp_path: Path) -> None:
    claude = ClaudeDriver().list_models("claude").items
    assert all(m.context_window == 200_000 for m in claude)
    assert claude[0].to_dict()["context_window"] == 200_000

    catalog = [
        {"slug": "gpt-6.1-sol", "display_name": "GPT-6.1 Sol", "context_window": 500_000},
        {"slug": "gpt-x", "display_name": "GPT X"},
    ]
    parsed = CodexDriver()._parse_codex_models_json(catalog)
    assert [m.context_window for m in parsed] == [500_000, None]
    assert parsed[1].to_dict()["context_window"] is None

    assert ModelInfo("m", "M").to_dict()["context_window"] is None


def test_a_long_text_cut_before_redaction_leaves_no_part_of_a_token() -> None:
    token = "Zq7" * 30  # a long run of token characters: redacted only when whole
    for kept in (5, 20, 39):  # characters of the token before the read stops
        secret_line = "password = " + "p" * (2000 - kept - len("password = ") - 1)
        transcript = Transcript(home=None, clock=_clock)
        item = transcript.add(
            {"event": "tool", "key": "t", "name": "Bash", "output": f"{secret_line}\n{token}"}
        )
        assert item is not None
        assert "Zq7" not in item["output"]
        assert "p" * 10 not in item["output"]


@pytest.mark.parametrize("odd", [None, 1, True, "text", [1, None], {"a": 1}])
def test_frames_of_an_unexpected_shape_never_fail_the_turn(odd: Any) -> None:
    transcript = Transcript(home=None, clock=_clock)
    fields = ("id", "text", "message", "command", "aggregated_output", "changes", "status",
              "exit_code", "server", "tool", "arguments", "result", "error", "query")  # fmt: skip
    kinds = (
        "reasoning",
        "error",
        "command_execution",
        "file_change",
        "mcp_tool_call",
        "web_search",
    )
    for kind in kinds:
        for frame in ("item.started", "item.completed"):
            for event in chat_items.codex_events(
                frame, {**dict.fromkeys(fields, odd), "type": kind}
            ):
                transcript.add(event)
    blocks = [{"type": t, "id": odd, "name": odd, "input": odd, "tool_use_id": odd,
               "content": odd, "thinking": odd} for t in ("tool_use", "tool_result", "thinking")]  # fmt: skip
    for content in (odd, blocks):
        for event in chat_items.claude_events({"message": {"content": content}}, set()):
            transcript.add(event)
    assert len(transcript.items) <= MAX_ITEMS


@pytest.mark.parametrize(
    ("event", "activity"),
    [
        ({"event": "delta", "text": "Reading"}, "writing"),
        ({"event": "reasoning", "text": "I read"}, "thinking"),
        ({"event": "agent", "name": "scout", "text": "Bash"}, "agent"),
        ({"event": "tool", "name": "Read"}, "reading"),
        ({"event": "tool", "name": "Grep"}, "searching"),
        ({"event": "tool", "name": "Glob"}, "searching"),
        ({"event": "tool", "name": "edit"}, "editing"),
        ({"event": "tool", "name": "Write"}, "editing"),
        ({"event": "tool", "name": "Bash"}, "command"),
        ({"event": "tool", "name": "shell"}, "command"),
        ({"event": "tool", "name": "web_search"}, "web"),
        ({"event": "tool", "name": "WebFetch"}, "web"),
        ({"event": "tool", "name": "github.create_issue"}, "tool"),
        ({"event": "tool", "name": "/home/u/vth/run.sh"}, "tool"),
        ({"event": "tool"}, "tool"),
        ({"event": "tool", "key": "1", "state": "done", "output": "x"}, "thinking"),
        ({"event": "notice", "message": "tool"}, None),
        ({"event": "result"}, None),
    ],
)
def test_the_activity_is_a_fixed_word_from_the_tool_name(
    event: dict[str, Any], activity: str | None
) -> None:
    assert activity_of(event) == activity
    assert activity_of({**event, "input": f"cat /home/u/{SECRET}"}) == activity
