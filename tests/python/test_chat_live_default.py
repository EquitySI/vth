"""The default model of a harness whose program names it (#726): never a name that vth holds.

Such a program rejects a model its own list does not hold, and a new release renames them. Every
test runs a program that lists a fixed set of models and fails any other one, so a chat on a name
vth invented fails exactly as a real one would. The driver takes its default from that list at run
time, asks once per process, and says so when a saved model is no longer listed.
"""

from __future__ import annotations

import json
import os
import stat
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from tests.python.fake_harness_plugin import made_harnesses
from vector_trading.cli.main import app
from vector_trading.errors import CancelledError
from vector_trading.server.app import create_app
from vector_trading.services.chat import (
    ChatStore,
    get_config_path,
    get_db_path,
    update_harness_config,
)
from vector_trading.services.chat.drivers import SendRequest
from vector_trading.services.chat.drivers.base import Driver, ModelNotOffered
from vector_trading.services.chat.harnesses import get_driver
from vector_trading.services.settings import load_settings

__all__ = ["made_harnesses"]

pytestmark = [
    pytest.mark.skipif(sys.platform == "win32", reason="the program is a script"),
    pytest.mark.usefixtures("made_harnesses"),
]

LISTED = "gemini-4-hydrogen-low"
REPLY = "OK agy"


def fake_agy(
    directory: Path, listed: list[str], *, models_fail: bool = False, name: str = "agy"
) -> tuple[Path, Path]:
    """A program and its call log; it answers only a model it lists."""
    log = directory / f"{name}.calls.jsonl"
    script = directory / name
    listing = "".join(f"{model}\t{model.title()}\n" for model in listed)
    result = {"type": "result", "session_id": "c-1", "result": REPLY}
    script.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        f"LISTED = {listed!r}\n"
        f"with open({str(log)!r}, 'a', encoding='utf-8') as f:\n"
        "    f.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "if sys.argv[1:2] == ['--version']:\n"
        "    print('1.5.29')\n"
        "    sys.exit(0)\n"
        "if sys.argv[1:2] == ['models']:\n"
        f"    if {models_fail!r}:\n"
        "        sys.stderr.write('not signed in\\n')\n"
        "        sys.exit(1)\n"
        f"    sys.stdout.write({listing!r})\n"
        "    sys.exit(0)\n"
        "model = sys.argv[sys.argv.index('--model') + 1] if '--model' in sys.argv else None\n"
        "if model not in LISTED:\n"
        "    sys.stderr.write(f'model {model} is not recognized\\n')\n"
        "    sys.exit(1)\n"
        f"print({json.dumps(json.dumps(result))})\n",
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script, log


def calls(log: Path) -> list[list[str]]:
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]


def model_flags(log: Path) -> list[str]:
    """The ``--model`` value of each turn the program ran."""
    return [c[c.index("--model") + 1] for c in calls(log) if c[:1] == ["-p"] or "-p" in c[:1]]


def run(driver: Driver, binary: Path, model: str | None) -> list[dict[str, Any]]:
    request = SendRequest(prompt="Reply with exactly: OK agy", session_id="s_1", model=model)
    return list(driver.send(str(binary), request))


@pytest.fixture
def home(tmp_path: Path) -> Path:
    path = tmp_path / "home"
    (path / "alphas").mkdir(parents=True)
    return path


def point_agy_at(home: Path, binary: Path) -> None:
    update_harness_config(get_config_path(home), "agy", path=str(binary))


def gateway_send(home: Path, *argv: str) -> list[dict[str, Any]]:
    """The events the web app gets from ``POST /api/v1/cli/stream`` for one command."""
    settings = load_settings({"VT_HOME": str(home)})
    with TestClient(create_app(settings, web_dist=home / "none")) as client:
        stream = client.post("/api/v1/cli/stream", json={"argv": list(argv)})
    return [json.loads(line) for line in stream.text.splitlines() if line.strip()]


def chat_send(home: Path, *words: str) -> Any:
    argv = ["chat", "send", "--home", str(home), "--json", *words]
    return CliRunner().invoke(app, argv)


def test_a_new_chat_with_no_model_answers(home: Path, tmp_path: Path) -> None:
    binary, log = fake_agy(tmp_path, [LISTED])
    point_agy_at(home, binary)

    out = chat_send(home, "--new", "--harness", "agy", "--", "new", "Reply with exactly: OK agy")

    assert out.exit_code == 0, out.stdout
    data = json.loads(out.stdout)["data"]
    assert data["message"]["content"] == REPLY
    assert data["session"]["model"] == LISTED
    assert model_flags(log) == [LISTED]


def test_a_new_chat_takes_the_default_from_the_list_not_from_vth(
    home: Path, tmp_path: Path
) -> None:
    """The CLI lists only names vth has never seen: the chat still answers, on the first of them."""
    binary, log = fake_agy(tmp_path, ["gemini-9-xenon-low", "gemini-9-xenon-high"])
    point_agy_at(home, binary)

    out = chat_send(home, "--new", "--harness", "agy", "--", "new", "hello")

    assert out.exit_code == 0, out.stdout
    data = json.loads(out.stdout)["data"]
    assert data["message"]["content"] == REPLY
    assert model_flags(log) == ["gemini-9-xenon-low"]
    assert data["session"]["model"] == "gemini-9-xenon-low"


