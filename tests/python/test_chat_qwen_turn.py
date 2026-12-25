"""The models, the retries and the errors of Qwen Code (Spec 29 section 2.6).

The records have the shape of ``qwen --output-format stream-json`` (0.31.0); their texts are made
up.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from tests.python.fake_harness import fake_harness, leave, stderr
from vector_trading.errors import ConfigError
from vector_trading.services.chat.drivers.base import SendRequest
from vector_trading.services.chat.drivers.qwen import DEFAULT_QWEN_MODELS, QwenDriver
from vector_trading.services.chat.harness_meta import row_meta
from vector_trading.services.chat.modelcache import (
    get_model_cache_path,
    make_cache_key,
    save_cached,
)

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake CLI is a script")

SID = {"session_id": "c-1"}
INIT = {"type": "system", "subtype": "init", **SID}
KEY = "made-up-key-value"
ADDRESS = "https://models.example.invalid/v1"


@pytest.fixture(autouse=True)
def person(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    return home


def _event(**event: Any) -> dict[str, Any]:
    return {"type": "stream_event", **SID, "event": event}


def start(index: int = 0) -> dict[str, Any]:
    return _event(
        type="content_block_start", index=index, content_block={"type": "text", "text": ""}
    )


def piece(text: Any, index: int = 0) -> dict[str, Any]:
    delta = {"type": "text_delta", "text": text}
    return _event(type="content_block_delta", index=index, delta=delta)


def whole(text: str) -> dict[str, Any]:
    message = {"role": "assistant", "content": [{"type": "text", "text": text}]}
    return {"type": "assistant", **SID, "message": message}


def retry(**data: Any) -> dict[str, Any]:
    return {"type": "system", "subtype": "retry", **SID, "data": data}


GOOD = {"type": "result", "subtype": "success", **SID, "is_error": False, "result": "x"}


def bad(message: str) -> dict[str, Any]:
    return {
        "type": "result",
        "subtype": "error_during_execution",
        **SID,
        "is_error": True,
        "usage": {"input_tokens": 0, "output_tokens": 0},
        "error": {"message": message},
    }


def _send(tmp_path: Path, *steps: Any, **fields: Any) -> list[dict[str, Any]]:
    program = fake_harness(tmp_path / "bin", list(steps))
    request = SendRequest(prompt="hi", session_id="s1", **fields)
    return list(QwenDriver().send(str(program), request))


def _deltas(events: list[dict[str, Any]]) -> list[str]:
    return [e["text"] for e in events if e["event"] == "delta"]


# -- models ----------------------------------------------------------------------------------


def settings(person: Path, value: Any) -> None:
    (person / ".qwen").mkdir(parents=True, exist_ok=True)
    raw = value if isinstance(value, bytes) else json.dumps(value).encode()
    (person / ".qwen" / "settings.json").write_bytes(raw)


def provider(*ids: Any) -> dict[str, Any]:
    entries = [
        {"id": i, "name": f"{i} at {ADDRESS}", "baseUrl": ADDRESS, "envKey": "MY_KEY"} for i in ids
    ]
    return {"modelProviders": {"openai": entries}, "env": {"MY_KEY": KEY}}


def _listed(tmp_path: Path) -> tuple[list[tuple[str, bool]], str, str]:
    """The ids with the default mark, the source and the note; the CLI must not run."""
    program = fake_harness(tmp_path / "bin", ["a line that is no model"])
    listed = QwenDriver().list_models(str(program), refresh=True, cache_dir=tmp_path / "cache")
    assert not (program.parent / "starts.jsonl").exists()
    assert not (tmp_path / "cache").exists()
    shown = json.dumps(listed.to_dict())
    assert not [w for w in (ADDRESS, KEY, "MY_KEY", "example.invalid") if w in shown]
    return [(m.id, m.is_default) for m in listed.items], listed.source, str(listed.note)


def test_the_one_model_of_the_settings_is_the_list(person: Path, tmp_path: Path) -> None:
    settings(person, {**provider("my-model"), "model": {"name": "my-model"}})
    models, source, note = _listed(tmp_path)
    assert models == [("my-model", True)]
    assert (source, note) == ("live", "from Qwen Code's settings.json")


@pytest.mark.parametrize(
    ("value", "models"),
    [
        (provider("a", "b", "a"), [("a", True), ("b", False)]),
        ({**provider("a", "b"), "model": {"name": "b"}}, [("a", False), ("b", True)]),
        ({**provider("a"), "model": {"name": "c"}}, [("c", True), ("a", False)]),
        ({"model": {"name": " c "}}, [("c", True)]),
        (
            {"modelProviders": {"x": [{"id": "a"}], "y": [{"id": "b/c:1@2"}]}},
            [("a", True), ("b/c:1@2", False)],
        ),
        (provider("a", ADDRESS, "-m", "two words", "", None, 3, ["a"], "x" * 500), [("a", True)]),
        ({"modelProviders": {"x": "y", "z": [3, None, {"id": "a"}]}}, [("a", True)]),
        (b"\xef\xbb\xbf" + b'{"model":\r\n {"name": "a"}}\r\n', [("a", True)]),
        (
            b'{\n // mine, "x"\n "model": /* two\n lines */ {"name": "a"},\n'
            b' "env": {"X": "https://h//* no comment"}}',
            [("a", True)],
        ),
    ],
    ids=[
        "first-is-default",
        "chosen",
        "chosen-not-listed",
        "only-chosen",
        "two-providers",
        "no-ids",
        "odd-entries",
        "bom-and-crlf",
        "comments",
    ],
)
def test_the_models_of_the_settings(
    value: Any, models: list[tuple[str, bool]], person: Path, tmp_path: Path
) -> None:
    settings(person, value)
    assert _listed(tmp_path)[:2] == (models, "live")
    default = next(model for model, is_default in models if is_default)
    assert QwenDriver().default_model == default


@pytest.mark.parametrize(
    ("value", "why"),
    [
        (None, "names no model"),
        ({}, "names no model"),
        ({"model": "a", "modelProviders": ["b"]}, "names no model"),
        (b"{", "cannot be read"),
        (b"[]", "cannot be read"),
        (b"\xff\xfe{}", "cannot be read"),
        (b"[" * 200_000, "cannot be read"),
    ],
)
def test_settings_without_a_model_give_the_built_in_list(
    value: Any, why: str, person: Path, tmp_path: Path
) -> None:
    if value is not None:
        settings(person, value)
    models, source, note = _listed(tmp_path)
    assert models == [(m.id, m.is_default) for m in DEFAULT_QWEN_MODELS]
    assert source == "static"
    assert why in note
    assert "falling back to static list" in note


def test_a_list_an_older_vth_cached_is_not_used(person: Path, tmp_path: Path) -> None:
    settings(person, {"model": {"name": "mine"}})
    program = fake_harness(tmp_path / "bin", [])
    chat = tmp_path / "vt" / "chat"
    key = make_cache_key("qwen", str(program), "1.0.0", kind="models")
    save_cached(get_model_cache_path(chat), key, [{"id": "Sure,", "name": "I can help"}])
    listed = QwenDriver().list_models(str(program), cache_dir=chat)
    assert [m.id for m in listed.items] == ["mine"]
    row = row_meta(QwenDriver(), "ready", str(program), "1.0.0", None, None, tmp_path / "vt")
    assert [m["id"] for m in row["models"]] == ["mine"]


def test_a_turn_without_a_model_takes_the_one_of_the_settings(person: Path, tmp_path: Path) -> None:
    settings(person, {"model": {"name": "mine"}})
    _send(tmp_path, INIT, piece("ok"), GOOD)
    argv = json.loads((tmp_path / "bin" / "starts.jsonl").read_text())["argv"]
    assert argv[argv.index("--model") + 1] == "mine"


# -- reasoning -------------------------------------------------------------------------------


def test_a_reasoning_level_is_refused_before_qwen_starts(tmp_path: Path) -> None:
    with pytest.raises(ConfigError) as caught:
        _send(tmp_path, INIT, GOOD, reasoning="high")
    assert str(caught.value) == (
        "Harness 'qwen' error: Qwen Code has no reasoning level; remove it from this chat"
    )
    assert not (tmp_path / "bin" / "starts.jsonl").exists()


# -- retries ---------------------------------------------------------------------------------


def test_the_first_retry_is_one_notice_before_the_reply(tmp_path: Path) -> None:
    again = [retry(reason="retry", attempt=n, maxRetries=7, delayMs=1500) for n in (2, 3)]
    events = _send(tmp_path, INIT, *again, start(), piece("ok"), GOOD)
    assert [e["event"] for e in events] == ["notice", "delta", "result"]
    assert events[0]["key"] == "retry"
    assert events[0]["message"] == ("Qwen Code got no answer and is trying again (attempt 2 of 7)")


@pytest.mark.parametrize(
    "record",
    [
        retry(),
        retry(attempt="2", maxRetries=7),
        retry(attempt=2),
        retry(attempt=-1, maxRetries=True),
        {"type": "system", "subtype": "retry", "data": ["x"]},
        {"type": "system", "subtype": "retry"},
    ],
)
def test_a_retry_with_missing_fields_is_a_notice_too(
    record: dict[str, Any], tmp_path: Path
) -> None:
    notice = _send(tmp_path, INIT, record, piece("ok"), GOOD)[0]
    assert notice["message"] == "Qwen Code got no answer and is trying again"


# -- errors sent as text ---------------------------------------------------------------------

ERROR = "[API Error: 401 made-up refusal]"


def test_a_refused_key_gives_one_error_and_no_reply(tmp_path: Path) -> None:
    """The nine records of a turn with a wrong key."""
    program = fake_harness(
        tmp_path,
        [
            INIT,
            _event(type="goal_state"),
            _event(type="message_start", message={"role": "assistant"}),
            start(),
            piece(ERROR),
            _event(type="content_block_stop", index=0),
            whole(ERROR),
            _event(type="message_stop"),
            bad(ERROR),
            leave(1),
        ],
    )
    events: list[dict[str, Any]] = []
    with pytest.raises(ConfigError) as caught:
        events.extend(QwenDriver().send(str(program), SendRequest(prompt="hi", session_id="s")))
    assert events == []
    assert str(caught.value) == f"Harness 'qwen' exited with code 1: {ERROR}"


@pytest.mark.parametrize(
    "pieces",
    [["[", "API", " Error", ": 401]"], ["\n", " [API Error:", " 401]"], ["[API Error: 4", "01]"]],
)
def test_an_error_in_pieces_is_no_reply(pieces: list[str], tmp_path: Path) -> None:
    program = fake_harness(tmp_path, [INIT, start(), *map(piece, pieces), bad(ERROR)])
    stream = QwenDriver().send(str(program), SendRequest(prompt="hi", session_id="s"))
    with pytest.raises(ConfigError, match="401 made-up refusal"):
        next(stream)


def test_an_error_after_some_text_keeps_the_text_only(tmp_path: Path) -> None:
    steps = [INIT, start(), piece("I look"), start(1), piece(ERROR, 1), bad(ERROR)]
    program = fake_harness(tmp_path, steps)
    stream = QwenDriver().send(str(program), SendRequest(prompt="hi", session_id="s"))
    assert next(stream) == {"event": "delta", "text": "I look"}
    with pytest.raises(ConfigError, match="401 made-up refusal"):
        next(stream)


@pytest.mark.parametrize(
    ("pieces", "deltas"),
    [
        (["The text [API Error: 401] means"], ["The text [API Error: 401] means"]),
        (["Look: ", "[API Error: 401]"], ["Look: ", "[API Error: 401]"]),
        (["[", "x] a list"], ["[x] a list"]),
        (["[API", " docs](a)", " here"], ["[API docs](a)", " here"]),
        (["  ", "ok"], ["  ok"]),
        (["["], ["["]),
        ([""], ["x"]),
    ],
)
def test_a_reply_that_only_contains_the_words_streams(
    pieces: list[str], deltas: list[str], tmp_path: Path
) -> None:
    events = _send(tmp_path, INIT, start(), *map(piece, pieces), whole("".join(pieces)), GOOD)
    assert _deltas(events) == deltas
    assert events[-1]["response"] == "".join(deltas)


def test_a_reply_that_begins_like_an_error_is_sent_when_the_turn_ended_well(tmp_path: Path) -> None:
    text = "[API Error: 401] is what a wrong key gives."
    steps = [start(), piece(text[:20]), piece(text[20:]), start(1), piece("More.", 1), whole(text)]
    events = _send(tmp_path, INIT, *steps, GOOD)
    assert events[-1]["response"] == f"{text}More."
    assert "".join(_deltas(events)) == f"{text}More."


def test_the_error_of_an_attempt_that_was_tried_again_is_dropped(tmp_path: Path) -> None:
    events = _send(tmp_path, INIT, start(), piece(ERROR), retry(), start(), piece("ok"), GOOD)
    assert _deltas(events) == ["ok"]


@pytest.mark.parametrize("sent", [piece(ERROR), whole(ERROR)], ids=["pieces", "whole"])
def test_an_error_without_a_result_is_an_error(sent: dict[str, Any], tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="401 made-up refusal"):
        _send(tmp_path, INIT, start(), sent)


def test_a_reply_without_a_result_is_kept(tmp_path: Path) -> None:
    assert (
        _send(tmp_path, INIT, start(), piece("ok"), start(1), piece("["))[-1]["response"] == "ok["
    )
    assert _send(tmp_path / "whole", INIT, whole("ok"))[-1]["response"] == "ok"


@pytest.mark.parametrize("steps", [[INIT], [INIT, whole("")], [INIT, piece(None), {"type": 3}]])
def test_a_stream_that_ends_without_a_reply_is_an_error(steps: list[Any], tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="failed: Qwen Code ended without a reply"):
        _send(tmp_path, *steps)


def test_a_secret_in_an_error_text_is_masked(tmp_path: Path) -> None:
    key = "sk" + "-" + "b" * 30
    with pytest.raises(ConfigError) as caught:
        _send(tmp_path, INIT, piece(f"[API Error: 401 bad key {key}]"), stderr("log"), leave(1))
    assert key not in str(caught.value)
    assert "[redacted]" in str(caught.value)
