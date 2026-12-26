"""Requests to share a skill with every agent, or to delete a shared one (UX11-12).

An agent cannot write the shared skills: it asks. ``bots shared-skills request BOT SKILL`` keeps
a copy of the bot's own skill (``--delete``: the name of a shared skill to delete) in
``<home>/bots/.shared/requests.json``, where it waits for the person. ``approve`` writes or
deletes the shared skill exactly as requested, through :class:`SharedSkills`; ``deny`` closes the
request. The text that is approved is the text that was requested: a later edit of the bot's
own skill does not reach the shared one. The file is written under :func:`bots_lock`, and a link
at ``.shared`` or at the file is refused.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import stat
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from vector_trading.services.bots._lock import bots_lock
from vector_trading.services.bots.atomic import atomic_write
from vector_trading.services.bots.content import scan_skills
from vector_trading.services.bots.errors import BotForbidden, BotInvalid, BotLimit
from vector_trading.services.bots.ids import check_bot_id, check_skill_name
from vector_trading.services.bots.paths import Area, confine, is_link_or_junction
from vector_trading.services.bots.shared import SharedSkills
from vector_trading.services.bots.store import BotStore

REQUESTS_SCHEMA: Final = "vt.bots.share_requests.v1"
REQUESTS_FILE: Final = "requests.json"
ACTIONS: Final = ("add", "delete")
STATES: Final = ("pending", "approved", "denied")
#: At most this many requests wait at once; answered ones keep the last :data:`KEEP_ANSWERED`.
MAX_PENDING: Final = 50
KEEP_ANSWERED: Final = 200
MAX_REQUESTS_BYTES: Final = 8 * 1024 * 1024

_PUBLIC: Final = (
    "id",
    "bot_id",
    "skill",
    "action",
    "state",
    "description",
    "bytes",
    "sha256",
    "requested_at",
    "answered_at",
)


def requests_path(root: Path) -> Path:
    """Return ``<root>/.shared/requests.json``."""
    return root / ".shared" / REQUESTS_FILE


def _valid(entry: object) -> bool:
    if not isinstance(entry, dict):
        return False
    return (
        isinstance(entry.get("id"), str)
        and isinstance(entry.get("bot_id"), str)
        and isinstance(entry.get("skill"), str)
        and entry.get("action") in ACTIONS
        and entry.get("state") in STATES
        and isinstance(entry.get("requested_at"), str)
    )


def read_requests(root: Path) -> list[dict[str, Any]]:
    """Every request, oldest first; a missing, linked or broken file reads as none."""
    path = requests_path(root)
    if is_link_or_junction(path.parent):
        return []
    try:
        info = os.lstat(path)
    except OSError:
        return []
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_REQUESTS_BYTES:
        return []
    try:
        data = json.loads(path.read_bytes().decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return []
    if not isinstance(data, dict) or data.get("schema") != REQUESTS_SCHEMA:
        return []
    items = data.get("items")
    if not isinstance(items, list):
        return []
    return [entry for entry in items if _valid(entry)]


def _write(root: Path, items: list[dict[str, Any]]) -> None:
    base = root / ".shared"
    if is_link_or_junction(base) or (os.path.lexists(base) and not base.is_dir()):
        raise BotForbidden(".shared in the bots directory is a link", reason="symlink")
    path = base / REQUESTS_FILE
    if os.path.lexists(path) and not stat.S_ISREG(os.lstat(path).st_mode):
        raise BotForbidden(f".shared/{REQUESTS_FILE} is not a file", reason="symlink")
    pending = [item for item in items if item["state"] == "pending"]
    answered = [item for item in items if item["state"] != "pending"][-KEEP_ANSWERED:]
    kept = sorted([*pending, *answered], key=lambda item: (item["requested_at"], item["id"]))
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    payload = {"schema": REQUESTS_SCHEMA, "items": kept}
    atomic_write(path, (json.dumps(payload, indent=2) + "\n").encode("utf-8"))


def public(entry: dict[str, Any], *, text: bool = False) -> dict[str, Any]:
    """A request as the commands show it; ``text`` adds the skill text that would be shared."""
    shown = {key: entry.get(key) for key in _PUBLIC}
    if text:
        shown["text"] = entry.get("text")
    return shown


class ShareRequests:
    """The share requests of one home."""

    def __init__(self, store: BotStore) -> None:
        self._store = store
        self.root = store.root

    def _audit(self, command: str, target: str) -> None:
        self._store.audit.write(
            kind="mutation",
            actor=self._store.actor,
            origin=self._store.origin,
            command=command,
            target=target,
            ok=True,
            code=None,
            exit=None,
            duration_ms=0,
        )

    def _tell(self, bot_id: str, skill: str, action: str) -> None:
        """Tell the person that an agent asked (Spec 30 section 14.14); their own request is not
        news to them."""
        if self._store.actor == "user":
            return
        from vector_trading.services.agent_events import AgentEvents
        from vector_trading.services.settings import load_settings

        home = self.root.parent
        settings = load_settings({**os.environ, "VT_HOME": str(home)})
        AgentEvents(home, settings.db_path, lambda: datetime.now(UTC)).record(
            "share", bot_id, details={"skill": skill, "action": action}
        )

    def _own_text(self, bot_id: str, skill: str) -> tuple[str, str]:
        info = next((item for item in scan_skills(self.root, bot_id) if item.name == skill), None)
        if info is None:
            raise BotInvalid(f"bot '{bot_id}' has no own skill '{skill}'", reason="missing")
        if not info.valid:
            raise BotInvalid(info.problem or f"skill '{skill}' is invalid", reason="frontmatter")
        target = confine(self.root, bot_id, Area.SKILLS, skill, for_write=False)
        return target.read_bytes().decode("utf-8"), info.description

    def request(self, bot_id: str, skill: str, *, delete: bool = False) -> dict[str, Any]:
        """Ask to share the bot's own ``skill`` (or, with ``delete``, to delete the shared one)."""
        check_bot_id(bot_id, creating=False)
        check_skill_name(skill)
        self._store.get(bot_id)
        shared = SharedSkills(self._store)
        if delete:
            if not any(item["name"] == skill for item in shared.list()["items"]):
                raise BotInvalid(f"shared skill '{skill}' not found", reason="missing")
            text, description = None, None
        else:
            text, description = self._own_text(bot_id, skill)
        raw = None if text is None else text.encode("utf-8")
        action = "delete" if delete else "add"
        with bots_lock(self.root):
            items = read_requests(self.root)
            pending = [item for item in items if item["state"] == "pending"]
            same = next(
                (
                    item
                    for item in pending
                    if (item["bot_id"], item["skill"], item["action"]) == (bot_id, skill, action)
                ),
                None,
            )
            if same is None and len(pending) >= MAX_PENDING:
                raise BotLimit(
                    f"at most {MAX_PENDING} share requests can wait",
                    reason="limit",
                    limit="share_requests",
                )
            entry = same or {"id": "sr_" + secrets.token_hex(6), "state": "pending"}
            entry.update(
                {
                    "bot_id": bot_id,
                    "skill": skill,
                    "action": action,
                    "description": description,
                    "text": text,
                    "bytes": None if raw is None else len(raw),
                    "sha256": None if raw is None else hashlib.sha256(raw).hexdigest(),
                    "requested_at": self._store._now_ts(),
                    "answered_at": None,
                }
            )
            if same is None:
                items.append(entry)
            _write(self.root, items)
        self._audit("bots shared-skills request", skill)
        self._tell(bot_id, skill, action)
        return {**public(entry), "replaced": same is not None}

    def pending(self, bot_id: str | None = None) -> dict[str, Any]:
        """The requests that wait, oldest first, with the text each would share (so the person
        reads what they approve); ``bot_id`` keeps one bot's."""
        if bot_id is not None:
            check_bot_id(bot_id, creating=False)
        items = [
            public(item, text=True)
            for item in read_requests(self.root)
            if item["state"] == "pending" and (bot_id is None or item["bot_id"] == bot_id)
        ]
        return {"items": items, "total": len(items)}

    def _take(self, request_id: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        items = read_requests(self.root)
        entry = next((item for item in items if item["id"] == request_id), None)
        if entry is None:
            raise BotInvalid(f"share request '{request_id}' not found", reason="missing")
        if entry["state"] != "pending":
            raise BotInvalid(
                f"share request '{request_id}' is already {entry['state']}", reason="answered"
            )
        return items, entry

    def answer(self, request_id: str, *, approve: bool) -> dict[str, Any]:
        """Approve (write or delete the shared skill as requested) or deny one request."""
        with bots_lock(self.root):
            items, entry = self._take(request_id)
            result: dict[str, Any] | None = None
            if approve:
                shared = SharedSkills(self._store)
                if entry["action"] == "add":
                    if not isinstance(entry.get("text"), str):
                        raise BotInvalid(
                            f"share request '{request_id}' holds no text", reason="content"
                        )
                    result = shared.set(entry["skill"], entry["text"])
                else:
                    result = shared.delete(entry["skill"])
            entry["state"] = "approved" if approve else "denied"
            entry["answered_at"] = self._store._now_ts()
            entry["text"] = None
            _write(self.root, items)
        self._audit(
            "bots shared-skills approve" if approve else "bots shared-skills deny", entry["skill"]
        )
        return {**public(entry), "shared": result}

    def answered_count(self, bot_id: str) -> int:
        """How many requests of ``bot_id`` were approved or denied (still kept)."""
        return sum(
            1
            for item in read_requests(self.root)
            if item["bot_id"] == bot_id and item["state"] != "pending"
        )


__all__ = [
    "ACTIONS",
    "MAX_PENDING",
    "REQUESTS_FILE",
    "REQUESTS_SCHEMA",
    "ShareRequests",
    "public",
    "read_requests",
    "requests_path",
]
