"""The profile folder of layout 2 and the migration from layout 1 (Spec 39 sections 1 to 4).

Layout 2 gives every bot ``AGENTS.md`` (the text people write above one marker line, then a
generated tail), ``SOUL.md``, ``MEMORY.md`` and ``.agents/skills/``. This module owns the marker
texts and the split of ``AGENTS.md``, and moves a layout 1 bot to layout 2.

The migration works out what to do from the files, so every step is idempotent and a crash between
two steps is repaired by the next run. It moves files with ``os.replace`` inside one bot directory,
never follows a link, never deletes: what it replaces is kept in ``.vt/migrated-v1/``. Everything
runs under :func:`bots_lock`.

:func:`rollback_home` goes the other way, for a person who returns to an older version: one planner
(the ``_Context`` with its ``apply`` flag) serves the dry run, the migration and the rollback, so a
dry run lists exactly what the real run does. What the rollback replaces is kept in
``.vt/migrated-v2/``.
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
    LeftInPlace,
    bot_dir,
    check_movable,
    is_link_or_junction,
    is_real_dir,
    list_bot_ids,
    lstat_or_none,
    make_tree,
    read_regular,
    unique_path,
)

LAYOUT: Final = 2
#: The layout a rollback returns to.
ROLLBACK_LAYOUT: Final = 1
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
#: Where a rollback keeps the files of layout 2 it moved aside, and its note for a second index.
MIGRATED_V2: Final = (".vt", "migrated-v2")
NOTE_INDEX_V2: Final = "memory-index-v2.md"
#: The most an ``AGENT.md`` (layout 1) or the user part of ``AGENTS.md`` (layout 2) holds.
MAX_AGENT_BYTES: Final = 64 * 1024
#: The heading under which a rollback appends a ``SOUL.md`` that is not the default.
SOUL_HEADING: Final = "## Soul"

_BOM: Final = "﻿"
_STEP_ORDER: Final = ("agent", "soul", "memory", "skills", "copies")
_COPY_FILES: Final = ("CLAUDE.md", "QWEN.md")

Direction = Literal["migrate", "rollback"]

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


@dataclass
class _Context:
    bdir: Path
    bot_id: str
    apply: bool
    #: The directory below the bot directory that receives what a step replaces.
    aside: tuple[str, ...] = MIGRATED_V1

    def aside_directory(self) -> Path:
        """``.vt/migrated-v1`` (``-v2`` for a rollback), created when writing; refuses a link."""
        current = self.bdir
        for part in self.aside:
            current = current / part
            if os.path.lexists(current) and not is_real_dir(current):
                raise LeftInPlace(f"{part} is a link or not a directory")
        if self.apply:
            make_tree(self.bdir, self.aside)
        return current

    def move_aside(self, source: Path, name: str, *, label: str) -> None:
        """Move ``source`` to ``<aside>/<name>`` (a numbered name when taken)."""
        check_movable(source, label)
        directory = self.aside_directory()
        if self.apply:
            os.replace(source, unique_path(directory, name))


@dataclass(frozen=True)
class _Outcome:
    step: Step
    #: The number of things the step moved or wrote, for the audit line.
    count: int = 0


def _step_agent(ctx: _Context) -> _Outcome:
    old = ctx.bdir / LEGACY_AGENT_FILE
    new = ctx.bdir / AGENTS_FILE
    old_info = lstat_or_none(old)
    new_info = lstat_or_none(new)
    new_raw: bytes | None = None
    if new_info is not None:
        new_raw = read_regular(new, AGENTS_FILE)
    generated = new_raw is not None and starts_with_legacy_marker(new_raw)

    if old_info is None:
        if not generated:
            return _Outcome(Step("agent", "skipped", f"no {LEGACY_AGENT_FILE}"))
        ctx.move_aside(new, GENERATED_AGENTS_V1, label=AGENTS_FILE)
        return _Outcome(
            Step("agent", "done", f"the generated {AGENTS_FILE} of layout 1 was moved aside"), 1
        )

    old_raw = read_regular(old, LEGACY_AGENT_FILE)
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
    info = lstat_or_none(target)
    if info is None:
        if ctx.apply:
            text = CHIEF_SOUL_MD if ctx.bot_id == FATHER_ID else DEFAULT_SOUL_MD
            atomic_write(target, text.encode("utf-8"))
        return _Outcome(Step("soul", "done", f"{SOUL_FILE} written with the default text"), 1)
    if is_link_or_junction(target) or not stat.S_ISREG(info.st_mode):
        return _Outcome(Step("soul", "conflict", f"{SOUL_FILE} is a link or not a file; left"))
    return _Outcome(Step("soul", "skipped", f"{SOUL_FILE} exists"))


def _step_memory(ctx: _Context) -> _Outcome:
    directory = ctx.bdir / LEGACY_MEMORY_DIR
    old = directory / MEMORY_INDEX_FILE
    new = ctx.bdir / MEMORY_INDEX_FILE
    new_info = lstat_or_none(new)
    if new_info is not None and (is_link_or_junction(new) or not stat.S_ISREG(new_info.st_mode)):
        return _Outcome(
            Step("memory", "conflict", f"{MEMORY_INDEX_FILE} is a link or not a file; left")
        )
    if lstat_or_none(directory) is not None and not is_real_dir(directory):
        return _Outcome(
            Step("memory", "conflict", f"{LEGACY_MEMORY_DIR} is a link or not a directory; left")
        )
    old_info = lstat_or_none(old)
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
    check_movable(old, f"{LEGACY_MEMORY_DIR}/{MEMORY_INDEX_FILE}")
    if new_info is None:
        if ctx.apply:
            os.replace(old, new)
        return _Outcome(Step("memory", "done", f"the index moved to {MEMORY_INDEX_FILE}"), 1)
    if ctx.apply:
        os.replace(old, unique_path(directory, NOTE_INDEX_V1))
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
    info = lstat_or_none(source)
    if info is None:
        return _Outcome(Step("skills", "skipped", f"no {LEGACY_SKILLS_DIR}/"))
    if not is_real_dir(source):
        return _Outcome(
            Step("skills", "conflict", f"{LEGACY_SKILLS_DIR} is a link or not a directory; left")
        )
    base = ctx.bdir
    for part in SKILLS_PARTS:
        base = base / part
        if os.path.lexists(base) and not is_real_dir(base):
            return _Outcome(
                Step("skills", "conflict", f"{part} is a link or not a directory; skills left")
            )
    try:
        with os.scandir(source) as scan:
            names = sorted(entry.name for entry in scan)
    except OSError as exc:
        raise LeftInPlace(f"{LEGACY_SKILLS_DIR} cannot be listed") from exc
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
        if is_link_or_junction(skill):
            left.append(f"{name} (a link)")
            continue
        if not is_real_dir(skill):
            continue
        target = base / name
        if os.path.lexists(target):
            left.append(f"{name} (already in {'/'.join(SKILLS_PARTS)})")
            continue
        if ctx.apply:
            make_tree(ctx.bdir, SKILLS_PARTS)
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
        info = lstat_or_none(path)
        if info is None or is_link_or_junction(path) or not stat.S_ISREG(info.st_mode):
            continue
        with contextlib.suppress(OSError), open(path, "rb") as handle:
            if starts_with_legacy_marker(handle.readline(4096)):
                stale.append(name)
    detail = f"{', '.join(stale)} is rewritten by the next turn" if stale else "no generated copy"
    return _Outcome(Step("copies", "skipped", detail))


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
        except LeftInPlace as exc:
            outcomes.append(_Outcome(Step(name, "conflict", f"left in place: {exc}")))
    return outcomes


# ----- the rollback: layout 2 back to layout 1 -----


@dataclass(frozen=True)
class _RollbackPlan:
    """What the ``agent`` step of a rollback writes, worked out before anything moves."""

    #: The new ``AGENT.md``; ``None`` when there is no ``AGENTS.md`` (the step is done already).
    agent: bytes | None = None
    #: Whether an ``AGENT.md`` with exactly these bytes is there (a run that stopped halfway).
    written: bool = False
    with_soul: bool = False


def _default_soul(bot_id: str) -> bytes:
    return (CHIEF_SOUL_MD if bot_id == FATHER_ID else DEFAULT_SOUL_MD).encode("utf-8")


def _agent_text(user: bytes, soul: bytes) -> bytes:
    """The text of ``AGENT.md``: the user part, then ``## Soul`` and ``SOUL.md``."""
    text = soul.decode("utf-8", errors="replace").replace("\x00", "�")
    if not text.endswith("\n"):
        text += "\n"
    body = user
    if body and not body.endswith(b"\n"):
        body += b"\n"
    if body:
        body += b"\n"
    return body + f"{SOUL_HEADING}\n\n{text}".encode()


