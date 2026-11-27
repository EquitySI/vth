"""The chief of staff naming test (Spec 32 section 4.1).

Every module below ``vector_trading/services/bots/`` and ``vector_trading/cli/commands/`` is
parsed with :mod:`ast`; a string constant that is not a docstring must not contain the word
``Father``. The version 1 texts of ``legacy_defaults.py``, the version 1 name of ``defaults.py``
and the platform text of ``instructions.py`` still say it on purpose: the upgrade compares them
byte for byte and the platform text tells the harness that the user may still use the old name.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
PACKAGES = (
    REPO_ROOT / "vector_trading" / "services" / "bots",
    REPO_ROOT / "vector_trading" / "cli" / "commands",
)

#: ``Father`` as a word, case-sensitive.
FATHER_WORD = re.compile(r"\bFather\b")

#: Constants that keep the old name on purpose, by module file name.
EXEMPT: dict[str, frozenset[str]] = {
    "defaults.py": frozenset({"FATHER_NAME_V1"}),
    "legacy_defaults.py": frozenset({"FATHER_AGENT_MD_V1", "LEGACY_FATHER_SKILLS"}),
    "instructions.py": frozenset({"PLATFORM_CHIEF"}),
}

_DOC_OWNERS = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)


def _docstring_ids(tree: ast.Module) -> set[int]:
    """The ``id`` of every docstring constant (module, class and function)."""
    found: set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(node, _DOC_OWNERS):
            continue
        if not node.body:
            continue
        first = node.body[0]
        if (
            isinstance(first, ast.Expr)
            and isinstance(first.value, ast.Constant)
            and isinstance(first.value.value, str)
        ):
            found.add(id(first.value))
    return found


def _assigned_constant_ids(tree: ast.Module, names: frozenset[str]) -> set[int]:
    """The ``id`` of every string constant inside an assignment to ``names``."""
    found: set[int] = set()
    if not names:
        return found
    for node in ast.walk(tree):
        targets: tuple[ast.expr, ...] = ()
        value: ast.expr | None = None
        if isinstance(node, ast.Assign):
            targets = tuple(node.targets)
            value = node.value
        elif isinstance(node, ast.AnnAssign):
            targets = (node.target,)
            value = node.value
        if value is None:
            continue
        for target in targets:
            if not isinstance(target, ast.Name) or target.id not in names:
                continue
            for child in ast.walk(value):
                if isinstance(child, ast.Constant) and isinstance(child.value, str):
                    found.add(id(child))
    return found


def _offenders(path: Path) -> list[tuple[int, str]]:
    """The ``(line, text)`` of every string constant that still says ``Father``."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    skip = _docstring_ids(tree) | _assigned_constant_ids(tree, EXEMPT.get(path.name, frozenset()))
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            continue
        if id(node) in skip:
            continue
        if FATHER_WORD.search(node.value):
            found.append((node.lineno, node.value))
    return found


def test_modules_do_not_call_the_chief_father() -> None:
    """No non-docstring string below the two packages contains the word ``Father`` (4.1)."""
    files = sorted(path for package in PACKAGES for path in package.rglob("*.py"))
    assert files, "the scanned packages are missing"
    problems = [
        f"{path.relative_to(REPO_ROOT)}:{line}: {text[:100]!r}"
        for path in files
        for line, text in _offenders(path)
    ]
    assert not problems, "the chief of staff is still called Father:\n" + "\n".join(problems)


def test_the_exempt_constants_are_the_only_old_texts() -> None:
    """The exemptions are real: they hold the v1 texts and the platform text (4.1, 6.2)."""
    from vector_trading.services.bots import defaults, instructions, legacy_defaults

    assert defaults.FATHER_NAME_V1 == "Father"
    assert FATHER_WORD.search(legacy_defaults.FATHER_AGENT_MD_V1)
    assert set(legacy_defaults.LEGACY_FATHER_SKILLS) == {"manage-bots", "platform"}
    assert not FATHER_WORD.search(legacy_defaults.CHIEF_AGENT_MD_V2)
    assert FATHER_WORD.search(instructions.PLATFORM_CHIEF)
