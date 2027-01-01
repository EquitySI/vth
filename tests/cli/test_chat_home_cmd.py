"""``chat sessions home|renew|harness`` end to end with fake harnesses (Spec 29 sections 5 and 7)."""

from __future__ import annotations

import json
import stat
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from tests.cli.conftest import Out
from tests.cli.test_harness_program_caller import seed_harness, stand_in_harnesses
from tests.python.fake_harness_plugin import made_harnesses
from vector_trading.cli.main import app
from vector_trading.server.app import create_app
from vector_trading.server.remote import RemoteConfig, RemoteState
from vector_trading.services.bots.store import BotStore
from vector_trading.services.settings import load_settings

__all__ = ["made_harnesses"]
pytestmark = pytest.mark.usefixtures("made_harnesses")


@pytest.fixture
def pbt(home: Path) -> Callable[..., Out]:
    runner = CliRunner()

    def run(*args: str, input: str | None = None) -> Out:
        argv = list(args)
        if "--" in argv:
            idx = argv.index("--")
            argv = [*argv[:idx], "--home", str(home), *argv[idx:]]
        else:
            argv = [*argv, "--home", str(home)]
        result = runner.invoke(app, argv, input=input)
        return Out(result.exit_code, result.stdout, result.stderr)

    return run


def _fake_harness(directory: Path, name: str, record_file: Path) -> Path:
    """A harness in the stream-json format that appends every run's argv to ``record_file``."""
    script = directory / f"fake_{name}.py"
    script.write_text(
        f"""#!{sys.executable}
import json
import sys

args = sys.argv[1:]
if "--version" in args:
    print("9.9.9 (fake-{name})")
    raise SystemExit(0)
with open({json.dumps(str(record_file))}, "a", encoding="utf-8") as handle:
    handle.write(json.dumps(args) + "\\n")
prompt = args[args.index("-p") + 1] if "-p" in args else ""
conv = "conv-{name}-1"
print(json.dumps({{"type": "system", "subtype": "init", "session_id": conv}}), flush=True)
print(json.dumps({{"type": "text", "text": "echo " + prompt}}), flush=True)
print(json.dumps({{"type": "result", "subtype": "success", "is_error": False,
    "result": "echo " + prompt, "session_id": conv}}), flush=True)
""",
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script


class Fakes:
    def __init__(self, home: Path) -> None:
        self.claude_log = home / "claude_runs.jsonl"
        self.qwen_log = home / "qwen_runs.jsonl"
        seed_harness(
            home, "claude", _fake_harness(home, "claude", self.claude_log), model="sonnet",
            enabled=True,
        )  # fmt: skip
        seed_harness(
            home, "qwen", _fake_harness(home, "qwen", self.qwen_log), model="coder-model",
            enabled=True,
        )  # fmt: skip

    @staticmethod
    def runs(log: Path) -> list[list[str]]:
        if not log.is_file():
            return []
        return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines() if line]


@pytest.fixture
def fakes(home: Path, monkeypatch: pytest.MonkeyPatch) -> Fakes:
    bots = BotStore(home, lambda: datetime(2026, 11, 22, 5, 0, 0, tzinfo=UTC), departments=None)
    bots.ensure_father()
    fakes = Fakes(home)
    stand_in_harnesses(monkeypatch, claude="9.9.9 (fake)", qwen="9.9.9 (fake)")  # turns are real
    bots.create("ab", name="AB", description="Test bot.", harness="claude", model="sonnet")
    return fakes


def _data(out: Out) -> dict[str, Any]:
    assert out.code == 0, out.stdout + out.stderr
    return dict(out.json()["data"])


def _error(out: Out) -> dict[str, Any]:
    assert out.code == 1, out.stdout + out.stderr
    return dict(out.json()["error"])


def test_home_is_the_same_session_every_time(pbt: Callable[..., Out], fakes: Fakes) -> None:
    first = _data(pbt("chat", "sessions", "home", "--bot", "ab", "--json"))
    second = _data(pbt("chat", "sessions", "home", "--bot", "ab", "--json"))

    assert first["created"] is True
    assert second["created"] is False
    assert second["session"]["id"] == first["session"]["id"]
    sess = first["session"]
    assert (sess["home"], sess["home_until"], sess["title"]) == (True, None, "Home")
    assert (sess["bot_id"], sess["harness"], sess["model"]) == ("ab", "claude", "sonnet")
    listed = _data(pbt("chat", "sessions", "list", "--bot", "ab", "--json"))["items"]
    assert [item["id"] for item in listed] == [sess["id"]]


def test_home_of_an_unknown_bot_is_not_found(pbt: Callable[..., Out], fakes: Fakes) -> None:
    assert _error(pbt("chat", "sessions", "home", "--bot", "nobody", "--json"))["code"] == (
        "BOT_NOT_FOUND"
    )
    assert _error(pbt("chat", "sessions", "renew", "--bot", "nobody", "--json"))["code"] == (
        "BOT_NOT_FOUND"
    )