def _rollback_plan(ctx: _Context) -> _RollbackPlan:
    """Read ``AGENTS.md`` and ``SOUL.md`` and build ``AGENT.md``.

    Raises :class:`LeftInPlace` for everything that must leave the whole bot as it is: a link, a
    hard link, text that layout 1 cannot hold, an ``AGENT.md`` that differs, or more than 64 KiB.
    """
    agents = ctx.bdir / AGENTS_FILE
    if lstat_or_none(agents) is None:
        return _RollbackPlan()
    raw = read_regular(agents, AGENTS_FILE)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise LeftInPlace(f"{AGENTS_FILE} is not valid UTF-8 text") from exc
    if "\x00" in text:
        raise LeftInPlace(f"{AGENTS_FILE} holds a NUL byte")
    body = split_agents(text)[0].encode("utf-8")
    with_soul = False
    if lstat_or_none(ctx.bdir / SOUL_FILE) is not None:
        soul = read_regular(ctx.bdir / SOUL_FILE, SOUL_FILE)
        if soul != _default_soul(ctx.bot_id) and soul.strip():
            body = _agent_text(body, soul)
            with_soul = True
    if len(body) > MAX_AGENT_BYTES:
        raise LeftInPlace(
            f"{LEGACY_AGENT_FILE} would be {len(body)} bytes and layout 1 holds {MAX_AGENT_BYTES}"
        )
    written = False
    if lstat_or_none(ctx.bdir / LEGACY_AGENT_FILE) is not None:
        if read_regular(ctx.bdir / LEGACY_AGENT_FILE, LEGACY_AGENT_FILE) != body:
            raise LeftInPlace(f"{LEGACY_AGENT_FILE} exists and is not the text of {AGENTS_FILE}")
        written = True
    ctx.aside_directory()
    return _RollbackPlan(body, written, with_soul)


