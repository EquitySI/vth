"""Tests for the ``pbt chat`` command group (Spec 29, Spec 28)."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from tests.cli.conftest import Out
from tests.cli.test_harness_program_caller import as_person, seed_harness, stand_in_harnesses
from tests.python.test_chat_items import BEARER, CLAUDE_STREAM, CODEX_STREAM, SECRET
from tests.python.test_exec_plugins_namespace import Site
from tests.python.test_harness_registry import demo_package, site
from tests.python.test_harness_run import FAMILY, gone, until
from vector_trading.services import plugin_starter
from vector_trading.services.chat import ChatStore, get_db_path, harness_registry
from vector_trading.services.chat.records import need_confirm

__all__ = ["site"]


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


def test_chat_harnesses_and_set(
    pbt: Callable[..., Out], home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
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
    as_person(monkeypatch, "--path", str(fake_bin), "--arg", "--dangerously-skip-permissions")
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
    seed_harness(home, "agy", fake_bin)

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
    seed_harness(home, "agy", fake_bin)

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
    seed_harness(home, "agy", fake_bin)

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
    seed_harness(home, "agy", fake_bin)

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


# -- harness sign-in fields and deltas without --ndjson (Spec 29 sections 4.1 and 6) -----------

PROMPT = "PROMPT-SECRET-123"
LEAKS = ("PROMPT-SECRET", "MODEL-OUTPUT", "sk-FAKE", "FAKEPASS", "STDERR-TEXT")

_FAKE_CLI = """#!/bin/sh
# A fake harness CLI: it never calls a model. Every argv is logged next to it.
here=$(dirname "$0")
echo "$*" >> "$here/argv.log"
if [ "$1" = "--version" ]; then echo "9.9.9 (fake)"; exit 0; fi
mode=$(cat "$here/mode" 2>/dev/null)
for a in "$@"; do last="$a"; done
case "$mode" in
  sleep) sleep 5; exit 0 ;;
  recorded) cat "$here/stream.jsonl"; exit 0 ;;
  held)
    cat "$here/stream.jsonl"
    n=0
    while [ ! -e "$here/go" ] && [ "$n" -lt 600 ]; do sleep 0.05; n=$((n+1)); done
    cat "$here/rest.jsonl"
    exit 0 ;;
  paced)
    echo '{"type":"stream_event","event":{"type":"content_block_delta","delta":{"type":"text_delta","text":"first "}}}'
    n=0
    while [ ! -e "$here/go" ] && [ "$n" -lt 200 ]; do sleep 0.05; n=$((n+1)); done ;;
  binary)
    printf '\\377\\376 STDERR-TEXT\\n'
    exit 1 ;;
  output)
    echo '{"type":"stream_event","event":{"type":"content_block_delta","delta":{"type":"text_delta","text":"MODEL-OUTPUT-42"}}}'
    exit 1 ;;
  result)
    echo '{"type":"result","is_error":true,"result":"MODEL-OUTPUT-sorry"}'
    exit 1 ;;
  stderr)
    echo "STDERR-TEXT for $last Bearer sk-FAKE-0 https://u:FAKEPASS@proxy.example/" >&2
    exit 1 ;;
  forged)
    echo "Harness 'claude' exited with code 7: $last sk-FAKE-1" >&2
    exit 1 ;;
  devin)
    msg=$(cat "$here/devin_message")
    echo "{\\"type\\":\\"error\\",\\"error\\":{\\"message\\":\\"$msg $last\\"}}"
    exit 0 ;;
