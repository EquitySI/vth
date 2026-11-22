"""Departments: the org chart of bots (Spec 31 sections 2.4 and 8).

The file ``<home>/bots/departments.json`` is the one source of the bot-to-department mapping;
a bot is in at most one department. This module never imports ``store.py``: the bot
directories are read through ``paths.list_bot_ids`` only.
"""

from __future__ import annotations

import builtins
import json
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from vector_trading.services.bots._lock import bots_lock
from vector_trading.services.bots.atomic import atomic_write
from vector_trading.services.bots.errors import (
    BotInvalid,
    BotLimit,
    DepartmentExists,
    DepartmentNotEmpty,
    DepartmentNotFound,
)
from vector_trading.services.bots.ids import check_department_id, default_name
from vector_trading.services.bots.paths import list_bot_ids

#: The schema of ``departments.json``.
SCHEMA = "vt.departments.v1"

#: At most this many departments exist (Spec 31 section 2.4).
MAX_DEPARTMENTS = 50

#: The name of the file under the bots root.
FILE_NAME = "departments.json"


class DepartmentsPort(Protocol):
    """What the bot store needs from the departments (Spec 31 section 8)."""

    def exists(self, department_id: str) -> bool: ...

    def department_of(self, bot_id: str) -> tuple[str | None, bool]: ...

    def add_member(self, department_id: str, bot_id: str) -> None: ...

    def remove_bot(self, bot_id: str) -> None: ...


@dataclass
class Department:
    """One department: its id, its name, its members and their order."""

    id: str
    name: str
    description: str
    head: str | None
    members: list[str] = field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""
    position: int = 0

    def to_dict(self) -> dict[str, Any]:
        """The JSON object of the department (Spec 31 section 7.1)."""
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "head": self.head,
            "members": list(self.members),
            "position": self.position,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass(frozen=True)
class DepartmentFile:
    """The content of the departments file as it is read."""

    departments: list[Department]
    unassigned: list[str]
    warnings: list[str]


@dataclass(frozen=True)
class MoveOutcome:
    """Where a bot came from and where it is now."""

    from_department: str | None
    to_department: str | None
    position: int | None


@dataclass(frozen=True)
class DeleteOutcome:
    """The result of deleting a department."""

    id: str
    moved_to: str | None
    unassigned: list[str]


def check_name(value: str) -> str:
    """Validate a display name (Spec 31 section 2.2) and return it trimmed."""
    text = value.strip()
    if not 1 <= len(text) <= 64:
        raise BotInvalid("a name must be 1 to 64 characters", reason="name")
    if any(unicodedata.category(char) == "Cc" for char in text):
        raise BotInvalid("a name must not contain control characters", reason="name")
    return text


def check_description(value: str) -> str:
    """Validate a description (Spec 31 section 2.2) and return it unchanged."""
    if len(value) > 500:
        raise BotInvalid("a description must be at most 500 characters", reason="description")
    if any(unicodedata.category(char) == "Cc" and char != "\n" for char in value):
        raise BotInvalid("a description must not contain control characters", reason="description")
    return value


def _clamp(value: int, low: int, high: int) -> int:
    """Clamp ``value`` into ``[low, high]``."""
    return max(low, min(value, high))


