"""The items, the usage, the end and the models of omp (Spec 29 section 2.2).

The records have the shape of ``omp -p --mode json`` (19.5.1); their texts are made up.
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from tests.python.fake_harness import fake_harness, leave
from vector_trading.errors import ConfigError
from vector_trading.services.chat.drivers.base import ModelInfo, SendRequest
from vector_trading.services.chat.drivers.omp import DEFAULT_OMP_REASONING, OmpDriver
from vector_trading.services.chat.items import Transcript, omp_events

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake CLI is a script")

SESSION = {"type": "session", "version": 3, "id": "c-1"}


def message(text: str = "", stop: str = "stop", **more: Any) -> dict[str, Any]:
    content = [{"type": "text", "text": text}] if text else []
    return {"role": "assistant", "content": content, "stopReason": stop, **more}


def usage(tokens_in: Any, tokens_out: Any, cost: Any = 0) -> dict[str, Any]:
    return {
        "usage": {
            "input": tokens_in,
            "output": tokens_out,
            "cacheRead": 1,
            "cacheWrite": 2,
            "totalTokens": 3,
            "cost": {"total": cost},
        }
    }


def end(said: dict[str, Any]) -> list[dict[str, Any]]:
    """A message as omp prints it: at its end, and again at the end of the turn."""
    return [
        {"type": "message_end", "message": said},
        {"type": "message_end", "message": {"role": "toolResult", "content": []}},
        {"type": "turn_end", "message": said, "toolResults": []},
    ]


def delta(text: str) -> dict[str, Any]:
    event = {"type": "text_delta", "contentIndex": 1, "delta": text}
    return {"type": "message_update", "assistantMessageEvent": event}


def tool(kind: str, call: Any = "call-1", **more: Any) -> dict[str, Any]:
    return {"type": f"tool_execution_{kind}", "toolCallId": call, "toolName": "write", **more}


WRITE = {"args": {"path": "note.txt", "content": "hello"}}
WROTE = {"result": {"content": [{"type": "text", "text": "Wrote 5 bytes"}], "details": {}}}


def _send(tmp_path: Path, *steps: Any) -> list[dict[str, Any]]:
    program = fake_harness(tmp_path / "bin", list(steps))
    request = SendRequest(prompt="hi", session_id="s1")
    return list(OmpDriver().send(str(program), request))


# -- items -----------------------------------------------------------------------------------


def test_a_tool_call_runs_and_ends_as_one_item(tmp_path: Path) -> None:
    events = _send(
        tmp_path,
        SESSION,
        tool("start", **WRITE),
        tool("update", partialResult={"content": []}),
        tool("end", isError=False, **WROTE),
        delta("Done."),
        *end(message("Done.")),
    )
    transcript = Transcript(None, lambda: datetime(2026, 1, 2, tzinfo=UTC))
    items = [transcript.add(e) for e in events if e["event"] == "tool"]
    assert [(i["id"], i["state"], i["output"]) for i in items if i] == [
        ("1", "running", ""),
        ("1", "done", "Wrote 5 bytes"),
    ]
    assert len(transcript.items) == 1
    assert transcript.items[0]["name"] == "write"
    assert transcript.items[0]["input"] == "note.txt"


def test_a_failed_call_is_failed() -> None:
    result = {"content": [{"type": "text", "text": "no such folder"}]}
    [event] = omp_events(tool("end", isError=True, result=result), set())
    assert event["state"] == "failed"
    assert event["output"] == "no such folder"


def test_a_message_to_another_agent_is_an_agent_item() -> None:
    agents: set[str] = set()
    args = {"command": "vth chat send --bot scout new hello"}
    [sent] = omp_events({**tool("start"), "toolName": "bash", "args": args}, agents)
    [answered] = omp_events(tool("end", isError=False, **WROTE), agents)
    assert (sent["event"], sent["name"]) == ("agent", "scout")
    assert (answered["event"], answered["state"]) == ("agent", "done")


def test_the_finished_thinking_is_one_reasoning_item(tmp_path: Path) -> None:
    def think(kind: str, **more: Any) -> dict[str, Any]:
        return {
            "type": "message_update",
            "assistantMessageEvent": {"type": f"thinking_{kind}", "contentIndex": 0, **more},
        }

    events = _send(
        tmp_path,
        SESSION,
        think("start"),
        think("delta", delta="I look "),
        think("delta", delta="first."),
        think("end", content="I look first."),
        delta("ok"),
        *end(message("ok")),
    )
    assert [e["text"] for e in events if e["event"] == "reasoning"] == ["I look first."]
    assert events[-1]["response"] == "ok"


@pytest.mark.parametrize(
    "record",
    [
        tool("start", call=None),
        tool("end", call=""),
        {"type": "message_update"},
        {"type": "message_update", "assistantMessageEvent": {"type": "thinking_end"}},
        {
            "type": "message_update",
            "assistantMessageEvent": {"type": "thinking_end", "content": ["x"]},
        },
        {
            "type": "message_update",
            "assistantMessageEvent": {"type": "thinking_end", "content": " "},
        },
        {"type": ["tool_execution_start"]},
        {},
    ],
)
def test_a_record_with_missing_fields_gives_no_item(record: dict[str, Any]) -> None:
    assert list(omp_events(record, set())) == []


def test_odd_fields_of_a_call_do_not_end_the_turn(tmp_path: Path) -> None:
    events = _send(
        tmp_path,
        SESSION,
        {"type": "tool_execution_start", "toolCallId": {"a": 1}},
        {"type": "tool_execution_end", "toolCallId": {"a": 1}, "result": 7},
        {"type": "message_end", "message": "x"},
        {"type": "message_end", "message": {"role": "assistant", "content": 5, "usage": []}},
        {"type": "turn_end"},
        *end(message("ok")),
    )
    assert [e.get("state") for e in events if e["event"] == "tool"] == ["running", "done"]
    assert events[-1]["response"] == "ok"


# -- usage -----------------------------------------------------------------------------------


def test_the_usage_of_every_message_is_added_up_once(tmp_path: Path) -> None:
    events = _send(
        tmp_path,
        SESSION,
        *end(message(stop="toolUse", **usage(100, 297, 0.25))),
        delta("ok"),
        *end(message("ok", **usage(200, 286, 0.5))),
        {"type": "agent_end", "messages": [message("ok", **usage(200, 286))]},
    )
    assert events[-1]["usage"] == {
        "input_tokens": 300,
        "output_tokens": 583,
        "cache_read_tokens": 2,
        "cache_write_tokens": 4,
        "total_tokens": 6,
        "total_cost_usd": 0.75,
    }


def test_a_turn_end_without_its_message_end_counts(tmp_path: Path) -> None:
    first, second = message(**usage(1, 10)), message("ok", **usage(2, 20))
    events = _send(
        tmp_path, SESSION, *end(first), {"type": "turn_end", "message": second, "toolResults": []}
    )
    assert events[-1]["usage"]["output_tokens"] == 30
    assert events[-1]["response"] == "ok"


@pytest.mark.parametrize("value", [None, "12", True, [], float("inf"), float("nan")])
def test_a_count_that_is_no_number_is_zero(value: Any, tmp_path: Path) -> None:
    events = _send(tmp_path, SESSION, *end(message("ok", **usage(value, 5, value))))
    assert events[-1]["usage"]["input_tokens"] == 0
    assert events[-1]["usage"]["output_tokens"] == 5
    assert events[-1]["usage"]["total_cost_usd"] == 0


# -- the end of the turn ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("last", "said"),
    [
        (message("part", "error", errorMessage="no quota"), "error: no quota"),
        (message("part", "error"), "error: omp stopped the reply (error)"),
        (message("part", "aborted"), "error: omp stopped the reply (aborted)"),
    ],
)
def test_a_failed_message_is_an_error_after_some_text_too(
    last: dict[str, Any], said: str, tmp_path: Path
) -> None:
    with pytest.raises(ConfigError) as caught:
        _send(tmp_path, SESSION, delta("part"), *end(last))
    assert str(caught.value) == f"Harness 'omp' {said}"
    with pytest.raises(ConfigError, match=r"exited with code 1"):
        _send(tmp_path / "again", SESSION, delta("part"), *end(last), leave(1))


def test_a_retry_that_gave_up_is_an_error(tmp_path: Path) -> None:
    gave_up = {"type": "auto_retry_end", "success": False, "finalError": "overloaded"}
    with pytest.raises(ConfigError, match=r"error: overloaded$"):
        _send(tmp_path, SESSION, delta("part"), gave_up)


def test_a_failed_message_that_a_retry_got_over_is_none(tmp_path: Path) -> None:
    events = _send(
        tmp_path,
        SESSION,
        *end(message(stop="error", errorMessage="overloaded")),
        {"type": "auto_retry_start", "errorMessage": "overloaded"},
        delta("ok"),
        *end(message("ok")),
        {"type": "auto_retry_end", "success": True},
    )
    assert events[-1]["response"] == "ok"


@pytest.mark.parametrize("steps", [[SESSION], [SESSION, {"type": "agent_end", "messages": []}]])
def test_a_stream_that_ends_without_a_reply_is_an_error(steps: list[Any], tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="error: omp ended without a reply"):
        _send(tmp_path, *steps)


# -- models ----------------------------------------------------------------------------------


def _model(name: str, **fields: Any) -> dict[str, Any]:
    return {"provider": "local", "id": name, "selector": f"local/{name}", "name": name, **fields}


MODELS = [
    _model("a", contextWindow=32768, reasoning=True, thinking=["low", "medium", "high", "max"]),
    _model("b", contextWindow=0, reasoning=False),
    _model("c", contextWindow="big", thinking=["low", 3, ""]),
    _model("d"),
    _model("e", thinking=[]),
]


def _shape(models: list[Any]) -> list[tuple[int | None, list[str]]]:
    assert all(isinstance(m, ModelInfo) for m in models)
    return [(m.context_window, m.reasoning_levels) for m in models]


def test_each_model_keeps_its_window_and_levels_live_and_cached(tmp_path: Path) -> None:
    program = fake_harness(tmp_path / "bin", [{"models": MODELS}], [leave(1)])
    expected: list[tuple[int | None, list[str]]] = [
        (32768, ["low", "medium", "high", "max"]),
        (None, []),
        (None, ["low"]),
        (None, DEFAULT_OMP_REASONING),
        (None, []),
    ]
    driver, cache = OmpDriver(), tmp_path / "cache"
    assert _shape(driver.list_models(str(program), cache_dir=cache).items) == expected
    assert _shape(driver.list_models(str(program), cache_dir=cache).items) == expected
    stale = driver.list_models(str(program), refresh=True, cache_dir=cache)
    assert "refresh failed" in str(stale.note)
    assert _shape(stale.items) == expected


def test_a_list_an_older_vth_cached_still_reads(tmp_path: Path) -> None:
    program = fake_harness(tmp_path / "bin", [{"models": MODELS[:1]}])
    driver, cache = OmpDriver(), tmp_path / "cache"
    driver.list_models(str(program), cache_dir=cache)
    path = cache / "models_cache.json"
    stored = json.loads(path.read_text())
    for entry in stored.values():
        entry["items"] = [{"id": "local/a", "name": "a"}]
    path.write_text(json.dumps(stored))
    listed = driver.list_models(str(program), cache_dir=cache).items
    assert _shape(listed) == [(None, DEFAULT_OMP_REASONING)]


def test_the_levels_of_one_model_are_its_own(tmp_path: Path) -> None:
    program = fake_harness(tmp_path / "bin", [{"models": MODELS}])
    driver, cache = OmpDriver(), tmp_path / "cache"

    def levels(model: str | None) -> tuple[list[str], str]:
        found = driver.reasoning_levels(str(program), model, cache_dir=cache)
        return found.items, found.source

    assert levels("local/a") == (["low", "medium", "high", "max"], "live")
    assert levels("local/b") == ([], "live")
    assert levels("another") == (DEFAULT_OMP_REASONING, "static")
    assert levels(None) == (DEFAULT_OMP_REASONING, "static")


def test_the_list_may_take_twenty_seconds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    limits: dict[str, float] = {}

    def run(argv: list[str], **options: Any) -> subprocess.CompletedProcess[str]:
        limits[argv[1]] = options["timeout"]
        return subprocess.CompletedProcess(argv, 0, json.dumps({"models": MODELS}), "")

    monkeypatch.setattr(subprocess, "run", run)
    OmpDriver().list_models("omp", cache_dir=tmp_path)
    assert limits["models"] == 20.0