def _rollback_agent(ctx: _Context, plan: _RollbackPlan) -> _Outcome:
    if plan.agent is None:
        return _Outcome(Step("agent", "skipped", f"no {AGENTS_FILE}"))
    if not plan.written and ctx.apply:
        atomic_write(ctx.bdir / LEGACY_AGENT_FILE, plan.agent)
    ctx.move_aside(ctx.bdir / AGENTS_FILE, AGENTS_FILE, label=AGENTS_FILE)
    detail = f"the user part of {AGENTS_FILE} became {LEGACY_AGENT_FILE}"
    if plan.with_soul:
        detail += f", with {SOUL_FILE} under '{SOUL_HEADING}'"
    if plan.written:
        detail = f"{LEGACY_AGENT_FILE} was already written; {AGENTS_FILE} was moved aside"
    return _Outcome(Step("agent", "done", detail), 1)


def _rollback_soul(ctx: _Context, _plan: _RollbackPlan) -> _Outcome:
    target = ctx.bdir / SOUL_FILE
    info = lstat_or_none(target)
    if info is None:
        return _Outcome(Step("soul", "skipped", f"no {SOUL_FILE}"))
    if is_link_or_junction(target) or not stat.S_ISREG(info.st_mode):
        return _Outcome(Step("soul", "conflict", f"{SOUL_FILE} is a link or not a file; left"))
    ctx.move_aside(target, SOUL_FILE, label=SOUL_FILE)
    return _Outcome(Step("soul", "done", f"{SOUL_FILE} was moved aside"), 1)


