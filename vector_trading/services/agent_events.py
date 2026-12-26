"""What agents did or ask, and the one list a person reads it in with the alerts (Spec 30 section
14.14).

An event is written where it happens: ``confirm`` by the guard, ``share`` by a share request,
``failed`` and ``finished`` by ``chat send``, or by the schedule runner for a scheduled turn. A
title is a fixed sentence with the agent's name, and the details are fixed words, ids and the path
of a registered command: no chat text and no command line.

The table stands beside the alerts in the home's store file and follows their rules: one unread
row per kind and object, the same clean-up, and a write that fails is logged and never reaches
its producer.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final

from vector_trading.errors import ConfigError, VectorTradingError
from vector_trading.services.alerts import (
    KEEP,
    MAX_DAYS,
    PAGE_DEFAULT,
    PAGE_MAX,
    READ_DAYS,
    SUBJECT_LIMIT,
    TIME_FORMAT,
    AlertStore,
    clean,
)

__all__ = ["KINDS", "MIN_TURN_SECONDS", "ActivityNotFound", "AgentEvents", "agent_name"]

_LOG = logging.getLogger("vector_trading.agent_events")

#: Kind -> the sentence of a chat's or an agent's event, and the one of a schedule's run.
_TITLES: Final = {
    "confirm": ("{name} needs your confirmation", "{name} needs your confirmation"),
    "failed": ("{name} failed", "{name}: a scheduled run failed"),
    "finished": ("{name} finished", "{name}: a scheduled run finished"),
    "share": ("{name} asks to share a skill", "{name} asks to share a skill"),
}
KINDS: Final = frozenset(_TITLES)
#: A chat turn shorter than this is not reported as finished: the person is still looking at it.
MIN_TURN_SECONDS: Final = 60.0
#: The name of a chat that has no agent.
_NO_AGENT: Final = "A chat"
_ID_RE: Final = re.compile(r"(al|ev)_([0-9]{1,18})")
_TABLES: Final = {"al": "alerts", "ev": "agent_events"}


class ActivityNotFound(VectorTradingError):  # type: ignore[misc]  # _core.errors is a stub ModuleType
    """``activity read`` names an id the store does not hold (Spec 30 section 14.14)."""

    def __init__(self, item_id: str) -> None:
        super().__init__(f"no item {item_id}: it was deleted or replaced by a newer one")
        self.details = {"id": item_id}


def agent_name(home: Path, agent_id: str) -> str:
    """The name the person gave the agent, or its id when it cannot be read."""
    from vector_trading.services.bots.model import load_bot
    from vector_trading.services.bots.paths import bots_root

    try:
        return load_bot(bots_root(home) / agent_id).name
    except Exception:  # a deleted agent or a damaged file: the id says who it is
        return agent_id


def _retain(conn: sqlite3.Connection, now: datetime) -> None:
    """The alerts' clean-up (Spec 30 section 14.6), in the transaction of every insert."""
    read_before = (now - timedelta(days=READ_DAYS)).strftime(TIME_FORMAT)
    all_before = (now - timedelta(days=MAX_DAYS)).strftime(TIME_FORMAT)
    conn.execute(
        "DELETE FROM agent_events WHERE time < ? OR (read_at IS NOT NULL AND time < ?)",
        (all_before, read_before),
    )
    conn.execute(
        "DELETE FROM agent_events WHERE seq NOT IN "
        "(SELECT seq FROM agent_events ORDER BY seq DESC LIMIT ?)",
        (KEEP,),
    )


def _event(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "type": "agent",
        "id": f"ev_{row['seq']}",
        "kind": row["kind"],
        "agent_id": row["agent_id"],
        "session": row["session"],
        "title": row["title"],
        "details": json.loads(row["details"]),
        "at": row["time"],
        "read": row["read_at"] is not None,
        "count": row["count"],
    }


def _alert(row: sqlite3.Row) -> dict[str, Any]:
    details = json.loads(row["details"])
    return {
        "type": "alert",
        "id": f"al_{row['seq']}",
        "kind": row["kind"],
        "severity": row["severity"],
        "agent_id": details.get("bot"),
        "session": None,
        "title": row["subject"],
        "message": row["message"],
        "link": row["link"],
        "details": details,
        "at": row["time"],
        "read": row["read_at"] is not None,
        "count": row["count"],
    }


def _unread(conn: sqlite3.Connection) -> int:
    counts = [
        conn.execute(f"SELECT COUNT(*) FROM {table} WHERE read_at IS NULL").fetchone()[0]  # noqa: S608 - fixed names
        for table in _TABLES.values()
    ]
    return sum(int(count) for count in counts)


def _parse_ids(ids: Sequence[str]) -> dict[str, int]:
    """``{"al": seq, "ev": seq}`` of one id or of one of each series."""
    found: dict[str, int] = {}
    for item_id in ids:
        match = _ID_RE.fullmatch(item_id)
        if match is None:
            raise ConfigError(
                f"an id is al_ or ev_ and digits, such as ev_12, not {item_id[:40]!r}."
            )
        if match[1] in found:
            raise ConfigError("give at most one al_ id and one ev_ id.")
        found[match[1]] = int(match[2])
    return found


