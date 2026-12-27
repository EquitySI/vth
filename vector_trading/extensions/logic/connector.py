"""The rules of a connector package (Spec 43 section 5.6): PKG-CON-R1 and PKG-CON-R2.

The package's code runs in a child process (``connector_child``), on the transport its contract
class gives and without a network. It only reports what happened: which members of
``ConnectorContract`` the package defines again, how each behaviour ended, and how many writes each
``submit`` made. This side reads the package's text for what would hide a behaviour, and judges.

Like the check of an execution package this is a review gate, not isolation: it holds what a package
does by mistake, not what it does on purpose.
"""

from __future__ import annotations

import ast
import importlib.util
import random
import tomllib
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any, Final

from vector_trading.extensions.logic import process
from vector_trading.extensions.logic.process import Ended, Process, Silent, Source
from vector_trading.extensions.logic.report import BROKEN, NOT_PROVED, Finding, Report

__all__ = ["RULES", "check", "judge_behaviour", "judge_submits", "scan"]

BEHAVES: Final = "PKG-CON-R1"
WRITES: Final = "PKG-CON-R2"
RULES: Final = (BEHAVES, WRITES)

#: Seconds one behaviour, or one submit, may take.
BEHAVIOUR_LIMIT = 60.0
_GROUP: Final = "vector_trading.connectors"

Document = dict[str, Any]


# ---------------------------------------------------------------------- the judges


def judge_behaviour(told: Mapping[str, Any], core: str) -> str | None:
    """``None`` when a behaviour passed, or was skipped by the core's own code in the file ``core``;
    else what the package did."""
    test = told["test"]
    if "marks" in told:
        return f"{test} is marked {', '.join(told['marks'])} by the package"
    if told["outcome"] == "failed":
        return f"{test} failed: {told['message']}"
    if told["outcome"] == "skipped" and told["path"] != core:
        return f"{test} is skipped by the package: {told['message']}"
    return None


def judge_submits(rows: Sequence[Mapping[str, Any]]) -> str | None:
    """``None`` when every ``submit`` of one connector kept PKG-CON-R2, else the first that did not.

    One call makes at most one write. An id makes no more once a call with it was acknowledged, or
    reached the venue without a clear refusal: its outcome is then known or unknown, never free. A
    refused order, and one that never reached the venue, may be sent again."""
    reached: set[str] = set()
    for row in rows:
        order, writes = row["id"], row["writes"]
        most = 0 if order in reached else 1
        if not 0 <= writes <= most:
            about = f"submit {row['step'] + 1} of sequence {row['sequence']}, "
            about += f"{'the repeated id' if most == 0 else 'the id'} {order!r}"
            about += f" with {row['injected'] or 'nothing'} injected, made {writes} venue writes"
            return f"{about}, at most {most} allowed ({row['outcome']})"
        if not row["refused"] and (writes or row["outcome"] == "acknowledged"):
            reached.add(order)
    return None


# ---------------------------------------------------------------------- the package's text


def scan(folder: Path, behaviours: Sequence[str]) -> Iterator[Finding]:
    """What the text of a package shows: a behaviour of the contract that it defines again, and a
    plugin or a ``conftest.py``, which could change what a behaviour does."""
    project = folder / "pyproject.toml"
    points = tomllib.loads(project.read_text("utf-8")).get("project", {}).get("entry-points", {})
    if "pytest11" in points:
        yield Finding(BEHAVES, project.name, 0, "the package declares a pytest plugin (pytest11)")
    for path in sorted(folder.rglob("*.py")):
        inner = path.relative_to(folder)
        if any(part.startswith(".") for part in inner.parts):
            continue
        if path.name == "conftest.py":
            yield Finding(
                BEHAVES, str(inner), 1, "a conftest.py could change the core's behaviours"
            )
        try:
            tree = ast.parse(path.read_bytes())
        except (SyntaxError, ValueError):
            continue  # no Python can import it, so no contract class is in it
        for owner in ast.walk(tree):
            if isinstance(owner, ast.ClassDef):
                for name, line in _defined(owner):
                    if name in behaviours:
                        yield _override(str(inner), line, name)


def _defined(owner: ast.ClassDef) -> Iterator[tuple[str, int]]:
    """The names a class body defines, each with its line."""
    for node in owner.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield node.name, node.lineno
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            yield from ((item.id, node.lineno) for item in targets if isinstance(item, ast.Name))


def _override(path: str, line: int, name: str) -> Finding:
    return Finding(BEHAVES, path, line, f"{name} of the core's contract is overridden")


# ---------------------------------------------------------------------- one entry point


class _Case:
    """What the child told about one contract class of the package."""

    def __init__(self, about: Mapping[str, Any]) -> None:
        self.name = str(about["name"])
        self.overrides: list[Any] = about["overrides"]
        self.connectors: set[int] = set()
        self.built = False
        self.behaviours: list[Document] = []
        self.submits: list[Document] = []
        self.orders = True

    def add(self, told: Document) -> None:
        if "connector" in told:
            self.built = True
            self.connectors |= {told["connector"]} - {None}
        elif "test" in told:
            self.behaviours.append(told)
        elif "sequence" in told:
            self.submits.append(told)
        elif "orders" in told:
            self.orders = False


