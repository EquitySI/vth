"""The rollback: layout 2 back to layout 1, for a person who returns to an older version.

It plans with the same ``_Context`` as the migration (the ``apply`` flag), so a dry run lists
exactly what the real run does (Spec 39 section 5.4). What it replaces is kept in
``.vt/migrated-v2/``; nothing is deleted, a link or a hard link is refused, every step works out
what to do from the files (so it is idempotent and a crash between two steps is repaired by the
next run), and everything runs under :func:`bots_lock`.
"""

from __future__ import annotations

import contextlib
import os
import stat
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Final

from vector_trading.services.bots._lock import bots_lock
from vector_trading.services.bots.atomic import atomic_write
from vector_trading.services.bots.audit import BotAudit
from vector_trading.services.bots.defaults import CHIEF_SOUL_MD, DEFAULT_SOUL_MD
from vector_trading.services.bots.ids import SKILL_RE
from vector_trading.services.bots.layout import (
    _STEP_ORDER,
    LEGACY_AGENT_FILE,
    LEGACY_MEMORY_DIR,
    LEGACY_SKILLS_DIR,
    MARKER,
    MAX_AGENT_BYTES,
    Flow,
    _clock_now,
    _Context,
    _first_line,
    _Outcome,
    _process_one,
    copy_files,
    run_home,
    split_agents,
)
from vector_trading.services.bots.layout_report import MigrationReport, Step
from vector_trading.services.bots.model import FATHER_ID
from vector_trading.services.bots.paths import (
    AGENTS_FILE,
    MEMORY_INDEX_FILE,
    SKILLS_PARTS,
    SOUL_FILE,
    LeftInPlace,
    check_movable,
    is_link_or_junction,
    is_real_dir,
    lstat_or_none,
    make_tree,
    read_regular,
    unique_path,
)

#: The layout a rollback returns to.
ROLLBACK_LAYOUT: Final = 1
#: Where a rollback keeps the files of layout 2 it moved aside, and its note for a second index.
MIGRATED_V2: Final = (".vt", "migrated-v2")
NOTE_INDEX_V2: Final = "memory-index-v2.md"
#: The heading under which a rollback appends a ``SOUL.md`` that is not the default.
SOUL_HEADING: Final = "## Soul"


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
    for name in copy_files(ctx.bdir):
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


ROLLBACK: Final = Flow(
    "rollback", ROLLBACK_LAYOUT, MIGRATED_V2, lambda ctx: _run_rollback_steps(ctx)
)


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
            ROLLBACK,
            apply=True,
            audit=BotAudit(root, clock),
            actor=actor,
            origin=origin,
        )
    return [item.step for item in outcomes]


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
    return run_home(
        root, ROLLBACK, dry_run=dry_run, force=False, clock=clock, actor=actor, origin=origin
    )
