"""The daily-login path end to end (Spec 32 sections 7.8, 7.9, 8.11, 10.6, 10.16, 10.17).

The person registers a fake ``dnse_login.py`` and its fake key on their own terminal. A chat with
the worker bot ``ops`` then lists the bot's commands, shows the next five runs with ``--dry-run``
and adds a ``command`` schedule, all through a fake ``claude`` harness that runs real ``vth``
processes. Running the schedule gives ``ok``, the script's fake token ends up only in
``bots/ops/.secrets/DNSE_TOKEN.enc``, and no file of the home (``bots/``, the chat store, the
audit log, the run log) holds the token or the key. The same chat with ``VT_BOT_ORIGIN=remote``
and a scheduled turn that tries ``add`` both get ``BOT_CONFIRM_REQUIRED``. Every value is fake.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from tests.cli.test_harness_program_caller import seed_harness
from tests.python.fake_harness_plugin import made_harnesses, python_path
from vector_trading.cli import runner
from vector_trading.cli.main import app

__all__ = ["made_harnesses"]

pytestmark = [
    pytest.mark.skipif(os.name != "posix", reason="the fake harness needs POSIX"),
    pytest.mark.usefixtures("made_harnesses"),
]

REPO_ROOT = Path(__file__).resolve().parents[2]
FAKE_KEY = "fake-dnse-key-e2e-5c1a"
FAKE_TOKEN = "fake-dnse-token-e2e-9b7f"  # noqa: S105 - a fake value
ADD = (
    "bots", "schedules", "add", "ops", "daily-login", "--name", "Daily login",
    "--command", "dnse-login", "--repeat", "daily", "--time", "08:30",
    "--tz", "Asia/Ho_Chi_Minh",
)  # fmt: skip

FAKE_LOGIN = f"""\
#!{sys.executable}
\"\"\"A fake DNSE login: reads the fake key, stores a fake token, prints no value.\"\"\"
import os

assert os.environ["DNSE_API_KEY"] == {FAKE_KEY!r}
with open(os.environ["VT_SECRET_OUT"], "w", encoding="utf-8") as out:
    out.write("DNSE_TOKEN={FAKE_TOKEN}\\n")
print("logged in to the fake sandbox")
"""

FAKE_CLAUDE = """#!@PYTHON@
\"\"\"Fake ``claude``: the schedule-task flow of a chat, as real ``vth`` processes.\"\"\"
import json
import os
import pathlib
import subprocess
import sys
import uuid

REPO_ROOT = @REPO_ROOT@
RECORD_DIR = pathlib.Path(@RECORD_DIR@)
ADD = @ADD@

args = sys.argv[1:]
if "--version" in args:
    print("9.9.9 (fake claude)")
    raise SystemExit(0)
prompt = (args[args.index("-p") + 1] if "-p" in args else "").strip()
env = dict(os.environ)
env["PYTHONPATH"] = os.pathsep.join([REPO_ROOT, env.get("PYTHONPATH", "")]).rstrip(os.pathsep)


def vth(*argv):
    done = subprocess.run(
        [sys.executable, "-m", "vector_trading.cli.main", *argv, "--json"],
        env=env, capture_output=True, text=True, check=False,
    )
    return {"argv": list(argv), "returncode": done.returncode, "stdout": done.stdout}


calls = []
if prompt == "log in to DNSE every day at 08:30":
    calls.append(vth("bots", "commands", "list", "ops"))
    calls.append(vth(*ADD, "--dry-run"))
    calls.append(vth(*ADD))
elif prompt == "register my login script":
    calls.append(vth("bots", "commands", "add", "ops", "other", "--program", "/bin/true"))
    calls.append(vth("bots", "secrets", "set", "ops", "OTHER"))
elif prompt == "scheduled check":
    calls.append(vth(*ADD))
record = {"prompt": prompt, "origin": os.environ.get("VT_BOT_ORIGIN"), "calls": calls}
RECORD_DIR.mkdir(parents=True, exist_ok=True)
(RECORD_DIR / f"record-{uuid.uuid4().hex}.json").write_text(json.dumps(record))
print(json.dumps({"type": "system", "subtype": "init", "session_id": "conv-login"}), flush=True)
print(json.dumps({"type": "result", "subtype": "success", "is_error": False,
    "result": "done", "session_id": "conv-login"}), flush=True)
