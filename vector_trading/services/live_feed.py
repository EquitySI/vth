"""The feed of a live session (Spec 33 section 14.9): why no bar comes.

- LIV-R20: a feed that is tried again and gets no answer is one wait. Only a feed whose source
  answers is at work, so a wait goes on for as long as the source is away.

It sends nothing and asks no source and no venue: it reads the follow list.
"""

from __future__ import annotations

from typing import Final

from vector_trading.services import follows
from vector_trading.services.settings import Settings

__all__ = ["no_answer"]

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