def _rollback_memory(ctx: _Context, _plan: _RollbackPlan) -> _Outcome:
    directory = ctx.bdir / LEGACY_MEMORY_DIR
    new = ctx.bdir / MEMORY_INDEX_FILE
    old = directory / MEMORY_INDEX_FILE
    info = lstat_or_none(new)
    if info is None:
        return _Outcome(Step("memory", "skipped", f"no {MEMORY_INDEX_FILE}"))
    if is_link_or_junction(new) or not stat.S_ISREG(info.st_mode):
        return _Outcome(
            Step("memory", "conflict", f"{MEMORY_INDEX_FILE} is a link or not a file; left")
        )
    if lstat_or_none(directory) is not None and not is_real_dir(directory):
        return _Outcome(
            Step("memory", "conflict", f"{LEGACY_MEMORY_DIR} is a link or not a directory; left")
        )
    check_movable(new, MEMORY_INDEX_FILE)
    old_info = lstat_or_none(old)
    if old_info is None:
        if ctx.apply:
            make_tree(ctx.bdir, (LEGACY_MEMORY_DIR,))
            os.replace(new, old)
        return _Outcome(
            Step("memory", "done", f"the index moved to {LEGACY_MEMORY_DIR}/{MEMORY_INDEX_FILE}"), 1
        )
    if is_link_or_junction(old) or not stat.S_ISREG(old_info.st_mode):
        return _Outcome(
            Step(
                "memory",
                "conflict",
                f"{LEGACY_MEMORY_DIR}/{MEMORY_INDEX_FILE} is a link or not a file; left",
            )
        )
    check_movable(old, f"{LEGACY_MEMORY_DIR}/{MEMORY_INDEX_FILE}")
    if ctx.apply:
        os.replace(old, unique_path(directory, NOTE_INDEX_V2))
        os.replace(new, old)
    return _Outcome(
        Step(
            "memory",
            "conflict",
            f"both indexes exist: {MEMORY_INDEX_FILE} moved to "
            f"{LEGACY_MEMORY_DIR}/{MEMORY_INDEX_FILE}, the old one is "
            f"{LEGACY_MEMORY_DIR}/{NOTE_INDEX_V2}",
        ),
        1,
    )


def _rollback_skills(ctx: _Context, _plan: _RollbackPlan) -> _Outcome:
    source = ctx.bdir
    for part in SKILLS_PARTS:
        source = source / part
        if lstat_or_none(source) is None:
            return _Outcome(Step("skills", "skipped", f"no {'/'.join(SKILLS_PARTS)}/"))
        if not is_real_dir(source):
            return _Outcome(
                Step("skills", "conflict", f"{part} is a link or not a directory; skills left")
            )
    target_base = ctx.bdir / LEGACY_SKILLS_DIR
    if lstat_or_none(target_base) is not None and not is_real_dir(target_base):
        return _Outcome(
            Step("skills", "conflict", f"{LEGACY_SKILLS_DIR} is a link or not a directory; left")
        )
    try:
        with os.scandir(source) as scan:
            names = sorted(entry.name for entry in scan)
    except OSError as exc:
        raise LeftInPlace(f"{'/'.join(SKILLS_PARTS)} cannot be listed") from exc
    moved = 0
    left: list[str] = []
    for name in names:
        if name.startswith(".") or SKILL_RE.match(name) is None:
            continue
        skill = source / name
        if is_link_or_junction(skill):
            left.append(f"{name} (a link)")
            continue
        if not is_real_dir(skill):
            continue
        target = target_base / name
        if os.path.lexists(target):
            left.append(f"{name} (already in {LEGACY_SKILLS_DIR})")
            continue
        if ctx.apply:
            make_tree(ctx.bdir, (LEGACY_SKILLS_DIR,))
            os.replace(skill, target)
        moved += 1
    if ctx.apply:
        for parent in (source, source.parent):
            with contextlib.suppress(OSError):
                parent.rmdir()
    if not names:
        return _Outcome(Step("skills", "done", f"the empty {'/'.join(SKILLS_PARTS)}/ was removed"))
    if not moved and not left:
        return _Outcome(Step("skills", "skipped", "no skills to move"))
    detail = f"moved {moved}"
    if left:
        detail += f", left in place: {', '.join(left)}"
    return _Outcome(Step("skills", "conflict" if left else "done", detail), moved)


