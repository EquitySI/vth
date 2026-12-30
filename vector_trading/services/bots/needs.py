"""What an agent needs from the person, and the live status of the agents (UX11-12).

``bots needs AGENT`` lists:

- ``failed``: the schedule runs of the agent that ended ``failed`` or ``timeout``;
- ``confirmation``: the commands the agent asked for that need the person (an audit line of kind
  ``refused`` with code ``BOT_CONFIRM_REQUIRED``);
- ``share``: its requests to share a skill or delete a shared one that wait for an answer;
- ``question``: its chats whose newest message is an answer that ends with a question, read from
  the stored text by a fixed rule (:func:`asked`); no model is asked.

``--seen`` closes the failed runs, confirmations and questions listed now: their ids go to
``<bot>/.vt/needs-seen.json`` and they leave the list. A share request closes only when it is
approved or denied. ``closed`` counts both.

:func:`agent_status` gives the fields ``bots list`` adds: ``replying`` (a turn of the agent runs:
a ``chat send`` job of the gateway with a fresh heartbeat, or a running schedule run),
``paused`` (the agent is on and every schedule it has that is not done is paused, by itself or
with the whole scheduler) and ``last_spoke_at`` (the time of its newest answer in the chat
store). The two SQLite files are opened read-only and only when they exist.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import sqlite3
import stat
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final

from vector_trading.services.bots._lock import bots_lock
from vector_trading.services.bots.atomic import atomic_write
from vector_trading.services.bots.audit import BotAudit
from vector_trading.services.bots.errors import BotError, BotForbidden
from vector_trading.services.bots.paths import bot_dir, is_link_or_junction
from vector_trading.services.bots.schedule_store import ScheduleStore
from vector_trading.services.bots.share_requests import read_requests

SEEN_SCHEMA: Final = "vt.bots.needs_seen.v1"
SEEN_FILE: Final = "needs-seen.json"
#: The ids kept as seen, newest last: more than the runs and audit lines that can be listed.
KEEP_SEEN: Final = 2000
MAX_SEEN_BYTES: Final = 512 * 1024
#: The most characters of a question that a row shows, and how many chats are read for one agent.
MAX_QUESTION: Final = 200
CHAT_LIMIT: Final = 200
_FENCE: Final = re.compile(r"\s*(`{3,}|~{3,})(.*)")
#: How many audit lines and runs are read for one agent.
AUDIT_LINES: Final = 1000
RUN_LIMIT: Final = 200
FAILED_STATUSES: Final = frozenset({"failed", "timeout"})
CONFIRM_CODE: Final = "BOT_CONFIRM_REQUIRED"
#: A gateway job whose heartbeat is older than this is not counted as a running turn.
FRESH: Final = timedelta(seconds=30)


def _actor(bot_id: str) -> str:
    return "father" if bot_id == "father" else f"bot:{bot_id}"


def seen_path(root: Path, bot_id: str) -> Path:
    """Return ``<root>/<bot_id>/.vt/needs-seen.json``."""
    return bot_dir(root, bot_id) / ".vt" / SEEN_FILE


def read_seen(root: Path, bot_id: str) -> list[str]:
    """The ids closed with ``--seen``, oldest first; a missing, linked or broken file is empty."""
    path = seen_path(root, bot_id)
    if is_link_or_junction(path.parent):
        return []
    try:
        info = os.lstat(path)
    except OSError:
        return []
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_SEEN_BYTES:
        return []
    try:
        data = json.loads(path.read_bytes().decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return []
    if not isinstance(data, dict) or data.get("schema") != SEEN_SCHEMA:
        return []
    ids = data.get("seen")
    return [item for item in ids if isinstance(item, str)] if isinstance(ids, list) else []


def _write_seen(root: Path, bot_id: str, ids: list[str]) -> None:
    base = bot_dir(root, bot_id) / ".vt"
    path = base / SEEN_FILE
    if is_link_or_junction(base) or (os.path.lexists(base) and not base.is_dir()):
        raise BotForbidden(f".vt in bot '{bot_id}' is a link", reason="symlink")
    if os.path.lexists(path) and not stat.S_ISREG(os.lstat(path).st_mode):
        raise BotForbidden(f"{SEEN_FILE} in bot '{bot_id}' is not a file", reason="symlink")
    base.mkdir(mode=0o700, exist_ok=True)
    payload = {"schema": SEEN_SCHEMA, "seen": ids[-KEEP_SEEN:]}
    atomic_write(path, (json.dumps(payload) + "\n").encode("utf-8"))


def _failed_runs(schedules: ScheduleStore, bot_id: str) -> list[dict[str, Any]]:
    items = []
    for run in schedules.runs(bot_id, limit=RUN_LIMIT):
        if run.get("status") not in FAILED_STATUSES:
            continue
        raw_error = run.get("error")
        error: dict[str, Any] = raw_error if isinstance(raw_error, dict) else {}
        items.append(
            {
                "id": f"run:{run['run_id']}",
                "kind": "failed",
                "title": f"Schedule {run['schedule_id']} {run['status']}",
                "detail": str(error.get("message") or error.get("code") or run["status"]),
                "at": run.get("finished_at") or run.get("started_at"),
                "session": run.get("session_id"),
                "command": None,
            }
        )
    return items


def _confirmations(audit: BotAudit, bot_id: str) -> list[dict[str, Any]]:
    items = []
    for entry in audit.read(limit=AUDIT_LINES, actor=_actor(bot_id)):
        if entry.get("kind") != "refused" or entry.get("code") != CONFIRM_CODE:
            continue
        command = entry.get("command")
        target = entry.get("target")
        key = json.dumps([entry.get("ts"), command, target], separators=(",", ":"))
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]
        items.append(
            {
                "id": f"confirm:{digest}",
                "kind": "confirmation",
                "title": f"Run vth {command}" if command else "A command needs you",
                "detail": f"on {target}" if target else "",
                "at": entry.get("ts"),
                "session": None,
                "command": command,
            }
        )
    return items


def _shares(root: Path, bot_id: str) -> list[dict[str, Any]]:
    items = []
    for entry in read_requests(root):
        if entry["bot_id"] != bot_id or entry["state"] != "pending":
            continue
        verb = "Share skill" if entry["action"] == "add" else "Delete shared skill"
        items.append(
            {
                "id": f"share:{entry['id']}",
                "kind": "share",
                "title": f"{verb} {entry['skill']}",
                "detail": entry.get("description") or "",
                "at": entry["requested_at"],
                "session": None,
                "command": None,
            }
        )
    return items


def asked(answer: str) -> str | None:
    """The question an answer ends with: its last line that is not empty and in no code block, when
    that line ends with a question mark (``?`` or the full-width one), cut at ``MAX_QUESTION``."""
    last, fence = "", ""
    for line in answer.splitlines():
        mark = _FENCE.fullmatch(line)
        if fence:
            if mark and mark[1].startswith(fence) and not mark[2].strip():
                fence = ""
        elif mark:
            fence = mark[1]
        elif line.strip():
            last = line.strip()
    return last[:MAX_QUESTION] if last.endswith(("?", "\uff1f")) else None


def _questions(chat_db: Path | None, bot_id: str) -> list[dict[str, Any]]:
    """The chats of the bot that wait for an answer of the person: the newest message is an answer
    of the bot that asks something, no turn runs, and no other agent wrote the message before it."""
    from vector_trading.services.chat.records import running_turn, stamp

    conn = None if chat_db is None else _read_only(chat_db)
    if conn is None:
        return []
    rows: list[sqlite3.Row] = []
    with contextlib.closing(conn), contextlib.suppress(sqlite3.Error):
        # A database of an earlier vth, which only `vth chat` upgrades, may lack the two columns.
        columns = {
            row["name"]
            for table in ("sessions", "messages")
            for row in conn.execute(f"PRAGMA table_info({table})")
        }
        work = "s.work_json" if "work_json" in columns else "NULL"
        by_agent = "by_agent" if "by_agent" in columns else "NULL"
        newest = "session_id = s.id ORDER BY created_at DESC, rowid DESC LIMIT 1"
        rows = conn.execute(
            f"SELECT s.id AS session, {work} AS work, m.id, m.content, m.created_at, "  # noqa: S608
            f"(SELECT {by_agent} FROM messages WHERE {newest} OFFSET 1) AS by_agent "
            f"FROM sessions s JOIN messages m ON m.id = (SELECT id FROM messages WHERE {newest}) "
            "WHERE s.bot_id = ? AND m.role = 'assistant' ORDER BY m.created_at DESC LIMIT ?",
            (bot_id, CHAT_LIMIT),
        ).fetchall()
    items = []
    for row in rows:
        question = asked(row["content"])
        if question is None or row["by_agent"] or running_turn(row["work"], datetime.now(UTC)):
            continue
        at = _parse_time(row["created_at"])
        items.append(
            {
                "id": f"question:{row['id']}",
                "kind": "question",
                "title": "Asks you something",
                "detail": question,
                "at": row["created_at"] if at is None else stamp(at),
                "session": row["session"],
                "command": None,
            }
        )
    return items


def needs(
    schedules: ScheduleStore, bot_id: str, *, chat_db: Path | None = None, seen: bool = False
) -> dict[str, Any]:
    """The data of ``vt.bots.needs.v1``; with ``seen`` all but the share requests close.

    The questions are read from ``chat_db``, the chat store; without it there are none.
    """
    root = schedules.root
    schedules._require_bot(bot_id)
    closable = [
        *_failed_runs(schedules, bot_id),
        *_confirmations(schedules.audit, bot_id),
        *_questions(chat_db, bot_id),
    ]
    marked = 0
    with bots_lock(root):
        done = read_seen(root, bot_id)
        known = set(done)
        open_items = [item for item in closable if item["id"] not in known]
        if seen and open_items:
            _write_seen(root, bot_id, [*done, *(item["id"] for item in open_items)])
            marked = len(open_items)
            done = read_seen(root, bot_id)
            open_items = []
    shares = _shares(root, bot_id)
    items = sorted([*open_items, *shares], key=lambda item: str(item["at"] or ""), reverse=True)
    answered = sum(
        1
        for entry in read_requests(root)
        if entry["bot_id"] == bot_id and entry["state"] != "pending"
    )
    return {
        "bot_id": bot_id,
        "items": items,
        "total": len(items),
        "closed": len(done) + answered,
        "marked": marked,
    }


# -- status of the list ---------------------------------------------------------------------------


def _read_only(path: Path) -> sqlite3.Connection | None:
    if not path.is_file():
        return None
    try:
        conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=2.0)
    except sqlite3.Error:
        return None
    conn.row_factory = sqlite3.Row
    return conn


def _parse_time(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


def _chat_facts(chat_db: Path) -> tuple[dict[str, str], dict[str, str]]:
    """``(session id -> bot id, bot id -> time of its newest answer)`` from the chat store."""
    sessions: dict[str, str] = {}
    spoke: dict[str, str] = {}
    conn = _read_only(chat_db)
    if conn is None:
        return sessions, spoke
    with contextlib.closing(conn), contextlib.suppress(sqlite3.Error):
        for row in conn.execute("SELECT id, bot_id FROM sessions WHERE bot_id IS NOT NULL"):
            sessions[str(row["id"])] = str(row["bot_id"])
        for row in conn.execute(
            "SELECT s.bot_id AS bot_id, MAX(m.created_at) AS at FROM messages m "
            "JOIN sessions s ON s.id = m.session_id "
            "WHERE s.bot_id IS NOT NULL AND m.role = 'assistant' GROUP BY s.bot_id"
        ):
            if row["at"] is not None:
                spoke[str(row["bot_id"])] = str(row["at"])
    return sessions, spoke


def _turn_bot(argv: object, sessions: dict[str, str]) -> str | None:
    """The bot a ``chat send`` argv talks to: its ``--bot``, else the bot of its session."""
    if not isinstance(argv, list):
        return None
    words = [part for part in argv if isinstance(part, str)]
    if len(words) != len(argv):
        return None
    for index, part in enumerate(words):
        if part == "--":
            break
        if part == "--bot" and index + 1 < len(words):
            return words[index + 1]
        if part.startswith("--bot="):
            return part[len("--bot=") :]
    for part in words:
        if part in sessions:
            return sessions[part]
    return None


def _replying_jobs(jobs_db: Path, sessions: dict[str, str], now: datetime) -> set[str]:
    found: set[str] = set()
    conn = _read_only(jobs_db)
    if conn is None:
        return found
    with contextlib.closing(conn), contextlib.suppress(sqlite3.Error):
        for row in conn.execute(
            "SELECT argv, heartbeat, started FROM jobs "
            "WHERE command = 'chat send' AND state = 'running'"
        ):
            beat = _parse_time(row["heartbeat"]) or _parse_time(row["started"])
            if beat is None or now - beat > FRESH:
                continue
            try:
                argv = json.loads(row["argv"]) if row["argv"] else None
            except ValueError:
                continue
            bot = _turn_bot(argv, sessions)
            if bot is not None:
                found.add(bot)
    return found


def _schedule_facts(schedules: ScheduleStore, bot_id: str) -> tuple[bool, bool]:
    """``(a schedule run of the bot runs, every schedule that is not done is paused)``."""
    try:
        running = bool(schedules.runs(bot_id, status="running", limit=1))
        items = [item for item in schedules.list(bot_id=bot_id) if item["status"] != "done"]
    except BotError:
        return False, False
    paused = bool(items) and all(item["status"] in ("paused", "scheduler-paused") for item in items)
    return running, paused


def agent_status(
    schedules: ScheduleStore,
    infos: Iterable[dict[str, Any]],
    *,
    chat_db: Path,
    jobs_db: Path,
    clock: Callable[[], datetime],
) -> dict[str, dict[str, Any]]:
    """``{bot id: {"replying", "paused", "last_spoke_at"}}`` for every BotInfo of ``infos``."""
    sessions, spoke = _chat_facts(chat_db)
    replying = _replying_jobs(jobs_db, sessions, clock().astimezone(UTC))
    status: dict[str, dict[str, Any]] = {}
    for info in infos:
        bot_id = info["id"]
        running, paused = _schedule_facts(schedules, bot_id)
        status[bot_id] = {
            "replying": bool(info.get("enabled")) and (running or bot_id in replying),
            "paused": bool(info.get("enabled")) and paused,
            "last_spoke_at": spoke.get(bot_id),
        }
    return status


__all__ = [
    "SEEN_FILE",
    "SEEN_SCHEMA",
    "agent_status",
    "asked",
    "needs",
    "read_seen",
    "seen_path",
]
