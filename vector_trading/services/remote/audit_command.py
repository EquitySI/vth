"""The command path of a gateway call, as the scope check and the audit log name it.

The audit ``command`` field (Spec 30 section 3.10) holds a registered command path or ``null``:
never words of an argv that names no command, since those can be values a caller typed.
"""

from __future__ import annotations

from collections.abc import Sequence

from vector_trading.cli import runner

#: The most words a command path has.
MAX_WORDS = 3


def resolve(argv: Sequence[str]) -> tuple[str, int] | None:
    """The longest registered command path that ``argv`` starts with, and its word count.

    The words end at the first option, at an element holding whitespace, or after three words.
    ``None`` when no prefix is a registered command. The caller builds the registry first.
    """
    words: list[str] = []
    for elem in argv:
        if elem.startswith("-") or any(ch.isspace() for ch in elem):
            break
        words.append(elem)
        if len(words) == MAX_WORDS:
            break
    for length in range(len(words), 0, -1):
        candidate = " ".join(words[:length])
        if candidate in runner.REGISTRY:
            return candidate, length
    return None


def audit_command(command: str | None) -> str | None:
    """``command`` when it is a registered command path, else ``None`` (logged as ``null``)."""
    if not command:
        return None
    return command if command in runner.REGISTRY else None


__all__ = ["MAX_WORDS", "audit_command", "resolve"]
