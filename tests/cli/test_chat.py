"""Tests for the ``pbt chat`` command group (Spec 29, Spec 28)."""

from __future__ import annotations

import stat
import sys
from collections.abc import Callable
from pathlib import Path

from tests.cli.conftest import Out


def _make_fake_agy(directory: Path) -> Path:
    """Create a mock agy script that prints expected JSON/stream-json outputs."""
    fake_bin = directory / ("fake_agy.bat" if sys.platform == "win32" else "fake_agy.sh")
    if sys.platform == "win32":
        script_body = """@echo off
if "%1"=="--version" (
    echo 1.2.3
    exit /b 0
)
if "%1"=="models" (
    echo gemini-3.8-flash-high     Gemini 3.8 Flash (High)
    echo gemini-3.8-flash-low      Gemini 3.8 Flash (Low)
    exit /b 0
)
if "%1"=="-p" (
    echo {"event":"init","conversation_id":"c-456","init":{"model":"gemini-3.8-flash-low"}}
    echo {"event":"step_update","step_update":{"conversation_id":"c-456","step_index":1,"state":"ACTIVE","step_type":"agent_response","text_delta":"hello "}}
    echo {"event":"step_update","step_update":{"conversation_id":"c-456","step_index":1,"state":"DONE","step_type":"agent_response","text_delta":"world","usage":{"total_tokens":20}}}
    echo {"event":"result","result":{"conversation_id":"c-456","status":"SUCCESS","response":"hello world","usage":{"total_tokens":20}}}
    exit /b 0
)
exit /b 0
"""
    else:
        script_body = """#!/usr/bin/env bash
if [ "$1" = "--version" ]; then
    echo "1.2.3"
    exit 0
fi
if [ "$1" = "models" ]; then
    echo "gemini-3.8-flash-high     Gemini 3.8 Flash (High)"
    echo "gemini-3.8-flash-low      Gemini 3.8 Flash (Low)"
    exit 0
fi
if [ "$1" = "-p" ]; then
    echo '{"event":"init","conversation_id":"c-456","init":{"model":"gemini-3.8-flash-low"}}'
    echo '{"event":"step_update","step_update":{"conversation_id":"c-456","step_index":1,"state":"ACTIVE","step_type":"agent_response","text_delta":"hello "}}'
    echo '{"event":"step_update","step_update":{"conversation_id":"c-456","step_index":1,"state":"DONE","step_type":"agent_response","text_delta":"world","usage":{"total_tokens":20}}}'
    echo '{"event":"result","result":{"conversation_id":"c-456","status":"SUCCESS","response":"hello world","usage":{"total_tokens":20}}}'
    exit 0
fi
exit 0
"""
    fake_bin.write_text(script_body, encoding="utf-8")
    fake_bin.chmod(fake_bin.stat().st_mode | stat.S_IEXEC)
    return fake_bin


def test_chat_harnesses_and_set(pbt: Callable[..., Out], home: Path) -> None:
    # 1. List harnesses (empty config / detection)
    res = pbt("chat", "harnesses", "--json")
    assert res.code == 0
    data = res.json()
    assert data["ok"] is True
    assert data["schema"] == "vt.chat.harnesses.v1"
    items = data["data"]["items"]
    names = [h["name"] for h in items]
    assert "agy" in names
    assert "claude" in names

    # Text mode
    res_text = pbt("chat", "harnesses")
    assert res_text.code == 0
    assert "Display Name" in res_text.stdout

    # List subcommand alias
    res_sub = pbt("chat", "harnesses", "list", "--json")
    assert res_sub.code == 0
    assert res_sub.json()["schema"] == "vt.chat.harnesses.v1"

    # 2. Configure harness
    fake_bin = _make_fake_agy(home)
    res_set = pbt(
        "chat",
        "harnesses",
        "set",
        "agy",
        "--path",
        str(fake_bin),
        "--model",
        "gemini-3.8-flash-low",
        "--enable",
        "--arg",
        "--dangerously-skip-permissions",
        "--json",
    )
    assert res_set.code == 0
    set_data = res_set.json()
    assert set_data["ok"] is True
    assert set_data["schema"] == "vt.chat.harness_set.v1"
    info = set_data["data"]
    assert info["name"] == "agy"
    assert info["path"] == str(fake_bin.resolve())
    assert info["status"] == "ready"
    assert info["default_model"] == "gemini-3.8-flash-low"
    assert info["extra_args"] == ["--dangerously-skip-permissions"]

    # Verify listing reflects the configured harness
    res2 = pbt("chat", "harnesses", "--json")
    items2 = res2.json()["data"]["items"]
    agy_info = next(h for h in items2 if h["name"] == "agy")
    assert agy_info["status"] == "ready"
    assert agy_info["version"] == "1.2.3"


