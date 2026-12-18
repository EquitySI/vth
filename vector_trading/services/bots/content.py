"""Reads and writes of a bot's AGENTS.md, SOUL.md, skills, memory and files (Spec 31 sections 2.5
to 2.9, Spec 39 sections 2 and 5).

Every path goes through :func:`confine`, every write takes :func:`bots_lock`, and every write that
takes ``--if-match`` compares the current digest inside that lock. The module also exposes the
read-only primitives the instruction renderer needs, so scanning a skill directory has one
implementation.
"""

from __future__ import annotations

import binascii
import contextlib
import hashlib
import os
import re
import shutil
import stat
from base64 import b64decode, b64encode
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from vector_trading.services.bots._lock import bots_lock
from vector_trading.services.bots.atomic import atomic_write
from vector_trading.services.bots.authority import role_of
from vector_trading.services.bots.builtin import BuiltinSkill, builtins_for, effective_skills
from vector_trading.services.bots.defaults import (
    BOT_AGENT_MD,
    CHIEF_AGENT_MD,
    CHIEF_SOUL_MD,
    DEFAULT_DESCRIPTION,
    DEFAULT_SOUL_MD,
)
from vector_trading.services.bots.defaults import MEMORY_INDEX as DEFAULT_MEMORY_INDEX
from vector_trading.services.bots.errors import BotConflict, BotForbidden, BotInvalid, BotLimit
from vector_trading.services.bots.frontmatter import parse
from vector_trading.services.bots.ids import SKILL_RE
from vector_trading.services.bots.layout import (
    MAX_AGENT_BYTES,
    TAIL_MARKER,
    compose_agents,
    split_agents,
)
from vector_trading.services.bots.model import Bot, load_bot
from vector_trading.services.bots.paths import (
    AGENTS_FILE,
    MEMORY_INDEX_FILE,
    SKILLS_PARTS,
    SOUL_FILE,
    Area,
    bot_dir,
    confine,
    confine_shared,
    shared_skills_dir,
)
from vector_trading.services.bots.store import (
    MAX_FILE_BYTES,
    MAX_FILES_BYTES,
    MAX_MEMORY_BYTES,
    MAX_MEMORY_FILE_BYTES,
    MAX_MEMORY_FILES,
    BotStore,
    read_origin,
)

MAX_SOUL_BYTES: Final = 16 * 1024
MAX_SKILL_BYTES: Final = 64 * 1024
MAX_SKILLS: Final = 50
MAX_SKILL_DESCRIPTION_LENGTH: Final = 300
MAX_MEMORY_APPEND_TEXT: Final = 2000
MAX_TEXT_READ_BYTES: Final = 1024 * 1024
MEMORY_INDEX: Final = MEMORY_INDEX_FILE

_MEMORY_NAME_RE: Final[re.Pattern[str]] = re.compile(r"\A[a-z0-9][a-z0-9._-]{0,63}\.md\Z", re.ASCII)


@dataclass(frozen=True)
class SkillInfo:
    """One skill directory as ``bots skills list`` reports it (Spec 31 section 2.7).

    ``valid`` is false when the ``SKILL.md`` does not parse or breaks the name and description
    rules; ``problem`` then says why and the renderer leaves the skill out.
    """

    name: str
    description: str = ""
    valid: bool = True
    problem: str | None = None
    bytes: int = 0
    sha256: str = ""
    updated_at: str = ""

    def as_item(self) -> dict[str, Any]:
        """Return the list item of ``vt.bots.skills.list.v1`` (Spec 31 section 7.3)."""
        return {
            "name": self.name,
            "description": self.description,
            "bytes": self.bytes,
            "sha256": self.sha256,
            "updated_at": self.updated_at,
            "valid": self.valid,
            "problem": self.problem,
            "source": "own",
            "path": f".agents/skills/{self.name}/SKILL.md",
        }


def _is_link_or_junction(path: Path) -> bool:
    if os.path.islink(path):
        return True
    isjunction = getattr(os.path, "isjunction", None)
    return bool(isjunction is not None and isjunction(path))


def _refuse_link(path: Path, label: str) -> None:
    if _is_link_or_junction(path):
        raise BotForbidden(f"symbolic link refused at {label}", reason="symlink")


def _skills_directory(root: Path, bot_id: str) -> Path:
    """``<bot>/.agents/skills``, after refusing a link at ``.agents`` or ``skills``."""
    current = _bot_directory(root, bot_id)
    for part in SKILLS_PARTS:
        current = current / part
        _refuse_link(current, f"{part}/ of bot '{bot_id}'")
    return current


