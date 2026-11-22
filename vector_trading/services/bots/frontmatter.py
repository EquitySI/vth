"""The minimal ``SKILL.md`` front-matter parser (Spec 31 section 2.7).

Only the subset the specification allows is accepted: a leading ``---`` line, ``key: value``
lines, blank lines, and a closing ``---`` line. Lists, nesting and any other shape raise
:class:`BotInvalid` with reason ``frontmatter``. The body after the closing line is ignored;
callers that need it already hold the whole text.
"""

from __future__ import annotations

import re
from typing import Final

from vector_trading.services.bots.errors import BotInvalid

_KEY_RE: Final[re.Pattern[str]] = re.compile(r"\A[a-z][a-z0-9_-]*\Z", re.ASCII)
_FENCE: Final = "---"


def _unquote(value: str) -> str:
    """Remove the double quotes around ``value`` and unescape ``\\"`` and ``\\\\``."""
    result: list[str] = []
    index = 0
    while index < len(value):
        char = value[index]
        if char == "\\" and index + 1 < len(value) and value[index + 1] in ('"', "\\"):
            result.append(value[index + 1])
            index += 2
            continue
        result.append(char)
        index += 1
    return "".join(result)


def _frontmatter_error(detail: str) -> BotInvalid:
    return BotInvalid(f"invalid SKILL.md front-matter: {detail}", reason="frontmatter")


def parse(text: str) -> dict[str, str]:
    """Parse the front-matter block of one ``SKILL.md`` text (Spec 31 section 2.7).

    Returns the keys in file order; a repeated key keeps its last value. Raises
    :class:`BotInvalid` with reason ``frontmatter`` when the block is missing, unterminated,
    or contains a line that is not ``key: value`` with a valid key.
    """
    lines = text.splitlines()
    if not lines or lines[0] != _FENCE:
        raise _frontmatter_error("the first line must be '---'")

    fields: dict[str, str] = {}
    for number, line in enumerate(lines[1:], start=2):
        if line == _FENCE:
            return fields
        if not line.strip():
            continue
        key, separator, value = line.partition(":")
        if not separator or _KEY_RE.match(key) is None:
            raise _frontmatter_error(f"line {number} is not 'key: value'")
        trimmed = value.strip()
        if len(trimmed) >= 2 and trimmed.startswith('"') and trimmed.endswith('"'):
            trimmed = _unquote(trimmed[1:-1])
        fields[key] = trimmed

    raise _frontmatter_error("the closing '---' line is missing")


__all__ = ["parse"]
