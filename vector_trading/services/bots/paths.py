"""Path confinement, bot directory discovery, and the schedules layout (Spec 31 sections 4.1 and
4.4, Spec 32 section 7.1)."""

from __future__ import annotations

import enum
import os
import re
import stat
from pathlib import Path
from typing import Final

from vector_trading.services.bots.errors import BotForbidden, BotInvalid, BotNotFound
from vector_trading.services.bots.ids import SKILL_RE, check_bot_id

_DRIVE_RE: re.Pattern[str] = re.compile(r"\A[A-Za-z]:", re.ASCII)
_MEMORY_FILE_RE: re.Pattern[str] = re.compile(r"\A[a-z0-9][a-z0-9._-]{0,63}\.md\Z", re.ASCII)
_FILES_PART_RE: re.Pattern[str] = re.compile(r"\A[A-Za-z0-9 ._-]{1,128}\Z", re.ASCII)
_SLOT_LOCK_RE: re.Pattern[str] = re.compile(r"\Aslot-[0-3]\Z", re.ASCII)
_MAX_REL_LEN = 1024
_MAX_FILES_COMPONENTS = 8


#: The profile files of layout 2 (Spec 39 section 1), relative to a bot directory.
AGENTS_FILE: Final = "AGENTS.md"
SOUL_FILE: Final = "SOUL.md"
MEMORY_INDEX_FILE: Final = "MEMORY.md"
#: The own skills of a bot: ``<bot>/.agents/skills/<skill>/SKILL.md``.
SKILLS_PARTS: Final = (".agents", "skills")


class Area(enum.Enum):
    """One of the addressable areas inside a bot directory (Spec 31 section 4.4, Spec 39 section 1).

    ``AGENT`` is ``AGENTS.md``, ``SOUL`` is ``SOUL.md``, ``MEMORY`` is the root ``MEMORY.md`` or a
    note ``memory/<n>``, ``SKILLS`` is ``.agents/skills/<n>/SKILL.md`` and ``FILES`` is ``files/``.
    """

    AGENT = "agent"
    SOUL = "soul"
    SKILLS = "skills"
    MEMORY = "memory"
    FILES = "files"


def bots_root(home: Path) -> Path:
    """Return ``<home>/bots`` without resolving symbolic links."""
    return home / "bots"


def bot_dir(root: Path, bot_id: str) -> Path:
    """Validate ``bot_id`` (with ``creating=False``) and return ``<root>/<bot_id>``."""
    check_bot_id(bot_id, creating=False)
    return root / bot_id


def schedules_root(root: Path) -> Path:
    """Return ``<root>/.schedules``, the schedules of every bot (Spec 32 section 7.1)."""
    return root / ".schedules"


def schedule_file(root: Path, bot_id: str) -> Path:
    """Return ``<root>/.schedules/bots/<bot_id>.json``."""
    check_bot_id(bot_id, creating=False)
    return schedules_root(root) / "bots" / f"{bot_id}.json"


def runs_file(root: Path, bot_id: str) -> Path:
    """Return ``<root>/.schedules/runs/<bot_id>.jsonl``."""
    check_bot_id(bot_id, creating=False)
    return schedules_root(root) / "runs" / f"{bot_id}.jsonl"


def settings_file(root: Path) -> Path:
    """Return ``<root>/.schedules/settings.json``."""
    return schedules_root(root) / "settings.json"


def scheduler_file(root: Path) -> Path:
    """Return ``<root>/.schedules/scheduler.json``, the heartbeat of the running scheduler."""
    return schedules_root(root) / "scheduler.json"


def lock_path(root: Path, name: str) -> Path:
    """Return ``<root>/.schedules/locks/<name>.lock`` (Spec 32 sections 7.1 and 8.2).

    ``name`` is ``"scheduler"``, ``"run-<bot_id>"`` or ``"slot-<k>"`` with ``k`` in 0 to 3.
    """
    if name.startswith("run-"):
        check_bot_id(name[4:], creating=False)
    elif name != "scheduler" and _SLOT_LOCK_RE.match(name) is None:
        raise ValueError(f"invalid lock name '{name}'")
    return schedules_root(root) / "locks" / f"{name}.lock"


def own_skills_dir(root: Path, bot_id: str) -> Path:
    """Return ``<root>/<bot_id>/.agents/skills``, the own skills of one bot."""
    check_bot_id(bot_id, creating=False)
    return root.joinpath(bot_id, *SKILLS_PARTS)


def builtin_skills_dir(root: Path, bot_id: str) -> Path:
    """Return ``<root>/<bot_id>/.vt/skills``, the platform-owned skills of one bot."""
    check_bot_id(bot_id, creating=False)
    return root / bot_id / ".vt" / "skills"


def list_bot_ids(root: Path) -> list[str]:
    """Return ids of subdirectories under ``root`` that contain ``bot.json``.

    ``"father"`` comes first when present, followed by the remaining ids in sorted order.
    Names starting with ``"."`` are skipped.
    """
    if not root.is_dir():
        return []
    found: list[str] = []
    try:
        with os.scandir(root) as entries:
            for entry in entries:
                if entry.name.startswith("."):
                    continue
                if entry.is_dir() and (Path(entry.path) / "bot.json").is_file():
                    found.append(entry.name)
    except OSError:
        return []
    others = sorted(name for name in found if name != "father")
    if "father" in found:
        return ["father", *others]
    return others


