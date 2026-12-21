"""Command runs: the runner of registered commands and a command schedule end to end (Spec 32
sections 7.8, 7.9 and 8.11).

A fake login script reads a fake key, prints it (the log must hide it), stores a fake token and
ends: the run is ``ok`` with exit 0, log lines and the token in the encrypted store, and neither
value is in the run line, the run log, the audit log or any file under ``bots/`` except
``.secrets/*.enc``. Also: the environment holds only the allow list and the declared names, a
timeout kills the child and its grandchild, a non-zero exit, a missing secret, an undeclared
output, and a cancelled run. Every script, key and token is a fake.
"""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from vector_trading.services.bots.command_runner import CommandRunner, parse_secret_out
from vector_trading.services.bots.commands import ALLOWED_ENV, RUNNER_ENV, CommandRegistry
from vector_trading.services.bots.errors import CommandInvalid
from vector_trading.services.bots.paths import bots_root, run_log_file, runs_file
from vector_trading.services.bots.run_logs import SECRET_MARK, read_log
from vector_trading.services.bots.schedule_model import RunRequest
from vector_trading.services.bots.schedule_runner import Runner
from vector_trading.services.bots.schedule_store import ScheduleStore
from vector_trading.services.bots.secrets import BotSecrets
from vector_trading.services.bots.triggers import TriggerInput

NOW = datetime(2026, 11, 22, 5, 0, tzinfo=UTC)
RUN_ID = "login.20261122T050000Z"
FAKE_KEY = "fake-key-7f3a9c41e2"
TOKEN = "tok-" + FAKE_KEY[::-1]

LOGIN = """\
import os
print("logging in as", os.environ.get("FAKE_USER", "?"))
key = os.environ["FAKE_API_KEY"]
print("debug key", key)
token = "tok-" + key[::-1]
with open(os.environ["VT_SECRET_OUT"], "a", encoding="utf-8") as handle:
    handle.write("FAKE_TOKEN=" + token + "\\n")
print("token", token, flush=True)
print("done")
"""

ENV_DUMP = """\
import os, sys
with open(sys.argv[1], "w", encoding="utf-8") as handle:
    handle.write("\\n".join(sorted(os.environ)))
"""

SPAWNS = """\
import os, subprocess, sys, time
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
with open(sys.argv[1], "w", encoding="utf-8") as handle:
    handle.write(f"{os.getpid()} {child.pid}")
time.sleep(60)
"""


def clock() -> datetime:
    return NOW


def make_bot(root: Path, bot_id: str) -> None:
    directory = root / bot_id
    directory.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema": "vt.bot.v1",
        "id": bot_id,
        "name": bot_id.capitalize(),
        "description": "",
        "kind": "bot",
        "enabled": True,
        "harness": {"name": None, "model": None, "reasoning": None, "extra_args": []},
        "platform_access": "read",
        "created_at": "2026-11-22T05:00:00Z",
        "updated_at": "2026-11-22T05:00:00Z",
    }
    (directory / "bot.json").write_text(json.dumps(payload), encoding="utf-8")


@pytest.fixture
def home(tmp_path: Path) -> Path:
    make_bot(bots_root(tmp_path), "ops")
    (tmp_path / "scripts").mkdir()
    return tmp_path


def script(home: Path, name: str, text: str) -> str:
    path = home / "scripts" / name
    path.write_text(text, encoding="utf-8")
    return str(path)


def register(home: Path, name: str, path: str, *args: str, **options: Any) -> dict[str, Any]:
    return CommandRegistry(home, clock).register(
        "ops", name, program=sys.executable, args=[path, *args], files=[path], **options
    )


def environ(**extra: str) -> dict[str, str]:
    base = {key: value for key, value in os.environ.items() if key in ALLOWED_ENV}
    base.update(extra)
    return base


def login_home(home: Path) -> None:
    register(
        home,
        "login",
        script(home, "login.py", LOGIN),
        env=["FAKE_USER"],
        secret_env=["FAKE_API_KEY"],
        secret_out=["FAKE_TOKEN"],
    )
    BotSecrets(home, clock).set("ops", "FAKE_API_KEY", FAKE_KEY)


