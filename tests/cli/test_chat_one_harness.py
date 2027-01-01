"""``vth chat`` with one harness, through ``pbt`` and a made-up program: its row, its models, a turn,
the turn after it, a bot's turn and a turn without a sign-in (Spec 29).

The program records how it was started. No test runs a real one, signs it in or reads its settings.
Token-shaped values are made-up strings.
"""

from __future__ import annotations

import json
import stat
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from tests.cli.conftest import Out
from tests.cli.test_harness_program_caller import seed_harness
from tests.python.fake_harness_plugin import made_harnesses
from vector_trading.services.bots.store import BotStore

__all__ = ["made_harnesses"]

pytestmark = [
    pytest.mark.skipif(sys.platform == "win32", reason="the program is a script"),
    pytest.mark.usefixtures("made_harnesses"),
]

FAKE_JWT = "eyJhbGciOiJGQUtFIn0.eyJmYWtlIjoidGVzdCJ9.ZmFrZXNpZ25hdHVyZQ"
FAKE_REFRESH = "rt_FAKEFAKEFAKEFAKEFAKEFAKEFAKEFAKEFAKEFAKEFAKEFAKE0000"
TOKEN_FRAGMENTS = [FAKE_JWT, FAKE_REFRESH, "FAKEFAKE", "eyJhbGci", "rt_FAKE", "ZmFrZXNp"]
SIGNED_OUT = "Devin is not logged in. Run 'devin auth login' to authenticate."

_FAKE = """#!{python}
import json
import os
import sys
from pathlib import Path

here = Path(__file__).resolve().parent
mode = (here / "mode").read_text(encoding="utf-8").strip()
argv = sys.argv[1:]
with (here / "runs.jsonl").open("a", encoding="utf-8") as log:
    log.write(json.dumps({{
        "argv": argv,
        "cwd": os.getcwd(),
        "bot_id": os.environ.get("VT_BOT_ID"),
        "bot_dir": os.environ.get("VT_BOT_DIR"),
    }}) + "\\n")


def out(**event):
    print(json.dumps(event), flush=True)


if argv == ["--version"]:
    print("1.8.0")
    sys.exit(0)
if argv == ["models"]:
    print("own/sol Sol\\nown/luna Luna")
    sys.exit(0)

prompt = argv[argv.index("-p") + 1]
out(type="system", session_id=argv[argv.index("--resume") + 1] if "--resume" in argv else "c-1")
if mode == "signed_out":
    out(type="error", sentence={signed_out!r},
        message="access_token={jwt} refresh_token={refresh}")
    sys.exit(0)
if mode == "stderr_token":
    sys.stderr.write("Error: bad call, access_token={refresh} Bearer {jwt}\\n")
    sys.exit(1)
out(type="text", text="it says: " + prompt)
out(type="result", usage={{"input_tokens": 11, "output_tokens": 5}})
"""


def set_mode(script: Path, mode: str) -> None:
    (script.parent / "mode").write_text(mode, encoding="utf-8")


def _turns(script: Path) -> list[dict[str, Any]]:
    log = script.parent / "runs.jsonl"
    rows = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    return [r for r in rows if "-p" in r["argv"]]


