"""The records of the chat store: sessions, messages, the defaults of a Home session and what a
chat is doing (``work``, Spec 29 section 5.4).

``work`` holds fixed words only: a state, an activity made from a tool's name, times and the path of
a registered command. No chat text, title, command line or file path gets into it.
"""

from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from types import TracebackType
from typing import Any, Final

from vector_trading.errors import CancelledError
from vector_trading.services.job_registry import HEARTBEAT_SECONDS, STALE_SECONDS, pid_alive

__all__ = [
    "HOME_TITLE",
    "HomeDefaults",
    "Message",
    "Session",
    "TurnWork",
    "activity_of",
    "need_confirm",
    "parse_stamp",
    "running_turn",
    "shown_work",
    "stamp",
    "stored_work",
]

HOME_TITLE = "Home"

#: The activity of a tool, by its name in lower case; any other tool is ``tool``.
_TOOL_ACTIVITY: Final = {
    name: activity
    for activity, names in {
        "reading": "read read_file notebookread view cat",
        "searching": "grep glob find search ls list toolsearch search_files",
        "editing": "edit write multiedit notebookedit apply_patch patch write_file edit_file",
        "command": "bash shell exec terminal run_command bashoutput killshell",
        "web": "websearch webfetch web_search web_fetch fetch browser",
        "agent": "task agent",
    }.items()
    for name in names.split()
}
#: The most often a turn writes a new activity.
STEP_SECONDS: Final = 1.0


def stamp(moment: datetime) -> str:
    """A UTC second-resolution timestamp, ``YYYY-MM-DDTHH:MM:SSZ``."""
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_stamp(value: str) -> datetime | None:
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


@dataclass(frozen=True)
class HomeDefaults:
    """The harness, model and reasoning a new Home session starts with."""

    harness: str
    model: str
    reasoning: str | None = None


@dataclass(frozen=True)
class Session:
    """A chat session with an agent CLI harness."""

    id: str
    harness: str
    model: str
    conversation_id: str | None
    title: str
    created_at: str
    updated_at: str
    message_count: int = 0
    reasoning: str | None = None
    bot_id: str | None = None
    schedule_id: str | None = None
    home: bool = False
    home_until: str | None = None
    #: The conversation was left by a turn that was stopped or failed, and no turn on it has
    #: ended well since. vth's own mark, never shown (Spec 29 section 6).
    conversation_cut: bool = False
    #: What the chat is doing, as ``shown_work`` gives it; ``None`` before its first turn.
    work: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "harness": self.harness,
            "model": self.model,
            "reasoning": self.reasoning,
            "conversation_id": self.conversation_id,
            "title": self.title,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "message_count": self.message_count,
            "bot_id": self.bot_id,
            "home": self.home,
            "home_until": self.home_until,
            "work": self.work,
            "schedule_id": self.schedule_id,
        }


@dataclass(frozen=True)
class Message:
    """A single message within a chat session."""

    id: str
    session_id: str
    role: str
    content: str
    created_at: str
    usage: dict[str, Any] | None = None
    harness: str | None = None
    model: str | None = None
    context: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "session_id": self.session_id,
            "role": self.role,
            "content": self.content,
            "created_at": self.created_at,
            "usage": self.usage,
            "harness": self.harness,
            "model": self.model,
            "context": self.context,
        }


def stored_work(raw: str | None) -> dict[str, Any] | None:
    """The work as ``sessions.work_json`` keeps it; ``None`` for a chat that has none."""
    try:
        work = json.loads(raw) if raw else None
    except ValueError:
        return None
    return work if isinstance(work, dict) else None


def shown_work(
    raw: str | None, now: datetime, alive: Callable[[int], bool] = pid_alive
) -> dict[str, Any] | None:
    """The work a client reads: ``state``, ``activity``, ``since`` and ``needs``.

    A turn whose heartbeat is older than ``STALE_SECONDS`` and whose process is gone reads as
    ``failed``, the rule of the job registry. A turn that ended well with a need reads as
    ``waiting``.
    """
    work = stored_work(raw)
    if work is None:
        return None
    state, since, needs = work.get("state"), work.get("since"), work.get("needs")
    if state == "working":
        beat = parse_stamp(str(work.get("beat"))) or datetime.min.replace(tzinfo=UTC)
        if (now - beat).total_seconds() > STALE_SECONDS and not alive(int(work.get("pid") or 0)):
            state, since = "failed", work.get("beat")
    elif state == "done" and needs is not None:
        state = "waiting"
    activity = work.get("activity") if state == "working" else None
    return {"state": state, "activity": activity, "since": since, "needs": needs}