esac
echo '{"type":"stream_event","event":{"type":"content_block_delta","delta":{"type":"text_delta","text":"hello "}}}'
echo '{"type":"stream_event","event":{"type":"content_block_delta","delta":{"type":"text_delta","text":"world"}}}'
echo '{"type":"result","is_error":false,"result":"hello world","session_id":"c-1"}'
exit 0
"""

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="the fake CLI is a shell script")


def _fake_cli(home: Path, name: str, mode: str = "") -> Path:
    folder = home / f"fake_{name}"
    folder.mkdir(exist_ok=True)
    fake = folder / name
    fake.write_text(_FAKE_CLI, encoding="utf-8")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    (folder / "mode").write_text(mode, encoding="utf-8")
    return fake


def _last_turns(pbt: Callable[..., Out]) -> dict[str, Any]:
    res = pbt("chat", "harnesses", "list", "--json")
    assert res.code == 0
    return {row["name"]: row["last_turn"] for row in res.json()["data"]["items"]}


def _status_text(home: Path) -> str:
    return (home / "chat" / "harness_status.json").read_text(encoding="utf-8")


@posix_only
@pytest.mark.parametrize(
    ("mode", "message"),
    [
        ("output", "Harness 'claude' exited with code 1"),
        ("result", "Harness 'claude' exited with code 1"),
        ("stderr", "Harness 'claude' exited with code 1"),
        ("forged", "Harness 'claude' exited with code 1"),
    ],
)
def test_cli_text_never_reaches_the_status_file(
    pbt: Callable[..., Out], home: Path, mode: str, message: str
) -> None:
    fake = _fake_cli(home, "claude", mode)
    seed_harness(home, "claude", fake)

    res = pbt("chat", "send", "--harness", "claude", "--new", "--json", "new", PROMPT)

    assert res.code != 0
    assert res.json()["error"]["code"] == "CONFIG_ERROR"
    stored = _status_text(home)
    assert not [leak for leak in LEAKS if leak in stored]
    turn = _last_turns(pbt)["claude"]
    assert turn["ok"] is False
    assert turn["code"] == "CONFIG_ERROR"
    assert turn["message"] == message


@posix_only
@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ("Harness 'devin' exited with code 3: MODEL-OUTPUT", "Harness 'devin' exited with code 3"),
        ("Harness 'claude' exited with code 3: MODEL-OUTPUT", None),
        ("Harness 'devin' exited with code 99999999: MODEL-OUTPUT", None),
        ("Devin CLI exited with code 5: STDERR-TEXT", "Devin CLI exited with code 5"),
        ("model said MODEL-OUTPUT sk-FAKE-2", None),
    ],
)
def test_raw_devin_text_that_looks_like_a_vth_sentence_is_rebuilt(
    pbt: Callable[..., Out], home: Path, raw: str, message: str | None
) -> None:
    fake = _fake_cli(home, "devin", "devin")
    (fake.parent / "devin_message").write_text(raw, encoding="utf-8")
    seed_harness(home, "devin", fake)

    res = pbt("chat", "send", "--harness", "devin", "--new", "--json", "new", PROMPT)

    assert res.code != 0
    assert PROMPT in res.json()["error"]["message"]
    stored = _status_text(home)
    assert not [leak for leak in LEAKS if leak in stored]
    turn = _last_turns(pbt)["devin"]
    assert (turn["ok"], turn["code"], turn["message"]) == (False, "CONFIG_ERROR", message)


@posix_only
def test_a_failed_turn_then_a_good_one(
    pbt: Callable[..., Out], home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stand_in_harnesses(monkeypatch, claude="9.9.9 (fake)")
    fake = _fake_cli(home, "claude", "stderr")
    seed_harness(home, "claude", fake)
    assert _last_turns(pbt)["claude"] is None

    assert pbt("chat", "send", "--harness", "claude", "--new", "new", PROMPT).code != 0
    failed = _last_turns(pbt)["claude"]
    assert (failed["ok"], failed["code"]) == (False, "CONFIG_ERROR")

    (fake.parent / "mode").write_text("", encoding="utf-8")
    assert pbt("chat", "send", "--harness", "claude", "--new", "new", PROMPT).code == 0
    good = _last_turns(pbt)["claude"]
    assert good == {"ok": True, "at": good["at"], "code": None, "message": None}
    assert not [leak for leak in LEAKS if leak in _status_text(home)]
    assert "hello" not in _status_text(home)


@posix_only
def test_a_cancelled_turn_keeps_the_old_value(
    pbt: Callable[..., Out], home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = _fake_cli(home, "claude", "stderr")
    seed_harness(home, "claude", fake)
    pbt("chat", "send", "--harness", "claude", "--new", "new", PROMPT)
    before = _status_text(home)

    (fake.parent / "mode").write_text("sleep", encoding="utf-8")
    cancel_file = home / "cancel"
    cancel_file.write_text("", encoding="utf-8")
    monkeypatch.setenv("VT_CANCEL_FILE", str(cancel_file))
    res = pbt("chat", "send", "--harness", "claude", "--new", "--json", "new", PROMPT)
    monkeypatch.delenv("VT_CANCEL_FILE")

    assert res.json()["error"]["code"] == "CANCELLED"
    assert _status_text(home) == before


@posix_only
def test_a_reader_that_closes_the_ndjson_pipe_records_nothing(
    pbt: Callable[..., Out], home: Path
) -> None:
    fake = _fake_cli(home, "claude")
    seed_harness(home, "claude", fake)
    assert pbt("chat", "send", "--harness", "claude", "--new", "new", PROMPT).code == 0
    before = _status_text(home)
    (fake.parent / "mode").write_text("paced", encoding="utf-8")
    argv = [sys.executable, "-m", "vector_trading.cli.main", "chat", "send", "--ndjson"]
    argv += ["--harness", "claude", "--home", str(home), "--new", "--", "new", PROMPT]

    with subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        assert proc.stdout is not None
        for line in proc.stdout:
            if json.loads(line)["event"] == "delta":
                break
        proc.stdout.close()
        (fake.parent / "go").touch()
        proc.wait(timeout=30)

    assert proc.returncode == 1  # the next write failed; a finished turn exits 0
    assert _status_text(home) == before


@posix_only
def test_a_driver_error_that_is_not_a_vth_error_records_internal(
    pbt: Callable[..., Out], home: Path
) -> None:
    fake = _fake_cli(home, "claude", "binary")
    seed_harness(home, "claude", fake)

    assert pbt("chat", "send", "--harness", "claude", "--new", "new", PROMPT).code != 0

    turn = _last_turns(pbt)["claude"]
    assert (turn["ok"], turn["code"], turn["message"]) == (False, "INTERNAL", None)
    assert not [leak for leak in LEAKS if leak in _status_text(home)]


@posix_only
def test_a_turn_that_never_started_records_nothing(pbt: Callable[..., Out], home: Path) -> None:
    fake = _fake_cli(home, "claude")
    seed_harness(home, "claude", fake, enabled=False)

    assert pbt("chat", "send", "--harness", "claude", "--new", "new", PROMPT).code != 0
    assert pbt("chat", "send", "s_nosuch", "hello", "--json").code != 0
    assert pbt("chat", "send", "--harness", "nosuch", "--new", "new", PROMPT).code != 0
    assert pbt("chat", "send", "--harness", "claude", "--bogus-flag").code != 0

    assert not (home / "chat" / "harness_status.json").exists()


@posix_only
def test_vth_runs_no_login_or_status_command(pbt: Callable[..., Out], home: Path) -> None:
    for name in ("codex", "grok", "devin"):
        fake = _fake_cli(home, name)
        seed_harness(home, name, fake)

    pbt("chat", "harnesses", "list", "--json")

    for name in ("codex", "grok", "devin"):
        calls = (home / f"fake_{name}" / "argv.log").read_text(encoding="utf-8").splitlines()
        assert calls and set(calls) == {"--version"}


@posix_only
def test_an_unwritable_status_file_changes_no_turn(pbt: Callable[..., Out], home: Path) -> None:
    fake = _fake_cli(home, "claude")
    seed_harness(home, "claude", fake)
    status = home / "chat" / "harness_status.json"
    status.mkdir()

    res = pbt("chat", "send", "--harness", "claude", "--new", "new", PROMPT)
    rows = pbt("chat", "harnesses", "list", "--json")

    assert (res.code, res.stdout) == (0, "hello world\n")
    assert rows.code == 0
    assert all(row["last_turn"] is None for row in rows.json()["data"]["items"])


@posix_only
def test_gateway_send_without_ndjson_streams_deltas_and_keeps_cli_output(
    pbt: Callable[..., Out], home: Path
) -> None:
    from vector_trading.cli import runner
    from vector_trading.cli.main import root_command
    from vector_trading.services.settings import load_settings

    fake = _fake_cli(home, "claude")
    seed_harness(home, "claude", fake)
    events: list[dict[str, Any]] = []
    shared = runner.Shared(load_settings({"VT_HOME": str(home)}).ensure())

    envelope = runner.run_in_process(
        root_command(),
        ["chat", "send", "--harness", "claude", "--new", "new", "hi"],
        shared=shared,
        emit=events.append,
    )

    assert envelope["ok"] is True
    assert [e["text"] for e in events if e["event"] == "delta"] == ["hello ", "world"]

    plain = pbt("chat", "send", "--harness", "claude", "--new", "new", "hi")
    assert (plain.code, plain.stdout) == (0, "hello world\n")
    as_json = pbt("chat", "send", "--harness", "claude", "--new", "--json", "new", "hi")
    assert as_json.code == 0
    assert len(as_json.stdout.splitlines()) == 1
    assert set(as_json.json()) == {"ok", "schema", "data"}
    streamed = pbt("chat", "send", "--harness", "claude", "--new", "--ndjson", "new", "hi")
    names = [e["event"] for e in streamed.lines()]
    assert names == ["start", "start", "delta", "delta", "result"]


@posix_only
def test_harness_rows_read_cached_models_and_a_default_effort_starts_new_sessions(
    pbt: Callable[..., Out], home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_bin = _make_fake_agy(home)
    as_person(monkeypatch, "--path", str(fake_bin))
    assert pbt("chat", "harnesses", "set", "agy", "--path", str(fake_bin), "--json").code == 0

    def agy() -> dict[str, Any]:
        rows = pbt("chat", "harnesses", "list", "--json").json()["data"]["items"]
        return next(row for row in rows if row["name"] == "agy")

    before = agy()
    assert (before["provider_id"], before["state"], before["color"]) == (
        "agy",
        "ready",
        "harness.agy",
    )
    assert (before["models"], before["models_source"], before["efforts"]) == ([], "none", [])

    assert pbt("chat", "models", "agy", "--json").code == 0  # lists and caches the models
    after = agy()
    assert after["models_source"] == "cache"
    assert [m["id"] for m in after["models"]] == ["gemini-3.8-flash-high", "gemini-3.8-flash-low"]
    assert after["efforts"] == ["low", "medium", "high", "xhigh", "max"]

    refused = pbt("chat", "harnesses", "set", "agy", "--effort", "turbo", "--json")
    assert refused.code != 0 and "no effort 'turbo'" in refused.json()["error"]["message"]
    assert agy()["default_effort"] == ""
    chosen = pbt("chat", "harnesses", "set", "agy", "--effort", "high", "--json")
    assert chosen.code == 0 and chosen.json()["data"]["default_effort"] == "high"
    session = pbt("chat", "sessions", "new", "--harness", "agy", "--json").json()["data"]
    assert session["reasoning"] == "high"
    given = pbt("chat", "sessions", "new", "--harness", "agy", "-r", "low", "--json").json()
    assert given["data"]["reasoning"] == "low"


# -- transcript items: reasoning, tool calls, agent messages and notices (UX11-21) --------------


def _recorded(home: Path, name: str, stream: list[dict[str, Any]]) -> Path:
    """A fake harness that prints a recorded stream of its harness."""
    fake = _fake_cli(home, name, "recorded")
    lines = "".join(json.dumps(frame) + "\n" for frame in stream)
    (fake.parent / "stream.jsonl").write_text(lines, encoding="utf-8")
    return fake


def _chat_files(home: Path) -> bytes:
    return b"".join(p.read_bytes() for p in sorted((home / "chat").rglob("*")) if p.is_file())


@posix_only
@pytest.mark.parametrize(
    ("name", "stream", "kinds"),
    [
        ("claude", CLAUDE_STREAM, ["reasoning", "tool", "agent"]),
        ("codex", CODEX_STREAM, ["reasoning", "tool", "tool", "tool", "notice", "agent"]),
    ],
)
def test_a_turn_streams_and_stores_its_items_redacted(
    pbt: Callable[..., Out], home: Path, name: str, stream: list[dict[str, Any]], kinds: list[str]
) -> None:
    seed_harness(home, name, _recorded(home, name, stream))

    sent = pbt("chat", "send", "--harness", name, "--new", "--ndjson", "new", "hi")

    assert sent.code == 0, sent.stderr
    events = sent.lines()
    streamed = [e for e in events if e["event"] in ("reasoning", "tool", "agent", "notice")]
    assert streamed, "no item event was streamed"
    for event in streamed:
        if event["event"] != "notice":
            assert event["item"]["kind"] == event["event"]
    result = events[-1]["data"]
    assert [i["kind"] for i in result["items"]] == kinds
    assert result["message"]["content"] == "Done."
    session_id = result["session"]["id"]
    shown = pbt("chat", "sessions", "show", session_id, "--json").json()["data"]
    asked = shown["messages"][0]
    assert asked["role"] == "user"
    assert shown["items"] == result["items"]
    assert {i["message_id"] for i in shown["items"]} == {asked["id"]}
    assert [i["id"] for i in shown["items"]] == [str(n) for n in range(1, len(kinds) + 1)]
    for text in (sent.stdout, json.dumps(shown)):
        assert SECRET not in text
        assert BEARER not in text
    assert SECRET.encode() not in _chat_files(home)
    assert BEARER.encode() not in _chat_files(home)


@posix_only
def test_a_stopped_turn_keeps_its_items_and_says_stopped_by_you(
    pbt: Callable[..., Out], home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.errors import CancelledError
    from vector_trading.services.chat.drivers.claude import ClaudeDriver
    from vector_trading.services.chat.items import claude_events

    seed_harness(home, "claude", _fake_cli(home, "claude"))

    def stopped(self: ClaudeDriver, binary_path: str, request: Any) -> Any:
        agents: set[str] = set()
        for frame in CLAUDE_STREAM[:5]:  # thinking, then a shell call and its output
            yield from claude_events(frame, agents)
        raise CancelledError("Chat send was cancelled")

    monkeypatch.setattr(ClaudeDriver, "send", stopped)
    sent = pbt("chat", "send", "--harness", "claude", "--new", "--ndjson", "new", "hi")

    events = sent.lines()
    assert events[-1]["error"]["code"] == "CANCELLED"
    session_id = next(e for e in events if "session" in e)["session"]["id"]
    shown = pbt("chat", "sessions", "show", session_id, "--json").json()["data"]
    assert [m["role"] for m in shown["messages"]] == ["user"]
    assert [(i["kind"], i.get("state")) for i in shown["items"]] == [
        ("reasoning", None),
        ("tool", "done"),
        ("notice", None),
    ]
    assert shown["items"][-1]["text"] == "Stopped by you"
    assert SECRET not in json.dumps(shown)


def _until(read: Callable[[], Any], seconds: float = 20.0) -> Any:
    """What ``read`` gives, once it gives something; its last answer when the time is up."""
    end = time.monotonic() + seconds
    while not (found := read()) and time.monotonic() < end:
        time.sleep(0.1)
    return found


@posix_only
def test_a_running_turn_shows_its_finished_tool_call(pbt: Callable[..., Out], home: Path) -> None:
    """Another window reads the rows of a turn while it runs, each once, and again at its end."""
    fake = _recorded(home, "claude", CLAUDE_STREAM[:5])  # thinking, then a shell call and its end
    (fake.parent / "rest.jsonl").write_text(
        "".join(json.dumps(frame) + "\n" for frame in CLAUDE_STREAM[5:]), encoding="utf-8"
    )
    (fake.parent / "mode").write_text("held", encoding="utf-8")
    seed_harness(home, "claude", fake)
    argv = [sys.executable, "-m", "vector_trading.cli.main", "chat", "send", "--ndjson"]
    argv += ["--harness", "claude", "--home", str(home), "--new", "--", "new", PROMPT]

    def tool() -> list[dict[str, Any]]:
        rows = pbt("chat", "sessions", "show", session, "--json").json()["data"]["items"]
        return [row for row in rows if row["kind"] == "tool"]

    with subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        assert proc.stdout is not None
        session = ""
        for line in proc.stdout:
            event = json.loads(line)
            session = event.get("session", {}).get("id", session)
            if event["event"] == "tool" and event["item"]["state"] == "done":
                break
        running = _until(tool)
        work = _work(pbt, session)
        (fake.parent / "go").touch()
        proc.stdout.read()
        proc.wait(timeout=30)

    assert work["state"] == "working"
    assert [(row["name"], row["state"]) for row in running] == [("Bash", "done")]
    assert SECRET not in json.dumps(running)
    shown = pbt("chat", "sessions", "show", session, "--json").json()["data"]
    assert running[0]["message_id"] == shown["messages"][0]["id"]
    assert tool() == running
    assert [row["kind"] for row in shown["items"]] == ["reasoning", "tool", "agent"]


def test_a_session_without_items_shows_an_empty_list(pbt: Callable[..., Out], home: Path) -> None:
    seed_harness(home, "agy", _make_fake_agy(home))
    sent = pbt("chat", "send", "--new", "--harness", "agy", "hello", "--json").json()["data"]
    assert sent["items"] == []
    shown = pbt("chat", "sessions", "show", sent["session"]["id"], "--json").json()["data"]
    assert shown["items"] == []


def test_harness_models_carry_their_context_window(pbt: Callable[..., Out], home: Path) -> None:
    seed_harness(home, "claude", _fake_cli(home, "claude"))
    claude = pbt("chat", "models", "claude", "--json").json()["data"]["items"]
    assert {m["context_window"] for m in claude} == {200_000}
    seed_harness(home, "agy", _make_fake_agy(home))
    agy = pbt("chat", "models", "agy", "--json").json()["data"]["items"]
    assert {m["context_window"] for m in agy} == {None}


# -- what a chat is doing (Spec 29 section 5.4) ----------------------------------------------------


def _read_work(pbt: Callable[..., Out], session: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """The chat's ``work`` in the list, and then in the open chat."""
    rows = pbt("chat", "sessions", "list", "--json").json()["data"]["items"]
    listed = next(row["work"] for row in rows if row["id"] == session)
    shown = pbt("chat", "sessions", "show", session, "--json").json()["data"]["session"]["work"]
    return dict(listed), dict(shown)


