"""Token and cost usage of the chat turns, for the local-data plugins (Spec 41 section 8.6).

``summary`` groups the ``usage`` of the stored answers by day, model or harness. It reads **only**
the token and cost figures of ``messages.usage`` and the ``harness``, ``model`` and time of the same
row: never the text of a message, the title of a session or an id of either. The database is opened
read-only, and the one query names those four columns, so no other column leaves it.

A figure the harness did not report is ``None`` (and ``cost_known`` is ``False``): it is never 0, so
a plugin shows "unknown".
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

__all__ = ["GROUPS", "MAX_ROWS", "Invalid", "parse_time", "summary"]

GROUPS: Final = ("day", "model", "harness")
#: At most this many rows in an answer.
MAX_ROWS: Final = 400

_ISO_UTC: Final = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$")
#: What a harness calls each figure (the drivers pass the CLI's own names on). The first present
#: name wins for input, output and cost; every present name of ``_CACHE`` is added.
_INPUT: Final = ("input_tokens", "prompt_tokens")
_OUTPUT: Final = ("output_tokens", "completion_tokens")
_CACHE: Final = (
    "cache_read_tokens",
    "cache_write_tokens",
    "cache_creation_input_tokens",
    "cache_read_input_tokens",
    "cache_creation_tokens",
    "cached_input_tokens",
)
_COST: Final = ("total_cost_usd", "cost")
_UNKNOWN: Final = "unknown"
_KEY_MAX: Final = 200  # the schema's limit of a row key


class Invalid(ValueError):
    """A parameter that is not allowed."""


def parse_time(text: str, name: str) -> datetime:
    """An ISO-8601 UTC time ending in ``Z``."""
    if not _ISO_UTC.match(text):
        raise Invalid(f"{name} is an ISO-8601 UTC time such as 2026-01-31T00:00:00Z")
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise Invalid(f"{name} is not a time") from exc


def _number(value: Any) -> int | float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    if not math.isfinite(value) or value < 0:
        return None
    return value


def _first(usage: dict[str, Any], names: tuple[str, ...]) -> int | float | None:
    for name in names:
        found = _number(usage.get(name))
        if found is not None:
            return found
    return None


def _figures(usage: Any) -> tuple[Any, Any, Any, Any]:
    """``(input, output, cache, cost)`` of one stored usage, each ``None`` when not reported."""
    if not isinstance(usage, dict):
        return (None, None, None, None)
    cached = [_number(usage.get(name)) for name in _CACHE]
    present = [value for value in cached if value is not None]
    tokens_in, tokens_out = _first(usage, _INPUT), _first(usage, _OUTPUT)
    return (
        None if tokens_in is None else int(tokens_in),
        None if tokens_out is None else int(tokens_out),
        int(sum(present)) if present else None,
        _first(usage, _COST),
    )


def _stamp(text: Any) -> datetime | None:
    try:
        when = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return when.replace(tzinfo=UTC) if when.tzinfo is None else when.astimezone(UTC)


def _rows(path: Path, since: datetime | None, until: datetime | None) -> list[tuple[Any, ...]]:
    """``(created_at, usage, harness, model)`` of every stored answer that has a usage."""
    if not path.is_file():
        return []
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        have = {row[1] for row in conn.execute("PRAGMA table_info(messages);")}
        if not {"created_at", "usage"} <= have:
            return []
        harness = "harness" if "harness" in have else "NULL"
        model = "model" if "model" in have else "NULL"
        query = (
            f"SELECT created_at, usage, {harness}, {model} FROM messages WHERE usage IS NOT NULL"  # noqa: S608
        )
        args: list[str] = []
        # A whole-day bound keeps most rows out of the read; the exact bound is applied after.
        if since is not None:
            query += " AND substr(created_at, 1, 10) >= ?"
            args.append(since.date().isoformat())
        if until is not None:
            query += " AND substr(created_at, 1, 10) <= ?"
            args.append(until.date().isoformat())
        return conn.execute(query, args).fetchall()
    except sqlite3.DatabaseError:
        return []
    finally:
        conn.close()


def _revision(path: Path) -> str:
    """Changes when a turn with a usage is stored or removed: the count and the newest time."""
    if not path.is_file():
        return "0"
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        count, newest = conn.execute(
            "SELECT COUNT(*), MAX(created_at) FROM messages WHERE usage IS NOT NULL"
        ).fetchone()
    except sqlite3.DatabaseError:
        return "0"
    finally:
        conn.close()
    return f"{count}:{newest or ''}"


def _add(total: int | float | None, value: int | float | None) -> int | float | None:
    if value is None:
        return total
    return value if total is None else total + value


def summary(
    db_path: Path,
    group_by: str,
    since: datetime | None = None,
    until: datetime | None = None,
) -> dict[str, Any]:
    """``{rows, revision}``: the usage from ``since`` (included) to ``until`` (excluded)."""
    if group_by not in GROUPS:
        raise Invalid(f"group_by is one of {', '.join(GROUPS)}")
    groups: dict[str, dict[str, Any]] = {}
    for created, raw, harness, model in _rows(db_path, since, until):
        when = _stamp(created)
        if (
            when is None
            or (since is not None and when < since)
            or (until is not None and when >= until)
        ):
            continue
        try:
            usage = json.loads(raw)
        except (TypeError, ValueError):
            usage = None
        key = {"day": when.date().isoformat(), "model": model, "harness": harness}[group_by]
        row = groups.setdefault(
            str(key)[:_KEY_MAX] if key else _UNKNOWN,
            {
                "turns": 0,
                "input_tokens": None,
                "output_tokens": None,
                "cache_tokens": None,
                "cost_usd": None,
                "_costed": 0,
            },
        )
        tokens_in, tokens_out, cache, cost = _figures(usage)
        row["turns"] += 1
        row["input_tokens"] = _add(row["input_tokens"], tokens_in)
        row["output_tokens"] = _add(row["output_tokens"], tokens_out)
        row["cache_tokens"] = _add(row["cache_tokens"], cache)
        row["cost_usd"] = _add(row["cost_usd"], cost)
        row["_costed"] += cost is not None
    keys = sorted(groups)
    # Past the limit a day list keeps the latest days; the other lists keep the first names.
    keys = keys[-MAX_ROWS:] if group_by == "day" else keys[:MAX_ROWS]
    rows = []
    for key in keys:
        row = groups[key]
        cost = row["cost_usd"]
        rows.append(
            {
                "key": key,
                "turns": row["turns"],
                "input_tokens": row["input_tokens"],
                "output_tokens": row["output_tokens"],
                "cache_tokens": row["cache_tokens"],
                "cost_usd": None if cost is None else round(float(cost), 8),
                "cost_known": row["_costed"] == row["turns"],
            }
        )
    return {"rows": rows, "revision": _revision(db_path)}