class Departments:
    """Read and write ``<root>/departments.json`` under the bots write lock."""

    def __init__(self, root: Path, clock: Callable[[], datetime]) -> None:
        self.root = root
        self.clock = clock

    @property
    def path(self) -> Path:
        """The path of the departments file."""
        return self.root / FILE_NAME

    # -- reading -------------------------------------------------------------------------------

    def load(self) -> DepartmentFile:
        """The departments in display order, the unassigned bots and the repair warnings.

        A member whose bot directory has no ``bot.json`` is dropped from the in-memory
        result (Spec 31 section 2.4); the file itself is rewritten by the next write.
        """
        path = self.path
        if not path.is_file():
            unassigned = sorted(bot_id for bot_id in list_bot_ids(self.root) if bot_id != "father")
            return DepartmentFile(departments=[], unassigned=unassigned, warnings=[])
        try:
            raw = path.read_bytes()
        except OSError as exc:
            raise BotInvalid(
                f"the departments file cannot be read: {exc.strerror}",
                reason="departments",
            ) from exc
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise BotInvalid(
                "the departments file is not valid JSON", reason="departments"
            ) from exc
        if not isinstance(data, dict):
            raise BotInvalid("the departments file must hold an object", reason="departments")
        schema = data.get("schema")
        if schema != SCHEMA:
            raise BotInvalid(
                f"the departments file has schema '{schema}'; expected '{SCHEMA}'",
                reason="departments",
            )
        items = data.get("departments")
        if not isinstance(items, list):
            raise BotInvalid(
                "the departments file must hold a 'departments' list", reason="departments"
            )
        departments = [self._parse(item, index) for index, item in enumerate(items)]
        self._check(departments)
        warnings = self._repair(departments)
        assigned = {member for dept in departments for member in dept.members}
        unassigned = sorted(
            bot_id
            for bot_id in list_bot_ids(self.root)
            if bot_id != "father" and bot_id not in assigned
        )
        return DepartmentFile(departments=departments, unassigned=unassigned, warnings=warnings)

    def list(self) -> builtins.list[Department]:
        """The departments in display order."""
        return self.load().departments

    def unassigned(self) -> builtins.list[str]:
        """The bot ids in no department, sorted, without the chief of staff."""
        return self.load().unassigned

    def get(self, department_id: str) -> Department:
        """One department, or :class:`DepartmentNotFound`."""
        return self._find(self.load().departments, department_id)

    def exists(self, department_id: str) -> bool:
        """Whether a department with that id exists."""
        return any(dept.id == department_id for dept in self.load().departments)

    def department_of(self, bot_id: str) -> tuple[str | None, bool]:
        """The department of a bot and whether the bot is its head."""
        for dept in self.load().departments:
            if bot_id in dept.members:
                return dept.id, dept.head == bot_id
        return None, False

    # -- writing -------------------------------------------------------------------------------

    def create(
        self,
        department_id: str,
        *,
        name: str | None = None,
        description: str = "",
        position: int | None = None,
    ) -> Department:
        """Create a department and return it."""
        check_department_id(department_id, creating=True)
        with bots_lock(self.root):
            departments = self.load().departments
            if any(dept.id == department_id for dept in departments):
                raise DepartmentExists(f"department '{department_id}' already exists")
            if len(departments) >= MAX_DEPARTMENTS:
                raise BotLimit(
                    f"there are already {MAX_DEPARTMENTS} departments",
                    reason="departments",
                    limit=str(MAX_DEPARTMENTS),
                )
            label = default_name(department_id) if name is None else check_name(name)
            text = check_description(description)
            now = self._now()
            dept = Department(
                id=department_id,
                name=label,
                description=text,
                head=None,
                members=[],
                created_at=now,
                updated_at=now,
            )
            index = len(departments) if position is None else _clamp(position, 0, len(departments))
            departments.insert(index, dept)
            self._write(departments)
            return dept

    def edit(
        self,
        department_id: str,
        *,
        name: str | None = None,
        description: str | None = None,
        head: str | None = None,
        clear_head: bool = False,
        position: int | None = None,
    ) -> Department:
        """Change a department and return it."""
        if head is not None and clear_head:
            raise BotInvalid("a head and a cleared head cannot be combined", reason="options")
        with bots_lock(self.root):
            departments = self.load().departments
            dept = self._find(departments, department_id)
            if name is not None:
                dept.name = check_name(name)
            if description is not None:
                dept.description = check_description(description)
            if clear_head:
                dept.head = None
            elif head is not None:
                if head not in dept.members:
                    raise BotInvalid(
                        f"bot '{head}' is not a member of department '{department_id}'",
                        reason="head",
                    )
                dept.head = head
            if position is not None:
                departments.remove(dept)
                departments.insert(_clamp(position, 0, len(departments)), dept)
            dept.updated_at = self._now()
            self._write(departments)
            return dept

    def delete(
        self, department_id: str, *, move_to: str | None = None, force: bool = False
    ) -> DeleteOutcome:
        """Delete a department; its members move to another one or become unassigned."""
        if move_to is not None and force:
            raise BotInvalid(
                "a move target and a forced delete cannot be combined", reason="options"
            )
        with bots_lock(self.root):
            departments = self.load().departments
            dept = self._find(departments, department_id)
            unassigned: list[str] = []
            if move_to is not None:
                if move_to == department_id:
                    raise BotInvalid(
                        f"department '{department_id}' cannot be moved into itself",
                        reason="move-to",
                    )
                target = self._find(departments, move_to)
                for member in dept.members:
                    if member not in target.members:
                        target.members.append(member)
                target.updated_at = self._now()
            elif force:
                unassigned = list(dept.members)
            elif dept.members:
                raise DepartmentNotEmpty(
                    f"department '{department_id}' still has members",
                    details={"members": ",".join(dept.members)},
                )
            departments.remove(dept)
            self._write(departments)
            return DeleteOutcome(id=department_id, moved_to=move_to, unassigned=unassigned)

    def add_member(self, department_id: str, bot_id: str) -> None:
        """Append a bot to a department; the bot leaves any other department."""
        if bot_id == "father":
            raise BotInvalid(
                "the chief of staff is never a member of a department", reason="father"
            )
        with bots_lock(self.root):
            departments = self.load().departments
            target = self._find(departments, department_id)
            changed = False
            for dept in departments:
                if dept is target:
                    continue
                if bot_id in dept.members:
                    dept.members.remove(bot_id)
                    if dept.head == bot_id:
                        dept.head = None
                    dept.updated_at = self._now()
                    changed = True
            if bot_id not in target.members:
                target.members.append(bot_id)
                target.updated_at = self._now()
                changed = True
            if changed:
                self._write(departments)

    def remove_bot(self, bot_id: str) -> None:
        """Remove a bot from its department (and from the head); absent bots are a no-op."""
        with bots_lock(self.root):
            departments = self.load().departments
            changed = False
            for dept in departments:
                if bot_id in dept.members:
                    dept.members.remove(bot_id)
                    if dept.head == bot_id:
                        dept.head = None
                    dept.updated_at = self._now()
                    changed = True
            if changed:
                self._write(departments)

    def move_bot(self, bot_id: str, to: str | None, position: int | None = None) -> MoveOutcome:
        """Move a bot into a department (or out of every one) and report the move."""
        with bots_lock(self.root):
            departments = self.load().departments
            source: Department | None = None
            for dept in departments:
                if bot_id in dept.members:
                    dept.members.remove(bot_id)
                    if dept.head == bot_id:
                        dept.head = None
                    dept.updated_at = self._now()
                    source = dept
                    break
            if to is None:
                if source is not None:
                    self._write(departments)
                return MoveOutcome(
                    from_department=source.id if source is not None else None,
                    to_department=None,
                    position=None,
                )
            target = self._find(departments, to)
            if position is None:
                target.members.append(bot_id)
                index = len(target.members) - 1
            else:
                index = _clamp(position, 0, len(target.members))
                target.members.insert(index, bot_id)
            target.updated_at = self._now()
            self._write(departments)
            return MoveOutcome(
                from_department=source.id if source is not None else None,
                to_department=to,
                position=index,
            )

    # -- helpers -------------------------------------------------------------------------------

    def _now(self) -> str:
        """The current time as ``YYYY-MM-DDTHH:MM:SSZ``."""
        moment = self.clock()
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=UTC)
        return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _parse(self, item: Any, index: int) -> Department:
        """One department object of the file, with its position in the array."""
        if not isinstance(item, dict):
            raise BotInvalid(f"department #{index + 1} is not an object", reason="departments")
        ident = item.get("id")
        if not isinstance(ident, str) or not ident:
            raise BotInvalid(f"department #{index + 1} has no id", reason="departments")
        name = item.get("name")
        if not isinstance(name, str):
            raise BotInvalid(f"department '{ident}' has no name", reason="departments")
        description = item.get("description", "")
        if not isinstance(description, str):
            raise BotInvalid(f"department '{ident}' has no description", reason="departments")
        head = item.get("head")
        if head is not None and not isinstance(head, str):
            raise BotInvalid(f"department '{ident}' has no head", reason="departments")
        members = item.get("members", [])
        if not isinstance(members, list) or not all(isinstance(member, str) for member in members):
            raise BotInvalid(f"department '{ident}' has no member list", reason="departments")
        created_at = item.get("created_at")
        updated_at = item.get("updated_at")
        if not isinstance(created_at, str) or not isinstance(updated_at, str):
            raise BotInvalid(f"department '{ident}' has no timestamps", reason="departments")
        return Department(
            id=ident,
            name=name,
            description=description,
            head=head,
            members=list(members),
            created_at=created_at,
            updated_at=updated_at,
            position=index,
        )

    def _check(self, departments: builtins.list[Department]) -> None:
        """The invariants of 2.4, checked on every read and every write."""
        if len(departments) > MAX_DEPARTMENTS:
            raise BotInvalid(
                f"the departments file holds more than {MAX_DEPARTMENTS} departments",
                reason="departments",
            )
        seen_ids: set[str] = set()
        seen_members: dict[str, str] = {}
        for dept in departments:
            if dept.id in seen_ids:
                raise BotInvalid(f"department '{dept.id}' appears twice", reason="departments")
            seen_ids.add(dept.id)
            for member in dept.members:
                if member == "father":
                    raise BotInvalid(
                        "the chief of staff is never a member of a department",
                        reason="departments",
                    )
                if member in seen_members:
                    raise BotInvalid(
                        f"bot '{member}' is in departments "
                        f"'{seen_members[member]}' and '{dept.id}'",
                        reason="departments",
                    )
                seen_members[member] = dept.id
            if dept.head is not None and dept.head not in dept.members:
                raise BotInvalid(
                    f"department '{dept.id}' has head '{dept.head}', which is not a member",
                    reason="departments",
                )

    def _repair(self, departments: builtins.list[Department]) -> builtins.list[str]:
        """Drop the members whose bot directory is gone; return the warnings."""
        known = set(list_bot_ids(self.root))
        warnings: builtins.list[str] = []
        for dept in departments:
            kept: builtins.list[str] = []
            for member in dept.members:
                if member not in known:
                    warnings.append(
                        f"department '{dept.id}' named missing bot '{member}'; it was dropped"
                    )
                    continue
                kept.append(member)
            dept.members = kept
            if dept.head is not None and dept.head not in kept:
                dept.head = None
        return warnings

    def _find(self, departments: builtins.list[Department], department_id: str) -> Department:
        """The department with that id, or :class:`DepartmentNotFound`."""
        for dept in departments:
            if dept.id == department_id:
                return dept
        raise DepartmentNotFound(f"department '{department_id}' not found")

    def _write(self, departments: builtins.list[Department]) -> None:
        """Write the file under the lock; the caller holds it."""
        self._check(departments)
        for index, dept in enumerate(departments):
            dept.position = index
        payload = {
            "schema": SCHEMA,
            "departments": [
                {
                    "id": dept.id,
                    "name": dept.name,
                    "description": dept.description,
                    "head": dept.head,
                    "members": list(dept.members),
                    "created_at": dept.created_at,
                    "updated_at": dept.updated_at,
                }
                for dept in departments
            ],
        }
        data = (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        atomic_write(self.path, data)


__all__ = [
    "FILE_NAME",
    "MAX_DEPARTMENTS",
    "SCHEMA",
    "DeleteOutcome",
    "Department",
    "Departments",
    "DepartmentsPort",
    "MoveOutcome",
    "check_description",
    "check_name",
]