def run_now(home: Path, runner: Runner) -> dict[str, Any]:
    request = RunRequest(
        home=home,
        bot_id="ops",
        schedule_id="daily-login",
        trigger="manual",
        actor="user",
        due_at=None,
    )
    claim = runner.claim("ops", 2)
    started = runner.start(request, claim)
    return runner.finish(request, claim, started)


def test_a_command_schedule_runs_the_fake_login_and_hides_every_secret(home: Path) -> None:
    login_home(home)
    store = ScheduleStore(home, clock)
    store.add(
        "ops",
        "daily-login",
        kind="command",
        command="login",
        trigger=TriggerInput(cron="0 8 * * *", tz="UTC"),
    )
    commands = CommandRunner(home, clock, environ=environ(FAKE_USER="alice", SNEAKY="x"))
    final = run_now(home, Runner(home, clock, commands=commands))

    assert (final["status"], final["exit_code"], final["kind"]) == ("ok", 0, "command")
    assert final["error"] is None and final["session_id"] is None
    assert final["log"] == f"logs/ops/{final['run_id']}.log"
    lines = read_log(bots_root(home), "ops", final["run_id"])
    assert lines is not None
    assert lines[0].startswith(f"# run {final['run_id']}: bot ops, command login, started ")
    assert "logging in as alice" in lines
    assert f"debug key {SECRET_MARK}" in lines and f"token {SECRET_MARK}" in lines
    assert "done" in lines and lines[-1].startswith("# exit 0, status ok, finished ")
    assert BotSecrets(home, clock).get("ops", "FAKE_TOKEN") == TOKEN
    assert store.get("ops", "daily-login")["state"]["last_status"] == "ok"

    run_lines = runs_file(bots_root(home), "ops").read_text(encoding="utf-8")
    assert [json.loads(line)["status"] for line in run_lines.splitlines()] == ["running", "ok"]
    audit = (home / "bots" / "audit.log").read_text(encoding="utf-8")
    assert '"command":"bots schedules run"' in audit
    assert '"command":"bots secrets set"' in audit
    for value in (FAKE_KEY, TOKEN):
        assert value not in json.dumps(final)
        assert value not in run_lines
        checked = 0
        for path in (home / "bots").rglob("*"):
            if not path.is_file():
                continue
            if path.parent.name == ".secrets" and path.suffix == ".enc":
                continue
            assert value.encode() not in path.read_bytes(), path
            checked += 1
        assert checked >= 5


def test_the_environment_holds_only_the_allow_list_and_the_declared_names(home: Path) -> None:
    out = home / "env.txt"
    register(
        home,
        "env-dump",
        script(home, "env_dump.py", ENV_DUMP),
        str(out),
        env=["FAKE_USER", "FAKE_ABSENT"],
        secret_env=["FAKE_API_KEY"],
    )
    BotSecrets(home, clock).set("ops", "FAKE_API_KEY", FAKE_KEY)
    parent = environ(FAKE_USER="alice", SNEAKY="x", VT_CONNECTORS_KEY="fake", VT_HOME="/x")
    outcome = CommandRunner(home, clock, environ=parent).run("ops", "env-dump", RUN_ID)
    assert outcome.status == "ok", outcome
    names = set(out.read_text(encoding="utf-8").split())
    allowed = set(ALLOWED_ENV) | {"FAKE_USER", "FAKE_API_KEY", "VT_BOT_ID", "VT_RUN_ID"}
    assert names <= allowed, names - allowed
    assert {"FAKE_USER", "FAKE_API_KEY", "VT_BOT_ID", "VT_RUN_ID"} <= names
    assert not names & {"SNEAKY", "VT_CONNECTORS_KEY", "VT_HOME", "FAKE_ABSENT", "VT_SECRET_OUT"}
    assert set(RUNNER_ENV) >= {"VT_BOT_ID", "VT_RUN_ID", "VT_SECRET_OUT"}


def _gone(pid: int) -> bool:
    try:
        with open(f"/proc/{pid}/stat", encoding="ascii") as handle:
            return handle.read().split(") ")[-1].startswith("Z")
    except FileNotFoundError:
        return True
    except OSError:
        pass
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


