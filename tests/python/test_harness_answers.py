"""The nine drivers of the core still give their saved answers (``tests/fixtures/harness/``).

The answers were recorded from the drivers before the harness contract was written. A driver, or a
plugin that takes its place, that answers another way is wrong; the file is not.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

import pytest
from harness_answers import ANSWERS, KEY, OUTCOME, SCHEMA, answer, names, saved

from vector_trading.services.chat.harnesses import KNOWN_DRIVERS

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake harness is a script")

TURNS = [(name, turn) for name in names() for turn in saved(name)["turns"]]
IN = {"name", "turn", "models", "home", "output", "last_line_end", "errors", "exit_code"}


@pytest.mark.parametrize(("name", "turn"), TURNS, ids=[f"{n}-{t['name']}" for n, t in TURNS])
def test_a_driver_gives_its_saved_answer(name: str, turn: dict[str, Any], tmp_path: Path) -> None:
    assert answer(KNOWN_DRIVERS[name], turn, tmp_path) == {key: turn[key] for key in OUTCOME}


def test_every_driver_of_the_core_has_saved_answers() -> None:
    assert names() == sorted(KNOWN_DRIVERS)


@pytest.mark.parametrize("name", names())
def test_a_file_has_the_turns_that_matter(name: str) -> None:
    document = saved(name)
    assert document["schema"] == SCHEMA
    assert document["harness"] == name
    turns = document["turns"]
    assert len({turn["name"] for turn in turns}) == len(turns)
    for turn in turns:
        assert set(turn) <= IN | set(OUTCOME), turn["name"]
    asked = [turn["turn"] for turn in turns]
    assert any(turn["events"] and turn["failure"] is None for turn in turns), "an answer"
    assert any(turn["failure"] for turn in turns), "a failure"
    assert any(one.get("conversation_id") for one in asked), "a second turn"
    assert any(one.get("extra_words") for one in asked), "the person's own words"
    assert any(one["message"].startswith("-") for one in asked), "a message that looks like one"


@pytest.mark.parametrize("name", names())
def test_a_file_holds_no_key_and_no_local_path(name: str) -> None:
    text = (ANSWERS / f"{name}.json").read_text(encoding="utf-8")
    assert KEY not in text
    assert not re.search(r"/(?:home|Users|root|tmp)/", text)
    assert not re.search(r"\b(?:sk|ghp|xai|key)-[A-Za-z0-9]{8,}|[\w.]+@[\w-]+\.[a-z]{2,}", text)
