"""A prompt that starts with ``-`` reaches every harness as text, never as one of its options.

Each driver passes the prompt as a word of the harness's command line. Where that word is a bare
argument, a prompt starting with ``-`` gets one leading newline (#459). Where the driver puts
``--`` before it, the prompt is passed as it is. Every other prompt is passed byte for byte. A fake
harness per driver records the argv it gets.
"""

from __future__ import annotations

import json
import stat
import sys
from pathlib import Path

import pytest

from vector_trading.services.chat.drivers.base import SendRequest, prompt_word
from vector_trading.services.chat.harnesses import KNOWN_DRIVERS

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake harness is a script")

# One reply per driver in its harness's own protocol. A driver missing here fails the table.
REPLIES: dict[str, dict[str, object]] = {
    "agy": {"event": "result", "result": {"conversation_id": "c-1", "response": "ok"}},
    "claude": {"type": "result", "subtype": "success", "result": "ok", "session_id": "c-1"},
    "codex": {"type": "result", "result": {"conversation_id": "c-1", "response": "ok"}},
    "devin": {"session_id": "c-1", "text": "ok"},
    "grok": {"type": "end", "sessionId": "c-1"},
    "omp": {"type": "result", "result": {"conversation_id": "c-1", "response": "ok"}},
    "opencode": {"type": "text", "sessionID": "c-1", "part": {"id": "p-1", "text": "ok"}},
    "pi": {
        "type": "message_end",
        "message": {
            "role": "assistant",
            "content": [{"type": "text", "text": "ok"}],
            "stopReason": "stop",
        },
    },
    "qwen": {"type": "result", "session_id": "c-1", "result": "ok"},
}

# How the driver keeps a prompt from reading as an option. A driver missing here fails the table.
BARE = "newline"
AFTER_DD = "after --"
FORMS: dict[str, str] = {
    "agy": BARE,
    "claude": BARE,
    "codex": BARE,
    "devin": AFTER_DD,
    "grok": AFTER_DD,
    "omp": BARE,
    "opencode": AFTER_DD,
    "pi": AFTER_DD,
    "qwen": BARE,
}

DASH_PROMPTS = ["-x", "--help", "-", "--", "-p hi", "--model=x", "-\nline two"]
PLAIN_PROMPTS = ["hello", " -x", "\n-x", "a -b", "\u2014dash", "x\n--help"]
EXTRA_ARGS = [[], ["--flag-y"], ["--", "tail"]]
CONVERSATIONS = [None, "conv-1"]


def test_every_registered_driver_has_a_row() -> None:
    assert sorted(KNOWN_DRIVERS) == sorted(REPLIES) == sorted(FORMS)


def test_prompt_word() -> None:
    assert prompt_word("-x") == "\n-x"
    assert prompt_word("--") == "\n--"
    assert prompt_word("hello") == "hello"
    assert prompt_word(" -x") == " -x"
    assert prompt_word("") == ""


def _fake(directory: Path, harness: str) -> tuple[str, Path]:
    record = directory / f"{harness}.argv.json"
    script = directory / f"fake-{harness}"
    script.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        f"with open({str(record)!r}, 'w', encoding='utf-8') as f:\n"
        "    json.dump(sys.argv[1:], f)\n"
        f"print({json.dumps(json.dumps(REPLIES[harness]))})\n",
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return str(script), record


def _argv(
    tmp_path: Path, harness: str, prompt: str, conversation: str | None, extra: list[str]
) -> list[str]:
    binary, record = _fake(tmp_path, harness)
    request = SendRequest(
        prompt=prompt, session_id="s_1", conversation_id=conversation, extra_args=list(extra)
    )
    events = list(KNOWN_DRIVERS[harness].send(binary, request))
    assert events[-1]["event"] == "result", events
    argv: list[str] = json.loads(record.read_text(encoding="utf-8"))
    return argv


@pytest.mark.parametrize("extra", EXTRA_ARGS, ids=["no-extra", "extra", "extra-dd"])
@pytest.mark.parametrize("conversation", CONVERSATIONS, ids=["first", "resume"])
@pytest.mark.parametrize("harness", sorted(REPLIES))
def test_a_prompt_starting_with_a_dash_is_never_an_option(
    tmp_path: Path, harness: str, conversation: str | None, extra: list[str]
) -> None:
    baseline = _argv(tmp_path, harness, "PLAIN", conversation, extra)
    at = baseline.index("PLAIN")
    for prompt in DASH_PROMPTS:
        argv = _argv(tmp_path, harness, prompt, conversation, extra)
        if FORMS[harness] == BARE:
            expected = [("\n" + prompt) if word == "PLAIN" else word for word in baseline]
            assert argv == expected, (harness, prompt)
            assert not argv[at].startswith("-"), (harness, prompt)
        else:
            assert argv == [prompt if word == "PLAIN" else word for word in baseline], harness
            if "--" in extra:
                assert "--" in argv[:at], (harness, argv)
            else:
                assert argv[at - 1] == "--", (harness, argv)


@pytest.mark.parametrize("conversation", CONVERSATIONS, ids=["first", "resume"])
@pytest.mark.parametrize("harness", sorted(REPLIES))
def test_other_prompts_pass_byte_for_byte(
    tmp_path: Path, harness: str, conversation: str | None
) -> None:
    baseline = _argv(tmp_path, harness, "PLAIN", conversation, [])
    for prompt in PLAIN_PROMPTS:
        argv = _argv(tmp_path, harness, prompt, conversation, [])
        assert argv == [prompt if word == "PLAIN" else word for word in baseline], harness
