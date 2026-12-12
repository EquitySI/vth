"""Unit tests for the pi chat harness driver (Spec 29, DRV-03a).

Every automatic test runs a fake ``pi``: a Python script that replays the stream pi 1.8.0
documents (``docs/json.md``) and records how it was started. No test runs the real program, signs
it in or reads its settings. Token-shaped values are made-up strings, never real ones. The two
opt-in tests at the end (marker ``network``) skip unless ``VT_TEST_NETWORK=1`` and ``pi`` exists.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from vector_trading.errors import CancelledError, ConfigError
from vector_trading.services.chat.drivers import PI_REASONING, PiDriver, SendRequest
from vector_trading.services.chat.drivers.pi import (
    clean_cli_text,
    parse_model_table,
    session_id_ok,
    sign_in_message,
)
from vector_trading.services.chat.harnesses import KNOWN_DRIVERS, get_driver

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake pi is a script")

SIGN_IN = "Sign pi in on this PC: pi auth login"
# Made-up values that look like secrets. None of them is a real credential.
FAKE_JWT = "eyJhbGciOiJGQUtFIn0.eyJmYWtlIjoidGVzdCJ9.ZmFrZXNpZ25hdHVyZQ"
FAKE_REFRESH = "rt_FAKEFAKEFAKEFAKEFAKEFAKEFAKEFAKEFAKEFAKEFAKEFAKE0000"
FAKE_SK = "sk-proj-FAKEFAKEFAKE"
FAKE_GHP = "ghp_FAKEFAKEFAKEFAKE"
FAKE_PAT = "github_pat_FAKEFAKEFAKE"
FAKE_XOX = "xoxb-0000-FAKE"
FAKE_AKIA = "AKIAFAKEFAKEFAKE0000"
FAKE_LONG = "Zm" * 25 + "=="
TOKEN_FRAGMENTS = [FAKE_JWT, FAKE_REFRESH, "FAKEFAKE", "eyJhbGci", "rt_FAKE", "ZmFrZXNp"]


@pytest.fixture(autouse=True)
def _isolated_home(
    request: pytest.FixtureRequest,
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Keep every test but the opt-in network ones inside a temporary home.

    The chat model cache lives under the home, so without this a test would read, and write, the
    real account's files.
    """
    if request.node.get_closest_marker("network") is not None:
        return
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("VT_HOME", str(home / "vt"))
    monkeypatch.delenv("VT_CANCEL_FILE", raising=False)
    monkeypatch.setattr(Path, "home", lambda: home)


# -- the fake pi -------------------------------------------------------------------------------

_FAKE = """#!{python}
import json
import os
import sys
import time
from pathlib import Path

here = Path(__file__).resolve().parent
scenario = json.loads((here / "scenario.json").read_text(encoding="utf-8"))
argv = sys.argv[1:]
with (here / "runs.jsonl").open("a", encoding="utf-8") as log:
    log.write(json.dumps({{
        "argv": argv,
        "cwd": os.getcwd(),
        "bot_id": os.environ.get("VT_BOT_ID"),
    }}) + "\\n")

if argv == ["--version"]:
    sys.stdout.write(scenario.get("version", "1.8.0") + "\\n")
    sys.exit(scenario.get("version_exit", 0))

if "--list-models" in argv:
    sys.stdout.write(scenario.get("models_stdout", ""))
    sys.stderr.write(scenario.get("models_stderr", ""))
    sys.exit(scenario.get("models_exit", 0))

flood = scenario.get("stderr_flood_bytes", 0)
if flood:
    sys.stderr.buffer.write(b"e" * flood)
    sys.stderr.buffer.flush()
for line in scenario.get("stdout", []):
    sys.stdout.buffer.write(line.encode("utf-8") + b"\\n")
    sys.stdout.buffer.flush()
if scenario.get("sleep"):
    while True:
        time.sleep(0.05)
sys.stderr.write(scenario.get("stderr", ""))
sys.exit(scenario.get("exit", 0))
"""


def make_pi(directory: Path, **scenario: Any) -> Path:
    """A fake ``pi`` in ``directory``; ``scenario`` is what it prints (see ``_FAKE``)."""
    directory.mkdir(parents=True, exist_ok=True)
    script = directory / "pi"
    script.write_text(_FAKE.format(python=sys.executable), encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    set_scenario(script, **scenario)
    return script


def set_scenario(script: Path, **scenario: Any) -> None:
    (script.parent / "scenario.json").write_text(json.dumps(scenario), encoding="utf-8")


def runs(script: Path) -> list[dict[str, Any]]:
    """Every start of the fake, in order."""
    log = script.parent / "runs.jsonl"
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]


def turn_runs(script: Path) -> list[dict[str, Any]]:
    return [r for r in runs(script) if "--mode" in r["argv"]]


def list_runs(script: Path) -> list[dict[str, Any]]:
    return [r for r in runs(script) if "--list-models" in r["argv"]]


def line(event: dict[str, Any]) -> str:
    """One stdout line as pi writes it: JSON with raw non-ASCII characters."""
    return json.dumps(event, ensure_ascii=False)


def usage(
    inp: int = 0,
    out: int = 0,
    read: int = 0,
    write: int = 0,
    total: int | None = None,
    cost: float = 0.0,
    **extra: int,
) -> dict[str, Any]:
    return {
        "input": inp,
        "output": out,
        "cacheRead": read,
        "cacheWrite": write,
        "totalTokens": inp + out + read + write if total is None else total,
        "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0, "total": cost},
        **extra,
    }


