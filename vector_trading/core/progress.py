"""Progress tracking and cooperative cancellation primitives."""

from collections.abc import Callable
from dataclasses import dataclass

__all__ = ["CancelToken", "ProgressCallback", "ProgressEvent"]


@dataclass(frozen=True)
class ProgressEvent:
    """Progress event emitted during long-running tasks."""

    stage: str
    done: float
    total: float | None
    percent: float
    label: str | None = None
    message: str | None = None


ProgressCallback = Callable[[ProgressEvent], None]


class CancelToken:
    """Cooperative cancellation token passed to long-running operations."""

    def cancel(self) -> None:
        """Trigger cancellation."""
        raise NotImplementedError("CancelToken.cancel is not yet implemented")

    @property
    def cancelled(self) -> bool:
        """Return True if cancellation has been requested."""
        raise NotImplementedError("CancelToken.cancelled is not yet implemented")

    def check(self) -> None:
        """Raise CancelledError if cancellation has been requested."""
        raise NotImplementedError("CancelToken.check is not yet implemented")

    def wait(self, seconds: float) -> bool:
        """Wait up to seconds; returns True immediately if cancelled."""
        raise NotImplementedError("CancelToken.wait is not yet implemented")
