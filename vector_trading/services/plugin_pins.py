"""The pins of plugin packages: ``~/.vector-trading/plugins/pins.json`` (Spec 37 section 3).

One file with a table per code kind, ``{"schema": "vt.plugins.pins.v2", "connector": {<id>:
<version>}, "dataset": {}, "execution": {}, "page": {}, "harness": {}}``. A pinned package is never
moved by ``vth plugins update`` without ``--version``; an install or update that names a version
moves the pin with it. Nothing runs by itself: a pin is written only by ``pin``, ``unpin``, a typed
change and ``vth plugins migrate``. An id is unique across the tables, so ``pinned`` and ``unpin``
take the id alone. The JS store keeps its pin in its own ``current.json`` (``plugin_js_versions``),
so the ``page`` table is read here and written by no one yet.

A ``vt.plugins.pins.v1`` file (``{"python": {}, "js": {}}``) is still read: its ``js`` table is
the ``page`` table, and its ``python`` table is read by ``pinned`` and ``unpin`` until ``vth
plugins migrate`` sorts it into the kind tables (``upgrade``). The first write of a v1 file keeps
the ``python`` rows it could not sort under ``python``. A file that cannot be read is no pins;
the writer replaces it whole, through a scratch file.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any, Final, Literal

__all__ = [
    "PINS_SCHEMA",
    "PINS_SCHEMA_V1",
    "Kind",
    "pin",
    "pinned",
    "pins_path",
    "unpin",
    "upgrade",
]

PINS_SCHEMA: Final = "vt.plugins.pins.v2"
PINS_SCHEMA_V1: Final = "vt.plugins.pins.v1"
Kind = Literal["connector", "dataset", "execution", "page", "harness"]
_KINDS: Final = ("connector", "dataset", "execution", "page", "harness")
#: The v1 table of Python packages, whose rows carry no kind.
_UNSORTED: Final = "python"
#: A key: a package id (``kimnt93.ppo``), a distribution name or a JS id (``owner/name``).
_KEY = re.compile(r"[a-z0-9][a-z0-9./-]{0,120}")
_VERSION = re.compile(r"[0-9A-Za-z.+-]{1,64}")

Tables = dict[str, dict[str, str]]


def pins_path() -> Path:
    return Path.home() / ".vector-trading" / "plugins" / "pins.json"


def _rows(table: object) -> dict[str, str]:
    if not isinstance(table, dict):
        return {}
    return {
        key: value
        for key, value in table.items()
        if isinstance(key, str)
        and _KEY.fullmatch(key)
        and isinstance(value, str)
        and _VERSION.fullmatch(value)
    }


def _read() -> tuple[str | None, Tables]:
    """The schema of the file and its tables: the six kinds plus ``python`` (v1 rows)."""
    try:
        document: Any = json.loads(pins_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        document = {}
    tables: Tables = {kind: {} for kind in (*_KINDS, _UNSORTED)}
    schema = document.get("schema") if isinstance(document, dict) else None
    if schema == PINS_SCHEMA:
        for kind in (*_KINDS, _UNSORTED):
            tables[kind] = _rows(document.get(kind))
    elif schema == PINS_SCHEMA_V1:
        tables[_UNSORTED] = _rows(document.get("python"))
        tables["page"] = _rows(document.get("js"))
    else:
        schema = None
    return schema, tables


def _write(tables: Tables) -> None:
    path = pins_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    document: dict[str, Any] = {
        "schema": PINS_SCHEMA,
        **{kind: dict(sorted(tables[kind].items())) for kind in _KINDS},
    }
    if tables[_UNSORTED]:
        document[_UNSORTED] = dict(sorted(tables[_UNSORTED].items()))
    scratch = path.with_name(f".{path.name}.tmp")
    scratch.write_text(json.dumps(document, indent=1) + "\n", encoding="utf-8")
    os.replace(scratch, path)


def _check_key(key: str) -> None:
    if not _KEY.fullmatch(key):
        raise ValueError(f"not a pin key: {key[:60]!r}")


def _same(key: str) -> tuple[str, ...]:
    """``key`` and the ids that plugin had before, by the local copy of the catalog: a pin under a
    former id counts for the current one (Spec 41 section 8.6)."""
    from vector_trading.services.plugin_sources import lookup

    line = next((line for line in lookup.lines() if line.id == key), None)
    if line is None:
        return (key,)
    before = key.removesuffix(line.name)
    return (key, *(before + name for name in line.former))


def pinned(key: str) -> str | None:
    """The version ``key`` is pinned at, in any table, or ``None``."""
    _check_key(key)
    _schema, tables = _read()
    if not any(tables.values()):
        return None
    keys = _same(key)
    return next((table[k] for k in keys for table in tables.values() if k in table), None)


def pin(kind: str, key: str, version: str) -> bool:
    """Pin ``key`` of ``kind`` at ``version``; ``False`` when it already was."""
    _check_key(key)
    if kind not in _KINDS:
        raise ValueError(f"not a pin kind: {str(kind)[:40]!r}")
    if not _VERSION.fullmatch(version):
        raise ValueError(f"not a version: {version[:60]!r}")
    _schema, tables = _read()
    if tables[kind].get(key) == version and all(
        key not in table for name, table in tables.items() if name != kind
    ):
        return False
    for same in _same(key):
        for table in tables.values():
            table.pop(same, None)
    tables[kind][key] = version
    _write(tables)
    return True


def unpin(key: str) -> bool:
    """Take the pin off ``key``; ``False`` when it had none."""
    _check_key(key)
    _schema, tables = _read()
    keys = _same(key) if any(tables.values()) else ()
    found = [table.pop(k) for k in keys for table in tables.values() if k in table]
    if not found:
        return False
    _write(tables)
    return True


def upgrade(kind_of: Callable[[str], Kind | None]) -> tuple[bool, list[str], list[str]]:
    """Write the file as v2, sorting each v1 ``python`` row into the table ``kind_of`` names.

    Returns whether the file changed, the ids sorted and the ids ``kind_of`` could not place
    (``None``): those stay in the ``python`` table, still read by ``pinned`` and ``unpin``. A
    missing file, or a v2 file none of whose ``python`` rows can be placed, is left as it is, so
    a second run changes nothing.
    """
    schema, tables = _read()
    if schema is None or (schema == PINS_SCHEMA and not tables[_UNSORTED]):
        return False, [], []
    sorted_ids: list[str] = []
    left: list[str] = []
    for key, version in sorted(tables[_UNSORTED].items()):
        kind = kind_of(key)
        if kind is None or kind not in _KINDS:
            left.append(key)
            continue
        tables[kind].setdefault(key, version)
        sorted_ids.append(key)
    if schema == PINS_SCHEMA and not sorted_ids:
        return False, [], left
    tables[_UNSORTED] = {key: tables[_UNSORTED][key] for key in left}
    _write(tables)
    return True, sorted_ids, left
