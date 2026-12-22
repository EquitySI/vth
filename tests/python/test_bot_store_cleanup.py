"""What a deleted bot leaves behind (Spec 32 section 7.7): its registered commands and run logs.

Through ``vth`` on a temporary home: register a command, run it, delete the bot, make a bot with
the same id: the new bot has no command and no log of the old one. A delete to the trash and a
restore keep both, a purge removes both, and leftovers already on disk are never inherited. The
error codes of the five command and secret errors and the ``nodes ready`` reason are checked on
the same home. Every script and value is fake.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from vector_trading.cli import runner
from vector_trading.cli.main import app
from vector_trading.services.bots.errors import BotExists, BotInvalid, BotNotFound
from vector_trading.services.bots.paths import bots_root, commands_file, logs_dir
from vector_trading.services.bots.store import BotStore

Vth = Callable[..., dict[str, Any]]

pytestmark = pytest.mark.skipif(os.name != "posix", reason="the fake script needs POSIX")


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in ("VT_BOT_ID", "VT_BOT_ORIGIN", "VT_CONNECTORS_KEY", "VT_BOT_SECRETS_KEY"):
        monkeypatch.delenv(name, raising=False)
    (tmp_path / "alphas").mkdir()
    (tmp_path / "hello.py").write_text("print('hello from the old bot')\n", encoding="utf-8")
    return tmp_path


@pytest.fixture
def vth(home: Path, monkeypatch: pytest.MonkeyPatch) -> Vth:
    """One ``vth`` command the person types on their own terminal; returns its envelope."""

    def run(*argv: str, input: str | None = None) -> dict[str, Any]:
        words = [*argv, "--json", "--home", str(home)]
        with monkeypatch.context() as patch:
            patch.setattr(runner, "_leads_terminal", lambda: True)
            patch.setattr(sys, "argv", ["vth", *words])
            result = CliRunner().invoke(app, words, input=input)
        envelope: dict[str, Any] = json.loads(result.stdout)
        envelope["exit"] = result.exit_code
        return envelope

    return run


def ok(envelope: dict[str, Any]) -> dict[str, Any]:
    assert envelope["ok"] is True and envelope["exit"] == 0, envelope
    data: dict[str, Any] = envelope["data"]
    return data


def code(envelope: dict[str, Any]) -> str:
    assert envelope["ok"] is False and envelope["exit"] == 1, envelope
    return str(envelope["error"]["code"])


def register(vth: Vth, home: Path) -> None:
    script = str(home / "hello.py")
    argv = ["bots", "commands", "add", "ops", "hello", "--program", sys.executable]
    ok(vth(*argv, f"--arg={script}", "--file", script))


def with_a_run(vth: Vth, home: Path) -> str:
    """Bot ``ops`` with a registered command, a schedule and one finished run; its run id."""
    ok(vth("bots", "create", "ops"))
    register(vth, home)
    ok(vth("bots", "schedules", "add", "ops", "hello5", "--command", "hello", "--every", "5m"))
    run = ok(vth("bots", "schedules", "run", "ops", "hello5"))
    assert run["status"] == "ok", run
    return str(run["run_id"])


def log_of(vth: Vth, run_id: str) -> dict[str, Any]:
    return vth("bots", "schedules", "log", "ops", run_id)


def commands_of(vth: Vth) -> list[str]:
    return [item["name"] for item in ok(vth("bots", "commands", "list", "ops"))["items"]]


# -- delete, create, restore, purge ----------------------------------------------------------------


def test_a_new_bot_with_the_id_of_a_deleted_one_starts_empty(home: Path, vth: Vth) -> None:
    run_id = with_a_run(vth, home)
    assert "hello from the old bot" in json.dumps(ok(log_of(vth, run_id)))
    ok(vth("bots", "delete", "ops"))
    assert not commands_file(bots_root(home), "ops").exists()
    assert not logs_dir(bots_root(home), "ops").exists()

    ok(vth("bots", "create", "ops"))
    assert commands_of(vth) == []
    assert ok(vth("bots", "schedules", "runs", "ops"))["items"] == []
    assert log_of(vth, run_id)["ok"] is False
    assert not logs_dir(bots_root(home), "ops").exists()


def test_a_delete_and_a_restore_keep_the_commands_and_the_logs(home: Path, vth: Vth) -> None:
    run_id = with_a_run(vth, home)
    trash = home / ok(vth("bots", "delete", "ops"))["trash"]
    assert (trash / ".vt" / "commands.json").is_file()
    assert (trash / ".vt" / "logs" / f"{run_id}.log").is_file()

    BotStore(home, lambda: datetime.now(UTC)).restore("ops")

    assert not trash.exists()
    items = ok(vth("bots", "commands", "list", "ops"))["items"]
    assert [(item["name"], item["state"]) for item in items] == [("hello", "ok")]
    assert "hello from the old bot" in json.dumps(ok(log_of(vth, run_id)))
    kept = home / "bots" / "ops" / ".vt"
    assert not any((kept / name).exists() for name in ("commands.json", "logs", "schedules.json"))
    again = ok(vth("bots", "schedules", "run", "ops", "hello5"))
    assert again["status"] == "ok" and again["run_id"] != run_id


def test_a_purge_removes_the_commands_and_the_logs(home: Path, vth: Vth) -> None:
    with_a_run(vth, home)
    ok(vth("bots", "delete", "ops", "--purge"))
    names = [path.name for path in bots_root(home).rglob("*")]
    assert [name for name in names if "ops" in name or "hello" in name] == []
    with pytest.raises(BotNotFound):
        BotStore(home, lambda: datetime.now(UTC)).restore("ops")


def test_leftovers_of_a_deleted_bot_are_not_inherited(home: Path, vth: Vth) -> None:
    """Files an older version left in ``.schedules`` when it deleted the bot."""
    run_id = with_a_run(vth, home)
    root = bots_root(home)
    registry = commands_file(root, "ops").read_bytes()
    log = (logs_dir(root, "ops") / f"{run_id}.log").read_bytes()
    ok(vth("bots", "delete", "ops", "--purge"))
    commands_file(root, "ops").write_bytes(registry)
    logs_dir(root, "ops").mkdir()
    (logs_dir(root, "ops") / f"{run_id}.log").write_bytes(log)

    ok(vth("bots", "create", "ops"))
    assert commands_of(vth) == []
    assert log_of(vth, run_id)["ok"] is False


def test_a_registry_the_bot_wrote_in_its_own_directory_is_not_restored(
    home: Path, vth: Vth, tmp_path: Path
) -> None:
    """A bot may write in its own directory: what it plants there must not come back as a
    command the person registered, and a linked ``.vt`` must not redirect the move."""
    with_a_run(vth, home)
    planted = commands_file(bots_root(home), "ops").read_bytes()
    ok(vth("bots", "schedules", "delete", "ops", "hello5"))
    ok(vth("bots", "commands", "remove", "ops", "hello"))
    commands_file(bots_root(home), "ops").unlink()
    vt = home / "bots" / "ops" / ".vt"
    vt.mkdir(exist_ok=True)
    (vt / "commands.json").write_bytes(planted)
    store = BotStore(home, lambda: datetime.now(UTC))
    store.delete("ops")
    store.restore("ops")
    assert commands_of(vth) == []

    register(vth, home)
    outside = tmp_path / "outside"
    outside.mkdir()
    if vt.exists():
        vt.rename(tmp_path / "old-vt")
    vt.symlink_to(outside)
    store.delete("ops")
    assert list(outside.iterdir()) == []
    store.restore("ops")
    assert commands_of(vth) == ["hello"]


def test_restore_picks_the_newest_and_refuses_a_taken_id(home: Path) -> None:
    moment = datetime(2026, 11, 22, 5, 0, tzinfo=UTC)
    now = [moment]
    store = BotStore(home, lambda: now[0])
    for index in range(3):
        store.create("ops", name=f"Ops {index}")
        store.delete("ops")
        now[0] = moment if index == 0 else moment + timedelta(hours=1)
    names = sorted(path.name for path in (home / "bots" / ".trash").iterdir())
    assert names == ["ops.20261122T050000Z", "ops.20261122T050000Z.2", "ops.20261122T060000Z"]
    assert store.restore("ops")["name"] == "Ops 2"
    with pytest.raises(BotExists):
        store.restore("ops")
    store.delete("ops", purge=True)
    assert store.restore("ops", trash="ops.20261122T050000Z")["name"] == "Ops 0"
    store.delete("ops", purge=True)
    for wrong in ("../ops", "ops", "ops.20261122T050000Z", "other.20261122T050000Z"):
        with pytest.raises(BotNotFound):
            store.restore("ops", trash=wrong)
    os.rename(home / "bots" / ".trash" / names[1], home / "bots" / ".trash" / "qa.20261122T050000Z")
    with pytest.raises(BotInvalid):
        store.restore("qa")


# -- error codes and the nodes reason --------------------------------------------------------------


def test_each_command_and_secret_error_has_its_own_code(home: Path, vth: Vth) -> None:
    with_a_run(vth, home)
    assert code(vth("bots", "commands", "remove", "ops", "ghost")) == "COMMAND_NOT_FOUND"
    assert code(vth("bots", "commands", "remove", "ops", "hello")) == "COMMAND_IN_USE"
    bad = vth("bots", "commands", "add", "ops", "bad", "--program", "no-such-program-xyz")
    assert code(bad) == "COMMAND_INVALID"

    ok(vth("bots", "commands", "add", "ops", "login", "--program", sys.executable,
           "--secret-env", "FAKE_KEY"))  # fmt: skip
    ok(vth("bots", "schedules", "add", "ops", "login5", "--command", "login", "--every", "5m"))
    run = vth("bots", "schedules", "run", "ops", "login5")
    assert run["data"]["error"]["code"] == "SECRET_MISSING", run
    (home / "hello.py").write_text("print('changed')\n", encoding="utf-8")
    run = vth("bots", "schedules", "run", "ops", "hello5")
    assert run["data"]["error"]["code"] == "COMMAND_CHANGED", run


def test_nodes_ready_names_bot_secrets_when_they_are_the_cause(home: Path, vth: Vth) -> None:
    ok(vth("bots", "create", "ops"))
    assert ok(vth("nodes", "ready"))["reasons"] == []
    ok(vth("bots", "secrets", "set", "ops", "FAKE_KEY", input="fake-value-1\n"))
    data = ok(vth("nodes", "ready"))
    assert (data["ready"], data["holds_credentials"]) == (False, True)
    assert data["reasons"] == ["this home holds bot secrets; a worker keeps none"]
    (home / "connectors").mkdir(exist_ok=True)
    (home / "connectors" / "fake.enc").write_bytes(b"fake")
    assert ok(vth("nodes", "ready"))["reasons"] == [
        "this home holds venue credentials; a worker keeps none",
        "this home holds bot secrets; a worker keeps none",
    ]