def test_chat_models(pbt: Callable[..., Out], home: Path) -> None:
    fake_bin = _make_fake_agy(home)
    pbt("chat", "harnesses", "set", "agy", "--path", str(fake_bin))

    res = pbt("chat", "models", "agy", "--json")
    assert res.code == 0
    data = res.json()
    assert data["ok"] is True
    assert data["schema"] == "vt.chat.models.v1"
    assert data["data"]["source"] == "live"
    models = data["data"]["items"]
    assert len(models) == 2
    assert models[0]["id"] == "gemini-3.8-flash-high"
    assert models[1]["id"] == "gemini-3.8-flash-low"

    # Refresh flag
    res_refresh = pbt("chat", "models", "agy", "--refresh", "--json")
    assert res_refresh.code == 0
    assert res_refresh.json()["data"]["source"] == "live"

    # Text mode has all required columns
    res_text = pbt("chat", "models", "agy")
    assert res_text.code == 0
    assert "gemini-3.8-flash-low" in res_text.stdout
    assert "ID" in res_text.stdout
    assert "Name" in res_text.stdout
    assert "Default" in res_text.stdout
    assert "Reasoning" in res_text.stdout
    assert "Source" in res_text.stdout

    # Non-existent harness
    res_bad = pbt("chat", "models", "nonexistent", "--json")
    assert res_bad.code != 0


def test_chat_reasoning(pbt: Callable[..., Out], home: Path) -> None:
    fake_bin = _make_fake_agy(home)
    pbt("chat", "harnesses", "set", "agy", "--path", str(fake_bin))

    res = pbt("chat", "reasoning", "agy", "--json")
    assert res.code == 0
    data = res.json()
    assert data["ok"] is True
    assert data["schema"] == "vt.chat.reasoning.v1"
    assert data["data"]["harness"] == "agy"
    assert data["data"]["source"] == "static"
    items = data["data"]["items"]
    assert "low" in items
    assert "high" in items

    # Text mode
    res_text = pbt("chat", "reasoning", "agy")
    assert res_text.code == 0
    assert "Reasoning Level" in res_text.stdout
    assert "Source" in res_text.stdout
    assert "high" in res_text.stdout

    # With model and refresh
    res_model = pbt(
        "chat",
        "reasoning",
        "agy",
        "--model",
        "gemini-3.8-flash-low",
        "--refresh",
        "--json",
    )
    assert res_model.code == 0
    assert res_model.json()["data"]["model"] == "gemini-3.8-flash-low"


