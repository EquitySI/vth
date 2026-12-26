"""One row of a scope (Spec 30 section 4.4): a module of its own, so the tables that use it do not
import each other."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

OptionKind = Literal["flag", "int", "str"]


@dataclass(frozen=True)
class Rule:
    """Allowed command rule specifying positional counts, allowed options, and bot bindings."""

    path: str
    min_positionals: int
    max_positionals: int
    options: Mapping[str, OptionKind]
    bound_positional: int | None = None
    bound_option: str | None = None
    #: The most UTF-8 bytes of standard input a device's call may and must bring; 0 takes none.
    stdin_bytes: int = 0
    #: The first positional names an agent other than the chief of staff and a department head:
    #: their soul and schedules are set at the PC.
    not_leads: bool = False


__all__ = ["OptionKind", "Rule"]
