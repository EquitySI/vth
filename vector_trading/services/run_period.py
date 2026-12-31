"""Whether the end of a stored run's period names its time zone (``runs show``, ``end_zone``).

Before FINAL-7505 an end without an offset was a time of the computer that made the run, and no
one wrote down which zone that was. Such a run keeps its result and its row; what is known about
its end is worked out here at each read, from the inputs it was stored with.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from vector_trading.services.store import Store

__all__ = ["end_zone"]

#: The kinds of runs whose request has a ``range``; a fit and a holdout look have days instead.
KINDS = ("backtest", "optimization", "optimize", "compare")


def end_zone(store: Store, run: dict[str, Any]) -> str | None:
    """``"known"`` when the end of the run has an offset, ``"unknown"`` when it has none, and
    ``None`` when no end was given, the run did not succeed or it has no ``range`` (a book)."""
    if run.get("state") != "succeeded" or run.get("kind") not in KINDS:
        return None
    inputs = store.run_inputs(run["id"])
    if inputs is None:  # a run stored without them: what the person typed
        inputs = (run.get("request") or {}).get("range") or {}
    end = inputs.get("to")
    if not end:
        return None
    return "known" if _has_offset(str(end)) else "unknown"


def _has_offset(text: str) -> bool:
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).tzinfo is not None
    except ValueError:
        return False