def assistant(
    text: str | None = "ok",
    stop: str = "stop",
    usage_: dict[str, Any] | None = None,
    error: str | None = None,
    tool_call: bool = False,
) -> dict[str, Any]:
    content: list[dict[str, Any]] = []
    if text is not None:
        content.append({"type": "text", "text": text})
    if tool_call:
        content.append({"type": "toolCall", "id": "call_1", "name": "bash", "arguments": {}})
    message: dict[str, Any] = {
        "role": "assistant",
        "content": content,
        "provider": "openai-codex",
        "model": "gpt-6-sol",
        "stopReason": stop,
        "timestamp": 1733234402000,
    }
    if usage_ is not None:
        message["usage"] = usage_
    if error is not None:
        message["errorMessage"] = error
    return message


USER_MESSAGE = {"role": "user", "content": "THE PROMPT", "timestamp": 1733234401000}


def header(session_id: str = "0192a-session-1") -> str:
    return line({"type": "session", "version": 3, "id": session_id, "cwd": "/work"})


def delta(text: str) -> str:
    return line(
        {
            "type": "message_update",
            "usage": usage(),
            "assistantMessageEvent": {"type": "text_delta", "contentIndex": 0, "delta": text},
        }
    )


def end(message: dict[str, Any]) -> str:
    return line({"type": "message_end", "message": message})


def stream(
    *middle: str, session_id: str | None = "0192a-session-1", user: bool = True
) -> list[str]:
    """pi's documented order: header, run and turn start, the user message, ``middle``, then the
    closing records."""
    out = [header(session_id)] if session_id is not None else []
    out += [line({"type": "agent_start"}), line({"type": "turn_start"})]
    if user:
        out += [
            line({"type": "message_start", "message": USER_MESSAGE}),
            end(USER_MESSAGE),
        ]
    out += list(middle)
    out += [
        line({"type": "turn_end", "message": {}, "toolResults": []}),
        line({"type": "agent_end", "messages": [], "willRetry": False}),
        line({"type": "agent_settled", "aborted": False}),
    ]
    return out


def reply(text: str = "ok", **kw: Any) -> list[str]:
    """A one-message assistant turn that streams ``text`` in one delta."""
    return [
        line({"type": "message_start", "message": assistant(None, "pending")}),
        delta(text),
        end(assistant(text, **kw)),
    ]


def send(script: Path, **kw: Any) -> list[dict[str, Any]]:
    kw.setdefault("prompt", "hi")
    kw.setdefault("session_id", "s_1")
    return list(PiDriver().send(str(script), SendRequest(**kw)))


def result_of(events: list[dict[str, Any]]) -> dict[str, Any]:
    assert events[-1]["event"] == "result", events
    return dict(events[-1])


def fail(script: Path, **kw: Any) -> str:
    """The text of the ``ConfigError`` a send raises."""
    with pytest.raises(ConfigError) as caught:
        send(script, **kw)
    return str(caught.value)


def table(rows: list[tuple[str, str, str, str, str, str]]) -> str:
    """``pi --list-models`` output: every column padded to its widest value, two spaces apart."""
    head = ("provider", "model", "context", "max-out", "thinking", "images")
    widths = [max(len(r[i]) for r in [head, *rows]) for i in range(6)]
    return (
        "\n".join(
            "  ".join(c.ljust(w) for c, w in zip(r, widths, strict=True)) for r in [head, *rows]
        )
        + "\n"
    )


MODEL_ROWS = [
    ("openai-codex", f"gpt-5.{n}-luna", "272K", "128K", "yes", "yes") for n in range(1, 11)
]
NO_THINKING_ROW = ("local", "tiny", "8K", "2K", "no", "no")


# -- the pure helpers --------------------------------------------------------------------------


def test_the_driver_is_described_and_registered() -> None:
    driver = get_driver("pi")

    assert isinstance(driver, PiDriver)
    assert KNOWN_DRIVERS["pi"] is driver
    assert (driver.name, driver.display_name) == ("pi", "pi")
    assert driver.binary_names == ["pi"]
    assert driver.default_model == ""
    assert driver.instruction_file == "AGENTS.md"
    assert PI_REASONING == ["off", "minimal", "low", "medium", "high", "xhigh", "max"]


@pytest.mark.parametrize(
    ("value", "ok"),
    [
        ("0192a-session-1", True),
        ("a", True),
        ("A_b-9", True),
        ("a" * 128, True),
        ("a" * 129, False),
        ("", False),
        ("-lead", False),
        ("_lead", False),
        ("a/b", False),
        ("a\\b", False),
        ("sess.jsonl", False),
        ("../x", False),
        ("a b", False),
        ("a\nb", False),
    ],
)
def test_session_id_ok(value: str, ok: bool) -> None:
    assert session_id_ok(value) is ok


def test_parse_model_table_reads_columns_from_the_header() -> None:
    rows = [*MODEL_ROWS, ("a-much-longer-provider", "m", "1M", "64K", "yes", "no"), NO_THINKING_ROW]

    models = parse_model_table(table(rows))

    assert len(models) == 12
    first = models[0]
    assert first.id == "openai-codex/gpt-5.1-luna"
    assert first.name == "gpt-5.1-luna"
    assert first.description == "openai-codex, context 272K, max output 128K"
    assert first.reasoning_levels == PI_REASONING
    assert first.reasoning_levels is not PI_REASONING
    assert models[10].id == "a-much-longer-provider/m"
    assert models[10].description == "a-much-longer-provider, context 1M, max output 64K"
    assert models[11].id == "local/tiny"
    assert models[11].reasoning_levels == []
    assert not any(m.is_default for m in models)


@pytest.mark.parametrize(
    "text", ["", "\n", "No models available. Use /login ...\n", "{}\n", "x y z"]
)
def test_parse_model_table_of_anything_else_is_empty(text: str) -> None:
    assert parse_model_table(text) == []


