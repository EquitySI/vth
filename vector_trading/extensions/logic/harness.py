"""The rules of a chat harness package (Spec 43 section 5.8): PKG-HAR-R1, PKG-HAR-R2 and PKG-HAR-R3.

The package's code runs in a child process, which plays turns through the core's own
``Translation``. This side draws the turns and what the program prints: the saved output of the
package (``tests/harness_answers.json``), cut, repeated, mixed with foreign lines and with other
values in its records. No program is started, and the package needs none.

Like ``lint_harness`` this is a review gate, not isolation.
"""

from __future__ import annotations

import json
import random
import tomllib
from collections.abc import Mapping, Sequence
from contextlib import suppress
from pathlib import Path
from typing import Any, Final

from vector_trading.extensions.logic import process
from vector_trading.extensions.logic.process import Ended, Process, Silent, Source
from vector_trading.extensions.logic.report import BROKEN, NOT_PROVED, Finding, Report, clean

__all__ = ["ANSWERS_FILE", "GROUP", "RULES", "check", "not_stated", "saved_turns"]

PURE: Final = "PKG-HAR-R1"
ENDS: Final = "PKG-HAR-R2"
STATED: Final = "PKG-HAR-R3"
RULES: Final = (PURE, ENDS, STATED)

GROUP: Final = "vector_trading.harnesses"
#: The saved answers of a package, below the folder of its ``pyproject.toml``.
ANSWERS_FILE: Final = "tests/harness_answers.json"

Document = dict[str, Any]

_MESSAGES = ("hello", "-p", "--help", "two\nlines", "Giá đóng cửa — xong", "'; ls #", "x" * 500)
_WORDS = ("--fast", "a b", "-c", "é")
#: Lines that no harness prints on purpose, or that one prints beside its records.
_FOREIGN: Sequence[str] = (
    "", " ", "{", "}", "null", "[]", "{}", "1", "NaN", '"text"', "Warning: old", "\ufeff{}",
    "\x1b[31mred\x1b[0m", "\ufffd", '{"type": null}', '{"type": "error"}', '{"type": "result"}',
    '{"type": {"a": 1}}', "[" * 5000, "9" * 5000, '{"type": "end", "error": []}', "\r",
)  # fmt: skip
_OTHER: Sequence[Any] = (
    None, 0, -1, 1.5, True, "", "other", [], [None], {}, {"type": "x"}, "\ud800",
)  # fmt: skip


# ---------------------------------------------------------------------- PKG-HAR-R3


def _listed(table: Mapping[str, Any], name: str) -> set[str]:
    value = table.get(name)
    return {str(item) for item in value} if isinstance(value, list) else set()


def not_stated(asks: Mapping[str, Any], table: Mapping[str, Any]) -> list[str]:
    """What a class asks for that ``[tool.vth.harness]`` does not state: a program, a variable, a
    file or a field of it. Empty when the manifest states all of it."""
    found = [
        f"the {what} {item!r}"
        for name, what in (("programs", "program"), ("environment", "variable"))
        for item in sorted(_listed(asks, name) - _listed(table, name))
    ]
    for name in ("settings", "models_file"):
        file, stated = asks.get(name), table.get(name)
        if file is None:
            continue
        what, stated = name.replace("_file", ""), stated if isinstance(stated, Mapping) else {}
        if any(file[part] != stated.get(part) for part in ("folder", "file")):
            found.append(f"the {what} file {file['folder']}/{file['file']}")
            continue
        fields = sorted(_listed(file, "fields") - _listed(stated, "fields"))
        found += [f"the {what} field {item!r}" for item in fields]
    return found


def _table(file: Path) -> Mapping[str, Any]:
    tool = tomllib.loads(file.read_text("utf-8")).get("tool", {})
    table = tool.get("vth", {}).get("harness", {})
    return table if isinstance(table, Mapping) else {}


# ---------------------------------------------------------------------- the turns


def saved_turns(folder: Path) -> list[Document]:
    """The turns of the package's saved answers; ``ValueError`` when the file is not one."""
    file = folder / ANSWERS_FILE
    if not file.is_file():
        return []
    document = json.loads(file.read_text("utf-8"))
    turns = document.get("turns") if isinstance(document, dict) else None
    if not isinstance(turns, list) or not all(isinstance(turn, dict) for turn in turns):
        raise ValueError(f"{ANSWERS_FILE} has no list of turns")
    return turns


def _changed(rng: random.Random, value: Any) -> Any:
    """``value`` with one part of it replaced by something of another form."""
    if isinstance(value, dict) and value and rng.random() < 0.8:
        name = rng.choice(list(value))
        return {**value, name: _changed(rng, value[name])}
    if isinstance(value, list) and value and rng.random() < 0.8:
        at = rng.randrange(len(value))
        return [*value[:at], _changed(rng, value[at]), *value[at + 1 :]]
    return rng.choice(_OTHER)


def _written(line: Any) -> str:
    return line if isinstance(line, str) else json.dumps(line)


def _lines(rng: random.Random, turns: Sequence[Document]) -> list[str]:
    """Saved output with up to four faults, as lines."""
    output = list(rng.choice(turns).get("output") or ()) if turns else []
    for _ in range(rng.randrange(5)):
        at = rng.randrange(len(output) + 1)
        kind = rng.randrange(6)
        if kind == 0:
            output.insert(at, rng.choice(_FOREIGN))
        elif at == len(output):
            continue
        elif kind == 1:
            output.insert(rng.randrange(len(output) + 1), output[at])
        elif kind == 2:
            output[at] = _changed(rng, output[at])
        elif kind == 3:  # the program was cut off in the middle of a record
            text = _written(output[at])
            output[at:] = [text[: rng.randrange(len(text) + 1)]]
        elif kind == 4:
            text = _written(output[at])
            cut = rng.randrange(len(text) + 1)
            output[at : at + 1] = [text[:cut], text[cut:]]
        else:
            del output[at]
    return [part for line in output for part in _written(line).split("\n")]


