"""The transcript items of a chat turn: reasoning, tool calls, agent messages and notices.

The ``claude``, ``codex`` and ``omp`` drivers turn their harness's stream into item events with
``claude_events``, ``codex_events`` and ``omp_events``; the other drivers send text only, and some
a notice. ``vth chat send``
passes each event through a ``Transcript``, which cleans it, streams it and keeps the turn's
items:

- at most ``MAX_ITEMS`` items a turn, each at most ``MAX_ITEM_BYTES`` bytes of JSON;
- every text redacted the way page context is: a line that looks like a secret is removed, an
  absolute path becomes home-relative or its file name, and token-shaped words become
  ``[redacted]``. A field's text is cut after the redaction, and the word a long text is cut in
  before it is dropped, so no part of a secret is kept;
- a stopped turn ends with the notice ``Stopped by you``.

The items are stored on the turn's user message (``messages.items_json``), so a stopped turn,
which stores no reply, keeps them too. They are stored while the turn runs as well, so another
window sees them (Spec 29 section 5.4).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import re
import shlex
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from vector_trading.services.chat.page_context import SECRET_LINE, _plain_paths, _secret
from vector_trading.services.chat.records import running_turn, stamp
from vector_trading.services.chat.redact import redact

__all__ = [
    "ITEM_EVENTS",
    "MAX_ITEMS",
    "MAX_ITEM_BYTES",
    "STOPPED",
    "Transcript",
    "claude_events",
    "codex_events",
    "omp_events",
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
#: Tools that start another agent: Claude Code's subagent tools.
_SUBAGENT_TOOLS = frozenset({"Task", "Agent"})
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


class Transcript:
    """The items of one turn, in the order they first came.

    ``add`` takes a driver event and returns the cleaned item to stream, or None when the turn
    already has ``MAX_ITEMS`` items. An event whose ``key`` was seen before updates that item in
    place (a tool call's result), so it keeps its place and its id. A tool call whose start was
    seen gets ``ms``, how long it ran by ``ticks``, a clock that never goes back.

    One thread adds and another may store what is there (``save_changed``), so both take a lock.
    """

    def __init__(
        self,
        home: Path | None,
        clock: Callable[[], datetime],
        ticks: Callable[[], float] = time.monotonic,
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

    @property
    def items(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(item) for item in self._items]

    def _text(self, value: Any, field: str) -> str:
        """A field's text, cleaned and cut to its limit.

        Only twice the limit is read, so the redaction, whose key patterns slow down on a long
        run of key words, stays quick. The word the read cuts in two is dropped, so no part of a
        secret is left.
        """
        limit = _LIMITS[field]
        raw = str(value or "")
        if len(raw) <= 2 * limit:
            return _cut(_clean(raw, self._home), limit)
        head = raw[: 2 * limit]
        head = head[: max(head.rfind(space) for space in " \t\r\n") + 1]
        return _cut(_clean(head, self._home) + _CUT, limit)

    def _new(self, kind: str) -> dict[str, Any]:
        return {"id": str(len(self._items) + 1), "kind": kind, "at": stamp(self._clock())}

    def add(self, event: dict[str, Any]) -> dict[str, Any] | None:
        with self._lock:
            item = self._add(event)
            if item is not None:
                self._changes += 1
            return item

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

    def stop(self) -> None:
        """End the items with ``Stopped by you``; at the cap it takes the last item's place."""
        with self._lock:
            if len(self._items) >= MAX_ITEMS:
                self._items.pop()
            self._items.append({**self._new("notice"), "text": STOPPED})
            self._changes += 1

    def save(self, db_path: Path, message_id: str) -> None:
        """Store the items on the turn's user message; a turn with none stores nothing."""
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
        """``save``, when an item came or changed since the last one that ended well."""
        if self._changes != self._stored:
            self.save(db_path, message_id)


def session_items(
    db_path: Path, session_id: str, now: datetime | None = None
) -> list[dict[str, Any]]:
    """Every stored item of a session, turn by turn, each with the ``message_id`` of its turn.

    A call stored as ``running`` whose turn no longer runs never ends: it is given as ``failed``.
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
    running = running_turn(work[0], now or datetime.now(UTC)) if work is not None else None
    found: list[dict[str, Any]] = []
    for message_id, raw in rows:
        for item in json.loads(raw):
            if item.get("state") == "running" and message_id != running:
                item["state"] = "failed"
            found.append({**item, "message_id": message_id})
    return found


# -- Claude Code -------------------------------------------------------------------------------


def _summary(name: str, value: Any) -> str:
    """One line that says what a tool call was asked to do."""
    if not isinstance(value, dict):
        return str(value or "")
    for field in ("command", "file_path", "path", "pattern", "url", "query", "description"):
        if isinstance(value.get(field), str):
            return str(value[field])
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _result_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [b.get("text", "") for b in content if isinstance(b, dict)]
        return "\n".join(p for p in parts if isinstance(p, str) and p)
    return ""


def _vth_agent(command: str) -> str | None:
    """The agent a shell command sends a message to: ``vth chat send --bot ID``, else None."""
    try:
        words = shlex.split(command)
    except ValueError:
        return None
    for start in range(len(words)):
        if words[start : start + 3] == ["vth", "chat", "send"] or (
            words[start].endswith("/vth") and words[start + 1 : start + 3] == ["chat", "send"]
        ):
            rest = words[start + 3 :]
            for i, word in enumerate(rest):
                if word == "--bot" and i + 1 < len(rest):
                    return rest[i + 1]
                if word.startswith("--bot="):
                    return word.split("=", 1)[1]
    return None


def _unwrap_shell(command: str) -> str:
    """The script of ``bash -lc '<script>'``; any other command as it is."""
    try:
        words = shlex.split(command)
    except ValueError:
        return command
    if (
        len(words) == 3
        and words[0].rsplit("/", 1)[-1] in ("bash", "sh", "zsh")
        and (words[1] in ("-c", "-lc"))
    ):
        return words[2]
    return command


def _call(key: str, name: str, value: Any) -> dict[str, Any]:
    """The event of a call that starts: an agent message or a tool call."""
    if name in _SUBAGENT_TOOLS and isinstance(value, dict):
        agent = value.get("subagent_type") or "agent"
        text = value.get("description") or value.get("prompt") or ""
        return {"event": "agent", "key": key, "name": agent, "text": text}
    command = value.get("command") if isinstance(value, dict) else None
    target = _vth_agent(command) if isinstance(command, str) else None
    if target is not None:
        return {"event": "agent", "key": key, "name": target, "text": _summary(name, value)}
    return {"event": "tool", "key": key, "name": name, "input": _summary(name, value)}


def _reasoning(text: str) -> dict[str, Any]:
    """The event of a finished thinking block; the same text again is the same item."""
    digest = hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()[:16]
    return {"event": "reasoning", "key": f"r:{digest}", "text": text}


def claude_events(frame: dict[str, Any], agents: set[str]) -> Iterator[dict[str, Any]]:
    """The item events of one Claude Code ``stream-json`` frame.

    ``assistant`` frames give ``thinking`` blocks as reasoning and ``tool_use`` blocks as calls;
    ``user`` frames give ``tool_result`` blocks as their results. Frames from inside a subagent
    (``parent_tool_use_id`` set) are left out: the subagent is one agent item. ``agents`` holds
    the ids of the turn's agent calls, so their results are agent events too.
    """
    if frame.get("parent_tool_use_id"):
        return
    message = frame.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, list):
        return
    for block in content:
        if not isinstance(block, dict):
            continue
        kind = block.get("type")
        if kind == "thinking" and block.get("thinking"):
            yield _reasoning(str(block["thinking"]))
        elif kind == "tool_use" and block.get("id"):
            call = _call(str(block["id"]), str(block.get("name") or "tool"), block.get("input"))
            if call["event"] == "agent":
                agents.add(call["key"])
            yield call
        elif kind == "tool_result" and block.get("tool_use_id"):
            key = str(block["tool_use_id"])
            yield {
                "event": "agent" if key in agents else "tool",
                "key": key,
                "state": "failed" if block.get("is_error") else "done",
                "output": _result_text(block.get("content")),
            }


# -- Codex -------------------------------------------------------------------------------------


def _codex_state(item: dict[str, Any], started: bool) -> str:
    if started:
        return "running"
    status = item.get("status")
    exit_code = item.get("exit_code")
    if status in ("failed", "declined") or (isinstance(exit_code, int) and exit_code != 0):
        return "failed"
    return "done" if status in (None, "completed") else "running"


def _mcp_output(item: dict[str, Any]) -> str:
    error = item.get("error")
    if isinstance(error, dict) and error.get("message"):
        return str(error["message"])
    result = item.get("result")
    if isinstance(result, dict):
        return _result_text(result.get("content"))
    return ""


def codex_events(ev_type: str, item: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """The item events of one ``codex exec --json`` item frame (started, updated or completed)."""
    key = str(item.get("id") or "")
    kind = item.get("type")
    started = ev_type in ("item.started", "item_started")
    if kind == "reasoning" and not started and item.get("text"):
        yield {"event": "reasoning", "key": key or None, "text": item["text"]}
    elif kind == "error" and item.get("message"):
        yield {"event": "notice", "key": key or None, "message": item["message"]}
    elif kind == "command_execution":
        command = _unwrap_shell(str(item.get("command") or ""))
        call = _call(key, "shell", {"command": command})
        yield {
            **call,
            "state": _codex_state(item, started),
            "output": item.get("aggregated_output"),
        }
    elif kind == "file_change":
        listed = item.get("changes")
        changes = [
            f"{c.get('kind', 'update')} {Path(str(c.get('path', ''))).name}"
            for c in (listed if isinstance(listed, list) else [])
            if isinstance(c, dict)
        ]
        yield {
            "event": "tool",
            "key": key,
            "name": "edit",
            "input": ", ".join(changes),
            "state": _codex_state(item, started),
        }
    elif kind == "mcp_tool_call":
        name = f"{item.get('server', 'mcp')}.{item.get('tool', 'tool')}"
        yield {
            "event": "tool",
            "key": key,
            "name": name,
            "input": _summary(name, item.get("arguments")),
            "state": _codex_state(item, started),
            "output": _mcp_output(item),
        }
    elif kind == "web_search":
        yield {
            "event": "tool",
            "key": key,
            "name": "web_search",
            "input": item.get("query"),
            "state": _codex_state(item, started),
        }


# -- oh-my-pi ----------------------------------------------------------------------------------


def omp_events(record: dict[str, Any], agents: set[str]) -> Iterator[dict[str, Any]]:
    """The item events of one ``omp --mode json`` record.

    A finished thinking block is reasoning. A call runs from ``tool_execution_start`` to
    ``tool_execution_end``; what it prints in between is left out, the end has all of it.
    ``agents`` holds the ids of the turn's agent calls, as in ``claude_events``.
    """
    kind = record.get("type")
    key = record.get("toolCallId")
    if kind == "message_update":
        event = record.get("assistantMessageEvent")
        if isinstance(event, dict) and event.get("type") == "thinking_end":
            text = event.get("content")
            if isinstance(text, str) and text.strip():
                yield _reasoning(text)
    elif kind == "tool_execution_start" and key:
        call = _call(str(key), str(record.get("toolName") or "tool"), record.get("args"))
        if call["event"] == "agent":
            agents.add(call["key"])
        yield {**call, "state": "running"}
    elif kind == "tool_execution_end" and key:
        result = record.get("result")
        content = result.get("content") if isinstance(result, dict) else result
        yield {
            "event": "agent" if str(key) in agents else "tool",
            "key": str(key),
            "state": "failed" if record.get("isError") else "done",
            "output": _result_text(content),
        }
