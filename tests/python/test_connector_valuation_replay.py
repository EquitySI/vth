"""The recorded valuation day replays to its golden end state, also when events repeat (CAP-01a).

The stream is run plain, with every event delivered twice, and with the three events up to each
one delivered again after it. The plain run must match the reviewed golden state, and the other two
must end in the plain state: a resent order is counted once, and a redelivered event decides as it
did the first time.

The second half tests the ``golden`` fixture of ``tests/conftest.py``: a mismatch fails and writes
nothing unless ``--update-golden`` or ``UPDATE_GOLDEN=1`` asks for the rewrite (Spec 20 section 6).
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / "tests" / "golden" / "connector_valuation"
GOLDEN_NAME = "connector_valuation/day.golden.json"
ENTRYPOINT = Path(__file__).resolve().with_name("connector_valuation_replay.py")
CONFTEST = ROOT / "tests" / "conftest.py"


def _events() -> list[str]:
    text = (FOLDER / "day.events.jsonl").read_text(encoding="utf-8")
    return [line for line in text.splitlines() if line.strip()]


def _duplicate(events: list[str]) -> list[str]:
    return [event for event in events for _ in range(2)]


def _redeliver(events: list[str], back: int = 3) -> list[str]:
    out: list[str] = []
    for index, event in enumerate(events):
        out.append(event)
        out.extend(events[max(0, index - back + 1) : index + 1])
    return out


def _replay(events: list[str]) -> Any:
    run = subprocess.run(
        [sys.executable, str(ENTRYPOINT)],
        input="\n".join(events) + "\n",
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert run.returncode == 0, run.stderr[-2000:]
    return json.loads(run.stdout)


@pytest.fixture(scope="module")
def plain_state() -> Any:
    return _replay(_events())


@pytest.mark.golden
@pytest.mark.parametrize("mutation", ["none", "duplicate", "redeliver:3"])
def test_the_recorded_day_replays_to_the_golden_state(
    mutation: str, plain_state: Any, golden: Any
) -> None:
    if mutation == "none":
        golden.check_json(GOLDEN_NAME, plain_state)
        return
    events = _duplicate(_events()) if mutation == "duplicate" else _redeliver(_events())
    assert _replay(events) == plain_state


def _conftest() -> ModuleType:
    spec = importlib.util.spec_from_file_location("golden_conftest", CONFTEST)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("flag", "environ", "expected"),
    [
        (False, {}, False),
        (False, {"UPDATE_GOLDEN": ""}, False),
        (False, {"UPDATE_GOLDEN": "0"}, False),
        (False, {"UPDATE_GOLDEN": "true"}, False),
        (False, {"UPDATE_GOLDEN": "1"}, True),
        (True, {}, True),
        (True, {"UPDATE_GOLDEN": "0"}, True),
    ],
)
def test_only_the_flag_or_update_golden_1_asks_for_a_rewrite(
    flag: bool, environ: dict[str, str], expected: bool
) -> None:
    assert _conftest().update_requested(flag, environ) is expected


def test_a_mismatch_fails_and_writes_nothing_without_the_update(tmp_path: Path) -> None:
    stored = tmp_path / "case" / "out.json"
    stored.parent.mkdir()
    stored.write_text('{\n  "value": "1"\n}\n', encoding="utf-8")
    golden = _conftest().Golden(tmp_path, update=False)
    with pytest.raises(AssertionError, match="--update-golden"):
        golden.check_json("case/out.json", {"value": "2"})
    assert stored.read_text(encoding="utf-8") == '{\n  "value": "1"\n}\n'


def test_a_missing_golden_file_fails_and_is_not_created_without_the_update(
    tmp_path: Path,
) -> None:
    golden = _conftest().Golden(tmp_path, update=False)
    with pytest.raises(pytest.fail.Exception, match="does not exist"):
        golden.check_json("case/out.json", {"value": "2"})
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("stored", ['{\n  "value": "1"\n}\n', None])
def test_the_update_writes_the_actual_value_sorted_with_two_spaces(
    tmp_path: Path, stored: str | None
) -> None:
    path = tmp_path / "case" / "out.json"
    if stored is not None:
        path.parent.mkdir()
        path.write_text(stored, encoding="utf-8")
    conftest = _conftest()
    golden = conftest.Golden(tmp_path, update=True)
    with pytest.warns(conftest.GoldenRewrittenWarning, match="case/out.json"):
        golden.check_json("case/out.json", {"value": "2", "a": [1]})
    expected = '{\n  "a": [\n    1\n  ],\n  "value": "2"\n}\n'
    assert path.read_text(encoding="utf-8") == expected


def test_an_equal_golden_file_is_left_as_it_is_with_the_update(tmp_path: Path) -> None:
    stored = tmp_path / "out.json"
    stored.write_text('{"value":"1"}', encoding="utf-8")
    _conftest().Golden(tmp_path, update=True).check_json("out.json", {"value": "1"})
    assert stored.read_text(encoding="utf-8") == '{"value":"1"}'


def test_the_stored_golden_state_is_in_the_format_a_rewrite_writes() -> None:
    text = (FOLDER / "day.golden.json").read_text(encoding="utf-8")
    assert _conftest().golden_text(json.loads(text)) == text


INNER_TEST = """
from pathlib import Path

import pytest


@pytest.fixture
def golden_root() -> Path:
    return Path(__file__).parent / "golden"


def test_case(golden) -> None:
    golden.check_json("case/out.json", {"value": "2"})
"""

STORED = '{\n  "value": "1"\n}\n'
REWRITTEN = '{\n  "value": "2"\n}\n'


@pytest.mark.parametrize(
    ("args", "variable", "code", "after"),
    [
        ([], None, 1, STORED),
        ([], "", 1, STORED),
        ([], "0", 1, STORED),
        (["--update-golden"], None, 0, REWRITTEN),
        ([], "1", 0, REWRITTEN),
    ],
    ids=["plain", "variable-empty", "variable-0", "flag", "variable-1"],
)
def test_pytest_rewrites_a_golden_file_only_when_asked(
    tmp_path: Path, args: list[str], variable: str | None, code: int, after: str
) -> None:
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (tmp_path / "test_inner.py").write_text(INNER_TEST, encoding="utf-8")
    stored = tmp_path / "golden" / "case" / "out.json"
    stored.parent.mkdir(parents=True)
    stored.write_text(STORED, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k not in ("UPDATE_GOLDEN", "PYTEST_ADDOPTS")}
    env["PYTHONPATH"] = str(CONFTEST.parent)
    if variable is not None:
        env["UPDATE_GOLDEN"] = variable
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "conftest", "-p", "no:cacheprovider", *args],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert run.returncode == code, run.stdout[-2000:] + run.stderr[-2000:]
    assert stored.read_text(encoding="utf-8") == after
