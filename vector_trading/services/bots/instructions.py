"""The harness instruction file: rendering and materialising it (Spec 32 sections 6.1 to 6.3).

The file is generated from ``AGENT.md``, the valid user skills plus the effective built-in skills,
the department of a head and the memory index, and is written only into the bot directory and only
under the instruction file name the caller passes. A file whose first line is not
:data:`MARKER` belongs to the user and is never touched.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from vector_trading.services.bots._lock import bots_lock
from vector_trading.services.bots.atomic import atomic_write
from vector_trading.services.bots.authority import Role, RoleInfo, role_of
from vector_trading.services.bots.builtin import BuiltinSkill, builtins_for, sync
from vector_trading.services.bots.content import (
    SkillInfo,
    read_agent_text,
    read_memory_text,
    scan_skills,
)
from vector_trading.services.bots.departments import Departments
from vector_trading.services.bots.errors import (
    BotForbidden,
    BotInvalid,
    BotNotFound,
    DepartmentNotFound,
)
from vector_trading.services.bots.model import Bot, load_bot
from vector_trading.services.bots.paths import bot_dir

MARKER: Final = "<!-- vt-bot: generated from AGENT.md; edit AGENT.md, not this file -->"

MAX_MEMORY_RENDER_LINES: Final = 200
MAX_MEMORY_RENDER_BYTES: Final = 25_600
MEMORY_TRUNCATED_NOTICE: Final = "(memory/MEMORY.md is longer; read the file for the rest.)"

PLATFORM_CHIEF: Final = (
    "You are the chief of staff of this Vector Trading Harness workspace (bot id `father`). The"
    " user may call you the chief, the chief of staff or the Father. This working"
    " directory is yours.\n"
    "- Your notes are in memory/ (index memory/MEMORY.md), your skills are in skills/ and"
    " .vt/skills/.\n"
    "- `vth` runs your commands in the chief scope: every bot, department and schedule and"
    " most platform commands. Commands that need the user's confirmation are refused with"
    " BOT_CONFIRM_REQUIRED and show the command to give the user.\n"
    "- Before you create, change, move, disable or delete a bot or a department, or"
    " create, change, pause, resume, delete or run a schedule, show the user the exact vth"
    " command and wait for the user's yes in this chat.\n"
    "- In a turn started by a schedule (VT_BOT_ORIGIN is `schedule`) nobody answers: do"
    " not change bots, departments or schedules; say in your reply what the user should"
    " run.\n"
    '- Hand a task to another bot with: vth chat send --bot <id> --new -- new "<task>"\n'
)

PLATFORM_HEAD: Final = (
    "You are the bot `{id}` of Vector Trading Harness and the head of the department `{department}`"
    " ({department_name}). This working directory is yours.\n"
    "- Your data is in files/, your notes are in memory/ (index memory/MEMORY.md), your"
    " skills are in skills/ and .vt/skills/.\n"
    "- `vth` runs your commands in the head scope: your own bot, the bots of the"
    " department `{department}` (their instructions, skills, memory, files, settings and"
    " schedules), new bots inside `{department}`, and, when allowed, read-only platform"
    " commands. Use long options with the value as the next word, and put positionals"
    " after `--`.\n"
    "- You cannot change other departments, the chief of staff, who is head, or any bot's"
    " platform access or extra arguments. Deleting a bot needs the user: vth refuses it"
    " with BOT_CONFIRM_REQUIRED and shows the command to give the user.\n"
    "- Before you create, change, move or disable a bot, or create, change, pause, resume,"
    " delete or run a schedule, show the user the exact vth command and wait for the"
    " user's yes in this chat.\n"
    "- In a turn started by a schedule (VT_BOT_ORIGIN is `schedule`) nobody answers: do"
    " not change bots or schedules; say in your reply what the user should run.\n"
    "- Hand a task to a bot of your department with: vth chat send --bot <id> --new -- new"
    ' "<task>"\n'
    '- Save a note with: vth bots memory append {id} -- "<note>"\n'
)

PLATFORM_BOT: Final = (
    "You are the bot `{id}` of Vector Trading Harness. This working directory is yours.\n"
    "- Your data is in files/, your notes are in memory/ (index memory/MEMORY.md), your"
    " skills are in skills/ and .vt/skills/.\n"
    "- Work only inside this directory.\n"
    "- `vth` runs your commands in the bot scope: only your own bot (`vth bots ... {id}"
    " ...`), your own schedules and, when allowed, read-only platform commands. Use long"
    " options with the value as the next word, and put positionals after `--`.\n"
    "- Before you create, change, pause, resume, delete or run one of your schedules, show"
    " the user the exact vth command and wait for the user's yes in this chat.\n"
    "- In a turn started by a schedule (VT_BOT_ORIGIN is `schedule`) nobody answers: do"
    " not change schedules; say in your reply what the user should run.\n"
    '- Save a note with: vth bots memory append {id} -- "<note>"\n'
)


@dataclass(frozen=True)
class DepartmentView:
    """The department section of a head's instruction file (Spec 32 section 6.3)."""

    id: str
    name: str
    #: ``(bot id, bot name, enabled)`` in department order, the head included.
    members: tuple[tuple[str, str, bool], ...]