def test_chat_sessions_crud(pbt: Callable[..., Out]) -> None:
    # 1. Create session with reasoning
    res_new = pbt(
        "chat",
        "sessions",
        "new",
        "--harness",
        "agy",
        "--model",
        "gemini-3.8-flash-low",
        "--reasoning",
        "high",
        "--title",
        "Strategy Alpha",
        "--json",
    )
    assert res_new.code == 0
    new_data = res_new.json()
    assert new_data["ok"] is True
    assert new_data["schema"] == "vt.chat.sessions.new.v1"
    sess_id = new_data["data"]["id"]
    assert sess_id.startswith("s_")
    assert new_data["data"]["title"] == "Strategy Alpha"
    assert new_data["data"]["reasoning"] == "high"

    # 2. List sessions
    res_list = pbt("chat", "sessions", "list", "--json")
    assert res_list.code == 0
    items = res_list.json()["data"]["items"]
    assert any(s["id"] == sess_id for s in items)

    # Text mode list
    res_list_txt = pbt("chat", "sessions", "list")
    assert res_list_txt.code == 0
    assert sess_id in res_list_txt.stdout

    # 3. Show session
    res_show = pbt("chat", "sessions", "show", sess_id, "--json")
    assert res_show.code == 0
    show_data = res_show.json()
    assert show_data["data"]["session"]["id"] == sess_id
    assert show_data["data"]["session"]["reasoning"] == "high"
    assert show_data["data"]["messages"] == []

    # Text mode show displays Reasoning
    res_show_txt = pbt("chat", "sessions", "show", sess_id)
    assert res_show_txt.code == 0
    assert "Reasoning" in res_show_txt.stdout
    assert "high" in res_show_txt.stdout

    # 4. Rename session
    res_rename = pbt(
        "chat",
        "sessions",
        "rename",
        sess_id,
        "New Strategy Title",
        "--json",
    )
    assert res_rename.code == 0
    assert res_rename.json()["data"]["title"] == "New Strategy Title"

    # 5. Delete session
    res_del = pbt("chat", "sessions", "delete", sess_id, "--json")
    assert res_del.code == 0
    assert res_del.json()["data"]["deleted"] is True

    # Confirm deleted
    res_del_show = pbt("chat", "sessions", "show", sess_id, "--json")
    assert res_del_show.code != 0


def test_chat_send_and_streaming(pbt: Callable[..., Out], home: Path) -> None:
    fake_bin = _make_fake_agy(home)
    pbt("chat", "harnesses", "set", "agy", "--path", str(fake_bin))

    # Send --new with reasoning
    res = pbt(
        "chat",
        "send",
        "--new",
        "--harness",
        "agy",
        "--model",
        "gemini-3.8-flash-low",
        "--reasoning",
        "high",
        "hello",
        "--json",
    )
    assert res.code == 0
    data = res.json()
    assert data["ok"] is True
    assert data["schema"] == "vt.chat.send.v1"
    sess_id = data["data"]["session"]["id"]
    assert data["data"]["session"]["reasoning"] == "high"
    assert data["data"]["message"]["content"] == "hello world"
    assert data["data"]["conversation_id"] == "c-456"

    # Continue session
    res2 = pbt("chat", "send", sess_id, "continue message", "--json")
    assert res2.code == 0
    data2 = res2.json()
    assert data2["data"]["session"]["id"] == sess_id

    # Send with stdin
    res_stdin = pbt("chat", "send", "--new", "-", "--json", input="from stdin")
    assert res_stdin.code == 0
    assert res_stdin.json()["data"]["message"]["content"] == "hello world"

    # Streaming with --ndjson
    res_stream = pbt("chat", "send", "--new", "stream prompt", "--ndjson")
    assert res_stream.code == 0
    events = res_stream.lines()
    assert len(events) >= 3
    event_names = [e["event"] for e in events]
    assert "start" in event_names
    assert "delta" in event_names
    assert "result" in event_names

    # Result envelope in stream
    res_ev = next(e for e in events if e["event"] == "result")
    assert res_ev["ok"] is True
    assert res_ev["schema"] == "vt.chat.send.v1"
    assert res_ev["data"]["message"]["content"] == "hello world"


def test_chat_search(pbt: Callable[..., Out], home: Path) -> None:
    fake_bin = _make_fake_agy(home)
    pbt("chat", "harnesses", "set", "agy", "--path", str(fake_bin))

    # Seed conversation with specific keyword
    pbt("chat", "send", "--new", "explain arbitrage", "--json")

    # Search keyword
    res = pbt("chat", "search", "arbitrage", "--json")
    assert res.code == 0
    data = res.json()
    assert data["ok"] is True
    assert data["schema"] == "vt.chat.search.v1"
    items = data["data"]["items"]
    assert len(items) >= 1
    assert any("arbitrage" in item["content"] for item in items)

    # Text mode search
    res_text = pbt("chat", "search", "arbitrage")
    assert res_text.code == 0
    assert "arbitrage" in res_text.stdout
