"""The profile folder of layout 2 and the migration from layout 1 (Spec 39 sections 1 to 4).

Layout 2 gives every bot ``AGENTS.md`` (the text people write above one marker line, then a
generated tail), ``SOUL.md``, ``MEMORY.md`` and ``.agents/skills/``. This module owns the marker
texts and the split of ``AGENTS.md``, and moves a layout 1 bot to layout 2.

The migration works out what to do from the files, so every step is idempotent and a crash between
two steps is repaired by the next run. It moves files with ``os.replace`` inside one bot directory,
never follows a link, never deletes: what it replaces is kept in ``.vt/migrated-v1/``. Everything
runs under :func:`bots_lock`.
"""

from __future__ import annotations

import contextlib
import logging
import os
import stat
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Final, Literal

from vector_trading.services.bots._lock import bots_lock
from vector_trading.services.bots.atomic import atomic_write
from vector_trading.services.bots.audit import BotAudit
from vector_trading.services.bots.defaults import CHIEF_SOUL_MD, DEFAULT_SOUL_MD, MEMORY_INDEX
from vector_trading.services.bots.errors import BotError, BotForbidden, BotInvalid, BotNotFound
from vector_trading.services.bots.ids import SKILL_RE
from vector_trading.services.bots.model import FATHER_ID
from vector_trading.services.bots.paths import (
    AGENTS_FILE,
    MEMORY_INDEX_FILE,
    SKILLS_PARTS,
    SOUL_FILE,
    bot_dir,
    list_bot_ids,
)

LAYOUT: Final = 2
LAYOUT_FILE: Final = ".layout"

#: The first line of ``AGENTS.md`` after which the platform writes the tail before every turn.
TAIL_MARKER: Final = (
    "<!-- vt-bot: everything below this line is generated before every turn; "
    "edit the text above, SOUL.md and MEMORY.md -->"
)
#: The first line of a generated ``CLAUDE.md`` or ``QWEN.md``: a full copy of ``AGENTS.md`` follows.
MARKER: Final = (
    "<!-- vt-bot: generated copy of AGENTS.md; edit AGENTS.md, SOUL.md and MEMORY.md, "
    "not this file -->"
)
#: First lines that layout 1 wrote; a file that starts with one is ours and is rewritten.
LEGACY_MARKERS: Final[tuple[str, ...]] = (
    "<!-- vt-bot: generated from AGENT.md; edit AGENT.md, not this file -->",
)

#: The instructions file of layout 1, the source of the ``AGENTS.md`` user part.
LEGACY_AGENT_FILE: Final = "AGENT.md"
LEGACY_SKILLS_DIR: Final = "skills"
LEGACY_MEMORY_DIR: Final = "memory"
MIGRATED_V1: Final = (".vt", "migrated-v1")
NOTE_INDEX_V1: Final = "memory-index-v1.md"
GENERATED_AGENTS_V1: Final = "AGENTS.generated.md"

_BOM: Final = "﻿"
_STEP_ORDER: Final = ("agent", "soul", "memory", "skills", "copies")

_log = logging.getLogger(__name__)

Status = Literal["done", "skipped", "conflict"]


@dataclass(frozen=True)
class Step:
    """The result of one migration step of one bot."""

    step: str
    status: Status
    detail: str = ""

    def as_dict(self) -> dict[str, str]:
        """Return the ``steps`` item of ``vt.bots.migrate.v1``."""
        return {"step": self.step, "status": self.status, "detail": self.detail}


@dataclass(frozen=True)
class BotMigration:
    """The steps of one bot."""

    id: str
    steps: tuple[Step, ...]

    def as_dict(self) -> dict[str, object]:
        """Return the ``bots`` item of ``vt.bots.migrate.v1``."""
        return {"id": self.id, "steps": [step.as_dict() for step in self.steps]}


