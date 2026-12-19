"""Bot templates: the profile files a new bot starts from (Spec 39 section 6).

A template is a folder of the package, ``templates/<id>/``, that holds ``template.json``,
``AGENTS.md``, ``SOUL.md``, an optional ``MEMORY.md`` and ``skills/<name>/SKILL.md``, and no other
file. A skill the manifest lists and the folder does not hold comes from the skill library of the
package, ``templates/_library/skills/<name>/SKILL.md``. The manifest is closed: an unknown key, a
file that the manifest does not list and a name that is not a plain id or skill name are refused,
so a template can never reach a path outside the templates folder. Nothing here writes, downloads
or runs anything.

The manifest also says how the role is shown and hired (UX11-13): ``role``, ``department`` (a
department id), ``harness`` and ``model`` (the model's name as the picker says it), ``head``,
``reach`` (the parts of the app the role reads), ``avatar`` (``style`` and ``tint``),
``available`` and ``reason``. A role that is not available holds the reason, may have no skill and
cannot be hired (:func:`hireable`).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from importlib import resources
from importlib.resources.abc import Traversable
from typing import Any, Final

from vector_trading.services.bots.avatar import check_style, check_tint
from vector_trading.services.bots.content import (
    MAX_SKILL_BYTES,
    MAX_SKILLS,
    MAX_SOUL_BYTES,
    _skill_problem,
)
from vector_trading.services.bots.defaults import MEMORY_INDEX
from vector_trading.services.bots.errors import BotInvalid, BotNotFound
from vector_trading.services.bots.frontmatter import parse
from vector_trading.services.bots.ids import SKILL_RE, check_bot_id, check_department_id
from vector_trading.services.bots.layout import MAX_AGENT_BYTES, split_agents
from vector_trading.services.bots.model import (
    check_description,
    check_harness_name,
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
LIBRARY_DIR: Final = "_library"
MAX_MANIFEST_BYTES: Final = 4096
MAX_LABEL_LENGTH: Final = 64
MAX_REASON_LENGTH: Final = 300
#: The parts of the app a role can read (the design's ``Feature``).
REACH: Final = ("data", "downloads", "alphas", "runs", "backtests", "alerts", "schedules")

_KEYS: Final = frozenset(
    {
        "schema",
        "id",
        "version",
        "name",
        "description",
        "platform_access",
        "skills",
        "role",
        "department",
        "harness",
        "model",
        "head",
        "reach",
        "avatar",
        "available",
        "reason",
    }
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
    role: str = ""
    department: str = ""
    harness: str = ""
    model: str = ""
    head: bool = False
    reach: tuple[str, ...] = ()
    avatar_style: int = 0
    avatar_tint: int | None = None
    available: bool = True
    reason: str | None = None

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
            "role": self.role,
            "department": self.department,
            "harness": self.harness,
            "model": self.model,
            "head": self.head,
            "reach": list(self.reach),
            "avatar": {"style": self.avatar_style, "tint": self.avatar_tint},
            "available": self.available,
            "reason": self.reason,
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
    available = data["available"]
    if not isinstance(available, bool):
        raise _invalid(tid, "available must be true or false")
    least = 1 if available else 0
    skills = data["skills"]
    if not isinstance(skills, list) or not least <= len(skills) <= MAX_SKILLS:
        raise _invalid(tid, f"skills must be a list of {least} to {MAX_SKILLS} names")
    if any(not isinstance(name, str) or SKILL_RE.match(name) is None for name in skills):
        raise _invalid(tid, "skills must be valid skill names")
    if len(set(skills)) != len(skills):
        raise _invalid(tid, "skills lists a name twice")
    return data


def _label(tid: str, data: dict[str, Any], key: str, limit: int = MAX_LABEL_LENGTH) -> str:
    value = data[key]
    if not isinstance(value, str) or not 1 <= len(value) <= limit or value != value.strip():
        raise _invalid(tid, f"{key} must be 1 to {limit} characters")
    if any(ord(char) < 32 for char in value):
        raise _invalid(tid, f"{key} must be one line")
    return value


def _role_fields(tid: str, data: dict[str, Any]) -> dict[str, Any]:
    """The fields of UX11-13: how the role is shown, where it sits and whether it can be hired."""
    try:
        department = check_department_id(data["department"], creating=True)
        harness = check_harness_name(data["harness"])
    except BotInvalid as exc:
        raise _invalid(tid, str(exc)) from exc
    if harness is None:
        raise _invalid(tid, "the harness must be named")
    if not isinstance(data["head"], bool):
        raise _invalid(tid, "head must be true or false")
    reach = data["reach"]
    if (
        not isinstance(reach, list)
        or any(part not in REACH for part in reach)
        or len(set(reach)) != len(reach)
    ):
        raise _invalid(tid, f"reach must list distinct parts of {list(REACH)}")
    avatar = data["avatar"]
    if not isinstance(avatar, dict) or set(avatar) != {"style", "tint"}:
        raise _invalid(tid, "avatar must have exactly the keys style and tint")
    try:
        style = check_style(avatar["style"])
        tint = check_tint(avatar["tint"])
    except BotInvalid as exc:
        raise _invalid(tid, str(exc)) from exc
    reason = data["reason"]
    if data["available"]:
        if reason is not None:
            raise _invalid(tid, "an available role has no reason")
    else:
        reason = _label(tid, data, "reason", MAX_REASON_LENGTH)
    return {
        "role": _label(tid, data, "role"),
        "department": department,
        "harness": harness,
        "model": _label(tid, data, "model"),
        "head": data["head"],
        "reach": tuple(reach),
        "avatar_style": style,
        "avatar_tint": tint,
        "available": data["available"],
        "reason": reason,
    }


def _skill_text(tid: str, folder: Traversable, library: Traversable, name: str) -> str:
    own = folder / SKILLS_DIR / name
    directory = own if own.is_dir() else library / name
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


def _load(tid: str, folder: Traversable, library: Traversable) -> Template:
    present = _names(folder)
    if not {MANIFEST_FILE, AGENTS_FILE, SOUL_FILE} <= present:
        raise _invalid(tid, "a file is missing")
    if not present <= _ROOT_FILES:
        raise _invalid(tid, f"unexpected files: {sorted(present - _ROOT_FILES)}")
    manifest = _manifest(tid, folder)
    names = manifest["skills"]
    skills_dir = folder / SKILLS_DIR
    if SKILLS_DIR in present and (not skills_dir.is_dir() or not _names(skills_dir) <= set(names)):
        raise _invalid(tid, "the skills folder does not match the manifest")
    try:
        name = check_name(manifest["name"])
        description = check_description(manifest["description"])
        access = check_platform_access(manifest["platform_access"])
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
        skills=tuple((skill, _skill_text(tid, folder, library, skill)) for skill in names),
        **_role_fields(tid, manifest),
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
    return _load(tid, folder, base / LIBRARY_DIR / SKILLS_DIR)


def list_templates(root: Traversable | None = None) -> list[Template]:
    """Every template of ``root`` (default: the package), sorted by id; the skill library is not
    a template."""
    base = _package_root() if root is None else root
    ids = sorted(
        entry.name for entry in base.iterdir() if entry.is_dir() and entry.name != LIBRARY_DIR
    )
    return [load_template(tid, base) for tid in ids]


def hireable(tid: str, root: Traversable | None = None) -> Template:
    """Load a template a new bot may start from; a role that is not available is refused."""
    template = load_template(tid, root)
    if not template.available:
        raise BotInvalid(
            f"template '{tid}' cannot be hired: {template.reason}",
            reason="unavailable",
            template=tid,
        )
    return template


__all__ = ["REACH", "TEMPLATE_SCHEMA", "Template", "hireable", "list_templates", "load_template"]