"""


def _vth(home: Path, *argv: str, stdin: str | None = None, **extra: str) -> dict[str, Any]:
    """One real ``vth --json`` process of the person (no terminal), with ``extra`` variables."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
    env.update({"PYTHONPATH": python_path(REPO_ROOT), "VT_HOME": str(home), **extra})
    words = list(argv)
    words.insert(words.index("--") if "--" in words else len(words), "--json")
    done = subprocess.run(
        [sys.executable, "-m", "vector_trading.cli.main", *words],
        cwd=str(REPO_ROOT), env=env, input=stdin, capture_output=True, text=True, check=False,
    )  # fmt: skip
    assert done.stdout, (argv, done.returncode, done.stderr)
    envelope: dict[str, Any] = json.loads(done.stdout)
    return envelope


def _data(envelope: dict[str, Any]) -> dict[str, Any]:
    assert envelope["ok"] is True, envelope
    data: dict[str, Any] = envelope["data"]
    return data


def _typed(home: Path, monkeypatch: pytest.MonkeyPatch, *argv: str, stdin: str = "") -> None:
    """A command the person types on their own terminal (the #459 caller check passes)."""
    words = [*argv, "--json", "--home", str(home)]
    with monkeypatch.context() as patch:
        patch.delenv("VT_BOT_ID", raising=False)
        patch.setattr(runner, "_leads_terminal", lambda: True)
        patch.setattr(sys, "argv", ["vth", *words])
        result = CliRunner().invoke(app, words, input=stdin)
    assert json.loads(result.stdout)["ok"] is True, result.stdout


def _records(record_dir: Path, prompt: str) -> list[dict[str, Any]]:
    found = [json.loads(p.read_text()) for p in sorted(record_dir.glob("record-*.json"))]
    return [record for record in found if record["prompt"] == prompt]


def _envelope(call: dict[str, Any]) -> dict[str, Any]:
    found: dict[str, Any] = json.loads(call["stdout"])
    return found


def _confirm(call: dict[str, Any], reason: str) -> None:
    assert call["returncode"] == 1, call
    found = _envelope(call)["error"]
    assert found["code"] == "BOT_CONFIRM_REQUIRED", found
    assert found["details"]["reason"] == reason
    assert "ask the user to " in found["message"]


def _chat(home: Path, prompt: str, **extra: str) -> dict[str, Any]:
    return _data(_vth(home, "chat", "send", "--new", "--bot", "ops", "--", "new", prompt, **extra))


def _files_with(root: Path, value: bytes) -> list[str]:
    hits = []
    for path in root.rglob("*"):
        if path.is_file() and value in path.read_bytes():
            hits.append(path.relative_to(root).as_posix())
    return sorted(hits)


