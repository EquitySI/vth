"""End-to-end test of the backend bot chain: a chat with a bot runs ``pbt`` (Spec 31 section 13.1).

Every step is a real ``pbt`` subprocess. The person configures the fake ``claude`` harness and
creates the bot, ``pbt chat send --bot analyst`` starts the harness in the bot directory, and the
harness itself calls ``pbt`` three times during its turn: one command on its own memory (allowed)
and two commands that are not its own (refused by the bot scope).
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any

from tests.cli.test_harness_program_caller import seed_harness
from vector_trading.services.bots.instructions import MARKER

REPO_ROOT = Path(__file__).resolve().parents[2]

FAKE_CLAUDE = '''#!@PYTHON@
"""Fake ``claude`` harness: it calls ``pbt`` during the turn and records what it saw."""

import json
import os
import pathlib
import subprocess
import sys

REPO_ROOT = @REPO_ROOT@
RECORD = @RECORD@

args = sys.argv[1:]
if "--version" in args:
    print("9.9.9 (fake claude)")
    raise SystemExit(0)

prompt = ""
if "-p" in args:
    index = args.index("-p")
    if index + 1 < len(args):
        prompt = args[index + 1]

cwd = pathlib.Path(os.getcwd())
env = dict(os.environ)
env["PYTHONPATH"] = os.pathsep.join([REPO_ROOT, env.get("PYTHONPATH", "")]).rstrip(os.pathsep)


def pbt(*argv):
    """Run one ``pbt`` command with the environment of the harness."""
    result = subprocess.run(
        [sys.executable, "-m", "vector_trading.cli.main", *argv],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    return {
        "argv": list(argv),
        "returncode": result.returncode,
        "stdout": result.stdout,
        "stderr": result.stderr,
    }


calls = [
    pbt("bots", "memory", "append", "analyst", "--", "note"),
    pbt("bots", "show", "father", "--json"),
    pbt("runs", "delete", "r_x", "--json"),
]

claude_md = cwd / "CLAUDE.md"
record = {
    "argv": list(sys.argv),
    "prompt": prompt,
    "cwd": str(cwd.resolve()),
    "env": {
        name: os.environ.get(name)
        for name in ("VT_HOME", "VT_BOT_ID", "VT_BOT_DIR", "VT_BOT_ORIGIN")
    },
    "claude_md": claude_md.read_text(encoding="utf-8") if claude_md.is_file() else None,
    "calls": calls,
}
pathlib.Path(RECORD).write_text(json.dumps(record), encoding="utf-8")

print(json.dumps({"type": "system", "subtype": "init", "session_id": "conv-e2e"}), flush=True)
print(json.dumps({"type": "stream_event", "event": {"type": "content_block_delta",
    "delta": {"type": "text_delta", "text": prompt}}}), flush=True)
print(json.dumps({"type": "result", "subtype": "success", "is_error": False,
    "result": prompt, "session_id": "conv-e2e"}), flush=True)
'''


def _write_fake_claude(directory: Path, record_file: Path) -> Path:
    """Write the fake ``claude`` executable and return its path."""
    script = directory / "fake_claude.py"
    code = (
        FAKE_CLAUDE.replace("@PYTHON@", sys.executable)
        .replace("@REPO_ROOT@", json.dumps(str(REPO_ROOT)))
        .replace("@RECORD@", json.dumps(str(record_file)))
    )
    script.write_text(code, encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script


def _pbt(home: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Run one ``pbt`` command as the user (no bot scope) on ``home``."""
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT)
    env["VT_HOME"] = str(home)
    env.pop("VT_BOT_ID", None)
    env.pop("VT_BOT_ORIGIN", None)
    return subprocess.run(
        [sys.executable, "-m", "vector_trading.cli.main", *args],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _envelope(result: subprocess.CompletedProcess[str]) -> dict[str, Any]:
    """Read the JSON envelope of a ``pbt`` command."""
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    assert lines, f"pbt printed nothing: {result.stderr}"
    envelope: dict[str, Any] = json.loads(lines[-1])
    return envelope


def test_chat_with_a_bot_runs_pbt_under_the_bot_scope(tmp_path: Path) -> None:
    """The turn of a bot runs ``pbt`` in its own directory: its memory yes, the rest no."""
    home = tmp_path / "home"
    home.mkdir()
    record_file = tmp_path / "claude_record.json"
    fake_claude = _write_fake_claude(tmp_path, record_file)

    # 1. The person configures the fake harness and creates the bot.
    seed_harness(home, "claude", fake_claude)
    set_harness = _pbt(home, "chat", "harnesses", "--json")
    assert set_harness.returncode == 0, set_harness.stderr
    items = _envelope(set_harness)["data"]["items"]
    assert next(h for h in items if h["name"] == "claude")["status"] == "ready"

    create = _pbt(
        home,
        "bots",
        "create",
        "analyst",
        "--name",
        "Analyst",
        "--harness",
        "claude",
        "--json",
    )
    assert create.returncode == 0, create.stderr
    assert _envelope(create)["data"]["id"] == "analyst"

    # 2. The chat starts the harness in the bot directory with the bot environment.
    send = _pbt(home, "chat", "send", "--json", "--new", "--bot", "analyst", "--", "new", "hi")
    assert send.returncode == 0, send.stderr
    envelope = _envelope(send)
    assert envelope["ok"] is True
    assert envelope["data"]["session"]["bot_id"] == "analyst"
    assert envelope["data"]["message"]["content"] == "hi"

    record: dict[str, Any] = json.loads(record_file.read_text(encoding="utf-8"))
    bot_dir = home / "bots" / "analyst"

    # 3. The harness ran in the bot directory with the bot environment and the instructions.
    assert record["cwd"] == str(bot_dir.resolve())
    assert record["prompt"] == "hi"
    assert record["env"] == {
        "VT_HOME": str(home.resolve()),
        "VT_BOT_ID": "analyst",
        "VT_BOT_DIR": str(bot_dir.resolve()),
        "VT_BOT_ORIGIN": "local",
    }
    assert record["claude_md"] is not None
    assert record["claude_md"].startswith(MARKER)

    # 4. The note on its own memory went through; the two other commands were refused.
    append, show_father, delete_run = record["calls"]
    assert append["argv"] == ["bots", "memory", "append", "analyst", "--", "note"]
    assert append["returncode"] == 0, append["stderr"]
    memory = (bot_dir / "memory" / "MEMORY.md").read_text(encoding="utf-8")
    assert "note" in memory

    for call, reason in ((show_father, "bound"), (delete_run, "command")):
        assert call["returncode"] == 1
        error = json.loads(call["stdout"])["error"]
        assert error["code"] == "BOT_FORBIDDEN"
        assert error["details"]["reason"] == reason
        assert error["details"]["bot"] == "analyst"

    # 5. The audit log holds the commands and the refusals, and no chat text.
    audit_text = (home / "bots" / "audit.log").read_text(encoding="utf-8")
    assert "hi" not in audit_text
    entries = [json.loads(line) for line in audit_text.splitlines() if line.strip()]
    kinds = {entry["kind"] for entry in entries}
    assert "command" in kinds
    assert "refused" in kinds
    refused = {entry["command"]: entry["code"] for entry in entries if entry["kind"] == "refused"}
    assert refused == {"bots show": "BOT_FORBIDDEN", "runs delete": "BOT_FORBIDDEN"}
