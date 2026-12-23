"""The result of a logic check: one verdict per rule, the printed lines and the exit code (Spec 43
section 5.4). Text a package controls is cleaned and cut before it is printed."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Final

__all__ = ["BROKEN", "HOLDS", "NOT_PROVED", "Finding", "Report", "clean"]

HOLDS: Final = "holds"
BROKEN: Final = "broken"
NOT_PROVED: Final = "not proved"
_EXIT: Final = {HOLDS: 0, BROKEN: 1, NOT_PROVED: 2}
_LONGEST: Final = 400


def clean(text: str, limit: int = _LONGEST) -> str:
    """``text`` on one line of printable characters, at most ``limit`` of them."""
    line = "".join(char if char.isprintable() else "?" for char in str(text)[: limit + 1])
    return line if len(line) <= limit else f"{line[:limit]}..."


@dataclass(frozen=True)
class Finding:
    """One rule that is broken or not proved, at the package's code it is about."""

    rule: str
    path: str
    line: int
    message: str
    state: str = BROKEN

    def text(self) -> str:
        """``RULE-ID path:line message``."""
        said = self.message if self.state == BROKEN else f"{self.state}: {self.message}"
        return f"{self.rule} {clean(self.path)}:{self.line} {clean(said)}"


@dataclass
class Report:
    """The findings of every algorithm of an entry. A rule holds when it has none."""

    rules: Sequence[str]
    seed: int
    cases: int
    findings: list[Finding] = field(default_factory=list)

    def state(self, rule: str) -> str:
        """The worst that was found for ``rule``: broken, else not proved, else holds."""
        states = {item.state for item in self.findings if item.rule == rule}
        return next((state for state in (BROKEN, NOT_PROVED) if state in states), HOLDS)

    @property
    def exit_code(self) -> int:
        """0 when every rule holds, 1 when one is broken, else 2. "Not proved" is never 0."""
        states = {self.state(rule) for rule in self.rules}
        return _EXIT[next((state for state in (BROKEN, NOT_PROVED) if state in states), HOLDS)]

    def text(self) -> str:
        """The findings, one per line, then the summary with the seed that repeats the run."""
        lines = [item.text() for item in self.findings]
        parts = []
        for state in (HOLDS, BROKEN, NOT_PROVED):
            named = [rule for rule in self.rules if self.state(rule) == state]
            parts.append(f"{state}: {', '.join(named) or 'none'}")
        lines.append(f"{'; '.join(parts)} ({self.cases} cases, seed {self.seed})")
        return "\n".join(lines) + "\n"
