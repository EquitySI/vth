"""The harness instruction file: rendering and materialising it (Spec 31 section 6.2).

The file is generated from ``AGENT.md``, the valid skill list and the memory index, and is
written only into the bot directory and only under the instruction file name the caller passes.
A file whose first line is not :data:`MARKER` belongs to the user and is never touched.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Final

from vector_trading.services.bots._lock import bots_lock
from vector_trading.services.bots.atomic import atomic_write
from vector_trading.services.bots.content import (
    SkillInfo,
    read_agent_text,
    read_memory_text,
    scan_skills,
)
from vector_trading.services.bots.errors import BotForbidden
from vector_trading.services.bots.model import Bot, load_bot
from vector_trading.services.bots.paths import bot_dir

MARKER: Final = "<!-- vt-bot: generated from AGENT.md; edit AGENT.md, not this file -->"

MAX_MEMORY_RENDER_LINES: Final = 200
MAX_MEMORY_RENDER_BYTES: Final = 25_600
MEMORY_TRUNCATED_NOTICE: Final = "(memory/MEMORY.md is longer; read the file for the rest.)"

PLATFORM_BOT: Final = """\
You are the bot `{id}` of VectorTrading. This working directory is yours.
- Your data is in files/, your notes are in memory/ (index memory/MEMORY.md), your skills are \
in skills/.
- Work only inside this directory.
- `pbt` runs your commands in the bot scope: only your own bot (`pbt bots ... {id} ...`) and, \
when allowed, read-only platform commands. Use long options with the value as the next word, \
and put positionals after `--`.
- Save a note with: pbt bots memory append {id} -- "<note>"
"""

PLATFORM_FATHER: Final = """\
You are the Father of this VectorTrading workspace. This working directory is yours.
- Your notes are in memory/ (index memory/MEMORY.md), your skills are in skills/.
- `pbt` runs your commands in the Father scope: every bot and department and most platform \
commands. Commands that need the user's confirmation are refused with BOT_CONFIRM_REQUIRED and \
show the command to give the user.
- Hand a task to another bot with: pbt chat send --bot <id> --new -- new "<task>"
"""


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


def render(
    bot: Bot,
    agent_md: str,
    skills: list[SkillInfo],
    memory_index: str,
    *,
    father: bool,
) -> str:
    """Render the instruction file exactly as Spec 31 section 6.2 lays it out."""
    platform = (PLATFORM_FATHER if father else PLATFORM_BOT.format(id=bot.id)).rstrip("\n")
    valid = sorted((skill for skill in skills if skill.valid), key=lambda skill: skill.name)
    if valid:
        skill_text = "\n".join(
            f"- `{skill.name}`: {skill.description} (skills/{skill.name}/SKILL.md)"
            for skill in valid
        )
    else:
        skill_text = "No skills yet."

    blocks = [
        f"{MARKER}\n# {bot.name} (bot `{bot.id}`)",
        agent_md.rstrip("\n"),
        f"## Platform\n{platform}",
        f"## Skills\n{skill_text}",
        f"## Memory (memory/MEMORY.md)\n{_memory_section(memory_index)}",
    ]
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
        if os.path.lexists(target) and (
            os.path.islink(target) or _first_line(target) != MARKER.encode("utf-8")
        ):
            return (
                f"{name} in bot '{bot_id}' was written by hand; "
                "AGENT.md is not used for this message"
            )
        agent_md = read_agent_text(root, bot_id)
        skills = scan_skills(root, bot_id)
        memory_index = read_memory_text(root, bot_id)
        rendered = render(
            bot,
            agent_md,
            skills,
            memory_index,
            father=bot.kind == "father",
        )
        data = rendered.encode("utf-8")
        try:
            current = target.read_bytes()
        except (FileNotFoundError, IsADirectoryError):
            current = None
        if current != data:
            atomic_write(target, data)
        return None


__all__ = [
    "MARKER",
    "MAX_MEMORY_RENDER_BYTES",
    "MAX_MEMORY_RENDER_LINES",
    "MEMORY_TRUNCATED_NOTICE",
    "PLATFORM_BOT",
    "PLATFORM_FATHER",
    "SkillInfo",
    "materialize",
    "render",
]
