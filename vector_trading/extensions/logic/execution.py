"""The rules of an execution package (Spec 43 section 5): PKG-EXE-R1, PKG-EXE-R2 and PKG-EXE-R3, and
for an algorithm of contract revision 2 also PKG-EXE-R4 and PKG-EXE-R5 (``steps``).

The package's code runs in a child process and only answers. This side draws the parents, walks each
plan with the core's own ``run_algo`` and judges every answer with the core's own ``check_parent``,
``validate_plan``, ``_decided`` and ``_check_child``: no rule is written a second time here.

Like ``lint_algo`` this is a review gate, not isolation: the child process holds what a package does
by mistake, not what it does on purpose.
"""

from __future__ import annotations

import random
from collections.abc import Iterator, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from functools import partial
from pathlib import Path
from typing import Any, Final, cast

from vector_trading.connectors.models import Constraints, OrderStatus
from vector_trading.extensions.logic import process, step_wire, steps, wire
from vector_trading.extensions.logic.cases import Case, Shape, cases, off_step
from vector_trading.extensions.logic.process import Ended, Process, Silent, Source
from vector_trading.extensions.logic.report import BROKEN, NOT_PROVED, Finding, Report, clean
from vector_trading.services.execution import plugins
from vector_trading.services.execution.algos import EXEC_CONTRACT_REVISION, ExecutionAlgo
from vector_trading.services.execution.algos.common import check_parent
from vector_trading.services.execution.errors import ExecutionParam, ExecutionPluginError
from vector_trading.services.execution.models import (
    ChildState,
    Decision,
    ParentOrder,
    ParentState,
    Send,
    Slice,
    Snapshot,
    Wait,
)
from vector_trading.services.execution.plan import validate_plan
from vector_trading.services.execution.runtime import ExecutionRuntime
from vector_trading.services.execution.step_check import StepView
from vector_trading.services.execution.testing import run_algo

__all__ = ["RULES", "Reply", "check", "judge_decision", "judge_plan"]

PURE: Final = "PKG-EXE-R1"
PLANS: Final = "PKG-EXE-R2"
DECIDES: Final = "PKG-EXE-R3"
RULES: Final = (PURE, PLANS, DECIDES)

#: At least one parent in this many must be accepted, or the plans and decisions show nothing.
ACCEPTED_SHARE = 20
#: One run by a profile of each kind for this many parents: a run asks many questions.
STEP_SHARE = 10
#: The rule that a call breaks when it ends the process; any other call is of a plan.
_RULE_OF: Final = {"decide": DECIDES, "next_step": steps.STEP}

_BAD_VALUE = (ArithmeticError, KeyError, TypeError, ValueError)

Document = dict[str, Any]


# ---------------------------------------------------------------------- the judges


@dataclass(frozen=True)
class Reply:
    """What one call did: it returned, refused with an ``EXEC_*`` code, or raised anything else."""

    code: str | None = None
    raised: str | None = None

    @classmethod
    def of(cls, answer: Mapping[str, Any]) -> Reply:
        """The reply of one answer line."""
        if "error" not in answer:
            return cls()
        code = answer.get("code")
        if isinstance(code, str) and code.startswith("EXEC_"):
            return cls(code=code)
        return cls(raised=f"{answer['error']}: {answer.get('message', '')}")

    def text(self) -> str:
        """For a finding."""
        return self.code or (f"raised {self.raised}" if self.raised else "accepted it")


def _on_step(parent: ParentOrder, constraints: Constraints) -> bool:
    try:
        check_parent(parent, constraints)
    except ExecutionParam as error:
        return error.details.get("field") != "qty"
    return True


def judge_plan(
    parent: ParentOrder,
    constraints: Constraints,
    validate: Reply,
    plan: Reply,
    slices: tuple[Slice, ...],
) -> str | None:
    """``None`` when the package kept PKG-EXE-R2, else what it did. ``slices`` counts only when both
    calls returned."""
    if not _on_step(parent, constraints):
        if validate.code == ExecutionParam.code:
            return None
        return f"validate must refuse it with {ExecutionParam.code}, but {validate.text()}"
    for name, reply in (("validate", validate), ("plan", plan)):
        if reply.raised is not None:
            return f"{name} raised {reply.raised}"
        if reply.code is not None:
            return None
    try:
        validate_plan(parent, slices, parent.algo)
    except ExecutionParam as error:
        return str(error)
    return None


def judge_decision(
    parent: ParentOrder,
    slices: tuple[Slice, ...],
    index: int,
    at: datetime,
    decision: Decision | None,
) -> str | None:
    """``None`` when the package kept PKG-EXE-R3 at slice ``index``, else what it did. A decision
    that is none of the four is ``None``."""
    # The two checks read nothing of the runtime but each other, so it needs no service here.
    runtime = object.__new__(ExecutionRuntime)
    try:
        decided = runtime._decided(parent, decision)
        if isinstance(decided, Wait) and decided.until <= at:
            return f"Wait({decided.until.isoformat()}) is not after {at.isoformat()}"
        if isinstance(decided, Send):
            runtime._check_child(parent, decided.child, slices, index)
    except ExecutionPluginError as error:
        return str(error)
    return None


