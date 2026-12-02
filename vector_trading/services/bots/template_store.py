"""Bot templates: the profile files a new bot starts from (Spec 39 section 6).

A template is a folder of the package, ``templates/<id>/``, that holds ``template.json``,
``AGENTS.md``, ``SOUL.md``, an optional ``MEMORY.md`` and ``skills/<name>/SKILL.md``, and no other
file. The manifest is closed: an unknown key, a file that the manifest does not list and a name that
is not a plain id or skill name are refused, so a template can never reach a path outside its own
folder. Nothing here writes, downloads or runs anything.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from importlib import resources
from importlib.resources.abc import Traversable
from typing import Any, Final

from vector_trading.services.bots.content import (
    MAX_SKILL_BYTES,
    MAX_SKILLS,
    MAX_SOUL_BYTES,
    _skill_problem,
)
from vector_trading.services.bots.defaults import MEMORY_INDEX
from vector_trading.services.bots.errors import BotInvalid, BotNotFound
from vector_trading.services.bots.frontmatter import parse
from vector_trading.services.bots.ids import SKILL_RE, check_bot_id, check_skill_name
from vector_trading.services.bots.layout import MAX_AGENT_BYTES, split_agents
from vector_trading.services.bots.model import (
    check_description,
    check_name,
    check_platform_access,
)
from vector_trading.services.bots.store import MAX_MEMORY_FILE_BYTES

TEMPLATE_SCHEMA: Final = "vt.bot_template.v1"
MANIFEST_FILE: Final = "template.json"
AGENTS_FILE: Final = "AGENTS.md"
SOUL_FILE: Final = "SOUL.md"
MEMORY_FILE: Final = "MEMORY.md"
SKILLS_DIR: Final = "skills"
SKILL_FILE: Final = "SKILL.md"
MAX_MANIFEST_BYTES: Final = 4096

_KEYS: Final = frozenset(
    {"schema", "id", "version", "name", "description", "platform_access", "skills"}
)
_ROOT_FILES: Final = frozenset({MANIFEST_FILE, AGENTS_FILE, SOUL_FILE, MEMORY_FILE, SKILLS_DIR})


@dataclass(frozen=True)
class Template:
    """One checked template: the manifest fields and the exact text of every file."""

    id: str
    version: int
    name: str
    description: str
    platform_access: str
    agents_md: str
    soul_md: str
    #: ``MEMORY.md`` of the template, or ``None`` when it has none (the bot gets the empty index).
    memory_md: str | None
    #: ``(name, SKILL.md text)`` in manifest order.
    skills: tuple[tuple[str, str], ...]

    @property
    def skill_names(self) -> list[str]:
        """The names of the skills, in manifest order."""
        return [name for name, _ in self.skills]

    def summary(self) -> dict[str, Any]:
        """The item of ``vt.bots.templates.v1``."""
        return {
            "id": self.id,
            "version": self.version,
            "name": self.name,
            "description": self.description,
            "skills": self.skill_names,
        }

    def detail(self) -> dict[str, Any]:
        """The data of ``bots templates show``: the summary and the three profile texts."""
        return {
            **self.summary(),
            "agents_md": self.agents_md,
            "soul_md": self.soul_md,
            "memory_md": MEMORY_INDEX if self.memory_md is None else self.memory_md,
        }


def _invalid(tid: str, problem: str) -> BotInvalid:
    return BotInvalid(f"template '{tid}' is invalid: {problem}", reason="template", template=tid)


def _package_root() -> Traversable:
    return resources.files("vector_trading.services.bots") / "templates"


def _names(directory: Traversable) -> set[str]:
    return {entry.name for entry in directory.iterdir()}


def _read_text(tid: str, entry: Traversable, label: str, limit: int) -> str:
    if not entry.is_file():
        raise _invalid(tid, f"{label} is not a file")
    raw = entry.read_bytes()
    if len(raw) > limit:
        raise _invalid(tid, f"{label} is larger than {limit} bytes")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise _invalid(tid, f"{label} is not UTF-8 text") from exc
    if "\x00" in text:
        raise _invalid(tid, f"{label} contains a NUL byte")
    return text


def _manifest(tid: str, folder: Traversable) -> dict[str, Any]:
    text = _read_text(tid, folder / MANIFEST_FILE, MANIFEST_FILE, MAX_MANIFEST_BYTES)
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise _invalid(tid, f"{MANIFEST_FILE} is not JSON") from exc
    if not isinstance(data, dict):
        raise _invalid(tid, f"{MANIFEST_FILE} is not an object")
    if set(data) != _KEYS:
        raise _invalid(tid, f"{MANIFEST_FILE} must have exactly the keys {sorted(_KEYS)}")
    if data["schema"] != TEMPLATE_SCHEMA:
        raise _invalid(tid, f"the schema must be '{TEMPLATE_SCHEMA}'")
    if data["id"] != tid:
        raise _invalid(tid, "the id does not match the folder")
    version = data["version"]
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise _invalid(tid, "the version must be an integer of at least 1")
    skills = data["skills"]
    if not isinstance(skills, list) or not 1 <= len(skills) <= MAX_SKILLS:
        raise _invalid(tid, f"skills must be a list of 1 to {MAX_SKILLS} names")
    if any(not isinstance(name, str) or SKILL_RE.match(name) is None for name in skills):
        raise _invalid(tid, "skills must be valid skill names")
    if len(set(skills)) != len(skills):
        raise _invalid(tid, "skills lists a name twice")
    return data


def _skill_text(tid: str, folder: Traversable, name: str) -> str:
    directory = folder / SKILLS_DIR / name
    if not directory.is_dir() or _names(directory) != {SKILL_FILE}:
        raise _invalid(tid, f"skills/{name} must hold exactly {SKILL_FILE}")
    text = _read_text(tid, directory / SKILL_FILE, f"skills/{name}/{SKILL_FILE}", MAX_SKILL_BYTES)
    try:
        problem = _skill_problem(name, parse(text))
    except BotInvalid as exc:
        problem = str(exc)
    if problem is not None:
        raise _invalid(tid, f"skills/{name}/{SKILL_FILE}: {problem}")
    return text


def _load(tid: str, folder: Traversable) -> Template:
    present = _names(folder)
    if not {MANIFEST_FILE, AGENTS_FILE, SOUL_FILE, SKILLS_DIR} <= present:
        raise _invalid(tid, "a file is missing")
    if not present <= _ROOT_FILES:
        raise _invalid(tid, f"unexpected files: {sorted(present - _ROOT_FILES)}")
    manifest = _manifest(tid, folder)
    names = manifest["skills"]
    skills_dir = folder / SKILLS_DIR
    if not skills_dir.is_dir() or _names(skills_dir) != set(names):
        raise _invalid(tid, "the skills folder does not match the manifest")
    try:
        name = check_name(manifest["name"])
        description = check_description(manifest["description"])
        access = check_platform_access(manifest["platform_access"])
        for skill in names:
            check_skill_name(skill)
    except BotInvalid as exc:
        raise _invalid(tid, str(exc)) from exc
    agents = _read_text(tid, folder / AGENTS_FILE, AGENTS_FILE, MAX_AGENT_BYTES)
    if split_agents(agents)[1] is not None:
        raise _invalid(tid, f"{AGENTS_FILE} holds the line that starts the generated tail")
    soul = _read_text(tid, folder / SOUL_FILE, SOUL_FILE, MAX_SOUL_BYTES)
    memory = (
        _read_text(tid, folder / MEMORY_FILE, MEMORY_FILE, MAX_MEMORY_FILE_BYTES)
        if MEMORY_FILE in present
        else None
    )
    return Template(
        id=tid,
        version=manifest["version"],
        name=name,
        description=description,
        platform_access=access,
        agents_md=agents,
        soul_md=soul,
        memory_md=memory,
        skills=tuple((skill, _skill_text(tid, folder, skill)) for skill in names),
    )


def load_template(tid: str, root: Traversable | None = None) -> Template:
    """Load and check one template; ``root`` is the folder that holds the template folders.

    Raises :class:`BotInvalid` for an id that is not a bot id (so it never names a path) or for a
    template whose files break the format, and :class:`BotNotFound` for an id with no template.
    """
    check_bot_id(tid, creating=True)
    base = _package_root() if root is None else root
    folder = base / tid
    if not folder.is_dir():
        raise BotNotFound(f"template '{tid}' not found", template=tid)
    return _load(tid, folder)


def list_templates(root: Traversable | None = None) -> list[Template]:
    """Every template of ``root`` (default: the package), sorted by id."""
    base = _package_root() if root is None else root
    ids = sorted(entry.name for entry in base.iterdir() if entry.is_dir())
    return [load_template(tid, base) for tid in ids]


__all__ = ["TEMPLATE_SCHEMA", "Template", "list_templates", "load_template"]
