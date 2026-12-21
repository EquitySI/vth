"""``bots commands``, ``bots secrets`` and ``bots schedules log`` (Spec 32 sections 10.16, 10.17).

Registering a command and storing a secret work only on a command the person types on their own
terminal: a call that is not typed, a process that does not lead its terminal, ``VT_BOT_ID``, the
gateway and a real process started by another program are refused with ``BOT_FORBIDDEN`` reason
``terminal`` and the command to type, before anything is stored. Every script and value here is
fake.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from tests.cli.conftest import Out
from tests.cli.test_harness_program_caller import CHILD, TERMINAL, VTH
from vector_trading.cli import runner
from vector_trading.cli.main import app
from vector_trading.server.app import create_app
from vector_trading.services.bots.paths import bots_root, commands_file, secrets_dir
from vector_trading.services.settings import load_settings

pytestmark = pytest.mark.skipif(os.name != "posix", reason="the fake script needs POSIX")

FAKE_KEY = "fake-key-cmdtest-0001"
FAKE_TOKEN = "fake-token-cmdtest-0002"  # noqa: S105 - a fake value


def fake_login_script(directory: Path) -> Path:
    """A fake login script: reads ``FAKE_API_KEY``, stores ``FAKE_TOKEN`` through
    ``VT_SECRET_OUT`` and prints one line (never the values)."""
    path = directory / "fake_login.py"
    path.write_text(
        "import os\n"
        "assert os.environ['FAKE_API_KEY']\n"
        "with open(os.environ['VT_SECRET_OUT'], 'w', encoding='utf-8') as out:\n"
        f"    out.write('FAKE_TOKEN={FAKE_TOKEN}\\n')\n"
        "print('logged in')\n",
        encoding="utf-8",
    )
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.delenv("VT_BOT_ID", raising=False)
    monkeypatch.delenv("VT_BOT_ORIGIN", raising=False)
    (tmp_path / "alphas").mkdir()
    return tmp_path


def _invoke(
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
    *argv: str,
    typed: bool = False,
    terminal: bool = False,
    input: str | None = None,
) -> Out:
    """Run ``vth <argv> --json`` in process; ``typed`` and ``terminal`` as in #459's tests."""
    words = [*argv, "--json", "--home", str(home)]
    with monkeypatch.context() as patch:
        patch.setattr(runner, "_leads_terminal", lambda: terminal)
        patch.setattr(sys, "argv", ["vth", *words] if typed else ["vth"])
        result = CliRunner().invoke(app, words, input=input)
    return Out(result.exit_code, result.stdout, result.stderr)


@pytest.fixture
def vth(home: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Out]:
    """A call that is not on a terminal (a program that starts vth)."""

    def run(*argv: str, input: str | None = None) -> Out:
        return _invoke(home, monkeypatch, *argv, input=input)

    return run


@pytest.fixture
def person(home: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Out]:
    """A call the person types on their own terminal."""

    def run(*argv: str, input: str | None = None) -> Out:
        return _invoke(home, monkeypatch, *argv, typed=True, terminal=True, input=input)

    return run


def ok(out: Out) -> dict[str, Any]:
    assert out.code == 0, out.stderr + out.stdout
    envelope = out.json()
    assert envelope["ok"] is True, envelope
    data: dict[str, Any] = envelope["data"]
    return data


def error(out: Out) -> dict[str, Any]:
    assert out.code != 0, out.stdout
    envelope = out.json()
    assert envelope["ok"] is False, envelope
    found: dict[str, Any] = envelope["error"]
    return found


def _terminal_refusal(found: dict[str, Any], path: str) -> None:
    assert found["code"] == "BOT_FORBIDDEN", found
    assert found["details"]["reason"] == "terminal"
    assert found["details"]["command"] == path
    assert f"Type it there: vth {path}" in found["message"]


@pytest.fixture
def ops(vth: Callable[..., Out], home: Path) -> Path:
    """Bot ``ops`` and the fake login script; returns the script."""
    ok(vth("bots", "create", "ops"))
    return fake_login_script(home)