def running_turn(
    raw: str | None, now: datetime, alive: Callable[[int], bool] = pid_alive
) -> str | None:
    """The turn (the id of its question) that runs in a chat now, by the rule of ``shown_work``."""
    work, shown = stored_work(raw), shown_work(raw, now, alive)
    return str(work.get("turn")) if work and shown and shown["state"] == "working" else None


def activity_of(event: dict[str, Any]) -> str | None:
    """The activity a driver's event shows, from its kind and the tool's name only; ``None`` for an
    event that says nothing about it. After a call ended the harness thinks again."""
    kind = event.get("event")
    if kind == "delta":
        return "writing"
    if kind == "reasoning":
        return "thinking"
    if kind not in ("tool", "agent"):
        return None
    if event.get("state") in ("done", "failed"):
        return "thinking"
    return (
        "agent" if kind == "agent" else _TOOL_ACTIVITY.get(str(event.get("name")).lower(), "tool")
    )


def need_confirm(
    command: str, moment: datetime
) -> Callable[[dict[str, Any] | None], dict[str, Any] | None]:
    """The change that stores that the person must confirm ``command``, a registered path."""
    needs = {"kind": "confirm", "command": command, "at": stamp(moment)}
    return lambda work: None if work is None else {**work, "needs": needs}


class TurnWork:
    """What one turn is doing, kept on its session while the block runs.

    Entering writes ``working``, leaving writes how the turn ended. In between a thread writes a new
    activity at most once a second and a heartbeat every ``HEARTBEAT_SECONDS``, so the turn never
    waits for the file. Of two turns in one chat the later one is shown: the earlier writes nothing
    more. A write that fails changes nothing for the turn.

    ``rows`` stores the items of the turn when they changed; the same thread calls it, as often.
    """

    def __init__(
        self,
        write: Callable[[Callable[[dict[str, Any] | None], dict[str, Any] | None]], None],
        turn: str,
        *,
        keep_needs: bool = False,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        rows: Callable[[], None] | None = None,
    ) -> None:
        self._write = write
        self._rows = rows
        self._turn = turn
        self._keep_needs = keep_needs
        self._clock = clock
        self._activity = "thinking"
        self._written = "thinking"
        self._beat_at = time.monotonic()
        self._ended = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="vt-chat-work", daemon=True)

    def _change(self, change: Callable[[dict[str, Any] | None], dict[str, Any] | None]) -> None:
        with contextlib.suppress(sqlite3.Error, OSError):
            self._write(change)

    def _update(self, **fields: Any) -> None:
        """Change the stored work while it is still this turn's and still running."""
        self._change(
            lambda work: (
                {**work, **fields}
                if work and work.get("turn") == self._turn and work.get("state") == "working"
                else None
            )
        )

    def __enter__(self) -> TurnWork:
        now = stamp(self._clock())
        self._change(
            lambda work: {
                "state": "working",
                "activity": self._activity,
                "since": now,
                "beat": now,
                "pid": os.getpid(),
                "turn": self._turn,
                "needs": work.get("needs") if work and self._keep_needs else None,
            }
        )
        self._thread.start()
        return self

    def saw(self, event: dict[str, Any]) -> None:
        self._activity = activity_of(event) or self._activity

    def step(self) -> None:
        """Write the rows and the activity if they changed, or the heartbeat if it is due."""
        if self._rows is not None:
            with contextlib.suppress(sqlite3.Error, OSError):
                self._rows()
        activity = self._activity
        due = time.monotonic() - self._beat_at >= HEARTBEAT_SECONDS
        if activity == self._written and not due:
            return
        self._update(activity=activity, beat=stamp(self._clock()))
        self._written, self._beat_at = activity, time.monotonic()

    def _loop(self) -> None:
        while not self._ended.wait(STEP_SECONDS):
            self.step()

    def __exit__(
        self,
        kind: type[BaseException] | None,
        exc: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        self._ended.set()
        # A person who stopped the turn or closed its reader is not told that it failed.
        stopped = kind is None or issubclass(
            kind, CancelledError | BrokenPipeError | KeyboardInterrupt
        )
        state = "done" if stopped else "failed"
        self._update(state=state, activity=None, since=stamp(self._clock()))
        self._thread.join(timeout=STEP_SECONDS)
