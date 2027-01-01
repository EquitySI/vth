"""The process a package runs in (Spec 43 section 5.3): it imports the entry point and answers one
JSON line per request. It judges nothing; the check does.

    python -m vector_trading.extensions.logic.child <src folder> <name> <module:attribute>

The first line it writes describes the algorithms. A request is ``{"algo", "call", ...}`` with the
call ``validate``, ``plan``, ``decide`` or, for contract revision 2 only, ``next_step``. The two
pipes are moved away from the standard streams first, so a package that prints writes into nothing,
and one that reads finds nothing.
"""

from __future__ import annotations

import inspect
import json
import os
import sys
from importlib import metadata
from pathlib import Path
from typing import Any

from vector_trading.extensions.logic import step_wire, wire
from vector_trading.services.execution import plugins
from vector_trading.services.execution.algos import history_planner
from vector_trading.services.execution.algos.base import methods_of
from vector_trading.services.execution.errors import ExecutionError

__all__ = ["main"]


def _where(algo: Any, name: str) -> list[Any]:
    """The file and line of one method, for the findings."""
    try:
        method = inspect.unwrap(getattr(algo, name))
        return [inspect.getsourcefile(method) or "", inspect.getsourcelines(method)[1]]
    except (AttributeError, OSError, TypeError, ValueError):
        return ["", 0]


def _describe(algo: Any) -> dict[str, Any]:
    schema, revision = algo.options_schema, int(getattr(algo, "contract_revision", 1))
    return {
        "name": str(algo.name),
        "version": str(algo.version),
        "options": {str(key): str(schema[key]) for key in schema},
        "history": history_planner(algo) is not None,
        "revision": revision,
        "where": {name: _where(algo, name) for name in methods_of(revision)},
    }


def _failed(error: BaseException) -> dict[str, Any]:
    """An error: its class, and its code only when it is one of the executor's own."""
    code = error.code if isinstance(error, ExecutionError) else None
    return {"error": type(error).__name__, "code": code, "message": str(error)[:300]}


def _answer(algo: Any, request: dict[str, Any]) -> dict[str, Any]:
    call = request["call"]
    if call == "decide":
        snapshot = wire.read_snapshot(request["snapshot"])
        state = wire.read_state(request["state"])
        return {"decision": wire.write_decision(algo.decide(snapshot, state))}
    if call == "next_step":
        return {"step": step_wire.write_step(algo.next_step(step_wire.read_view(request["view"])))}
    parent = wire.read_parent(request["parent"])
    constraints = wire.read_constraints(request["constraints"])
    if call == "validate":
        algo.validate(parent, constraints)
        return {"returned": True}
    planner = history_planner(algo)
    if planner is None:
        slices = algo.plan(parent, constraints)
    else:
        slices = planner(parent, constraints, wire.read_history(request["history"]))
    return {"plan": wire.write_plan(slices)}


def main(argv: list[str]) -> int:
    source, name, value = argv
    requests = os.fdopen(os.dup(0), "r", encoding="utf-8")
    answers = os.fdopen(os.dup(1), "w", encoding="utf-8")
    nowhere = os.open(os.devnull, os.O_RDWR)
    for stream in (0, 1, 2):
        os.dup2(nowhere, stream)

    def write(document: dict[str, Any]) -> None:
        answers.write(wire.dumps(document) + "\n")
        answers.flush()

    sys.path.insert(0, str(Path(source)))
    try:
        loaded = metadata.EntryPoint(name, value, plugins.ENTRY_POINT_GROUP).load()
        algos = plugins._expand(loaded, name)
        described = [_describe(algo) for algo in algos]
    except BaseException as error:
        write(_failed(error))
        return 1
    write({"algos": described})
    for line in requests:
        request = json.loads(line)
        try:
            answer = _answer(algos[request["algo"]], request)
        except BaseException as error:
            answer = _failed(error)
        write(answer)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
