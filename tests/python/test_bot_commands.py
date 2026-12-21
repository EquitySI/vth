"""The command registry of a bot (Spec 32 section 7.8).

Registering pins the program and every pinned file; a changed or missing file, or a definition
edited by hand, is ``COMMAND_CHANGED`` and the script does not run; the name, argument,
environment and timeout rules; only the person registers; ``replace`` pins again; a command a
schedule runs is ``COMMAND_IN_USE``; the file is closed and private. Every script is a fake.
"""

from __future__ import annotations

import json
import os
import stat
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from vector_trading.services.bots.command_runner import CommandRunner
from vector_trading.services.bots.commands import (
    COMMAND_FIELDS,
    SCHEMA,
    CommandRegistry,
    command_info,
    file_sha256,
    pin_of,
)
from vector_trading.services.bots.errors import (
    BotForbidden,
    BotNotFound,
    CommandChanged,
    CommandInUse,
    CommandInvalid,
    CommandNotFound,
)
from vector_trading.services.bots.paths import bots_root, commands_file
from vector_trading.services.bots.schedule_store import ScheduleStore
from vector_trading.services.bots.triggers import TriggerInput

NOW = datetime(2026, 11, 22, 5, 0, tzinfo=UTC)
RUN_ID = "login.20261122T050000Z"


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
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "login.py").write_text(
        "import pathlib, sys\npathlib.Path(sys.argv[1]).write_text('ran')\nprint('hello')\n",
        encoding="utf-8",
    )
    (scripts / "settings.toml").write_text("user = 'fake'\n", encoding="utf-8")
    return tmp_path


def register(home: Path, **options: Any) -> dict[str, Any]:
    script = home / "scripts" / "login.py"
    values: dict[str, Any] = {
        "program": sys.executable,
        "args": [str(script), str(home / "marker")],
        "files": [str(script), str(home / "scripts" / "settings.toml")],
    }
    values.update(options)
    return CommandRegistry(home, clock).register("ops", "login", **values)


def test_register_pins_the_program_and_the_files(home: Path) -> None:
    record = register(home, env=["FAKE_USER"], secret_env=["FAKE_KEY"], secret_out=["FAKE_TOKEN"])
    assert list(record) == list(COMMAND_FIELDS)
    script = str(home / "scripts" / "login.py")
    assert [item["path"] for item in record["files"]] == [
        sys.executable,
        script,
        str(home / "scripts" / "settings.toml"),
    ]
    assert record["files"][1]["sha256"] == file_sha256(script)
    assert record["pin"] == pin_of(record)
    assert (record["registered_at"], record["registered_by"]) == ("2026-11-22T05:00:00Z", "user")
    assert record["timeout_seconds"] == 300 and record["cwd"] is None
    path = commands_file(bots_root(home), "ops")
    assert path == home / "bots" / ".schedules" / "commands" / "ops.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert (payload["schema"], payload["bot_id"]) == (SCHEMA, "ops")
    assert CommandRegistry(home, clock).verify("ops", "login") == record
    assert command_info(record)["files"][1] == script
    audit = CommandRegistry(home, clock).audit.read()
    assert audit[0]["command"] == "bots commands add" and audit[0]["target"] == "ops"
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700


def test_a_bare_program_name_is_resolved_on_the_path(home: Path) -> None:
    folder = Path(sys.executable).parent
    name = Path(sys.executable).name
    registry = CommandRegistry(home, clock)
    record = registry.register("ops", "bare", program=name, search_path=str(folder))
    assert record["program"] == os.path.abspath(str(folder / name))
    with pytest.raises(CommandInvalid) as caught:
        registry.register("ops", "ghost", program="no-such-program-xyz", search_path=str(folder))
    assert caught.value.reason == "program"
    with pytest.raises(CommandInvalid):
        registry.register("ops", "rel", program="scripts/login.py")


def test_a_changed_script_is_command_changed_and_does_not_run(home: Path) -> None:
    register(home)
    (home / "scripts" / "login.py").write_text("print('other')\n", encoding="utf-8")
    with pytest.raises(CommandChanged) as caught:
        CommandRegistry(home, clock).verify("ops", "login")
    assert caught.value.code == "COMMAND_CHANGED"
    assert caught.value.details["file"] == str(home / "scripts" / "login.py")
    outcome = CommandRunner(home, clock).run("ops", "login", RUN_ID)
    assert outcome.status == "failed" and outcome.exit_code is None
    assert outcome.error is not None and outcome.error["code"] == "COMMAND_CHANGED"
    assert outcome.log is None
    assert not (home / "marker").exists()


def test_a_changed_pinned_file_or_a_missing_one_is_command_changed(home: Path) -> None:
    register(home)
    settings = home / "scripts" / "settings.toml"
    settings.write_text("user = 'someone else'\n", encoding="utf-8")
    with pytest.raises(CommandChanged, match="changed since"):
        CommandRegistry(home, clock).verify("ops", "login")
    settings.unlink()
    with pytest.raises(CommandChanged, match="is missing"):
        CommandRegistry(home, clock).verify("ops", "login")


