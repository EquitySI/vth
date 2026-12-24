"""What each error means to a live session, and how long it waits (Spec 33 section 14.9).

- LIV-R8: every code gives one action. A code that is not in the table ends the session.
- LIV-R9: the pauses between failed reads, and the end after 24 hours of them.

Both are calculations: nothing here reads a file, a clock of its own or a venue.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Final, Literal

from vector_trading.services.live_session_base import TIMEOUT

__all__ = ["NOT_PLACED", "Action", "Pauses", "action"]


@dataclass(frozen=True)
class Action:
    """What the session does after an error.

    ``reason`` is the ``wait.reason`` a person sees meanwhile. ``settle``: an order may be at the
    venue, so its result is read before anything new is decided.
    """

    kind: Literal["go_on", "wait", "settle", "end"]
    reason: Literal["VENUE", "SIGN_IN", "SETTLING"] | None = None
    settle: bool = False


_GO_ON: Final = Action("go_on")
_END: Final = Action("end")
_SETTLE: Final = Action("settle", "SETTLING", settle=True)

#: The venue or vth refused the order, so it is known not to be at the venue.
NOT_PLACED: Final = frozenset({"ORDER_CONSTRAINT", "ORDER_REJECTED"})

#: Code: (nothing of the bar was handed over, an order was handed over and has no answer).
_TABLE: Final[dict[str, tuple[Action, Action]]] = {
    **dict.fromkeys(
        ("VENUE_UNAVAILABLE", "CONNECTOR_RATE_LIMITED"), (Action("wait", "VENUE"), _SETTLE)
    ),
    **dict.fromkeys(
        ("CONNECTOR_AUTH_REQUIRED", "CONNECTOR_AUTH_FAILED", "CONNECTOR_CHALLENGE_EXPIRED"),
        (Action("wait", "SIGN_IN"), Action("wait", "SIGN_IN", settle=True)),
    ),
    # ``TIMEOUT`` is the code of a bar over its time; every other ``LIVE_SESSION_*`` ends.
    **dict.fromkeys(("ORDER_UNKNOWN", TIMEOUT), (_SETTLE, _SETTLE)),
    **dict.fromkeys(NOT_PLACED, (_GO_ON, _GO_ON)),
}


def action(code: str, handed_over: bool) -> Action:
    """The one action for ``code``. ``handed_over``: an order of the bar has no answer yet."""
    return _TABLE.get(code, (_END, _END))[bool(handed_over)]


class Pauses:
    """The pauses between reads that fail one after the other (LIV-R9).

    ``monotonic`` counts seconds and never goes back. After a failed read: ``failed()`` and wait
    that long. Before the next read: ``over()``, and no read when it is true. After a good read:
    ``good()``.
    """

    FIRST: Final = 5.0
    LONGEST: Final = 300.0
    #: The longest pause a venue may ask for with ``retry_after``.
    LONGEST_ASKED: Final = 900.0
    END: Final = 24 * 3600.0

    def __init__(self, monotonic: Callable[[], float]) -> None:
        self._monotonic = monotonic
        self._since: float | None = None
        self._count = 0

    def failed(self, retry_after: Any = None) -> float | None:
        """The seconds to wait after one more failed read; ``None`` when the session ends."""
        if self._since is None:
            self._since = self._monotonic()
        if self.over():
            return None
        # The exponent is bounded: a day of failures is far more than ``2.0**1024`` allows.
        pause = min(self.LONGEST, self.FIRST * 2.0 ** min(self._count, 10))
        self._count += 1
        if type(retry_after) in (int, float) and retry_after > pause:
            pause = float(min(self.LONGEST_ASKED, retry_after))
        return pause

    def over(self) -> bool:
        """Whether 24 hours have passed since the first failed read without a good one."""
        return self._since is not None and self._monotonic() - self._since >= self.END

    def good(self) -> None:
        """A read succeeded: the next failed one counts as the first again."""
        self._since, self._count = None, 0
