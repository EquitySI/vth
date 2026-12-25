"""A harness that cannot reach its model service ends the turn (Spec 29 sections 2.2 and 6.2)."""

from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Any

import pytest

from tests.python.fake_harness import fake_harness, leave, pause, started
from tests.python.test_chat_driver_processes import _ended
from vector_trading.errors import CancelledError, ConfigError
from vector_trading.services.chat.drivers.base import Driver, SendRequest
from vector_trading.services.chat.drivers.codex import CodexDriver
from vector_trading.services.chat.drivers.connection import ConnectionClock
from vector_trading.services.chat.drivers.omp import OmpDriver

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake CLI is a script")

WAITING = "Reconnecting... waiting for network (Connection failed: error sending request)"
LIMIT = 0.6


def codex_error(message: str) -> dict[str, Any]:
    return {"type": "error", "message": message}


def omp_retry(message: str) -> dict[str, Any]:
    return {
        "type": "auto_retry_start",
        "attempt": 1,
        "maxAttempts": 10,
        "delayMs": 500,
        "errorMessage": message,
    }


def omp_message(**fields: Any) -> dict[str, Any]:
    content = [{"type": "text", "text": "ok"}]
    message = {"role": "assistant", "content": content, "stopReason": "stop", **fields}
    return {"type": "message_end", "message": message}


REFUSED = "Couldn't connect to the server (connection refused). Check that it is running."

#: For each CLI: its first record, a failed connection, an answer, another kind of retry, the end.
FIRST: dict[str, dict[str, Any]] = {
    "codex": {"type": "thread.started", "thread_id": "c-1"},
    "omp": {"type": "session", "version": 3, "id": "c-1"},
}
CANNOT_CONNECT: dict[str, dict[str, Any]] = {
    "codex": codex_error(WAITING),
    "omp": omp_retry(REFUSED),
}
OTHER_RETRY: dict[str, dict[str, Any]] = {
    "codex": codex_error("Reconnecting... 1/5 (unexpected status 429 Too Many Requests)"),
    "omp": omp_retry("429 rate limit reached"),
}
ANSWERS: list[tuple[str, dict[str, Any]]] = [
    ("codex", {"type": "item.started", "item": {"id": "i", "type": "reasoning"}}),
    ("codex", {"type": "item/agentMessage/delta", "delta": "ok"}),
    ("codex", {"type": "turn.completed"}),
    (
        "omp",
        {"type": "message_update", "assistantMessageEvent": {"type": "thinking_start"}},
    ),
    ("omp", omp_message()),
    ("omp", omp_retry("529 overloaded")),
]
END: dict[str, list[dict[str, Any]]] = {
    "codex": [
        {"type": "item.completed", "item": {"id": "m", "type": "agent_message", "text": "ok"}},
        {"type": "turn.completed"},
    ],
    "omp": [omp_message(), {"type": "agent_end", "messages": []}],
}
REASON = {"codex": WAITING, "omp": REFUSED}
NAMES = sorted(FIRST)


@pytest.fixture(autouse=True)
def _own_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("CODEX_HOME", raising=False)
    monkeypatch.delenv("VT_CANCEL_FILE", raising=False)


def _driver(name: str, limit: float = LIMIT) -> Driver:
    return CodexDriver(connect_limit=limit) if name == "codex" else OmpDriver(limit)


def _send(driver: Driver, program: Path, **fields: Any) -> list[dict[str, Any]]:
    return list(driver.send(str(program), SendRequest(prompt="hi", session_id="s1", **fields)))


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("failures", [1, 3])
def test_a_dead_address_ends_the_turn(name: str, failures: int, tmp_path: Path) -> None:
    program = fake_harness(
        tmp_path, [FIRST[name], *[CANNOT_CONNECT[name], pause(0.1)] * failures, pause(20)]
    )
    began = time.monotonic()
    with pytest.raises(ConfigError) as caught:
        _send(_driver(name), program)
    assert str(caught.value) == (
        f"Harness '{name}' failed: could not reach the model service for {LIMIT:g} s "
        f"({REASON[name]})"
    )
    assert LIMIT < time.monotonic() - began < 6
    assert _ended(started(program)[0]["pid"])


@pytest.mark.parametrize("name", NAMES)
def test_a_dead_address_after_some_text_ends_the_turn_too(name: str, tmp_path: Path) -> None:
    program = fake_harness(
        tmp_path, [FIRST[name], *END[name][:-1], CANNOT_CONNECT[name], pause(20)]
    )
    with pytest.raises(ConfigError, match="could not reach the model service"):
        _send(_driver(name), program)


@pytest.mark.parametrize(("name", "answer"), ANSWERS)
def test_an_answer_stops_the_clock(name: str, answer: dict[str, Any], tmp_path: Path) -> None:
    program = fake_harness(
        tmp_path, [FIRST[name], CANNOT_CONNECT[name], answer, pause(LIMIT * 2), *END[name]]
    )
    assert _send(_driver(name), program)[-1]["response"].endswith("ok")


