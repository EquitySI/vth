"""The nine drivers of the core still give their saved answers (``tests/fixtures/harness/``).

The answers were recorded from the drivers before the harness contract was written. A driver, or a
plugin that takes its place, that answers another way is wrong; the file is not.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

import pytest
from harness_answers import ANSWERS, KEY, LISTED, OUTCOME, SCHEMA, answer, listed, names, saved

from vector_trading.services.chat.harnesses import KNOWN_DRIVERS

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake harness is a script")

TURNS = [(name, turn) for name in names() for turn in saved(name)["turns"]]
LISTS = [(name, case) for name in names() for case in saved(name)["lists"]]
IN = {"name", "turn", "models", "home", "output", "last_line_end", "errors", "exit_code"}
IN_LIST = {
    "name", "models", "errors", "exit_code", "home", "harness_home", "efforts_of", "says",
}  # fmt: skip
#: sha256 of the turns of each file as they were recorded: no turn is ever changed.
RECORDED = {
    "agy": "7b4f917a1a46a100430cd7d51bdc95ac73803e79f08d94f8809e7ead05090176",
    "claude": "6a004cdfa025e42b20972a95478cc4049f1d92cfc36e1d583ae32a26c52c4198",
    "codex": "69bc29bbede630b8d1819d7a4047d5819fe8e6ebff5444c19d23c10546fccfa9",
    "devin": "48caf449c2ee9e82f2e164e533b170c33988522e7c5afb10b453fc690edd3b2e",
    "grok": "9f28a5cca613b9b90ab91ad3da752b32f924f43ae918150bcf0f38fdd59fba74",
    "omp": "b870bde032afe63f9b2d65d4086ea4b81405054fb48aa83f519cc45252cc344a",
    "opencode": "f4cceaae91bbc130d1f32248750ab0da6b980a4d81900e8c9463c75a28621965",
    "pi": "d191b7cb04d0e59876393cc4d41d7dc105a169d957e74f0ca4dc8fc2668175fd",
    "qwen": "d1bf5598de67960f06537ee2fecb46e963525cb69bcb20bec5a688f79e383a83",
}


@pytest.mark.parametrize(("name", "turn"), TURNS, ids=[f"{n}-{t['name']}" for n, t in TURNS])
def test_a_driver_gives_its_saved_answer(name: str, turn: dict[str, Any], tmp_path: Path) -> None:
    assert answer(KNOWN_DRIVERS[name], turn, tmp_path) == {key: turn[key] for key in OUTCOME}


@pytest.mark.parametrize(("name", "case"), LISTS, ids=[f"{n}-{c['name']}" for n, c in LISTS])
def test_a_driver_lists_its_saved_models(name: str, case: dict[str, Any], tmp_path: Path) -> None:
    got, _ = listed(KNOWN_DRIVERS[name], case, tmp_path)
    assert got == {key: case[key] for key in LISTED}


@pytest.mark.parametrize("name", names())
def test_no_saved_turn_changed(name: str) -> None:
    turns = json.dumps(saved(name)["turns"], sort_keys=True, ensure_ascii=False)
    assert hashlib.sha256(turns.encode()).hexdigest() == RECORDED[name]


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
    lists = document["lists"]
    assert len({case["name"] for case in lists}) == len(lists) > 0
    for case in lists:
        assert set(case) <= IN_LIST | set(LISTED), case["name"]
        assert set(case) >= {"name", *LISTED}, case["name"]
        # Why there is no list is said, but for a class whose list is always the fixed one.
        assert "says" in case or case["source"] == "live" or case["words"] is None, case["name"]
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
