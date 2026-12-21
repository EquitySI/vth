"""Exception classes for bot, department, schedule, command and secret operations (Spec 31 section
7.5, Spec 32 sections 7.8, 7.9 and 10.14)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from vector_trading._core import ConfigError
else:
    from vector_trading.errors import ConfigError


class BotError(ConfigError):
    """Base class for bot and department errors, subclassing :class:`ConfigError`."""

    code: str = "CONFIG_ERROR"
    details: dict[str, str]
    problems: list[tuple[str, str]]

    def __init__(
        self,
        message: str = "",
        details: Mapping[str, str] | None = None,
        *,
        reason: str | None = None,
        **extra: str,
    ) -> None:
        super().__init__(message)
        merged: dict[str, str] = {}
        if details is not None:
            for key, value in details.items():
                merged[str(key)] = str(value)
        if reason is not None:
            merged["reason"] = str(reason)
        for key, value in extra.items():
            merged[str(key)] = str(value)
        self.details = merged
        self.problems = []

    @property
    def reason(self) -> str | None:
        """Return the ``reason`` entry from ``details`` when present."""
        return self.details.get("reason")


class BotNotFound(BotError):
    """Raised when a bot directory with ``bot.json`` does not exist for an id."""

    code: str = "BOT_NOT_FOUND"


class BotExists(BotError):
    """Raised when creating a bot whose id already exists."""

    code: str = "BOT_EXISTS"


class BotInvalid(BotError):
    """Raised when an id, name, schema, front-matter, content, or option is invalid."""

    code: str = "BOT_INVALID"


class BotLimit(BotError):
    """Raised when a bot, department, skill, memory, or file limit is exceeded."""

    code: str = "BOT_LIMIT"


class BotForbidden(BotError):
    """Raised when path confinement, Father protection, or scope rules forbid an action."""

    code: str = "BOT_FORBIDDEN"


class BotConfirmRequired(BotError):
    """Raised when a Father command requires user confirmation or PC execution."""

    code: str = "BOT_CONFIRM_REQUIRED"


class BotConflict(BotError):
    """Raised when ``--if-match`` does not match the current file SHA-256 digest."""

    code: str = "BOT_CONFLICT"


class BotBusy(BotError):
    """Raised when acquiring the bots write lock times out."""

    code: str = "BOT_BUSY"

    def __init__(
        self,
        message: str = "another vth process is changing bots; try again",
        details: Mapping[str, str] | None = None,
        *,
        reason: str | None = None,
        **extra: str,
    ) -> None:
        super().__init__(message, details, reason=reason, **extra)


class DepartmentNotFound(BotError):
    """Raised when a department id is unknown."""

    code: str = "DEPARTMENT_NOT_FOUND"


class DepartmentExists(BotError):
    """Raised when creating a department whose id already exists."""

    code: str = "DEPARTMENT_EXISTS"


class DepartmentNotEmpty(BotError):
    """Raised when deleting a non-empty department without ``--move-to`` or ``--force``."""

    code: str = "DEPARTMENT_NOT_EMPTY"


class ScheduleNotFound(BotError):
    """Raised when a bot has no schedule with the requested id."""

    code: str = "SCHEDULE_NOT_FOUND"

    def __init__(self, schedule_id: str, bot_id: str) -> None:
        super().__init__(f"schedule '{schedule_id}' of bot '{bot_id}' not found")


class ScheduleExists(BotError):
    """Raised when creating a schedule whose id already exists for the bot."""

    code: str = "SCHEDULE_EXISTS"

    def __init__(self, schedule_id: str, bot_id: str) -> None:
        super().__init__(f"schedule '{schedule_id}' of bot '{bot_id}' already exists")


class ScheduleInvalid(BotError):
    """Raised when a schedule id, name, prompt, trigger, option, file or version is invalid."""

    code: str = "SCHEDULE_INVALID"


class ScheduleLimit(BotError):
    """Raised when a per-bot or total schedule limit is exceeded (``details.limit``)."""

    code: str = "SCHEDULE_LIMIT"


class ScheduleBusy(BotError):
    """Raised when a run overlaps, every run slot is busy, or another scheduler holds the home."""

    code: str = "SCHEDULE_BUSY"


class CommandNotFound(BotError):
    """Raised when a bot has no registered command with the requested name."""

    code: str = "COMMAND_NOT_FOUND"

    def __init__(self, name: str, bot_id: str) -> None:
        super().__init__(f"command '{name}' of bot '{bot_id}' is not registered")


class CommandChanged(BotError):
    """Raised when a pinned file or the definition of a command changed since it was registered.

    The command does not run; the person registers it again from a terminal.
    """

    code: str = "COMMAND_CHANGED"


class CommandInvalid(BotError):
    """Raised when a command definition, name, path, argument or output is invalid."""

    code: str = "COMMAND_INVALID"


class CommandInUse(BotError):
    """Raised when removing a command that a schedule of the bot still runs."""

    code: str = "COMMAND_IN_USE"


class SecretMissing(BotError):
    """Raised when a command needs a bot secret that is not stored."""

    code: str = "SECRET_MISSING"


__all__ = [
    "BotBusy",
    "BotConfirmRequired",
    "BotConflict",
    "BotError",
    "BotExists",
    "BotForbidden",
    "BotInvalid",
    "BotLimit",
    "BotNotFound",
    "CommandChanged",
    "CommandInUse",
    "CommandInvalid",
    "CommandNotFound",
    "DepartmentExists",
    "DepartmentNotEmpty",
    "DepartmentNotFound",
    "ScheduleBusy",
    "ScheduleExists",
    "ScheduleInvalid",
    "ScheduleLimit",
    "ScheduleNotFound",
    "SecretMissing",
]
