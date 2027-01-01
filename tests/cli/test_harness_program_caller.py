"""Only a person at their own terminal chooses the program a harness runs and its arguments (#459).

``chat harnesses set --path/--arg`` and ``bots create/edit --arg`` set a program vth later runs,
or words of its command line. The gateway (the web app), the server, a program that starts vth
(the desktop app), bots and the phone are refused before anything is stored or run. The model,
enable/disable, ``bots edit --clear-args`` and a bot created without ``--arg`` keep working for
every caller. A same-user program with its own pseudo-terminal still passes (Spec 31 section 4.2).
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from tests.python.fake_harness_plugin import made_harnesses
from vector_trading.cli import runner
from vector_trading.cli.main import app
from vector_trading.server.app import create_app
from vector_trading.services.chat import harness_registry
from vector_trading.services.chat.harnesses import get_driver
from vector_trading.services.remote import scopes
from vector_trading.services.settings import load_settings

__all__ = ["made_harnesses"]

pytestmark = [
    pytest.mark.skipif(os.name != "posix", reason="the fake harness and the pty need POSIX"),
    pytest.mark.usefixtures("made_harnesses"),
]

PROGRAM_MESSAGE = "work only on a command a person types on their own terminal"


def seed_harness(
    home: Path, name: str, path: Path | str | None = None, *, extra_args: list[str] | None = None,
    enabled: bool | None = None, model: str | None = None,
) -> None:  # fmt: skip
    """Set a harness's program, arguments, model or state the way a person's terminal sets it.

    Other test files use it for their setup, now that a call without a terminal is refused.
    """
    from vector_trading.services.chat import get_config_path, update_harness_config

    update_harness_config(
        get_config_path(home), name, path=None if path is None else str(path),
        model=model, enabled=enabled, extra_args=extra_args,
    )  # fmt: skip


def stand_in_harnesses(monkeypatch: pytest.MonkeyPatch, **versions: str) -> None:
    """Fix what every installed harness detects, so a test starts no program to ask for a version.

    ``versions`` names the harnesses that are found, with their version; a configured program
    keeps its path. Every other harness is not detected. The real detection gives a program 2 s to
    answer, so on a busy machine it may find one now and miss it a moment later.
    """
    for name in harness_registry.installed_names():

        def detect(
            configured_path: str | None = None, name: str = name
        ) -> tuple[str | None, str | None]:
            if name not in versions:
                return None, None
            return configured_path or f"/stand-in/{name}", versions[name]

        monkeypatch.setattr(get_driver(name), "detect", detect)


def as_person(monkeypatch: pytest.MonkeyPatch, *words: str) -> None:
    """Make the next in-process call a person's: ``words`` on this process's command line, which
    leads its terminal. Other test files use it to call these options as a person does."""
    monkeypatch.setattr(runner, "_leads_terminal", lambda: True)
    monkeypatch.setattr(sys, "argv", ["vth", *words])


def _fake_harness(home: Path) -> Path:
    """A harness that records every run in ``ran.log`` and answers ``--version``."""
    path = home / "bin" / "fake_agy.sh"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{home / "ran.log"}"\necho 1.2.3\n', encoding="utf-8"
    )
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


def _ran(home: Path) -> list[str]:
    log = home / "ran.log"
    return log.read_text().splitlines() if log.exists() else []


def _config(home: Path) -> dict[str, Any]:
    path = home / "chat" / "harnesses.json"
    return json.loads(path.read_text()) if path.exists() else {}


def _bot_args(home: Path, bot_id: str) -> list[str]:
    bot = json.loads((home / "bots" / bot_id / "bot.json").read_text())
    return list(bot["harness"]["extra_args"])


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.delenv("VT_BOT_ID", raising=False)
    (tmp_path / "alphas").mkdir()
    return tmp_path


def _vth(
    home: Path, *argv: str, typed: bool, terminal: bool, monkeypatch: pytest.MonkeyPatch
) -> dict[str, Any]:
    """Run ``vth <argv> --json`` in process: ``typed`` puts it in this process's argv,
    ``terminal`` makes this process lead its terminal."""
    words = [*argv, "--json", "--home", str(home)]
    monkeypatch.setattr(runner, "_leads_terminal", lambda: terminal)
    monkeypatch.setattr(sys, "argv", ["vth", *words] if typed else ["vth"])
    result = CliRunner().invoke(app, words)
    envelope: dict[str, Any] = json.loads(result.stdout)
    return envelope


def _refused(envelope: dict[str, Any], *secrets: str) -> None:
    assert envelope["ok"] is False, envelope
    error = envelope["error"]
    assert error["code"] == "CONFIG_ERROR"
    assert PROGRAM_MESSAGE in error["message"]
    for secret in secrets:
        assert secret not in json.dumps(envelope)


SETTINGS = [
    pytest.param(("chat", "harnesses", "set", "agy", "--path", "{fake}"), id="path"),
    pytest.param(("chat", "harnesses", "set", "agy", "--path={fake}"), id="path-equals"),
    pytest.param(("chat", "harnesses", "set", "agy", "-p", "{fake}"), id="path-short"),
    pytest.param(("chat", "harnesses", "set", "agy", "--path", ""), id="path-empty"),
    pytest.param(("chat", "harnesses", "set", "agy", "--arg=--flag-x"), id="arg"),
    pytest.param(("chat", "harnesses", "set", "agy", "-a", "plain"), id="arg-short"),
    pytest.param(
        ("chat", "harnesses", "set", "agy", "--model", "m", "--arg=--flag-x"), id="arg-with-model"
    ),
]


def _words(template: tuple[str, ...], fake: Path) -> list[str]:
    return [word.replace("{fake}", str(fake)) for word in template]


# ---------------------------------------------------------------------- chat harnesses set


@pytest.mark.parametrize("template", SETTINGS)
@pytest.mark.parametrize(
    ("typed", "terminal"),
    [(False, False), (True, False), (False, True)],
    ids=["program", "typed-no-terminal", "terminal-not-typed"],
)
def test_harness_program_settings_are_refused_off_the_terminal(
    home: Path, monkeypatch: pytest.MonkeyPatch, template: tuple[str, ...], typed: bool,
    terminal: bool,
) -> None:  # fmt: skip
    fake = _fake_harness(home)
    out = _vth(
        home, *_words(template, fake), typed=typed, terminal=terminal, monkeypatch=monkeypatch
    )
    _refused(out, str(fake), "--flag-x")
    assert _config(home) == {}
    assert _ran(home) == []


@pytest.mark.parametrize("template", SETTINGS)
def test_a_person_on_their_terminal_sets_them(
    home: Path, monkeypatch: pytest.MonkeyPatch, template: tuple[str, ...]
) -> None:
    fake = _fake_harness(home)
    out = _vth(home, *_words(template, fake), typed=True, terminal=True, monkeypatch=monkeypatch)
    assert out["ok"] is True, out
    stored = _config(home)["harnesses"]["agy"]
    assert stored["path"] in (str(fake), None)
    assert stored["extra_args"] in ([], ["--flag-x"], ["plain"])


@pytest.fixture
def client(home: Path) -> Iterator[TestClient]:
    settings = load_settings({"VT_HOME": str(home)})
    with TestClient(create_app(settings, web_dist=home / "none")) as c:
        yield c


@pytest.mark.parametrize("template", SETTINGS)
def test_the_gateway_is_refused(
    home: Path, client: TestClient, monkeypatch: pytest.MonkeyPatch, template: tuple[str, ...]
) -> None:
    fake = _fake_harness(home)
    argv = _words(template, fake)
    monkeypatch.setattr(runner, "_leads_terminal", lambda: True)
    monkeypatch.setattr(sys, "argv", ["vth", *argv])
    out = client.post("/api/v1/cli", json={"argv": argv}).json()
    _refused(out, str(fake), "--flag-x")
    stream = client.post("/api/v1/cli/stream", json={"argv": argv})
    last = json.loads(stream.text.strip().splitlines()[-1])
    assert PROGRAM_MESSAGE in json.dumps(last)
    assert _config(home) == {}
    assert _ran(home) == []


def _seed(home: Path, fake: Path) -> None:
    from vector_trading.services.chat import get_config_path, update_harness_config

    update_harness_config(get_config_path(home), "agy", path=str(fake), extra_args=["--keep"])


def test_the_gateway_still_sets_the_model_and_enables_without_losing_path_or_args(
    home: Path, client: TestClient
) -> None:
    fake = _fake_harness(home)
    _seed(home, fake)
    for argv in (
        ["chat", "harnesses", "set", "agy", "--model", "m2"],
        ["chat", "harnesses", "set", "agy", "--disable"],
        ["chat", "harnesses", "set", "agy", "--model", "m3", "--enable"],
    ):
        out = client.post("/api/v1/cli", json={"argv": argv}).json()
        assert out["ok"] is True, out
    stored = _config(home)["harnesses"]["agy"]
    assert stored["path"] == str(fake)
    assert stored["extra_args"] == ["--keep"]
    assert stored["default_model"] == "m3"
    assert stored["enabled"] is True


# ---------------------------------------------------------------------- bots create / edit --arg


def _bot(home: Path) -> None:
    """Bot ``b1`` with the argument ``--keep``, as a person creates it on their terminal."""
    words = ["bots", "create", "b1", "--arg=--keep", "--json", "--home", str(home)]
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(runner, "_leads_terminal", lambda: True)
        patch.setattr(sys, "argv", ["vth", *words])
        result = CliRunner().invoke(app, words)
    assert json.loads(result.stdout)["ok"] is True, result.stdout


BOT_ARGS = [
    pytest.param(("bots", "edit", "b1", "--arg", "--flag-x"), id="edit"),
    pytest.param(("bots", "edit", "b1", "--arg=--flag-x"), id="edit-equals"),
    pytest.param(("bots", "edit", "b1", "--clear-args", "--arg=--flag-x"), id="edit-clear-and-arg"),
    pytest.param(("bots", "create", "b2", "--arg", "--flag-x"), id="create"),
]


@pytest.mark.parametrize("argv", BOT_ARGS)
@pytest.mark.parametrize(
    ("typed", "terminal"), [(False, False), (True, False)], ids=["program", "typed-no-terminal"]
)
def test_bot_arguments_are_refused_off_the_terminal(
    home: Path, monkeypatch: pytest.MonkeyPatch, argv: tuple[str, ...], typed: bool,
    terminal: bool,
) -> None:  # fmt: skip
    _bot(home)
    out = _vth(home, *argv, typed=typed, terminal=terminal, monkeypatch=monkeypatch)
    _refused(out, "--flag-x")
    assert _bot_args(home, "b1") == ["--keep"]
    assert not (home / "bots" / "b2").exists()


@pytest.mark.parametrize("argv", BOT_ARGS)
def test_bot_arguments_through_the_gateway_are_refused(
    home: Path, client: TestClient, argv: tuple[str, ...]
) -> None:
    _bot(home)
    out = client.post("/api/v1/cli", json={"argv": list(argv)}).json()
    _refused(out, "--flag-x")
    assert _bot_args(home, "b1") == ["--keep"]
    assert not (home / "bots" / "b2").exists()


@pytest.mark.parametrize("argv", [p for p in BOT_ARGS if p.id != "edit-clear-and-arg"])
def test_a_person_on_their_terminal_sets_bot_arguments(
    home: Path, monkeypatch: pytest.MonkeyPatch, argv: tuple[str, ...]
) -> None:
    _bot(home)
    out = _vth(home, *argv, typed=True, terminal=True, monkeypatch=monkeypatch)
    assert out["ok"] is True, out
    assert out["data"]["harness"]["extra_args"] == ["--flag-x"]


def test_the_gateway_still_clears_arguments_and_creates_a_bot_without_them(
    home: Path, client: TestClient
) -> None:
    _bot(home)
    out = client.post("/api/v1/cli", json={"argv": ["bots", "edit", "b1", "--clear-args"]}).json()
    assert out["ok"] is True, out
    assert _bot_args(home, "b1") == []
    out = client.post(
        "/api/v1/cli", json={"argv": ["bots", "create", "b3", "--harness", "claude"]}
    ).json()
    assert out["ok"] is True, out
    assert _bot_args(home, "b3") == []
    out = client.post("/api/v1/cli", json={"argv": ["bots", "edit", "b3", "--model", "m"]}).json()
    assert out["ok"] is True, out


# ---------------------------------------------------------------------- real processes


# Runs argv[1:] as the command line of a new terminal (as in tests/cli/test_plugins.py).
TERMINAL = """\
import os, pty, sys
out, err = os.dup(1), os.dup(2)
pid, fd = pty.fork()
if pid == 0:
    os.dup2(out, 1)
    os.dup2(err, 2)
    os.execv(sys.argv[1], sys.argv[1:])
