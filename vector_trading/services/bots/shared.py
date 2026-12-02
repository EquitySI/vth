"""The shared skills: ``<home>/bots/.shared/skills/<skill>/SKILL.md`` (Spec 39 section 7).

A shared skill is written once and reaches every bot: before each turn the platform copies it into
``<bot>/.vt/skills/`` (see :func:`vector_trading.services.bots.builtin.sync`). The format and the
limits are those of an own skill (Spec 31 section 2.7): one ``SKILL.md`` with a ``name`` equal to
the folder and a one-line ``description`` of 1 to 300 characters, at most 64 KiB, and at most 50
shared skills. Every path goes through :func:`confine_shared`, every write takes :func:`bots_lock`,
and an audit line (``shared_skill.set``, ``shared_skill.delete``) holds the skill name only.
"""

from __future__ import annotations

import shutil
import stat
from typing import Any

from vector_trading.services.bots._lock import bots_lock
from vector_trading.services.bots.atomic import atomic_write
from vector_trading.services.bots.content import (
    MAX_SKILL_BYTES,
    MAX_SKILLS,
    _check_if_match,
    _count_skills,
    _encode_text,
    _lstat,
    _make_directories,
    _read_text_file,
    _require_writable_regular,
    _sha256,
    _skill_problem,
    _timestamp,
    scan_shared_skills,
)
from vector_trading.services.bots.errors import BotInvalid, BotLimit
from vector_trading.services.bots.frontmatter import parse
from vector_trading.services.bots.ids import SKILL_RE
from vector_trading.services.bots.paths import confine_shared, shared_skills_dir
from vector_trading.services.bots.store import BotStore

MAX_SHARED_SKILLS = MAX_SKILLS


class SharedSkills:
    """The shared skills of one home: list, show, set and delete (Spec 39 section 7.3)."""

    def __init__(self, store: BotStore) -> None:
        self._store = store
        self.root = store.root

    def _audit(self, command: str, skill: str) -> None:
        self._store.audit.write(
            kind="mutation",
            actor=self._store.actor,
            origin=self._store.origin,
            command=command,
            target=skill,
            ok=True,
            code=None,
            exit=None,
            duration_ms=0,
        )

    def list(self) -> dict[str, Any]:
        """Return ``vt.bots.shared_skills.list.v1`` data, invalid skills included."""
        items = []
        for info in scan_shared_skills(self.root):
            item = info.as_item()
            item["source"] = "shared"
            item["path"] = f".shared/skills/{info.name}/SKILL.md"
            items.append(item)
        return {"items": items, "total": len(items)}

    def show(self, skill: str) -> dict[str, Any]:
        """Return ``vt.bots.shared_skills.show.v1`` data: the text of one shared skill."""
        target = confine_shared(self.root, skill, for_write=False)
        label = f"shared skill '{skill}'"
        info = _lstat(target)
        if info is None:
            raise BotInvalid(f"{label} not found", reason="missing")
        raw, text = _read_text_file(target, label)
        fields = parse(text)
        problem = _skill_problem(skill, fields)
        if problem is not None or len(raw) > MAX_SKILL_BYTES:
            raise BotInvalid(
                f"{label}: {problem or f'larger than {MAX_SKILL_BYTES} bytes'}",
                reason="frontmatter",
            )
        return {
            "name": skill,
            "description": fields["description"],
            "text": text,
            "bytes": len(raw),
            "sha256": _sha256(raw),
            "updated_at": _timestamp(info.st_mtime),
            "source": "shared",
            "path": f".shared/skills/{skill}/SKILL.md",
        }

    def set(self, skill: str, text: str, *, if_match: str | None = None) -> dict[str, Any]:
        """Write ``.shared/skills/<skill>/SKILL.md``; ``--if-match`` compares the file digest."""
        label = f"shared skill '{skill}'"
        if SKILL_RE.match(skill) is None:
            raise BotInvalid(f"invalid shared skill name '{skill}'", reason="name")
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
            target = confine_shared(self.root, skill, for_write=True)
            _check_if_match(target, if_match, label)
            created = _require_writable_regular(target, label) is None
            if created and _count_skills(shared_skills_dir(self.root)) >= MAX_SHARED_SKILLS:
                raise BotLimit(
                    f"at most {MAX_SHARED_SKILLS} shared skills are allowed",
                    reason="limit",
                    limit="shared_skills",
                )
            _make_directories(target.parent)
            atomic_write(target, raw)
        self._audit("shared_skill.set", skill)
        return {
            "name": skill,
            "description": fields["description"],
            "bytes": len(raw),
            "sha256": _sha256(raw),
            "updated_at": self._store._now_ts(),
            "created": created,
            "source": "shared",
            "path": f".shared/skills/{skill}/SKILL.md",
        }

    def delete(self, skill: str) -> dict[str, Any]:
        """Remove a shared skill folder; the copies in the bots go before their next turn."""
        with bots_lock(self.root):
            target = confine_shared(self.root, skill, for_write=True)
            info = _lstat(target.parent)
            if info is None or not stat.S_ISDIR(info.st_mode):
                raise BotInvalid(f"shared skill '{skill}' not found", reason="missing")
            shutil.rmtree(target.parent)
        self._audit("shared_skill.delete", skill)
        return {"name": skill, "deleted": True}


__all__ = ["MAX_SHARED_SKILLS", "SharedSkills"]