def _rollback_copies(ctx: _Context, _plan: _RollbackPlan) -> _Outcome:
    moved: list[str] = []
    left: list[str] = []
    for name in _COPY_FILES:
        path = ctx.bdir / name
        info = lstat_or_none(path)
        if info is None or not (stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode)):
            continue
        if is_link_or_junction(path):
            left.append(f"{name} (a link)")
            continue
        try:
            with open(path, "rb") as handle:
                first = handle.readline(4096)
        except OSError:
            left.append(f"{name} (unreadable)")
            continue
        if _first_line(first) != MARKER:
            continue
        if info.st_nlink > 1:
            left.append(f"{name} (several hard links)")
            continue
        ctx.move_aside(path, name, label=name)
        moved.append(name)
    if left:
        detail = f"left in place: {', '.join(left)}"
        if moved:
            detail = f"moved {', '.join(moved)}; {detail}"
        return _Outcome(Step("copies", "conflict", detail), len(moved))
    if moved:
        return _Outcome(Step("copies", "done", f"moved {', '.join(moved)}"), len(moved))
    return _Outcome(Step("copies", "skipped", "no generated copy"))


_ROLLBACK_STEPS: Final[dict[str, Callable[[_Context, _RollbackPlan], _Outcome]]] = {
    "agent": _rollback_agent,
    "soul": _rollback_soul,
    "memory": _rollback_memory,
    "skills": _rollback_skills,
    "copies": _rollback_copies,
}

_BOT_LEFT: Final = "the bot is left as it is"


def _run_rollback_steps(ctx: _Context) -> list[_Outcome]:
    """Plan the whole bot first; a bot that cannot be rolled back gets no step at all."""
    try:
        plan = _rollback_plan(ctx)
    except LeftInPlace as exc:
        stopped = Step("agent", "conflict", f"left in place: {exc}; {_BOT_LEFT}")
        rest = [Step(name, "skipped", _BOT_LEFT) for name in _STEP_ORDER[1:]]
        return [_Outcome(step) for step in (stopped, *rest)]
    outcomes: list[_Outcome] = []
    for name in _STEP_ORDER:
        try:
            outcomes.append(_ROLLBACK_STEPS[name](ctx, plan))
        except LeftInPlace as exc:
            outcomes.append(_Outcome(Step(name, "conflict", f"left in place: {exc}")))
    return outcomes


# ----- one bot, then the home -----


def _clock_now() -> datetime:
    return datetime.now(UTC)


def _checked_directory(root: Path, bot_id: str) -> Path:
    directory = bot_dir(root, bot_id)
    info = lstat_or_none(directory / "bot.json")
    if lstat_or_none(directory) is None or info is None or not stat.S_ISREG(info.st_mode):
        raise BotNotFound(f"bot '{bot_id}' not found")
    if is_link_or_junction(directory):
        raise BotForbidden(f"symbolic link refused in bot '{bot_id}'", reason="symlink")
    return directory


def _audit_line(
    audit: BotAudit, bot_id: str, command: str, *, actor: str, origin: str, code: str | None = None
) -> None:
    """One ``bot.migrate`` or ``bot.rollback`` line: step names, statuses and counts, no content."""
    audit.write(
        kind="mutation",
        actor=actor,
        origin=origin,
        command=command,
        target=bot_id,
        ok=code is None,
        code=code,
        exit=None,
        duration_ms=0,
    )


def _process_one(
    root: Path,
    bot_id: str,
    direction: Direction,
    *,
    apply: bool,
    audit: BotAudit,
    actor: str,
    origin: str,
) -> list[_Outcome]:
    """The one planner: ``apply`` false plans what ``apply`` true does, and writes nothing."""
    directory = _checked_directory(root, bot_id)
    if direction == "migrate":
        outcomes = _run_steps(_Context(directory, bot_id, apply))
    else:
        outcomes = _run_rollback_steps(_Context(directory, bot_id, apply, MIGRATED_V2))
    changed = any(item.step.status != "skipped" or item.count for item in outcomes)
    if apply and changed:
        parts = [
            f"{item.step.step}={item.step.status}" + (f"/{item.count}" if item.count else "")
            for item in outcomes
        ]
        command = f"bot.{direction} " + " ".join(parts)
        _audit_line(audit, bot_id, command, actor=actor, origin=origin)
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
        outcomes = _process_one(
            root,
            bot_id,
            "migrate",
            apply=True,
            audit=BotAudit(root, clock),
            actor=actor,
            origin=origin,
        )
    return [item.step for item in outcomes]