def _is_link_or_junction(path: Path) -> bool:
    if os.path.islink(path):
        return True
    isjunction = getattr(os.path, "isjunction", None)
    return bool(isjunction is not None and isjunction(path))


def confine(root: Path, bot_id: str, area: Area, rel: str, *, for_write: bool) -> Path:
    """Confine ``rel`` to ``area`` inside ``<root>/<bot_id>`` (Spec 31 section 4.4).

    Returns the confined absolute :class:`Path`, or raises :class:`BotNotFound`,
    :class:`BotInvalid`, or :class:`BotForbidden`.
    """
    # Step 1: validate bot_id and ensure the bot directory exists with bot.json.
    check_bot_id(bot_id, creating=False)
    abs_root = root if root.is_absolute() else Path(os.path.abspath(root))
    bdir = abs_root / bot_id
    if not _is_link_or_junction(bdir) and (not bdir.is_dir() or not (bdir / "bot.json").is_file()):
        raise BotNotFound(f"bot '{bot_id}' not found")

    # Step 2: validate rel text syntax.
    if not isinstance(rel, str):
        raise BotForbidden(
            f"invalid path in bot '{bot_id}': path must be text",
            reason="path",
        )
    if area in (Area.AGENT, Area.SOUL):
        if rel != "":
            raise BotForbidden(
                f"invalid path '{rel}' for the {area.value} file in bot '{bot_id}'",
                reason="path",
            )
        parts: list[str] = []
    else:
        if (
            not (1 <= len(rel) <= _MAX_REL_LEN)
            or "\x00" in rel
            or "\\" in rel
            or rel.startswith("/")
            or _DRIVE_RE.match(rel) is not None
        ):
            raise BotForbidden(
                f"invalid relative path '{rel}' in bot '{bot_id}'",
                reason="path",
            )
        parts = rel.split("/")
        if any(part in ("", ".", "..") for part in parts):
            raise BotForbidden(
                f"invalid relative path '{rel}' in bot '{bot_id}'",
                reason="path",
            )

    # Step 3 & Step 4: validate area-specific name rules and build target path.
    if area is Area.AGENT:
        sub_parts = [AGENTS_FILE]
    elif area is Area.SOUL:
        sub_parts = [SOUL_FILE]
    elif area is Area.SKILLS:
        if len(parts) != 1 or SKILL_RE.match(rel) is None:
            raise BotInvalid(
                f"invalid skill name '{rel}' in bot '{bot_id}'",
                reason="name",
            )
        sub_parts = [*SKILLS_PARTS, rel, "SKILL.md"]
    elif area is Area.MEMORY:
        if len(parts) != 1 or (rel != MEMORY_INDEX_FILE and _MEMORY_FILE_RE.match(rel) is None):
            raise BotInvalid(
                f"invalid memory file name '{rel}' in bot '{bot_id}'",
                reason="name",
            )
        sub_parts = [MEMORY_INDEX_FILE] if rel == MEMORY_INDEX_FILE else ["memory", rel]
    elif area is Area.FILES:
        if len(parts) > _MAX_FILES_COMPONENTS:
            raise BotInvalid(
                f"file path '{rel}' in bot '{bot_id}' exceeds {_MAX_FILES_COMPONENTS} components",
                reason="name",
            )
        for part in parts:
            if part.startswith(".") or _FILES_PART_RE.match(part) is None:
                raise BotInvalid(
                    f"invalid file name component '{part}' in bot '{bot_id}'",
                    reason="name",
                )
        sub_parts = ["files", *parts]
    else:
        raise BotForbidden(f"unknown area in bot '{bot_id}'", reason="path")

    target = bdir.joinpath(*sub_parts)

    # Step 5: walk from root (excluded) through bdir and every component of target.
    current = bdir
    if _is_link_or_junction(current):
        raise BotForbidden(
            f"symbolic link refused in bot '{bot_id}'",
            reason="symlink",
        )
    for part in sub_parts:
        current = current / part
        if _is_link_or_junction(current):
            raise BotForbidden(
                f"symbolic link refused at '{rel}' in bot '{bot_id}'",
                reason="symlink",
            )

    # Step 6: verify resolved path remains inside the resolved bot directory.
    resolved = target.resolve(strict=False)
    base = bdir.resolve(strict=True)
    if resolved != base and base not in resolved.parents:
        raise BotForbidden(
            f"path '{rel}' escapes bot '{bot_id}'",
            reason="escape",
        )

    # Step 7: for reads only, reject regular files with more than one hard link.
    if not for_write:
        try:
            st = os.lstat(target)
        except FileNotFoundError:
            st = None
        if st is not None and stat.S_ISREG(st.st_mode) and st.st_nlink > 1:
            raise BotForbidden(
                f"file '{rel}' in bot '{bot_id}' has multiple hard links",
                reason="hardlink",
            )

    # Step 8: return target.
    return target


__all__ = [
    "AGENTS_FILE",
    "MEMORY_INDEX_FILE",
    "SKILLS_PARTS",
    "SOUL_FILE",
    "Area",
    "bot_dir",
    "bots_root",
    "builtin_skills_dir",
    "confine",
    "list_bot_ids",
    "lock_path",
    "own_skills_dir",
    "runs_file",
    "schedule_file",
    "scheduler_file",
    "schedules_root",
    "settings_file",
]
