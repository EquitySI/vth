"""The bot store: bootstrap, reads, mutations and their audit lines (Spec 31 sections 3 and 7)."""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import stat
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Protocol

from vector_trading.services.bots._lock import bots_lock, is_locked
from vector_trading.services.bots.atomic import atomic_write
from vector_trading.services.bots.audit import BotAudit
from vector_trading.services.bots.avatar import read_avatar
from vector_trading.services.bots.defaults import (
    BOT_AGENT_MD,
    CHIEF_AGENT_MD,
    CHIEF_AGENT_MD_V2,
    CHIEF_DESCRIPTION,
    CHIEF_NAME,
    CHIEF_SOUL_MD,
    DEFAULT_DESCRIPTION,
    DEFAULT_SOUL_MD,
    FATHER_AGENT_MD_V1,
    FATHER_DESCRIPTION_V1,
    FATHER_NAME_V1,
    LEGACY_FATHER_SKILLS,
    MEMORY_INDEX,
)
from vector_trading.services.bots.errors import (
    BotExists,
    BotForbidden,
    BotInvalid,
    BotLimit,
    BotNotFound,
    DepartmentNotFound,
    ScheduleBusy,
)
from vector_trading.services.bots.ids import check_bot_id, default_name
from vector_trading.services.bots.layout import (
    LAYOUT,
    LEGACY_AGENT_FILE,
    LEGACY_MEMORY_DIR,
    LEGACY_SKILLS_DIR,
    compose_agents,
    migrate_home,
    read_layout,
    split_agents,
)
from vector_trading.services.bots.model import (
    FATHER_ID,
    Bot,
    HarnessSettings,
    check_description,
    check_extra_args,
    check_harness_model,
    check_harness_name,
    check_harness_reasoning,
    check_name,
    check_platform_access,
    dump_bot,
    load_bot,
)
from vector_trading.services.bots.paths import (
    AGENTS_FILE,
    MEMORY_INDEX_FILE,
    SKILLS_PARTS,
    SOUL_FILE,
    bots_root,
    commands_file,
    list_bot_ids,
    lock_path,
    logs_dir,
    runs_file,
    schedule_file,
)

if TYPE_CHECKING:
    from vector_trading.services.bots.template_store import Template

MAX_BOTS_BESIDES_FATHER: Final = 100
#: How long a command waits for another one that sets up the chief of staff on a new home.
FIRST_RUN_LOCK_SECONDS: Final = 30.0
MAX_MEMORY_FILES: Final = 100
MAX_MEMORY_FILE_BYTES: Final = 64 * 1024
MAX_MEMORY_BYTES: Final = 1024 * 1024
MAX_FILE_BYTES: Final = 10 * 1024 * 1024
MAX_FILES_BYTES: Final = 200 * 1024 * 1024

#: The unchanged old chief texts that the bootstrap replaces with ``CHIEF_AGENT_MD`` (4.3).
_UPGRADED_AGENT_MD: Final = frozenset(
    {FATHER_AGENT_MD_V1.encode("utf-8"), CHIEF_AGENT_MD_V2.encode("utf-8")}
)

_MEMORY_NAME_RE = re.compile(r"\A[a-z0-9][a-z0-9._-]{0,63}\.md\Z", re.ASCII)

#: ``.vt/origin.json``: the template a bot was made from (Spec 39 section 1); read when present.
ORIGIN_SCHEMA: Final = "vt.bot_origin.v1"
_MAX_ORIGIN_BYTES: Final = 1024

#: What a deleted bot leaves in its trashed ``.vt/`` directory and a restore puts back.
_TRASHED_FILES: Final[tuple[tuple[str, Callable[[Path, str], Path]], ...]] = (
    ("schedules.json", schedule_file),
    ("schedule-runs.jsonl", runs_file),
    ("commands.json", commands_file),
    ("logs", logs_dir),
)
_TRASH_NAME_RE = re.compile(
    r"\A(?P<bot>[a-z][a-z0-9-]{0,62})\.(?P<stamp>[0-9]{8}T[0-9]{6}Z)(?:\.(?P<count>[0-9]+))?\Z",
    re.ASCII,
)


class DepartmentsPort(Protocol):
    """The departments operations ``BotStore`` needs (Spec 31 section 8)."""

    def exists(self, department_id: str) -> bool: ...

    def department_of(self, bot_id: str) -> tuple[str | None, bool]: ...

    def add_member(self, department_id: str, bot_id: str) -> None: ...

    def remove_bot(self, bot_id: str) -> None: ...


