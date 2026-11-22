"""Role resolution and the atomic target re-check (Spec 32 sections 5.1 and 5.8)."""

from __future__ import annotations

import os
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from vector_trading.services.bots._lock import bots_lock
from vector_trading.services.bots.departments import Departments
from vector_trading.services.bots.errors import BotInvalid
from vector_trading.services.bots.paths import bots_root
from vector_trading.services.bots.scopes import bot_forbidden

#: What one bot may do: the chief manages everything, a head manages its own department.
Role = Literal["chief", "head", "worker"]

#: The relation a command names between the caller and its target.
Relation = Literal["self", "member", "self-or-member", "department"]

_ORIGINS = frozenset({"local", "remote", "schedule"})


@dataclass(frozen=True)
class RoleInfo:
    """The resolved role of one bot and the department and members that come with it."""

    role: Role
    bot_id: str
    #: The department the bot is in; ``None`` for the chief and unassigned bots.
    department: str | None
    #: For a head: the members of its department in order (the head included); ``()`` otherwise.
    members: tuple[str, ...]


def _clock() -> datetime:
    return datetime.now(UTC)


def role_of(root: Path, bot_id: str) -> RoleInfo:
    """Compute the role of ``bot_id`` from ``departments.json`` (Spec 32 section 5.1).

    A broken departments file demotes every bot to ``worker`` (fail closed).
    """
    if bot_id == "father":
        return RoleInfo("chief", "father", None, ())
    try:
        departments = Departments(root, _clock).load().departments
    except BotInvalid:
        return RoleInfo("worker", bot_id, None, ())
    for department in departments:
        if department.head == bot_id:
            return RoleInfo("head", bot_id, department.id, tuple(department.members))
    for department in departments:
        if bot_id in department.members:
            return RoleInfo("worker", bot_id, department.id, ())
    return RoleInfo("worker", bot_id, None, ())


def actor_name(environ: Mapping[str, str]) -> str:
    """The audit actor for an environment: ``user``, ``father`` or ``bot:<id>``."""
    bot_id = environ.get("VT_BOT_ID", "")
    if not bot_id:
        return "user"
    if bot_id == "father":
        return "father"
    return f"bot:{bot_id}"


def origin_of(environ: Mapping[str, str]) -> str:
    """The origin of a command: ``local``, ``remote`` or ``schedule``."""
    origin = environ.get("VT_BOT_ORIGIN", "")
    return origin if origin in _ORIGINS else "local"


def _accepted(info: RoleInfo, target: str, relation: Relation) -> bool:
    """Whether ``target`` is reachable from ``info`` under ``relation`` (Spec 32 section 5.1)."""
    if relation == "self":
        return target == info.bot_id
    if relation == "self-or-member":
        return target == info.bot_id or (info.role == "head" and target in info.members)
    if relation == "member":
        return info.role == "head" and target in info.members and target != info.bot_id
    return info.role == "head" and target == info.department


def require_target(
    root: Path,
    environ: Mapping[str, str],
    command: str,
    target: str,
    relation: Relation,
) -> None:
    """Refuse ``target`` unless the caller in ``environ`` may reach it (Spec 32 section 5.1)."""
    caller = environ.get("VT_BOT_ID", "")
    if not caller or caller == "father":
        return
    info = role_of(root, caller)
    if _accepted(info, target, relation):
        return
    if relation == "member" and target == info.bot_id:
        reason = "self"
    elif info.role == "head":
        reason = "department"
    else:
        reason = "bound"
    raise bot_forbidden(info.bot_id, command, reason)


@contextmanager
def authorized(
    home: Path,
    command: str,
    target: str,
    relation: Relation,
    environ: Mapping[str, str] | None = None,
) -> Iterator[None]:
    """Hold ``bots_lock`` and re-check the target inside it (Spec 32 section 5.8)."""
    root = bots_root(home)
    with bots_lock(root):
        require_target(root, os.environ if environ is None else environ, command, target, relation)
        yield


__all__ = [
    "Relation",
    "Role",
    "RoleInfo",
    "actor_name",
    "authorized",
    "origin_of",
    "require_target",
    "role_of",
]
