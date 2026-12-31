"""A chat harness that breaks PKG-HAR-R1: it writes its options in the order of a set."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

from vector_trading.services.chat.harness_contract import (
    Answer,
    ChatHarness,
    Conversation,
    Event,
    Failure,
    Settings,
    Start,
    Text,
    Thinking,
    Tool,
    Turn,
    Usage,
    word_of,
)


class Lines:
    """Reads the records of one turn."""

    def __init__(self) -> None:
        self._error = ""

    def line(self, text: str) -> Iterator[Event]:
        """What one record means."""
        try:
            record = json.loads(text)
        except (ValueError, RecursionError):
            return
        if not isinstance(record, dict):
            return
        if isinstance(record.get("session"), str):
            yield Conversation(record["session"])
        if isinstance(record.get("thinking"), str):
            yield Thinking(record["thinking"], "t1")
        if isinstance(record.get("tool"), str):
            yield self._tool(record)
        if isinstance(record.get("text"), str):
            yield Text(record["text"])
        if isinstance(record.get("usage"), dict):
            yield Usage(record["usage"])
        if record.get("error"):
            self._error = str(record["error"])

    def _tool(self, record: dict[str, Any]) -> Tool:
        texts = [record.get(name) for name in ("name", "input", "output")]
        name, given, output = (text if isinstance(text, str) else None for text in texts)
        state = record.get("state")
        known = state if state in ("running", "done", "failed") else None
        return Tool(record["tool"], name, given, known, output)

    def end(self, code: int, errors: str) -> Answer | Failure:
        """The answer, or why there is none."""
        if self._error or code != 0:
            return Failure(detail=self._error or errors)
        return Answer()


class Harness(ChatHarness):
    name = "fixture-harness"
    display_name = "Fixture Agent"
    programs = ("fixture-agent",)
    settings = Settings(".fixture-agent", "settings.json", ("model",))
    default_model = "fixture-1"
    efforts = ("low", "high")
    environment = ("FIXTURE_AGENT_CONFIG",)

    def start(self, turn: Turn) -> Start:
        words = ["run"]
        if turn.model:
            words += ["--model", turn.model]
        if turn.effort:
            words += ["--effort", turn.effort]
        if turn.conversation_id:
            words += ["--resume", turn.conversation_id]
        words += {"--color=never", "--quiet", "--plain", "--no-pager"}
        words += [*turn.extra_words, word_of(turn.message)]
        return Start(words, {"FIXTURE_AGENT_CONFIG": "{}"})

    def reader(self, turn: Turn) -> Lines:
        return Lines()