class _Unset:
    """Type of the sentinel for an edit option that was not given."""

    __slots__ = ()

    def __repr__(self) -> str:
        return "UNSET"


UNSET: Final = _Unset()


def _path_exists(path: Path) -> bool:
    return os.path.lexists(path)


def _is_link_or_junction(path: Path) -> bool:
    if os.path.islink(path):
        return True
    isjunction = getattr(os.path, "isjunction", None)
    return bool(isjunction is not None and isjunction(path))


def _is_regular_file(path: Path) -> bool:
    try:
        info = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISREG(info.st_mode)


def _entries(path: Path) -> list[os.DirEntry[str]]:
    try:
        with os.scandir(path) as scan:
            return list(scan)
    except OSError:
        return []


def _count_skills(path: Path) -> int:
    count = 0
    for entry in _entries(path):
        if not entry.is_dir(follow_symlinks=False):
            continue
        try:
            info = os.lstat(Path(entry.path) / "SKILL.md")
        except OSError:
            continue
        if stat.S_ISREG(info.st_mode):
            count += 1
    return count


def _memory_stats(directory: Path) -> tuple[int, int, bool]:
    """Count the index at the bot root and the notes in ``memory/``."""
    count = 0
    total = 0
    over = False
    candidates: list[tuple[str, os.stat_result]] = []
    try:
        info = os.lstat(directory / MEMORY_INDEX_FILE)
    except OSError:
        info = None
    if info is not None:
        candidates.append((MEMORY_INDEX_FILE, info))
    notes = directory / "memory"
    if not _is_link_or_junction(notes):
        for entry in _entries(notes):
            if _MEMORY_NAME_RE.match(entry.name) is None:
                continue
            try:
                candidates.append((entry.name, entry.stat(follow_symlinks=False)))
            except OSError:
                continue
    for _name, details in candidates:
        if not stat.S_ISREG(details.st_mode):
            continue
        count += 1
        total += details.st_size
        if details.st_size > MAX_MEMORY_FILE_BYTES:
            over = True
    return count, total, over or count > MAX_MEMORY_FILES or total > MAX_MEMORY_BYTES


def _own_skills_count(directory: Path) -> int:
    """Count ``.agents/skills/<s>/SKILL.md``; a link at ``.agents`` or ``skills`` counts none."""
    current = directory
    for part in SKILLS_PARTS:
        current = current / part
        if _is_link_or_junction(current):
            return 0
    return _count_skills(current)


def read_origin(directory: Path) -> str | None:
    """Return the template id of ``.vt/origin.json``, or ``None`` when it is missing or invalid."""
    path = directory / ".vt" / "origin.json"
    if _is_link_or_junction(directory / ".vt") or not _is_regular_file(path):
        return None
    try:
        info = os.lstat(path)
        if info.st_size > _MAX_ORIGIN_BYTES:
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("schema") != ORIGIN_SCHEMA:
        return None
    template = data.get("template")
    if not isinstance(template, str):
        return None
    try:
        check_bot_id(template, creating=False)
    except BotInvalid:
        return None
    return template


def _files_stats(path: Path) -> tuple[int, int, bool]:
    count = 0
    total = 0
    over = False
    for current, _directories, names in os.walk(path, followlinks=False):
        for name in names:
            try:
                info = os.lstat(Path(current) / name)
            except OSError:
                continue
            if not stat.S_ISREG(info.st_mode):
                continue
            count += 1
            total += info.st_size
            if info.st_size > MAX_FILE_BYTES:
                over = True
    return count, total, over or total > MAX_FILES_BYTES


