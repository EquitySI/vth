"""The journal of a live session, and the orders without a known result (Spec 33 section 14.9).

``<stem>.live.jsonl`` holds the events of the account's sessions and the results of settling. It
only grows, and a line is on disk before :meth:`Journal.append` returns. Only the process that
holds the runner lock writes it.

A process that dies while it writes leaves a cut line. That line was never confirmed, so the next
append ends it with a newline and gives its number (``seq``) to its own line. A reader leaves out
such a line. It knows it from a damaged one: a line holds one ``}``, its last character, so a cut
line has none, and a confirmed line that is gone leaves a gap in ``seq``.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Container, Iterable, Mapping
from pathlib import Path
from typing import Any, Final

from vector_trading.connectors import account_files
from vector_trading.connectors.send_journal import Reservation, answered
from vector_trading.connectors.service import AccountRef
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.live_session_base import (
    STATE,
    Files,
    SessionRefused,
    sync_folder,
)
from vector_trading.services.paper import _parse

__all__ = ["EVENTS", "RESULTS", "Journal", "of_a_session", "settled_at_venue", "unanswered"]

EVENTS: Final = frozenset({"started", "waiting", "resumed", "back", "stopped", "settled"})
#: How an order without an answer was settled.
RESULTS: Final = frozenset({"at_venue", "not_at_venue", "day_over", "by_person"})
_KEYS: Final = frozenset({"v", "seq", "at", "session", "event"})
_SETTLED: Final = _KEYS | {"client_order_id", "result", "venue_order_id"}
_BINARY: Final[int] = getattr(os, "O_BINARY", 0)


class Journal:
    """The journal of one account. ``lock`` is the runner lock; only :meth:`append` needs it."""

    def __init__(self, home: Path, ref: AccountRef, lock: FileLock | None = None) -> None:
        root = Path(home) / "connectors"
        self.ref = ref
        self.path = account_files.account_file(root, ref.connector, ref.account, ".live.jsonl")
        self._lock, self._lock_path = lock, Files(home, ref).lock

    def read(self) -> list[dict[str, Any]]:
        """Every line, oldest first; ``LIVE_SESSION_STATE`` when one is damaged or missing."""
        return self._parsed(self._bytes())

    def settled(self) -> dict[str, dict[str, Any]]:
        """The ``settled`` line of each order id. The first line of an id counts."""
        found: dict[str, dict[str, Any]] = {}
        for line in self.read():
            if line["event"] == "settled":
                found.setdefault(line["client_order_id"], line)
        return found

    def append(self, event: Mapping[str, Any]) -> dict[str, Any]:
        """Add one event: ``at``, ``session``, ``event``, and for ``settled`` its own keys."""
        if self._lock is None or not self._lock.held or self._lock.path != self._lock_path:
            raise RuntimeError("only the process that holds the runner lock writes the journal")
        data = self._bytes()
        line = {**event, "v": 1, "seq": len(self._parsed(data)) + 1}
        _check(line)
        text = json.dumps(line, sort_keys=True, separators=(",", ":"))
        left = memoryview(
            (b"\n" if data and not data.endswith(b"\n") else b"")
            + (text[:-1].replace("}", "\\u007d") + "}\n").encode()
        )
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        created = not self.path.exists()
        flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | _BINARY
        descriptor = os.open(self.path, flags, 0o600)
        try:
            while left:
                left = left[os.write(descriptor, left) :]
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        if created:
            sync_folder(self.path.parent)
        return line

    def _bytes(self) -> bytes:
        try:
            return self.path.read_bytes()
        except FileNotFoundError:
            return b""
        except OSError as exc:
            raise self._damaged(f"cannot be read ({type(exc).__name__})") from None

    def _parsed(self, data: bytes) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        for number, raw in enumerate(data.split(b"\n"), start=1):
            try:
                line = json.loads(raw)
                _check(line)
            except (ValueError, KeyError, TypeError, RecursionError):
                if raw.endswith(b"}"):
                    raise self._damaged(f"has a damaged line {number}") from None
                continue  # cut while it was written; a confirmed line would leave a gap below
            if line["seq"] != len(found) + 1:
                raise self._damaged(f"misses a line before line {number}")
            found.append(line)
        return found

    def _damaged(self, problem: str) -> SessionRefused:
        return SessionRefused(
            STATE,
            f"the session journal {self.path.name} in the connectors folder of the vth home "
            f"{problem}, so it is not known which orders were settled. Nothing was sent. Check "
            f"'vth connectors orders {self.ref.key}' and the venue's open orders, then move the "
            "file away.",
        )


def _check(line: Any) -> None:
    """Raise unless ``line`` is a whole journal line."""
    settled = line["event"] == "settled"
    texts = [line["session"]]
    if settled:
        texts += [line["client_order_id"], line["venue_order_id"] or "-"]
    if (
        set(line) != (_SETTLED if settled else _KEYS)
        or (type(line["v"]), line["v"]) != (int, 1)
        or type(line["seq"]) is not int
        or line["event"] not in EVENTS
        or not all(isinstance(text, str) and text for text in texts)
        or (settled and line["result"] not in RESULTS)
    ):
        raise ValueError("not a line of the session journal")
    _parse(line["at"])


def of_a_session(ref: AccountRef, order_id: str) -> bool:
    """Whether the id has the form of a runner's order, ``<connector>-<account>-<bar>-...``. The
    orders of ``vth live run`` have it too."""
    return re.match(re.escape(f"{ref.connector}-{ref.account}-") + r"\d+-", order_id) is not None


def unanswered(
    sends: Mapping[str, Reservation], audit: Iterable[Mapping[str, Any]], journal: Journal
) -> list[str]:
    """The runner's order ids without a known result, in the order they were handed over.

    ``sends`` is the send journal and ``audit`` the rows of the order audit. A result is one that
    the audit holds (``send_journal.answered``) or a ``settled`` line. It is worked out from the
    files each time, so no crash can lose it; whatever cannot be read as a result leaves the order
    here.
    """
    known = answered(audit) | set(journal.settled())
    return [
        order_id
        for order_id in sends
        if of_a_session(journal.ref, order_id) and order_id not in known
    ]


def settled_at_venue(
    settled: Mapping[str, Mapping[str, Any]], taken: Container[str]
) -> dict[str, str]:
    """Order id -> the venue's id, of each order settled as ``at_venue`` (SEND-R12).

    A venue id gives one name at most: one that an acknowledgement has (``taken``) stays with that
    order, and one that two ``settled`` lines have names neither.
    """
    owners: dict[str, list[str]] = {}
    for order_id, line in settled.items():
        if line["result"] == "at_venue" and line["venue_order_id"]:
            owners.setdefault(line["venue_order_id"], []).append(order_id)
    return {
        ids[0]: venue_id
        for venue_id, ids in owners.items()
        if len(ids) == 1 and venue_id not in taken
    }
