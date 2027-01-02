"""The ``EXEC_*`` errors of Spec 35 section 13, and what a run of an execution profile reports.

Every error subclasses :class:`ExecutionError`, which subclasses ``VectorTradingError``; the
``code`` reaches the CLI unchanged and every one exits 1, but :class:`RunStopped`, which is
``CANCELLED`` and exits 4. ``details`` is JSON-native only.
"""

from __future__ import annotations

from typing import Any, ClassVar

from vector_trading.errors import ConfigError, VectorTradingError

__all__ = [
    "ExecutionError",
    "ExecutionNoProfile",
    "ExecutionNoQuote",
    "ExecutionParam",
    "ExecutionParentConflict",
    "ExecutionPluginError",
    "ExecutionProfileAlgo",
    "ExecutionProfileBar",
    "ExecutionProfileInvalid",
    "ExecutionProfileMissing",
    "ExecutionRuleData",
    "ExecutionRuleSlice",
    "ExecutionRuleTime",
    "ExecutionRuleVolume",
    "ExecutionSliceTooSmall",
    "ExecutionSuperseded",
    "ExecutionUnfilled",
    "RunStopped",
    "error_entry",
]


class ExecutionError(VectorTradingError):  # type: ignore[misc]  # _core.errors is a stub ModuleType
    """Base class of every executor error; ``details`` is JSON-native only."""

    code: ClassVar[str] = "EXEC_ERROR"
    exit_code: ClassVar[int] = 1

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.details: dict[str, Any] = dict(details or {})

    def to_dict(self) -> dict[str, Any]:
        """The ``error`` object of a ``--json`` document."""
        return {
            "code": self.code,
            "message": str(self),
            "exit_code": self.exit_code,
            "details": self.details,
        }


class ExecutionParam(ExecutionError):
    """A parent field, an option or a window the algorithm refuses; ``details.field`` names it."""

    code = "EXEC_PARAM"


class ExecutionNoQuote(ExecutionError):
    """No usable touch: unsupported, missing, stale or inverted; nothing is submitted."""

    code = "EXEC_NO_QUOTE"


class ExecutionNoProfile(ExecutionError):
    """Too few VWAP sessions, or a bucket with no volume; ``details`` names both."""

    code = "EXEC_NO_PROFILE"


class ExecutionSliceTooSmall(ExecutionError):
    """A planned slice is below ``min_qty`` or ``min_notional``; ``details.max_n`` is the fix."""

    code = "EXEC_SLICE_TOO_SMALL"


class ExecutionParentConflict(ExecutionError):
    """The persisted plan cannot be reused: a different hash or an unreadable row, zero sends."""

    code = "EXEC_PARENT_CONFLICT"


class ExecutionPluginError(ExecutionError):
    """An external algorithm failed the seam (Spec 35 section 12); EXE-04 owns discovery."""

    code = "EXEC_PLUGIN"


class ExecutionProfileInvalid(ExecutionError, ConfigError):  # type: ignore[misc]
    """An execution profile that is incomplete, contradicts itself or was changed after it was
    stored (Spec 44); ``details.field`` names the field and ``details.allowed`` what it may be. It
    is a ``ConfigError`` too, so an install, a check and a page treat it as any other bad file."""

    code = "EXEC_PROFILE_INVALID"


class ExecutionProfileMissing(ExecutionError):
    """The chosen execution profile, or its version, is not on this computer (Spec 44 section 12).
    No other one takes its place."""

    code = "EXEC_PROFILE_MISSING"


class ExecutionProfileAlgo(ExecutionError):
    """The algorithm of an execution profile is not installed, has another major version, follows no
    execution profiles or refuses the options."""

    code = "EXEC_PROFILE_ALGO"


class ExecutionProfileBar(ExecutionError):
    """No bar of the strategy closes while trading time of the execution profile is left, so no
    order of a bar would ever go out (Spec 44 section 15)."""

    code = "EXEC_PROFILE_BAR"


class ExecutionRuleTime(ExecutionError):
    """No trading time of the execution profile is left on this trading day."""

    code = "EXEC_RULE_TIME"


class ExecutionRuleSlice(ExecutionError):
    """The largest slice of the execution profile is below the smallest order of the venue."""

    code = "EXEC_RULE_SLICE"


class ExecutionRuleVolume(ExecutionError):
    """The execution profile has a share of the volume and the 1-minute bars are not here."""

    code = "EXEC_RULE_VOLUME"


class ExecutionRuleData(ExecutionError):
    """The venue gives no quote for the symbol, or none that the execution profile takes."""

    code = "EXEC_RULE_DATA"


class ExecutionSuperseded(ExecutionError):
    """The run of a live session is over: the newest bar wants something else, or the session
    ended. Nothing of it is sent any more."""

    code = "EXEC_SUPERSEDED"


class ExecutionUnfilled(ExecutionError):
    """The window ended (or the plan finished) below ``qty``; ``details`` is the full report."""

    code = "EXEC_UNFILLED"


class RunStopped(ExecutionError):
    """A person stopped the run, and nothing of it is open any more."""

    code = "CANCELLED"
    exit_code = 4


def error_entry(error: VectorTradingError) -> dict[str, Any]:
    """An error as a row of the report."""
    return {
        "code": str(getattr(error, "code", "EXEC_ERROR")),
        "message": str(error),
        "details": dict(getattr(error, "details", {})),
        "exit_code": int(getattr(error, "exit_code", 1)),
    }