@dataclass(frozen=True)
class MigrationReport:
    """What :func:`migrate_home` did, or would do with ``dry_run``."""

    from_layout: int
    to_layout: int
    dry_run: bool
    bots: tuple[BotMigration, ...] = ()
    #: ``(bot id, message)`` of every bot whose migration raised; ``.layout`` is not written then.
    failed: tuple[tuple[str, str], ...] = ()

    @property
    def conflicts(self) -> int:
        """The number of steps that left something in place for the person to settle."""
        return sum(1 for bot in self.bots for step in bot.steps if step.status == "conflict")

    def as_dict(self) -> dict[str, object]:
        """Return the data of ``vt.bots.migrate.v1``."""
        return {
            "from": self.from_layout,
            "to": self.to_layout,
            "dry_run": self.dry_run,
            "bots": [bot.as_dict() for bot in self.bots],
            "conflicts": self.conflicts,
        }


# ---------------------------------------------------------------------------------------------
# AGENTS.md: the marker and the split
# ---------------------------------------------------------------------------------------------


def split_agents(text: str) -> tuple[str, str | None]:
    """Split ``AGENTS.md`` into the user part and the generated tail.

    The user part is the text before the first line equal to :data:`TAIL_MARKER` (a ``\\r`` at the
    end of a line is ignored, and so is a BOM before the first line), kept byte for byte. The
    tail is the text after that line, or ``None`` when the file has no marker.
    """
    position = 0
    first = True
    while True:
        newline = text.find("\n", position)
        end = len(text) if newline == -1 else newline
        line = text[position:end].rstrip("\r")
        has_bom = first and line.startswith(_BOM)
        if has_bom:
            line = line[1:]
        if line == TAIL_MARKER:
            user = _BOM if has_bom else text[:position]
            return user, text[len(text) if newline == -1 else newline + 1 :]
        if newline == -1:
            return text, None
        position = newline + 1
        first = False


def compose_agents(user: str, tail: str) -> str:
    """Return ``AGENTS.md``: the user part, the marker line, the tail.

    A user part that does not end with a line break gets one, so the marker is on its own line.
    """
    if user and user != _BOM and not user.endswith("\n"):
        user += "\n"
    return f"{user}{TAIL_MARKER}\n{tail}"


def _first_line(data: bytes) -> str:
    head = data.split(b"\n", 1)[0].rstrip(b"\r")
    return head.decode("utf-8", errors="replace").removeprefix(_BOM)


def is_generated_copy(data: bytes) -> bool:
    """Whether a ``CLAUDE.md`` or ``QWEN.md`` is ours: its first line is a current or old marker."""
    return _first_line(data) in (MARKER, *LEGACY_MARKERS)


def starts_with_legacy_marker(data: bytes) -> bool:
    """Whether a file starts with the marker line that layout 1 wrote."""
    return _first_line(data) in LEGACY_MARKERS


# ---------------------------------------------------------------------------------------------
# File helpers: lstat, no link followed
# ---------------------------------------------------------------------------------------------


class _Left(Exception):
    """A path the migration leaves in place; the message says why."""


def _lstat(path: Path) -> os.stat_result | None:
    try:
        return os.lstat(path)
    except FileNotFoundError:
        return None


def _is_link(path: Path) -> bool:
    if os.path.islink(path):
        return True
    isjunction = getattr(os.path, "isjunction", None)
    return bool(isjunction is not None and isjunction(path))


def _is_dir(path: Path) -> bool:
    info = _lstat(path)
    return info is not None and stat.S_ISDIR(info.st_mode) and not _is_link(path)


