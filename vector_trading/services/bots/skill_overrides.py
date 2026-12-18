"""The skills of a bot that a skill of the same name from a higher source hides (UX-08i).

The sources rank own, then shared, then built in (``builtin.effective_skills``). ``bots skills
list`` lists the skills that win under ``items``, each with ``overridden: null``, and the hidden
ones under ``hidden``, each with ``overridden`` set to the source that wins over it.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from vector_trading.services.bots.builtin import BuiltinSkill

__all__ = ["hidden"]


def hidden(
    own: Iterable[str], shared: Sequence[BuiltinSkill], builtins: Sequence[BuiltinSkill]
) -> list[tuple[BuiltinSkill, str]]:
    """``(skill, winner)`` of each shared or built-in skill that another source hides, sorted
    by name, shared before built in."""
    own_names = set(own)
    shared_names = {skill.name for skill in shared}
    out = [(skill, "own") for skill in shared if skill.name in own_names]
    for skill in builtins:
        if skill.name in own_names:
            out.append((skill, "own"))
        elif skill.name in shared_names:
            out.append((skill, "shared"))
    return sorted(out, key=lambda pair: (pair[0].name, pair[0].source != "shared"))
