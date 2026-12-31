"""The feed of a live session (Spec 33 section 14.9): why no bar comes, and the bars nobody saw.

- LIV-R20: a feed that is tried again and gets no answer is one wait. Only a feed whose source
  answers is at work, so a wait goes on for as long as the source is away.
- LIV-R33: a bar that closed while the process of a session was away is named in the log and counted
  once, and is never decided.

It sends nothing and asks no source and no venue: it reads the follow list and the session's state.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from vector_trading.services import follows
from vector_trading.services.paper import DatasetFeed, _iso, _parse
from vector_trading.services.settings import Settings

if TYPE_CHECKING:
    from vector_trading.services.live_wait import Waiting

__all__ = ["name_unseen", "no_answer"]

_LIST: Final = "'vth data follow --list'"


def no_answer(settings: Settings, dataset: str, intervals: int) -> str | None:
    """Why no bar of ``dataset`` came for that many intervals; ``None`` while its source answers, as
    in a quiet market. The words of the source are not in it: they may name anything."""
    try:
        found = follows.listing(settings)
    except Exception:  # a list that cannot be read keeps nothing current
        why = f"the follow list cannot be read. See {_LIST}."
    else:
        state = next((row["state"] for row in found["items"] if row["dataset"] == dataset), None)
        if state == "running":
            return None
        if state is None:
            why = f"nothing follows it. Run 'vth data follow {dataset}' and keep vth serve running."
        elif not found["running"]:
            why = "no vth serve runs, so its feed does not either. Start vth serve; the feed then "
            why += "goes on by itself."
        else:
            why = "its feed gets no data now and tries again by itself. Check the network of this "
            why += f"PC; {_LIST} shows the last error."
    return f"No bar of '{dataset}' came for {intervals} intervals: {why}"


def name_unseen(session: Waiting, feed: DatasetFeed) -> None:
    """Name and count the bars that closed while the process of ``session`` was away. They are the
    history of ``feed`` by now, so none is decided.

    The log has its line before the state has the number: a process that dies between the two names
    the bars again, and counts them once.
    """
    state = session.state
    marks = [state["started_at"], state["unseen_to"], (state["bar"] or {}).get("at")]
    known = max(_parse(mark) for mark in marks if mark is not None)
    bars = sorted(bar for bar in feed.seen if bar > known)
    if not bars:
        return
    first, last = _iso(bars[0]), _iso(bars[-1])
    why = "closed while the process of the session was away"
    named = f"bar {first} skipped it {why}"
    if len(bars) > 1:
        named = f"bars {first} to {last} skipped {len(bars)} bars {why}"
    session.emit("unseen", {**session._shown(), "unseen": named})
    state["counts"]["skipped"] += len(bars)
    state["unseen_to"] = last
    session.files.write(state)
