"""Path confinement, bot directory discovery, and the layout of schedules, commands and secrets
(Spec 31 sections 4.1 and 4.4, Spec 32 section 7.1)."""

from __future__ import annotations

import contextlib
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
_RUN_ID_RE: re.Pattern[str] = re.compile(
    r"\A[a-z][a-z0-9-]{0,62}\.[0-9]{8}T[0-9]{6}Z(?:\.[0-9]+)?\Z", re.ASCII
)
_SECRET_NAME_RE: re.Pattern[str] = re.compile(r"\A[A-Z][A-Z0-9_]{0,63}\Z", re.ASCII)
_MAX_REL_LEN = 1024
_MAX_FILES_COMPONENTS = 8


#: The profile files of layout 2 (Spec 39 section 1), relative to a bot directory.
AGENTS_FILE: Final = "AGENTS.md"
SOUL_FILE: Final = "SOUL.md"
MEMORY_INDEX_FILE: Final = "MEMORY.md"
#: The own skills of a bot: ``<bot>/.agents/skills/<skill>/SKILL.md``.
SKILLS_PARTS: Final = (".agents", "skills")
#: The shared skills, relative to the bots root: ``<root>/.shared/skills/<skill>/SKILL.md``.
SHARED_SKILLS_PARTS: Final = (".shared", "skills")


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


def commands_file(root: Path, bot_id: str) -> Path:
    """Return ``<root>/.schedules/commands/<bot_id>.json``, the registered commands of a bot."""
    check_bot_id(bot_id, creating=False)
    return schedules_root(root) / "commands" / f"{bot_id}.json"


def logs_dir(root: Path, bot_id: str) -> Path:
    """Return ``<root>/.schedules/logs/<bot_id>``, the run logs of one bot's command runs."""
    check_bot_id(bot_id, creating=False)
    return schedules_root(root) / "logs" / bot_id


def run_log_file(root: Path, bot_id: str, run_id: str) -> Path:
    """Return ``<root>/.schedules/logs/<bot_id>/<run_id>.log`` for a valid run id."""
    if not isinstance(run_id, str) or _RUN_ID_RE.match(run_id) is None:
        raise ValueError(f"invalid run id '{run_id}'")
    return logs_dir(root, bot_id) / f"{run_id}.log"


def secrets_dir(root: Path, bot_id: str) -> Path:
    """Return ``<root>/<bot_id>/.secrets``, the encrypted secrets of one bot."""
    check_bot_id(bot_id, creating=False)
    return root / bot_id / ".secrets"


def secret_file(root: Path, bot_id: str, name: str) -> Path:
    """Return ``<root>/<bot_id>/.secrets/<NAME>.enc`` for a valid secret name."""
    if not isinstance(name, str) or _SECRET_NAME_RE.match(name) is None:
        raise ValueError(f"invalid secret name '{name}'")
    return secrets_dir(root, bot_id) / f"{name}.enc"


def secrets_key_file(root: Path) -> Path:
    """Return ``<root>/.schedules/secrets.key``, the key of every bot's secrets (outside bots)."""
    return schedules_root(root) / "secrets.key"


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


def shared_skills_dir(root: Path) -> Path:
    """Return ``<root>/.shared/skills``, the skills every bot gets (Spec 39 section 7)."""
    return root.joinpath(*SHARED_SKILLS_PARTS)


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


def is_link_or_junction(path: Path) -> bool:
    if os.path.islink(path):
        return True
    isjunction = getattr(os.path, "isjunction", None)
    return bool(isjunction is not None and isjunction(path))


# No-follow file helpers shared with the layout migration (Spec 39 section 3).


class LeftInPlace(Exception):
    """A path the migration leaves in place; the message says why."""


def lstat_or_none(path: Path) -> os.stat_result | None:
    try:
        return os.lstat(path)
    except FileNotFoundError:
        return None


def is_real_dir(path: Path) -> bool:
    info = lstat_or_none(path)
    return info is not None and stat.S_ISDIR(info.st_mode) and not is_link_or_junction(path)