class AgentEvents:
    """The agent events of one home, and the list and the read marks they share with the alerts."""

    def __init__(self, home: Path, db_path: Path, clock: Callable[[], datetime]) -> None:
        self._home = home
        self._clock = clock
        self._store = AlertStore(db_path, clock)

    def record(
        self,
        kind: str,
        agent_id: str | None,
        *,
        session: str | None = None,
        schedule: str | None = None,
        details: Mapping[str, str | None] | None = None,
    ) -> str | None:
        """Record one event and return its id; it never raises into its producer.

        The object is the schedule when one is given, else the chat, else the agent. An unread
        event of the same kind and object is replaced: a new id and ``count`` one higher.
        """
        try:
            name = _NO_AGENT if agent_id is None else agent_name(self._home, agent_id)
            of_chat, of_schedule = _TITLES[kind]
            title = (of_chat if schedule is None else of_schedule).format(name=clean(name, 40))
            of = session or str(agent_id) if schedule is None else f"{agent_id}/{schedule}"
            now = self._clock().astimezone(UTC)
            facts = {**({} if schedule is None else {"schedule": schedule}), **(details or {})}
            with self._store._transaction("BEGIN IMMEDIATE") as conn:
                old = conn.execute(
                    "SELECT count FROM agent_events WHERE kind=? AND object=? AND read_at IS NULL "
                    "ORDER BY seq DESC",
                    (kind, of),
                ).fetchone()
                conn.execute(
                    "DELETE FROM agent_events WHERE kind=? AND object=? AND read_at IS NULL",
                    (kind, of),
                )
                inserted = conn.execute(
                    "INSERT INTO agent_events (kind, object, agent_id, session, title, details, "
                    "count, time) VALUES (?,?,?,?,?,?,?,?)",
                    (
                        kind,
                        of,
                        agent_id,
                        session,
                        clean(title, SUBJECT_LIMIT),
                        json.dumps(facts, separators=(",", ":")),
                        old["count"] + 1 if old else 1,
                        now.strftime(TIME_FORMAT),
                    ),
                )
                _retain(conn, now)
            return f"ev_{inserted.lastrowid}"
        except Exception as exc:
            _LOG.warning("the %s event of %s was not written: %s", kind, agent_id, exc)
            return None

    def list(
        self, *, unread: bool = False, limit: int = PAGE_DEFAULT, agent: str | None = None
    ) -> dict[str, Any]:
        """``vt.activity.list.v1``: alerts and agent events in one list, newest first.

        ``unread`` counts the whole home, whatever the filter. ``agent`` keeps the events of one
        agent and the alerts that name it.
        """
        if not 0 <= limit <= PAGE_MAX:
            raise ConfigError(f"--limit is 0 to {PAGE_MAX}, not {limit}.")
        where = "WHERE read_at IS NULL " if unread else ""
        with self._store._transaction("BEGIN") as conn:
            count = _unread(conn)
            items = [
                shown(row)
                for table, shown in (("alerts", _alert), ("agent_events", _event))
                for row in conn.execute(
                    f"SELECT * FROM {table} {where}ORDER BY seq DESC"  # noqa: S608 - fixed names
                ).fetchall()
            ]
        if agent is not None:
            items = [item for item in items if item["agent_id"] == agent]
        items.sort(key=lambda item: (item["at"], item["type"], int(item["id"][3:])), reverse=True)
        return {"unread": count, "total": len(items), "items": items[:limit]}

    def mark_read(self, ids: Sequence[str], *, through: bool = False) -> dict[str, Any]:
        """``vt.activity.read.v1``: mark one item of each series read, or with ``through`` also
        every older one of the same series, so what came after the newest shown stays unread."""
        wanted = _parse_ids(ids)
        stamp = self._clock().astimezone(UTC).strftime(TIME_FORMAT)
        marked = 0
        with self._store._transaction("BEGIN IMMEDIATE") as conn:
            for series, seq in wanted.items():
                table = _TABLES[series]
                newest = conn.execute(f"SELECT MAX(seq) FROM {table}").fetchone()[0]  # noqa: S608 - fixed names
                held = conn.execute(f"SELECT 1 FROM {table} WHERE seq=?", (seq,)).fetchone()  # noqa: S608
                # The newest shown may have been replaced by a newer one since; older ones remain.
                if held is None and not (through and newest is not None and seq < newest):
                    raise ActivityNotFound(f"{series}_{seq}")
                marked += conn.execute(
                    f"UPDATE {table} SET read_at=? WHERE read_at IS NULL "  # noqa: S608 - fixed names
                    "AND (seq = ? OR (? = 1 AND seq < ?))",
                    (stamp, seq, int(through), seq),
                ).rowcount
            count = _unread(conn)
        return {"marked": marked, "unread": count}