def rollback_bot(
    root: Path,
    bot_id: str,
    *,
    clock: Callable[[], datetime] = _clock_now,
    actor: str = "user",
    origin: str = "local",
) -> list[Step]:
    """Move one bot from layout 2 back to layout 1 and return the five steps.

    Runs under :func:`bots_lock`. A bot that cannot be rolled back (``AGENT.md`` would be over
    64 KiB, a link, a hard link) is left as it is: its first step is a ``conflict`` and the other
    four are ``skipped``. A bot that is already in layout 1 gives five ``skipped`` steps and no
    audit line. ``bot.rollback`` is written when a step did something or found a conflict.
    """
    with bots_lock(root):
        outcomes = _process_one(
            root,
            bot_id,
            "rollback",
            apply=True,
            audit=BotAudit(root, clock),
            actor=actor,
            origin=origin,
        )
    return [item.step for item in outcomes]


def read_layout(root: Path) -> int:
    """Return the number in ``<root>/.layout``, or 1 when it is missing or not a number."""
    path = root / LAYOUT_FILE
    info = lstat_or_none(path)
    if info is None or not stat.S_ISREG(info.st_mode) or info.st_size > 64:
        return 1
    try:
        return int(path.read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return 1


def _run_home(
    root: Path,
    direction: Direction,
    *,
    dry_run: bool,
    force: bool,
    clock: Callable[[], datetime],
    actor: str,
    origin: str,
) -> MigrationReport:
    target = LAYOUT if direction == "migrate" else ROLLBACK_LAYOUT
    if not root.is_dir():
        return MigrationReport(1, 1, dry_run)
    with bots_lock(root):
        current = read_layout(root)
        if direction == "migrate":
            idle = (current >= LAYOUT and not force and not dry_run) or current > LAYOUT
        else:
            idle = current != LAYOUT
        if idle:
            return MigrationReport(current, current, dry_run)
        audit = BotAudit(root, clock)
        bots: list[BotMigration] = []
        failed: list[tuple[str, str]] = []
        for bot_id in list_bot_ids(root):
            try:
                outcomes = _process_one(
                    root,
                    bot_id,
                    direction,
                    apply=not dry_run,
                    audit=audit,
                    actor=actor,
                    origin=origin,
                )
            except (BotForbidden, BotInvalid) as exc:
                step = Step("bot", "conflict", f"left in place: {exc}")
                bots.append(BotMigration(bot_id, (step,)))
            except (BotError, OSError) as exc:
                failed.append((bot_id, str(exc)))
                _log.warning("bot '%s' could not be moved to layout %d: %s", bot_id, target, exc)
                if not dry_run:
                    code = exc.code if isinstance(exc, BotError) else "CONFIG_ERROR"
                    _audit_line(
                        audit, bot_id, f"bot.{direction}", actor=actor, origin=origin, code=code
                    )
            else:
                bots.append(BotMigration(bot_id, tuple(item.step for item in outcomes)))
        if not dry_run and not failed and current != target:
            try:
                atomic_write(root / LAYOUT_FILE, f"{target}\n".encode("ascii"))
            except OSError as exc:
                failed.append((LAYOUT_FILE, str(exc)))
                _log.warning("%s could not be written: %s", LAYOUT_FILE, exc)
        return MigrationReport(
            current,
            target if dry_run or not failed else current,
            dry_run,
            tuple(bots),
            tuple(failed),
        )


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
    return _run_home(
        root, "migrate", dry_run=dry_run, force=force, clock=clock, actor=actor, origin=origin
    )


def rollback_home(
    root: Path,
    *,
    dry_run: bool = False,
    clock: Callable[[], datetime] = _clock_now,
    actor: str = "user",
    origin: str = "local",
) -> MigrationReport:
    """Move every bot below ``root`` back to layout 1 and write ``.layout`` as ``1``.

    Only a home in layout 2 is rolled back; layout 1 and a newer layout give an empty report.
    ``dry_run`` plans every bot with the same code and writes nothing. A bot that fails is
    reported in ``failed`` and the others continue; ``.layout`` is written only when none failed,
    and a conflict (a bot left as it is) is not a failure.
    """
    return _run_home(
        root, "rollback", dry_run=dry_run, force=False, clock=clock, actor=actor, origin=origin
    )
