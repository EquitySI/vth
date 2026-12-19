"""The per-agent skill switch: ``<bot>/.vt/skill-switch.json`` (UX11-12).

A skill of a bot (its own, a shared one or a built-in one) is on unless its name is in the
switch file of the bot. A skill that is off is left out of the copies the platform writes into
``.vt/skills`` before a turn and out of the skill list of the generated ``AGENTS.md`` tail
(:func:`vector_trading.services.bots.instructions.materialize`). The file lives in the platform
part of the bot folder; a link at ``.vt`` or at the file is never followed: it reads as "every
skill on" and refuses a write.
"""

from __future__ import annotations

import contextlib
import json
import os
import stat
from collections.abc import Callable, Iterable, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final, TypeVar

from vector_trading.services.bots._lock import bots_lock
from vector_trading.services.bots.atomic import atomic_write
from vector_trading.services.bots.errors import BotForbidden, BotInvalid
from vector_trading.services.bots.ids import SKILL_RE, check_skill_name
from vector_trading.services.bots.paths import bot_dir, is_link_or_junction

SWITCH_SCHEMA: Final = "vt.bots.skill_switch.v1"
SWITCH_FILE: Final = "skill-switch.json"
#: At most this many names are off: every own, shared and built-in skill of one bot.
MAX_OFF: Final = 200
MAX_SWITCH_BYTES: Final = 64 * 1024
#: An own skill written within this window is ``new`` in the list.
NEW_WINDOW: Final = timedelta(hours=24)

_T = TypeVar("_T")


def switch_path(root: Path, bot_id: str) -> Path:
    """Return ``<root>/<bot_id>/.vt/skill-switch.json``."""
    return bot_dir(root, bot_id) / ".vt" / SWITCH_FILE


def _readable(path: Path) -> bool:
    if is_link_or_junction(path.parent):
        return False
    try:
        info = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISREG(info.st_mode) and info.st_size <= MAX_SWITCH_BYTES


def disabled(root: Path, bot_id: str) -> frozenset[str]:
    """The names of the skills that are off for one bot; empty when the file is missing or bad."""
    path = switch_path(root, bot_id)
    if not _readable(path):
        return frozenset()
    try:
        data = json.loads(path.read_bytes().decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return frozenset()
    if not isinstance(data, dict) or data.get("schema") != SWITCH_SCHEMA:
        return frozenset()
    names = data.get("off")
    if not isinstance(names, list):
        return frozenset()
    return frozenset(
        name for name in names if isinstance(name, str) and SKILL_RE.match(name) is not None
    )


def without_disabled(
    root: Path, bot_id: str, skills: Iterable[_T], name: Callable[[_T], str]
) -> list[_T]:
    """``skills`` less those the switch of ``bot_id`` turned off, in order."""
    off = disabled(root, bot_id)
    return [skill for skill in skills if name(skill) not in off]


def _write(root: Path, bot_id: str, names: frozenset[str]) -> None:
    base = bot_dir(root, bot_id) / ".vt"
    path = base / SWITCH_FILE
    if is_link_or_junction(base) or (os.path.lexists(base) and not base.is_dir()):
        raise BotForbidden(f".vt in bot '{bot_id}' is a link", reason="symlink")
    if os.path.lexists(path) and not stat.S_ISREG(os.lstat(path).st_mode):
        raise BotForbidden(f"{SWITCH_FILE} in bot '{bot_id}' is not a file", reason="symlink")
    base.mkdir(mode=0o700, exist_ok=True)
    payload = {"schema": SWITCH_SCHEMA, "off": sorted(names)}
    atomic_write(path, (json.dumps(payload, indent=2) + "\n").encode("utf-8"))


def set_switch(root: Path, bot_id: str, skill: str, on: bool, known: Sequence[str]) -> bool:
    """Turn ``skill`` of ``bot_id`` on or off; return whether the file changed.

    ``known`` holds the names of every skill the bot has. A name that is neither known nor off is
    refused with :class:`BotInvalid`, reason ``missing``, so the file never holds a made-up name.
    """
    check_skill_name(skill)
    with bots_lock(root):
        off = disabled(root, bot_id)
        if skill not in known and skill not in off:
            raise BotInvalid(f"skill '{skill}' of bot '{bot_id}' not found", reason="missing")
        wanted = off - {skill} if on else off | {skill}
        if wanted == off:
            return False
        if len(wanted) > MAX_OFF:
            raise BotInvalid(f"at most {MAX_OFF} skills can be off", reason="limit")
        _write(root, bot_id, wanted)
        return True


def _is_new(item: dict[str, Any], now: datetime) -> bool:
    if item.get("source") != "own":
        return False
    stamp = item.get("updated_at")
    if not isinstance(stamp, str):
        return False
    with contextlib.suppress(ValueError):
        written = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        if written.tzinfo is None:
            written = written.replace(tzinfo=UTC)
        return timedelta(0) <= now - written <= NEW_WINDOW
    return False


def decorate(items: list[dict[str, Any]], off: frozenset[str], now: datetime) -> None:
    """Add ``enabled``, ``blocked_reason`` and ``new`` to every skill item, in place.

    ``blocked_reason`` says why a skill cannot be on (its ``SKILL.md`` breaks the format), else
    null. ``new`` marks an own skill written within :data:`NEW_WINDOW` of ``now``.
    """
    for item in items:
        blocked = None if item.get("valid", True) else (item.get("problem") or "invalid SKILL.md")
        item["enabled"] = item["name"] not in off and blocked is None
        item["blocked_reason"] = blocked
        item["new"] = _is_new(item, now)


__all__ = [
    "MAX_OFF",
    "NEW_WINDOW",
    "SWITCH_FILE",
    "SWITCH_SCHEMA",
    "decorate",
    "disabled",
    "set_switch",
    "switch_path",
    "without_disabled",
]
