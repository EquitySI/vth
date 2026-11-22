"""Bot id, department id, schedule id, and skill name validation rules (Spec 31 section 2.2,
Spec 32 section 5.9)."""

from __future__ import annotations

import re

from vector_trading.services.bots.errors import BotInvalid, ScheduleInvalid

#: Bot and department id pattern: 2..32 chars, lower-case ASCII letters, digits, single hyphens.
ID_RE: re.Pattern[str] = re.compile(r"\A(?!.*--)[a-z][a-z0-9-]{0,30}[a-z0-9]\Z", re.ASCII)

#: Skill name pattern: 2..64 chars, lower-case ASCII letters, digits, single hyphens.
SKILL_RE: re.Pattern[str] = re.compile(r"\A(?!.*--)[a-z][a-z0-9-]{0,62}[a-z0-9]\Z", re.ASCII)

#: Reserved bot and department identifiers (Spec 31 section 2.2).
RESERVED: frozenset[str] = frozenset(
    {
        "father",
        "all",
        "none",
        "new",
        "self",
        "default",
        "trash",
        "audit",
        "bots",
        "departments",
        "system",
        "admin",
        "root",
        "user",
        "unassigned",
        "con",
        "prn",
        "aux",
        "nul",
        *(f"com{i}" for i in range(1, 10)),
        *(f"lpt{i}" for i in range(1, 10)),
    }
)

#: Ids reserved for prefixes of the platform, refused only when creating a bot or department
#: (Spec 32 section 5.9); an existing bot or department keeps working with one of these ids.
RESERVED_NEW: frozenset[str] = frozenset({"chief", "head", "schedules", "scheduler"})


def check_bot_id(value: str, *, creating: bool = False) -> str:
    """Validate a bot id and return it unchanged, or raise :class:`BotInvalid`."""
    if not isinstance(value, str) or ID_RE.match(value) is None:
        raise BotInvalid(
            f"invalid bot id '{value}': use 2 to 32 lower-case letters, digits and single hyphens",
            reason="id",
        )
    if value in RESERVED and (creating or value != "father"):
        raise BotInvalid(
            f"bot id '{value}' is reserved; choose a different id",
            reason="reserved",
        )
    if creating and value in RESERVED_NEW:
        raise BotInvalid(
            f"bot id '{value}' is reserved; choose a different id",
            reason="reserved",
        )
    return value


def check_department_id(value: str, *, creating: bool = False) -> str:
    """Validate a department id and return it unchanged, or raise :class:`BotInvalid`."""
    if not isinstance(value, str) or ID_RE.match(value) is None:
        raise BotInvalid(
            f"invalid department id '{value}': "
            "use 2 to 32 lower-case letters, digits and single hyphens",
            reason="id",
        )
    if value in RESERVED:
        raise BotInvalid(
            f"department id '{value}' is reserved; choose a different id",
            reason="reserved",
        )
    if creating and value in RESERVED_NEW:
        raise BotInvalid(
            f"department id '{value}' is reserved; choose a different id",
            reason="reserved",
        )
    return value


def check_schedule_id(value: str) -> str:
    """Validate a schedule id and return it unchanged (Spec 32 section 5.9)."""
    if not isinstance(value, str) or ID_RE.match(value) is None:
        raise ScheduleInvalid(
            f"invalid schedule id '{value}': "
            "use 2 to 32 lower-case letters, digits and single hyphens",
            reason="id",
        )
    return value


def check_skill_name(value: str) -> str:
    """Validate a skill name and return it unchanged, or raise :class:`BotInvalid`."""
    if not isinstance(value, str) or SKILL_RE.match(value) is None:
        raise BotInvalid(
            f"invalid skill name '{value}': "
            "use 2 to 64 lower-case letters, digits and single hyphens",
            reason="name",
        )
    return value


def default_name(bot_id: str) -> str:
    """Convert an id like ``'risk-desk'`` into its default display name ``'Risk desk'``."""
    return bot_id.replace("-", " ").capitalize()


__all__ = [
    "ID_RE",
    "RESERVED",
    "RESERVED_NEW",
    "SKILL_RE",
    "check_bot_id",
    "check_department_id",
    "check_schedule_id",
    "check_skill_name",
    "default_name",
]
