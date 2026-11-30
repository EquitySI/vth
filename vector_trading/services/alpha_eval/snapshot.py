"""Snapshots of the alphas folder and the records a turn's changes give (Spec 29 section 9.2).

Nothing here runs an alpha: file texts are hashed and parsed with :mod:`ast` only.
"""

from __future__ import annotations

import ast
import hashlib
from dataclasses import dataclass
from pathlib import Path

__all__ = [
    "MAX_FILES",
    "MAX_BYTES",
    "Change",
    "RecordPlan",
    "Snapshot",
    "alpha_names",
    "changes",
    "plan_records",
    "snapshot",
]

#: A snapshot holds at most this many alpha files ...
MAX_FILES = 500
#: ... and at most this many bytes of their text.
MAX_BYTES = 4 * 1024 * 1024
#: The queued records one turn may get; the later ones are skipped.
MAX_ALPHAS_PER_TURN = 3

OVER_BOUNDS = "the alphas folder is over 500 files or 4 MiB"
NOT_PARSED = "the file does not parse"
REMOVED = "removed"
TOO_MANY = "more than 3 alphas in one turn"


@dataclass(frozen=True)
class Snapshot:
    """File name -> (sha256 hex, text) of the alpha files of one folder."""

    files: dict[str, tuple[str, str]]


@dataclass(frozen=True)
class Change:
    """One alpha file whose sha256 differs between two snapshots."""

    file: str
    change: str  # "added", "changed" or "deleted"
    before_hash: str | None
    after_hash: str | None
    before_text: str | None
    after_text: str | None


@dataclass(frozen=True)
class RecordPlan:
    """The record one alpha name of a change gets, before the turn rules apply."""

    file: str
    alpha: str
    change: str
    before_hash: str | None
    after_hash: str | None
    state: str  # "queued", "skipped" or "failed"
    reason: str | None
    has_before: bool


def _alpha_files(alphas_dir: Path) -> list[Path]:
    if not alphas_dir.is_dir():
        return []
    return sorted(
        p for p in alphas_dir.glob("*.py") if not p.name.startswith("_") and p.is_file()
    )


def snapshot(alphas_dir: Path) -> Snapshot | None:
    """The alpha files of ``alphas_dir``; ``None`` above :data:`MAX_FILES` or
    :data:`MAX_BYTES`. An unreadable file counts as empty text."""
    paths = _alpha_files(alphas_dir)
    if len(paths) > MAX_FILES:
        return None
    files: dict[str, tuple[str, str]] = {}
    total = 0
    for path in paths:
        try:
            raw = path.read_bytes()
        except OSError:
            raw = b""
        total += len(raw)
        if total > MAX_BYTES:
            return None
        files[path.name] = (hashlib.sha256(raw).hexdigest(), raw.decode("utf-8", "replace"))
    return Snapshot(files)


def changes(before: Snapshot, after: Snapshot) -> list[Change]:
    """The files added, changed or deleted between ``before`` and ``after``, by file name."""
    out: list[Change] = []
    for name in sorted(set(before.files) | set(after.files)):
        old = before.files.get(name)
        new = after.files.get(name)
        if old is not None and new is not None and old[0] == new[0]:
            continue
        kind = "added" if old is None else "deleted" if new is None else "changed"
        out.append(
            Change(
                file=name,
                change=kind,
                before_hash=old[0] if old else None,
                after_hash=new[0] if new else None,
                before_text=old[1] if old else None,
                after_text=new[1] if new else None,
            )
        )
    return out


def _is_register_alpha(deco: ast.expr) -> bool:
    target = deco.func if isinstance(deco, ast.Call) else deco
    return (isinstance(target, ast.Name) and target.id == "register_alpha") or (
        isinstance(target, ast.Attribute) and target.attr == "register_alpha"
    )


def _decorated_name(fn: ast.FunctionDef, deco: ast.expr) -> str:
    if isinstance(deco, ast.Call):
        given = [*deco.args[:1], *(k.value for k in deco.keywords if k.arg == "name")]
        for value in given:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                return value.value
    return fn.name


def alpha_names(text: str) -> list[str] | None:
    """The names the ``register_alpha`` decorators of ``text`` give, in file order and
    without repeats; ``None`` when ``text`` does not parse. The text is never run."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return None
    names: list[str] = []
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef):
            continue
        for deco in node.decorator_list:
            if _is_register_alpha(deco):
                name = _decorated_name(node, deco)
                if name not in names:
                    names.append(name)
    return names


def plan_records(found: list[Change]) -> list[RecordPlan]:
    """Apply "Records of a change" (Spec 29 section 9.2): one record per alpha name, ordered
    by file then name; at most :data:`MAX_ALPHAS_PER_TURN` stay ``queued``."""
    out: list[RecordPlan] = []
    queued = 0
    for ch in found:
        old_names = alpha_names(ch.before_text) if ch.before_text is not None else []
        old_set = set(old_names or [])
        if ch.after_text is None:
            for name in sorted(old_set) or ["*"]:
                out.append(_plan(ch, name, "skipped", REMOVED, name in old_set))
            continue
        new_names = alpha_names(ch.after_text)
        if new_names is None:
            out.append(_plan(ch, "*", "failed", NOT_PARSED, False))
            continue
        for name in sorted(set(new_names) | old_set):
            if name not in new_names:
                out.append(_plan(ch, name, "skipped", REMOVED, True))
            elif queued >= MAX_ALPHAS_PER_TURN:
                out.append(_plan(ch, name, "skipped", TOO_MANY, name in old_set))
            else:
                queued += 1
                out.append(_plan(ch, name, "queued", None, name in old_set))
    return out


def _plan(ch: Change, alpha: str, state: str, reason: str | None, has_before: bool) -> RecordPlan:
    return RecordPlan(
        file=ch.file,
        alpha=alpha,
        change=ch.change,
        before_hash=ch.before_hash,
        after_hash=ch.after_hash,
        state=state,
        reason=reason,
        has_before=has_before,
    )
