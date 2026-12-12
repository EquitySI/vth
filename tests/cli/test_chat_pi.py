"""``vth chat`` with the pi harness, through ``pbt`` and a fake ``pi`` (Spec 29, DRV-03a).

The fake replays the streams pi 1.8.0 documents and records how it was started. No test runs the
real program, signs it in or reads its settings. Token-shaped values are made-up strings.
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
from vector_trading.services.bots.store import BotStore

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake pi is a script")

FAKE_JWT = "eyJhbGciOiJGQUtFIn0.eyJmYWtlIjoidGVzdCJ9.ZmFrZXNpZ25hdHVyZQ"
FAKE_REFRESH = "rt_FAKEFAKEFAKEFAKEFAKEFAKEFAKEFAKEFAKEFAKEFAKEFAKE0000"
TOKEN_FRAGMENTS = [FAKE_JWT, FAKE_REFRESH, "FAKEFAKE", "eyJhbGci", "rt_FAKE", "ZmFrZXNp"]
SIGNED_OUT = (
    "Harness 'pi' error: OAuth refresh failed for openai-codex (invalid_refresh_token). "
    "Sign pi in on this PC: pi auth login openai-codex"
)

_TABLE = """provider      model         context  max-out  thinking  images
openai-codex  gpt-6-sol     400K     128K     yes       yes
openai-codex  gpt-6-luna    272K     64K      yes       no
local         tiny          8K       2K       no        no
"""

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


def out(event):
    sys.stdout.write(json.dumps(event, ensure_ascii=False) + "\\n")
    sys.stdout.flush()


def usage(i, o):
    cost = {{"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0, "total": 0.002}}
    return {{"input": i, "output": o, "cacheRead": 0, "cacheWrite": 0,
             "totalTokens": i + o, "cost": cost}}


if argv == ["--version"]:
    print("1.8.0")
    sys.exit(0)
if "--list-models" in argv:
    sys.stdout.write({table!r})
    sys.exit(0)

prompt = argv[argv.index("--") + 1]
session = argv[argv.index("--session") + 1] if "--session" in argv else "pi-session-1"
out({{"type": "session", "version": 3, "id": session, "cwd": os.getcwd()}})
out({{"type": "agent_start"}})
user = {{"role": "user", "content": prompt}}
out({{"type": "message_end", "message": user}})
if mode == "signed_out":
    cause = (
        "OAuth refresh failed for openai-codex: 401 "
        + json.dumps({{"error": "invalid_refresh_token", "access_token": "{jwt}",
                      "refresh_token": "{refresh}"}})
    )
    out({{"type": "message_end", "message": {{
        "role": "assistant", "content": [], "stopReason": "error", "errorMessage": cause}}}})
    sys.exit(0)
if mode == "stderr_token":
    sys.stderr.write("Error: bad call, access_token={refresh} Bearer {jwt}\\n")
    sys.exit(1)
text = "pi says: " + prompt
out({{"type": "message_update", "usage": usage(0, 0), "assistantMessageEvent": {{
    "type": "text_delta", "contentIndex": 0, "delta": text}}}})
out({{"type": "message_end", "message": {{
    "role": "assistant", "content": [{{"type": "text", "text": text}}], "stopReason": "stop",
    "usage": usage(11, 5)}}}})
out({{"type": "agent_settled", "aborted": False}})
"""