def _clock() -> datetime:
    return datetime.now(UTC)


def _cut_utf8(text: str, limit: int) -> str:
    """Return at most ``limit`` UTF-8 bytes of ``text`` without splitting a character."""
    raw = text.encode("utf-8")
    if len(raw) <= limit:
        return text
    end = limit
    while end > 0:
        try:
            return raw[:end].decode("utf-8")
        except UnicodeDecodeError:
            end -= 1
    return ""


def _memory_section(text: str) -> str:
    """Return the memory block, cut to the limits of Spec 31 section 6.2 and notices."""
    lines = text.splitlines(keepends=True)
    too_many_lines = len(lines) > MAX_MEMORY_RENDER_LINES
    too_many_bytes = len(text.encode("utf-8")) > MAX_MEMORY_RENDER_BYTES
    if not too_many_lines and not too_many_bytes:
        return text.rstrip("\n")

    chosen: list[str] = []
    used = 0
    for line in lines[:MAX_MEMORY_RENDER_LINES]:
        size = len(line.encode("utf-8"))
        if used + size > MAX_MEMORY_RENDER_BYTES:
            if not chosen:
                chosen.append(_cut_utf8(line, MAX_MEMORY_RENDER_BYTES).rstrip("\n") + "\n")
            break
        chosen.append(line)
        used += size
    body = "".join(chosen).rstrip("\n")
    if not body:
        return MEMORY_TRUNCATED_NOTICE
    return f"{body}\n{MEMORY_TRUNCATED_NOTICE}"


def _platform_text(bot: Bot, role: Role, department: DepartmentView | None) -> str:
    if role == "chief":
        return PLATFORM_CHIEF.rstrip("\n")
    if role == "head" and department is not None:
        return PLATFORM_HEAD.format(
            id=bot.id,
            department=department.id,
            department_name=department.name,
        ).rstrip("\n")
    return PLATFORM_BOT.format(id=bot.id).rstrip("\n")


def _department_section(bot: Bot, department: DepartmentView) -> str:
    lines = [f"## Department `{department.id}` ({department.name})"]
    for member_id, member_name, enabled in department.members:
        suffix = ""
        if member_id == bot.id:
            suffix = " (you, head)"
        if not enabled:
            suffix += " (disabled)"
        lines.append(f"- `{member_id}`: {member_name}{suffix}")
    return "\n".join(lines)


def _skill_section(skills: list[SkillInfo], builtins: Sequence[BuiltinSkill]) -> str:
    entries: list[tuple[str, str, str]] = [
        (skill.name, skill.description, f"skills/{skill.name}/SKILL.md")
        for skill in skills
        if skill.valid
    ]
    entries.extend(
        (skill.name, skill.description, f".vt/skills/{skill.name}/SKILL.md, built in")
        for skill in builtins
    )
    entries.sort(key=lambda entry: entry[0])
    if not entries:
        return "## Skills\nNo skills yet."
    lines = [f"- `{name}`: {description} ({where})" for name, description, where in entries]
    return "## Skills\n" + "\n".join(lines)


