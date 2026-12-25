"""No compiled code is built or installed (Spec 37 section 7.4, CCR-37-20).

The rule is the checker's ``PY-ONLY`` (``extensions.scan.compiled_findings``). ``refuse_compiled``
applies it to the names of a source's files and to its ``pyproject.toml`` before pip runs, for a
folder, a git URL and the catalog. ``stage_problem`` is the second line, on what pip built: a wheel
for a platform, or a staged file the rule names, is not installed.
"""

from __future__ import annotations

import os
from collections.abc import Iterable
from pathlib import Path
from typing import Final

from vector_trading.errors import ConfigError

__all__ = ["PURE_TAG", "folder_names", "refuse_compiled", "stage_problem"]

#: The one tag of a wheel that holds Python alone.
PURE_TAG: Final = "py3-none-any"
_SHOWN: Final = 300
#: The files a refusal names.
_NAMED: Final = 3


def folder_names(folder: Path) -> list[str]:
    """Every file under ``folder``, relative to it and ``/`` separated, sorted. A link is a name,
    whatever it points to, and is not followed. ``.git`` is left out: it holds no source."""
    names: list[str] = []
    for where, folders, files in os.walk(folder):
        here = Path(where)
        links = [name for name in folders if (here / name).is_symlink()]
        folders[:] = [name for name in folders if name != ".git"]
        names += [(here / name).relative_to(folder).as_posix() for name in (*files, *links)]
    return sorted(names)


def _found(names: Iterable[str], pyproject: str) -> str | None:
    """The first findings of ``PY-ONLY`` and how many more there are; ``None`` without one."""
    from vector_trading.extensions.scan import compiled_findings
    from vector_trading.services.plugin_sources import _clean

    files = dict.fromkeys(names, b"")
    files["pyproject.toml"] = pyproject.encode("utf-8", "replace")
    found = compiled_findings(files)
    if not found:
        return None
    shown = " ".join(_clean(f"{item.path} {item.message}", _SHOWN) for item in found[:_NAMED])
    return shown + (f" (and {len(found) - _NAMED} more)" if len(found) > _NAMED else "")


def refuse_compiled(source: str, names: Iterable[str], pyproject: str) -> None:
    """``ConfigError`` when ``source``, whose package folder holds the files ``names`` and the
    ``pyproject.toml`` text ``pyproject``, holds or builds compiled code."""
    found = _found(names, pyproject)
    if found is not None:
        raise ConfigError(f"{source} holds compiled code, and vth installs only Python: {found}")


def stage_problem(stage: Path) -> str | None:
    """Why the stage ``stage`` (``pip install --target``) is not Python alone, or ``None``: a
    ``WHEEL`` file with another tag than ``py3-none-any``, or a compiled file. pip writes the
    ``WHEEL`` file of every package it installs; a stage without one is judged by its files."""
    from vector_trading.services.plugin_sources import _clean

    for wheel in sorted(stage.glob("*.dist-info/WHEEL")):
        fields = [line.partition(":") for line in wheel.read_text("utf-8", "replace").splitlines()]
        tags = [value.strip() for key, _, value in fields if key.strip().lower() == "tag"]
        if set(tags) != {PURE_TAG}:
            shown = _clean(", ".join(tags), _SHOWN) or "no tag"
            return (
                f"the staged wheel is built for {shown}, not {PURE_TAG}: vth installs only Python"
            )
    found = _found(folder_names(stage), "")
    return None if found is None else f"the staged build holds compiled code: {found}"
