"""A harness plugin lists the models, and runs a turn on the person's own provider, as the drivers of
the core do: the same program, the same output, the saved answer (Spec 29 section 10).

The answers are those of ``tests/fixtures/harness/``, recorded from the drivers. Each class here
says only what its cases need; a whole one is in the package of its harness.
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest
from harness_answers import LISTED, OUTCOME, answer, listed, names, saved

from vector_trading.services.chat.harness_contract import (
    Answer,
    ChatHarness,
    Conversation,
    End,
    Event,
    Failure,
    Model,
    Settings,
    Start,
    Text,
    Turn,
    Usage,
    contract_problems,
)
from vector_trading.services.chat.harness_driver import PluginDriver

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake harness is a script")


class Listed(ChatHarness):
    """What the classes share: no case here runs a turn of theirs, but one of opencode."""

    def start(self, turn: Turn) -> Start:
        return Start([turn.message])

    def reader(self, turn: Turn) -> Any:
        raise NotImplementedError


class Codex(Listed):
    name, display_name, programs = "codex", "Codex", ("codex",)
    models_words = ("debug", "models")
    home_variable = "CODEX_HOME"
    settings = Settings(".codex", "config.toml", ("model",), ("model",))
    models_file = Settings(
        ".codex",
        "models_cache.json",
        (
            "models.*.slug", "models.*.display_name", "models.*.description",
            "models.*.visibility", "models.*.context_window",
            "models.*.supported_reasoning_levels.*.effort",
        ),
        ("models.*.slug",),
    )  # fmt: skip
    default_model = "gpt-6.1-sol"
    efforts = ("low", "medium", "high", "xhigh", "max", "ultra")

    def models_of(self, settings: Mapping[str, Any]) -> tuple[str | None, Sequence[Model]]:
        return settings.get("model") or self.default_model, ()

    def parse_models(self, output: str) -> Sequence[Model]:
        found = []
        for m in json.loads(output)["models"]:
            if m.get("visibility") != "hide":
                levels = tuple(level["effort"] for level in m.get("supported_reasoning_levels", ()))
                name, about = m.get("display_name", ""), m.get("description", "")
                window = m.get("context_window")
                found.append(Model(m["slug"], name, about, levels or None, window))
        return found


class Pi(Listed):
    name, display_name, programs = "pi", "pi", ("pi",)
    models_words = ("--offline", "--list-models")
    efforts = ("off", "minimal", "low", "medium", "high", "xhigh", "max")
    sentences = ("No models available. Sign pi in on this PC: pi auth login <provider>",)

    def no_models(self, output: str, errors: str) -> Failure | None:
        out = "No models available." in output
        return Failure(sentence=self.sentences[0]) if out else None

    def parse_models(self, output: str) -> Sequence[Model]:
        head, *rows = output.splitlines()
        if "thinking" not in head.split():
            return ()
        found = []
        for provider, model, context, most, thinking, _ in map(str.split, rows):
            about = f"{provider}, context {context}, max output {most}"
            levels = self.efforts if thinking == "yes" else ()
            found.append(Model(f"{provider}/{model}", model, about, levels))
        return found


class Grok(Listed):
    name, display_name, programs = "grok", "Grok Build", ("grok",)
    models_words = ("models",)
    efforts = ("none", "minimal", "low", "medium", "high", "xhigh", "max")
    lists_efforts = False

    def parse_models(self, output: str) -> Sequence[Model]:
        rows = re.findall(r"^\s*[-*]\s+(\S+)(\s+\(default\))?", output, re.MULTILINE)
        named = re.search(r"^Default model:\s*(\S+)", output, re.MULTILINE)
        default = named[1] if named else None
        return [Model(name, is_default=bool(mark) or name == default) for name, mark in rows]


class Omp(Listed):
    name, display_name, programs = "omp", "oh-my-pi", ("omp",)
    models_words = ("models", "--json")
    models_limit = 20
    default_model = "gemini-2.5-flash"
    efforts = ("off", "minimal", "low", "medium", "high", "xhigh", "max", "auto")

    def parse_models(self, output: str) -> Sequence[Model]:
        return [
            Model(m["selector"], efforts=self._levels(m), context_window=m.get("contextWindow"))
            for m in json.loads(output)["models"]
        ]

    def _levels(self, model: Mapping[str, Any]) -> tuple[str, ...] | None:
        """Those it names; none when it does not think; ``None`` when it does not say."""
        if model.get("reasoning") is False:
            return ()
        named = model.get("thinking")
        return tuple(named) if isinstance(named, list) else None


class Devin(Listed):
    name, display_name, programs = "devin", "Devin", ("devin",)
    models_words = ("models", "list", "--format", "json")
    default_model = "claude-sonnet-4"
    lists_efforts = False

    def parse_models(self, output: str) -> Sequence[Model]:
        return [Model(m["model_uid"], m.get("label", "")) for m in json.loads(output)]


class Qwen(Listed):
    name, display_name, programs = "qwen", "Qwen Code", ("qwen",)
    _names = ("model.name", "modelProviders.*.*.id")
    settings = Settings(".qwen", "settings.json", _names, _names)
    default_model = "coder-model"

    def models_of(self, settings: Mapping[str, Any]) -> tuple[str | None, Sequence[Model]]:
        mine, listed = settings.get("model.name"), settings.get("modelProviders.*.*.id", [])
        if mine and mine not in listed:
            listed = [mine, *listed]
        return mine or next(iter(listed), None), list(map(Model, listed))


class _Records:
    def __init__(self, provider: str | None) -> None:
        self._provider, self._id = provider, None

    def line(self, text: str) -> Iterator[Event]:
        record = json.loads(text)
        self._id = record["sessionID"]
        if record["type"] == "text":
            yield Text(record["part"]["text"])
        elif record["type"] == "step_finish":
            tokens = record["part"]["tokens"]
            yield Usage(
                {
                    "input_tokens": tokens["input"],
                    "output_tokens": tokens["output"],
                    "reasoning_tokens": tokens["reasoning"],
                    "cache_read_tokens": tokens["cache"]["read"],
                    "cache_write_tokens": tokens["cache"]["write"],
                    "cost": record["part"]["cost"],
                }
            )
        elif record["type"] == "retry" and self._provider:
            why = record["error"]["type"]
            told = f"the provider '{self._provider}' did not answer at its base URL ({why})"
            yield End(Failure("failed", told))

    def end(self, code: int, errors: str) -> Answer | Failure:
        return Answer(conversation=self._id) if code == 0 else Failure("exit", errors)


class OpenCode(ChatHarness):
    name, display_name, programs = "opencode", "opencode", ("opencode",)
    models_words = ("models",)
    default_model = "opencode/big-pickle"
    live_default = accepts_provider = True
    environment = ("OPENCODE_CONFIG_CONTENT",)
    efforts = ("low", "medium", "high")
    lists_efforts = False

    def prefers_model(self, model: str) -> bool:
        return model.startswith("opencode/")

    def parse_models(self, output: str) -> Sequence[Model]:
        return list(map(Model, output.split()))

    def start(self, turn: Turn) -> Start:
        words, environment = ["run", "--format", "json"], {}
        model = turn.model or turn.default_model
        if turn.provider is not None:
            words.append("--standalone")
            environment["OPENCODE_CONFIG_CONTENT"] = self._config(turn, model.partition("/")[2])
        words += ["--model", f"{model}#{turn.effort}" if turn.effort else model]
        return Start([*words, "--", turn.message], environment)

    def _config(self, turn: Turn, model: str) -> str:
        own = turn.provider
        assert own is not None
        options = {"baseURL": own.base_url}
        if own.key_variable:
            options["apiKey"] = f"{{env:{own.key_variable}}}"
        block = {
            "npm": "@ai-sdk/openai-compatible", "name": own.name, "options": options,
            "models": {model: {"name": model}},
        }  # fmt: skip
        return json.dumps({"provider": {own.name: block}}, sort_keys=True)

    def reader(self, turn: Turn) -> _Records:
        return _Records(turn.provider and turn.provider.name)


CLASSES = {cls.name: cls for cls in (Codex, Pi, Grok, Omp, Devin, Qwen, OpenCode)}
LISTS = [(name, case) for name in CLASSES for case in saved(name)["lists"]]


def test_each_small_class_keeps_the_contract() -> None:
    assert {name: contract_problems(cls) for name, cls in CLASSES.items()} == {
        name: [] for name in CLASSES
    }


@pytest.mark.parametrize(("name", "case"), LISTS, ids=[f"{n}-{c['name']}" for n, c in LISTS])
def test_a_plugin_lists_the_models_that_the_driver_lists(
    name: str, case: dict[str, Any], tmp_path: Path
) -> None:
    got, note = listed(PluginDriver(CLASSES[name]), case, tmp_path)
    # The fixed list of a harness is in its package, so these small classes have none.
    names = LISTED if case["source"] == "live" else ("words", "environment", "source", "efforts")
    assert {key: got[key] for key in names} == {key: case[key] for key in names}
    assert case.get("says", "") in note


PROVIDER_TURNS = [turn for turn in saved("opencode")["turns"] if turn["turn"].get("provider")]


@pytest.mark.parametrize("turn", PROVIDER_TURNS, ids=[turn["name"] for turn in PROVIDER_TURNS])
def test_a_turn_of_a_chat_with_an_own_provider_is_that_of_the_driver(
    turn: dict[str, Any], tmp_path: Path
) -> None:
    """Five of them run on a model of the provider, and ``custom-provider-not-used`` on another."""
    assert answer(PluginDriver(OpenCode), turn, tmp_path) == {key: turn[key] for key in OUTCOME}


def test_the_saved_turns_have_both_sides_of_the_key() -> None:
    held = {t["name"]: "VT_PROVIDER_API_KEY" in t["environment"] for t in PROVIDER_TURNS}
    assert held.pop("custom-provider-not-used") is False
    assert held.pop("custom-provider-without-a-key") is False
    assert len(held) == 4 and all(held.values()), held


# ------------------------------------------------------------------ whose conversation goes on

#: The programs that can go on with a turn that was cut off: their id is told while it runs.
EARLY = {"codex", "omp", "qwen"}


def test_the_drivers_tell_the_conversation_of_a_turn_that_has_no_answer_only_for_three() -> None:
    told = {name for name in names() for turn in saved(name)["turns"] if turn["opened"]}
    assert told == EARLY
    failed = {name for name in EARLY for t in saved(name)["turns"] if t["failure"] and t["opened"]}
    assert failed == EARLY, "each has a saved turn that failed and told it"


@pytest.mark.parametrize("name", names())
@pytest.mark.parametrize("how", ["answers", "fails", "is stopped"])
def test_the_chat_goes_on_with_the_conversation_that_the_program_knows(
    name: str, how: str, tmp_path: Path
) -> None:
    """A chat on ``c-old``; its program begins ``c-new`` and then answers, fails or is stopped."""
    early = name in EARLY

    class Reads:
        def line(self, text: str) -> Iterator[Event]:
            if early:
                yield Conversation(text)
            if how == "is stopped":
                yield End(Failure("stopped"))

        def end(self, code: int, errors: str) -> Answer | Failure:
            return Failure("exit") if code else Answer(conversation=None if early else "c-new")

    body = {
        "name": name, "display_name": name, "programs": (name,),
        "start": lambda self, turn: Start([turn.message]), "reader": lambda self, turn: Reads(),
    }  # fmt: skip
    turn = {"turn": {"message": "hi", "conversation_id": "c-old"}, "output": ["c-new"]}
    turn["exit_code"] = 1 if how == "fails" else 0
    got = answer(PluginDriver(type("Goes", (ChatHarness,), body)), turn, tmp_path)
    ended = [event["conversation_id"] for event in got["events"] if event["event"] == "result"]
    # The chat keeps the last id it was told: while the turn ran, or with its answer.
    kept = [*got["opened"], *ended]
    assert kept == {
        (True, "answers"): ["c-new", "c-new"],
        (False, "answers"): ["c-new"],
        (True, "fails"): ["c-new"],
        (True, "is stopped"): ["c-new"],
    }.get((early, how), [])
    assert (got["failure"] is None) == (how == "answers")