@pytest.mark.skipif(os.name != "posix", reason="process groups of POSIX")
def test_a_timeout_kills_the_child_and_its_grandchild(home: Path) -> None:
    pids = home / "pids.txt"
    register(home, "hang", script(home, "spawns.py", SPAWNS), str(pids), timeout_seconds=1)
    started = time.monotonic()
    outcome = CommandRunner(home, clock, environ=environ()).run("ops", "hang", RUN_ID)
    assert time.monotonic() - started < 20
    assert outcome.status == "timeout" and outcome.exit_code is None
    assert outcome.error is not None and outcome.error["code"] == "SCHEDULE_TIMEOUT"
    parent, child = (int(value) for value in pids.read_text(encoding="utf-8").split())
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and not (_gone(parent) and _gone(child)):
        time.sleep(0.05)
    assert _gone(parent) and _gone(child)
    lines = read_log(bots_root(home), "ops", RUN_ID)
    assert lines is not None and lines[-1].startswith("# exit none, status timeout")


def test_a_non_zero_exit_fails_and_stores_nothing(home: Path) -> None:
    path = script(
        home,
        "fails.py",
        "import os, sys\nopen(os.environ['VT_SECRET_OUT'], 'a').write('FAKE_TOKEN=x1\\n')\n"
        "print('bad')\nsys.exit(3)\n",
    )
    register(home, "fails", path, secret_out=["FAKE_TOKEN"])
    outcome = CommandRunner(home, clock, environ=environ()).run("ops", "fails", RUN_ID)
    assert (outcome.status, outcome.exit_code) == ("failed", 3)
    assert outcome.error is not None and outcome.error["code"] == "SCHEDULE_FAILED"
    assert "exited with code 3" in outcome.error["message"]
    assert BotSecrets(home, clock).names("ops") == []
    assert run_log_file(bots_root(home), "ops", RUN_ID).is_file()


def test_a_missing_secret_does_not_start_the_command(home: Path) -> None:
    marker = home / "marker"
    path = script(home, "mark.py", "import sys\nopen(sys.argv[1], 'w').write('ran')\n")
    register(home, "mark", path, str(marker), secret_env=["FAKE_API_KEY"])
    outcome = CommandRunner(home, clock, environ=environ()).run("ops", "mark", RUN_ID)
    assert outcome.error is not None and outcome.error["code"] == "SECRET_MISSING"
    assert outcome.status == "failed" and not marker.exists()


def test_an_undeclared_output_name_fails_and_is_hidden(home: Path) -> None:
    path = script(
        home,
        "leaks.py",
        "import os\nopen(os.environ['VT_SECRET_OUT'], 'a').write('OTHER=fake-leak-99\\n')\n"
        "print('wrote fake-leak-99')\n",
    )
    register(home, "leaks", path, secret_out=["FAKE_TOKEN"])
    outcome = CommandRunner(home, clock, environ=environ()).run("ops", "leaks", RUN_ID)
    assert outcome.status == "failed" and outcome.exit_code == 0
    assert outcome.error is not None and outcome.error["code"] == "COMMAND_INVALID"
    assert "fake-leak-99" not in outcome.error["message"]
    log = run_log_file(bots_root(home), "ops", RUN_ID).read_text(encoding="utf-8")
    assert "fake-leak-99" not in log and f"wrote {SECRET_MARK}" in log
    assert BotSecrets(home, clock).names("ops") == []


def test_a_cancelled_run_is_stopped(home: Path) -> None:
    class Cancel:
        cancelled = True

    pids = home / "pids.txt"
    register(home, "hang", script(home, "spawns.py", SPAWNS), str(pids))
    runner = CommandRunner(home, clock, environ=environ(), cancel=Cancel())
    outcome = runner.run("ops", "hang", RUN_ID)
    assert outcome.status == "failed"
    assert outcome.error == {"code": "CANCELLED", "message": "the run was cancelled"}


def test_secret_output_lines_are_parsed_strictly() -> None:
    assert parse_secret_out(b"A_TOKEN=x=y\n\n", ["A_TOKEN"]) == {"A_TOKEN": "x=y"}
    for raw in (b"just-a-value\n", b"B=1\n", b"A_TOKEN=\n", b"\xff=1\n"):
        with pytest.raises(CommandInvalid) as caught:
            parse_secret_out(raw, ["A_TOKEN"])
        assert b"just-a-value".decode() not in str(caught.value)