def test_sign_in_message_of_each_sentence() -> None:
    assert (
        sign_in_message("OAuth refresh failed for openai-codex: 401")
        == f"OAuth refresh failed for openai-codex (401). {SIGN_IN} openai-codex"
    )
    assert (
        sign_in_message('Authentication failed for "google"')
        == f'Authentication failed for "google". {SIGN_IN} google'
    )
    assert (
        sign_in_message("No API key found for openai-codex.\nmore")
        == f"No API key found for openai-codex. {SIGN_IN} openai-codex"
    )
    assert (
        sign_in_message("No API key found for the selected model.")
        == f"No API key found for the selected model. {SIGN_IN} <provider>"
    )
    assert (
        sign_in_message("No models available. Use /login to sign in")
        == f"No models available. {SIGN_IN} <provider>"
    )
    assert sign_in_message("No model selected.") == f"No model selected. {SIGN_IN} <provider>"


def test_sign_in_message_keeps_a_known_code_and_nothing_else() -> None:
    cause = (
        'OAuth refresh failed for openai-codex: 401 {"error":"invalid_refresh_token",'
        f'"access_token":"{FAKE_JWT}","refresh_token":"{FAKE_REFRESH}"}}'
    )

    message = sign_in_message(cause)

    assert message == (
        f"OAuth refresh failed for openai-codex (invalid_refresh_token). {SIGN_IN} openai-codex"
    )
    assert not any(part in message for part in TOKEN_FRAGMENTS)


@pytest.mark.parametrize(
    "code",
    [
        "invalid_refresh_token",
        "invalid_grant",
        "refresh_token_expired",
        "refresh_token_reused",
        "refresh_token_invalidated",
        "token_expired",
        "unauthorized",
    ],
)
def test_sign_in_message_knows_every_code(code: str) -> None:
    assert sign_in_message(f"OAuth refresh failed for p1: {code}") == (
        f"OAuth refresh failed for p1 ({code}). {SIGN_IN} p1"
    )


@pytest.mark.parametrize("status", ["400", "401", "403"])
def test_sign_in_message_knows_the_status_codes(status: str) -> None:
    assert sign_in_message(f"OAuth refresh failed for p1: HTTP {status} Bad") == (
        f"OAuth refresh failed for p1 ({status}). {SIGN_IN} p1"
    )


def test_sign_in_message_ignores_other_numbers_and_has_no_code_without_one() -> None:
    assert sign_in_message("OAuth refresh failed for p1: 500 or 4010") == (
        f"OAuth refresh failed for p1. {SIGN_IN} p1"
    )


@pytest.mark.parametrize(
    "provider", ["OpenAI Codex", "a;rm -rf", "x" * 65, "-lead", '"quoted"', "eyJabc.def"]
)
def test_sign_in_message_shows_only_a_well_formed_provider_id(provider: str) -> None:
    message = sign_in_message(f'Authentication failed for "{provider}"')

    assert message == f'Authentication failed for "<provider>". {SIGN_IN} <provider>'


def test_sign_in_message_of_text_without_a_sign_in_sentence_is_none() -> None:
    assert sign_in_message("") is None
    assert sign_in_message("Provider returned error 500: boom") is None
    assert sign_in_message("No session found matching 'x'") is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", ""),
        ("\n  \n", ""),
        ("Warning: unknown thinking level\nreal error", "real error"),
        ("Warning: a\nWarning: b\n\nthe cause\nmore", "the cause"),
        ("Warning: only a warning", ""),
        ("\x1b[31mred text\x1b[0m", "red text"),
        ("\x1b[1;32mgreen\x1b[0m and \x1b]0;title\x07done", "green and done"),
    ],
)
def test_clean_cli_text_takes_the_first_real_line(text: str, expected: str) -> None:
    assert clean_cli_text(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        f"failed with access_token={FAKE_REFRESH}",
        f'{{"api_key": "{FAKE_SK}"}}',
        "refresh_token: abc123 and more",
        "password='hunter2' retry",
        "client_secret=hunter2",
        "Authorization: Bearer abc123",
        "sent Bearer abc123 to the server",
        "Authorization: Basic abc123",
        "Proxy-Authorization: Basic abc123",
        "x-api-key: abc123",
        "passwd=abc123",
        "Cookie: session=abc123",
        f"jwt {FAKE_JWT} given",
        f"key {FAKE_SK} given",
        f"token {FAKE_GHP} given",
        f"token {FAKE_PAT} given",
        f"slack {FAKE_XOX} given",
        f"aws {FAKE_AKIA} given",
        f"blob {FAKE_LONG} given",
        "blob " + "a1" * 20 + " given",
        "blob " + "a/b+c=d_e-" * 4 + " given",
    ],
)
def test_clean_cli_text_redacts_token_shaped_words(text: str) -> None:
    cleaned = clean_cli_text(text)

    assert "[redacted]" in cleaned
    for secret in (
        FAKE_REFRESH,
        FAKE_SK,
        FAKE_GHP,
        FAKE_PAT,
        FAKE_XOX,
        FAKE_AKIA,
        FAKE_JWT,
        FAKE_LONG,
        "abc123",
        "hunter2",
        "a1" * 20,
        "a/b+c=d_e-" * 4,
    ):
        assert secret not in cleaned


def test_clean_cli_text_keeps_ordinary_words() -> None:
    text = "Provider returned error 500: model gpt-6-sol is not available for this account"

    assert clean_cli_text(text) == text


def test_clean_cli_text_cuts_to_the_limit_after_redaction() -> None:
    assert len(clean_cli_text("word " * 200)) == 300
    assert clean_cli_text("abcdef", limit=3) == "abc"
    # A token that straddles the cut is redacted whole, never cut in half.
    cleaned = clean_cli_text("x " * 147 + FAKE_SK)
    assert "sk-" not in cleaned
    assert "proj" not in cleaned


