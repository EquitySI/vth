"""End-to-end path of the bot organization and schedules (Spec 32 section 14.3).

Every step is a real ``pbt`` subprocess on a temporary home with a fake ``claude`` harness. The
harness acts on the prompt it receives: as the head ``lead`` it creates a member bot, writes its
prompt file and adds a schedule, and one command outside its department is refused; as the worker
``helper`` in a scheduled turn it appends a memory note and its attempt to run the schedule again
is refused. The test then runs the schedule now, which opens a second chat session, pauses it,
checks that a pass fires nothing, demotes the head and checks that its next turn loses the department skill and its authority.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from tests.cli.test_harness_program_caller import seed_harness
from tests.python.fake_harness_plugin import made_harnesses, python_path

__all__ = ["made_harnesses"]
pytestmark = pytest.mark.usefixtures("made_harnesses")

REPO_ROOT = Path(__file__).resolve().parents[2]

FAKE_CLAUDE = '''#!@PYTHON@
"""Fake ``claude`` harness for the organization end-to-end test (Spec 32 section 14.3)."""

import json
import os
import pathlib
import subprocess
import sys
import uuid

REPO_ROOT = @REPO_ROOT@
RECORD_DIR = pathlib.Path(@RECORD_DIR@)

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


def pbt(*argv, stdin=None):
    """Run one ``pbt`` command with the environment and directory of the harness."""
    result = subprocess.run(
        [sys.executable, "-m", "vector_trading.cli.main", *argv],
        cwd=str(cwd),
        env=env,
        input=stdin,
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


calls = []
if prompt == "setup":
    # The head of research manages its own department only.
    calls.append(
        ("create_helper", pbt("bots", "create", "helper", "--department", "research",
                              "--harness", "claude", "--json"))
    )
    calls.append(
        ("write_prompt", pbt("bots", "files", "write", "helper", "prompts/daily.md", "-",
                             "--json", stdin="Write the daily note."))
    )
    calls.append(
        ("add_schedule", pbt("bots", "schedules", "add", "helper", "daily", "--name", "Daily",
                             "--every", "1h", "--prompt-file", "prompts/daily.md", "--json"))
    )
    calls.append(("show_runner", pbt("bots", "show", "runner", "--json")))
elif prompt.strip() == "Write the daily note.":
    # The scheduled turn of the worker helper.
    calls.append(
        ("memory_append", pbt("bots", "memory", "append", "helper", "--json", "--", "daily done"))
    )
    calls.append(("run_again", pbt("bots", "schedules", "run", "helper", "daily", "--json")))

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
RECORD_DIR.mkdir(parents=True, exist_ok=True)
(RECORD_DIR / f"record-{uuid.uuid4().hex}.json").write_text(
    json.dumps(record), encoding="utf-8"
)

print(json.dumps({"type": "system", "subtype": "init", "session_id": "conv-org-e2e"}), flush=True)
print(json.dumps({"type": "text", "text": prompt}), flush=True)
print(json.dumps({"type": "result", "subtype": "success", "is_error": False,
    "result": prompt, "session_id": "conv-org-e2e"}), flush=True)
'''


def _write_fake_claude(directory: Path, record_dir: Path) -> Path:
    """Write the fake ``claude`` executable and return its path."""
    script = directory / "fake_claude.py"
    code = (
        FAKE_CLAUDE.replace("@PYTHON@", sys.executable)
        .replace("@REPO_ROOT@", json.dumps(str(REPO_ROOT)))
        .replace("@RECORD_DIR@", json.dumps(str(record_dir)))
    )
    script.write_text(code, encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script


def _pbt(
    home: Path,
    *args: str,
    stdin: str | None = None,
    bot_id: str | None = None,
    origin: str | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run one ``pbt`` command with the environment of the user or of a bot."""
    env = dict(os.environ)
    env["PYTHONPATH"] = python_path(REPO_ROOT)
    env["VT_HOME"] = str(home)
    if bot_id is None:
        env.pop("VT_BOT_ID", None)
    else:
        env["VT_BOT_ID"] = bot_id
    if origin is None:
        env.pop("VT_BOT_ORIGIN", None)
    else:
        env["VT_BOT_ORIGIN"] = origin
    return subprocess.run(
        [sys.executable, "-m", "vector_trading.cli.main", *args],
        cwd=str(REPO_ROOT),
        env=env,
        input=stdin,
        capture_output=True,
        text=True,
        check=False,
    )


def _ok(result: subprocess.CompletedProcess[str]) -> dict[str, Any]:
    """The ``data`` of a successful ``--json`` envelope."""
    assert result.returncode == 0, result.stderr + result.stdout
    envelope = json.loads(result.stdout)
    assert envelope["ok"] is True, envelope
    data: dict[str, Any] = envelope["data"]
    return data


