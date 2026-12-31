"""The checker's part for a chat harness (``check.py``, steps 3 and 4; Spec 41 section 17).

``lint_findings`` reads the source and imports nothing: a harness declares and translates, and it
starts, opens and reads nothing. ``contract_findings`` runs the author's code offline and starts no
program: the class with the saved output of its program (``tests/harness_answers.json``), then the
rules of the package (``PKG-HAR-R1`` to ``PKG-HAR-R3``, Spec 43 section 5.8), each in a process of
its own.

The modules of the chat are loaded by their name only: the contract of a connector follows the
imports of this folder (Spec 34 behaviour 27), and no venue has a part in the chat.
"""

from __future__ import annotations

import re
import sys
import tomllib
from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from vector_trading.extensions import ids
from vector_trading.extensions.contracts import GROUP_OF_KIND
from vector_trading.extensions.manifest import ships_manifest
from vector_trading.extensions.rules import Finding

if TYPE_CHECKING:
    from vector_trading.extensions.check import Subject

__all__ = ["contract_findings", "lint_findings"]

#: How many turns the rules of the package are asked about here, and the seed of them: a check
#: gives the same answer twice. ``python -m vector_trading.extensions.logic`` asks about more.
TURNS: Final = 100
SEED: Final = 7602


def _own(subject: Subject) -> str | None:
    if subject.owner is None or subject.slug is None:
        return None
    return ids.import_path(subject.owner, subject.slug)


def lint_findings(subject: Subject) -> list[Finding]:
    """``SYN-LINT`` over every Python file of the package."""
    own = _own(subject)
    if subject.type != "harness" or own is None:
        return []
    lint = import_module("vector_trading.services.chat.harness_lint")
    out = []
    for path in sorted(subject.files.data):
        if not path.startswith("src/") or not path.endswith(".py"):
            continue
        file = subject.entry / path
        for problem in lint.lint_harness(file, own):
            line, reason = re.fullmatch(
                r"(\d+): (.*)", problem.removeprefix(f"{file}:"), re.DOTALL
            ).groups()  # type: ignore[union-attr]
            out.append(Finding(path, int(line), "SYN-LINT", f"{reason}."))
    return out


def _finding(path: str, message: str, line: int = 0) -> Finding:
    return Finding(path, line, "CON-HARNESS", message)


def _class(entry: Path, value: str) -> Any:
    """The class ``value`` names, read from ``<entry>/src``; what was imported is forgotten."""

    def forget() -> None:
        for name in [n for n in sys.modules if n == "vth" or n.startswith("vth.")]:
            del sys.modules[name]

    saved = list(sys.path)
    forget()
    sys.path.insert(0, str(entry / "src"))
    try:
        module, _, name = value.partition(":")
        return getattr(import_module(module.strip()), name.strip())
    finally:
        sys.path[:] = saved
        forget()


def _answers(subject: Subject, name: str, value: str) -> list[Finding]:
    """The class and its saved answers (``testing.check_harness``)."""
    from vector_trading.extensions import testing
    from vector_trading.extensions.logic.harness import ANSWERS_FILE

    file = subject.entry / ANSWERS_FILE
    if ANSWERS_FILE not in subject.files.data:
        return [_finding(ANSWERS_FILE, "is missing: save some turns of the program there.")]
    try:
        cls = _class(subject.entry, value)
        testing.check_harness(cls, file)
    except testing.ExtensionCheckError as exc:
        return [_finding("src", problem) for problem in exc.problems]
    except Exception as exc:  # the author's code
        return [_finding("src", f"{value}: {type(exc).__name__}: {exc}"[:500])]
    if cls.name != name:
        return [_finding("pyproject.toml", f"the entry point {name} names the harness {cls.name}.")]
    return []


def contract_findings(subject: Subject) -> list[Finding]:
    """``CON-HARNESS``. Code that the lint refuses is not run."""
    from vector_trading.extensions.logic import harness

    if lint_findings(subject):
        return []
    text = subject.files.text("pyproject.toml") or ""
    points = tomllib.loads(text)["project"]["entry-points"][GROUP_OF_KIND["harness"]]
    if len(points) != 1:
        return [_finding("pyproject.toml", "names several harnesses; a package has one.")]
    ((name, value),) = points.items()
    out = []
    if not ships_manifest(text):
        out.append(
            _finding("pyproject.toml",
                     "is not in the installed package, so nobody can compare it with the class; "
                     'add license-files = ["LICENSE", "pyproject.toml"] to [project].')
        )  # fmt: skip
    out += _answers(subject, name, str(value))
    if out:
        return out
    report = harness.check(subject.entry, count=TURNS, seed=SEED)
    for found in report.findings:
        message = f"{found.rule}: {found.message}"
        out.append(_finding(_inside(subject.entry, found.path), message, found.line))
    return out


def _inside(entry: Path, path: str) -> str:
    """``path`` as the person knows it: relative to the entry."""
    file = Path(path)
    return file.relative_to(entry).as_posix() if file.is_relative_to(entry) else path