# -- detect ------------------------------------------------------------------------------------


def test_detect_accepts_a_bare_version(tmp_path: Path) -> None:
    script = make_pi(tmp_path, version="1.8.0")

    assert PiDriver().detect(str(script)) == (str(script.resolve()), "1.8.0")


@pytest.mark.parametrize("version", ["2.0.0-rc.1", "1.8.0+build.5", "10.20.30"])
def test_detect_accepts_a_version_with_a_suffix(tmp_path: Path, version: str) -> None:
    script = make_pi(tmp_path, version=version)

    assert PiDriver().detect(str(script))[1] == version


@pytest.mark.parametrize(
    "version", ["pi (CLN) 1.3.6", "v1.8.0", "1.8", "1.8.0 extra", "", "usage: pi [-h]"]
)
def test_detect_rejects_another_program_called_pi(tmp_path: Path, version: str) -> None:
    script = make_pi(tmp_path, version=version)

    assert PiDriver().detect(str(script)) == (None, None)


def test_detect_rejects_a_failing_or_missing_program(tmp_path: Path) -> None:
    script = make_pi(tmp_path, version="1.8.0", version_exit=1)

    assert PiDriver().detect(str(script)) == (None, None)
    assert PiDriver().detect(str(tmp_path / "missing")) == (None, None)


def test_detect_runs_only_pi_version(tmp_path: Path) -> None:
    script = make_pi(tmp_path)

    PiDriver().detect(str(script))

    assert runs(script)[0]["argv"] == ["--version"]