def _register(person: Callable[..., Out], script: Path, *extra: str) -> dict[str, Any]:
    return ok(
        person(
            "bots", "commands", "add", "ops", "fake-login", "--program", sys.executable,
            f"--arg={script}", "--file", str(script), "--secret-env", "FAKE_API_KEY",
            "--secret-out", "FAKE_TOKEN", "--timeout-seconds", "60", *extra,
        )
    )  # fmt: skip


# ------------------------------------------------------------------------------ registration


def test_a_person_on_their_terminal_registers_lists_and_removes_a_command(
    person: Callable[..., Out], vth: Callable[..., Out], ops: Path, home: Path
) -> None:
    data = _register(person, ops)
    assert data["bot_id"] == "ops"
    assert data["name"] == "fake-login"
    assert data["program"] == sys.executable
    assert data["args"] == [str(ops)]
    assert data["files"] == [sys.executable, str(ops)]
    assert data["secret_env"] == ["FAKE_API_KEY"]
    assert data["secret_out"] == ["FAKE_TOKEN"]
    assert data["registered_by"] == "user"

    listed = ok(vth("bots", "commands", "list", "ops"))
    assert listed["total"] == 1
    item = listed["items"][0]
    assert (item["name"], item["state"], item["problem"]) == ("fake-login", "ok", None)

    text = person("bots", "commands", "list", "ops")
    assert text.code == 0

    ops.write_text(ops.read_text(encoding="utf-8") + "# changed\n", encoding="utf-8")
    changed = ok(vth("bots", "commands", "list", "ops"))["items"][0]
    assert changed["state"] == "changed"
    assert str(ops) in changed["problem"]

    again = error(person("bots", "commands", "add", "ops", "fake-login", "--program", "/bin/true"))
    assert again["details"]["reason"] == "exists"
    assert _register(person, ops, "--replace")["name"] == "fake-login"
    assert ok(vth("bots", "commands", "list", "ops"))["items"][0]["state"] == "ok"

    removed = ok(vth("bots", "commands", "remove", "ops", "fake-login"))
    assert removed == {"bot_id": "ops", "name": "fake-login", "removed": True}
    assert ok(vth("bots", "commands", "list", "ops"))["items"] == []


@pytest.mark.parametrize(
    ("typed", "terminal"),
    [(False, False), (True, False), (False, True)],
    ids=["program", "typed-no-terminal", "terminal-not-typed"],
)
def test_registration_off_the_terminal_is_refused_with_the_command_to_type(
    home: Path, monkeypatch: pytest.MonkeyPatch, ops: Path, typed: bool, terminal: bool
) -> None:
    argv = ["bots", "commands", "add", "ops", "fake-login", "--program", "/bin/true"]
    found = error(_invoke(home, monkeypatch, *argv, typed=typed, terminal=terminal))
    _terminal_refusal(found, "bots commands add")
    assert "vth bots commands add ops fake-login --program /bin/true" in found["message"]
    assert not commands_file(bots_root(home), "ops").exists()

    secret = _invoke(
        home, monkeypatch, "bots", "secrets", "set", "ops", "FAKE_API_KEY",
        typed=typed, terminal=terminal, input=FAKE_KEY,
    )  # fmt: skip
    _terminal_refusal(error(secret), "bots secrets set")
    assert FAKE_KEY not in secret.stdout + secret.stderr
    assert not secrets_dir(bots_root(home), "ops").exists()


