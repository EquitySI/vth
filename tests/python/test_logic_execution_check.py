"""The check of an execution package, ``python -m vector_trading.extensions.logic`` (Spec 43 section
5): its exit codes and lines on the fixtures, and what it says when a package cannot be judged."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

import vector_trading
from vector_trading.extensions.logic import execution, process
from vector_trading.extensions.logic.__main__ import main
from vector_trading.extensions.logic.report import NOT_PROVED, clean

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = Path(vector_trading.__file__).parent / "extensions/logic/fixtures/execution"
BAD = {
    "not-pure": "PKG-EXE-R1",
    "off-step": "PKG-EXE-R2",
    "short-plan": "PKG-EXE-R2",
    "wait-past": "PKG-EXE-R3",
    "send-other-slice": "PKG-EXE-R3",
    "steps-too-much": "PKG-EXE-R4",
    "steps-wait-past": "PKG-EXE-R4",
    "steps-not-pure": "PKG-EXE-R4",
    "steps-short": "PKG-EXE-R5",
}
ALGO = """
from vector_trading.services.execution import *
from vector_trading.services.execution.models import *


class Algo:
    name = "odd"
    version = "1"
    options_schema = {{}}
    contract_revision = 1

    def validate(self, parent, constraints):
        {validate}

    def plan(self, parent, constraints):
        {plan}

    def decide(self, snapshot, state):
        {decide}
"""
STEP = (
    "if parent.qty % constraints.step_size: raise ExecutionParam('step', details={'field': 'qty'})"
)
ONE = "return (Slice(0, parent.window.start, parent.qty, PriceRule.MARKET, None),)"
DONE = "return Finish('plan-complete')"
#: Needs a closed bar in every slice of the three days before, ``start < bar end <= end`` (Spec 35
#: section 8). It sends one step per slice and ``{rest}`` with the last one.
BARS = """
from datetime import timedelta
from vector_trading.services.execution import *
from vector_trading.services.execution.models import *


