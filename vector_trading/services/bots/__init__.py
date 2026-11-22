"""Bot service foundational primitives: errors, id validation, atomic writes, lock, and paths."""

from __future__ import annotations

from vector_trading.services.bots._lock import bots_lock
from vector_trading.services.bots.atomic import atomic_write
from vector_trading.services.bots.errors import (
    BotBusy,
    BotConfirmRequired,
    BotConflict,
    BotError,
    BotExists,
    BotForbidden,
    BotInvalid,
    BotLimit,
    BotNotFound,
    DepartmentExists,
    DepartmentNotEmpty,
    DepartmentNotFound,
)
from vector_trading.services.bots.ids import (
    ID_RE,
    RESERVED,
    SKILL_RE,
    check_bot_id,
    check_department_id,
    check_skill_name,
    default_name,
)
from vector_trading.services.bots.paths import (
    Area,
    bot_dir,
    bots_root,
    confine,
    list_bot_ids,
)

__all__ = [
    "ID_RE",
    "RESERVED",
    "SKILL_RE",
    "Area",
    "BotBusy",
    "BotConfirmRequired",
    "BotConflict",
    "BotError",
    "BotExists",
    "BotForbidden",
    "BotInvalid",
    "BotLimit",
    "BotNotFound",
    "DepartmentExists",
    "DepartmentNotEmpty",
    "DepartmentNotFound",
    "atomic_write",
    "bot_dir",
    "bots_lock",
    "bots_root",
    "check_bot_id",
    "check_department_id",
    "check_skill_name",
    "confine",
    "default_name",
    "list_bot_ids",
]