def test_a_bot_id_in_the_environment_is_refused_even_when_typed(
    person: Callable[..., Out], ops: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VT_BOT_ID", "ops")
    found = error(person("bots", "commands", "add", "ops", "fake-login", "--program", "/bin/true"))
    _terminal_refusal(found, "bots commands add")
    _terminal_refusal(
        error(person("bots", "secrets", "set", "ops", "FAKE_API_KEY", input=FAKE_KEY)),
        "bots secrets set",
    )
    assert not commands_file(bots_root(home), "ops").exists()


@pytest.fixture
def client(home: Path) -> Iterator[TestClient]:
    settings = load_settings({"VT_HOME": str(home)})
    with TestClient(create_app(settings, web_dist=home / "none")) as c:
        yield c


def test_the_gateway_is_refused_registration_and_secrets(
    client: TestClient, ops: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    argv = ["bots", "commands", "add", "ops", "fake-login", "--program", sys.executable]
    monkeypatch.setattr(runner, "_leads_terminal", lambda: True)
    monkeypatch.setattr(sys, "argv", ["vth", *argv])
    refused = client.post("/api/v1/cli", json={"argv": argv}).json()
    _terminal_refusal(refused["error"], "bots commands add")
    secret = ["bots", "secrets", "set", "ops", "FAKE_API_KEY"]
    out = client.post("/api/v1/cli", json={"argv": secret, "stdin": FAKE_KEY}).json()
    _terminal_refusal(out["error"], "bots secrets set")
    assert FAKE_KEY not in json.dumps(out)
    assert not commands_file(bots_root(home), "ops").exists()
    assert not secrets_dir(bots_root(home), "ops").exists()
    # the reads and the removal stay open to the web
    listed = client.post("/api/v1/cli", json={"argv": ["bots", "commands", "list", "ops"]}).json()
    assert listed["ok"] is True and listed["data"]["items"] == []


def test_real_processes_register_only_on_a_terminal(home: Path, ops: Path) -> None:
    words = ["bots", "commands", "add", "ops", "fake-login", "--program", "/bin/true", "--json"]
    env = {k: v for k, v in os.environ.items() if not k.startswith("VT_") and k != "HOME"}
    env = {**env, "HOME": str(home), "VT_HOME": str(home)}

    def run(*argv: str, extra: dict[str, str] | None = None) -> dict[str, Any]:
        done = subprocess.run(
            list(argv), capture_output=True, text=True, env={**env, **(extra or {})}, cwd=home,
            stdin=subprocess.DEVNULL, timeout=300, check=False, start_new_session=True,
        )  # fmt: skip
        lines = [line for line in done.stdout.splitlines() if line.startswith('{"ok"')]
        assert lines, done.stdout + done.stderr
        envelope: dict[str, Any] = json.loads(lines[-1])
        return envelope

    _terminal_refusal(run(sys.executable, "-c", CHILD, VTH, *words)["error"], "bots commands add")
    guarded = run(VTH, *words, extra={"VT_BOT_ID": "ops"})["error"]
    assert guarded["code"] == "BOT_CONFIRM_REQUIRED"
    assert guarded["details"]["reason"] == "terminal"
    assert "ask the user to type: vth bots commands add ops fake-login" in guarded["message"]
    assert not commands_file(bots_root(home), "ops").exists()

    person = run(sys.executable, "-c", TERMINAL, VTH, *words)
    assert person["ok"] is True, person
    assert person["data"]["program"] == "/bin/true"


# ------------------------------------------------------------------------------ secrets


def test_secrets_set_list_and_delete_never_show_a_value(
    person: Callable[..., Out], vth: Callable[..., Out], ops: Path, home: Path
) -> None:
    out = person("bots", "secrets", "set", "ops", "FAKE_API_KEY", input=FAKE_KEY + "\n")
    assert ok(out) == {"bot_id": "ops", "name": "FAKE_API_KEY", "stored": True}
    assert FAKE_KEY not in out.stdout + out.stderr
    listed = ok(vth("bots", "secrets", "list", "ops"))
    assert listed == {"bot_id": "ops", "names": ["FAKE_API_KEY"], "total": 1}
    stored = secrets_dir(bots_root(home), "ops") / "FAKE_API_KEY.enc"
    assert stored.is_file() and FAKE_KEY.encode() not in stored.read_bytes()

    bad = error(person("bots", "secrets", "set", "ops", "lower", input=FAKE_KEY))
    assert bad["details"]["reason"] == "name"
    empty = error(person("bots", "secrets", "set", "ops", "EMPTY", input=""))
    assert empty["details"]["reason"] == "value"
    assert error(person("bots", "secrets", "set", "nobody", "X", input="v"))["code"] == (
        "BOT_NOT_FOUND"
    )

    assert ok(vth("bots", "secrets", "delete", "ops", "FAKE_API_KEY"))["deleted"] is True
    assert ok(vth("bots", "secrets", "delete", "ops", "FAKE_API_KEY"))["deleted"] is False
    assert ok(vth("bots", "secrets", "list", "ops"))["names"] == []
    audit = (bots_root(home) / "audit.log").read_text(encoding="utf-8")
    assert "FAKE_API_KEY" not in audit and FAKE_KEY not in audit


# ------------------------------------------------------------------------------ command schedules


def test_a_command_schedule_runs_and_its_log_is_read(
    person: Callable[..., Out], vth: Callable[..., Out], ops: Path, home: Path
) -> None:
    _register(person, ops)
    ok(person("bots", "secrets", "set", "ops", "FAKE_API_KEY", input=FAKE_KEY))
    added = ok(
        vth(
            "bots", "schedules", "add", "ops", "login", "--command", "fake-login",
            "--repeat", "daily", "--time", "08:30", "--tz", "Asia/Ho_Chi_Minh",
        )
    )  # fmt: skip
    assert (added["kind"], added["command"], added["prompt"]) == ("command", "fake-login", None)

    in_use = error(vth("bots", "commands", "remove", "ops", "fake-login"))
    assert in_use["details"]["schedule"] == "login"

    run = ok(vth("bots", "schedules", "run", "ops", "login"))
    assert run["status"] == "ok", run
    assert run["exit_code"] == 0
    log = ok(vth("bots", "schedules", "log", "ops", run["run_id"]))
    assert log["status"] == "ok" and log["exit_code"] == 0 and log["schedule_id"] == "login"
    assert "logged in" in log["lines"]
    assert log["lines"][0].startswith(f"# run {run['run_id']}")
    tail = ok(vth("bots", "schedules", "log", "ops", run["run_id"], "--tail", "1"))
    assert tail["lines"] == log["lines"][-1:] and tail["tail"] == 1
    text = vth("bots", "schedules", "log", "ops", run["run_id"])
    assert text.code == 0
    assert ok(vth("bots", "secrets", "list", "ops"))["names"] == ["FAKE_API_KEY", "FAKE_TOKEN"]

    unknown = error(vth("bots", "schedules", "log", "ops", "login.20260101T000000Z"))
    assert unknown["details"]["reason"] == "run"
    bad_tail = error(vth("bots", "schedules", "log", "ops", run["run_id"], "--tail", "0"))
    assert bad_tail["details"]["reason"] == "limit"
    assert error(vth("bots", "schedules", "log", "nobody", run["run_id"]))["code"] == (
        "BOT_NOT_FOUND"
    )


def test_an_agent_run_has_no_log(vth: Callable[..., Out], home: Path) -> None:
    from vector_trading.services.bots.paths import runs_file

    ok(vth("bots", "create", "ops"))
    path = runs_file(bots_root(home), "ops")
    path.parent.mkdir(parents=True, exist_ok=True)
    line = {
        "schema": "vt.schedules.run.v2", "run_id": "daily.20260105T090000Z", "bot_id": "ops",
        "schedule_id": "daily", "trigger": "manual", "actor": "user", "due_at": None,
        "started_at": "2026-01-05T09:00:00Z", "finished_at": "2026-01-05T09:00:05Z",
        "status": "ok", "reason": None, "late_seconds": 0, "missed_count": 0,
        "session_id": "s_1", "message_id": None, "error": None, "duration_ms": 5000,
        "kind": "agent", "exit_code": None, "log": None,
    }  # fmt: skip
    path.write_text(json.dumps(line) + "\n", encoding="utf-8")
    found = error(vth("bots", "schedules", "log", "ops", "daily.20260105T090000Z"))
    assert found["code"] == "SCHEDULE_INVALID"
    assert found["details"]["reason"] == "log"