class Algo:
    name = "odd"
    version = "1"
    options_schema = {{}}
    contract_revision = 1

    def validate(self, parent, constraints):
        {step}
        if parent.window.interval is None:
            raise ExecutionParam("interval", details={{"field": "interval"}})

    def plan(self, parent, constraints):
        raise ExecutionNoProfile("no bars")

    def plan_with_history(self, parent, constraints, history):
        window, step = parent.window, constraints.step_size
        count = (window.end - window.start) // window.interval
        for day in (1, 2, 3):
            first = window.start - timedelta(days=day)
            seen = {{-((first - at) // window.interval) for at, _close, _volume in history}}
            if not seen.issuperset(range(1, count + 1)):
                raise ExecutionNoProfile("a slice without a bar")
        rest = parent.qty - step * (count - 1)
        if rest <= 0:
            raise ExecutionParam("too small", details={{"field": "qty"}})
        parts = [step] * (count - 1) + [{rest}]
        return tuple(
            Slice(index, window.start + window.interval * index, part, PriceRule.MARKET, None)
            for index, part in enumerate(parts)
        )

    def decide(self, snapshot, state):
        slices = self.plan_with_history(state.parent, snapshot.constraints, snapshot.history)
        if state.next_index >= len(slices):
            return Finish("plan-complete")
        due = slices[state.next_index]
        if snapshot.at < due.due_at:
            return Wait(due.due_at)
        return Send(Child(due.index, due.qty, None, OrderType.MARKET, TimeInForce.DAY))
"""


def package(folder: Path, module: str, value: str = "odd_algo:Algo") -> Path:
    """A package folder with one module and one entry point."""
    (folder / "odd_algo.py").write_text(module, encoding="utf-8")
    (folder / "pyproject.toml").write_text(
        f'[project]\nname = "odd"\n[project.entry-points."vector_trading.execution"]\nodd = "{value}"\n',
        encoding="utf-8",
    )
    return folder


def algo(folder: Path, validate: str = STEP, plan: str = ONE, decide: str = DONE) -> Path:
    return package(folder, ALGO.format(validate=validate, plan=plan, decide=decide))


def ask(capsys: pytest.CaptureFixture[str], entry: Path, *more: str) -> tuple[int, str]:
    words = ["--type", "execution", "--entry", str(entry), "--cases", "40", "--seed", "7", *more]
    code = main(words)
    return code, capsys.readouterr().out


def test_every_fixture_is_listed_here() -> None:
    assert {item.name for item in FIXTURES.iterdir()} == {"good", "steps", *BAD}


@pytest.mark.parametrize(("name", "last"), [("good", 3), ("steps", 5)])
def test_the_command_passes_the_good_package(name: str, last: int) -> None:
    """The real command in its own process, with the default 1,000 cases and a fresh seed. One of
    contract revision 2 is asked about its steps too."""
    entry = str((FIXTURES / name).relative_to(ROOT))
    command = [sys.executable, "-m", "vector_trading.extensions.logic", "--type", "execution"]
    done = subprocess.run(
        [*command, "--entry", entry], cwd=ROOT, capture_output=True, text=True, check=False
    )
    assert (done.returncode, done.stderr) == (0, "")
    held = ", ".join(f"PKG-EXE-R{number}" for number in range(1, last + 1))
    assert done.stdout.startswith(f"holds: {held}; broken: none; ")
    assert "(1000 cases, seed " in done.stdout


@pytest.mark.parametrize(("name", "rule"), BAD.items())
def test_a_bad_package_is_refused_with_its_own_rule_only(
    capsys: pytest.CaptureFixture[str], name: str, rule: str
) -> None:
    code, out = ask(capsys, FIXTURES / name)
    finding, summary = out.splitlines()
    module = f"src/vth/community_equitysi/fixture_{name.replace('-', '_')}/__init__.py"
    assert code == 1
    assert finding.startswith(f"{rule} {module}:")
    assert f"broken: {rule}; not proved: none (40 cases, seed 7)" in summary


def test_the_same_seed_gives_the_same_report(capsys: pytest.CaptureFixture[str]) -> None:
    assert ask(capsys, FIXTURES / "short-plan") == ask(capsys, FIXTURES / "short-plan")


def test_a_version_folder_is_judged_like_its_package(capsys: pytest.CaptureFixture[str]) -> None:
    assert ask(capsys, FIXTURES / "off-step" / "0.1.0") == ask(capsys, FIXTURES / "off-step")


def test_static_is_not_proved(capsys: pytest.CaptureFixture[str]) -> None:
    code, out = ask(capsys, FIXTURES / "good", "--static")
    assert code == 2
    assert "not proved: PKG-EXE-R1, PKG-EXE-R2, PKG-EXE-R3 (0 cases, seed 7)" in out


def test_logic_cases_raises_the_count_and_never_lowers_it(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    counts = []

    def check(entry: Path, *, count: int, seed: int, static: bool) -> execution.Report:
        counts.append(count)
        return execution.Report(execution.RULES, seed, count)

    monkeypatch.setitem(sys.modules[main.__module__].KINDS, "execution", check)
    for value in ("5", "2500"):
        monkeypatch.setenv("LOGIC_CASES", value)
        assert main(["--type", "execution", "--entry", "."]) == 0
    assert counts == [1000, 2500]
    capsys.readouterr()


@pytest.mark.parametrize(
    ("module", "value", "words"),
    [
        ("raise RuntimeError('broken on purpose')", "odd_algo:Algo", "broken on purpose"),
        ("", "odd_algo:Algo", "could not be imported: raised AttributeError"),
        ("", "missing:Algo", "could not be imported: raised ModuleNotFoundError"),
        ("import os\nos._exit(0)", "odd_algo:Algo", "ended its process while it was imported"),
        ("Algo = lambda: []", "odd_algo:Algo", "has no algorithm"),
    ],
    ids=["raises", "no-attribute", "no-module", "exits", "empty"],
)
def test_a_package_that_cannot_be_imported_is_not_proved(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, module: str, value: str, words: str
) -> None:
    code, out = ask(capsys, package(tmp_path, module, value))
    assert code == 2
    assert words in out


def test_a_folder_without_a_package_is_not_proved(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    assert ask(capsys, tmp_path)[0] == 2
    assert ask(capsys, tmp_path / "missing")[0] == 2
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "odd"\n', encoding="utf-8")
    code, out = ask(capsys, tmp_path)
    assert code == 2
    assert "declares no entry point in vector_trading.execution" in out


def test_a_package_that_does_not_answer_in_time_is_not_proved(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(process, "ANSWER_LIMIT", 0.5)
    code, out = ask(capsys, algo(tmp_path, validate="while True: pass"))
    assert code == 2
    assert "gave no answer within 0.5 s" in out


def test_a_package_that_refuses_nearly_every_parent_is_not_proved(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    refuse = "raise ExecutionParam('never', details={'field': 'algo'})"
    code, out = ask(capsys, algo(tmp_path, validate=refuse))
    assert code == 2
    assert "accepted only 0 of 40 parents" in out


@pytest.mark.parametrize("seed", ["1", "2", "3"])
def test_an_algorithm_that_needs_a_bar_in_every_slice_is_judged(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, seed: str
) -> None:
    entry = package(tmp_path, BARS.format(step=STEP, rest="rest"))
    code, out = ask(capsys, entry, "--seed", seed)
    assert (code, out) == (
        0,
        "holds: PKG-EXE-R1, PKG-EXE-R2, PKG-EXE-R3; broken: none; not proved: none "
        f"(40 cases, seed {seed})\n",
    )


@pytest.mark.parametrize("seed", ["1", "2", "3"])
def test_a_wrong_quantity_of_an_algorithm_that_needs_bars_is_refused(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, seed: str
) -> None:
    entry = package(tmp_path, BARS.format(step=STEP, rest="rest + step"))
    code, out = ask(capsys, entry, "--seed", seed)
    assert code == 1, out
    assert out.startswith("PKG-EXE-R2 odd_algo.py:")
    assert "; broken: PKG-EXE-R2; " in out


@pytest.mark.parametrize(
    ("changes", "rule", "words"),
    [
        (
            {"validate": f"{STEP}\n        raise KeyError('x')"},
            "PKG-EXE-R2",
            "validate raised KeyError",
        ),
        ({"plan": "return []"}, "PKG-EXE-R2", "a list, not a tuple of Slice"),
        ({"plan": "return ()"}, "PKG-EXE-R2", "planned no slice"),
        ({"plan": "import os; os._exit(0)"}, "PKG-EXE-R2", "the package's process ended in plan"),
        ({"decide": "raise ExecutionParam('x')"}, "PKG-EXE-R3", "decide raised ExecutionParam"),
        ({"decide": "return None"}, "PKG-EXE-R3", "returned a NoneType, not Send"),
        ({"decide": "return Wait(1)"}, "PKG-EXE-R3", "decide raised TypeError"),
        ({"decide": "raise SystemExit(0)"}, "PKG-EXE-R3", "decide raised SystemExit"),
    ],
)
def test_what_the_runtime_would_refuse_is_a_broken_rule(
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    changes: dict[str, str],
    rule: str,
    words: str,
) -> None:
    code, out = ask(capsys, algo(tmp_path, **changes))
    assert code == 1
    assert next(line for line in out.splitlines() if words in line).startswith(f"{rule} ")


def test_an_algorithm_that_never_ends_is_not_proved(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    wait = "import datetime; return Wait(snapshot.at + datetime.timedelta(microseconds=1))"
    code, out = ask(capsys, algo(tmp_path, decide=wait))
    assert code == 2
    assert "no end after 72 decisions" in out


def test_a_broken_rule_is_not_hidden_by_an_earlier_case_that_was_not_proved(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """It never ends for the first parent, a BUY, and raises for a SELL."""
    wait = "import datetime; assert state.parent.side == 'BUY'; "
    wait += "return Wait(snapshot.at + datetime.timedelta(microseconds=1))"
    code, out = ask(capsys, algo(tmp_path, decide=wait))
    assert code == 1
    assert "decide raised AssertionError" in out


def test_a_package_cannot_print_into_the_answers(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    code, _ = ask(capsys, algo(tmp_path, validate=f"print('{{}}')\n        {STEP}"))
    assert code == 0


def test_the_package_runs_without_the_settings_of_the_user(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VT_HOME", "/somewhere")
    monkeypatch.setenv("SOME_TOKEN", "x")
    seen = "import os; assert not {'VT_HOME', 'SOME_TOKEN'} & set(os.environ)"
    code, _ = ask(capsys, algo(tmp_path, validate=f"{seen}\n        {STEP}"))
    assert code == 0


def test_text_of_a_package_is_cleaned() -> None:
    assert clean("a\x1b[31m\nb") == "a?[31m?b"
    assert clean("x" * 50, 10) == "x" * 10 + "..."
    finding = execution.Finding("PKG-EXE-R1", "a\nb", 1, "c\nd", NOT_PROVED)
    assert finding.text() == "PKG-EXE-R1 a?b:1 not proved: c?d"
