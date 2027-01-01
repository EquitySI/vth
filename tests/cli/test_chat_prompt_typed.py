"""A chat message starting with ``-`` is stored and shown as typed, and reaches the harness as text.

Every route (a typed word after ``--``, ``-`` with standard input, the gateway of the web app)
ends in ``chat send``; the driver adds one leading newline only to the harness's argv word (#459).
"""

from __future__ import annotations

import json
import stat
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from tests.cli.conftest import Out
from tests.cli.test_harness_program_caller import stand_in_harnesses
from tests.python.fake_harness_plugin import made_harnesses
from vector_trading.cli.main import app
from vector_trading.server.app import create_app
from vector_trading.services.settings import load_settings

__all__ = ["made_harnesses"]

pytestmark = [
    pytest.mark.skipif(sys.platform == "win32", reason="the fake harness is a script"),
    pytest.mark.usefixtures("made_harnesses"),
]

_REPLY = {"type": "result", "result": "ok", "session_id": "c-1"}


@pytest.fixture
def argv_log(home: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A fake agy set as the harness path; it records each command line it gets."""
    from vector_trading.services.chat import get_config_path, update_harness_config

    log = home / "argv.jsonl"
    script = home / "fake-agy"
    script.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "if sys.argv[1:2] == ['--version']:\n"
        "    print('1.2.3')\n"
        "    sys.exit(0)\n"
        "if sys.argv[1:2] == ['models']:\n"  # the harness listing its models is not a turn
        "    sys.exit(1)\n"
        f"with open({str(log)!r}, 'a', encoding='utf-8') as f:\n"
        "    f.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        f"print({json.dumps(json.dumps(_REPLY))})\n",
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    update_harness_config(get_config_path(home), "agy", path=str(script))
    stand_in_harnesses(monkeypatch, agy="1.2.3")  # the turn itself runs the fake
    return log


def _prompt_words(log: Path) -> list[str]:
    return [json.loads(line)[1] for line in log.read_text(encoding="utf-8").splitlines()]


def _stored(home: Path) -> tuple[list[str], list[str]]:
    from vector_trading.services.chat import ChatStore, get_db_path

    store = ChatStore(get_db_path(home))
    sessions = store.list_sessions()
    titles = [s.title for s in sessions]
    users = [m.content for s in sessions for m in store.get_messages(s.id) if m.role == "user"]
    return titles, users


def _send(home: Path, *words: str, input: str | None = None) -> Out:
    """``vth chat send`` with ``--home`` before the ``--`` that ends the options."""
    cut = words.index("--")
    argv = ["chat", "send", *words[:cut], "--home", str(home), "--json", *words[cut:]]
    result = CliRunner().invoke(app, argv, input=input)
    return Out(result.exit_code, result.stdout, result.stderr)


@pytest.mark.parametrize("text", ["-x", "--help me", "--"])
def test_typed_and_stdin_prompts_are_stored_as_typed(
    pbt: Callable[..., Out], home: Path, argv_log: Path, text: str
) -> None:
    first = _send(home, "--new", "--harness", "agy", "--", "new", text)
    assert first.code == 0, first.stdout
    data = first.json()["data"]
    session = data["session"]["id"]
    assert data["session"]["title"] == " ".join(text.split()[:6])

    again = _send(home, "--", session, "-", input=text)
    assert again.code == 0, again.stdout

    assert _prompt_words(argv_log) == ["\n" + text, "\n" + text]
    titles, users = _stored(home)
    assert titles == [" ".join(text.split()[:6])]
    assert users == [text, text]
    shown = pbt("chat", "sessions", "show", session, "--json").stdout
    assert "\\n" + text not in shown


def test_other_prompts_reach_the_harness_unchanged(home: Path, argv_log: Path) -> None:
    out = _send(home, "--new", "--harness", "agy", "--", "new", "a -b")
    assert out.code == 0, out.stdout
    assert _prompt_words(argv_log) == ["a -b"]


@pytest.fixture
def client(home: Path) -> Iterator[TestClient]:
    settings = load_settings({"VT_HOME": str(home)})
    with TestClient(create_app(settings, web_dist=home / "none")) as c:
        yield c


def test_the_web_gateway_sends_the_same_way(home: Path, argv_log: Path, client: TestClient) -> None:
    argv = ["chat", "send", "--new", "--harness", "agy", "--", "new", "--model=x"]
    stream = client.post("/api/v1/cli/stream", json={"argv": argv})
    last = json.loads(stream.text.strip().splitlines()[-1])
    assert last.get("ok", True) is not False, last
    assert _prompt_words(argv_log) == ["\n--model=x"]
    assert _stored(home)[1] == ["--model=x"]