def _read_regular(path: Path, label: str) -> bytes:
    """Read a regular file with one link; refuse a link, another type and a hard link."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as exc:
        raise _Left(f"{label} cannot be read without following a link") from exc
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise _Left(f"{label} is not a regular file")
        if info.st_nlink > 1:
            raise _Left(f"{label} has multiple hard links")
        chunks: list[bytes] = []
        while True:
            chunk = os.read(descriptor, 1024 * 1024)
            if not chunk:
                break
            chunks.append(chunk)
        return b"".join(chunks)
    finally:
        os.close(descriptor)


def _check_movable(path: Path, label: str) -> None:
    """Refuse a link or a hard-linked file; a rename moves only the directory entry."""
    info = _lstat(path)
    if info is None:
        return
    if _is_link(path) or stat.S_ISLNK(info.st_mode):
        raise _Left(f"{label} is a link")
    if stat.S_ISREG(info.st_mode) and info.st_nlink > 1:
        raise _Left(f"{label} has multiple hard links")


def _make_tree(base: Path, parts: tuple[str, ...]) -> Path:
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


def _unique(directory: Path, name: str) -> Path:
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


@dataclass
class _Context:
    bdir: Path
    bot_id: str
    apply: bool

    def aside_directory(self) -> Path:
        """``.vt/migrated-v1``, created when writing; refuses a link at ``.vt`` or below."""
        current = self.bdir
        for part in MIGRATED_V1:
            current = current / part
            if os.path.lexists(current) and not _is_dir(current):
                raise _Left(f"{part} is a link or not a directory")
        if self.apply:
            _make_tree(self.bdir, MIGRATED_V1)
        return current

    def move_aside(self, source: Path, name: str, *, label: str) -> None:
        """Move ``source`` to ``.vt/migrated-v1/<name>`` (a numbered name when taken)."""
        _check_movable(source, label)
        directory = self.aside_directory()
        if self.apply:
            os.replace(source, _unique(directory, name))


@dataclass(frozen=True)
class _Outcome:
    step: Step
    #: The number of things the step moved or wrote, for the audit line.
    count: int = 0


# ---------------------------------------------------------------------------------------------
# The five steps
# ---------------------------------------------------------------------------------------------


def _step_agent(ctx: _Context) -> _Outcome:
    old = ctx.bdir / LEGACY_AGENT_FILE
    new = ctx.bdir / AGENTS_FILE
    old_info = _lstat(old)
    new_info = _lstat(new)
    new_raw: bytes | None = None
    if new_info is not None:
        new_raw = _read_regular(new, AGENTS_FILE)
    generated = new_raw is not None and starts_with_legacy_marker(new_raw)

    if old_info is None:
        if not generated:
            return _Outcome(Step("agent", "skipped", f"no {LEGACY_AGENT_FILE}"))
        ctx.move_aside(new, GENERATED_AGENTS_V1, label=AGENTS_FILE)
        return _Outcome(
            Step("agent", "done", f"the generated {AGENTS_FILE} of layout 1 was moved aside"), 1
        )

    old_raw = _read_regular(old, LEGACY_AGENT_FILE)
    ctx.aside_directory()
    detail = f"{LEGACY_AGENT_FILE} became the user part of {AGENTS_FILE}"
    status: Status = "done"
    if new_raw is None or generated:
        if generated:
            ctx.move_aside(new, GENERATED_AGENTS_V1, label=AGENTS_FILE)
        if ctx.apply:
            atomic_write(new, old_raw)
    else:
        user = _user_bytes(new_raw)
        if new_raw == old_raw or user in (old_raw, old_raw + b"\n"):
            detail = f"{LEGACY_AGENT_FILE} was already copied to {AGENTS_FILE}"
        else:
            status = "conflict"
            detail = (
                f"{AGENTS_FILE} was written by hand and is kept as the user part; "
                f"the text of {LEGACY_AGENT_FILE} is in .vt/migrated-v1/"
            )
    ctx.move_aside(old, LEGACY_AGENT_FILE, label=LEGACY_AGENT_FILE)
    if status == "done" and _has_marker_line(old_raw):
        status = "conflict"
        detail = (
            f"{LEGACY_AGENT_FILE} held the marker line of the tail; the text after it is "
            "regenerated and the original is in .vt/migrated-v1/"
        )
    return _Outcome(Step("agent", status, detail), 1)


def _user_bytes(raw: bytes) -> bytes:
    try:
        return split_agents(raw.decode("utf-8"))[0].encode("utf-8")
    except UnicodeDecodeError:
        return raw


def _has_marker_line(raw: bytes) -> bool:
    try:
        return split_agents(raw.decode("utf-8"))[1] is not None
    except UnicodeDecodeError:
        return False


def _step_soul(ctx: _Context) -> _Outcome:
    target = ctx.bdir / SOUL_FILE
    info = _lstat(target)
    if info is None:
        if ctx.apply:
            text = CHIEF_SOUL_MD if ctx.bot_id == FATHER_ID else DEFAULT_SOUL_MD
            atomic_write(target, text.encode("utf-8"))
        return _Outcome(Step("soul", "done", f"{SOUL_FILE} written with the default text"), 1)
    if _is_link(target) or not stat.S_ISREG(info.st_mode):
        return _Outcome(Step("soul", "conflict", f"{SOUL_FILE} is a link or not a file; left"))
    return _Outcome(Step("soul", "skipped", f"{SOUL_FILE} exists"))


def _step_memory(ctx: _Context) -> _Outcome:
    directory = ctx.bdir / LEGACY_MEMORY_DIR
    old = directory / MEMORY_INDEX_FILE
    new = ctx.bdir / MEMORY_INDEX_FILE
    new_info = _lstat(new)
    if new_info is not None and (_is_link(new) or not stat.S_ISREG(new_info.st_mode)):
        return _Outcome(
            Step("memory", "conflict", f"{MEMORY_INDEX_FILE} is a link or not a file; left")
        )
    if _lstat(directory) is not None and not _is_dir(directory):
        return _Outcome(
            Step("memory", "conflict", f"{LEGACY_MEMORY_DIR} is a link or not a directory; left")
        )
    old_info = _lstat(old)
    if old_info is None:
        if new_info is not None:
            return _Outcome(Step("memory", "skipped", f"{MEMORY_INDEX_FILE} exists"))
        if ctx.apply:
            atomic_write(new, MEMORY_INDEX.encode("utf-8"))
        return _Outcome(Step("memory", "done", f"{MEMORY_INDEX_FILE} created"), 1)
    if not stat.S_ISREG(old_info.st_mode):
        return _Outcome(
            Step("memory", "conflict", f"{LEGACY_MEMORY_DIR}/{MEMORY_INDEX_FILE} is not a file")
        )
    _check_movable(old, f"{LEGACY_MEMORY_DIR}/{MEMORY_INDEX_FILE}")
    if new_info is None:
        if ctx.apply:
            os.replace(old, new)
        return _Outcome(Step("memory", "done", f"the index moved to {MEMORY_INDEX_FILE}"), 1)
    if ctx.apply:
        os.replace(old, _unique(directory, NOTE_INDEX_V1))
    return _Outcome(
        Step(
            "memory",
            "conflict",
            f"both indexes exist: {MEMORY_INDEX_FILE} is kept, the old one is "
            f"{LEGACY_MEMORY_DIR}/{NOTE_INDEX_V1}",
        ),
        1,
    )


def _step_skills(ctx: _Context) -> _Outcome:
    source = ctx.bdir / LEGACY_SKILLS_DIR
    info = _lstat(source)
    if info is None:
        return _Outcome(Step("skills", "skipped", f"no {LEGACY_SKILLS_DIR}/"))
    if not _is_dir(source):
        return _Outcome(
            Step("skills", "conflict", f"{LEGACY_SKILLS_DIR} is a link or not a directory; left")
        )
    base = ctx.bdir
    for part in SKILLS_PARTS:
        base = base / part
        if os.path.lexists(base) and not _is_dir(base):
            return _Outcome(
                Step("skills", "conflict", f"{part} is a link or not a directory; skills left")
            )
    try:
        with os.scandir(source) as scan:
            names = sorted(entry.name for entry in scan)
    except OSError as exc:
        raise _Left(f"{LEGACY_SKILLS_DIR} cannot be listed") from exc
    if not names:
        if ctx.apply:
            with contextlib.suppress(OSError):
                source.rmdir()
        return _Outcome(Step("skills", "done", f"the empty {LEGACY_SKILLS_DIR}/ was removed"))
    moved = 0
    left: list[str] = []
    for name in names:
        if name.startswith(".") or SKILL_RE.match(name) is None:
            continue
        skill = source / name
        if _is_link(skill):
            left.append(f"{name} (a link)")
            continue
        if not _is_dir(skill):
            continue
        target = base / name
        if os.path.lexists(target):
            left.append(f"{name} (already in {'/'.join(SKILLS_PARTS)})")
            continue
        if ctx.apply:
            _make_tree(ctx.bdir, SKILLS_PARTS)
            os.replace(skill, target)
        moved += 1
    if ctx.apply:
        with contextlib.suppress(OSError):
            source.rmdir()
    if not moved and not left:
        return _Outcome(Step("skills", "skipped", "no skills to move"))
    detail = f"moved {moved}"
    if left:
        detail += f", left in place: {', '.join(left)}"
    return _Outcome(Step("skills", "conflict" if left else "done", detail), moved)


def _step_copies(ctx: _Context) -> _Outcome:
    stale: list[str] = []
    for name in ("CLAUDE.md", "QWEN.md"):
        path = ctx.bdir / name
        info = _lstat(path)
        if info is None or _is_link(path) or not stat.S_ISREG(info.st_mode):
            continue
        try:
            with open(path, "rb") as handle:
                head = handle.readline(4096)
        except OSError:
            continue
        if starts_with_legacy_marker(head):
            stale.append(name)
    if not stale:
        return _Outcome(Step("copies", "skipped", "no generated copy of layout 1"))
    return _Outcome(
        Step("copies", "skipped", f"{', '.join(stale)} is rewritten by the next turn"),
    )


_STEPS: Final[dict[str, Callable[[_Context], _Outcome]]] = {
    "agent": _step_agent,
    "soul": _step_soul,
    "memory": _step_memory,
    "skills": _step_skills,
    "copies": _step_copies,
}


def _run_steps(ctx: _Context) -> list[_Outcome]:
    outcomes: list[_Outcome] = []
    for name in _STEP_ORDER:
        try:
            outcomes.append(_STEPS[name](ctx))
        except _Left as exc:
            outcomes.append(_Outcome(Step(name, "conflict", f"left in place: {exc}")))
    return outcomes


# ---------------------------------------------------------------------------------------------
# Public entry points
# ---------------------------------------------------------------------------------------------


def _clock_now() -> datetime:
    return datetime.now(UTC)


def _checked_directory(root: Path, bot_id: str) -> Path:
    directory = bot_dir(root, bot_id)
    info = _lstat(directory / "bot.json")
    if _lstat(directory) is None or info is None or not stat.S_ISREG(info.st_mode):
        raise BotNotFound(f"bot '{bot_id}' not found")
    if _is_link(directory):
        raise BotForbidden(f"symbolic link refused in bot '{bot_id}'", reason="symlink")
    return directory


def _audit_line(
    audit: BotAudit,
    bot_id: str,
    outcomes: list[_Outcome],
    *,
    actor: str,
    origin: str,
    code: str | None = None,
) -> None:
    """One ``bot.migrate`` line: step names, statuses and counts, never content."""
    parts = [
        f"{item.step.step}={item.step.status}" + (f"/{item.count}" if item.count else "")
        for item in outcomes
    ]
    audit.write(
        kind="mutation",
        actor=actor,
        origin=origin,
        command="bot.migrate " + " ".join(parts),
        target=bot_id,
        ok=code is None,
        code=code,
        exit=None,
        duration_ms=0,
    )


def _migrate_one(
    root: Path,
    bot_id: str,
    *,
    apply: bool,
    audit: BotAudit,
    actor: str,
    origin: str,
) -> list[_Outcome]:
    directory = _checked_directory(root, bot_id)
    outcomes = _run_steps(_Context(directory, bot_id, apply))
    changed = any(item.step.status != "skipped" or item.count for item in outcomes)
    if apply and changed:
        _audit_line(audit, bot_id, outcomes, actor=actor, origin=origin)
    return outcomes


def migrate_bot(
    root: Path,
    bot_id: str,
    *,
    clock: Callable[[], datetime] = _clock_now,
    actor: str = "user",
    origin: str = "local",
) -> list[Step]:
    """Move one bot from layout 1 to layout 2 and return the five steps.

    Runs under :func:`bots_lock`. A bot that is already in layout 2 gives five ``skipped`` steps
    and no audit line. ``bot.migrate`` is written when a step did something or found a conflict.
    """
    with bots_lock(root):
        outcomes = _migrate_one(
            root,
            bot_id,
            apply=True,
            audit=BotAudit(root, clock),
            actor=actor,
            origin=origin,
        )
    return [item.step for item in outcomes]


def read_layout(root: Path) -> int:
    """Return the number in ``<root>/.layout``, or 1 when it is missing or not a number."""
    path = root / LAYOUT_FILE
    info = _lstat(path)
    if info is None or not stat.S_ISREG(info.st_mode) or info.st_size > 64:
        return 1
    try:
        return int(path.read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return 1


def migrate_home(
    root: Path,
    *,
    dry_run: bool = False,
    force: bool = False,
    clock: Callable[[], datetime] = _clock_now,
    actor: str = "user",
    origin: str = "local",
) -> MigrationReport:
    """Move every bot below ``root`` to layout 2 and write ``.layout``.

    Without ``force`` nothing happens when ``.layout`` is already 2 or newer. ``dry_run`` plans
    every bot and writes nothing. A bot that fails (a file cannot be written) is reported in
    ``failed`` and the others continue; ``.layout`` is written only when none failed, and a
    conflict is not a failure.
    """
    if not root.is_dir():
        return MigrationReport(1, 1, dry_run)
    with bots_lock(root):
        current = read_layout(root)
        if (current >= LAYOUT and not force and not dry_run) or current > LAYOUT:
            return MigrationReport(current, current, dry_run)
        audit = BotAudit(root, clock)
        bots: list[BotMigration] = []
        failed: list[tuple[str, str]] = []
        for bot_id in list_bot_ids(root):
            try:
                outcomes = _migrate_one(
                    root, bot_id, apply=not dry_run, audit=audit, actor=actor, origin=origin
                )
            except (BotForbidden, BotInvalid) as exc:
                step = Step("bot", "conflict", f"left in place: {exc}")
                bots.append(BotMigration(bot_id, (step,)))
            except (BotError, OSError) as exc:
                failed.append((bot_id, str(exc)))
                _log.warning("bot '%s' could not be migrated to layout 2: %s", bot_id, exc)
                if not dry_run:
                    code = exc.code if isinstance(exc, BotError) else "CONFIG_ERROR"
                    audit.write(
                        kind="mutation",
                        actor=actor,
                        origin=origin,
                        command="bot.migrate",
                        target=bot_id,
                        ok=False,
                        code=code,
                        exit=None,
                        duration_ms=0,
                    )
            else:
                bots.append(BotMigration(bot_id, tuple(item.step for item in outcomes)))
        if not dry_run and not failed and current != LAYOUT:
            try:
                atomic_write(root / LAYOUT_FILE, f"{LAYOUT}\n".encode("ascii"))
            except OSError as exc:
                failed.append((LAYOUT_FILE, str(exc)))
                _log.warning("%s could not be written: %s", LAYOUT_FILE, exc)
        return MigrationReport(
            current,
            LAYOUT if dry_run or not failed else current,
            dry_run,
            tuple(bots),
            tuple(failed),
        )


__all__ = [
    "GENERATED_AGENTS_V1",
    "LAYOUT",
    "LAYOUT_FILE",
    "LEGACY_AGENT_FILE",
    "LEGACY_MARKERS",
    "MARKER",
    "NOTE_INDEX_V1",
    "TAIL_MARKER",
    "BotMigration",
    "MigrationReport",
    "Step",
    "compose_agents",
    "is_generated_copy",
    "migrate_bot",
    "migrate_home",
    "read_layout",
    "split_agents",
    "starts_with_legacy_marker",
]
