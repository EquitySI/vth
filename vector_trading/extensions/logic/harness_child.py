"""The process a harness package runs in (Spec 43 section 5.8): it plays the turns the check asks
for through the core's own ``Translation`` and answers one JSON line each. It judges nothing.

    python -m vector_trading.extensions.logic.harness_child <src folder> <name> <module:attribute>

The first line says what the class asks for. A request is ``{"turn", "lines", "code", "errors"}``.
No program is started: the lines are the output. The two pipes are moved away from the standard
streams first, so a package that prints writes into nothing, and one that reads finds nothing.
"""

from __future__ import annotations

import inspect
import json
import os
import sys
from importlib import metadata
from pathlib import Path
from typing import Any

from vector_trading.errors import CancelledError, ConfigError
from vector_trading.services.chat.harness_contract import (
    ChatHarness,
    Provider,
    Settings,
    Turn,
    contract_problems,
)
from vector_trading.services.chat.harness_driver import PluginFault, Translation
from vector_trading.services.chat.harness_registry import GROUP

__all__ = ["main"]


def _where(cls: type, name: str) -> list[Any]:
    """The file and line of one method, for the findings."""
    try:
        method = inspect.unwrap(getattr(cls, name))
        return [inspect.getsourcefile(method) or "", inspect.getsourcelines(method)[1]]
    except (AttributeError, OSError, TypeError, ValueError):
        return ["", 0]


def asked(cls: type[ChatHarness]) -> dict[str, Any]:
    """What the class asks for, in the form of ``[tool.vth.harness]``."""

    def of(file: Settings | None) -> dict[str, Any] | None:
        if file is None:
            return None
        return {"folder": file.folder, "file": file.file, "fields": list(file.fields)}

    return {
        "programs": list(cls.programs),
        "environment": list(cls.environment),
        "settings": of(cls.settings),
        "models_file": of(cls.models_file),
    }


def _turn(given: dict[str, Any]) -> Turn:
    provider = given.pop("provider", None)
    fields: dict[str, Any] = {k: tuple(v) if isinstance(v, list) else v for k, v in given.items()}
    return Turn(**fields, provider=None if provider is None else Provider(**provider))


def _answer(harness: ChatHarness, request: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {"events": []}
    at = "start"
    try:
        turn = Translation(harness, _turn(request["turn"]))
        words, environment = turn.start()
        out["words"], out["environment"] = words, environment
        at = "reader"
        for line in request["lines"]:
            out["events"] += turn.line(line.encode("utf-8", errors="replace"))
        out["events"] += turn.end(request["code"], request["errors"])
    except PluginFault as fault:
        out["fault"] = [at, str(fault)]
    except CancelledError:
        out["error"] = "stopped"
    except ConfigError as error:
        out["error"] = str(error)
    return out


def main(argv: list[str]) -> int:
    source, name, value = argv
    requests = os.fdopen(os.dup(0), "r", encoding="utf-8")
    answers = os.fdopen(os.dup(1), "w", encoding="utf-8")
    nowhere = os.open(os.devnull, os.O_RDWR)
    for stream in (0, 1, 2):
        os.dup2(nowhere, stream)

    def write(document: dict[str, Any]) -> None:
        answers.write(json.dumps(document) + "\n")
        answers.flush()

    sys.path.insert(0, str(Path(source)))
    try:
        cls = metadata.EntryPoint(name, value, GROUP).load()
        problems = contract_problems(cls)
        if not problems and cls.name != name:
            problems = [f"its name is {cls.name!r}, and that of its entry point {name!r}"]
        if problems:
            write({"error": "; ".join(problems)})
            return 1
        harness = cls()
        where = {"start": _where(cls, "start"), "reader": _where(cls, "reader")}
        about = {"asks": asked(cls), "where": where, "models": [m.id for m in cls.models]}
        write({**about, "efforts": list(cls.efforts), "provider": cls.accepts_provider})
    except BaseException as error:
        write({"error": f"it cannot be loaded ({type(error).__name__})"})
        return 1
    for line in requests:
        write(_answer(harness, json.loads(line)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