def _turn(rng: random.Random, about: Mapping[str, Any], saved: Sequence[Document]) -> Document:
    models = [None, "made-up/model", *about["models"]]
    turn: Document = {
        "message": rng.choice(_MESSAGES),
        "model": rng.choice(models),
        "effort": rng.choice([None, *about["efforts"]]),
        "conversation_id": rng.choice([None, "c-1"]),
        "files": rng.choice([[], ["/tmp/a b.png"]]),  # noqa: S108 - a name, no file
        "extra_words": rng.sample(_WORDS, rng.randrange(3)),
        "thread_usage": rng.choice([None, {"input_tokens": 1}]),
    }
    if about["provider"] and rng.random() < 0.3:
        key = rng.choice([None, "VT_PROVIDER_API_KEY"])
        turn["provider"] = {
            "name": "own", "base_url": "https://llm.example.com/v1", "key_variable": key,
        }  # fmt: skip
        turn["model"] = "own/model"
    errors = "\n".join(_written(line) for line in (rng.choice(saved).get("errors") or ()))
    return {
        "turn": turn,
        "lines": _lines(rng, saved),
        "code": rng.choice([0, 0, 1, -15]),
        "errors": rng.choice(["", errors, "\x1b[31mbad\n", "Warning: x"]),
    }


# ---------------------------------------------------------------------- one package


class _Harness:
    """One harness of the package: what it was asked, what it said and what that broke."""

    def __init__(self, source: Source, about: Mapping[str, Any]) -> None:
        self._source, self._about = source, about
        self.findings: dict[str, Finding] = {}

    def found(self, rule: str, call: str, message: str, state: str = BROKEN) -> None:
        """The first finding of a rule is kept; one that is only not proved never hides a break."""
        kept = self.findings.get(rule)
        if kept is not None and (kept.state == BROKEN or state != BROKEN):
            return
        path, line = self._about["where"].get(call, ("", 0))
        with suppress(ValueError):
            path = str(Path(path).relative_to(self._source.folder.resolve()))
        text = f"'{clean(self._source.name, 64)}' {message}"
        self.findings[rule] = Finding(rule, path or "?", int(line), text, state)

    def play(self, first: Process, second: Process, rng: random.Random, count: int) -> None:
        saved = saved_turns(self._source.folder)
        if not saved:
            self.found(ENDS, "reader", f"has no saved output ({ANSWERS_FILE})", NOT_PROVED)
            saved = [{}]
        answers: list[tuple[str, Document]] = []
        for _ in range(count):
            request = json.dumps(_turn(rng, self._about, saved))
            answer = first.ask(request)
            answers.append((request, answer))
            if "fault" in answer:
                call, said = answer["fault"]
                rule = STATED if "does not declare" in said and call == "start" else ENDS
                self.found(rule, call, f"{said}, for {request}")
        for request, answer in reversed(answers):
            repeated = second.ask(request)
            # The order of the variables and of the fields counts too: the same bytes.
            if json.dumps(answer) != json.dumps(repeated):
                call = "start" if answer.get("words") != repeated.get("words") else "reader"
                shown = f"{json.dumps(answer)} and then {json.dumps(repeated)}"
                self.found(PURE, call, f"gave in two fresh processes {shown} for {request}")
                return


def _judge(source: Source, count: int, seed: int) -> list[Finding]:
    rng = random.Random(f"{seed} {source.name}")  # noqa: S311 - a repeatable test, no secret
    first_seed = rng.randint(1, 2**31)
    file = source.folder / "pyproject.toml"

    def unproved(message: str) -> list[Finding]:
        return [Finding(rule, str(file), 0, message, NOT_PROVED) for rule in RULES]

    child = "harness_child"
    with (
        Process(source, first_seed, child) as first,
        Process(source, first_seed + 1, child) as second,
    ):
        try:
            about, again = first.answer(process.START_LIMIT), second.answer(process.START_LIMIT)
        except Silent:
            return unproved(f"'{source.value}' was not imported in {process.START_LIMIT:g} s")
        except Ended:
            return unproved(f"'{source.value}' ended its process while it was imported")
        for said in (about, again):
            if "error" in said:
                return unproved(f"'{source.value}': {said['error']}")
        harness = _Harness(source, about)
        more = not_stated(about["asks"], _table(file))
        if more:
            harness.found(STATED, "start", f"asks for {', '.join(more)}: not in its manifest")
        try:
            harness.play(first, second, rng, count)
        except (Silent, Ended, ValueError) as error:
            why = str(error) or "ended its process, so the other turns were not asked"
            if isinstance(error, Silent):
                why = f"gave no answer within {process.ANSWER_LIMIT:g} s"
            for rule in (PURE, ENDS):
                harness.found(rule, "reader", why, NOT_PROVED)
        return list(harness.findings.values())


def check(entry: Path, *, count: int, seed: int, static: bool = False) -> Report:
    """The verdict on every harness of ``entry``, with ``count`` turns each."""
    report = Report(RULES, seed, 0 if static else count)

    def unproved(message: str) -> Report:
        report.findings = [Finding(rule, str(entry), 0, message, NOT_PROVED) for rule in RULES]
        return report

    if static:
        return unproved("--static runs no code of the package")
    try:
        sources = process.sources(entry, GROUP)
    except (OSError, ValueError, AttributeError) as error:
        return unproved(str(error))
    for source in sources:
        report.findings.extend(_judge(source, count, seed))
    return report
