"""The saved answers of the harnesses (``tests/fixtures/harness/<name>.json``, Spec 29).

A file holds turns of one harness. The first half of a turn is what goes in: what the person asked
(``turn``), what the program lists when asked for its models (``models``), files of the home folder
(``home``), and what the program prints (``output``, ``errors``, ``exit_code``). The second half is
what came out, recorded from the driver: the words of the command line (``words``), the variables
added to the environment (``environment``), the work folder when it is not that of the caller
(``folder``), the conversation ids that were told while the turn ran (``opened``), and the
``events``, with the ``failure`` that ended them.

A file may also hold ``lists``: what the harness shows as its models. In goes what the program
prints when it is asked for them (``models``, ``errors``, ``exit_code``), files of the home folder
(``home``), the settings folder of ``--harness-home`` (``harness_home``) and the models whose
efforts are asked (``efforts_of``; ``null`` is no model). Out come the ``words`` and the
``environment`` of that program, the ``source``, the ``items`` and the ``efforts``. ``says`` is
written by hand: a piece of text that the note of a plugin's list must have, in the words of vth
or of the plugin (Spec 29 section 10.8). A driver has its own words there.

Every line is made up. Three things are written as a name in braces, because they differ from one
run to the next: ``{home}`` and ``{files}`` are scratch folders and ``{key}`` is the provider's
key. A measured time (``duration_seconds``) is left out.

``answer`` plays one turn against a driver in a scratch home, with a program that prints the saved
lines, and returns the second half; ``listed`` does so for one list. ``python
tests/python/harness_answers.py`` writes the second half of the turns and lists that have none; it
never changes one that is there.
"""

from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest import mock

from vector_trading.errors import CancelledError, ConfigError
from vector_trading.services.chat.drivers.base import ProviderEndpoint, SendRequest

__all__ = [
    "ANSWERS",
    "KEY",
    "LISTED",
    "OUTCOME",
    "SCHEMA",
    "answer",
    "listed",
    "names",
    "program",
    "saved",
]

ANSWERS = Path(__file__).resolve().parents[1] / "fixtures" / "harness"
SCHEMA = "vt.harness.answers.v1"
#: The made-up key of the custom provider. It is no key of any service.
KEY = "made-up-provider-key-0123456789"
#: The fields of a turn that are recorded.
OUTCOME = ("words", "environment", "folder", "opened", "events", "failure")
#: The fields of a list that are recorded.
LISTED = ("words", "environment", "source", "items", "efforts")

_PROGRAM = """#!{python} -IS
import json, os, sys
here = os.path.dirname(os.path.abspath(__file__))
plan = json.load(open(os.path.join(here, "plan.json"), encoding="utf-8"))
if plan["is_list"] and sys.argv[1:] == ["--version"]:
    print("1.2.3")
    sys.exit(0)
if not plan["is_list"] and sys.argv[1:] == ["models"]:
    sys.stdout.write(plan["models"])
    sys.exit(0 if plan["models"] else 1)
with open(os.path.join(here, "start.json"), "w", encoding="utf-8") as out:
    json.dump({{"argv": sys.argv[1:], "env": dict(os.environ), "cwd": os.getcwd()}}, out)
sys.stderr.write(plan["errors"])
sys.stderr.flush()
sys.stdout.buffer.write(plan["output"].encode("utf-8"))
sys.stdout.buffer.flush()
sys.exit(plan["exit_code"])
"""


def names() -> list[str]:
    return sorted(path.stem for path in ANSWERS.glob("*.json"))


def saved(name: str) -> dict[str, Any]:
    document: dict[str, Any] = json.loads((ANSWERS / f"{name}.json").read_text(encoding="utf-8"))
    return document


def _text(lines: list[Any], end: str = "\n") -> str:
    """The lines as the program prints them: a record as JSON, a string as it is."""
    shown = [line if isinstance(line, str) else json.dumps(line) for line in lines]
    return "\n".join(shown) + (end if shown else "")