def test_a_send_in_home_works_and_records_the_harness(
    pbt: Callable[..., Out], fakes: Fakes
) -> None:
    home_id = _data(pbt("chat", "sessions", "home", "--bot", "ab", "--json"))["session"]["id"]

    sent = _data(pbt("chat", "send", "--json", "--", home_id, "hello"))

    assert sent["message"]["content"] == "echo hello"
    assert (sent["message"]["harness"], sent["message"]["model"]) == ("claude", "sonnet")
    assert sent["session"]["home"] is True
    assert sent["session"]["conversation_id"] == "conv-claude-1"
    shown = _data(pbt("chat", "sessions", "show", home_id, "--json"))
    user, answer = shown["messages"]
    assert (user["content"], user["harness"], user["context"]) == ("hello", None, None)
    assert answer["harness"] == "claude"


def test_renew_returns_a_new_home_and_keeps_the_old_session(
    pbt: Callable[..., Out], fakes: Fakes
) -> None:
    old_id = _data(pbt("chat", "sessions", "home", "--bot", "ab", "--json"))["session"]["id"]
    _data(pbt("chat", "send", "--json", "--", old_id, "hello"))

    renewed = _data(pbt("chat", "sessions", "renew", "--bot", "ab", "--if-home", old_id, "--json"))

    new_id = renewed["home"]["id"]
    assert new_id != old_id
    assert renewed["home"]["home"] is True
    assert renewed["home"]["conversation_id"] is None
    assert renewed["previous"]["id"] == old_id
    assert renewed["previous"]["home"] is False
    items = {
        item["id"]: item
        for item in _data(pbt("chat", "sessions", "list", "--bot", "ab", "--json"))["items"]
    }
    assert items[old_id]["home"] is False
    assert items[old_id]["home_until"] is not None
    assert items[old_id]["title"].startswith("Home until ")
    assert items[old_id]["message_count"] == 2
    assert [i["id"] for i in items.values() if i["home"]] == [new_id]
    assert (
        _data(pbt("chat", "sessions", "home", "--bot", "ab", "--json"))["session"]["id"] == new_id
    )


def test_a_stale_if_home_exits_1_with_bot_conflict(pbt: Callable[..., Out], fakes: Fakes) -> None:
    old_id = _data(pbt("chat", "sessions", "home", "--bot", "ab", "--json"))["session"]["id"]
    new_id = _data(pbt("chat", "sessions", "renew", "--bot", "ab", "--json"))["home"]["id"]

    error = _error(pbt("chat", "sessions", "renew", "--bot", "ab", "--if-home", old_id, "--json"))

    assert error["code"] == "BOT_CONFLICT"
    assert (
        _data(pbt("chat", "sessions", "home", "--bot", "ab", "--json"))["session"]["id"] == new_id
    )


def test_deleting_the_home_is_forbidden_and_the_old_one_can_be_deleted(
    pbt: Callable[..., Out], fakes: Fakes
) -> None:
    old_id = _data(pbt("chat", "sessions", "home", "--bot", "ab", "--json"))["session"]["id"]
    new_id = _data(pbt("chat", "sessions", "renew", "--bot", "ab", "--json"))["home"]["id"]

    error = _error(pbt("chat", "sessions", "delete", new_id, "--json"))

    assert error["code"] == "BOT_FORBIDDEN"
    assert error["details"]["reason"] == "home"
    assert "vth chat sessions renew --bot ab" in error["message"]
    gone = _data(pbt("chat", "sessions", "delete", old_id, "--json"))
    assert gone["deleted"] is True
    ids = [
        i["id"] for i in _data(pbt("chat", "sessions", "list", "--bot", "ab", "--json"))["items"]
    ]
    assert ids == [new_id]


