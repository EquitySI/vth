"""A model or reasoning value never reaches a harness as one of its own flags (#459).

The value of ``--model`` and ``--reasoning`` becomes a word of the harness's command line, so a
value starting with ``-`` would be read by the harness as a flag. Every caller is refused before
anything is stored or run; a stored value that starts with ``-`` is refused before the send.
"""

from __future__ import annotations

import json
import stat
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from tests.cli.conftest import Out
from tests.python.fake_harness_plugin import made_harnesses

__all__ = ["made_harnesses"]

pytestmark = [
    pytest.mark.skipif(sys.platform == "win32", reason="the fake harness is a sh script"),
    pytest.mark.usefixtures("made_harnesses"),
]

_REPLY = '{"type":"result","result":"hello","session_id":"c-1","usage":{"total_tokens":1}}'


def _fake_agy(home: Path) -> Path:
    """A harness that records every command line it gets, then answers one reply."""
    path = home / "fake_agy.sh"
    log = home / "argv.log"
    path.write_text(
        "#!/bin/sh\n"
        f'printf "%s\\n" "$*" >> "{log}"\n'
        'if [ "$1" = "--version" ]; then echo 1.2.3; exit 0; fi\n'
        'if [ "$1" = "models" ]; then exit 1; fi\n'
        f"echo '{_REPLY}'\n",
        encoding="utf-8",
    )
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


def _sends(home: Path) -> list[str]:
    log = home / "argv.log"
    if not log.exists():
        return []
    # ``models`` is the harness listing its models, not a turn.
    return [
        line
        for line in log.read_text().splitlines()
        if not line.startswith(("--version", "models"))
    ]


def _sessions(home: Path) -> list[str]:
    from vector_trading.services.chat import ChatStore, get_db_path

    return [s.id for s in ChatStore(get_db_path(home)).list_sessions()]


@pytest.fixture
def agy(home: Path) -> Path:
    """The fake harness as agy's path, set the way a person's own terminal sets it."""
    from vector_trading.services.chat import get_config_path, update_harness_config

    fake = _fake_agy(home)
    update_harness_config(get_config_path(home), "agy", path=str(fake))
    return fake


def _refused(out: Out, label: str) -> None:
    assert out.code != 0, out.stdout
    error = json.loads(out.stdout)["error"]
    assert error["code"] == "CONFIG_ERROR"
    assert label in error["message"]
    assert "-x" not in error["message"].replace(label, "")


FLAG_WORDS = ["-x", "--dangerously-skip-permissions", "--mcp-config={}", "-"]


@pytest.mark.parametrize("word", FLAG_WORDS)
@pytest.mark.parametrize("option", ["--model", "--reasoning"])
def test_chat_send_refuses_a_flag_like_value_before_it_stores_or_runs(
    pbt: Callable[..., Out], home: Path, agy: Path, option: str, word: str
) -> None:
    out = pbt("chat", "send", "--new", "--harness", "agy", f"{option}={word}", "hi", "--json")
    _refused(out, option)
    assert _sends(home) == []
    assert _sessions(home) == []


@pytest.mark.parametrize("option", ["--model", "--reasoning"])
def test_chat_send_refuses_the_value_as_a_separate_word(
    pbt: Callable[..., Out], home: Path, agy: Path, option: str
) -> None:
    out = pbt("chat", "send", "--new", "--harness", "agy", option, "-x", "hi", "--json")
    assert out.code != 0
    assert _sends(home) == []
    assert _sessions(home) == []


@pytest.mark.parametrize("option", ["--model", "--reasoning"])
def test_chat_send_to_a_session_refuses_a_flag_like_value(
    pbt: Callable[..., Out], home: Path, agy: Path, option: str
) -> None:
    first = pbt("chat", "send", "--new", "--harness", "agy", "hi", "--json")
    assert first.code == 0, first.stdout
    session = first.json()["data"]["session"]
    sent = len(_sends(home))

    out = pbt("chat", "send", session["id"], f"{option}=-x", "again", "--json")

    _refused(out, option)
    assert len(_sends(home)) == sent
    from vector_trading.services.chat import ChatStore, get_db_path

    stored = ChatStore(get_db_path(home)).get_session(session["id"])
    assert stored is not None
    assert (stored.model, stored.reasoning) == (session["model"], session["reasoning"])


@pytest.mark.parametrize("option", ["--model", "--reasoning"])
def test_sessions_new_refuses_a_flag_like_value(
    pbt: Callable[..., Out], home: Path, agy: Path, option: str
) -> None:
    out = pbt("chat", "sessions", "new", "--harness", "agy", f"{option}=-x", "--json")
    _refused(out, option)
    assert _sessions(home) == []


def test_harnesses_set_refuses_a_flag_like_default_model(
    pbt: Callable[..., Out], home: Path, agy: Path
) -> None:
    config = home / "chat" / "harnesses.json"
    before = config.read_text()

    out = pbt("chat", "harnesses", "set", "agy", "--model=-x", "--json")

    _refused(out, "--model")
    assert config.read_text() == before


@pytest.mark.parametrize("field", ["model", "reasoning"])
def test_a_stored_flag_like_value_is_refused_before_the_send(
    pbt: Callable[..., Out], home: Path, agy: Path, field: str
) -> None:
    from vector_trading.services.chat import ChatStore, get_db_path

    values = {"model": "m1", "reasoning": "high", field: "--x"}
    store = ChatStore(get_db_path(home))
    session = store.create_session("agy", values["model"], reasoning=values["reasoning"])

    out = pbt("chat", "send", session.id, "hi", "--json")

    _refused(out, field)
    assert _sends(home) == []


def test_a_stored_flag_like_default_model_is_refused_before_the_send(
    pbt: Callable[..., Out], home: Path, agy: Path
) -> None:
    config = home / "chat" / "harnesses.json"
    data = json.loads(config.read_text())
    data["harnesses"]["agy"]["default_model"] = "--x"
    config.write_text(json.dumps(data))

    out = pbt("chat", "send", "--new", "--harness", "agy", "hi", "--json")

    _refused(out, "model")
    assert _sends(home) == []


def test_a_person_still_chooses_a_model_and_a_reasoning_level(
    pbt: Callable[..., Out], home: Path, agy: Path
) -> None:
    assert pbt("chat", "harnesses", "set", "agy", "--model", "gem-low", "--json").code == 0
    out = pbt(
        "chat", "send", "--new", "--harness", "agy", "--model", "gem-high",
        "--reasoning", "high", "hi", "--json",
    )  # fmt: skip
    assert out.code == 0, out.stdout
    session = out.json()["data"]["session"]
    assert (session["model"], session["reasoning"]) == ("gem-high", "high")
    assert pbt("chat", "send", session["id"], "-", "--json", input="again").code == 0
    assert (
        pbt("chat", "sessions", "new", "--harness", "agy", "--model", "a-b.c", "--json").code == 0
    )
    sends = _sends(home)
    assert len(sends) == 2
    assert all("--model gem-high --effort high" in line for line in sends)