def _error(result: subprocess.CompletedProcess[str]) -> dict[str, Any]:
    """The ``error`` object of a failed ``--json`` envelope."""
    assert result.returncode == 1, result.stdout + result.stderr
    envelope = json.loads(result.stdout)
    assert envelope["ok"] is False
    error: dict[str, Any] = envelope["error"]
    return error


def _chat(home: Path, bot_id: str, prompt: str) -> subprocess.CompletedProcess[str]:
    return _pbt(home, "chat", "send", "--json", "--new", "--bot", bot_id, "--", "new", prompt)


def _records(record_dir: Path) -> dict[str, dict[str, Any]]:
    """Every harness invocation, keyed by its prompt."""
    records: dict[str, dict[str, Any]] = {}
    for path in sorted(record_dir.glob("record-*.json")):
        record: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        records[str(record["prompt"])] = record
    return records


def _audit(home: Path) -> list[dict[str, Any]]:
    path = home / "bots" / "audit.log"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def _stamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _moment(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def test_org_e2e_head_creates_schedule_run_pause_and_demotion(tmp_path: Path) -> None:
    """The whole chain of Spec 32 section 14.3 on one temporary home."""
    home = tmp_path / "home"
    home.mkdir()
    record_dir = tmp_path / "records"
    fake_claude = _write_fake_claude(tmp_path, record_dir)

    # 1. The person builds the organization: research (head lead) and ops (runner).
    seed_harness(home, "claude", fake_claude)
    items = _ok(_pbt(home, "chat", "harnesses", "--json"))["items"]
    assert next(h for h in items if h["name"] == "claude")["status"] == "ready"
    _ok(_pbt(home, "departments", "create", "research", "--json"))
    _ok(_pbt(home, "departments", "create", "ops", "--json"))
    assert (
        _ok(
            _pbt(
                home,
                "bots",
                "create",
                "lead",
                "--department",
                "research",
                "--harness",
                "claude",
                "--json",
            )
        )["id"]
        == "lead"
    )
    assert (
        _ok(_pbt(home, "bots", "create", "runner", "--department", "ops", "--json"))["id"]
        == "runner"
    )
    assert (
        _ok(_pbt(home, "departments", "edit", "research", "--head", "lead", "--json"))["head"]
        == "lead"
    )

    # 2. The head creates a member, writes its prompt and adds its schedule; it cannot show ops.
    send = _chat(home, "lead", "setup")
    assert _ok(send)["session"]["bot_id"] == "lead"

    lead_record = _records(record_dir)["setup"]
    lead_dir = home / "bots" / "lead"
    assert lead_record["env"] == {
        "VT_HOME": str(home.resolve()),
        "VT_BOT_ID": "lead",
        "VT_BOT_DIR": str(lead_dir.resolve()),
        "VT_BOT_ORIGIN": "local",
    }

    create_helper, write_prompt, add_schedule, show_runner = lead_record["calls"]
    assert create_helper[1]["returncode"] == 0, create_helper[1]["stderr"]
    assert write_prompt[1]["returncode"] == 0, write_prompt[1]["stderr"]
    assert add_schedule[1]["returncode"] == 0, add_schedule[1]["stderr"]
    assert show_runner[1]["returncode"] == 1
    refusal = json.loads(show_runner[1]["stdout"])["error"]
    assert refusal["code"] == "BOT_FORBIDDEN"
    assert refusal["details"]["reason"] == "department"

    department = _ok(_pbt(home, "departments", "show", "research", "--json"))
    assert department["members"] == ["lead", "helper"]
    helper = _ok(_pbt(home, "bots", "show", "helper", "--json"))
    assert helper["department"] == "research"

    schedules = _ok(_pbt(home, "bots", "schedules", "list", "helper", "--json"))
    assert schedules["total"] == 1
    schedule = schedules["items"][0]
    assert schedule["id"] == "daily"
    assert schedule["name"] == "Daily"
    assert schedule["trigger_text"] == "Every hour"
    assert schedule["prompt"] == "Write the daily note."
    assert schedule["created_by"] == "bot:lead"
    assert "session" not in schedule and "session_id" not in schedule
    next_run_at = schedule["next_run_at"]
    assert isinstance(next_run_at, str)

    audit = _audit(home)
    refused = [
        entry
        for entry in audit
        if entry["kind"] == "refused"
        and entry["actor"] == "bot:lead"
        and entry["command"] == "bots show"
        and entry["target"] == "runner"
    ]
    assert refused, "the head's refused bots show has no audit line"
    assert refused[-1]["code"] == "BOT_FORBIDDEN"

    instruction = (lead_dir / "CLAUDE.md").read_text(encoding="utf-8")
    assert "## Department `research` (Research)" in instruction
    assert (lead_dir / ".vt" / "skills" / "manage-department" / "SKILL.md").is_file()

    # 3. One scheduler pass fires the schedule as a scheduled turn of helper.
    due = _stamp(_moment(next_run_at) + timedelta(seconds=10))
    due_pass = _ok(_pbt(home, "bots", "schedules", "run-due", "--now", due, "--json"))
    assert due_pass["status"] == "done"
    assert len(due_pass["started"]) == 1
    run = due_pass["started"][0]
    assert run["bot_id"] == "helper"
    assert run["schedule_id"] == "daily"
    assert run["trigger"] == "schedule"
    assert run["actor"] == "scheduler"
    assert run["status"] == "ok", run
    assert run["session_id"] is not None

    helper_record = _records(record_dir)["Write the daily note."]
    assert helper_record["env"]["VT_BOT_ID"] == "helper"
    assert helper_record["env"]["VT_BOT_ORIGIN"] == "schedule"
    memory_append, run_again = helper_record["calls"]
    assert memory_append[1]["returncode"] == 0, memory_append[1]["stderr"]
    assert run_again[1]["returncode"] == 1
    run_refusal = json.loads(run_again[1]["stdout"])["error"]
    assert run_refusal["code"] == "BOT_FORBIDDEN"
    assert run_refusal["details"]["reason"] == "schedule"

    sessions = _ok(_pbt(home, "chat", "sessions", "list", "--bot", "helper", "--json"))
    assert len(sessions["items"]) == 1
    assert sessions["items"][0]["schedule_id"] == "daily"
    assert run["session_id"] == sessions["items"][0]["id"]

    runs = _ok(_pbt(home, "bots", "schedules", "runs", "helper", "daily", "--json"))
    assert runs["total"] == 1
    assert runs["items"][0]["status"] == "ok"
    assert runs["items"][0]["session_id"] == sessions["items"][0]["id"]

    memory = (home / "bots" / "helper" / "MEMORY.md").read_text(encoding="utf-8")
    assert "daily done" in memory

    audit = _audit(home)
    run_lines = [
        entry for entry in audit if entry["kind"] == "run" and entry["actor"] == "scheduler"
    ]
    assert run_lines, "the scheduler wrote no run audit line"
    assert run_lines[-1]["target"] == "helper"
    assert run_lines[-1]["ok"] is True

    # Run now opens a chat session of its own, and each run links to its own session (D-129).
    manual = _ok(_pbt(home, "bots", "schedules", "run", "helper", "daily", "--json"))
    assert manual["status"] == "ok", manual
    assert manual["trigger"] == "manual"
    assert manual["session_id"] not in (None, run["session_id"])
    sessions = _ok(_pbt(home, "chat", "sessions", "list", "--bot", "helper", "--json"))
    assert {item["id"] for item in sessions["items"]} == {run["session_id"], manual["session_id"]}
    assert {item["schedule_id"] for item in sessions["items"]} == {"daily"}
    runs = _ok(_pbt(home, "bots", "schedules", "runs", "helper", "daily", "--json"))
    assert {item["session_id"] for item in runs["items"]} == {
        run["session_id"],
        manual["session_id"],
    }

    # 4. A paused schedule fires nothing and its run history does not grow.
    runs_file = home / "bots" / ".schedules" / "runs" / "helper.jsonl"
    before = runs_file.read_text(encoding="utf-8").splitlines()
    _ok(_pbt(home, "bots", "schedules", "pause", "helper", "daily", "--json"))
    later = _stamp(_moment(due) + timedelta(hours=2))
    paused_pass = _ok(_pbt(home, "bots", "schedules", "run-due", "--now", later, "--json"))
    assert paused_pass["status"] == "done"
    assert paused_pass["started"] == []
    assert paused_pass["skipped"] == []
    assert runs_file.read_text(encoding="utf-8").splitlines() == before

    # 5. Demotion takes effect on the next turn and on the head's next command.
    _ok(_pbt(home, "departments", "edit", "research", "--clear-head", "--json"))
    assert _ok(_chat(home, "lead", "hello"))["session"]["bot_id"] == "lead"
    assert not (lead_dir / ".vt" / "skills" / "manage-department").exists()
    assert (lead_dir / ".vt" / "skills" / "schedules" / "SKILL.md").is_file()

    refused_show = _pbt(home, "bots", "show", "helper", "--json", bot_id="lead")
    error = _error(refused_show)
    assert error["code"] == "BOT_FORBIDDEN"
    assert error["details"]["reason"] == "bound"
    assert error["details"]["bot"] == "lead"
