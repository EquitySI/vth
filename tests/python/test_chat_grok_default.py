"""Which model grok runs on when nobody names one (Spec 29 section 2.5)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

from tests.python.fake_harness import fake_harness, pause, started
from tests.python.test_chat_driver_processes import _ended
from vector_trading.services.chat.drivers.base import SendRequest
from vector_trading.services.chat.drivers.grok import GrokDriver

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake CLI is a script")

HEAD = ["You are signed in.", "", "Available models:"]


@pytest.mark.parametrize(
    ("lines", "ids", "default"),
    [
        (["* local-test (default)", "- grok-4.6"], ["local-test", "grok-4.6"], "local-test"),
        (["- grok-4.6", "* local-test (default)"], ["grok-4.6", "local-test"], "local-test"),
        (["Default model: b", "- a", "- b", "- grok-4.6"], ["a", "b", "grok-4.6"], "b"),
        (["Default model: a", "- a", "* b (default)"], ["a", "b"], "b"),
        (["Default model: gone", "- a", "- grok-4.6"], ["a", "grok-4.6"], "grok-4.6"),
        (["* a (default)", "* b (default)"], ["a", "b"], "a"),
        (["- a", "- a", "- b"], ["a", "b"], None),
        (["a one", "grok-4.6 two"], ["a", "grok-4.6"], "grok-4.6"),
        (["* (default)", "-  ", "- a"], ["a"], None),
    ],
)
def test_the_list_has_the_one_default_of_the_cli(
    lines: list[str], ids: list[str], default: str | None, tmp_path: Path
) -> None:
    program = fake_harness(tmp_path / "bin", [*HEAD, *lines])
    for _ in range(2):  # live, then cached
        listed = GrokDriver().list_models(str(program), cache_dir=tmp_path / "cache").items
        assert [m.id for m in listed] == ids
        assert [m.id for m in listed if m.is_default] == ([default] if default else [])


def test_only_a_named_model_is_passed(tmp_path: Path) -> None:
    program = fake_harness(tmp_path, [{"type": "text", "data": "ok"}])
    for model in (None, "", "local-test"):
        list(GrokDriver().send(str(program), SendRequest("hi", "s1", model=model)))
    first, second, third = (start["argv"] for start in started(program))
    assert "-m" not in first
    assert "-m" not in second
    assert third[third.index("-m") + 1] == "local-test"


def test_an_unreadable_line_does_not_end_the_turn(tmp_path: Path) -> None:
    lines = [b"\xff\xfe\n", b"[" * 200_000 + b"\n", b"[1]\n", {"type": "text", "data": "ok"}]
    program = fake_harness(tmp_path, lines)
    assert list(GrokDriver().send(str(program), SendRequest("hi", "s1")))[-1]["response"] == "ok"


def test_a_turn_nobody_reads_to_its_end_leaves_no_process(tmp_path: Path) -> None:
    program = fake_harness(tmp_path, [{"type": "text", "data": "ok"}, pause(20)])
    events: Any = GrokDriver().send(str(program), SendRequest("hi", "s1"))
    next(events)
    events.close()
    assert _ended(started(program)[0]["pid"])