class BotStore:
    """Bots below one home: the chief of staff bootstrap, reads, mutations and audit lines."""

    def __init__(
        self,
        home: Path,
        clock: Callable[[], datetime],
        departments: DepartmentsPort | None = None,
        actor: str = "user",
        origin: str = "local",
    ) -> None:
        self.home = home
        self.root = bots_root(home)
        self.audit = BotAudit(self.root, clock)
        self._clock = clock
        self._departments = departments
        self.actor = actor
        self.origin = origin

    def _now(self) -> datetime:
        return self._clock().astimezone(UTC)

    def _now_ts(self) -> str:
        return self._now().strftime("%Y-%m-%dT%H:%M:%SZ")

    @staticmethod
    def _ensure_dir(path: Path) -> None:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        if os.name == "posix":
            with contextlib.suppress(OSError):
                path.chmod(0o700)

    @staticmethod
    def _ensure_file(path: Path, text: str) -> None:
        if _path_exists(path):
            return
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        atomic_write(path, text.encode("utf-8"))

    @staticmethod
    def _remove_path(path: Path) -> None:
        try:
            if path.is_symlink() or not path.is_dir():
                path.unlink()
            else:
                shutil.rmtree(path)
        except FileNotFoundError:
            return

    def _existing_dir(self, bot_id: str) -> Path:
        check_bot_id(bot_id, creating=False)
        directory = self.root / bot_id
        if not directory.is_dir() or not (directory / "bot.json").is_file():
            raise BotNotFound(f"bot '{bot_id}' not found")
        return directory

    def _audit(self, command: str, target: str) -> None:
        self.audit.write(
            kind="mutation",
            actor=self.actor,
            origin=self.origin,
            command=command,
            target=target,
            ok=True,
            code=None,
            exit=None,
            duration_ms=0,
        )

    def _write_model(self, bot: Bot) -> None:
        with bots_lock(self.root):
            directory = self._existing_dir(bot.id)
            atomic_write(directory / "bot.json", dump_bot(bot))

    def ensure_father(self) -> None:
        """Create the chief of staff and its default files when missing (Spec 32 section 4.3).

        A home that is not in layout 2 is migrated here, after the unchanged legacy skills of
        the chief are removed (they would otherwise move to ``.agents/skills``) and before its
        legacy instruction text is upgraded (that text is read from the ``AGENTS.md`` user part).

        Every command that lists bots comes here first, so on a new home several of them wait for
        the one that writes the chief's files, each of which waits for the disk.
        """
        with bots_lock(self.root, timeout=FIRST_RUN_LOCK_SECONDS):
            self._ensure_dir(self.root)
            father = self.root / FATHER_ID
            self._ensure_dir(father)
            bot_json = father / "bot.json"
            if not _path_exists(bot_json):
                now = self._now_ts()
                created = Bot(
                    id=FATHER_ID,
                    name=CHIEF_NAME,
                    description=CHIEF_DESCRIPTION,
                    kind="father",
                    enabled=True,
                    harness=HarnessSettings(),
                    platform_access="read",
                    created_at=now,
                    updated_at=now,
                )
                atomic_write(bot_json, dump_bot(created))
            if not _path_exists(father / AGENTS_FILE) and not _path_exists(
                father / LEGACY_AGENT_FILE
            ):
                self._ensure_file(father / AGENTS_FILE, CHIEF_AGENT_MD)
            self._ensure_file(father / SOUL_FILE, CHIEF_SOUL_MD)
            if not _path_exists(father / LEGACY_MEMORY_DIR / MEMORY_INDEX_FILE):
                self._ensure_file(father / MEMORY_INDEX_FILE, MEMORY_INDEX)
            self._ensure_dir(father / LEGACY_MEMORY_DIR)
            self._ensure_dir(father.joinpath(*SKILLS_PARTS))
            self._ensure_dir(father / "files")
            self._upgrade_father(father)
            if read_layout(self.root) != LAYOUT:
                migrate_home(self.root, clock=self._clock, actor=self.actor, origin=self.origin)
            self._upgrade_father_agents(father)
            load_bot(father)

    def _upgrade_father(self, father: Path) -> None:
        """Upgrade unchanged old names and skills of the chief of staff (Spec 32 section 4.3).

        Every step is independent and idempotent, writes no audit line, and keeps content the
        user changed. The legacy skills are looked for in ``skills/`` and ``.agents/skills/``.
        """
        bot_json = father / "bot.json"
        bot = load_bot(father)
        if (
            _is_regular_file(bot_json)
            and bot.name == FATHER_NAME_V1
            and bot.description == FATHER_DESCRIPTION_V1
        ):
            atomic_write(
                bot_json,
                dump_bot(
                    replace(
                        bot,
                        name=CHIEF_NAME,
                        description=CHIEF_DESCRIPTION,
                        updated_at=self._now_ts(),
                    )
                ),
            )
        for parts in ((LEGACY_SKILLS_DIR,), SKILLS_PARTS):
            if any(
                _is_link_or_junction(father.joinpath(*parts[: index + 1]))
                for index in range(len(parts))
            ):
                continue
            for name, text in LEGACY_FATHER_SKILLS.items():
                directory = father.joinpath(*parts, name)
                if self._is_legacy_skill_directory(directory, text):
                    shutil.rmtree(directory)

    def _upgrade_father_agents(self, father: Path) -> None:
        """Replace an unchanged legacy text in the ``AGENTS.md`` user part of the chief.

        The tail below the marker line is kept; a user part the user changed is left alone.
        """
        agents = father / AGENTS_FILE
        if not _is_regular_file(agents):
            return
        try:
            text = agents.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            return
        user, tail = split_agents(text)
        if user.encode("utf-8") not in _UPGRADED_AGENT_MD:
            return
        upgraded = CHIEF_AGENT_MD if tail is None else compose_agents(CHIEF_AGENT_MD, tail)
        atomic_write(agents, upgraded.encode("utf-8"))

    @staticmethod
    def _is_legacy_skill_directory(directory: Path, text: str) -> bool:
        """Whether ``directory`` holds exactly one regular ``SKILL.md`` of the version 1 text."""
        if _is_link_or_junction(directory) or not directory.is_dir():
            return False
        try:
            with os.scandir(directory) as scan:
                entries = list(scan)
        except OSError:
            return False
        if len(entries) != 1 or entries[0].name != "SKILL.md":
            return False
        skill_file = directory / "SKILL.md"
        if not _is_regular_file(skill_file):
            return False
        try:
            return skill_file.read_bytes() == text.encode("utf-8")
        except OSError:
            return False

    def list(self) -> list[dict[str, Any]]:
        """Return the BotInfo of every bot, the chief of staff first then the ids sorted."""
        return [self.info(self.get(bot_id)) for bot_id in list_bot_ids(self.root)]

    def get(self, bot_id: str) -> Bot:
        """Load one bot, or raise :class:`BotNotFound`."""
        return load_bot(self._existing_dir(bot_id))

    def avatar(self, bot_id: str) -> dict[str, Any]:
        """The ``avatar`` of ``bots list`` and ``bots show`` (Spec 31 section 7.1): the mark and
        what the picture is, never the picture itself."""
        found = read_avatar(self.root, bot_id)
        picture = found["picture"]
        if picture is not None:
            picture = {key: picture[key] for key in ("mime", "bytes", "sha256")}
        return {**{key: found[key] for key in ("style", "tint", "custom")}, "picture": picture}

    def stats(self, bot_id: str) -> dict[str, Any]:
        """Return the ``stats`` object of BotInfo (Spec 31 section 7.1)."""
        directory = self._existing_dir(bot_id)
        skills = _own_skills_count(directory)
        memory_files, memory_bytes, memory_over = _memory_stats(directory)
        files, files_bytes, files_over = _files_stats(directory / "files")
        return {
            "skills": skills,
            "memory_files": memory_files,
            "memory_bytes": memory_bytes,
            "files": files,
            "files_bytes": files_bytes,
            "over_limit": memory_over or files_over,
        }

    def info(self, bot: Bot) -> dict[str, Any]:
        """Build the BotInfo object of Spec 31 section 7.1."""
        department: str | None = None
        is_head = False
        if bot.kind != "father" and self._departments is not None:
            department, is_head = self._departments.department_of(bot.id)
        return {
            "id": bot.id,
            "name": bot.name,
            "description": bot.description,
            "kind": bot.kind,
            "enabled": bot.enabled,
            "department": department,
            "is_head": is_head,
            "harness": {
                "name": bot.harness.name,
                "model": bot.harness.model,
                "reasoning": bot.harness.reasoning,
                "extra_args": list(bot.harness.extra_args),
            },
            "platform_access": bot.platform_access,
            "template": read_origin(self.root / bot.id),
            "dir": f"bots/{bot.id}",
            "created_at": bot.created_at,
            "updated_at": bot.updated_at,
            "stats": self.stats(bot.id),
        }

    def create(
        self,
        bot_id: str,
        *,
        name: str | None = None,
        description: str | None = None,
        department: str | None = None,
        harness: str | None = None,
        model: str | None = None,
        reasoning: str | None = None,
        platform_access: str | None = None,
        extra_args: Sequence[str] | None = None,
        template: Template | None = None,
    ) -> dict[str, Any]:
        """Create a bot from the options of ``bots create`` (Spec 31 section 7.3).

        With ``template`` the bot starts from its files, and its name, description and platform
        access default to the manifest; an option that is given wins (Spec 39 section 6).
        """
        check_bot_id(bot_id, creating=True)
        if name is not None:
            display_name = check_name(name)
        else:
            display_name = default_name(bot_id) if template is None else template.name
        if description is not None:
            bot_description = check_description(description)
        else:
            bot_description = "" if template is None else template.description
        harness_name = check_harness_name(harness)
        model_value = check_harness_model(model)
        reasoning_value = check_harness_reasoning(reasoning)
        if platform_access is None:
            platform_access = "read" if template is None else template.platform_access
        access = check_platform_access(platform_access)
        args = check_extra_args(extra_args)
        departments = self._departments
        if department is not None:
            if departments is None:
                raise BotInvalid("departments are not available", reason="departments")
            if not departments.exists(department):
                raise DepartmentNotFound(f"department '{department}' not found")
        now = self._now_ts()
        bot = Bot(
            id=bot_id,
            name=display_name,
            description=bot_description,
            kind="bot",
            enabled=True,
            harness=HarnessSettings(
                name=harness_name,
                model=model_value,
                reasoning=reasoning_value,
                extra_args=args,
            ),
            platform_access=access,
            created_at=now,
            updated_at=now,
        )
        target = self.root / bot_id
        with bots_lock(self.root):
            if _path_exists(target):
                raise BotExists(f"bot '{bot_id}' already exists")
            self._check_bot_limit()
            temporary = self.root / f".{bot_id}.creating.{os.getpid()}"
            self._remove_path(temporary)
            self._remove_schedule_files(bot_id)
            try:
                self._write_new_bot(temporary, bot, template)
                try:
                    os.rename(temporary, target)
                except OSError as exc:
                    if _path_exists(target):
                        raise BotExists(f"bot '{bot_id}' already exists") from exc
                    raise
            except BaseException:
                self._remove_path(temporary)
                raise
            if department is not None and departments is not None:
                departments.add_member(department, bot_id)
        self._audit("bots create", bot_id)
        return self.info(self.get(bot_id))

    def _check_bot_limit(self) -> None:
        existing = list_bot_ids(self.root)
        others = len(existing) - (1 if FATHER_ID in existing else 0)
        if others >= MAX_BOTS_BESIDES_FATHER:
            raise BotLimit(
                f"at most {MAX_BOTS_BESIDES_FATHER} bots are allowed besides the chief of staff",
                reason="limit",
                limit="bots",
            )

    def _write_new_bot(self, directory: Path, bot: Bot, template: Template | None) -> None:
        directory.mkdir(mode=0o700)
        if os.name == "posix":
            with contextlib.suppress(OSError):
                directory.chmod(0o700)
        atomic_write(directory / "bot.json", dump_bot(bot))
        if template is None:
            agent_text = BOT_AGENT_MD.format(
                name=bot.name,
                description=bot.description or DEFAULT_DESCRIPTION,
            )
            soul_text, memory_text = DEFAULT_SOUL_MD, MEMORY_INDEX
        else:
            agent_text, soul_text = template.agents_md, template.soul_md
            memory_text = MEMORY_INDEX if template.memory_md is None else template.memory_md
        atomic_write(directory / AGENTS_FILE, agent_text.encode("utf-8"))
        atomic_write(directory / SOUL_FILE, soul_text.encode("utf-8"))
        atomic_write(directory / MEMORY_INDEX_FILE, memory_text.encode("utf-8"))
        (directory / "memory").mkdir(mode=0o700)
        agents_dir = directory / SKILLS_PARTS[0]
        agents_dir.mkdir(mode=0o700)
        skills_dir = agents_dir / SKILLS_PARTS[1]
        skills_dir.mkdir(mode=0o700)
        (directory / "files").mkdir(mode=0o700)
        if template is not None:
            for skill, text in template.skills:
                (skills_dir / skill).mkdir(mode=0o700)
                atomic_write(skills_dir / skill / "SKILL.md", text.encode("utf-8"))
            (directory / ".vt").mkdir(mode=0o700)
            origin = {
                "schema": ORIGIN_SCHEMA,
                "template": template.id,
                "template_version": template.version,
            }
            atomic_write(
                directory / ".vt" / "origin.json",
                (json.dumps(origin, indent=2) + "\n").encode("utf-8"),
            )

    def edit(
        self,
        bot_id: str,
        *,
        name: str | None = None,
        description: str | None = None,
        harness: str | _Unset | None = UNSET,
        model: str | _Unset | None = UNSET,
        reasoning: str | _Unset | None = UNSET,
        platform_access: str | _Unset = UNSET,
        extra_args: Sequence[str] | _Unset = UNSET,
        clear_model: bool = False,
        clear_reasoning: bool = False,
        clear_args: bool = False,
    ) -> dict[str, Any]:
        """Edit one bot from the options of ``bots edit`` (Spec 31 section 7.3)."""
        provided = (
            name is not None
            or description is not None
            or not isinstance(harness, _Unset)
            or not isinstance(model, _Unset)
            or not isinstance(reasoning, _Unset)
            or not isinstance(platform_access, _Unset)
            or not isinstance(extra_args, _Unset)
            or clear_model
            or clear_reasoning
            or clear_args
        )
        if not provided:
            raise BotInvalid("edit needs at least one option", reason="nothing")
        if clear_model and not isinstance(model, _Unset):
            raise BotInvalid("use either --model or --clear-model, not both", reason="options")
        if clear_reasoning and not isinstance(reasoning, _Unset):
            raise BotInvalid(
                "use either --reasoning or --clear-reasoning, not both", reason="options"
            )
        if clear_args and not isinstance(extra_args, _Unset):
            raise BotInvalid("use either --arg or --clear-args, not both", reason="options")

        bot = self.get(bot_id)
        if bot.kind == "father" and (
            not isinstance(platform_access, _Unset)
            or not isinstance(extra_args, _Unset)
            or clear_args
        ):
            raise BotForbidden(
                "the chief of staff cannot be given platform access or extra arguments",
                reason="father",
            )

        new_name = bot.name if name is None else check_name(name)
        new_description = bot.description if description is None else check_description(description)
        harness_name = bot.harness.name
        changed_harness = False
        if not isinstance(harness, _Unset):
            harness_name = check_harness_name(harness)
            changed_harness = harness_name != bot.harness.name
        if clear_model:
            model_value = None
        elif isinstance(model, _Unset):
            model_value = None if changed_harness else bot.harness.model
        else:
            model_value = check_harness_model(model)
        if clear_reasoning:
            reasoning_value = None
        elif isinstance(reasoning, _Unset):
            reasoning_value = None if changed_harness else bot.harness.reasoning
        else:
            reasoning_value = check_harness_reasoning(reasoning)
        if clear_args:
            args = []
        elif isinstance(extra_args, _Unset):
            args = list(bot.harness.extra_args)
        else:
            args = check_extra_args(extra_args)
        access = (
            bot.platform_access
            if isinstance(platform_access, _Unset)
            else check_platform_access(platform_access)
        )
        updated = replace(
            bot,
            name=new_name,
            description=new_description,
            harness=HarnessSettings(
                name=harness_name,
                model=model_value,
                reasoning=reasoning_value,
                extra_args=args,
            ),
            platform_access=access,
            updated_at=self._now_ts(),
        )
        self._write_model(updated)
        self._audit("bots edit", bot_id)
        return self.info(updated)

    def set_enabled(self, bot_id: str, enabled: bool) -> dict[str, Any]:
        """Enable or disable a bot (Spec 31 section 7.3)."""
        bot = self.get(bot_id)
        if bot.kind == "father":
            message = (
                "the chief of staff cannot be enabled"
                if enabled
                else "the chief of staff cannot be disabled"
            )
            raise BotForbidden(message, reason="father")
        updated = replace(bot, enabled=enabled, updated_at=self._now_ts())
        self._write_model(updated)
        self._audit("bots enable" if enabled else "bots disable", bot_id)
        return self.info(updated)

    def delete(self, bot_id: str, *, purge: bool = False) -> dict[str, Any]:
        """Delete a bot to ``.trash`` or permanently with ``purge`` (Spec 32 section 7.7)."""
        bot = self.get(bot_id)
        if bot.kind == "father":
            raise BotForbidden("the chief of staff cannot be deleted", reason="father")
        stamp = self._now().strftime("%Y%m%dT%H%M%SZ")
        trash = None if purge else self._trash_path(bot_id, stamp)
        departments = self._departments
        run_lock = lock_path(self.root, f"run-{bot_id}")
        with bots_lock(self.root):
            directory = self._existing_dir(bot_id)
            if is_locked(run_lock):
                raise ScheduleBusy(
                    f"bot '{bot_id}' is running a scheduled turn; try again when it ends",
                    reason="overlap",
                )
            if departments is not None:
                departments.remove_bot(bot_id)
            trash_field: str | None = None
            if trash is None:
                self._remove_path(directory)
            else:
                self._ensure_dir(self.root / ".trash")
                os.rename(directory, trash)
                trash_field = f"bots/.trash/{trash.name}"
                self._move_schedule_files(bot_id, trash)
            self._remove_schedule_files(bot_id)
        self._audit("bots delete", bot_id)
        return {"id": bot_id, "deleted": True, "purged": purge, "trash": trash_field}

    def restore(self, bot_id: str, *, trash: str | None = None) -> dict[str, Any]:
        """Bring a deleted bot back from ``.trash`` (Spec 32 section 7.7).

        ``trash`` is the directory name in ``.trash``; the newest one of the bot when omitted. The
        bot comes back with its schedules, run history, registered commands and run logs; files a
        deleted bot of the same id left in ``.schedules`` are removed first. Department membership
        ended with the delete and is not restored.
        """
        check_bot_id(bot_id, creating=True)
        target = self.root / bot_id
        with bots_lock(self.root):
            source = self._trashed(bot_id, trash)
            if _path_exists(target):
                raise BotExists(f"bot '{bot_id}' already exists")
            self._check_bot_limit()
            os.rename(source, target)
            try:
                load_bot(target)
            except BaseException:
                os.rename(target, source)
                raise
            self._remove_schedule_files(bot_id)
            kept = target / ".vt"
            if not _is_link_or_junction(kept):
                for name, place in _TRASHED_FILES:
                    if _path_exists(kept / name):
                        destination = place(self.root, bot_id)
                        self._ensure_dir(destination.parent)
                        os.replace(kept / name, destination)
        self._audit("bots restore", bot_id)
        return self.info(self.get(bot_id))

    def _trashed(self, bot_id: str, name: str | None) -> Path:
        """The trashed directory ``name`` of ``bot_id``, or its newest one."""
        directory = self.root / ".trash"
        found: list[tuple[str, int, str]] = []
        for entry in _entries(directory):
            match = _TRASH_NAME_RE.match(entry.name)
            if match is None or match["bot"] != bot_id or not entry.is_dir(follow_symlinks=False):
                continue
            if name is None or entry.name == name:
                found.append((match["stamp"], int(match["count"] or 1), entry.name))
        if not found:
            shown = f"bot '{bot_id}'" if name is None else f"'{name}' of bot '{bot_id}'"
            raise BotNotFound(f"{shown} is not in bots/.trash")
        return directory / max(found)[2]

    def _remove_schedule_files(self, bot_id: str) -> None:
        """Remove every file kept for ``bot_id`` in ``.schedules``, its run lock included."""
        for _name, place in _TRASHED_FILES:
            self._remove_path(place(self.root, bot_id))
        self._remove_path(lock_path(self.root, f"run-{bot_id}"))

    def _move_schedule_files(self, bot_id: str, trash: Path) -> None:
        """Move the schedule files, commands and run logs of a deleted bot into its trashed
        directory. A file of the same name that the bot itself wrote there is removed, so a
        restore only brings back what vth kept."""
        directory = trash / ".vt"
        if _is_link_or_junction(directory) or not directory.is_dir():
            self._remove_path(directory)
        for name, place in _TRASHED_FILES:
            kept = directory / name
            self._remove_path(kept)
            source = place(self.root, bot_id)
            if _path_exists(source):
                self._ensure_dir(directory)
                os.replace(source, kept)

    def _trash_path(self, bot_id: str, stamp: str) -> Path:
        trash_dir = self.root / ".trash"
        candidate = trash_dir / f"{bot_id}.{stamp}"
        counter = 2
        while _path_exists(candidate):
            candidate = trash_dir / f"{bot_id}.{stamp}.{counter}"
            counter += 1
        return candidate


__all__ = [
    "MAX_BOTS_BESIDES_FATHER",
    "MAX_FILES_BYTES",
    "MAX_FILE_BYTES",
    "MAX_MEMORY_BYTES",
    "MAX_MEMORY_FILES",
    "MAX_MEMORY_FILE_BYTES",
    "BotStore",
    "DepartmentsPort",
    "read_origin",
]