def test_the_web_gateway_answers_a_chat_with_no_model(home: Path, tmp_path: Path) -> None:
    binary, log = fake_agy(tmp_path, [LISTED])
    point_agy_at(home, binary)
    argv = ["chat", "send", "--new", "--harness", "agy", "--", "new", "Reply with exactly: OK agy"]
    events = gateway_send(home, *argv)

    assert events[-1]["event"] == "result", events[-1]
    assert events[-1]["data"]["message"]["content"] == REPLY
    assert model_flags(log) == [LISTED]


def test_a_saved_model_the_list_no_longer_holds_fails_and_keeps_the_session(
    home: Path, tmp_path: Path
) -> None:
    binary, log = fake_agy(tmp_path, [LISTED])
    point_agy_at(home, binary)
    store = ChatStore(get_db_path(home))
    session = store.create_session(harness="agy", model="gemini-3.8-flash-low", title="old")

    events = gateway_send(home, "chat", "send", session.id, "hello again")

    assert events[-1]["event"] == "error", events[-1]
    assert events[-1]["error"]["code"] == "MODEL_NOT_OFFERED"
    assert "'gemini-3.8-flash-low' is not offered by" in events[-1]["error"]["message"]
    assert not [e for e in events if e["event"] in ("notice", "delta")]
    assert model_flags(log) == []
    assert store.get_session(session.id).model == "gemini-3.8-flash-low"  # type: ignore[union-attr]


def test_a_listed_saved_model_is_kept_without_a_notice(tmp_path: Path) -> None:
    binary, log = fake_agy(tmp_path, ["gemini-4-neon-low", LISTED])
    events = run(get_driver("agy"), binary, "gemini-4-neon-low")

    assert model_flags(log) == ["gemini-4-neon-low"]
    assert not [e for e in events if e["event"] == "notice"]
    assert events[-1]["model"] == "gemini-4-neon-low"


def test_a_turn_never_runs_another_model_than_the_named_one(tmp_path: Path) -> None:
    binary, log = fake_agy(tmp_path, [LISTED])

    with pytest.raises(ModelNotOffered, match=r"'gemini-3\.8-flash-low' is not offered by"):
        run(get_driver("agy"), binary, "gemini-3.8-flash-low")
    assert model_flags(log) == []


def test_the_list_is_asked_once_per_process(tmp_path: Path) -> None:
    binary, log = fake_agy(tmp_path, [LISTED])
    driver = get_driver("agy")

    for _ in range(3):
        run(driver, binary, None)

    asked = [c for c in calls(log) if c[:1] == ["models"]]
    assert len(asked) == 1
    assert model_flags(log) == [LISTED] * 3


def test_a_cli_that_cannot_list_models_gets_the_model_as_saved(tmp_path: Path) -> None:
    """With no list there is nothing to check a saved model against: the CLI answers for itself."""
    binary, log = fake_agy(tmp_path, [LISTED], models_fail=True)
    events = run(get_driver("agy"), binary, LISTED)

    assert not [e for e in events if e["event"] == "notice"]
    assert model_flags(log) == [LISTED]

    again, again_log = fake_agy(tmp_path, [LISTED], models_fail=True, name="agy2")
    run(get_driver("agy"), again, None)
    assert model_flags(again_log) == [LISTED]


@pytest.fixture(autouse=True)
def _no_disk_model_cache(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Each test lists the models of its own fake, never a list an earlier test cached."""
    monkeypatch.setenv("VT_HOME", str(tmp_path / "vt-home"))


def test_a_stop_ends_a_hung_model_list_without_leaving_the_program(tmp_path: Path) -> None:
    """``agy models`` hangs: Stop ends the turn at once and no ``agy`` process stays behind."""
    pid_file = tmp_path / "models.pid"
    binary = tmp_path / "agy_hung"
    binary.write_text(f'#!/bin/sh\necho $$ > "{pid_file}"\nexec sleep 60\n', encoding="utf-8")
    binary.chmod(binary.stat().st_mode | stat.S_IEXEC)

    class Token:
        cancelled = False

    token = Token()
    request = SendRequest(prompt="hi", session_id="s_1", cancel_token=token)
    outcome: list[BaseException | None] = []

    def turn() -> None:
        try:
            list(get_driver("agy").send(str(binary), request))
            outcome.append(None)
        except BaseException as exc:
            outcome.append(exc)

    thread = threading.Thread(target=turn, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not (pid_file.exists() and pid_file.read_text().strip()) and time.monotonic() < deadline:
        time.sleep(0.01)
    pid = int(pid_file.read_text())
    token.cancelled = True
    thread.join(5)

    assert not thread.is_alive(), "the turn did not end"
    assert isinstance(outcome[0], CancelledError)
    for _ in range(100):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.05)
    else:
        raise AssertionError("the hung agy models process is still running")