def test_a_definition_edited_by_hand_is_command_changed(home: Path) -> None:
    register(home)
    path = commands_file(bots_root(home), "ops")
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["commands"][0]["args"].append("--extra")
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(CommandChanged) as caught:
        CommandRegistry(home, clock).verify("ops", "login")
    assert caught.value.reason == "definition"
    assert CommandRunner(home, clock).run("ops", "login", RUN_ID).error == {
        "code": "COMMAND_CHANGED",
        "message": str(caught.value),
    }
    assert not (home / "marker").exists()


def test_replace_pins_again(home: Path) -> None:
    register(home)
    (home / "scripts" / "login.py").write_text("print('v2')\n", encoding="utf-8")
    with pytest.raises(CommandInvalid) as caught:
        register(home)
    assert caught.value.reason == "exists"
    record = register(home, replace=True)
    assert CommandRegistry(home, clock).verify("ops", "login") == record


def test_only_the_person_registers(home: Path) -> None:
    registry = CommandRegistry(home, clock, actor="bot:ops", origin="schedule")
    with pytest.raises(BotForbidden) as caught:
        registry.register("ops", "login", program=sys.executable)
    assert caught.value.reason == "actor"
    assert not commands_file(bots_root(home), "ops").exists()


@pytest.mark.parametrize(
    ("options", "reason"),
    [
        ({"args": ["--token=abc123"]}, "secret"),
        ({"args": ["a\x00b"]}, "args"),
        ({"args": "one string"}, "args"),
        ({"env": ["LD_PRELOAD"]}, "env"),
        ({"env": ["VT_CONNECTORS_KEY"]}, "env"),
        ({"env": ["VT_BOT_ID"]}, "env"),
        ({"env": ["BAD-NAME"]}, "env"),
        ({"env": ["A", "A"]}, "env"),
        ({"secret_env": ["lower"]}, "secret_env"),
        ({"secret_env": ["PATH"]}, "secret_env"),
        ({"env": ["FAKE_KEY"], "secret_env": ["FAKE_KEY"]}, "secret_env"),
        ({"secret_out": ["VT_SECRET_OUT"]}, "secret_out"),
        ({"timeout_seconds": 0}, "timeout"),
        ({"timeout_seconds": 14_401}, "timeout"),
        ({"timeout_seconds": True}, "timeout"),
        ({"cwd": "relative"}, "cwd"),
        ({"files": ["relative.py"]}, "files"),
        ({"files": ["/no/such/file.py"]}, "files"),
    ],
)
def test_bad_definitions_are_refused(home: Path, options: dict[str, Any], reason: str) -> None:
    with pytest.raises(CommandInvalid) as caught:
        register(home, **options)
    assert caught.value.code == "COMMAND_INVALID"
    assert caught.value.reason == reason


@pytest.mark.parametrize("name", ["A", "Login", "a", "-x", "x--y", "x" * 33])
def test_bad_names_are_refused(home: Path, name: str) -> None:
    with pytest.raises(CommandInvalid) as caught:
        CommandRegistry(home, clock).register("ops", name, program=sys.executable)
    assert caught.value.reason == "name"


def test_get_list_and_unknown_names(home: Path) -> None:
    registry = CommandRegistry(home, clock)
    assert registry.list("ops") == []
    register(home)
    assert [item["name"] for item in registry.list("ops")] == ["login"]
    with pytest.raises(CommandNotFound) as caught:
        registry.get("ops", "other")
    assert caught.value.code == "COMMAND_NOT_FOUND"
    with pytest.raises(BotNotFound):
        registry.list("ghost")


def test_a_command_a_schedule_runs_is_in_use(home: Path) -> None:
    register(home)
    store = ScheduleStore(home, clock)
    store.add(
        "ops", "daily-login", kind="command", command="login", trigger=TriggerInput(every="1h")
    )
    registry = CommandRegistry(home, clock)
    with pytest.raises(CommandInUse) as caught:
        registry.remove("ops", "login")
    assert caught.value.code == "COMMAND_IN_USE"
    assert caught.value.details["schedule"] == "daily-login"
    store.delete("ops", "daily-login")
    assert registry.remove("ops", "login") == {"bot_id": "ops", "name": "login", "removed": True}
    with pytest.raises(CommandNotFound):
        registry.remove("ops", "login")


def test_the_registry_file_is_closed(home: Path) -> None:
    register(home)
    path = commands_file(bots_root(home), "ops")
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["commands"][0]["extra"] = 1
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(CommandInvalid) as caught:
        CommandRegistry(home, clock).get("ops", "login")
    assert caught.value.reason == "file"
    payload["schema"] = "vt.bot.commands.v2"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(CommandInvalid) as caught:
        CommandRegistry(home, clock).get("ops", "login")
    assert caught.value.reason == "version"
