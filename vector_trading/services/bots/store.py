"""The bot store: bootstrap, reads, mutations and their audit lines (Spec 31 sections 3 and 7)."""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import stat
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final, Protocol

from vector_trading.services.bots._lock import bots_lock
from vector_trading.services.bots.atomic import atomic_write
from vector_trading.services.bots.audit import BotAudit
from vector_trading.services.bots.defaults import (
    BOT_AGENT_MD,
    DEFAULT_DESCRIPTION,
    FATHER_AGENT_MD,
    FATHER_SKILLS,
    MEMORY_INDEX,
)
from vector_trading.services.bots.errors import (
    BotExists,
    BotForbidden,
    BotInvalid,
    BotLimit,
    BotNotFound,
    DepartmentNotFound,
)
from vector_trading.services.bots.ids import check_bot_id, default_name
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
from vector_trading.services.bots.paths import bots_root, list_bot_ids

MAX_BOTS_BESIDES_FATHER: Final = 100
MAX_MEMORY_FILES: Final = 100
MAX_MEMORY_FILE_BYTES: Final = 64 * 1024
MAX_MEMORY_BYTES: Final = 1024 * 1024
MAX_FILE_BYTES: Final = 10 * 1024 * 1024
MAX_FILES_BYTES: Final = 200 * 1024 * 1024

_MEMORY_NAME_RE = re.compile(r"\A[a-z0-9][a-z0-9._-]{0,63}\.md\Z", re.ASCII)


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


def _memory_stats(path: Path) -> tuple[int, int, bool]:
    count = 0
    total = 0
    over = False
    for entry in _entries(path):
        if entry.name != "MEMORY.md" and _MEMORY_NAME_RE.match(entry.name) is None:
            continue
        try:
            info = entry.stat(follow_symlinks=False)
        except OSError:
            continue
        if not stat.S_ISREG(info.st_mode):
            continue
        count += 1
        total += info.st_size
        if info.st_size > MAX_MEMORY_FILE_BYTES:
            over = True
    return count, total, over or count > MAX_MEMORY_FILES or total > MAX_MEMORY_BYTES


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
    """Bots below one home: the Father bootstrap, reads, mutations and audit lines."""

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
        """Create the Father and its default files when missing (Spec 31 section 3.1)."""
        with bots_lock(self.root):
            self._ensure_dir(self.root)
            father = self.root / FATHER_ID
            self._ensure_dir(father)
            bot_json = father / "bot.json"
            if not _path_exists(bot_json):
                now = self._now_ts()
                created = Bot(
                    id=FATHER_ID,
                    name="Father",
                    description="Manages every bot and department and can run the platform.",
                    kind="father",
                    enabled=True,
                    harness=HarnessSettings(),
                    platform_access="read",
                    created_at=now,
                    updated_at=now,
                )
                atomic_write(bot_json, dump_bot(created))
            self._ensure_file(father / "AGENT.md", FATHER_AGENT_MD)
            for skill_name, skill_text in FATHER_SKILLS.items():
                skill_dir = father / "skills" / skill_name
                self._ensure_dir(skill_dir)
                self._ensure_file(skill_dir / "SKILL.md", skill_text)
            self._ensure_dir(father / "memory")
            self._ensure_file(father / "memory" / "MEMORY.md", MEMORY_INDEX)
            self._ensure_dir(father / "files")
            load_bot(father)

    def list(self) -> list[dict[str, Any]]:
        """Return the BotInfo of every bot, the Father first then the ids sorted."""
        return [self.info(self.get(bot_id)) for bot_id in list_bot_ids(self.root)]

    def get(self, bot_id: str) -> Bot:
        """Load one bot, or raise :class:`BotNotFound`."""
        return load_bot(self._existing_dir(bot_id))

    def stats(self, bot_id: str) -> dict[str, Any]:
        """Return the ``stats`` object of BotInfo (Spec 31 section 7.1)."""
        directory = self._existing_dir(bot_id)
        skills = _count_skills(directory / "skills")
        memory_files, memory_bytes, memory_over = _memory_stats(directory / "memory")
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
        platform_access: str = "read",
        extra_args: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        """Create a bot from the options of ``bots create`` (Spec 31 section 7.3)."""
        check_bot_id(bot_id, creating=True)
        display_name = default_name(bot_id) if name is None else check_name(name)
        bot_description = "" if description is None else check_description(description)
        harness_name = check_harness_name(harness)
        model_value = check_harness_model(model)
        reasoning_value = check_harness_reasoning(reasoning)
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
            existing = list_bot_ids(self.root)
            others = len(existing) - (1 if FATHER_ID in existing else 0)
            if others >= MAX_BOTS_BESIDES_FATHER:
                raise BotLimit(
                    f"at most {MAX_BOTS_BESIDES_FATHER} bots are allowed besides the Father",
                    reason="limit",
                    limit="bots",
                )
            temporary = self.root / f".{bot_id}.creating.{os.getpid()}"
            self._remove_path(temporary)
            try:
                self._write_new_bot(temporary, bot)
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

    def _write_new_bot(self, directory: Path, bot: Bot) -> None:
        directory.mkdir(mode=0o700)
        if os.name == "posix":
            with contextlib.suppress(OSError):
                directory.chmod(0o700)
        atomic_write(directory / "bot.json", dump_bot(bot))
        agent_text = BOT_AGENT_MD.format(
            name=bot.name,
            description=bot.description or DEFAULT_DESCRIPTION,
        )
        atomic_write(directory / "AGENT.md", agent_text.encode("utf-8"))
        memory = directory / "memory"
        memory.mkdir(mode=0o700)
        atomic_write(memory / "MEMORY.md", MEMORY_INDEX.encode("utf-8"))
        (directory / "skills").mkdir(mode=0o700)
        (directory / "files").mkdir(mode=0o700)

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
                "the Father cannot be given platform access or extra arguments",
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
            message = "the Father cannot be enabled" if enabled else "the Father cannot be disabled"
            raise BotForbidden(message, reason="father")
        updated = replace(bot, enabled=enabled, updated_at=self._now_ts())
        self._write_model(updated)
        self._audit("bots enable" if enabled else "bots disable", bot_id)
        return self.info(updated)

    def delete(self, bot_id: str, *, purge: bool = False) -> dict[str, Any]:
        """Delete a bot to ``.trash`` or permanently with ``purge`` (Spec 31 section 7.3)."""
        bot = self.get(bot_id)
        if bot.kind == "father":
            raise BotForbidden("the Father cannot be deleted", reason="father")
        stamp = self._now().strftime("%Y%m%dT%H%M%SZ")
        trash = None if purge else self._trash_path(bot_id, stamp)
        departments = self._departments
        with bots_lock(self.root):
            directory = self._existing_dir(bot_id)
            if departments is not None:
                departments.remove_bot(bot_id)
            if trash is None:
                self._remove_path(directory)
                trash_field: str | None = None
            else:
                self._ensure_dir(self.root / ".trash")
                os.rename(directory, trash)
                trash_field = f"bots/.trash/{trash.name}"
        self._audit("bots delete", bot_id)
        return {"id": bot_id, "deleted": True, "purged": purge, "trash": trash_field}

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
]
