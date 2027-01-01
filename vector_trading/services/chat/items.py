"""The transcript items of a chat turn: reasoning, tool calls, agent messages and notices.

The plugin of a harness says what its program did in the events of ``harness_contract``, and
``harness_driver`` turns them into those of the app; a harness that tells no steps sends text only.
``vth chat send`` passes each event through a ``Transcript``, which cleans it, streams it and keeps
the turn's items:

- at most ``MAX_ITEMS`` items a turn, each at most ``MAX_ITEM_BYTES`` bytes of JSON;
- every text redacted the way page context is: a line that looks like a secret is removed, an
  absolute path becomes home-relative or its file name, and token-shaped words become
  ``[redacted]``. A field's text is cut after the redaction, and the word a long text is cut in
  before it is dropped, so no part of a secret is kept;
- a stopped turn ends with the notice ``Stopped by you``.

The items are stored on the turn's user message (``messages.items_json``), so a stopped turn,
which stores no reply, keeps them too. They are stored while the turn runs as well, so another
window sees them (Spec 29 section 5.4).

An ``agent`` item of ``vth chat send --bot`` is a hand-over (``handover.py``). It is stored with the
message read from the command, not the command, and with ``asked``, the question the send stored,
once that is known. A reader gets the text of that question and its chat as ``session_id``.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import re
import sqlite3
import threading
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from vector_trading.services.chat import handover
from vector_trading.services.chat.page_context import SECRET_LINE, _plain_paths, _secret
from vector_trading.services.chat.records import running_turn, stamp
from vector_trading.services.chat.redact import redact

__all__ = [
    "ITEM_EVENTS",
    "MAX_ITEMS",
    "MAX_ITEM_BYTES",
    "STOPPED",
    "Transcript",
    "session_items",
]

MAX_ITEMS = 200
MAX_ITEM_BYTES = 4096
STOPPED = "Stopped by you"
ITEM_EVENTS = frozenset({"reasoning", "tool", "agent", "notice"})

#: The most characters of each field kept before the 4 KiB cut.
_LIMITS = {"name": 80, "input": 300, "output": 1000, "reply": 1000, "text": 2000}
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_CUT = "…"
_TOOL_STATES = frozenset({"running", "done", "failed"})
_AGENT_STATES = {"running": "sent", "done": "replied", "failed": "failed"}


def _clean(text: str, home: Path | None) -> str:
    """``text`` safe to keep and show: redacted like page context, lines kept."""
    text = _CONTROL.sub("", text.replace("\r\n", "\n").replace("\t", " "))
    lines = [SECRET_LINE if _secret(line) else line for line in text.split("\n")]
    text = "\n".join(lines)
    if home is not None:
        text = _plain_paths(text, home)
    return redact(text).strip()


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: max(limit - 1, 0)] + _CUT


def _size(item: dict[str, Any]) -> int:
    return len(json.dumps(item, ensure_ascii=False).encode("utf-8"))


def _fit(item: dict[str, Any]) -> dict[str, Any]:
    """Shorten the longest text field until the item is at most ``MAX_ITEM_BYTES``."""
    while (excess := _size(item) - MAX_ITEM_BYTES) > 0:
        field = max(
            (k for k in _LIMITS if isinstance(item.get(k), str)), key=lambda k: len(item[k])
        )
        text = item[field]
        if not text:
            break
        # A character is 1 to 4 bytes of JSON and the cut mark is 3: removing excess / 4 + 5
        # characters always shortens the item and cuts at most a few bytes more than needed.
        item[field] = _cut(text, max(len(text) - excess // 4 - 4, 0))
    return item


def _field(value: Any, field: str, home: Path | None) -> str:
    """A field's text, cleaned and cut to its limit.

    Only twice the limit is read, so the redaction, whose key patterns slow down on a long run of
    key words, stays quick. The word the read cuts in two is dropped, so no part of a secret is
    left.
    """
    limit = _LIMITS[field]
    raw = str(value or "")
    if len(raw) <= 2 * limit:
        return _cut(_clean(raw, home), limit)
    head = raw[: 2 * limit]
    head = head[: max(head.rfind(space) for space in " \t\r\n") + 1]
    return _cut(_clean(head, home) + _CUT, limit)


def _shown_item(
    item: dict[str, Any], question: handover.Question | None, home: Path | None
) -> dict[str, Any]:
    """An item as every reader gets it: a hand-over says its message, never its command, and the
    chat it opened as ``session_id``. ``question`` is the one it stored, when that chat is there."""
    if item.get("kind") != "agent":
        return dict(item)
    shown = {key: value for key, value in item.items() if key != "asked"}
    if "asked" in item:
        if question is not None:
            shown["text"] = _field(question.content, "text", home)
    else:  # a subagent, or a hand-over stored before: its text is the command
        said = str(item.get("text", ""))
        send = handover.read_send(said)
        cut_before_bot = (
            send is not None
            and not send.bot
            and said.endswith(_CUT)
            and handover.ends_in_send(said)
        )
        if send is None or not (send.bot == item.get("name") or cut_before_bot):
            return {**shown, "session_id": None}
        shown["text"] = _field(send.message, "text", home)
    shown["text"] = shown.get("text") or f"A message to {item.get('name')}"
    shown["session_id"] = question.session_id if question else None
    return _fit(shown)


def _chats(
    items: list[dict[str, Any]],
    opened: list[handover.Question],
    printed: Mapping[str, str],
    home: Path | None,
) -> dict[str, tuple[str, bool]]:
    """``handover.match`` for the hand-overs of one turn that have no chat yet, over the questions
    of that turn that no other one has."""
    waiting = [
        handover.HandOver(
            item["id"], item["name"], item["text"], item["state"], printed.get(item["id"], "")
        )
        for item in items
        if item.get("asked", "") is None
    ]
    if not waiting:
        return {}
    taken = {item["asked"] for item in items if item.get("asked")}
    free = [question for question in opened if question.id not in taken]
    words = {question.id: _field(question.content, "text", home) for question in free}
    return handover.match(waiting, free, words)


class Transcript:
    """The items of one turn, in the order they first came.

    ``add`` takes a driver event and returns the cleaned item to stream, or None when the turn
    already has ``MAX_ITEMS`` items. An event whose ``key`` was seen before updates that item in
    place (a tool call's result), so it keeps its place and its id. A tool call whose start was
    seen gets ``ms``, how long it ran by ``ticks``, a clock that never goes back.

    ``opened`` reads the questions that the hand-overs of this turn stored; without it none gets a
    chat. One thread adds and another may store what is there (``save_changed``), so both take a
    lock.
    """

    def __init__(
        self,
        home: Path | None,
        clock: Callable[[], datetime],
        ticks: Callable[[], float] = time.monotonic,
        opened: Callable[[], list[handover.Question]] | None = None,
    ) -> None:
        self._home = home
        self._clock = clock
        self._ticks = ticks
        self._items: list[dict[str, Any]] = []
        self._keys: dict[str, int] = {}
        self._started: dict[str, float] = {}
        self._lock = threading.Lock()
        #: Held for a whole write, so an older state never replaces a newer one.
        self._writing = threading.Lock()
        self._changes = 0
        self._stored = 0
        self._opened = opened
        self._questions: dict[str, handover.Question] = {}  # as last read, by id
        self._printed: dict[str, str] = {}  # what each hand-over's command printed; never stored

    @property
    def items(self) -> list[dict[str, Any]]:
        with self._lock:
            return [self._shown(item) for item in self._items]

    def _shown(
        self, item: dict[str, Any], found: Mapping[str, tuple[str, bool]] | None = None
    ) -> dict[str, Any]:
        """``_shown_item`` with its chat, or else with the one ``found`` has for it."""
        guess = (found or {}).get(item["id"])
        question = item.get("asked") or (guess[0] if guess else "")
        return _shown_item(item, self._questions.get(question), self._home)

    def _claim(self, *, sure: bool) -> dict[str, tuple[str, bool]]:
        """Give the hand-overs of the turn their chats, with ``sure`` only those that cannot be
        another's; what ``match`` found."""
        if self._opened is None or not any(item.get("asked", "") is None for item in self._items):
            return {}
        try:
            opened = self._opened()
        except (sqlite3.Error, OSError):
            return {}  # the next event or the end of the turn tries again
        self._questions = {question.id: question for question in opened}
        found = _chats(self._items, opened, self._printed, self._home)
        for item in self._items:
            if item["id"] in found and (found[item["id"]][1] or not sure):
                item["asked"] = found[item["id"]][0]
                _fit(item)
                self._changes += 1
        return found

    def _text(self, value: Any, field: str) -> str:
        return _field(value, field, self._home)

    def _new(self, kind: str) -> dict[str, Any]:
        return {"id": str(len(self._items) + 1), "kind": kind, "at": stamp(self._clock())}

    def add(self, event: dict[str, Any]) -> dict[str, Any] | None:
        with self._lock:
            item = self._add(event)
            if item is None:
                return None
            self._changes += 1
            ended = "asked" in item and item["state"] != "sent"
            return self._shown(item, self._claim(sure=True) if ended else None)

    def _add(self, event: dict[str, Any]) -> dict[str, Any] | None:
        kind = str(event.get("event"))
        key = event.get("key")
        index = self._keys.get(str(key)) if key is not None else None
        if index is not None:
            item = self._items[index]
            self._update(item, event)
            self._items[index] = _fit(item)
            return dict(item)
        if len(self._items) >= MAX_ITEMS:
            return None
        if kind in ("tool", "agent") and not event.get("name"):
            return None  # the result of a call this turn never showed
        item = self._new(kind)
        if kind == "notice":
            item["text"] = self._text(event.get("message"), "text")
        elif kind == "reasoning":
            item["text"] = self._text(event.get("text"), "text")
        elif kind == "tool":
            item["name"] = self._text(event.get("name"), "name")
            item["input"] = self._text(event.get("input"), "input")
            item["state"] = "running"
            item["output"] = ""
            if event.get("state") not in ("done", "failed"):
                self._started[item["id"]] = self._ticks()
            self._update(item, event)
        elif kind == "agent":
            item["name"] = self._text(event.get("name"), "name")
            send = handover.read_send(str(event.get("text") or ""))
            if send is not None and send.bot == str(event.get("name")):  # a hand-over
                item["text"] = self._text(send.message, "text")
                item["asked"] = None
            else:
                item["text"] = self._text(event.get("text"), "text")
            item["state"] = "sent"
            item["reply"] = ""
            self._update(item, event)
        else:
            return None
        if key is not None:
            self._keys[str(key)] = len(self._items)
        self._items.append(_fit(item))
        return dict(item)

    def _update(self, item: dict[str, Any], event: dict[str, Any]) -> None:
        """A later event of the same item: a call's state and result, or a text written again."""
        if item["kind"] in ("reasoning", "notice"):
            text = event.get("text", event.get("message"))
            if text is not None:
                item["text"] = self._text(text, "text")
            return
        state = event.get("state")
        result = event.get("output", event.get("reply"))
        if item["kind"] == "tool":
            if state in _TOOL_STATES:
                item["state"] = state
            if state in ("done", "failed"):
                started = self._started.pop(item["id"], None)
                if started is not None:
                    item["ms"] = round((self._ticks() - started) * 1000)
            if result is not None:
                item["output"] = self._text(result, "output")
        elif item["kind"] == "agent":
            if state in _AGENT_STATES:
                item["state"] = _AGENT_STATES[state]
            if result is not None:
                item["reply"] = self._text(result, "reply")
                if "asked" in item:
                    self._printed[item["id"]] = str(result)

    def stop(self) -> None:
        """End the items with ``Stopped by you``; at the cap it takes the last item's place."""
        with self._lock:
            if len(self._items) >= MAX_ITEMS:
                self._items.pop()
            self._items.append({**self._new("notice"), "text": STOPPED})
            self._changes += 1

    def save(self, db_path: Path, message_id: str) -> None:
        """Store the items on the turn's user message at its end, with the chat of each hand-over;
        a turn with none stores nothing."""
        with self._lock:
            self._claim(sure=False)
        self._store(db_path, message_id)

    def _store(self, db_path: Path, message_id: str) -> None:
        with self._writing:
            with self._lock:
                changes = self._changes
                items = [dict(item) for item in self._items]
            if not items:
                return
            with contextlib.closing(sqlite3.connect(str(db_path))) as conn, conn:
                conn.execute(
                    "UPDATE messages SET items_json = ? WHERE id = ?;",
                    (json.dumps(items, ensure_ascii=False), message_id),
                )
            self._stored = changes

    def save_changed(self, db_path: Path, message_id: str) -> None:
        """Store the items while the turn runs, when one came or changed since the last time that
        ended well."""
        if self._changes != self._stored:
            self._store(db_path, message_id)


def session_items(
    db_path: Path, session_id: str, now: datetime | None = None, home: Path | None = None
) -> list[dict[str, Any]]:
    """Every stored item of a session, turn by turn, each with the ``message_id`` of its turn.

    A call stored as ``running`` whose turn no longer runs never ends: it is given as ``failed``.
    A hand-over of the running turn gets the chat it opened as soon as that can be told.
    """
    with contextlib.closing(sqlite3.connect(str(db_path))) as conn:
        work = conn.execute(
            "SELECT work_json FROM sessions WHERE id = ?;", (session_id,)
        ).fetchone()
        rows = conn.execute(
            "SELECT id, items_json FROM messages WHERE session_id = ? AND items_json IS NOT NULL "
            "ORDER BY created_at ASC;",
            (session_id,),
        ).fetchall()
        opened = handover.questions(conn, session_id)
    running = running_turn(work[0], now or datetime.now(UTC)) if work is not None else None
    asked = {question.id: question for question in opened}
    found: list[dict[str, Any]] = []
    for message_id, raw in rows:
        items = json.loads(raw)
        guessed: dict[str, tuple[str, bool]] = {}
        if message_id == running:
            printed = {item["id"]: item.get("reply", "") for item in items}
            mine = [question for question in opened if question.turn == running]
            guessed = _chats(items, mine, printed, home)
        for item in items:
            if item.get("state") == "running" and message_id != running:
                item["state"] = "failed"
            guess = guessed.get(item["id"])
            question = asked.get(item.get("asked") or (guess[0] if guess else ""))
            found.append({**_shown_item(item, question, home), "message_id": message_id})
    return found


def _vth_agent(command: str) -> str | None:
    """The agent a shell command sends a message to: ``vth chat send --bot ID``, else None."""
    send = handover.read_send(command)
    return send.bot if send and send.bot else None


def _reasoning(text: str) -> dict[str, Any]:
    """The event of a finished thinking block; the same text again is the same item."""
    digest = hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()[:16]
    return {"event": "reasoning", "key": f"r:{digest}", "text": text}