@pytest.fixture
def program(home: Path) -> Path:
    """The program of the harness, set the way a person's own terminal sets it."""
    script = home / "bin" / "devin"
    script.parent.mkdir(parents=True)
    script.write_text(
        _FAKE.format(
            python=sys.executable, jwt=FAKE_JWT, refresh=FAKE_REFRESH, signed_out=SIGNED_OUT
        ),
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    set_mode(script, "reply")
    seed_harness(home, "devin", script)
    return script


def _row(pbt: Callable[..., Out], name: str) -> dict[str, Any]:
    res = pbt("chat", "harnesses", "list", "--json")
    assert res.code == 0, res.stdout
    return next(r for r in res.json()["data"]["items"] if r["name"] == name)


def test_harnesses_list_shows_it_ready_with_what_its_class_declares(
    pbt: Callable[..., Out], program: Path
) -> None:
    row = _row(pbt, "devin")

    assert row["display_name"] == "Devin"
    assert row["status"] == "ready"
    assert row["detected"] is True
    assert row["version"] == "1.8.0"
    assert row["path"] == str(program.resolve())
    assert row["login_hint"] == "devin auth login"
    assert row["default_model"] == ""
    assert row["last_turn"] is None


def test_chat_models_lists_what_the_program_lists(pbt: Callable[..., Out], program: Path) -> None:
    res = pbt("chat", "models", "devin", "--json")

    assert res.code == 0, res.stdout
    data = res.json()["data"]
    assert data["source"] == "live"
    assert [(m["id"], m["name"]) for m in data["items"]] == [
        ("own/sol", "Sol"),
        ("own/luna", "Luna"),
    ]
    assert not any(m["is_default"] for m in data["items"])


def test_chat_reasoning_gives_the_levels(pbt: Callable[..., Out], program: Path) -> None:
    res = pbt("chat", "reasoning", "devin", "--model", "own/sol", "--json")

    assert res.code == 0, res.stdout
    data = res.json()["data"]
    assert (data["harness"], data["source"]) == ("devin", "static")
    assert data["items"] == ["low", "medium", "high", "xhigh", "max"]


def test_a_new_chat_stores_the_reply_the_usage_and_the_conversation_id(
    pbt: Callable[..., Out], program: Path
) -> None:
    out = pbt("chat", "send", "--new", "--harness", "devin", "hi", "--json")

    assert out.code == 0, out.stdout + out.stderr
    data = out.json()["data"]
    assert data["message"]["content"] == "it says: hi"
    assert data["conversation_id"] == data["session"]["conversation_id"] == "c-1"
    assert data["session"]["harness"] == "devin"
    assert data["usage"] == {"input_tokens": 11, "output_tokens": 5}
    assert [r["argv"] for r in _turns(program)] == [["-p", "hi"]]
    assert _row(pbt, "devin")["last_turn"]["ok"] is True


def test_a_resumed_chat_passes_the_conversation(pbt: Callable[..., Out], program: Path) -> None:
    first = pbt("chat", "send", "--new", "--harness", "devin", "hi", "--json")
    session = first.json()["data"]["session"]["id"]

    second = pbt("chat", "send", session, "again", "--json")

    assert second.code == 0, second.stdout + second.stderr
    assert second.json()["data"]["message"]["content"] == "it says: again"
    assert _turns(program)[1]["argv"] == ["-p", "again", "--resume", "c-1"]


def test_a_chat_with_a_model_and_a_level(pbt: Callable[..., Out], program: Path) -> None:
    out = pbt(
        "chat", "send", "--new", "--harness", "devin", "--model", "own/sol",
        "--reasoning", "high", "hi", "--json",
    )  # fmt: skip

    assert out.code == 0, out.stdout + out.stderr
    assert _turns(program)[0]["argv"] == ["-p", "hi", "--model", "own/sol", "--effort", "high"]


def test_a_bot_runs_in_its_folder(pbt: Callable[..., Out], home: Path, program: Path) -> None:
    store = BotStore(home, lambda: datetime(2026, 11, 22, 5, 0, 0, tzinfo=UTC), departments=None)
    store.ensure_father()
    store.create("analyst", name="Analyst", harness="devin")
    bot_dir = home / "bots" / "analyst"

    out = pbt("chat", "send", "--new", "--bot", "analyst", "hello", "--json")

    assert out.code == 0, out.stdout + out.stderr
    data = out.json()["data"]
    assert (data["session"]["bot_id"], data["session"]["harness"]) == ("analyst", "devin")
    assert data["message"]["content"] == "it says: hello"
    run = _turns(program)[0]
    assert run["cwd"] == run["bot_dir"] == str(bot_dir.resolve())
    assert run["bot_id"] == "analyst"
    assert (bot_dir / "AGENTS.md").is_file()


def test_a_signed_out_turn_shows_the_sign_in_sentence_and_no_secret(
    pbt: Callable[..., Out], home: Path, program: Path
) -> None:
    set_mode(program, "signed_out")

    out = pbt("chat", "send", "--new", "--harness", "devin", "hi", "--json")

    assert out.code != 0
    assert out.json()["error"]["code"] == "CONFIG_ERROR"
    assert out.json()["error"]["message"].startswith(SIGNED_OUT)
    status = (home / "chat" / "harness_status.json").read_text(encoding="utf-8")
    row = _row(pbt, "devin")
    shown = row["last_turn"]
    assert (shown["ok"], shown["code"], shown["message"]) == (False, "CONFIG_ERROR", SIGNED_OUT)
    assert (row["state"], row["hint"]) == ("needs-login", "Sign in on this PC: devin auth login")
    for fragment in TOKEN_FRAGMENTS:
        assert fragment not in out.stdout
        assert fragment not in out.stderr
        assert fragment not in status


def test_a_secret_on_stderr_never_reaches_the_output_or_the_status_file(
    pbt: Callable[..., Out], home: Path, program: Path
) -> None:
    set_mode(program, "stderr_token")

    out = pbt("chat", "send", "--new", "--harness", "devin", "hi", "--json")

    assert out.code != 0
    assert "Harness 'devin' exited with code 1: Error: bad call, " in out.json()["error"]["message"]
    status = (home / "chat" / "harness_status.json").read_text(encoding="utf-8")
    assert _row(pbt, "devin")["last_turn"]["message"] == "Harness 'devin' exited with code 1"
    for fragment in TOKEN_FRAGMENTS:
        assert fragment not in out.stdout
        assert fragment not in out.stderr
        assert fragment not in status