def _fake_pi(home: Path, mode: str = "reply") -> Path:
    """A fake ``pi`` that records every start in ``runs.jsonl`` next to it."""
    folder = home / "pi-bin"
    folder.mkdir(parents=True, exist_ok=True)
    script = folder / "pi"
    script.write_text(
        _FAKE.format(python=sys.executable, table=_TABLE, jwt=FAKE_JWT, refresh=FAKE_REFRESH),
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    set_mode(script, mode)
    return script


def set_mode(script: Path, mode: str) -> None:
    (script.parent / "mode").write_text(mode, encoding="utf-8")


def _turns(script: Path) -> list[dict[str, Any]]:
    log = script.parent / "runs.jsonl"
    rows = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    return [r for r in rows if "--mode" in r["argv"]]


@pytest.fixture
def pi(home: Path) -> Path:
    """The fake pi as pi's path, set the way a person's own terminal sets it."""
    fake = _fake_pi(home)
    seed_harness(home, "pi", fake)
    return fake


def _row(pbt: Callable[..., Out], name: str) -> dict[str, Any]:
    res = pbt("chat", "harnesses", "list", "--json")
    assert res.code == 0, res.stdout
    return next(r for r in res.json()["data"]["items"] if r["name"] == name)


def test_harnesses_list_shows_pi_ready_with_no_login_hint(
    pbt: Callable[..., Out], pi: Path
) -> None:
    row = _row(pbt, "pi")

    assert row["display_name"] == "pi"
    assert row["status"] == "ready"
    assert row["detected"] is True
    assert row["version"] == "1.8.0"
    assert row["path"] == str(pi.resolve())
    assert row["login_hint"] is None
    assert row["default_model"] == ""
    assert row["last_turn"] is None


def test_chat_models_pi_lists_the_models_pi_lists(pbt: Callable[..., Out], pi: Path) -> None:
    res = pbt("chat", "models", "pi", "--json")

    assert res.code == 0, res.stdout
    data = res.json()["data"]
    assert data["source"] == "live"
    assert [m["id"] for m in data["items"]] == [
        "openai-codex/gpt-6-sol",
        "openai-codex/gpt-6-luna",
        "local/tiny",
    ]
    assert not any(m["is_default"] for m in data["items"])
    sol = next(m for m in data["items"] if m["id"] == "openai-codex/gpt-6-sol")
    assert sol["name"] == "gpt-6-sol"
    assert sol["description"] == "openai-codex, context 400K, max output 128K"
    assert sol["reasoning_levels"] == ["off", "minimal", "low", "medium", "high", "xhigh", "max"]
    tiny = next(m for m in data["items"] if m["id"] == "local/tiny")
    assert tiny["reasoning_levels"] == []
    listed = [
        r["argv"] for r in map(json.loads, (pi.parent / "runs.jsonl").read_text().splitlines())
    ]
    assert ["--offline", "--list-models"] in listed


def test_chat_reasoning_pi_gives_the_levels_of_a_model(pbt: Callable[..., Out], pi: Path) -> None:
    res = pbt("chat", "reasoning", "pi", "--model", "openai-codex/gpt-6-sol", "--json")

    assert res.code == 0, res.stdout
    data = res.json()["data"]
    assert data["harness"] == "pi"
    assert data["source"] == "static"
    assert data["items"] == ["off", "minimal", "low", "medium", "high", "xhigh", "max"]

    none = pbt("chat", "reasoning", "pi", "--model", "local/tiny", "--json")
    assert none.json()["data"]["items"] == []


def test_a_new_chat_stores_the_reply_the_usage_and_the_conversation_id(
    pbt: Callable[..., Out], home: Path, pi: Path
) -> None:
    out = pbt("chat", "send", "--new", "--harness", "pi", "hi", "--json")

    assert out.code == 0, out.stdout + out.stderr
    data = out.json()["data"]
    assert data["message"]["content"] == "pi says: hi"
    assert data["conversation_id"] == "pi-session-1"
    assert data["session"]["conversation_id"] == "pi-session-1"
    assert data["session"]["harness"] == "pi"
    assert data["usage"] == {
        "input_tokens": 11,
        "output_tokens": 5,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
        "total_tokens": 16,
        "total_cost_usd": 0.002,
    }
    assert [r["argv"] for r in _turns(pi)] == [["--mode", "json", "--", "hi"]]
    assert _row(pbt, "pi")["last_turn"]["ok"] is True


def test_a_resumed_chat_passes_the_session_id(pbt: Callable[..., Out], pi: Path) -> None:
    first = pbt("chat", "send", "--new", "--harness", "pi", "hi", "--json")
    session = first.json()["data"]["session"]["id"]

    second = pbt("chat", "send", session, "again", "--json")

    assert second.code == 0, second.stdout + second.stderr
    assert second.json()["data"]["message"]["content"] == "pi says: again"
    argv = _turns(pi)[1]["argv"]
    assert argv == ["--mode", "json", "--session", "pi-session-1", "--", "again"]


def test_a_chat_with_a_model_and_a_level(pbt: Callable[..., Out], pi: Path) -> None:
    out = pbt(
        "chat", "send", "--new", "--harness", "pi", "--model", "openai-codex/gpt-6-sol",
        "--reasoning", "high", "hi", "--json",
    )  # fmt: skip

    assert out.code == 0, out.stdout + out.stderr
    assert _turns(pi)[0]["argv"] == [
        "--mode", "json", "--model", "openai-codex/gpt-6-sol", "--thinking", "high", "--", "hi",
    ]  # fmt: skip


def test_an_unknown_level_fails_before_pi_runs(
    pbt: Callable[..., Out], home: Path, pi: Path
) -> None:
    out = pbt("chat", "send", "--new", "--harness", "pi", "--reasoning", "turbo", "hi", "--json")

    assert out.code != 0
    assert "reasoning level 'turbo' is not one of" in out.json()["error"]["message"]
    assert not (pi.parent / "runs.jsonl").exists() or _turns(pi) == []


def test_a_bot_whose_harness_is_pi_runs_in_its_folder(
    pbt: Callable[..., Out], home: Path, pi: Path
) -> None:
    store = BotStore(home, lambda: datetime(2026, 11, 22, 5, 0, 0, tzinfo=UTC), departments=None)
    store.ensure_father()
    store.create("analyst", name="Analyst", harness="pi")
    bot_dir = home / "bots" / "analyst"

    out = pbt("chat", "send", "--json", "--new", "--bot", "analyst", "--", "new", "hello")

    assert out.code == 0, out.stdout + out.stderr
    data = out.json()["data"]
    assert data["session"]["bot_id"] == "analyst"
    assert data["session"]["harness"] == "pi"
    assert data["message"]["content"] == "pi says: hello"
    run = _turns(pi)[0]
    assert run["cwd"] == str(bot_dir.resolve())
    assert run["bot_id"] == "analyst"
    assert run["bot_dir"] == str(bot_dir.resolve())
    assert (bot_dir / "AGENTS.md").is_file()


def test_a_signed_out_turn_shows_the_sign_in_sentence_and_no_secret(
    pbt: Callable[..., Out], home: Path, pi: Path
) -> None:
    set_mode(pi, "signed_out")

    out = pbt("chat", "send", "--new", "--harness", "pi", "hi", "--json")

    assert out.code != 0
    assert out.json()["error"]["code"] == "CONFIG_ERROR"
    assert SIGNED_OUT in out.json()["error"]["message"]
    status = (home / "chat" / "harness_status.json").read_text(encoding="utf-8")
    shown = _row(pbt, "pi")["last_turn"]
    assert (shown["ok"], shown["code"], shown["message"]) == (
        False,
        "CONFIG_ERROR",
        "Harness 'pi' error",
    )
    for fragment in TOKEN_FRAGMENTS:
        assert fragment not in out.stdout
        assert fragment not in out.stderr
        assert fragment not in status
    assert SIGNED_OUT not in status


def test_a_secret_on_stderr_never_reaches_the_output_or_the_status_file(
    pbt: Callable[..., Out], home: Path, pi: Path
) -> None:
    set_mode(pi, "stderr_token")

    out = pbt("chat", "send", "--new", "--harness", "pi", "hi", "--json")

    assert out.code != 0
    assert "Harness 'pi' exited with code 1: Error: bad call, " in out.json()["error"]["message"]
    status = (home / "chat" / "harness_status.json").read_text(encoding="utf-8")
    shown = _row(pbt, "pi")["last_turn"]
    assert shown["message"] == "Harness 'pi' exited with code 1"
    for fragment in TOKEN_FRAGMENTS:
        assert fragment not in out.stdout
        assert fragment not in out.stderr
        assert fragment not in status