# ---------------------------------------------------------------------- one algorithm


class _Broken(Exception):
    """A rule is broken in this case: the walk ends."""


class _Walk:
    """The snapshots of one run, made as the runtime's clock makes them: after a ``Wait`` at its
    time or a little later, after a ``Send`` at once, and none past the window while a slice is due.
    ``run_algo`` reads them one by one, so each follows from the decision before it."""

    def __init__(self, case: Case, limit: int) -> None:
        self._case = case
        self._limit = limit
        self.at = case.first
        self.unsent = 1
        self.unfinished = False

    def __len__(self) -> int:
        return 1

    def __getitem__(self, index: int) -> Snapshot:
        return self._case.snapshot(self.at)

    def __iter__(self) -> Iterator[Snapshot]:
        for _ in range(self._limit):
            if self.unsent > 0 and self.at >= self._case.parent.window.end:
                return
            yield self._case.snapshot(self.at)
        self.unfinished = True


class _Algorithm:
    """One algorithm of the package: its questions, its answers and what they broke."""

    contract_revision = EXEC_CONTRACT_REVISION

    def __init__(self, number: int, about: Mapping[str, Any], process: Process, entry: Path):
        self.name = str(about["name"])
        self.version = str(about["version"])
        self.options_schema: Mapping[str, str] = about["options"]
        self.shape = Shape(self.name, self.options_schema, bool(about["history"]))
        self.plan_with_history = None
        self.findings: dict[str, Finding] = {}
        self.rules = RULES + (steps.STEP_RULES if about["revision"] == 2 else ())
        self.accepted = 0
        self._number = number
        self._where: Mapping[str, Any] = about["where"]
        self._process = process
        self._entry = entry
        self._asked: list[tuple[str, Document, str]] = []
        self._case: Case
        self._slices: tuple[Slice, ...] = ()
        self._walk: _Walk

    # ------------------------------------------------------------------ questions

    def _ask(self, call: str, about: str, **values: Any) -> Document:
        request = wire.dumps({"algo": self._number, "call": call} | values)
        rule = _RULE_OF.get(call, PLANS)
        try:
            answer = self._process.ask(request)
        except Ended:
            self._found(rule, call, f"{about}: the package's process ended in {call}")
            raise
        self._asked.append((request, answer, call))
        return answer

    def _found(self, rule: str, call: str, message: str, state: str = BROKEN) -> None:
        """The first finding of each rule is kept, but a broken rule is never hidden by one that is
        only not proved."""
        kept = self.findings.get(rule)
        if kept is not None and (kept.state == BROKEN or state != BROKEN):
            return
        path, line = self._where.get(call, ("", 0))
        with suppress(ValueError):
            path = str(Path(path).relative_to(self._entry.resolve()))
        text = f"'{clean(self.name, 60)}' {message}"
        self.findings[rule] = Finding(rule, path or "?", int(line), text, state)

    def _about(self) -> str:
        parent, constraints = self._case.parent, self._case.constraints
        limit = "no limit" if parent.limit_price is None else f"limit {parent.limit_price}"
        options = f", options {dict(parent.options)}" if parent.options else ""
        window = parent.window
        return (
            f"{parent.side.value} {parent.qty} at step {constraints.step_size}, {limit}, min_qty "
            f"{constraints.min_qty}, {window.start:%H:%M:%S} to {window.end:%H:%M:%S} every "
            f"{window.interval}{options}"
        )

    # ------------------------------------------------------------------ the core calls these

    def validate(self, parent: ParentOrder, constraints: Constraints) -> None:
        """``run_algo`` asks again; the answer was judged with the plan."""

    def plan(self, parent: ParentOrder, constraints: Constraints) -> tuple[Slice, ...]:
        """The plan that was judged."""
        return self._slices

    def decide(self, snapshot: Snapshot, state: ParentState) -> Decision:
        """The package's decision, judged before the core acts on it."""
        decision = self._decision(snapshot, state)
        if isinstance(decision, Wait):
            self._walk.at = decision.until + self._case.late
        elif isinstance(decision, Send):
            self._walk.unsent -= 1
        return decision

    # ------------------------------------------------------------------ one case

    def run(self, case: Case) -> bool:
        """One parent: its plan, and every decision when the plan is accepted."""
        self._case = case
        parent, constraints = case.parent, case.constraints
        sent = {
            "parent": wire.write_parent(parent),
            "constraints": wire.write_constraints(constraints),
        }
        validate = Reply.of(self._ask("validate", self._about(), **sent))
        plan = Reply()
        slices: tuple[Slice, ...] = ()
        if validate == Reply() and _on_step(parent, constraints):
            history = wire.write_history(case.history)
            answer = self._ask("plan", self._about(), history=history, **sent)
            plan = Reply.of(answer)
            if plan == Reply():
                try:
                    slices = wire.read_plan(answer.get("plan"))
                except _BAD_VALUE as error:
                    plan = Reply(raised=f"a plan the core refuses: {error}")
        broken = judge_plan(parent, constraints, validate, plan, slices)
        if broken is not None:
            call = "validate" if validate != Reply() or not slices else "plan"
            self._found(PLANS, call, f"{self._about()}: {broken}")
            return False
        if not slices:
            return False
        self._slices = slices
        self.accepted += 1
        with suppress(_Broken):
            self._walk_plan(case)
            self._other_states(case)
        return True

    def _walk_plan(self, case: Case) -> None:
        self._walk = _Walk(case, len(self._slices) * 8 + 64)
        self._walk.unsent = len(self._slices)
        run_algo(cast(ExecutionAlgo, self), case.parent, cast("Sequence[Snapshot]", self._walk))
        if self._walk.unfinished:
            message = f"{self._about()}: no end after {len(self._slices) * 8 + 64} decisions"
            self._found(DECIDES, "decide", message, state=NOT_PROVED)

    def _other_states(self, case: Case) -> None:
        """What ``run_algo`` never shows: a dry run, which has no children; a second attempt with
        fills; a reading just before and well after a due time; and the end of the plan."""
        parent, end = case.parent, case.parent.window.end
        count = len(self._slices)
        for index in sorted({0, count // 2, count - 1, count}):
            due = self._slices[min(index, count - 1)].due_at
            moments = [due, due - timedelta(seconds=1), due + case.late]
            if index == count:
                moments.append(end + timedelta(seconds=1))
            for number, at in enumerate(moments):
                if index < count and at >= end:
                    continue
                children = () if number == 0 else self._children(index)
                filled = sum((item.filled_qty for item in children), Decimal(0))
                state = ParentState(
                    parent, 1 + number % 2, children, filled, parent.qty - filled, index
                )
                self._decision(case.snapshot(at), state)

    def _children(self, count: int) -> tuple[ChildState, ...]:
        """The slices before ``count`` as sent, half of them filled."""
        return tuple(
            ChildState(
                index=item.index,
                client_order_id=f"{self._case.parent.parent_id}-{item.index:04d}",
                qty=item.qty,
                price=item.price,
                status=OrderStatus.NEW if item.index % 2 else OrderStatus.FILLED,
                filled_qty=Decimal(0) if item.index % 2 else item.qty,
            )
            for item in self._slices[:count]
        )

    def _decision(self, snapshot: Snapshot, state: ParentState) -> Decision:
        about = f"{self._about()}, at {snapshot.at:%H:%M:%S.%f} before slice {state.next_index}"
        answer = self._ask(
            "decide",
            about,
            snapshot=wire.write_snapshot(snapshot),
            state=wire.write_state(state),
        )
        decision: Decision | None = None
        if "error" in answer:
            broken: str | None = f"decide raised {answer['error']}: {answer.get('message', '')}"
        else:
            try:
                decision = wire.read_decision(answer["decision"])
                broken = judge_decision(
                    state.parent, self._slices, state.next_index, snapshot.at, decision
                )
            except _BAD_VALUE as error:
                broken = f"decide returned a value the core refuses: {error}"
        if broken is not None or decision is None:
            self._found(DECIDES, "decide", f"{about}: {broken}")
            raise _Broken
        return decision

    # ------------------------------------------------------------------ the second process

    def again(self, second: Process) -> None:
        """Every question once more in a second fresh process, the last one first: a pure package
        gives the same answers. An error's text is not compared, it may hold an address."""
        different: set[str] = set()
        for request, answer, call in reversed(self._asked):
            try:
                repeated = second.ask(request)
            except Ended:
                repeated = {"error": "the process ended"}
            rule = steps.STEP if call == "next_step" else PURE
            if rule not in different and _same(answer) != _same(repeated):
                about = f"{call} gave {wire.dumps(answer)} and then {wire.dumps(repeated)}"
                self._found(rule, call, f"in two fresh processes {about} for {request}")
                different.add(rule)
            if different.issuperset({PURE, steps.STEP}.intersection(self.rules)):
                return

    def unproved(self, message: str) -> None:
        """No verdict: what was not shown is never a pass."""
        for rule in self.rules:
            self._found(rule, "validate", message, state=NOT_PROVED)

    # ------------------------------------------------------------------ contract revision 2

    def runs(self, rng: random.Random, count: int) -> None:
        """Walk runs by an execution profile, half of them with every order filled at once. The
        profile's options are asked about first, as the core does before a run."""
        walked = {True: 0, False: 0}
        runs = max(20, count // STEP_SHARE)
        for number in range(2 * runs):
            smooth = bool(number % 2)
            run = (
                steps.known_run(self.shape, smooth=smooth)
                if number < 2
                else steps.run_case(rng, self.shape, number, smooth=smooth)
            )
            sent = {
                "parent": wire.write_parent(run.parent),
                "constraints": wire.write_constraints(run.work.constraints),
            }
            if Reply.of(self._ask("validate", run.about(), **sent)) != Reply():
                continue
            walked[smooth] += 1
            steps.walk(rng, run, partial(self._step, run.about()), self._found_step)
        for smooth, rule in ((False, steps.STEP), (True, steps.ENDS)):
            if walked[smooth] * ACCEPTED_SHARE < runs:
                few = f"accepted only {walked[smooth]} of {runs} runs, too few to judge it"
                self._found(rule, "next_step", few, NOT_PROVED)

    def _step(self, about: str, view: StepView) -> Document:
        return self._ask("next_step", about, view=step_wire.write_view(view))

    def _found_step(self, rule: str, message: str, state: str) -> None:
        self._found(rule, "next_step", message, state)


def _same(answer: Document) -> str:
    return wire.dumps({key: value for key, value in answer.items() if key != "message"})


# ---------------------------------------------------------------------- the entry


def _judge(source: Source, count: int, seed: int) -> tuple[list[Finding], set[str]]:
    """The findings of one entry point: every algorithm in one process, then in a second one. With
    the rules that were asked."""
    rng = random.Random(f"{seed} {source.name}")  # noqa: S311 - a repeatable test, no secret
    first_seed = rng.randint(1, 2**31)
    file = str(source.folder / "pyproject.toml")

    def unproved(message: str) -> tuple[list[Finding], set[str]]:
        return [Finding(rule, file, 0, message, NOT_PROVED) for rule in RULES], set(RULES)

    with Process(source, first_seed) as first, Process(source, first_seed + 1) as second:
        try:
            about, repeated = first.answer(process.START_LIMIT), second.answer(process.START_LIMIT)
        except Silent:
            return unproved(f"'{source.value}' was not imported in {process.START_LIMIT:g} s")
        except Ended:
            return unproved(f"'{source.value}' ended its process while it was imported")
        for answer in (about, repeated):
            if "error" in answer:
                failed = Reply.of(answer).text()
                return unproved(f"'{source.value}' could not be imported: {failed}")
        if not about["algos"]:
            return unproved(f"'{source.value}' has no algorithm")
        found: list[Finding] = []
        rules = set(RULES)
        for number, described in enumerate(about["algos"]):
            algorithm = _Algorithm(number, described, first, source.folder)
            known = plugins._packages.get(algorithm.name)
            plugins._packages[algorithm.name] = source.name
            try:
                _run(algorithm, second, rng, count)
            finally:
                if known is None:
                    del plugins._packages[algorithm.name]
                else:
                    plugins._packages[algorithm.name] = known
            found.extend(algorithm.findings.values())
            rules.update(algorithm.rules)
        return found, rules


def _run(algorithm: _Algorithm, second: Process, rng: random.Random, count: int) -> None:
    try:
        for case in cases(rng, algorithm.shape, count):
            if algorithm.run(case):
                algorithm.run(off_step(rng, case))
        if steps.STEP in algorithm.rules:
            algorithm.runs(rng, count)
        algorithm.again(second)
    except Silent:
        algorithm.unproved(f"gave no answer within {process.ANSWER_LIMIT:g} s")
    except Ended:
        algorithm.unproved("ended its process, so the other cases were not asked")
    except ValueError as error:
        algorithm.unproved(f"no parent can be built for it: {error}")
    if algorithm.accepted * ACCEPTED_SHARE < count:
        few = f"accepted only {algorithm.accepted} of {count} parents, too few to judge it"
        algorithm.unproved(few)


def check(entry: Path, *, count: int, seed: int, static: bool = False) -> Report:
    """The verdict on every algorithm of ``entry``, with ``count`` parents each."""
    report = Report(RULES, seed, 0 if static else count)

    def unproved(message: str) -> Report:
        report.findings = [Finding(rule, str(entry), 0, message, NOT_PROVED) for rule in RULES]
        return report

    if static:
        return unproved("--static runs no code of the package")
    try:
        sources = process.sources(entry, plugins.ENTRY_POINT_GROUP)
    except (OSError, ValueError, AttributeError) as error:
        return unproved(str(error))
    for source in sources:
        found, rules = _judge(source, count, seed)
        report.findings.extend(found)
        report.rules = [
            rule for rule in RULES + steps.STEP_RULES if rule in rules.union(report.rules)
        ]
    return report
