"""Built-in role skills and shared skills (Spec 32 sections 6.1 and 6.2, Spec 39 section 7).

The platform owns ``<bot>/.vt/skills/``: before each turn :func:`sync` writes the skills of the
bot's current role plus the shared skills and removes everything else in that directory. The
precedence is own, then shared, then built-in: a skill of the bot in ``.agents/skills/`` hides a
shared skill and a built-in of the same name, and a shared skill hides a built-in.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import stat
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal

from vector_trading.services.bots.atomic import atomic_write
from vector_trading.services.bots.authority import Role
from vector_trading.services.bots.errors import BotForbidden
from vector_trading.services.bots.frontmatter import parse
from vector_trading.services.bots.ids import SKILL_RE
from vector_trading.services.bots.paths import bot_dir, builtin_skills_dir, own_skills_dir

#: The names of the platform-owned skills, always in step with :data:`_BY_ROLE`.
BUILTIN_NAMES: Final[frozenset[str]] = frozenset(
    {"manage-bots", "platform", "manage-department", "schedules"}
)

SCHEDULES_SKILL: Final = (
    "---\n"
    "name: schedules\n"
    "description: Create, change, pause, resume, delete and run schedules that start a"
    " chat turn of a bot, or a command the user registered, at set times.\n"
    "---\n"
    "\n"
    "# Schedules\n"
    "A schedule runs a stored prompt as a new chat turn of one bot at set times. Nobody"
    " reads that turn live.\n"
    "Always first: show the user the exact command and wait for the user's yes in this"
    " chat.\n"
    "\n"
    "- List: `vth bots schedules list {id} --json`; one: `vth bots schedules show {id}"
    " <schedule> --json`.\n"
    '- Preview times: `vth bots schedules preview --cron "0 9 * * 1-5" --tz <zone> --json`.\n'
    "- Add: write the prompt with `vth bots files write {id} prompts/<schedule>.md -` (the"
    " text on standard input), then run\n"
    '  `vth bots schedules add {id} <schedule> --name "<Name>" --cron "0 9 * * 1-5" --tz'
    " <zone> --prompt-file prompts/<schedule>.md --dry-run --json`,\n"
    "  show the user the next run times, and after the yes run the same command without"
    " `--dry-run`.\n"
    '- Triggers: `--at "2026-12-01 09:00" --tz <zone>` (once), `--every 30m` (5m to 30d,'
    ' also `2h`, `1d`), `--cron "<minute> <hour> <day> <month> <weekday>" --tz <zone>`.\n'
    "- Change: `vth bots schedules edit {id} <schedule> --every 2h`. Pause, resume,"
    " delete: `vth bots schedules pause {id} <schedule>` (same for `resume` and `delete`).\n"
    "- Run once now: `vth bots schedules run {id} <schedule> --json`; history: `vth bots"
    " schedules runs {id} <schedule> --json`.\n"
    "- A command schedule runs a program the user registered for a bot, with no chat turn:"
    " list the commands with `vth bots commands list {id} --json`, then add with"
    " `--command <command>` instead of the prompt (no `-`, `--prompt-file`, `--harness`,"
    " `--model` or `--reasoning`). Its output: `vth bots schedules log {id} <run_id>"
    " --json`.\n"
    "- Only the user registers a command or stores a secret, on their own terminal (`vth"
    " bots commands add`, `vth bots secrets set`): vth refuses you with"
    " BOT_CONFIRM_REQUIRED and shows the command to give the user. Never ask for a secret"
    " value in this chat.\n"
    "Zones are IANA names such as Asia/Ho_Chi_Minh; ask the user when you do not know it"
    " (`vth bots schedules config --json` shows the default).\n"
    "A schedule that fires more than 24 times a day needs the user: vth refuses it with"
    " BOT_CONFIRM_REQUIRED and shows the command.\n"
)

MANAGE_DEPARTMENT_SKILL: Final = (
    "---\n"
    "name: manage-department\n"
    "description: Manage the bots and schedules of the department {department} as its head.\n"
    "---\n"
    "\n"
    "# Manage the department {department}\n"
    "You are the head of `{department}`. You may manage its bots and nothing outside it.\n"
    "Always first: show the user the exact command and wait for the user's yes in this"
    " chat.\n"
    "\n"
    "- The team: `vth bots list --department {department} --json`, `vth departments show"
    " {department} --json`.\n"
    "- Read a bot: `vth bots show <bot> --json`, `vth bots agent show <bot> --json`, `vth"
    " bots memory show <bot> --json`, `vth bots skills list <bot> --json`, `vth bots files"
    " list <bot> --json`.\n"
    "- Instructions of a bot: write the text to a file, then `vth bots agent set <bot> - <"
    " file.md`.\n"
    "- Skills, memory, files: `vth bots skills set <bot> <skill> - < SKILL.md`, `vth bots"
    ' memory append <bot> -- "<note>"`, `vth bots files write <bot> <path> - < file`.\n'
    "- Settings: `vth bots edit <bot> --harness claude --model <model>`; `vth bots disable"
    " <bot>`, `vth bots enable <bot>`.\n"
    "- A new bot in the department: `vth bots create <id> --department {department} --name"
    ' "<Name>" --harness claude`.\n'
    "- Order: `vth bots move <bot> --department {department} --position <n>`; take a bot"
    " out: `vth bots move <bot> --unassigned`.\n"
    "- Delete: only the user can; `vth bots delete <bot>` shows the command to give the"
    " user.\n"
    '- Hand a task: `vth chat send --bot <bot> --new -- new "<task>"`; its chats: `vth'
    " chat sessions list --bot <bot> --json`.\n"
    "- Schedules of the team: `vth bots schedules list --department {department} --json`;"
    " add, change, pause, resume, delete and run them as in the `schedules` skill with the"
    " bot's id instead of yours.\n"
    "- Activity: `vth bots audit --target <bot> --json`.\n"
    "You cannot change other departments, the chief of staff, who is head, a bot's"
    " platform access or extra arguments, or your own department.\n"
    "Ids are lower-case letters, digits and single hyphens, 2 to 32 characters, starting"
    " with a letter.\n"
)

MANAGE_BOTS_SKILL: Final = (
    "---\n"
    "name: manage-bots\n"
    "description: Create, change, move and delete bots, departments, heads and schedules"
    " with vth.\n"
    "---\n"
    "\n"
    "# Manage bots\n"
    "Always first: show the user the exact command and wait for the user's yes in this"
    " chat.\n"
    "- List: `vth bots list --json`, `vth departments list --json`, `vth bots schedules"
    " list --json`.\n"
    '- Create: `vth bots create <id> --name "<Name>" --department <dept> --harness claude`.\n'
    "- Instructions: write the text to a file, then `vth bots agent set <id> - < file.md`.\n"
    "- Move: `vth bots move <id> --department <dept>`; out of a department: `vth bots move"
    " <id> --unassigned`.\n"
    "- Disable or delete: `vth bots disable <id>`, `vth bots delete <id>` (kept in"
    " bots/.trash).\n"
    '- Departments: `vth departments create <id> --name "<Name>"`; choose a head: `vth'
    " departments edit <id> --head <bot>` (the head then manages the bots of that"
    " department); no head: `vth departments edit <id> --clear-head`.\n"
    "- Schedules of any bot: as in the `schedules` skill with that bot's id. Stop every"
    " schedule at once: `vth bots schedules pause --all`.\n"
    '- Hand a task: `vth chat send --bot <id> --new -- new "<task>"`.\n'
    "Ids are lower-case letters, digits and single hyphens, 2 to 32 characters, starting"
    " with a letter.\n"
)

PLATFORM_SKILL: Final = """\
---
name: platform
description: The vth commands for runs, alphas, datasets and paper trading.
---

