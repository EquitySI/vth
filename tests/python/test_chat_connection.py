"""A harness that cannot reach its model service ends the turn (Spec 29 sections 2.2 and 6.2)."""

from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Any

import pytest

from tests.python.fake_harness import fake_harness, pause, started
from tests.python.fake_harness_plugin import made_harnesses
from tests.python.test_chat_driver_processes import _ended
from vector_trading.errors import CancelledError, ConfigError
from vector_trading.services.chat.drivers.base import Driver, SendRequest
from vector_trading.services.chat.drivers.connection import CONNECT_LIMIT_SECONDS, ConnectionClock
from vector_trading.services.chat.harness_contract import ChatHarness
from vector_trading.services.chat.harness_driver import PluginDriver
from vector_trading.services.chat.harnesses import get_driver

__all__ = ["made_harnesses"]

pytestmark = [
    pytest.mark.skipif(sys.platform == "win32", reason="the fake CLI is a script"),
    pytest.mark.usefixtures("made_harnesses"),
]

WAITING = "Reconnecting... waiting for network (Connection failed: error sending request)"
LIMIT = 0.6


FIRST = {"type": "system", "session_id": "c-1"}
#: The program could not connect, and it got through.
CANNOT = {"type": "connection", "reached": False, "reason": WAITING}
REACHED = {"type": "connection", "reached": True}
END = [{"type": "text", "text": "ok"}, {"type": "result"}]


@pytest.fixture(autouse=True)
def _own_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("CODEX_HOME", raising=False)
    monkeypatch.delenv("VT_CANCEL_FILE", raising=False)


@pytest.fixture
def driver(monkeypatch: pytest.MonkeyPatch) -> Driver:
    """A harness whose class gives its program ``LIMIT`` seconds to connect."""
    found = get_driver("codex")
    assert isinstance(found, PluginDriver)
    monkeypatch.setattr(type(found.harness), "connect_limit", LIMIT)
    return found


def _send(driver: Driver, program: Path, **fields: Any) -> list[dict[str, Any]]:
    return list(driver.send(str(program), SendRequest(prompt="hi", session_id="s1", **fields)))


@pytest.mark.parametrize("failures", [1, 3])
def test_a_dead_address_ends_the_turn(driver: Driver, failures: int, tmp_path: Path) -> None:
    program = fake_harness(tmp_path, [FIRST, *[CANNOT, pause(0.1)] * failures, pause(20)])
    began = time.monotonic()
    with pytest.raises(ConfigError) as caught:
        _send(driver, program)
    assert str(caught.value) == (
        f"Harness 'codex' failed: could not reach the model service for {LIMIT:g} s ({WAITING})"
    )
    assert LIMIT < time.monotonic() - began < 6
    assert _ended(started(program)[0]["pid"])


def test_a_dead_address_after_some_text_ends_the_turn_too(driver: Driver, tmp_path: Path) -> None:
    program = fake_harness(tmp_path, [FIRST, END[0], CANNOT, pause(20)])
    with pytest.raises(ConfigError, match="could not reach the model service"):
        _send(driver, program)


def test_an_answer_stops_the_clock(driver: Driver, tmp_path: Path) -> None:
    program = fake_harness(tmp_path, [FIRST, CANNOT, REACHED, pause(LIMIT * 2), *END])
    assert _send(driver, program)[-1]["response"] == "ok"


def test_another_failure_after_an_answer_starts_the_clock_again(
    driver: Driver, tmp_path: Path
) -> None:
    almost = [CANNOT, pause(LIMIT * 0.7)]
    program = fake_harness(
        tmp_path,
        [FIRST, *almost, REACHED, *almost, *END],
        [FIRST, CANNOT, REACHED, CANNOT, pause(20)],
    )
    assert _send(driver, program)[-1]["event"] == "result"
    with pytest.raises(ConfigError, match="could not reach"):
        _send(driver, program)


def test_another_kind_of_notice_does_not_start_the_clock(driver: Driver, tmp_path: Path) -> None:
    busy = {"type": "notice", "key": "retry", "message": "429 rate limit reached"}
    program = fake_harness(tmp_path, [FIRST, busy, pause(LIMIT * 2), *END])
    assert _send(driver, program)[-1]["event"] == "result"


def test_a_stop_while_it_tries_to_connect_is_a_stop(tmp_path: Path) -> None:
    class Token:
        cancelled = False

    token = Token()
    shown = {"type": "notice", "message": "trying again"}
    program = fake_harness(tmp_path, [FIRST, CANNOT, shown, pause(20)])
    request = SendRequest(prompt="hi", session_id="s1", cancel_token=token)
    events = get_driver("codex").send(str(program), request)
    assert next(events)["event"] == "notice"
    token.cancelled = True
    with pytest.raises(CancelledError):
        next(events)


def test_the_default_limit_is_a_minute() -> None:
    assert ChatHarness.connect_limit == CONNECT_LIMIT_SECONDS == 60.0


def test_a_clock_that_ran_out_stays_so() -> None:
    """The turn is being ended then, so a late record must not turn it into a success."""
    clock = ConnectionClock(0.01)
    assert not clock.ran_out()
    clock.fail("no route")
    time.sleep(0.03)
    assert clock.ran_out()
    clock.clear()
    assert clock.ran_out()


def test_the_error_hides_a_secret_in_the_text_of_the_program(
    driver: Driver, tmp_path: Path
) -> None:
    key = "sk" + "-" + "a" * 30
    said = {**CANNOT, "reason": f"{WAITING} Authorization: Bearer {key}"}
    program = fake_harness(tmp_path, [said, pause(20)])
    with pytest.raises(ConfigError) as caught:
        _send(driver, program)
    assert key not in str(caught.value)