def read_regular(path: Path, label: str) -> bytes:
    """Read a regular file with one link; refuse a link, another type and a hard link."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as exc:
        raise LeftInPlace(f"{label} cannot be read without following a link") from exc
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise LeftInPlace(f"{label} is not a regular file")
        if info.st_nlink > 1:
            raise LeftInPlace(f"{label} has multiple hard links")
        chunks: list[bytes] = []
        while True:
            chunk = os.read(descriptor, 1024 * 1024)
            if not chunk:
                break
            chunks.append(chunk)
        return b"".join(chunks)
    finally:
        os.close(descriptor)


def check_movable(path: Path, label: str) -> None:
    """Refuse a link or a hard-linked file; a rename moves only the directory entry."""
    info = lstat_or_none(path)
    if info is None:
        return
    if is_link_or_junction(path) or stat.S_ISLNK(info.st_mode):
        raise LeftInPlace(f"{label} is a link")
    if stat.S_ISREG(info.st_mode) and info.st_nlink > 1:
        raise LeftInPlace(f"{label} has multiple hard links")


def make_tree(base: Path, parts: tuple[str, ...]) -> Path:
    """Create ``base/<parts...>`` one level at a time with mode ``0700`` and return it."""
    current = base
    for part in parts:
        current = current / part
        if not os.path.lexists(current):
            current.mkdir(mode=0o700)
            if os.name == "posix":
                with contextlib.suppress(OSError):
                    current.chmod(0o700)
    return current


def unique_path(directory: Path, name: str) -> Path:
    """Return ``directory/name`` or, when taken, the same name with ``-2``, ``-3`` ... before the
    extension."""
    candidate = directory / name
    stem, dot, extension = name.rpartition(".")
    if not dot:
        stem, extension = name, ""
    counter = 2
    while os.path.lexists(candidate):
        suffix = f".{extension}" if extension else ""
        candidate = directory / f"{stem}-{counter}{suffix}"
        counter += 1
    return candidate


def confine(root: Path, bot_id: str, area: Area, rel: str, *, for_write: bool) -> Path:
    """Confine ``rel`` to ``area`` inside ``<root>/<bot_id>`` (Spec 31 section 4.4).

    Returns the confined absolute :class:`Path`, or raises :class:`BotNotFound`,
    :class:`BotInvalid`, or :class:`BotForbidden`.
    """
    # Step 1: validate bot_id and ensure the bot directory exists with bot.json.
    check_bot_id(bot_id, creating=False)
    abs_root = root if root.is_absolute() else Path(os.path.abspath(root))
    bdir = abs_root / bot_id
    if not is_link_or_junction(bdir) and (not bdir.is_dir() or not (bdir / "bot.json").is_file()):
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
    if is_link_or_junction(current):
        raise BotForbidden(
            f"symbolic link refused in bot '{bot_id}'",
            reason="symlink",
        )
    for part in sub_parts:
        current = current / part
        if is_link_or_junction(current):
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


def confine_shared(root: Path, name: str, *, for_write: bool) -> Path:
    """Confine a shared skill ``name`` to ``<root>/.shared/skills/<name>/SKILL.md`` (Spec 39 7.1).

    It applies the link walk of :func:`confine` from the bots root: a link or junction at
    ``.shared``, ``skills``, the skill folder or ``SKILL.md`` is refused with reason ``symlink``,
    the resolved target must stay inside ``.shared``, and a read refuses a file with more than one
    hard link. Returns the target path; the file and its folders need not exist.
    """
    if not isinstance(name, str) or SKILL_RE.match(name) is None:
        raise BotInvalid(f"invalid shared skill name '{name}'", reason="name")
    abs_root = root if root.is_absolute() else Path(os.path.abspath(root))
    sub_parts = [*SHARED_SKILLS_PARTS, name, "SKILL.md"]
    current = abs_root
    for part in sub_parts:
        current = current / part
        if is_link_or_junction(current):
            raise BotForbidden(
                f"symbolic link refused at '{part}' of the shared skills",
                reason="symlink",
            )
    target = abs_root.joinpath(*sub_parts)
    shared = abs_root / SHARED_SKILLS_PARTS[0]
    resolved = target.resolve(strict=False)
    if shared.resolve(strict=False) not in resolved.parents:
        raise BotForbidden(f"shared skill '{name}' escapes the shared skills", reason="escape")
    if not for_write:
        try:
            info = os.lstat(target)
        except FileNotFoundError:
            info = None
        if info is not None and stat.S_ISREG(info.st_mode) and info.st_nlink > 1:
            raise BotForbidden(
                f"shared skill '{name}' has multiple hard links",
                reason="hardlink",
            )
    return target


__all__ = [
    "AGENTS_FILE",
    "MEMORY_INDEX_FILE",
    "SHARED_SKILLS_PARTS",
    "SKILLS_PARTS",
    "SOUL_FILE",
    "Area",
    "LeftInPlace",
    "bot_dir",
    "bots_root",
    "builtin_skills_dir",
    "check_movable",
    "commands_file",
    "confine",
    "confine_shared",
    "is_link_or_junction",
    "is_real_dir",
    "list_bot_ids",
    "lock_path",
    "logs_dir",
    "lstat_or_none",
    "make_tree",
    "own_skills_dir",
    "read_regular",
    "run_log_file",
    "runs_file",
    "schedule_file",
    "scheduler_file",
    "schedules_root",
    "secret_file",
    "secrets_dir",
    "secrets_key_file",
    "settings_file",
    "shared_skills_dir",
    "unique_path",
]