def test_a_harness_change_gives_the_new_harness_no_earlier_conversation_id(
    pbt: Callable[..., Out], fakes: Fakes
) -> None:
    sid = _data(pbt("chat", "sessions", "home", "--bot", "ab", "--json"))["session"]["id"]
    _data(pbt("chat", "send", "--json", "--", sid, "first"))
    assert _data(pbt("chat", "sessions", "show", sid, "--json"))["session"]["conversation_id"] == (
        "conv-claude-1"
    )
    # The same harness again resumes its conversation.
    _data(pbt("chat", "send", "--json", "--", sid, "second"))
    assert "--resume" in fakes.runs(fakes.claude_log)[-1]

    switched = _data(pbt("chat", "sessions", "harness", sid, "--harness", "qwen", "--json"))

    assert switched["conversation_reset"] is True
    assert switched["session"]["harness"] == "qwen"
    assert switched["session"]["model"] == "coder-model"
    assert switched["session"]["conversation_id"] is None
    sent = _data(pbt("chat", "send", "--json", "--", sid, "third"))
    (qwen_run,) = fakes.runs(fakes.qwen_log)
    assert "--resume" not in qwen_run
    assert "conv-claude-1" not in qwen_run
    assert sent["message"]["harness"] == "qwen"
    assert sent["session"]["conversation_id"] == "conv-qwen-1"
    assert len(fakes.runs(fakes.claude_log)) == 2

    # Choosing the harness on the send itself stores it too, and drops the qwen conversation id.
    back = _data(pbt("chat", "send", "--json", "--harness", "claude", "--", sid, "fourth"))
    assert back["session"]["harness"] == "claude"
    assert back["message"]["harness"] == "claude"
    assert "--resume" not in fakes.runs(fakes.claude_log)[-1]
    assert len(fakes.runs(fakes.qwen_log)) == 1
    shown = _data(pbt("chat", "sessions", "show", sid, "--json"))["session"]
    assert (shown["harness"], shown["conversation_id"]) == ("claude", "conv-claude-1")


def test_changing_only_the_model_keeps_the_conversation(
    pbt: Callable[..., Out], fakes: Fakes
) -> None:
    sid = _data(pbt("chat", "sessions", "home", "--bot", "ab", "--json"))["session"]["id"]
    _data(pbt("chat", "send", "--json", "--", sid, "first"))

    out = _data(
        pbt("chat", "sessions", "harness", sid, "--harness", "claude", "--model", "opus", "--json")
    )

    assert out["conversation_reset"] is False
    assert out["session"]["model"] == "opus"
    assert out["session"]["conversation_id"] == "conv-claude-1"


def test_harness_change_errors(pbt: Callable[..., Out], fakes: Fakes) -> None:
    sid = _data(pbt("chat", "sessions", "home", "--bot", "ab", "--json"))["session"]["id"]

    assert (
        _error(pbt("chat", "sessions", "harness", sid, "--harness", "nope", "--json"))["code"]
        == "CONFIG_ERROR"
    )
    assert (
        _error(pbt("chat", "sessions", "harness", "s_missing", "--harness", "qwen", "--json"))[
            "code"
        ]
        == "CONFIG_ERROR"
    )
    assert _error(pbt("chat", "sessions", "harness", sid, "--json"))["code"] == "CONFIG_ERROR"
    assert (
        _error(
            pbt(
                "chat",
                "sessions",
                "harness",
                sid,
                "--harness",
                "qwen",
                "--model",
                "--bad",
                "--json",
            )
        )["code"]
        == "CONFIG_ERROR"
    )
    unchanged = _data(pbt("chat", "sessions", "show", sid, "--json"))["session"]
    assert unchanged["harness"] == "claude"


def test_a_phone_token_reads_and_renews_the_home_and_is_refused_the_harness(
    pbt: Callable[..., Out], home: Path, fakes: Fakes
) -> None:
    sid = _data(pbt("chat", "sessions", "home", "--bot", "ab", "--json"))["session"]["id"]
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    remote_app = create_app(settings, remote=RemoteConfig(name="pc", host="127.0.0.1", port=8765))
    with TestClient(remote_app) as client:
        state: RemoteState = remote_app.state.remote
        code = state.store.create_code(ttl_seconds=300)
        paired = client.post(
            "/api/v1/remote/pair",
            json={"code": code.code, "device_name": "Phone", "platform": "ios"},
        )
        assert paired.status_code == 200
        headers = {"Authorization": f"Bearer {paired.json()['token']}"}

        argv = ["chat", "sessions", "home", "--bot", "ab"]
        read = client.post("/api/v1/cli", headers=headers, json={"argv": argv})
        assert read.json()["data"]["session"]["id"] == sid

        argv = ["chat", "sessions", "harness", sid, "--harness", "qwen"]
        res = client.post("/api/v1/cli", headers=headers, json={"argv": argv})
        assert res.status_code == 403
        error = res.json()["error"]
        assert error["kind"] == "FORBIDDEN_COMMAND"
        assert error["details"] == {"command": "chat sessions harness", "reason": "command"}

        gone = client.post(
            "/api/v1/cli", headers=headers, json={"argv": ["chat", "sessions", "delete", sid]}
        )
        assert gone.json()["ok"] is False
        assert gone.json()["error"]["code"] == "BOT_FORBIDDEN"
        assert gone.json()["error"]["details"]["reason"] == "home"
        assert (
            _data(pbt("chat", "sessions", "home", "--bot", "ab", "--json"))["session"]["id"] == sid
        )

        argv = ["chat", "sessions", "renew", "--bot", "ab", "--if-home", sid]
        renewed = client.post("/api/v1/cli", headers=headers, json={"argv": argv}).json()["data"]
        assert renewed["home"]["id"] != sid
        assert renewed["previous"]["id"] == sid