def test_a_chat_schedules_the_daily_login_and_the_token_stays_encrypted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    home.mkdir()
    record_dir = tmp_path / "records"
    harness = tmp_path / "fake_claude.py"
    harness.write_text(
        FAKE_CLAUDE.replace("@PYTHON@", sys.executable)
        .replace("@REPO_ROOT@", json.dumps(str(REPO_ROOT)))
        .replace("@RECORD_DIR@", json.dumps(str(record_dir)))
        .replace("@ADD@", json.dumps(list(ADD))),
        encoding="utf-8",
    )
    harness.chmod(harness.stat().st_mode | stat.S_IEXEC)
    script = tmp_path / "scripts" / "dnse_login.py"
    script.parent.mkdir()
    script.write_text(FAKE_LOGIN, encoding="utf-8")

    # 1. The person: a bot, the harness, the key and the command, on their own terminal.
    seed_harness(home, "claude", harness)
    _data(_vth(home, "bots", "create", "ops", "--harness", "claude"))
    _typed(home, monkeypatch, "bots", "secrets", "set", "ops", "DNSE_API_KEY", stdin=FAKE_KEY)
    _typed(
        home, monkeypatch, "bots", "commands", "add", "ops", "dnse-login",
        "--program", sys.executable, f"--arg={script}", "--file", str(script),
        "--secret-env", "DNSE_API_KEY", "--secret-out", "DNSE_TOKEN",
    )  # fmt: skip

    # 2. From the phone the chat cannot add it: BOT_CONFIRM_REQUIRED, nothing is written.
    _chat(home, "log in to DNSE every day at 08:30", VT_BOT_ORIGIN="remote")
    (remote,) = _records(record_dir, "log in to DNSE every day at 08:30")
    assert remote["origin"] == "remote"
    listed, dry_run, add = remote["calls"]
    assert _envelope(listed)["data"]["items"][0]["name"] == "dnse-login"
    _confirm(dry_run, "remote")
    _confirm(add, "remote")
    assert _data(_vth(home, "bots", "schedules", "list", "ops"))["total"] == 0

    # 3. A chat at the PC: list, the next five runs, then add.
    _chat(home, "log in to DNSE every day at 08:30")
    local = _records(record_dir, "log in to DNSE every day at 08:30")
    (record,) = [r for r in local if r["origin"] == "local"]
    listed, dry_run, add = record["calls"]
    assert [c["returncode"] for c in record["calls"]] == [0, 0, 0], record
    preview = _envelope(dry_run)["data"]
    assert preview["saved"] is False and len(preview["next_runs"]) == 5
    assert all(moment.endswith("T01:30:00Z") for moment in preview["next_runs"])
    saved = _envelope(add)["data"]
    assert (saved["saved"], saved["kind"], saved["command"]) == (True, "command", "dnse-login")
    assert saved["created_by"] == "bot:ops"

    # A bot can never register a command or store a secret, even in its own chat.
    _chat(home, "register my login script")
    (register,) = _records(record_dir, "register my login script")
    for call in register["calls"]:
        _confirm(call, "terminal")
        assert "vth bots " in _envelope(call)["error"]["message"]

    # 4. The schedule exists with kind command; run it now: ok.
    schedule = _data(_vth(home, "bots", "schedules", "show", "ops", "daily-login"))
    assert (schedule["kind"], schedule["command"], schedule["prompt"]) == (
        "command",
        "dnse-login",
        None,
    )
    run = _data(_vth(home, "bots", "schedules", "run", "ops", "daily-login"))
    assert run["status"] == "ok", run
    assert (run["kind"], run["exit_code"], run["session_id"]) == ("command", 0, None)
    log = _data(_vth(home, "bots", "schedules", "log", "ops", run["run_id"]))
    assert "logged in to the fake sandbox" in log["lines"]
    secrets = _data(_vth(home, "bots", "secrets", "list", "ops"))["names"]
    assert secrets == ["DNSE_API_KEY", "DNSE_TOKEN"]

    # 5. A scheduled turn that tries add: BOT_CONFIRM_REQUIRED.
    _data(
        _vth(home, "bots", "schedules", "add", "ops", "check", "-", "--every", "1d",
             stdin="scheduled check")
    )  # fmt: skip
    turn = _data(_vth(home, "bots", "schedules", "run", "ops", "check"))
    assert turn["status"] == "ok", turn
    (scheduled,) = _records(record_dir, "scheduled check")
    assert scheduled["origin"] == "schedule"
    (attempt,) = scheduled["calls"]
    _confirm(attempt, "schedule")

    # 6. The token and the key are only in their encrypted files.
    enc = home / "bots" / "ops" / ".secrets"
    assert (enc / "DNSE_TOKEN.enc").is_file() and (enc / "DNSE_API_KEY.enc").is_file()
    for checked in (
        home / "bots" / "audit.log",
        home / "bots" / ".schedules" / "logs" / "ops" / f"{run['run_id']}.log",
        home / "bots" / ".schedules" / "runs" / "ops.jsonl",
        home / "chat" / "chat.sqlite3",
    ):
        assert checked.is_file(), checked
    for value in (FAKE_TOKEN, FAKE_KEY):
        # the whole home: bots/, the chat store, the audit log, the run lines and the run log
        assert _files_with(home, value.encode()) == [], value