def test_detect_finds_pi_in_the_usual_places(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = Path.home()
    make_pi(home / ".local" / "bin")
    monkeypatch.setenv("PATH", str(tmp_path / "nowhere"))

    path, version = PiDriver().detect()

    assert path == str((home / ".local" / "bin" / "pi").resolve())
    assert version == "1.8.0"


# -- the turn command --------------------------------------------------------------------------


def test_a_first_turn_runs_exactly_pi_mode_json_and_the_prompt(tmp_path: Path) -> None:
    script = make_pi(tmp_path, stdout=stream(*reply()))

    send(script, prompt="hello there")

    assert [r["argv"] for r in turn_runs(script)] == [["--mode", "json", "--", "hello there"]]


def test_a_turn_with_everything_set(tmp_path: Path) -> None:
    script = make_pi(tmp_path, stdout=stream(*reply()))

    send(
        script,
        prompt="hello",
        model="openai-codex/gpt-6-sol",
        reasoning="high",
        conversation_id="0192a-session-1",
        extra_args=["--no-tools", "--tools", "read"],
    )

    assert turn_runs(script)[0]["argv"] == [
        "--mode",
        "json",
        "--model",
        "openai-codex/gpt-6-sol",
        "--thinking",
        "high",
        "--session",
        "0192a-session-1",
        "--no-tools",
        "--tools",
        "read",
        "--",
        "hello",
    ]


@pytest.mark.parametrize("model", ["", None])
def test_no_model_means_no_model_flag(tmp_path: Path, model: str | None) -> None:
    script = make_pi(tmp_path, stdout=stream(*reply()))

    send(script, model=model)

    argv = turn_runs(script)[0]["argv"]
    assert "--model" not in argv
    assert "-p" not in argv
    assert "--offline" not in argv


def test_the_driver_has_no_default_model() -> None:
    assert PiDriver().default_model == ""
    assert PiDriver().live_default is False


@pytest.mark.parametrize(
    ("prompt", "word"),
    [
        ("@notes.md", "\n@notes.md"),
        ("@", "\n@"),
        ("-x", "-x"),
        ("--help", "--help"),
        ("--", "--"),
        ("hello @file", "hello @file"),
        (" @x", " @x"),
        ("", ""),
    ],
)
def test_the_prompt_word_and_the_double_dash(tmp_path: Path, prompt: str, word: str) -> None:
    script = make_pi(tmp_path, stdout=stream(*reply()))

    send(script, prompt=prompt, extra_args=["-x"])

    argv = turn_runs(script)[0]["argv"]
    assert argv[-2:] == ["--", word]
    assert argv.index("-x") < argv.index("--")


@pytest.mark.parametrize("level", PI_REASONING)
def test_every_pi_level_is_passed(tmp_path: Path, level: str) -> None:
    script = make_pi(tmp_path, stdout=stream(*reply()))

    send(script, reasoning=level)

    argv = turn_runs(script)[0]["argv"]
    assert argv[argv.index("--thinking") + 1] == level


def test_an_unknown_level_is_refused_before_pi_starts(tmp_path: Path) -> None:
    script = make_pi(tmp_path, stdout=stream(*reply()))

    message = fail(script, reasoning="turbo")

    assert message == (
        "Harness 'pi' error: reasoning level 'turbo' is not one of "
        "off, minimal, low, medium, high, xhigh, max"
    )
    assert runs(script) == []


@pytest.mark.parametrize("stored", ["a/b", "../x", "x.jsonl", "a\\b", "-x", "a b", "a" * 129])
def test_a_stored_conversation_id_that_is_a_path_is_refused_before_pi_starts(
    tmp_path: Path, stored: str
) -> None:
    script = make_pi(tmp_path, stdout=stream(*reply()))

    message = fail(script, conversation_id=stored)

    assert message == (
        "Harness 'pi' error: this chat's pi session id is not valid; start a new chat"
    )
    assert runs(script) == []


def test_an_empty_conversation_id_is_no_session(tmp_path: Path) -> None:
    script = make_pi(tmp_path, stdout=stream(*reply()))

    send(script, conversation_id="")

    assert "--session" not in turn_runs(script)[0]["argv"]


def test_pi_runs_in_the_requested_folder_with_the_extra_environment(tmp_path: Path) -> None:
    script = make_pi(tmp_path / "bin", stdout=stream(*reply()))
    folder = tmp_path / "bot"
    folder.mkdir()

    send(script, cwd=folder, env={"VT_BOT_ID": "analyst"})

    run = turn_runs(script)[0]
    assert run["cwd"] == str(folder.resolve())
    assert run["bot_id"] == "analyst"


# -- the stream --------------------------------------------------------------------------------


def test_a_two_message_tool_turn(tmp_path: Path) -> None:
    first = assistant(
        "Let me look. ",
        stop="toolUse",
        usage_=usage(inp=100, out=10, read=5, write=2, total=117, cost=0.01),
        tool_call=True,
    )
    second = assistant(
        "Done.",
        usage_=usage(inp=120, out=20, total=140, cost=0.02, reasoning=7),
    )
    script = make_pi(
        tmp_path,
        stdout=stream(
            line({"type": "message_start", "message": assistant(None, "pending")}),
            delta("Let me look. "),
            end(first),
            line({"type": "tool_execution_start", "toolCallId": "call_1", "toolName": "bash"}),
            line({"type": "tool_execution_end", "toolCallId": "call_1", "isError": False}),
            line({"type": "message_start", "message": assistant(None, "pending")}),
            line(
                {
                    "type": "message_update",
                    "usage": usage(),
                    "assistantMessageEvent": {"type": "thinking_delta", "delta": "hmm"},
                }
            ),
            delta("Done."),
            end(second),
        ),
    )

    events = send(script)

    deltas = [e["text"] for e in events if e["event"] == "delta"]
    assert deltas == ["Let me look. ", "\n\n", "Done."]
    final = result_of(events)
    assert final["conversation_id"] == "0192a-session-1"
    assert final["response"] == "Let me look. \n\nDone."
    assert final["status"] == "SUCCESS"
    got = final["usage"]
    assert got.pop("total_cost_usd") == pytest.approx(0.03)
    assert got == {
        "input_tokens": 220,
        "output_tokens": 30,
        "cache_read_tokens": 5,
        "cache_write_tokens": 2,
        "total_tokens": 257,
        "reasoning_tokens": 7,
    }


def test_usage_has_no_reasoning_tokens_when_pi_gives_none(tmp_path: Path) -> None:
    script = make_pi(tmp_path, stdout=stream(*reply(usage_=usage(inp=3, out=4, total=7, cost=0.5))))

    got = result_of(send(script))["usage"]

    assert got == {
        "input_tokens": 3,
        "output_tokens": 4,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
        "total_tokens": 7,
        "total_cost_usd": 0.5,
    }


def test_usage_is_none_when_no_message_had_usage(tmp_path: Path) -> None:
    script = make_pi(tmp_path, stdout=stream(*reply()))

    assert result_of(send(script))["usage"] is None


def test_the_blank_line_comes_only_between_two_messages_with_text(tmp_path: Path) -> None:
    script = make_pi(
        tmp_path,
        stdout=stream(
            *reply("first", stop="toolUse"),
            end(assistant(None, "toolUse", tool_call=True)),
            *reply("second"),
        ),
    )

    events = send(script)

    assert [e["text"] for e in events if e["event"] == "delta"] == ["first", "\n\n", "second"]
    assert result_of(events)["response"] == "first\n\nsecond"


def test_a_length_stop_is_a_success_and_keeps_the_text(tmp_path: Path) -> None:
    script = make_pi(tmp_path, stdout=stream(*reply("cut off mid", stop="length")))

    final = result_of(send(script))

    assert final["status"] == "SUCCESS"
    assert final["response"] == "cut off mid"


def test_a_user_message_end_with_text_is_not_the_reply(tmp_path: Path) -> None:
    script = make_pi(tmp_path, stdout=stream(*reply("the real reply")))

    events = send(script, prompt="THE PROMPT")

    assert "THE PROMPT" not in json.dumps(events)
    assert result_of(events)["response"] == "the real reply"


def test_a_user_message_alone_is_no_reply(tmp_path: Path) -> None:
    script = make_pi(tmp_path, stdout=stream())

    assert fail(script) == "Harness 'pi' error: pi ended without a reply"


def test_a_tool_result_message_is_not_the_reply(tmp_path: Path) -> None:
    tool_result = {"role": "toolResult", "content": [{"type": "text", "text": "FILE LISTING"}]}
    script = make_pi(tmp_path, stdout=stream(end(tool_result), *reply("answer")))

    events = send(script)

    assert "FILE LISTING" not in json.dumps(events)
    assert result_of(events)["response"] == "answer"


def test_a_message_without_deltas_yields_its_text_once(tmp_path: Path) -> None:
    script = make_pi(tmp_path, stdout=stream(end(assistant("whole text at once"))))

    events = send(script)

    assert [e["text"] for e in events if e["event"] == "delta"] == ["whole text at once"]
    assert result_of(events)["response"] == "whole text at once"


def test_a_message_with_deltas_is_not_yielded_again_at_its_end(tmp_path: Path) -> None:
    script = make_pi(
        tmp_path, stdout=stream(delta("one "), delta("two"), end(assistant("one two")))
    )

    events = send(script)

    assert [e["text"] for e in events if e["event"] == "delta"] == ["one ", "two"]
    assert result_of(events)["response"] == "one two"


def test_a_delta_with_a_line_separator_stays_one_delta(tmp_path: Path) -> None:
    text = "before\u2028after\u2029end"
    script = make_pi(tmp_path, stdout=stream(*reply(text)))

    events = send(script)

    assert [e["text"] for e in events if e["event"] == "delta"] == [text]
    assert result_of(events)["response"] == text


def test_lines_end_at_lf_and_an_optional_cr(tmp_path: Path) -> None:
    lines = stream(*reply("ok"))
    script = make_pi(tmp_path, stdout=[ln + "\r" for ln in lines])

    assert result_of(send(script))["response"] == "ok"


def test_unknown_events_and_lines_that_are_not_json_are_skipped(tmp_path: Path) -> None:
    script = make_pi(
        tmp_path,
        stdout=[
            "this is not json",
            "[1, 2, 3]",
            "",
            "{broken",
            *stream(
                line({"type": "queue_update", "steering": [], "followUp": []}),
                line({"type": "compaction_start", "reason": "threshold"}),
                line({"type": "future_event_pi_adds_later", "x": 1}),
                *reply("fine"),
            ),
        ],
    )

    events = send(script)

    assert [e["text"] for e in events if e["event"] == "delta"] == ["fine"]
    assert result_of(events)["response"] == "fine"


def test_the_header_id_is_the_conversation_id(tmp_path: Path) -> None:
    script = make_pi(tmp_path, stdout=stream(*reply(), session_id="abc-123_X"))

    assert result_of(send(script))["conversation_id"] == "abc-123_X"


@pytest.mark.parametrize("bad", ["a/b", "x.jsonl", "../../etc", "a\\b", "", "-x"])
def test_a_header_id_that_is_a_path_is_dropped(tmp_path: Path, bad: str) -> None:
    script = make_pi(tmp_path, stdout=stream(*reply(), session_id=bad))

    assert result_of(send(script))["conversation_id"] is None


def test_without_a_header_the_conversation_id_stays(tmp_path: Path) -> None:
    script = make_pi(tmp_path, stdout=stream(*reply(), session_id=None))

    assert result_of(send(script, conversation_id="keep-me"))["conversation_id"] == "keep-me"
    assert result_of(send(script))["conversation_id"] is None


def test_a_retry_whose_second_attempt_succeeds_is_a_success(tmp_path: Path) -> None:
    failed = assistant(None, "error", error="529 overloaded")
    script = make_pi(
        tmp_path,
        stdout=stream(
            end(failed),
            line({"type": "auto_retry_start", "attempt": 1, "maxAttempts": 3, "delayMs": 2000}),
            line({"type": "auto_retry_end", "success": True, "attempt": 2}),
            *reply("second try works"),
        ),
    )

    final = result_of(send(script))

    assert final["status"] == "SUCCESS"
    assert final["response"] == "second try works"


def test_text_streamed_before_a_failed_attempt_stays_in_the_reply(tmp_path: Path) -> None:
    script = make_pi(
        tmp_path,
        stdout=stream(
            delta("partial"),
            end(assistant("partial", "error", error="stream cut")),
            *reply("full answer"),
        ),
    )

    final = result_of(send(script))

    assert final["response"] == "partial\n\nfull answer"


# -- errors ------------------------------------------------------------------------------------


def test_an_error_stop_with_exit_zero_is_an_error(tmp_path: Path) -> None:
    script = make_pi(
        tmp_path,
        stdout=stream(end(assistant(None, "error", error="Provider returned error 500: boom"))),
    )

    assert fail(script) == "Harness 'pi' error: Provider returned error 500: boom"


def test_an_aborted_stop_with_exit_zero_is_an_error(tmp_path: Path) -> None:
    script = make_pi(tmp_path, stdout=stream(end(assistant("some", "aborted"))))

    message = fail(script)

    assert message.startswith("Harness 'pi' error: ")
    assert message != "Harness 'pi' error: "


def test_the_last_assistant_message_decides_the_outcome(tmp_path: Path) -> None:
    script = make_pi(
        tmp_path,
        stdout=stream(*reply("fine so far"), end(assistant(None, "error", error="then it broke"))),
    )

    assert fail(script) == "Harness 'pi' error: then it broke"


def test_an_expired_sign_in_gives_the_sign_in_sentence_and_no_secret(tmp_path: Path) -> None:
    cause = "OAuth refresh failed for openai-codex: 401 " + json.dumps(
        {
            "error": {"code": "invalid_refresh_token", "message": "Could not validate"},
            "access_token": FAKE_JWT,
            "refresh_token": FAKE_REFRESH,
        }
    )
    script = make_pi(tmp_path, stdout=stream(end(assistant(None, "error", error=cause))))

    message = fail(script)

    assert message == (
        "Harness 'pi' error: OAuth refresh failed for openai-codex (invalid_refresh_token). "
        "Sign pi in on this PC: pi auth login openai-codex"
    )
    assert not any(part in message for part in TOKEN_FRAGMENTS)


def test_an_expired_sign_in_with_a_nonzero_exit_is_just_as_clean(tmp_path: Path) -> None:
    cause = f"OAuth refresh failed for openai-codex: 403 token {FAKE_JWT}"
    script = make_pi(tmp_path, stdout=stream(end(assistant(None, "error", error=cause))), exit=1)

    message = fail(script)

    assert message == (
        "Harness 'pi' exited with code 1: OAuth refresh failed for openai-codex (403). "
        "Sign pi in on this PC: pi auth login openai-codex"
    )
    assert FAKE_JWT not in message


def test_a_missing_key_on_stderr_gives_the_sign_in_sentence(tmp_path: Path) -> None:
    script = make_pi(
        tmp_path,
        stdout=[header()],
        stderr="Warning: No models available...\nNo API key found for openai-codex.\n",
        exit=1,
    )

    assert fail(script) == (
        "Harness 'pi' exited with code 1: No API key found for openai-codex. "
        "Sign pi in on this PC: pi auth login openai-codex"
    )


def test_no_key_for_the_selected_model(tmp_path: Path) -> None:
    script = make_pi(
        tmp_path, stdout=[header()], stderr="No API key found for the selected model.\n", exit=1
    )

    assert fail(script) == (
        "Harness 'pi' exited with code 1: No API key found for the selected model. "
        "Sign pi in on this PC: pi auth login <provider>"
    )


def test_an_unknown_session_passes_through(tmp_path: Path) -> None:
    script = make_pi(tmp_path, stderr="No session found matching 'x'\n", exit=1)

    assert fail(script, conversation_id="x") == (
        "Harness 'pi' exited with code 1: No session found matching 'x'"
    )


def test_stderr_text_is_cleaned_and_redacted(tmp_path: Path) -> None:
    script = make_pi(
        tmp_path,
        stderr=f"\x1b[31mError: bad call, access_token={FAKE_REFRESH} Bearer {FAKE_SK}\x1b[0m\n",
        exit=2,
    )

    message = fail(script)

    assert message.startswith("Harness 'pi' exited with code 2: Error: bad call, ")
    assert "\x1b" not in message
    assert FAKE_REFRESH not in message
    assert FAKE_SK not in message
    assert "[redacted]" in message


def test_a_long_stderr_is_cut(tmp_path: Path) -> None:
    script = make_pi(tmp_path, stderr="x" + "word " * 500, exit=1)

    detail = fail(script).split(": ", 1)[1]

    assert len(detail) == 300


def test_a_nonzero_exit_without_stderr_uses_the_last_assistant_error(tmp_path: Path) -> None:
    script = make_pi(
        tmp_path,
        stdout=stream(end(assistant(None, "error", error="429 usage limit reached"))),
        exit=1,
    )

    assert fail(script) == "Harness 'pi' exited with code 1: 429 usage limit reached"


def test_a_nonzero_exit_with_no_detail_ends_after_the_code(tmp_path: Path) -> None:
    script = make_pi(tmp_path, exit=3)

    assert fail(script) == "Harness 'pi' exited with code 3"


def test_a_header_only_stream_with_exit_zero_is_no_reply(tmp_path: Path) -> None:
    script = make_pi(tmp_path, stdout=[header()])

    assert fail(script) == "Harness 'pi' error: pi ended without a reply"


def test_a_session_of_another_folder_gives_a_fixed_sentence(tmp_path: Path) -> None:
    folder = "/home/someone/private-project"
    script = make_pi(
        tmp_path,
        stderr=f"Session found in different project: {folder}\nFork into this folder? [y/N]\n",
    )

    message = fail(script, conversation_id="0192a-session-1")

    assert message == (
        "Harness 'pi' error: this chat's pi session belongs to another folder; "
        "send from that folder or start a new chat"
    )
    assert "private-project" not in message


def test_a_failed_start_is_a_config_error(tmp_path: Path) -> None:
    missing = tmp_path / "no-such-pi"

    with pytest.raises(ConfigError, match="Failed to start harness"):
        send(missing)


def test_a_big_stderr_before_stdout_does_not_stall_the_turn(tmp_path: Path) -> None:
    script = make_pi(tmp_path, stdout=stream(*reply("through")), stderr_flood_bytes=1 << 20)
    outcome: list[Any] = []

    def run() -> None:
        outcome.append(send(script))

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(30)

    assert not thread.is_alive(), "the turn stalled while pi wrote to stderr"
    assert result_of(outcome[0])["response"] == "through"


# -- cancel ------------------------------------------------------------------------------------


class Token:
    def __init__(self) -> None:
        self.cancelled = False


def _sleeping(directory: Path) -> Path:
    return make_pi(directory, stdout=[header()], sleep=True)


def test_a_cancel_token_ends_the_turn(tmp_path: Path) -> None:
    script = _sleeping(tmp_path)
    token = Token()

    def later() -> None:
        time.sleep(0.3)
        token.cancelled = True

    thread = threading.Thread(target=later)
    thread.start()
    with pytest.raises(CancelledError):
        send(script, cancel_token=token)
    thread.join()


def test_the_cancel_file_ends_the_turn(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    script = _sleeping(tmp_path / "bin")
    cancel_file = tmp_path / "cancel.trigger"
    monkeypatch.setenv("VT_CANCEL_FILE", str(cancel_file))

    def later() -> None:
        time.sleep(0.3)
        cancel_file.write_text("x", encoding="utf-8")

    thread = threading.Thread(target=later)
    thread.start()
    with pytest.raises(CancelledError):
        send(script)
    thread.join()


def test_driver_cancel_ends_the_turn(tmp_path: Path) -> None:
    script = _sleeping(tmp_path)
    driver = PiDriver()

    def later() -> None:
        time.sleep(0.3)
        driver.cancel()

    thread = threading.Thread(target=later)
    thread.start()
    with pytest.raises(CancelledError):
        list(driver.send(str(script), SendRequest(prompt="hi", session_id="s_1")))
    thread.join()


def test_driver_cancel_with_nothing_running_does_nothing() -> None:
    PiDriver().cancel()


# -- models and levels -------------------------------------------------------------------------


def _models(script: Path, tmp_path: Path, refresh: bool = False) -> Any:
    return PiDriver().list_models(str(script), refresh=refresh, cache_dir=tmp_path / "cache")


def test_list_models_runs_pi_offline_and_parses_the_table(tmp_path: Path) -> None:
    script = make_pi(tmp_path / "bin", models_stdout=table([*MODEL_ROWS, NO_THINKING_ROW]))

    result = _models(script, tmp_path)

    assert result.source == "live"
    assert result.note is None
    assert len(result.items) == 11
    assert result.items[0].id == "openai-codex/gpt-5.1-luna"
    assert result.items[10].reasoning_levels == []
    assert [r["argv"] for r in list_runs(script)] == [["--offline", "--list-models"]]
    assert PiDriver().models(str(script))[0].id == "openai-codex/gpt-5.1-luna"


def test_list_models_answers_from_the_cache(tmp_path: Path) -> None:
    script = make_pi(tmp_path / "bin", models_stdout=table(MODEL_ROWS))
    first = _models(script, tmp_path)

    second = _models(script, tmp_path)

    assert [m.id for m in second.items] == [m.id for m in first.items]
    assert second.source == "live"
    assert len(list_runs(script)) == 1
    _models(script, tmp_path, refresh=True)
    assert len(list_runs(script)) == 2


def test_no_models_available_is_a_sign_in_note_and_is_not_cached(tmp_path: Path) -> None:
    script = make_pi(
        tmp_path / "bin", models_stdout="No models available. Use /login to sign in.\n"
    )

    result = _models(script, tmp_path)

    assert result.items == []
    assert result.source == "live"
    assert result.note == f"No models available. {SIGN_IN} <provider>"
    _models(script, tmp_path)
    assert len(list_runs(script)) == 2


def test_a_failed_list_uses_the_stale_cache_with_a_note(tmp_path: Path) -> None:
    script = make_pi(tmp_path / "bin", models_stdout=table(MODEL_ROWS))
    _models(script, tmp_path)
    set_scenario(script, models_exit=1, models_stderr="Warning: x\nlist call broke\n")

    result = _models(script, tmp_path, refresh=True)

    assert result.source == "live"
    assert result.note == "cached, refresh failed: list call broke"
    assert len(result.items) == 10


def test_a_failed_list_without_a_cache_is_empty_and_static(tmp_path: Path) -> None:
    script = make_pi(tmp_path / "bin", models_exit=1, models_stderr="list call broke\n")

    result = _models(script, tmp_path)

    assert result.items == []
    assert result.source == "static"
    assert result.note == "list call broke"


def test_a_failed_list_note_is_redacted(tmp_path: Path) -> None:
    script = make_pi(
        tmp_path / "bin", models_exit=1, models_stderr=f"boom access_token={FAKE_REFRESH}\n"
    )

    result = _models(script, tmp_path)

    assert FAKE_REFRESH not in str(result.note)
    assert "[redacted]" in str(result.note)


def test_a_list_that_is_no_table_is_a_failure_and_never_invents_models(tmp_path: Path) -> None:
    script = make_pi(tmp_path / "bin", models_stdout="{}\n")

    result = _models(script, tmp_path)

    assert result.items == []
    assert result.source == "static"
    assert result.note


def test_a_failed_list_with_no_stderr_still_has_a_note(tmp_path: Path) -> None:
    script = make_pi(tmp_path / "bin", models_exit=4)

    result = _models(script, tmp_path)

    assert result.items == []
    assert "4" in str(result.note)


def test_a_missing_program_lists_nothing(tmp_path: Path) -> None:
    result = PiDriver().list_models(
        str(tmp_path / "no-such-pi"), refresh=True, cache_dir=tmp_path / "cache"
    )

    assert result.items == []
    assert result.source == "static"


def test_reasoning_levels_of_a_thinking_model(tmp_path: Path) -> None:
    script = make_pi(tmp_path / "bin", models_stdout=table([*MODEL_ROWS, NO_THINKING_ROW]))

    result = PiDriver().reasoning_levels(
        str(script), model="openai-codex/gpt-5.2-luna", cache_dir=tmp_path / "cache"
    )

    assert result.items == PI_REASONING
    assert result.source == "static"


def test_reasoning_levels_of_a_model_without_thinking(tmp_path: Path) -> None:
    script = make_pi(tmp_path / "bin", models_stdout=table([*MODEL_ROWS, NO_THINKING_ROW]))

    result = PiDriver().reasoning_levels(
        str(script), model="local/tiny", cache_dir=tmp_path / "cache"
    )

    assert result.items == []
    assert result.source == "static"
    assert result.note == "pi lists no thinking for local/tiny"


def test_reasoning_levels_of_an_unknown_model_or_none(tmp_path: Path) -> None:
    script = make_pi(tmp_path / "bin", models_stdout=table(MODEL_ROWS))
    driver = PiDriver()

    assert (
        driver.reasoning_levels(str(script), model="who/knows", cache_dir=tmp_path / "cache").items
        == PI_REASONING
    )
    assert driver.reasoning_levels(str(script), cache_dir=tmp_path / "cache").items == PI_REASONING
    assert (
        driver.reasoning_levels(
            str(tmp_path / "no-such-pi"), model="m", cache_dir=tmp_path / "cache"
        ).items
        == PI_REASONING
    )


# -- opt-in tests against the real program -----------------------------------------------------


def _real_pi() -> str:
    if os.environ.get("VT_TEST_NETWORK") != "1":
        pytest.skip("Set VT_TEST_NETWORK=1 to run the real pi tests.")
    found = shutil.which("pi")
    if not found:
        pytest.skip("pi is not installed on this host.")
    return found


@pytest.mark.network
def test_real_pi_one_turn(tmp_path: Path) -> None:
    binary = _real_pi()
    request = SendRequest(
        prompt="Reply with the word ok",
        session_id="s_live_pi",
        extra_args=["--no-session"],
        cwd=tmp_path,
    )

    try:
        events = list(PiDriver().send(binary, request))
    except ConfigError as exc:
        if "Sign pi in on this PC" in str(exc):
            pytest.skip(f"pi is not signed in: {exc}")
        raise

    final = result_of(events)
    assert final["response"].strip()
    assert final["conversation_id"]


@pytest.mark.network
def test_real_pi_lists_models_offline(tmp_path: Path) -> None:
    binary = _real_pi()

    result = PiDriver().list_models(binary, refresh=True, cache_dir=tmp_path / "cache")

    assert result.source in {"live", "static"}
    for model in result.items:
        assert "/" in model.id