class _Package:
    """One entry point: its connectors, the contract classes that build them, and the verdicts."""

    def __init__(self, source: Source, behaviours: Sequence[str]) -> None:
        self.source = source
        self.found: list[Finding] = []
        self._behaviours = behaviours

    def _add(
        self, rule: str, message: str, path: str = "", line: int = 0, state: str = BROKEN
    ) -> None:
        file = Path(path or "pyproject.toml")
        for root in (self.source.folder.resolve(), process.CORE_ROOT):
            if file.is_relative_to(root):
                file = file.relative_to(root)
        self.found.append(Finding(rule, str(file), line, message, state))

    def unproved(self, message: str) -> None:
        """No verdict: what was not shown is never a pass."""
        for rule in RULES:
            self._add(rule, message, state=NOT_PROVED)

    def run(self, count: int, seed: int) -> None:
        """Every contract class of the package, in one process."""
        from vector_trading.extensions.logic.connector_child import SUBMITS

        value = self.source.value
        rng = random.Random(f"{seed} {self.source.name}")  # noqa: S311 - a repeatable test
        folder = str(self.source.folder.resolve())
        more = (folder, str(-(-count // SUBMITS)), str(rng.randint(1, 2**31)))
        with Process(self.source, rng.randint(1, 2**31), "connector_child", *more) as child:
            try:
                about = child.answer(process.START_LIMIT)
            except Silent:
                self.unproved(f"'{value}' was not imported in {process.START_LIMIT:g} s")
                return
            except Ended:
                self.unproved(f"'{value}' ended its process while it was imported")
                return
            if "error" in about:
                self.unproved(f"'{value}' could not be imported: {about['error']}")
                return
            cases = [_Case(item) for item in about["cases"]]
            try:
                while "end" not in (told := child.answer(BEHAVIOUR_LIMIT)):
                    if "network" in told:
                        self._add(BEHAVES, f"the package asked for the network: {told['network']}")
                    else:
                        cases[told["case"]].add(told)
            except Silent:
                self.unproved(f"'{value}' gave no answer within {BEHAVIOUR_LIMIT:g} s")
            except Ended:
                self.unproved(f"'{value}' ended its process before the last behaviour")
        self._judge(about, cases)

    def _judge(self, about: Document, cases: Sequence[_Case]) -> None:
        connectors = about["connectors"]
        if not connectors:
            self.unproved(f"'{self.source.value}' has no connector")
        for number, connector in enumerate(connectors):
            own = [case for case in cases if number in case.connectors]
            if not own:
                why = "; ".join([f"no contract class builds '{connector}'", *about["failed"]])
                self.unproved(f"{why} (Spec 33 section 9)")
                # A suite that skips before it has a connector shows nothing of its connector.
                for case in cases:
                    if not case.built:
                        self._judge_skips(case, about["contract"])
            for case in own:
                self._judge_behaviours(connector, case, about["contract"])
                self._judge_submits(connector, case)

    def _judge_behaviours(self, connector: str, case: _Case, core: str) -> None:
        for name, path, line in case.overrides:
            self._add(BEHAVES, _override("", 0, name).message, path, line)
        seen = set()
        for told in case.behaviours:
            seen.add(told["test"])
            broken = judge_behaviour(told, core)
            if told["test"] in self._behaviours and broken is not None:
                where = told.get("path", ""), told.get("line", 0)
                self._add(BEHAVES, f"'{connector}' in {case.name}: {broken}", *where)
        missing = [name for name in self._behaviours if name not in seen]
        if missing:
            message = f"'{connector}' in {case.name}: {', '.join(missing)} did not run"
            self._add(BEHAVES, message, state=NOT_PROVED)

    def _judge_skips(self, case: _Case, core: str) -> None:
        for told in case.behaviours:
            if told.get("outcome") == "skipped" or "marks" in told:
                broken = judge_behaviour(told, core)
                if broken is not None:
                    message = f"{case.name}: {broken}"
                    self._add(BEHAVES, message, told.get("path", ""), told.get("line", 0))
                    return

    def _judge_submits(self, connector: str, case: _Case) -> None:
        about = f"'{connector}' in {case.name}"
        sequences: dict[int, list[Document]] = {}
        for row in case.submits:
            sequences.setdefault(row["sequence"], []).append(row)
        broken = next(filter(None, map(judge_submits, sequences.values())), None)
        if broken is not None:
            self._add(WRITES, f"{about}: {broken}")
        failed = [
            told["message"]
            for told in case.behaviours
            if told["test"] == "test_submits" and told.get("outcome", "passed") != "passed"
        ]
        if failed:
            self._add(WRITES, f"{about}: the submits ended with {failed[0]}", state=NOT_PROVED)
        elif case.orders and not any(row["writes"] for row in case.submits):
            message = f"{about}: the transport counted no write in {len(case.submits)} submits"
            self._add(WRITES, message, state=NOT_PROVED)


# ---------------------------------------------------------------------- the entry


def check(entry: Path, *, count: int, seed: int, static: bool = False) -> Report:
    """The verdict on every connector of ``entry``, with ``count`` submits for each."""
    report = Report(RULES, seed, 0 if static else count)

    def unproved(message: str) -> Report:
        report.findings += [Finding(rule, str(entry), 0, message, NOT_PROVED) for rule in RULES]
        return report

    if importlib.util.find_spec("pytest") is None:
        return unproved("the contract is a pytest suite, and pytest is not installed")
    from vector_trading.connectors.contract import ConnectorContract

    behaviours = [name for name in vars(ConnectorContract) if name.startswith("test_")]
    try:
        sources = process.sources(entry, _GROUP)
        for folder in dict.fromkeys(source.folder for source in sources):
            report.findings.extend(scan(folder, behaviours))
    except (OSError, ValueError, AttributeError) as error:
        return unproved(str(error))
    if static:
        return unproved("--static runs no code of the package")
    for source in sources:
        package = _Package(source, behaviours)
        package.run(count, seed)
        report.findings.extend(package.found)
    # The scan and the run both see an override of a behaviour.
    report.findings = list(dict.fromkeys(report.findings))
    return report
