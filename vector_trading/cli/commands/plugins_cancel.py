"""A cancelled command says one thing: "Cancelled. Nothing was changed.", exit code 4.

``asking`` is for the questions of ``plugins``, ``runs delete`` and ``bots secrets set``: one Ctrl-C
ends them. ``change`` is for the work of ``vth plugins``: a Ctrl-C also stops the git or pip that
runs, which must not read as a failure of the network or of the sign-in. When the Ctrl-C came after
the change had begun, that is said instead, because then "nothing was changed" may be wrong.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from vector_trading.cli.runner import Env
from vector_trading.errors import CancelledError, VectorTradingError

__all__ = ["BEGUN", "CANCELLED", "Progress", "asking", "change"]

CANCELLED = "Cancelled. Nothing was changed."
BEGUN = "Cancelled while the change was made. See what is installed now: vth plugins list"

Progress = Callable[..., None]


@contextmanager
def asking(env: Env) -> Iterator[None]:
    """Around the questions of a command that has changed nothing yet: a Ctrl-C cancels it."""
    from vector_trading.cli.commands import connectors

    try:
        with connectors._prompting(env):
            yield
    except CancelledError:
        raise CancelledError(CANCELLED) from None


def change(env: Env, work: Callable[[Progress], dict[str, Any]]) -> dict[str, Any]:
    """The document of ``work``, which gets the progress to report to. After a Ctrl-C ``work`` stops
    at its next stage, and what it raises or reports as failed is the cancel. Work that ended all
    the same gives its document."""
    begun = False

    def progress(stage: str, percent: float, label: str = "", **info: Any) -> None:
        nonlocal begun
        # A dataset downloads in its stage ``install``: the file is written once the symbols of the
        # result are known (``plugin_change_rules.Job.step`` has the same rule).
        downloads = label == "downloading" or "rows" in info
        writes = info.get("symbols") is not None if downloads else stage in ("install", "verify")
        if env.cancel.cancelled and (stage in ("resolve", "inspect") or not (begun or writes)):
            raise CancelledError(BEGUN if begun else CANCELLED)  # begun: an earlier one of a set
        begun = begun or writes
        env.progress(stage, percent, label, **info)

    try:
        document = work(progress)
    except (VectorTradingError, OSError):
        if not env.cancel.cancelled:
            raise
        raise CancelledError(BEGUN if begun else CANCELLED) from None
    if env.cancel.cancelled and document.get("status") in ("check_failed", "failed"):
        raise CancelledError(BEGUN if begun else CANCELLED)
    return document