# Platform
- Runs: `vth runs list --json`, `vth runs show <run_id> --json`.
- Alphas: `vth alphas list --json`, `vth alphas source <name> --json`.
- Data: `vth data list --json`, `vth data preview <dataset> --json`.
- Backtest: `vth backtest --alpha <name> --dataset <dataset> --json`.
- Paper trading: `vth paper status --json`.
Add `--json` to read results as data. Errors print `Error [CODE]: message`.
"""

_TEXTS: Final[dict[str, str]] = {
    "manage-bots": MANAGE_BOTS_SKILL,
    "manage-department": MANAGE_DEPARTMENT_SKILL,
    "platform": PLATFORM_SKILL,
    "schedules": SCHEDULES_SKILL,
}

_BY_ROLE: Final[dict[Role, tuple[str, ...]]] = {
    "chief": ("manage-bots", "platform", "schedules"),
    "head": ("manage-department", "schedules"),
    "worker": ("schedules",),
}


SkillSource = Literal["builtin", "shared"]


@dataclass(frozen=True)
class BuiltinSkill:
    """One skill the platform copies into ``.vt/skills``: a built-in or a shared skill."""

    name: str
    #: The front-matter description, placeholders replaced.
    description: str
    #: The whole ``SKILL.md`` text, placeholders replaced.
    text: str
    #: ``builtin`` for a role skill of the platform, ``shared`` for a skill of ``.shared/skills``.
    source: SkillSource = "builtin"


def _description(text: str) -> str:
    return parse(text).get("description", "")


def builtins_for(role: Role, bot_id: str, department: str | None) -> list[BuiltinSkill]:
    """The built-in skills of one role, sorted by name, placeholders replaced."""
    skills: list[BuiltinSkill] = []
    for name in sorted(_BY_ROLE[role]):
        text = (
            _TEXTS[name]
            .replace("{id}", bot_id)
            .replace("{department}", department if department is not None else "")
        )
        skills.append(BuiltinSkill(name=name, description=_description(text), text=text))
    return skills


def _is_link_or_junction(path: Path) -> bool:
    if os.path.islink(path):
        return True
    isjunction = getattr(os.path, "isjunction", None)
    return bool(isjunction is not None and isjunction(path))


def _is_real_directory(path: Path) -> bool:
    return not _is_link_or_junction(path) and path.is_dir()


def _is_regular_file(path: Path) -> bool:
    try:
        info = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISREG(info.st_mode)


def _remove_entry(path: Path) -> None:
    """Remove one entry without following a link."""
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return
    if stat.S_ISDIR(info.st_mode) and not _is_link_or_junction(path):
        shutil.rmtree(path)
    else:
        path.unlink()


def _make_directory(path: Path) -> None:
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "posix":
        with contextlib.suppress(OSError):
            path.chmod(0o700)


def effective_builtins(
    root: Path, bot_id: str, skills: Sequence[BuiltinSkill]
) -> list[BuiltinSkill]:
    """The given skills minus those a skill of the bot with the same name hides."""
    own_skills = own_skills_dir(root, bot_id)
    return [skill for skill in skills if not _is_real_directory(own_skills / skill.name)]


def effective_skills(
    root: Path, bot_id: str, entries: Sequence[BuiltinSkill]
) -> list[BuiltinSkill]:
    """Resolve the precedence own, shared, built-in; return the copies to write, sorted by name.

    Of two entries with one name the shared one wins, then an entry of the bot's own skills hides
    what is left.
    """
    chosen: dict[str, BuiltinSkill] = {}
    for skill in entries:
        if SKILL_RE.match(skill.name) is None:
            raise ValueError(f"invalid skill name '{skill.name}'")
        current = chosen.get(skill.name)
        if current is None or (skill.source == "shared" and current.source != "shared"):
            chosen[skill.name] = skill
    return effective_builtins(root, bot_id, [chosen[name] for name in sorted(chosen)])


def sync(root: Path, bot_id: str, entries: Sequence[BuiltinSkill]) -> list[BuiltinSkill]:
    """Write the effective skills into ``.vt/skills`` and remove every other entry.

    ``entries`` are the built-ins of the bot's role and the shared skills; :func:`effective_skills`
    picks what is written, so a copy that a shared skill or an own skill now hides is removed like
    a copy of a skill that no longer exists. The caller holds :func:`bots_lock`. A ``.vt`` or
    ``.vt/skills`` that is a link, junction or not a directory refuses the whole operation with
    :class:`BotForbidden`, reason ``symlink``.
    """
    base = bot_dir(root, bot_id) / ".vt"
    target = builtin_skills_dir(root, bot_id)
    for path in (base, target):
        if os.path.lexists(path) and (_is_link_or_junction(path) or not path.is_dir()):
            raise BotForbidden(f".vt in bot '{bot_id}' is a link", reason="symlink")

    wanted = {skill.name: skill for skill in effective_skills(root, bot_id, entries)}
    _make_directory(base)
    _make_directory(target)
    with os.scandir(target) as scan:
        present = list(scan)
    for entry in present:
        if entry.name not in wanted:
            _remove_entry(Path(entry.path))
    for name in sorted(wanted):
        directory = target / name
        if os.path.lexists(directory) and not _is_real_directory(directory):
            _remove_entry(directory)
        _make_directory(directory)
        skill_file = directory / "SKILL.md"
        if os.path.lexists(skill_file) and not _is_regular_file(skill_file):
            _remove_entry(skill_file)
        data = wanted[name].text.encode("utf-8")
        try:
            current = skill_file.read_bytes()
        except OSError:
            current = None
        if current != data:
            atomic_write(skill_file, data)
    return [wanted[name] for name in sorted(wanted)]


__all__ = [
    "BUILTIN_NAMES",
    "MANAGE_BOTS_SKILL",
    "MANAGE_DEPARTMENT_SKILL",
    "PLATFORM_SKILL",
    "SCHEDULES_SKILL",
    "BuiltinSkill",
    "SkillSource",
    "builtins_for",
    "effective_builtins",
    "effective_skills",
    "sync",
]