@pytest.mark.parametrize("name", NAMES)
def test_another_failure_after_an_answer_starts_the_clock_again(name: str, tmp_path: Path) -> None:
    answer = next(record for owner, record in ANSWERS if owner == name)
    almost = [CANNOT_CONNECT[name], pause(LIMIT * 0.7)]
    program = fake_harness(
        tmp_path,
        [FIRST[name], *almost, answer, *almost, *END[name]],
        [FIRST[name], CANNOT_CONNECT[name], answer, CANNOT_CONNECT[name], pause(20)],
    )
    driver = _driver(name)
    assert _send(driver, program)[-1]["event"] == "result"
    with pytest.raises(ConfigError, match="could not reach"):
        _send(driver, program)


@pytest.mark.parametrize("name", NAMES)
def test_another_retry_does_not_start_the_clock(name: str, tmp_path: Path) -> None:
    program = fake_harness(tmp_path, [FIRST[name], OTHER_RETRY[name], pause(LIMIT * 2), *END[name]])
    assert _send(_driver(name), program)[-1]["event"] == "result"


@pytest.mark.parametrize("name", NAMES)
def test_a_stop_while_it_tries_to_connect_is_a_stop(name: str, tmp_path: Path) -> None:
    class Token:
        cancelled = False

    token = Token()
    program = fake_harness(tmp_path, [FIRST[name], CANNOT_CONNECT[name], pause(20)])
    driver = _driver(name, limit=30)
    request = SendRequest(prompt="hi", session_id="s1", cancel_token=token)
    events = driver.send(str(program), request)
    assert next(events)["event"] == "notice"
    token.cancelled = True
    with pytest.raises(CancelledError):
        next(events)


@pytest.mark.parametrize("name", NAMES)
def test_several_retries_give_one_notice_before_the_reply(name: str, tmp_path: Path) -> None:
    program = fake_harness(
        tmp_path,
        [FIRST[name], CANNOT_CONNECT[name], OTHER_RETRY[name], CANNOT_CONNECT[name], *END[name]],
    )
    events = _send(_driver(name), program)
    notices = [e for e in events if e["event"] == "notice"]
    assert events[0] == notices[0]
    assert len(notices) == 1
    assert notices[0]["key"] == "retry"
    assert "is trying again" in notices[0]["message"]
    assert "http" not in notices[0]["message"]


@pytest.mark.parametrize("name", NAMES)
def test_the_default_limit_is_a_minute(name: str) -> None:
    assert {"codex": CodexDriver, "omp": OmpDriver}[name]().connect_limit == 60.0


def test_a_failed_message_of_omp_does_not_stop_the_clock(tmp_path: Path) -> None:
    failed = omp_message(content=[], stopReason="error", errorMessage=REFUSED)
    attempt = [failed, {**failed, "type": "turn_end"}, CANNOT_CONNECT["omp"], pause(0.25)]
    program = fake_harness(tmp_path, [FIRST["omp"], *attempt * 40])
    with pytest.raises(ConfigError, match=r"could not reach the model service for 0\.6 s"):
        _send(_driver("omp"), program)


def test_omp_without_a_connection_at_all_ends_too(tmp_path: Path) -> None:
    program = fake_harness(tmp_path, [omp_retry("No internet connection."), pause(20)])
    with pytest.raises(ConfigError, match="No internet connection"):
        _send(_driver("omp"), program)


def test_a_clock_that_ran_out_stays_so() -> None:
    """The turn is being ended then, so a late record must not turn it into a success."""
    clock = ConnectionClock(0.01)
    assert not clock.ran_out()
    clock.fail("no route")
    time.sleep(0.03)
    assert clock.ran_out()
    clock.clear()
    assert clock.ran_out()


def test_the_error_hides_a_secret_in_the_cli_text(tmp_path: Path) -> None:
    key = "sk" + "-" + "a" * 30
    program = fake_harness(
        tmp_path, [codex_error(f"{WAITING} Authorization: Bearer {key}"), pause(20)]
    )
    with pytest.raises(ConfigError) as caught:
        _send(_driver("codex"), program)
    assert key not in str(caught.value)


def test_a_codex_that_gives_up_reports_its_own_error(tmp_path: Path) -> None:
    said = "unexpected status 401"
    end = [codex_error(said), {"type": "turn.failed", "error": {"message": said}}, leave(1)]
    program = fake_harness(tmp_path, [FIRST["codex"], *[OTHER_RETRY["codex"]] * 5, *end])
    with pytest.raises(ConfigError, match=rf"exited with code 1: {said}$"):
        _send(_driver("codex"), program)