def _work(pbt: Callable[..., Out], session: str) -> dict[str, Any]:
    """The ``work`` of a chat that no turn writes to: the same in the list and in the open chat."""
    listed, shown = _read_work(pbt, session)
    assert listed == shown
    return listed


@posix_only
def test_a_turn_reports_working_at_its_start_and_done_at_its_end(
    pbt: Callable[..., Out], home: Path
) -> None:
    seed_harness(home, "claude", _fake_cli(home, "claude"))

    events = pbt("chat", "send", "--harness", "claude", "--new", "--ndjson", "new", PROMPT).lines()

    start = next(e for e in events if e["event"] == "start" and "session" in e)["session"]
    result = next(e for e in events if e["event"] == "result")["data"]["session"]
    assert set(start["work"]) == {"state", "activity", "since", "needs"}
    assert (start["work"]["state"], start["work"]["activity"]) == ("working", "thinking")
    assert (result["work"]["state"], result["work"]["activity"]) == ("done", None)
    assert _work(pbt, result["id"]) == result["work"]


@posix_only
def test_a_chat_reads_as_working_while_its_harness_runs(
    pbt: Callable[..., Out], home: Path
) -> None:
    fake = _fake_cli(home, "claude", "paced")
    seed_harness(home, "claude", fake)
    argv = [sys.executable, "-m", "vector_trading.cli.main", "chat", "send", "--ndjson"]
    argv += ["--harness", "claude", "--home", str(home), "--new", "--", "new", PROMPT]

    with subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        assert proc.stdout is not None
        session = ""
        for line in proc.stdout:
            event = json.loads(line)
            session = event.get("session", {}).get("id", session)
            if event["event"] == "delta":
                break
        listed, shown = _read_work(pbt, session)
        (fake.parent / "go").touch()
        proc.stdout.read()
        proc.wait(timeout=30)

    # The turn may write its next activity between the two reads: each is right at its own moment.
    activities = {listed.pop("activity"), shown.pop("activity")}
    assert activities <= {"thinking", "writing"}
    assert listed == shown
    assert listed["state"] == "working"
    assert _work(pbt, session)["state"] == "done"