def render(
    bot: Bot,
    agent_md: str,
    skills: list[SkillInfo],
    memory_index: str,
    *,
    role: Role,
    department: DepartmentView | None = None,
    builtins: Sequence[BuiltinSkill] = (),
) -> str:
    """Render the instruction file exactly as Spec 32 section 6.3 lays it out."""
    blocks = [
        f"{MARKER}\n# {bot.name} (bot `{bot.id}`)",
        agent_md.rstrip("\n"),
        f"## Platform\n{_platform_text(bot, role, department)}",
    ]
    if role == "head" and department is not None:
        blocks.append(_department_section(bot, department))
    blocks.append(_skill_section(skills, builtins))
    blocks.append(f"## Memory (memory/MEMORY.md)\n{_memory_section(memory_index)}")
    return "\n\n".join(block for block in blocks if block) + "\n"


def _instruction_file(file: str) -> str:
    if (
        not isinstance(file, str)
        or not file
        or "/" in file
        or "\\" in file
        or "\x00" in file
        or file in (".", "..")
    ):
        raise BotForbidden(f"invalid instruction file name {file!r}", reason="path")
    return file


def _first_line(path: Path) -> bytes:
    try:
        with open(path, "rb") as handle:
            return handle.readline().rstrip(b"\r\n")
    except OSError:
        return b""


def _department_view(root: Path, bot: Bot, info: RoleInfo) -> DepartmentView | None:
    """Build the department section for a head; ``None`` when the department is unreadable."""
    if info.department is None:
        return None
    try:
        department = Departments(root, _clock).get(info.department)
    except (BotInvalid, DepartmentNotFound):
        return None
    members: list[tuple[str, str, bool]] = []
    for member_id in info.members:
        if member_id == bot.id:
            members.append((bot.id, bot.name, bot.enabled))
            continue
        try:
            member = load_bot(bot_dir(root, member_id))
        except (BotInvalid, BotNotFound):
            continue
        members.append((member.id, member.name, member.enabled))
    return DepartmentView(id=department.id, name=department.name, members=tuple(members))


def materialize(root: Path, bot_id: str, file: str) -> str | None:
    """Write the instruction file of one bot and return a notice, or ``None``.

    The file is written only when ``file`` is the name the caller's driver uses and only when
    the content differs. A file that exists without :data:`MARKER` as its first line was
    written by hand: it is left untouched and the notice of Spec 31 section 6.2 is returned.
    """
    name = _instruction_file(file)
    with bots_lock(root):
        directory = bot_dir(root, bot_id)
        bot = load_bot(directory)
        target = directory / name
        hand_written = bool(
            os.path.lexists(target)
            and (os.path.islink(target) or _first_line(target) != MARKER.encode("utf-8"))
        )
        notices: list[str] = []
        if hand_written:
            notices.append(
                f"{name} in bot '{bot_id}' was written by hand; "
                "AGENT.md is not used for this message"
            )
        info = role_of(root, bot_id)
        try:
            effective = sync(
                root,
                bot_id,
                builtins_for(
                    info.role,
                    bot_id,
                    info.department if info.role == "head" else None,
                ),
            )
        except BotForbidden:
            effective = []
            notices.append(f".vt in bot '{bot_id}' is a link; built-in skills are not written")
        if hand_written:
            return "; ".join(notices)
        department = _department_view(root, bot, info) if info.role == "head" else None
        rendered = render(
            bot,
            read_agent_text(root, bot_id),
            scan_skills(root, bot_id),
            read_memory_text(root, bot_id),
            role=info.role,
            department=department,
            builtins=effective,
        )
        data = rendered.encode("utf-8")
        try:
            current = target.read_bytes()
        except (FileNotFoundError, IsADirectoryError):
            current = None
        if current != data:
            atomic_write(target, data)
        return "; ".join(notices) or None


__all__ = [
    "MARKER",
    "MAX_MEMORY_RENDER_BYTES",
    "MAX_MEMORY_RENDER_LINES",
    "MEMORY_TRUNCATED_NOTICE",
    "PLATFORM_BOT",
    "PLATFORM_CHIEF",
    "PLATFORM_HEAD",
    "DepartmentView",
    "SkillInfo",
    "materialize",
    "render",
]
