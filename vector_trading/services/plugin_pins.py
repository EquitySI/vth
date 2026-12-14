"""The pins of plugin packages: ``~/.vector-trading/plugins/pins.json`` (Spec 37 section 3).

One file for both kinds, ``{"schema": "vt.plugins.pins.v1", "python": {<id>: <version>},
"js": {}}``. A pinned package is never moved by ``vth plugins update`` without ``--version``; an
install or update that names a version moves the pin with it. Nothing runs by itself: a pin is
written only by ``pin``, ``unpin`` and a typed change. The JS store keeps its pin in its own
``current.json`` (``plugin_js_versions``), so the ``js`` table is read here and written by no one
yet. A file that cannot be read is no pins; the writer replaces it whole, through a scratch file.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Final, Literal

__all__ = ["PINS_SCHEMA", "pin", "pinned", "pins_path", "unpin"]

PINS_SCHEMA: Final = "vt.plugins.pins.v1"
Kind = Literal["python", "js"]
_KINDS: Final = ("python", "js")
#: A key: a package id (``kimnt93.ppo``), a distribution name or a JS id (``owner/name``).
_KEY = re.compile(r"[a-z0-9][a-z0-9./-]{0,120}")
_VERSION = re.compile(r"[0-9A-Za-z.+-]{1,64}")


def pins_path() -> Path:
    return Path.home() / ".vector-trading" / "plugins" / "pins.json"


def _read() -> dict[str, dict[str, str]]:
    try:
        document: Any = json.loads(pins_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        document = {}
    tables: dict[str, dict[str, str]] = {kind: {} for kind in _KINDS}
    if not isinstance(document, dict) or document.get("schema") != PINS_SCHEMA:
        return tables
    for kind in _KINDS:
        table = document.get(kind)
        if not isinstance(table, dict):
            continue
        tables[kind] = {
            key: value
            for key, value in table.items()
            if isinstance(key, str)
            and _KEY.fullmatch(key)
            and isinstance(value, str)
            and _VERSION.fullmatch(value)
        }
    return tables


def _write(tables: dict[str, dict[str, str]]) -> None:
    path = pins_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    document = {
        "schema": PINS_SCHEMA,
        **{kind: dict(sorted(tables[kind].items())) for kind in _KINDS},
    }
    scratch = path.with_name(f".{path.name}.tmp")
    scratch.write_text(json.dumps(document, indent=1) + "\n", encoding="utf-8")
    os.replace(scratch, path)


def _check(kind: str, key: str) -> None:
    if kind not in _KINDS or not _KEY.fullmatch(key):
        raise ValueError(f"not a pin key: {kind} {key[:60]!r}")


def pinned(kind: Kind, key: str) -> str | None:
    """The version ``key`` is pinned at, or ``None``."""
    _check(kind, key)
    return _read()[kind].get(key)


def pin(kind: Kind, key: str, version: str) -> bool:
    """Pin ``key`` at ``version``; ``False`` when it already was."""
    _check(kind, key)
    if not _VERSION.fullmatch(version):
        raise ValueError(f"not a version: {version[:60]!r}")
    tables = _read()
    if tables[kind].get(key) == version:
        return False
    tables[kind][key] = version
    _write(tables)
    return True


def unpin(kind: Kind, key: str) -> bool:
    """Take the pin off ``key``; ``False`` when it had none."""
    _check(kind, key)
    tables = _read()
    if tables[kind].pop(key, None) is None:
        return False
    _write(tables)
    return True