@posix_only
def test_a_working_chat_shows_one_activity_in_the_list_and_when_opened(
    pbt: Callable[..., Out], home: Path
) -> None:
    """Stored as a running turn keeps it, by a process that is alive and writes nothing more."""
    seed_harness(home, "claude", _fake_cli(home, "claude"))
    sent = pbt("chat", "send", "--harness", "claude", "--new", "--json", "new", PROMPT)
    session = sent.json()["data"]["session"]["id"]
    since = "2026-12-26T00:00:00Z"
    running = {"state": "working", "activity": "editing", "since": since, "needs": None}
    stored = {**running, "beat": since, "pid": os.getpid(), "turn": "t-1"}
    ChatStore(get_db_path(home)).change_work(session, lambda _work: stored)

    assert _work(pbt, session) == running


@posix_only
def test_a_failed_and_a_stopped_turn_report_failed_and_done(
    pbt: Callable[..., Out], home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = _fake_cli(home, "claude", "stderr")
    seed_harness(home, "claude", fake)
    pbt("chat", "send", "--harness", "claude", "--new", "new", PROMPT)
    session = pbt("chat", "sessions", "list", "--json").json()["data"]["items"][0]["id"]
    failed = _work(pbt, session)

    (fake.parent / "mode").write_text("sleep", encoding="utf-8")
    cancel_file = home / "cancel"
    cancel_file.write_text("", encoding="utf-8")
    monkeypatch.setenv("VT_CANCEL_FILE", str(cancel_file))
    pbt("chat", "send", session, PROMPT)
    monkeypatch.delenv("VT_CANCEL_FILE")

    assert (failed["state"], failed["activity"]) == ("failed", None)
    assert _work(pbt, session)["state"] == "done"


@posix_only
def test_the_next_message_of_the_person_clears_what_a_chat_needs(
    pbt: Callable[..., Out], home: Path
) -> None:
    seed_harness(home, "claude", _fake_cli(home, "claude"))
    sent = pbt("chat", "send", "--harness", "claude", "--new", "--json", "new", PROMPT)
    session = sent.json()["data"]["session"]["id"]
    store = ChatStore(get_db_path(home))
    store.change_work(session, need_confirm("paper start", datetime(2026, 12, 26, tzinfo=UTC)))
    waiting = _work(pbt, session)

    assert pbt("chat", "send", session, "yes").code == 0

    assert waiting["state"] == "waiting"
    assert waiting["needs"]["command"] == "paper start"
    after = _work(pbt, session)
    assert (after["state"], after["needs"]) == ("done", None)


# ----- a harness from an installed package (Spec 29 section 10) -----

_DEMO_AGENT = f"""#!{sys.executable} -IS
import json, os, sys, time
if "--version" in sys.argv:
    print("1.0.0")
    sys.exit(0)
with open(os.path.join(os.path.dirname(__file__), "starts"), "a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\\n")
print(json.dumps({{"session": "c-1"}}), flush=True)
if sys.argv[-1] == "wait":
    sys.argv[1:] = [os.path.join(os.path.dirname(__file__), "ids")]
    {FAMILY.strip().replace(chr(10), chr(10) + "    ")}
    print(json.dumps({{"text": "I wait"}}), flush=True)
    time.sleep(120)
print(json.dumps({{"text": "hello "}}))
print(json.dumps({{"text": "from the demo"}}))
"""


@pytest.fixture
def demo_agent(site: Site, home: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The program of the made-up harness on PATH, and its package installed for this process and
    for each one it starts. Returns the folder of the program."""
    folder = home / "programs"
    folder.mkdir()
    program = folder / "demo-agent"
    program.write_text(_DEMO_AGENT, encoding="utf-8")
    program.chmod(program.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", str(folder), prepend=os.pathsep)
    monkeypatch.setenv("PYTHONPATH", str(site.folder))
    demo_package(site)
    return folder


def _row(pbt: Callable[..., Out], name: str) -> dict[str, Any] | None:
    listed = pbt("chat", "harnesses", "list", "--json").json()["data"]["items"]
    assert {"claude", "codex", "pi"} <= {row["name"] for row in listed}
    return next((row for row in listed if row["name"] == name), None)


@posix_only
def test_an_installed_harness_answers_and_goes_on_with_its_conversation(
    pbt: Callable[..., Out], demo_agent: Path
) -> None:
    sent = pbt("chat", "send", "--harness", "demo-harness", "--new", "--json", "new", "hi")
    assert sent.code == 0, sent.stdout + sent.stderr
    data = sent.json()["data"]
    assert data["session"]["harness"] == "demo-harness"
    again = pbt("chat", "send", data["session"]["id"], "go on")
    assert (again.code, again.stdout) == (0, "hello from the demo\n")
    starts = [json.loads(line) for line in (demo_agent / "starts").read_text().splitlines()]
    assert starts == [["run", "hi"], ["run", "--resume", "c-1", "go on"]]

    row = _row(pbt, "demo-harness")
    assert row is not None
    assert (row["status"], row["state"], row["version"]) == ("ready", "ready", "1.0.0")
    assert (row["display_name"], row["plugin"]) == ("Demo Agent", "ann/demo")
    assert (row["color"], row["login_hint"]) == ("#123456", "demo-agent login")
    assert row["last_turn"]["ok"] is True


@posix_only
def test_stop_ends_the_child_processes_of_an_installed_harness(
    pbt: Callable[..., Out], home: Path, demo_agent: Path
) -> None:
    cancel = home / "cancel"
    argv = [sys.executable, "-m", "vector_trading.cli.main", "chat", "send", "--ndjson"]
    argv += ["--harness", "demo-harness", "--home", str(home), "--new", "--", "new", "wait"]
    environment = {**os.environ, "VT_CANCEL_FILE": str(cancel)}
    with subprocess.Popen(argv, stdout=subprocess.PIPE, text=True, env=environment) as proc:
        assert proc.stdout is not None
        events = []
        for line in proc.stdout:
            events.append(json.loads(line))
            if events[-1]["event"] == "delta":
                until((demo_agent / "ids").is_file)
                cancel.touch()
        proc.wait(timeout=30)
    assert [e["text"] for e in events if e["event"] == "delta"] == ["I wait"]
    assert events[-1]["error"]["code"] == "CANCELLED"
    program, child = map(int, (demo_agent / "ids").read_text(encoding="utf-8").split())
    assert program != child
    gone(demo_agent / "ids")


@posix_only
def test_after_its_removal_the_row_names_the_plugin_and_no_other_harness_answers(
    pbt: Callable[..., Out], demo_agent: Path, site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = pbt("chat", "send", "--harness", "demo-harness", "--new", "--json", "new", "hi")
    session = sent.json()["data"]["session"]["id"]
    listed = plugin_starter.Row("ann/demo", "harness", ("demo-harness",), None, "A made-up one.")
    rows = (*plugin_starter.rows(), listed)
    monkeypatch.setattr(plugin_starter, "rows", lambda: rows)
    monkeypatch.setattr(plugin_starter, "listed", lambda *_a, **_k: True)
    for path in sorted(site.folder.rglob("*"), reverse=True):
        path.unlink() if path.is_file() else path.rmdir()
    harness_registry.forget()

    command = "vth plugins install ann/demo"
    said = f"The harness 'demo-harness' is in the plugin 'ann/demo'. Run: {command}"
    row = _row(pbt, "demo-harness")
    assert row is not None
    assert (row["status"], row["state"]) == ("no_plugin", "not-installed")
    assert (row["plugin"], row["hint"]) == ("ann/demo", said)
    refused = pbt("chat", "send", session, "--json", "again")
    assert refused.code != 0
    assert said in refused.json()["error"]["message"]
    kept = pbt("chat", "sessions", "show", session, "--json").json()["data"]
    assert kept["session"]["harness"] == "demo-harness"
    assert len((demo_agent / "starts").read_text(encoding="utf-8").splitlines()) == 1


#: A harness with a settings folder that can be moved and with models of its own program. It takes a
#: person's own provider, and its program cannot go on with a turn that failed.
_MOVES = """
from vector_trading.services.chat.harness_contract import (
    Answer, ChatHarness, Failure, Model, Settings, Start, Text
)


class Lines:
    def __init__(self):
        self.id = None

    def line(self, text):
        kind, _, rest = text.partition(" ")
        if kind == "session":
            self.id = rest
        else:
            yield Text(text)

    def end(self, code, errors):
        return Answer(conversation=self.id) if code == 0 else Failure("exit", errors)


class Demo(ChatHarness):
    name = "demo-harness"
    display_name = "Demo Agent"
    programs = ("demo-agent",)
    models_words = ("models",)
    home_variable = "DEMO_HOME"
    settings = Settings(".demo", "settings.json", ("model",), ("model",))
    live_default = accepts_provider = True

    def models_of(self, settings):
        return settings.get("model"), ()

    def parse_models(self, output):
        return [Model(name) for name in output.split()]

    def start(self, turn):
        words = ["run", "--model", turn.model]
        if turn.provider:
            words += ["--url", turn.provider.base_url]
        if turn.conversation_id:
            words += ["--resume", turn.conversation_id]
        return Start([*words, turn.message])

    def reader(self, turn):
        return Lines()
"""
#: It knows a conversation only when the turn that began it ended well, as some programs do.
_MOVES_AGENT = f"""#!{sys.executable} -IS
import os, sys
here = os.path.dirname(__file__)
if "--version" in sys.argv:
    print("1.0.0")
    sys.exit(0)
home = os.environ.get("DEMO_HOME") or os.path.join(os.environ["HOME"], ".demo")
if sys.argv[1:] == ["models"]:
    print(open(os.path.join(home, "models")).read())
    sys.exit(0)
known = os.path.join(here, "known")
held = open(known).read().split() if os.path.exists(known) else []
with open(os.path.join(here, "starts"), "a") as log:
    log.write(" ".join(sys.argv[1:]) + "\\n")
if "--resume" in sys.argv and sys.argv[sys.argv.index("--resume") + 1] not in held:
    sys.exit("no such conversation")
session = f"c-{{len(open(os.path.join(here, 'starts')).readlines())}}"
print("session", session, flush=True)
if sys.argv[-1] == "fail":
    sys.exit("the service is away")
with open(known, "a") as log:
    log.write(session + "\\n")
print("model", sys.argv[3], "key", "VT_PROVIDER_API_KEY" in os.environ, end="")
"""


@pytest.fixture
def moves(site: Site, home: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The harness of ``_MOVES`` is installed; the usual folder of its program lists ``usual/m``."""
    folder = home / "programs"
    folder.mkdir()
    program = folder / "demo-agent"
    program.write_text(_MOVES_AGENT, encoding="utf-8")
    program.chmod(program.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", str(folder), prepend=os.pathsep)
    monkeypatch.setenv("PYTHONPATH", str(site.folder))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("DEMO_HOME", raising=False)
    (home / ".demo").mkdir()
    (home / ".demo" / "models").write_text("usual/m\n", encoding="utf-8")
    demo_package(site, source=_MOVES)
    return folder


@posix_only
def test_an_installed_harness_uses_the_folder_and_the_provider_that_were_set(
    pbt: Callable[..., Out], home: Path, moves: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    work = home / "work"
    work.mkdir()
    (work / "models").write_text("vendor/one\nvendor/two\n", encoding="utf-8")
    (work / "settings.json").write_text('{"model": "vendor/two"}', encoding="utf-8")

    def models() -> list[tuple[str, bool]]:
        found = pbt("chat", "models", "demo-harness", "--json").json()["data"]["items"]
        return [(item["id"], item["is_default"]) for item in found]

    assert models() == [("usual/m", True)]
    url = "http://127.0.0.1:9/v1"
    words = (
        "chat", "harnesses", "set", "demo-harness", "--harness-home", str(work),
        "--provider-name", "own", "--provider-url", url,
    )  # fmt: skip
    as_person(monkeypatch, *words)
    done = pbt(*words)
    assert done.code == 0, done.stdout + done.stderr
    assert models() == [("vendor/one", False), ("vendor/two", True)]

    def turn(model: str) -> Out:
        words = ("--harness", "demo-harness", "--model", model, "--new", "new", "hi")
        return pbt("chat", "send", *words)

    listed, own = turn("vendor/one"), turn("own/local-one")
    assert (listed.code, listed.stdout) == (0, "model vendor/one key False\n"), listed.stderr
    assert (own.code, own.stdout) == (0, "model own/local-one key False\n"), own.stderr
    assert (moves / "starts").read_text().splitlines() == [
        "run --model vendor/one hi",
        f"run --model own/local-one --url {url} hi",
    ]
    refused = turn("own2/m1")
    assert refused.code != 0
    assert "'own2/m1' is not offered by Demo Agent" in refused.stdout + refused.stderr


@posix_only
def test_a_chat_whose_first_turn_failed_answers_in_a_new_conversation(
    pbt: Callable[..., Out], moves: Path
) -> None:
    failed = pbt("chat", "send", "--harness", "demo-harness", "--new", "--json", "new", "fail")
    assert failed.code != 0
    assert "the service is away" in failed.json()["error"]["message"]
    (row,) = pbt("chat", "sessions", "list", "--json").json()["data"]["items"]
    for message in ("second", "third", "fail", "fifth"):
        sent = pbt("chat", "send", row["id"], message)
        assert (sent.code == 0) == (message != "fail"), sent.stdout + sent.stderr
    assert (moves / "starts").read_text().splitlines() == [
        "run --model usual/m fail",
        "run --model usual/m second",
        "run --model usual/m --resume c-2 third",
        "run --model usual/m --resume c-3 fail",
        "run --model usual/m --resume c-3 fifth",
    ]