def _make_directories(directory: Path) -> None:
    """Create ``directory`` and its missing parents with mode ``0700`` (Spec 31 section 2.1)."""
    missing: list[Path] = []
    current = directory
    while not current.exists():
        missing.append(current)
        parent = current.parent
        if parent == current:
            break
        current = parent
    for path in reversed(missing):
        path.mkdir(mode=0o700, exist_ok=True)
        if os.name == "posix":
            with contextlib.suppress(OSError):
                path.chmod(0o700)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _timestamp(moment: float) -> str:
    return datetime.fromtimestamp(moment, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _lstat(path: Path) -> os.stat_result | None:
    try:
        return os.lstat(path)
    except FileNotFoundError:
        return None


def _read_bytes(path: Path, limit: int | None = None) -> bytes:
    """Read a file without following a link; with ``limit``, at most that many bytes."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags)
    try:
        chunks: list[bytes] = []
        remaining = limit
        while remaining is None or remaining > 0:
            chunk = os.read(
                descriptor, 1024 * 1024 if remaining is None else min(remaining, 1024 * 1024)
            )
            if not chunk:
                break
            chunks.append(chunk)
            if remaining is not None:
                remaining -= len(chunk)
        return b"".join(chunks)
    finally:
        os.close(descriptor)


def _encode_text(text: str, label: str) -> bytes:
    try:
        return text.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise BotInvalid(f"{label} is not valid UTF-8 text", reason="content") from exc


def _decode_text(raw: bytes, label: str) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise BotInvalid(f"{label} is not valid UTF-8", reason="content") from exc


def _read_text_file(path: Path, label: str) -> tuple[bytes, str]:
    info = _lstat(path)
    if info is None:
        raise BotInvalid(f"{label} is missing", reason="missing")
    if not stat.S_ISREG(info.st_mode):
        raise BotInvalid(f"{label} is not a regular file", reason="file")
    raw = _read_bytes(path)
    return raw, _decode_text(raw, label)


def _current_sha256(path: Path) -> str:
    info = _lstat(path)
    if info is None or not stat.S_ISREG(info.st_mode):
        return ""
    return _sha256(_read_bytes(path))


def _check_if_match(path: Path, if_match: str | None, label: str) -> None:
    if if_match is None:
        return
    current = _current_sha256(path)
    if not current or current != if_match:
        raise BotConflict(f"{label} changed since it was read; read it again", current=current)


def _require_writable_regular(path: Path, label: str) -> os.stat_result | None:
    info = _lstat(path)
    if info is not None and not stat.S_ISREG(info.st_mode):
        raise BotInvalid(f"{label} is not a regular file", reason="file")
    return info


def _bot_directory(root: Path, bot_id: str) -> Path:
    directory = bot_dir(root, bot_id)
    load_bot(directory)
    _refuse_link(directory, f"bot directory of '{bot_id}'")
    return directory


def _memory_path(base: Path, name: str) -> Path:
    """The index is ``<bot>/MEMORY.md``; every other memory file is ``<bot>/memory/<name>``."""
    return base / MEMORY_INDEX if name == MEMORY_INDEX else base / "memory" / name


def _memory_entries(root: Path, bot_id: str) -> list[tuple[str, int, float]]:
    """``(name, size, mtime)`` of the index and the notes, the index first."""
    base = _bot_directory(root, bot_id)
    notes = base / "memory"
    _refuse_link(notes, f"memory/ of bot '{bot_id}'")
    entries: list[tuple[str, int, float]] = []
    info = _lstat(base / MEMORY_INDEX)
    if info is not None and stat.S_ISREG(info.st_mode):
        entries.append((MEMORY_INDEX, info.st_size, info.st_mtime))
    found: list[tuple[str, int, float]] = []
    try:
        with os.scandir(notes) as scan:
            for entry in scan:
                if _MEMORY_NAME_RE.match(entry.name) is None:
                    continue
                try:
                    details = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                if stat.S_ISREG(details.st_mode):
                    found.append((entry.name, details.st_size, details.st_mtime))
    except OSError:
        found = []
    found.sort(key=lambda item: item[0])
    return entries + found


def _files_directory(root: Path, bot_id: str, rel: str) -> Path:
    if rel == "":
        directory = _bot_directory(root, bot_id) / "files"
        _refuse_link(directory, f"files/ of bot '{bot_id}'")
        return directory
    target = confine(root, bot_id, Area.FILES, rel, for_write=False)
    info = _lstat(target)
    if info is None or not stat.S_ISDIR(info.st_mode):
        raise BotInvalid(f"path '{rel}' in bot '{bot_id}' is not a directory", reason="file")
    return target


def _files_total(base: Path) -> int:
    total = 0
    for current, _directories, names in os.walk(base, followlinks=False):
        for name in names:
            try:
                info = os.lstat(Path(current) / name)
            except OSError:
                continue
            if stat.S_ISREG(info.st_mode):
                total += info.st_size
    return total


def _count_skills(directory: Path) -> int:
    count = 0
    try:
        with os.scandir(directory) as scan:
            for entry in scan:
                if not entry.is_dir(follow_symlinks=False):
                    continue
                try:
                    info = os.lstat(Path(entry.path) / "SKILL.md")
                except OSError:
                    continue
                if stat.S_ISREG(info.st_mode):
                    count += 1
    except OSError:
        return 0
    return count


def _skill_problem(name: str, fields: dict[str, str]) -> str | None:
    if "name" not in fields:
        return "the front-matter has no 'name'"
    if fields["name"] != name:
        return (
            f"the front-matter name '{fields['name']}' does not match the skill directory '{name}'"
        )
    if "description" not in fields:
        return "the front-matter has no 'description'"
    description = fields["description"]
    if not 1 <= len(description) <= MAX_SKILL_DESCRIPTION_LENGTH:
        return (
            "the description must be 1 to "
            f"{MAX_SKILL_DESCRIPTION_LENGTH} characters, got {len(description)}"
        )
    if "\n" in description or "\r" in description:
        return "the description must be one line"
    return None


def _skill_info(root: Path, bot_id: str, name: str) -> SkillInfo | None:
    return _skill_info_at(confine(root, bot_id, Area.SKILLS, name, for_write=False), name)


def _skill_info_at(target: Path, name: str) -> SkillInfo | None:
    """Read and check the ``SKILL.md`` at ``target``; ``None`` when it is not a regular file."""
    info = _lstat(target)
    if info is None or not stat.S_ISREG(info.st_mode):
        return None
    raw = _read_bytes(target)
    digest = _sha256(raw)
    updated = _timestamp(info.st_mtime)
    if info.st_size > MAX_SKILL_BYTES:
        return SkillInfo(
            name=name,
            valid=False,
            problem=f"SKILL.md is larger than {MAX_SKILL_BYTES} bytes",
            bytes=info.st_size,
            sha256=digest,
            updated_at=updated,
        )
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return SkillInfo(
            name=name,
            valid=False,
            problem="SKILL.md is not valid UTF-8",
            bytes=info.st_size,
            sha256=digest,
            updated_at=updated,
        )
    try:
        fields = parse(text)
    except BotInvalid as exc:
        return SkillInfo(
            name=name,
            valid=False,
            problem=str(exc),
            bytes=info.st_size,
            sha256=digest,
            updated_at=updated,
        )
    problem = _skill_problem(name, fields)
    return SkillInfo(
        name=name,
        description=fields.get("description", ""),
        valid=problem is None,
        problem=problem,
        bytes=info.st_size,
        sha256=digest,
        updated_at=updated,
    )


def scan_skills(root: Path, bot_id: str) -> list[SkillInfo]:
    """Return every skill of one bot sorted by name, invalid ones included (Spec 31 section 2.7)."""
    skills = _skills_directory(root, bot_id)
    try:
        with os.scandir(skills) as scan:
            entries = list(scan)
    except OSError:
        return []
    infos: list[SkillInfo] = []
    for entry in entries:
        if entry.name.startswith(".") or SKILL_RE.match(entry.name) is None:
            continue
        if not entry.is_dir(follow_symlinks=False):
            continue
        info = _skill_info(root, bot_id, entry.name)
        if info is not None:
            infos.append(info)
    infos.sort(key=lambda info: info.name)
    return infos


def scan_shared_skills(root: Path) -> list[SkillInfo]:
    """Return every shared skill sorted by name, invalid ones included (Spec 39 section 7).

    A link or junction at ``.shared`` or ``skills`` refuses the scan with :class:`BotForbidden`.
    A skill folder that is a link, or whose ``SKILL.md`` is a link or has more than one hard link,
    is listed as invalid with the reason.
    """
    directory = shared_skills_dir(root)
    for path in (directory.parent, directory):
        _refuse_link(path, f"{path.name}/ of the shared skills")
    try:
        with os.scandir(directory) as scan:
            entries = list(scan)
    except OSError:
        return []
    infos: list[SkillInfo] = []
    for entry in entries:
        if entry.name.startswith(".") or SKILL_RE.match(entry.name) is None:
            continue
        if _is_link_or_junction(Path(entry.path)):
            infos.append(SkillInfo(name=entry.name, valid=False, problem="symbolic link refused"))
            continue
        if not entry.is_dir(follow_symlinks=False):
            continue
        try:
            info = _skill_info_at(confine_shared(root, entry.name, for_write=False), entry.name)
        except BotForbidden as exc:
            info = SkillInfo(name=entry.name, valid=False, problem=str(exc))
        if info is not None:
            infos.append(info)
    infos.sort(key=lambda info: info.name)
    return infos


def shared_skill_copies(root: Path) -> list[BuiltinSkill]:
    """The valid shared skills as the copies :func:`builtin.sync` writes into ``.vt/skills``."""
    copies: list[BuiltinSkill] = []
    for info in scan_shared_skills(root):
        if not info.valid:
            continue
        target = confine_shared(root, info.name, for_write=False)
        try:
            text = _read_bytes(target).decode("utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        copies.append(
            BuiltinSkill(name=info.name, description=info.description, text=text, source="shared")
        )
    return copies


def _role_builtins(root: Path, bot_id: str) -> list[BuiltinSkill]:
    """The built-in skills of the bot's current role (Spec 32 section 6.4)."""
    info = role_of(root, bot_id)
    return builtins_for(info.role, bot_id, info.department if info.role == "head" else None)


def _copy_item(skill: BuiltinSkill, replaceable: frozenset[str]) -> dict[str, Any]:
    """The item of a skill the platform copies into ``.vt/skills``: a built-in or a shared one."""
    raw = skill.text.encode("utf-8")
    builtin = skill.source == "builtin"
    return {
        "name": skill.name,
        "description": skill.description,
        "bytes": len(raw),
        "sha256": _sha256(raw),
        "updated_at": None,
        "valid": True,
        "problem": None,
        "builtin": builtin,
        "replaces_builtin": False if builtin or skill.name not in replaceable else skill.name,
        "source": skill.source,
        "path": f".vt/skills/{skill.name}/SKILL.md",
    }


def _effective_copies(root: Path, bot_id: str) -> list[BuiltinSkill]:
    """The built-ins of the role and the shared skills that no own skill of the bot hides."""
    try:
        shared = shared_skill_copies(root)
    except BotForbidden:
        shared = []
    return effective_skills(root, bot_id, [*_role_builtins(root, bot_id), *shared])


def read_agents_file(root: Path, bot_id: str) -> str | None:
    """Return the whole ``AGENTS.md`` text of one bot, or ``None`` when the file is missing."""
    target = confine(root, bot_id, Area.AGENT, "", for_write=False)
    label = f"AGENTS.md of bot '{bot_id}'"
    if _lstat(target) is None:
        return None
    _raw, text = _read_text_file(target, label)
    if "\x00" in text:
        raise BotInvalid(f"{label} contains a NUL byte", reason="content")
    return text


def read_agent_text(root: Path, bot_id: str) -> str:
    """Return the user part of the ``AGENTS.md`` of one bot (Spec 39 section 2)."""
    text = read_agents_file(root, bot_id)
    if text is None:
        raise BotInvalid(f"AGENTS.md of bot '{bot_id}' is missing", reason="missing")
    return split_agents(text)[0]


def read_soul_text(root: Path, bot_id: str) -> str:
    """Return ``SOUL.md`` of one bot as text, cut after ``MAX_SOUL_BYTES`` plus a few bytes.

    A missing file is the empty text; bytes that are not UTF-8 are replaced.
    """
    target = confine(root, bot_id, Area.SOUL, "", for_write=False)
    info = _lstat(target)
    if info is None:
        return ""
    if not stat.S_ISREG(info.st_mode):
        raise BotInvalid(f"SOUL.md of bot '{bot_id}' is not a regular file", reason="file")
    return _read_bytes(target, MAX_SOUL_BYTES + 4).decode("utf-8", errors="replace")


def read_memory_text(
    root: Path, bot_id: str, file: str = MEMORY_INDEX, *, missing_ok: bool = False
) -> str:
    """Return one memory file of a bot (Spec 31 section 2.8); ``missing_ok`` gives ``""``."""
    target = confine(root, bot_id, Area.MEMORY, file, for_write=False)
    if missing_ok and _lstat(target) is None:
        return ""
    _raw, text = _read_text_file(target, f"memory/{file} of bot '{bot_id}'")
    return text


class BotContent:
    """The content operations of ``vth bots`` (Spec 31 sections 2.5 to 2.9 and 7.3)."""

    def __init__(self, store: BotStore) -> None:
        self._store = store
        self.root = store.root

    def _now_ts(self) -> str:
        return self._store._now_ts()

    def _audit(self, command: str, bot_id: str) -> None:
        self._store.audit.write(
            kind="mutation",
            actor=self._store.actor,
            origin=self._store.origin,
            command=command,
            target=bot_id,
            ok=True,
            code=None,
            exit=None,
            duration_ms=0,
        )

    def _agents_state(self, bot_id: str, target: Path) -> tuple[str, str | None]:
        """The user part and the tail of ``AGENTS.md``; ``("", None)`` when it is missing."""
        label = f"AGENTS.md of bot '{bot_id}'"
        if _lstat(target) is None:
            return "", None
        _raw, text = _read_text_file(target, label)
        if "\x00" in text:
            raise BotInvalid(f"{label} contains a NUL byte", reason="content")
        return split_agents(text)

    @staticmethod
    def _user_part_bytes(bot_id: str, text: str) -> bytes:
        """Check a user part: UTF-8, no NUL, no tail marker line, at most 64 KiB."""
        label = f"the user part of AGENTS.md of bot '{bot_id}'"
        raw = _encode_text(text, label)
        if "\x00" in text:
            raise BotInvalid(f"{label} contains a NUL byte", reason="content")
        if split_agents(text)[1] is not None:
            raise BotInvalid(
                f"{label} may not contain the line {TAIL_MARKER!r}; it starts the generated tail",
                reason="marker",
            )
        if len(raw) > MAX_AGENT_BYTES:
            raise BotInvalid(
                f"{label} is limited to {MAX_AGENT_BYTES} bytes",
                reason="size",
                limit="agent_bytes",
            )
        return raw

    def _write_user_part(self, target: Path, user: bytes, tail: str | None) -> bytes:
        """Write the user part and keep the tail; return the user part as stored."""
        text = user.decode("utf-8")
        if tail is None:
            atomic_write(target, user)
            return user
        data = compose_agents(text, tail)
        atomic_write(target, data.encode("utf-8"))
        return split_agents(data)[0].encode("utf-8")

    def agent_show(self, bot_id: str) -> dict[str, Any]:
        """Return ``vt.bots.agent.show.v1`` data: the user part of ``AGENTS.md``."""
        target = confine(self.root, bot_id, Area.AGENT, "", for_write=False)
        label = f"AGENTS.md of bot '{bot_id}'"
        info = _lstat(target)
        if info is None:
            raise BotInvalid(f"{label} is missing", reason="missing")
        user, _tail = self._agents_state(bot_id, target)
        raw = user.encode("utf-8")
        return {
            "bot_id": bot_id,
            "file": AGENTS_FILE,
            "text": user,
            "bytes": len(raw),
            "sha256": _sha256(raw),
            "updated_at": _timestamp(info.st_mtime),
        }

    def agent_set(self, bot_id: str, text: str, *, if_match: str | None = None) -> dict[str, Any]:
        """Write the user part of ``AGENTS.md`` from standard input; the tail is kept.

        ``--if-match`` compares the digest of the user part, the one ``agent show`` returns.
        """
        label = f"AGENTS.md of bot '{bot_id}'"
        raw = self._user_part_bytes(bot_id, text)
        with bots_lock(self.root):
            target = confine(self.root, bot_id, Area.AGENT, "", for_write=True)
            _require_writable_regular(target, label)
            current, tail = self._agents_state(bot_id, target)
            if if_match is not None:
                digest = _sha256(current.encode("utf-8")) if _lstat(target) is not None else ""
                if not digest or digest != if_match:
                    raise BotConflict(
                        f"{label} changed since it was read; read it again", current=digest
                    )
            stored = self._write_user_part(target, raw, tail)
        self._audit("bots agent set", bot_id)
        return {
            "bot_id": bot_id,
            "file": AGENTS_FILE,
            "bytes": len(stored),
            "sha256": _sha256(stored),
            "updated_at": self._now_ts(),
        }

    def agent_reset(self, bot_id: str) -> dict[str, Any]:
        """Write the default user part of the bot kind (Spec 31 sections 3.1 and 3.2)."""
        bot = self._store.get(bot_id)
        if bot.kind == "father":
            text = CHIEF_AGENT_MD
        else:
            text = BOT_AGENT_MD.format(
                name=bot.name,
                description=bot.description or DEFAULT_DESCRIPTION,
            )
        raw = text.encode("utf-8")
        with bots_lock(self.root):
            target = confine(self.root, bot_id, Area.AGENT, "", for_write=True)
            _require_writable_regular(target, f"AGENTS.md of bot '{bot_id}'")
            _current, tail = self._agents_state(bot_id, target)
            stored = self._write_user_part(target, raw, tail)
        self._audit("bots agent reset", bot_id)
        return {
            "bot_id": bot_id,
            "file": AGENTS_FILE,
            "bytes": len(stored),
            "sha256": _sha256(stored),
            "updated_at": self._now_ts(),
        }

    # -- SOUL.md and the profile (Spec 39 section 5) ----------------------------------------

    @staticmethod
    def _default_soul(bot: Bot) -> bytes:
        return (CHIEF_SOUL_MD if bot.kind == "father" else DEFAULT_SOUL_MD).encode("utf-8")

    @staticmethod
    def _default_agents(bot: Bot) -> bytes:
        if bot.kind == "father":
            return CHIEF_AGENT_MD.encode("utf-8")
        text = BOT_AGENT_MD.format(
            name=bot.name, description=bot.description or DEFAULT_DESCRIPTION
        )
        return text.encode("utf-8")

    @staticmethod
    def _file_entry(raw: bytes | None, default: bytes) -> dict[str, Any]:
        """``{text, bytes, sha256, default}`` of one profile file; a missing file is empty."""
        data = b"" if raw is None else raw
        return {
            "text": data.decode("utf-8", errors="replace"),
            "bytes": len(data),
            "sha256": _sha256(data),
            "default": raw is not None and data == default,
        }

    @staticmethod
    def _read_profile_file(target: Path, label: str) -> bytes | None:
        """The bytes of a profile file, or ``None`` when it is missing; no link is followed."""
        info = _lstat(target)
        if info is None:
            return None
        if not stat.S_ISREG(info.st_mode):
            raise BotInvalid(f"{label} is not a regular file", reason="file")
        if info.st_size > MAX_TEXT_READ_BYTES:
            raise BotInvalid(f"{label} is larger than {MAX_TEXT_READ_BYTES} bytes", reason="size")
        return _read_bytes(target)

    def _soul_data(self, bot: Bot, raw: bytes | None) -> dict[str, Any]:
        return {
            "bot": bot.id,
            "file": SOUL_FILE,
            **self._file_entry(raw, self._default_soul(bot)),
        }

    @staticmethod
    def _soul_bytes(bot_id: str, text: str) -> bytes:
        """Check a new ``SOUL.md``: UTF-8, no NUL byte, at most ``MAX_SOUL_BYTES``."""
        label = f"SOUL.md of bot '{bot_id}'"
        raw = _encode_text(text, label)
        if "\x00" in text:
            raise BotInvalid(f"{label} contains a NUL byte", reason="content")
        if len(raw) > MAX_SOUL_BYTES:
            raise BotInvalid(
                f"{label} is limited to {MAX_SOUL_BYTES} bytes",
                reason="size",
                limit="soul_bytes",
            )
        return raw

    def soul_show(self, bot_id: str) -> dict[str, Any]:
        """Return ``vt.bots.soul.v1`` data for ``SOUL.md``; a missing file is the empty text."""
        bot = self._store.get(bot_id)
        target = confine(self.root, bot_id, Area.SOUL, "", for_write=False)
        raw = self._read_profile_file(target, f"SOUL.md of bot '{bot_id}'")
        return self._soul_data(bot, raw)

    def _write_soul(
        self, bot_id: str, raw: bytes, if_match: str | None, command: str
    ) -> dict[str, Any]:
        label = f"SOUL.md of bot '{bot_id}'"
        with bots_lock(self.root):
            bot = self._store.get(bot_id)
            target = confine(self.root, bot_id, Area.SOUL, "", for_write=True)
            current = self._read_profile_file(target, label)
            if if_match is not None:
                digest = _sha256(b"" if current is None else current)
                if digest != if_match:
                    raise BotConflict(
                        f"{label} changed since it was read; read it again", current=digest
                    )
            atomic_write(target, raw)
        self._audit(command, bot_id)
        return self._soul_data(bot, raw)

    def soul_set(self, bot_id: str, text: str, *, if_match: str | None = None) -> dict[str, Any]:
        """Write ``SOUL.md`` from standard input; ``--if-match`` compares the digest of the file.

        A file that is missing has the digest of the empty text, so the first write can be
        guarded too.
        """
        return self._write_soul(bot_id, self._soul_bytes(bot_id, text), if_match, "soul.set")

    def soul_reset(self, bot_id: str) -> dict[str, Any]:
        """Write the default ``SOUL.md`` of the bot kind (the chief's for the chief of staff)."""
        bot = self._store.get(bot_id)
        return self._write_soul(bot_id, self._default_soul(bot), None, "soul.reset")

    def profile_show(self, bot_id: str) -> dict[str, Any]:
        """Return ``vt.bots.profile.v1`` data: the three profile files, the skills, the template."""
        bot = self._store.get(bot_id)
        base = _bot_directory(self.root, bot_id)
        agents = confine(self.root, bot_id, Area.AGENT, "", for_write=False)
        soul = confine(self.root, bot_id, Area.SOUL, "", for_write=False)
        memory = confine(self.root, bot_id, Area.MEMORY, MEMORY_INDEX, for_write=False)
        raw_agents = self._read_profile_file(agents, f"AGENTS.md of bot '{bot_id}'")
        user = (
            None
            if raw_agents is None
            else split_agents(raw_agents.decode("utf-8", errors="replace"))[0].encode("utf-8")
        )
        files = {
            AGENTS_FILE: self._file_entry(user, self._default_agents(bot)),
            SOUL_FILE: self._file_entry(
                self._read_profile_file(soul, f"SOUL.md of bot '{bot_id}'"),
                self._default_soul(bot),
            ),
            MEMORY_INDEX: self._file_entry(
                self._read_profile_file(memory, f"MEMORY.md of bot '{bot_id}'"),
                DEFAULT_MEMORY_INDEX.encode("utf-8"),
            ),
        }
        skills: list[dict[str, Any]] = [
            {
                "name": info.name,
                "description": info.description,
                "source": "own",
                "path": f".agents/skills/{info.name}/SKILL.md",
            }
            for info in scan_skills(self.root, bot_id)
            if info.valid
        ]
        skills.extend(
            {
                "name": skill.name,
                "description": skill.description,
                "source": skill.source,
                "path": f".vt/skills/{skill.name}/SKILL.md",
            }
            for skill in _effective_copies(self.root, bot_id)
        )
        skills.sort(key=lambda item: item["name"])
        return {
            "bot": bot_id,
            "template": read_origin(base),
            "files": files,
            "skills": skills,
        }

    def skills_list(self, bot_id: str) -> dict[str, Any]:
        """Return ``vt.bots.skills.list.v1`` data, invalid skills and built-ins included."""
        user_skills = scan_skills(self.root, bot_id)
        replaceable = frozenset(skill.name for skill in _role_builtins(self.root, bot_id))
        items: list[dict[str, Any]] = []
        for info in user_skills:
            item = info.as_item()
            item["builtin"] = False
            item["replaces_builtin"] = info.name if info.name in replaceable else False
            items.append(item)
        items.extend(
            _copy_item(skill, replaceable) for skill in _effective_copies(self.root, bot_id)
        )
        items.sort(key=lambda item: item["name"])
        for item in items:
            item["overridden"] = None
        return {"bot_id": bot_id, "items": items, "hidden": self._hidden(bot_id, user_skills)}

    def _hidden(self, bot_id: str, user_skills: list[Any]) -> list[dict[str, Any]]:
        """The rows of ``skill_overrides.hidden``: a skill another source wins over."""
        from vector_trading.services.bots import skill_overrides

        try:
            shared = shared_skill_copies(self.root)
        except BotForbidden:
            shared = []
        builtins = _role_builtins(self.root, bot_id)
        replaceable = frozenset(skill.name for skill in builtins)
        found = skill_overrides.hidden([s.name for s in user_skills], shared, builtins)
        return [{**_copy_item(skill, replaceable), "overridden": by} for skill, by in found]

    def skills_show(self, bot_id: str, skill: str) -> dict[str, Any]:
        """Return ``vt.bots.skills.show.v1`` data for one own, shared or built-in skill."""
        target = confine(self.root, bot_id, Area.SKILLS, skill, for_write=False)
        info = next(
            (item for item in scan_skills(self.root, bot_id) if item.name == skill),
            None,
        )
        if info is None:
            copy = next(
                (item for item in _effective_copies(self.root, bot_id) if item.name == skill),
                None,
            )
            if copy is None:
                raise BotInvalid(f"skill '{skill}' of bot '{bot_id}' not found", reason="missing")
            raw = copy.text.encode("utf-8")
            return {
                "bot_id": bot_id,
                "name": skill,
                "description": copy.description,
                "text": copy.text,
                "bytes": len(raw),
                "sha256": _sha256(raw),
                "updated_at": None,
                "builtin": copy.source == "builtin",
            }
        if not info.valid:
            raise BotInvalid(
                info.problem or f"skill '{skill}' of bot '{bot_id}' is invalid",
                reason="frontmatter",
            )
        raw, text = _read_text_file(target, f"skill '{skill}' of bot '{bot_id}'")
        fields = parse(text)
        return {
            "bot_id": bot_id,
            "name": skill,
            "description": fields.get("description", ""),
            "text": text,
            "bytes": len(raw),
            "sha256": _sha256(raw),
            "updated_at": info.updated_at,
            "builtin": False,
        }

    def skills_set(
        self, bot_id: str, skill: str, text: str, *, if_match: str | None = None
    ) -> dict[str, Any]:
        """Write ``.agents/skills/<skill>/SKILL.md`` (Spec 31 sections 2.7 and 7.2)."""
        label = f"skill '{skill}' of bot '{bot_id}'"
        raw = _encode_text(text, label)
        if len(raw) > MAX_SKILL_BYTES:
            raise BotInvalid(
                f"{label} is limited to {MAX_SKILL_BYTES} bytes",
                reason="size",
                limit="skill_bytes",
            )
        fields = parse(text)
        problem = _skill_problem(skill, fields)
        if problem is not None:
            raise BotInvalid(f"{label}: {problem}", reason="frontmatter")
        with bots_lock(self.root):
            target = confine(self.root, bot_id, Area.SKILLS, skill, for_write=True)
            _check_if_match(target, if_match, label)
            created = _require_writable_regular(target, label) is None
            if created and _count_skills(_skills_directory(self.root, bot_id)) >= MAX_SKILLS:
                raise BotLimit(
                    f"bot '{bot_id}' is limited to {MAX_SKILLS} skills",
                    reason="limit",
                    limit="skills",
                )
            _make_directories(target.parent)
            atomic_write(target, raw)
        self._audit("bots skills set", bot_id)
        return {
            "bot_id": bot_id,
            "name": skill,
            "description": fields["description"],
            "bytes": len(raw),
            "sha256": _sha256(raw),
            "updated_at": self._now_ts(),
            "created": created,
        }

    def skills_delete(self, bot_id: str, skill: str) -> dict[str, Any]:
        """Remove a skill directory and everything inside it (Spec 31 section 7.3)."""
        with bots_lock(self.root):
            target = confine(self.root, bot_id, Area.SKILLS, skill, for_write=True)
            info = _lstat(target.parent)
            if info is None or not stat.S_ISDIR(info.st_mode):
                if any(
                    item.name == skill and item.source == "shared"
                    for item in _effective_copies(self.root, bot_id)
                ):
                    raise BotInvalid(
                        f"skill '{skill}' is shared; write a skill with the same name to hide it"
                        " or delete it with bots shared-skills delete",
                        reason="shared",
                    )
                if any(item.name == skill for item in _role_builtins(self.root, bot_id)):
                    raise BotInvalid(
                        f"skill '{skill}' is built in; "
                        "write a skill with the same name to replace it",
                        reason="builtin",
                    )
                raise BotInvalid(f"skill '{skill}' of bot '{bot_id}' not found", reason="missing")
            shutil.rmtree(target.parent)
        self._audit("bots skills delete", bot_id)
        return {"bot_id": bot_id, "name": skill, "deleted": True}

    def memory_list(self, bot_id: str) -> dict[str, Any]:
        """Return ``vt.bots.memory.list.v1`` data (Spec 31 section 2.8)."""
        base = _bot_directory(self.root, bot_id)
        entries = _memory_entries(self.root, bot_id)
        total = sum(size for _name, size, _mtime in entries)
        over_limit = (
            total > MAX_MEMORY_BYTES
            or len(entries) > MAX_MEMORY_FILES
            or any(size > MAX_MEMORY_FILE_BYTES for _name, size, _mtime in entries)
        )
        items: list[dict[str, Any]] = []
        for name, _size, mtime in entries:
            raw = _read_bytes(_memory_path(base, name))
            items.append(
                {
                    "file": name,
                    "bytes": len(raw),
                    "sha256": _sha256(raw),
                    "updated_at": _timestamp(mtime),
                }
            )
        return {
            "bot_id": bot_id,
            "items": items,
            "total_bytes": total,
            "limit_bytes": MAX_MEMORY_BYTES,
            "over_limit": over_limit,
        }

    def memory_show(self, bot_id: str, file: str = MEMORY_INDEX) -> dict[str, Any]:
        """Return ``vt.bots.memory.show.v1`` data for one memory file."""
        target = confine(self.root, bot_id, Area.MEMORY, file, for_write=False)
        label = f"memory/{file} of bot '{bot_id}'"
        info = _lstat(target)
        raw, text = _read_text_file(target, label)
        updated = "" if info is None else _timestamp(info.st_mtime)
        return {
            "bot_id": bot_id,
            "file": file,
            "text": text,
            "bytes": len(raw),
            "sha256": _sha256(raw),
            "updated_at": updated,
        }

    def _check_memory_limits(
        self,
        bot_id: str,
        file: str,
        current_size: int,
        new_size: int,
        *,
        created: bool,
    ) -> None:
        if new_size > MAX_MEMORY_FILE_BYTES:
            raise BotLimit(
                f"memory/{file} of bot '{bot_id}' is limited to {MAX_MEMORY_FILE_BYTES} bytes",
                reason="limit",
                limit="memory_file_bytes",
            )
        entries = _memory_entries(self.root, bot_id)
        if len(entries) > MAX_MEMORY_FILES:
            raise BotLimit(
                f"bot '{bot_id}' has more than {MAX_MEMORY_FILES} memory files; delete one",
                reason="limit",
                limit="memory_files",
            )
        if created and len(entries) >= MAX_MEMORY_FILES:
            raise BotLimit(
                f"bot '{bot_id}' is limited to {MAX_MEMORY_FILES} memory files",
                reason="limit",
                limit="memory_files",
            )
        if any(size > MAX_MEMORY_FILE_BYTES and name != file for name, size, _mtime in entries):
            raise BotLimit(
                f"memory/ of bot '{bot_id}' has a file over {MAX_MEMORY_FILE_BYTES} bytes; "
                "delete it before writing",
                reason="limit",
                limit="memory_file_bytes",
            )
        total = sum(size for _name, size, _mtime in entries)
        if total - current_size + new_size > MAX_MEMORY_BYTES:
            raise BotLimit(
                f"memory/ of bot '{bot_id}' is limited to {MAX_MEMORY_BYTES} bytes",
                reason="limit",
                limit="memory_bytes",
            )

    def memory_set(
        self, bot_id: str, file: str, text: str, *, if_match: str | None = None
    ) -> dict[str, Any]:
        """Write one memory file (Spec 31 sections 2.8 and 7.2)."""
        label = f"memory/{file} of bot '{bot_id}'"
        raw = _encode_text(text, label)
        if len(raw) > MAX_MEMORY_FILE_BYTES:
            raise BotLimit(
                f"{label} is limited to {MAX_MEMORY_FILE_BYTES} bytes",
                reason="limit",
                limit="memory_file_bytes",
            )
        with bots_lock(self.root):
            target = confine(self.root, bot_id, Area.MEMORY, file, for_write=True)
            _check_if_match(target, if_match, label)
            info = _require_writable_regular(target, label)
            created = info is None
            current_size = 0 if info is None else info.st_size
            self._check_memory_limits(bot_id, file, current_size, len(raw), created=created)
            _make_directories(target.parent)
            atomic_write(target, raw)
        self._audit("bots memory set", bot_id)
        return {
            "bot_id": bot_id,
            "file": file,
            "bytes": len(raw),
            "sha256": _sha256(raw),
            "updated_at": self._now_ts(),
            "created": created,
        }

    def memory_append(self, bot_id: str, text: str, *, file: str = MEMORY_INDEX) -> dict[str, Any]:
        """Append the dated line of Spec 31 section 2.8 and return its text."""
        if not isinstance(text, str) or not 1 <= len(text) <= MAX_MEMORY_APPEND_TEXT:
            raise BotInvalid(
                f"a memory note must be 1 to {MAX_MEMORY_APPEND_TEXT} characters",
                reason="text",
            )
        if "\n" in text or "\r" in text:
            raise BotInvalid("a memory note must be one line", reason="text")
        line = f"- {self._now_ts()[:10]}: {text}"
        label = f"memory/{file} of bot '{bot_id}'"
        with bots_lock(self.root):
            target = confine(self.root, bot_id, Area.MEMORY, file, for_write=True)
            info = _require_writable_regular(target, label)
            created = info is None
            current = b"" if info is None else _read_bytes(target)
            separator = b"" if not current or current.endswith(b"\n") else b"\n"
            updated = current + separator + line.encode("utf-8") + b"\n"
            self._check_memory_limits(bot_id, file, len(current), len(updated), created=created)
            _make_directories(target.parent)
            atomic_write(target, updated)
        self._audit("bots memory append", bot_id)
        return {
            "bot_id": bot_id,
            "file": file,
            "line": line,
            "bytes": len(updated),
            "sha256": _sha256(updated),
            "updated_at": self._now_ts(),
        }

    def memory_delete(self, bot_id: str, file: str) -> dict[str, Any]:
        """Delete one memory file; ``MEMORY.md`` is refused (Spec 31 section 7.3)."""
        if file == MEMORY_INDEX:
            raise BotInvalid(
                "MEMORY.md is the memory index and cannot be deleted", reason="memory-index"
            )
        with bots_lock(self.root):
            target = confine(self.root, bot_id, Area.MEMORY, file, for_write=True)
            info = _lstat(target)
            if info is None or not stat.S_ISREG(info.st_mode):
                raise BotInvalid(f"memory/{file} of bot '{bot_id}' not found", reason="missing")
            target.unlink()
        self._audit("bots memory delete", bot_id)
        return {"bot_id": bot_id, "file": file, "deleted": True}

    def files_list(self, bot_id: str, path: str = "") -> dict[str, Any]:
        """List one level below ``files/`` (Spec 31 section 2.9)."""
        directory = _files_directory(self.root, bot_id, path)
        items: list[dict[str, Any]] = []
        try:
            with os.scandir(directory) as scan:
                entries = list(scan)
        except OSError:
            entries = []
        for entry in entries:
            if entry.name.startswith("."):
                continue
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            if entry.is_symlink():
                kind = "symlink"
            elif entry.is_dir(follow_symlinks=False):
                kind = "dir"
            elif entry.is_file(follow_symlinks=False):
                kind = "file"
            else:
                kind = "other"
            items.append(
                {
                    "name": entry.name,
                    "path": f"{path}/{entry.name}" if path else entry.name,
                    "type": kind,
                    "bytes": info.st_size if kind == "file" else None,
                    "updated_at": _timestamp(info.st_mtime),
                }
            )
        items.sort(key=lambda item: (0 if item["type"] == "dir" else 1, item["name"]))
        base = _files_directory(self.root, bot_id, "")
        return {
            "bot_id": bot_id,
            "path": path,
            "items": items,
            "total_bytes": _files_total(base),
            "limit_bytes": MAX_FILES_BYTES,
        }

    def files_read(self, bot_id: str, path: str, *, base64: bool = False) -> dict[str, Any]:
        """Read one file below ``files/`` as UTF-8 or base64 (Spec 31 section 2.9)."""
        target = confine(self.root, bot_id, Area.FILES, path, for_write=False)
        label = f"files/{path} of bot '{bot_id}'"
        info = _lstat(target)
        if info is None:
            raise BotInvalid(f"{label} is missing", reason="missing")
        if not stat.S_ISREG(info.st_mode):
            raise BotInvalid(f"{label} is not a regular file", reason="file")
        if info.st_size > MAX_FILE_BYTES:
            raise BotInvalid(
                f"{label} is limited to {MAX_FILE_BYTES} bytes",
                reason="size",
                limit="file_bytes",
            )
        if not base64 and info.st_size > MAX_TEXT_READ_BYTES:
            raise BotInvalid(f"{label} is binary; use --base64", reason="binary")
        raw = _read_bytes(target)
        if base64:
            content = b64encode(raw).decode("ascii")
            encoding = "base64"
        else:
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise BotInvalid(f"{label} is binary; use --base64", reason="binary") from exc
            if "\x00" in text:
                raise BotInvalid(f"{label} is binary; use --base64", reason="binary")
            content = text
            encoding = "utf-8"
        return {
            "bot_id": bot_id,
            "path": path,
            "encoding": encoding,
            "content": content,
            "bytes": len(raw),
            "sha256": _sha256(raw),
            "updated_at": _timestamp(info.st_mtime),
        }

    def files_write(
        self,
        bot_id: str,
        path: str,
        content: str,
        *,
        base64: bool = False,
        if_match: str | None = None,
    ) -> dict[str, Any]:
        """Write one file below ``files/`` from text or base64 (Spec 31 sections 2.9 and 7.2)."""
        label = f"files/{path} of bot '{bot_id}'"
        raw = self._decode_base64(content, label) if base64 else _encode_text(content, label)
        if len(raw) > MAX_FILE_BYTES:
            raise BotInvalid(
                f"{label} is limited to {MAX_FILE_BYTES} bytes",
                reason="size",
                limit="file_bytes",
            )
        with bots_lock(self.root):
            target = confine(self.root, bot_id, Area.FILES, path, for_write=True)
            _check_if_match(target, if_match, label)
            info = _require_writable_regular(target, label)
            created = info is None
            current_size = 0 if info is None else info.st_size
            base = _files_directory(self.root, bot_id, "")
            if _files_total(base) - current_size + len(raw) > MAX_FILES_BYTES:
                raise BotLimit(
                    f"files/ of bot '{bot_id}' is limited to {MAX_FILES_BYTES} bytes",
                    reason="limit",
                    limit="files_bytes",
                )
            _make_directories(target.parent)
            atomic_write(target, raw)
        self._audit("bots files write", bot_id)
        return {
            "bot_id": bot_id,
            "path": path,
            "bytes": len(raw),
            "sha256": _sha256(raw),
            "updated_at": self._now_ts(),
            "created": created,
        }

    @staticmethod
    def _decode_base64(content: str, label: str) -> bytes:
        compact = "".join(content.split())
        try:
            return b64decode(compact.encode("ascii"), validate=True)
        except (UnicodeEncodeError, binascii.Error) as exc:
            raise BotInvalid(f"{label} is not valid base64", reason="base64") from exc

    def _delete_target(self, bot_id: str, path: str) -> Path:
        try:
            return confine(self.root, bot_id, Area.FILES, path, for_write=True)
        except BotForbidden as exc:
            if exc.reason != "symlink":
                raise
            parent_rel, _separator, name = path.rpartition("/")
            parent = _files_directory(self.root, bot_id, parent_rel)
            target = parent / name
            if not os.path.islink(target):
                raise
            return target

    def files_delete(self, bot_id: str, path: str, *, recursive: bool = False) -> dict[str, Any]:
        """Delete a file, a link (never its target) or a directory below ``files/``."""
        with bots_lock(self.root):
            target = self._delete_target(bot_id, path)
            info = _lstat(target)
            if info is None:
                raise BotInvalid(f"files/{path} of bot '{bot_id}' not found", reason="missing")
            if stat.S_ISLNK(info.st_mode):
                target.unlink()
            elif stat.S_ISDIR(info.st_mode):
                with os.scandir(target) as scan:
                    non_empty = any(True for _entry in scan)
                if recursive:
                    shutil.rmtree(target)
                elif non_empty:
                    raise BotInvalid(
                        f"files/{path} of bot '{bot_id}' is not empty; use --recursive",
                        reason="not-empty",
                    )
                else:
                    target.rmdir()
            else:
                target.unlink()
        self._audit("bots files delete", bot_id)
        return {"bot_id": bot_id, "path": path, "deleted": True}


__all__ = [
    "MAX_AGENT_BYTES",
    "MAX_FILES_BYTES",
    "MAX_FILE_BYTES",
    "MAX_MEMORY_APPEND_TEXT",
    "MAX_MEMORY_BYTES",
    "MAX_MEMORY_FILES",
    "MAX_MEMORY_FILE_BYTES",
    "MAX_SKILLS",
    "MAX_SKILL_BYTES",
    "MAX_SKILL_DESCRIPTION_LENGTH",
    "MAX_SOUL_BYTES",
    "MAX_TEXT_READ_BYTES",
    "MEMORY_INDEX",
    "BotContent",
    "SkillInfo",
    "read_agent_text",
    "read_memory_text",
    "scan_shared_skills",
    "scan_skills",
    "shared_skill_copies",
]