os.close(out)
os.close(err)
while True:
    try:
        if not os.read(fd, 65536):
            break
    except OSError:
        break
sys.exit(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]))
"""

# A program that starts vth as its child, as the desktop app does.
CHILD = "import subprocess, sys; sys.exit(subprocess.run(sys.argv[1:]).returncode)"

VTH = str(Path(sys.executable).parent / "vth")


def _run(home: Path, *argv: str, extra_env: dict[str, str] | None = None) -> dict[str, Any]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("VT_") and k != "HOME"}
    env = {**env, "HOME": str(home), "VT_HOME": str(home), **(extra_env or {})}
    done = subprocess.run(
        list(argv), capture_output=True, text=True, env=env, cwd=home,
        stdin=subprocess.DEVNULL, timeout=300, check=False, start_new_session=True,
    )  # fmt: skip
    lines = [line for line in done.stdout.splitlines() if line.startswith('{"ok"')]
    assert lines, done.stdout + done.stderr
    envelope: dict[str, Any] = json.loads(lines[-1])
    return envelope


def test_real_processes(home: Path) -> None:
    fake = _fake_harness(home)
    words = ["chat", "harnesses", "set", "agy", "--path", str(fake), "--json"]

    program = _run(home, sys.executable, "-c", CHILD, VTH, *words)
    _refused(program, str(fake))
    in_terminal = _run(
        home, sys.executable, "-c", TERMINAL, sys.executable, "-c", CHILD, VTH, *words
    )
    _refused(in_terminal, str(fake))
    for bot in ("father", "b1"):
        guarded = _run(home, VTH, *words, extra_env={"VT_BOT_ID": bot})
        assert guarded["ok"] is False
        assert guarded["error"]["code"] == "BOT_FORBIDDEN"
    assert _config(home) == {}
    assert _ran(home) == []

    person = _run(home, sys.executable, "-c", TERMINAL, VTH, *words)
    assert person["ok"] is True, person
    assert person["data"]["path"] == str(fake)
    assert _ran(home) == ["--version"]


@pytest.mark.parametrize(
    "argv",
    [
        ["chat", "harnesses", "set", "agy", "--path", "/x"],
        ["chat", "harnesses", "set", "agy", "--arg", "--x"],
        ["bots", "edit", "b1", "--arg", "--x"],
        ["bots", "create", "b2", "--arg", "--x"],
    ],
)
def test_the_phone_refuses_them(argv: list[str]) -> None:
    with pytest.raises(scopes.CommandForbidden):
        scopes.check(argv)
