"""``vth chat send`` through a harness's custom provider, as a person runs it (Spec 29 2.4).

Each test runs the real ``vth`` program in its own process against a fake ``opencode`` and a fake
OpenAI-compatible server on loopback (the H-15 to H-21 checks of the harness test plan). The key
is a fake one, stored in the bot secret store; after each test neither the output nor any file of
the home holds it.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from tests.cli.conftest import Out
from tests.cli.test_harness_program_caller import as_person
from tests.python.test_chat_opencode_provider import (
    FAKE_KEY,
    KEY_REF,
    MODEL,
    WRONG_KEY,
    FakeProvider,
    closed_url,
    fake_opencode,
    runs,
)
from vector_trading.services.bots.secrets import BotSecrets
from vector_trading.services.bots.store import BotStore
from vector_trading.services.chat import get_config_path, update_harness_config
from vector_trading.services.chat.provider import set_harness_provider

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake opencode is a script")

PROMPT = "Reply with exactly PONG"


@pytest.fixture
def provider() -> Iterator[FakeProvider]:
    fake = FakeProvider(FAKE_KEY)
    yield fake
    fake.close()


def setup_home(home: Path, base_url: str, key: str = FAKE_KEY) -> Path:
    """A home whose opencode is the fake, with the provider set and its key in the store."""
    binary, log = fake_opencode(home / "fake_opencode")
    clock = lambda: datetime.now(UTC)  # noqa: E731
    BotStore(home, clock, departments=None).ensure_father()
    BotSecrets(home, clock).set("father", KEY_REF, key)
    update_harness_config(get_config_path(home), "opencode", path=str(binary))
    set_harness_provider(get_config_path(home), "opencode", "ollama", base_url, KEY_REF)
    return log


def vth(home: Path, *args: str, env: dict[str, str] | None = None) -> subprocess.Popen[str]:
    """Start ``vth chat send ... --ndjson`` as its own process."""
    environ = {k: v for k, v in os.environ.items() if k not in ("VT_HOME", "VT_BOT_ID")}
    command = [sys.executable, "-m", "vector_trading.cli.main", "chat", "send", *args]
    return subprocess.Popen(
        [*command, "--ndjson", "--home", str(home)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env={**environ, **(env or {})},
    )


def finish(proc: subprocess.Popen[str]) -> tuple[int, list[dict[str, Any]], str]:
    out, err = proc.communicate(timeout=60)
    events = [json.loads(line) for line in out.splitlines() if line.strip()]
    return proc.returncode, events, out + err


def assert_key_nowhere(home: Path, output: str, key: str) -> None:
    """H-20: no output and no file of the home holds the key."""
    assert key not in output
    hits = [p for p in home.rglob("*") if p.is_file() and key.encode() in p.read_bytes()]
    assert hits == []


def test_h15_the_provider_model_answers_pong(home: Path, provider: FakeProvider) -> None:
    log = setup_home(home, provider.base_url)

    code, events, output = finish(
        vth(home, "--new", "--harness", "opencode", "--model", MODEL, PROMPT)
    )

    assert code == 0, output
    assert events[-1]["event"] == "result"
    assert events[-1]["ok"] is True
    assert events[-1]["data"]["message"]["content"] == "PONG"
    assert events[-1]["data"]["session"]["model"] == MODEL
    assert not [e for e in events if e["event"] == "notice"]
    assert provider.requests == [{"path": "/v1/chat/completions", "model": "tiny-model"}]
    assert "--standalone" in runs(log)[0]["argv"]
    assert_key_nowhere(home, output, FAKE_KEY)

    session = events[-1]["data"]["session"]["id"]
    code, events, output = finish(vth(home, session, "again"))
    assert code == 0, output
    assert runs(log)[-1]["argv"][runs(log)[-1]["argv"].index("--session") + 1] == "ses_fake1"
    assert_key_nowhere(home, output, FAKE_KEY)


def test_h18_a_wrong_key_is_an_error_without_key_text(home: Path, provider: FakeProvider) -> None:
    setup_home(home, provider.base_url, key=WRONG_KEY)
    provider.mode = "echo"

    code, events, output = finish(
        vth(home, "--new", "--harness", "opencode", "--model", MODEL, PROMPT)
    )

    assert code == 1, output
    error = events[-1]
    assert error["event"] == "error"
    assert error["error"]["code"] == "CONFIG_ERROR"
    assert error["error"]["message"].startswith("Harness 'opencode' exited with code 1")
    assert "[redacted]" in error["error"]["message"]
    assert_key_nowhere(home, output, WRONG_KEY)


def test_h19_a_provider_that_is_down_fails_within_seconds(home: Path) -> None:
    setup_home(home, closed_url())
    started = time.monotonic()

    code, events, output = finish(
        vth(home, "--new", "--harness", "opencode", "--model", MODEL, PROMPT)
    )

    assert time.monotonic() - started < 30
    assert code == 1, output
    assert events[-1]["event"] == "error"
    assert "did not answer at its base URL (provider.transport)" in events[-1]["error"]["message"]
    assert_key_nowhere(home, output, FAKE_KEY)


def test_h21_a_cancelled_turn_exits_4(home: Path, provider: FakeProvider) -> None:
    setup_home(home, provider.base_url)
    provider.mode = "slow"
    cancel = home / "cancel"

    proc = vth(
        home,
        "--new",
        "--harness",
        "opencode",
        "--model",
        MODEL,
        PROMPT,
        env={"VT_CANCEL_FILE": str(cancel)},
    )
    assert provider.arrived.wait(30)
    cancel.write_text("", encoding="utf-8")
    code, events, output = finish(proc)

    assert code == 4, output
    assert events[-1]["event"] == "error"
    assert events[-1]["error"]["code"] == "CANCELLED"
    assert_key_nowhere(home, output, FAKE_KEY)


def test_h21_a_turn_cancelled_in_the_middle_of_its_answer_exits_4(
    home: Path, provider: FakeProvider
) -> None:
    """The cancel comes after the first words of the answer were shown."""
    setup_home(home, provider.base_url)
    provider.mode = "half"
    cancel = home / "cancel"
    words = ("--new", "--harness", "opencode", "--model", MODEL, PROMPT)

    with vth(home, *words, env={"VT_CANCEL_FILE": str(cancel)}) as proc:
        assert proc.stdout is not None and proc.stderr is not None
        output, events = "", []
        for line in proc.stdout:  # it ends by itself: the fake waits a minute, not for ever
            output += line
            events.append(json.loads(line))
            if events[-1]["event"] == "delta":
                cancel.write_text("", encoding="utf-8")
        output += proc.stderr.read()

    assert proc.returncode == 4, output
    assert "PO" in "".join(str(e) for e in events if e["event"] == "delta")
    assert [e["event"] for e in events].count("result") == 0
    assert events[-1]["event"] == "error"
    assert events[-1]["error"]["code"] == "CANCELLED"
    assert_key_nowhere(home, output, FAKE_KEY)


def test_a_model_that_is_not_offered_fails_with_no_fallback(home: Path) -> None:
    binary, log = fake_opencode(home / "fake_opencode")
    update_harness_config(get_config_path(home), "opencode", path=str(binary))

    code, events, output = finish(
        vth(home, "--new", "--harness", "opencode", "--model", MODEL, PROMPT)
    )

    assert code == 1, output
    assert not [e for e in events if e["event"] in ("notice", "delta", "result")]
    assert events[-1]["error"]["code"] == "MODEL_NOT_OFFERED"
    assert events[-1]["error"]["message"].startswith(
        "The model 'ollama/tiny-model' is not offered by opencode."
    )
    assert runs(log) == []


def test_a_missing_key_secret_stops_the_turn_before_the_harness(home: Path) -> None:
    binary, log = fake_opencode(home / "fake_opencode")
    update_harness_config(get_config_path(home), "opencode", path=str(binary))
    set_harness_provider(
        get_config_path(home), "opencode", "ollama", "http://127.0.0.1:1/v1", KEY_REF
    )

    code, events, output = finish(
        vth(home, "--new", "--harness", "opencode", "--model", MODEL, PROMPT)
    )

    assert code == 1, output
    assert events[-1]["error"]["code"] == "SECRET_MISSING"
    assert runs(log) == []


def test_the_provider_options_work_only_on_a_persons_terminal(
    pbt: Callable[..., Out], home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    words = [
        "chat",
        "harnesses",
        "set",
        "opencode",
        "--provider-name",
        "ollama",
        "--provider-url",
        "https://llm.example/v1",
        "--provider-key-secret",
        "OLLAMA_API_KEY",
    ]

    refused = pbt(*words, "--json")
    assert refused.code == 1
    assert "--provider-name chooses a program vth runs" in refused.json()["error"]["message"]
    assert not get_config_path(home).exists()

    as_person(monkeypatch, *words)
    taken = pbt(*words, "--json")
    assert taken.code == 0, taken.stdout
    assert taken.json()["data"]["custom_provider"] == {
        "name": "ollama",
        "base_url": "https://llm.example/v1",
        "key_secret": "OLLAMA_API_KEY",
    }