def program(folder: Path, turn: dict[str, Any], is_list: bool = False) -> Path:
    """The program that plays ``turn``, or prints a saved list; it writes how it was started to
    ``start.json``."""
    folder.mkdir(parents=True, exist_ok=True)
    plan = {
        "is_list": is_list,
        "models": _text(turn.get("models", [])),
        "output": _text(
            turn.get("models" if is_list else "output", []), turn.get("last_line_end", "\n")
        ).replace("{key}", KEY),
        "errors": _text(turn.get("errors", [])).replace("{key}", KEY),
        "exit_code": turn.get("exit_code", 0),
    }
    (folder / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    path = folder / "program"
    path.write_text(_PROGRAM.format(python=sys.executable), encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


def _request(turn: dict[str, Any], files: Path, opened: list[str]) -> SendRequest:
    asked = turn["turn"]
    provider = asked.get("provider")
    return SendRequest(
        prompt=asked["message"],
        session_id="s_1",
        model=asked.get("model"),
        reasoning=asked.get("effort"),
        conversation_id=asked.get("conversation_id"),
        extra_args=list(asked.get("extra_words", [])),
        files=[files / name for name in asked.get("files", [])],
        provider=ProviderEndpoint(
            provider["name"], provider["base_url"], KEY if provider["key"] else None
        )
        if provider
        else None,
        on_conversation=opened.append,
        thread_usage=asked.get("thread_usage"),
    )


def _named(value: Any, folders: dict[str, str]) -> Any:
    """``value`` with the scratch folders and the key written as names."""
    if isinstance(value, str):
        for text, name in folders.items():
            value = value.replace(text, name)
        return value
    if isinstance(value, dict):
        return {key: _named(item, folders) for key, item in value.items()}
    if isinstance(value, list):
        return [_named(item, folders) for item in value]
    return value


def _events(stream: Iterator[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, str] | None]:
    events: list[dict[str, Any]] = []
    try:
        for event in stream:
            events.append({k: v for k, v in event.items() if k != "duration_seconds"})
    except (ConfigError, CancelledError) as error:
        return events, {"error": type(error).__name__, "message": str(error)}
    return events, None


def _home(case: dict[str, Any], scratch: Path) -> tuple[Path, dict[str, str]]:
    """The scratch home with the files of ``case``, and the variables of the person who has it."""
    home = scratch / "home"
    home.mkdir(parents=True)
    for rel, text in case.get("home", {}).items():
        (home / rel).parent.mkdir(parents=True, exist_ok=True)
        (home / rel).write_text(text, encoding="utf-8")
    path = os.environ.get("PATH", os.defpath)
    return home, {"PATH": path, "HOME": str(home), "LC_ALL": "C.UTF-8"}


def _start(bin_: Path, plain: dict[str, str]) -> tuple[dict[str, Any] | None, dict[str, str]]:
    """How the program was started, if it was, and the variables that were added for it."""
    file = bin_ / "start.json"
    start = json.loads(file.read_text(encoding="utf-8")) if file.exists() else None
    return start, {k: v for k, v in start["env"].items() if k not in plain} if start else {}


def answer(driver: Any, turn: dict[str, Any], scratch: Path) -> dict[str, Any]:
    """What ``driver`` makes of ``turn``: the fields of ``OUTCOME``."""
    files, bin_ = scratch / "files", scratch / "bin"
    home, plain = _home(turn, scratch)
    files.mkdir()
    for name in turn["turn"].get("files", []):
        (files / name).write_bytes(b"made up")
    path = program(bin_, turn)
    opened: list[str] = []
    with mock.patch.dict(os.environ, plain, clear=True):
        events, failure = _events(driver.send(str(path), _request(turn, files, opened)))
    start, added = _start(bin_, plain)
    folder = start["cwd"] if start and start["cwd"] != os.getcwd() else None
    folders = {str(home): "{home}", str(files): "{files}", KEY: "{key}"}
    outcome = {
        "words": start["argv"] if start else None,
        "environment": added,
        "folder": folder,
        "opened": opened,
        "events": events,
        "failure": failure,
    }
    named: dict[str, Any] = _named(outcome, folders)
    return named


def listed(driver: Any, case: dict[str, Any], scratch: Path) -> tuple[dict[str, Any], str]:
    """What ``driver`` lists for ``case``, the fields of ``LISTED``, and the note of the list."""
    home, plain = _home(case, scratch)
    path, kept = program(scratch / "bin", case, is_list=True), scratch / "kept"
    with mock.patch.dict(os.environ, plain, clear=True):
        if "harness_home" in case:
            driver = driver.at_home(home / case["harness_home"])
        found = driver.list_models(str(path), cache_dir=kept)
        efforts = [
            driver.reasoning_levels(str(path), model, cache_dir=kept).items
            for model in case.get("efforts_of", [])
        ]
    start, added = _start(scratch / "bin", plain)
    outcome = {
        "words": start["argv"] if start else None,
        "environment": added,
        "source": found.source,
        "items": [model.to_dict() for model in found.items],
        "efforts": efforts,
    }
    named: dict[str, Any] = _named(outcome, {str(home): "{home}"})
    return named, found.note or ""


def main() -> int:
    from vector_trading.services.chat.harnesses import KNOWN_DRIVERS

    for name in names():
        document = saved(name)
        for turn in document["turns"]:
            if "events" not in turn:
                with tempfile.TemporaryDirectory(prefix="vth-answers-") as scratch:
                    turn.update(answer(KNOWN_DRIVERS[name], turn, Path(scratch)))
        for case in document.get("lists", []):
            if "items" not in case:
                with tempfile.TemporaryDirectory(prefix="vth-answers-") as scratch:
                    case.update(listed(KNOWN_DRIVERS[name], case, Path(scratch))[0])
        text = json.dumps(document, indent=1, ensure_ascii=False) + "\n"
        (ANSWERS / f"{name}.json").write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
