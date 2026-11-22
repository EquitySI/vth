"""Autocomplete, hover and signature help for the alpha editor (Spec 26 section 8).

Sources: Jedi over the buffer (with the generated ``ta`` stub and ``_core.pyi``), the Rust
operator registry (rich ``ta.`` items with snippets), dataset columns inside ``df["..."]`` and
the alpha parameter model. The buffer is analysed whole; alpha files are small.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from typing import Any

import jedi

from vector_trading import ta
from vector_trading.services import catalog
from vector_trading.services.settings import Settings

log = logging.getLogger("vector_trading.completion")
#: Jedi has one compiled subprocess per environment and its results are lazy: reading an item's
#: name, type or description can still send a request over the same pipe. Every Jedi call,
#: including reading its results, therefore happens while this lock is held.
_JEDI_LOCK = threading.Lock()
#: The start-up warm-up gives up when a request already owns the lock for this long.
_JEDI_WARMUP_TIMEOUT_S = 5.0
_JEDI_WARMUP_SOURCE = "import vector_trading\nvector_trading."
_JEDI_WARMUP_LINE = 2
_JEDI_WARMUP_COLUMN = 15
_COLUMN = re.compile(r"""\bdf\s*\[\s*(["'])(\w*)$""")
_TA_ATTR = re.compile(r"\bta\.(\w*)$")
_REGISTER = re.compile(r"@register_alpha\([^)]*$")
_DEF = re.compile(r"^(\s*def\s+\w+\(\s*)df(\s*[,)])", re.MULTILINE)
_PRELUDE = "from vector_trading import DataFrame as _VtDataFrame\n"

_KIND = {
    "function": "function",
    "module": "module",
    "class": "class",
    "instance": "variable",
    "param": "variable",
    "keyword": "keyword",
    "statement": "variable",
    "property": "property",
    "path": "file",
}


def _operator_items(prefix: str) -> list[dict[str, Any]]:
    items = []
    for spec in ta.list_operators():
        name = spec["name"]
        if not name.startswith(prefix):
            continue
        stops = []
        for i, inp in enumerate(spec.get("inputs", []), 1):
            stops.append(f"${{{i}:{inp}}}")
        n = len(stops)
        for p in spec.get("params", []):
            if p["required"]:
                n += 1
                stops.append(f"{p['name']}=${{{n}:{p['name']}}}")
            elif spec["params"].index(p) < 1:
                n += 1
                stops.append(f"{p['name']}=${{{n}:{p['default']!r}}}")
        outputs = ", ".join(spec["outputs"])
        items.append(
            {
                "label": name,
                "kind": "function",
                "detail": f"{spec['kind']} | {spec['memory']} | tier {spec['tier']} -> {outputs}",
                "documentation": spec.get("doc") or spec.get("summary") or "",
                "insert_text": f"{name}({', '.join(stops)})",
                "insert_text_format": "snippet",
                "sort_text": f"0{spec['tier']}{name}",
                "deprecated": False,
            }
        )
    return items


def _prepare(source: str, line: int, column: int) -> tuple[str, int, int]:
    """Annotate an untyped ``df`` parameter so Jedi knows it is a DataFrame. A prelude line is
    added, so lines move by one; the ``def`` line itself is not rewritten when the cursor is on it."""
    lines = source.split("\n")
    target = lines[line - 1] if 0 < line <= len(lines) else ""
    if _DEF.search(source) and not _DEF.match(target):
        source = _DEF.sub(r"\1df: _VtDataFrame\2", source)
    return _PRELUDE + source, line + 1, column


def _completion_items(prepared: str, line: int, column: int) -> list[dict[str, Any]]:
    """Complete one prepared buffer and read every lazy Jedi attribute.

    The caller holds :data:`_JEDI_LOCK`; Jedi may talk to its compiled subprocess while a
    completion item's attributes are read, so materialising the items is part of the locked
    section.
    """
    completions = jedi.Script(prepared).complete(line, column)
    items = []
    for c in completions[:200]:
        if c.name.startswith("_") and not c.name.startswith("__"):
            continue
        items.append(
            {
                "label": c.name,
                "kind": _KIND.get(c.type, "text"),
                "detail": c.description or c.type,
                "documentation": "",
                "insert_text": c.name,
                "insert_text_format": "plain",
                "sort_text": f"1{c.name}",
                "deprecated": False,
            }
        )
    return items


def _jedi_items(
    source: str, line: int, column: int, budget_ms: int
) -> tuple[list[dict[str, Any]], bool]:
    started = time.monotonic()
    try:
        prepared, ln, col = _prepare(source, line, column)
        with _JEDI_LOCK:
            items = _completion_items(prepared, ln, col)
    except Exception:
        log.exception("jedi completion failed")
        return [], True
    return items, (time.monotonic() - started) * 1000 > budget_ms


def warm_up() -> None:
    """Pay the first Jedi call off the request path (called in a start-up thread).

    The lock is acquired with a short timeout so a request that is already running is never
    blocked by the warm-up. Once the warm-up owns the lock, a concurrent request waits for it
    and then reuses the caches it filled.
    """
    try:
        prepared, line, column = _prepare(
            _JEDI_WARMUP_SOURCE, _JEDI_WARMUP_LINE, _JEDI_WARMUP_COLUMN
        )
        if not _JEDI_LOCK.acquire(timeout=_JEDI_WARMUP_TIMEOUT_S):
            log.debug("jedi warm-up skipped: a completion is already running")
            return
        try:
            _completion_items(prepared, line, column)
        finally:
            _JEDI_LOCK.release()
    except Exception:
        log.exception("jedi warm-up failed")


def complete(
    settings: Settings, source: str, line: int, column: int, dataset: str | None = None
) -> dict[str, Any]:
    """Completion items at (line, column): 1-based line, 0-based column."""
    started = time.monotonic()
    lines = source.split("\n")
    before = lines[line - 1][:column] if 0 < line <= len(lines) else ""
    items: list[dict[str, Any]] = []
    incomplete = False

    match = _COLUMN.search(before)
    if match and dataset:
        try:
            for col in catalog.columns(settings, dataset):
                if col["name"].startswith(match.group(2)):
                    items.append(
                        {
                            "label": col["name"],
                            "kind": "field",
                            "detail": col["dtype"],
                            "documentation": f"Column of dataset '{dataset}'.",
                            "insert_text": col["name"],
                            "insert_text_format": "plain",
                            "sort_text": f"0{col['name']}",
                            "deprecated": False,
                        }
                    )
        except Exception:
            incomplete = True
        return _response(items, incomplete, started)

    ta_match = _TA_ATTR.search(before)
    if ta_match:
        return _response(_operator_items(ta_match.group(1)), False, started)

    if _REGISTER.search(before):
        for key, doc in (
            ("name", "The alpha's registered name."),
            ("description", "One line shown in the alpha list."),
        ):
            items.append(
                {
                    "label": key,
                    "kind": "property",
                    "detail": "str",
                    "documentation": doc,
                    "insert_text": f"{key}=",
                    "insert_text_format": "plain",
                    "sort_text": "0" + key,
                    "deprecated": False,
                }
            )
        return _response(items, False, started)

    items, incomplete = _jedi_items(source, line, column, 300)
    return _response(items, incomplete, started)


def _response(items: list[dict[str, Any]], incomplete: bool, started: float) -> dict[str, Any]:
    return {
        "items": items,
        "incomplete": incomplete,
        "elapsed_ms": int((time.monotonic() - started) * 1000),
    }


def hover(source: str, line: int, column: int) -> dict[str, Any]:
    """Documentation for the name under the cursor."""
    lines = source.split("\n")
    text = lines[line - 1] if 0 < line <= len(lines) else ""
    for m in re.finditer(r"\bta\.(\w+)", text):
        if m.start() <= column <= m.end():
            spec = next((s for s in ta.list_operators() if s["name"] == m.group(1)), None)
            if spec:
                params = ", ".join(
                    [*spec.get("inputs", [])]
                    + [
                        p["name"] + ("" if p["required"] else f"={p['default']!r}")
                        for p in spec.get("params", [])
                    ]
                )
                return {
                    "contents": f"```python\nta.{spec['name']}({params})\n```\n\n{spec.get('doc') or spec.get('summary')}\n\n"
                    f"*{spec['kind']} · memory {spec['memory']} · tier {spec['tier']} · returns {', '.join(spec['outputs'])}*"
                }
    try:
        prepared, ln, col = _prepare(source, line, column)
        with _JEDI_LOCK:
            names = jedi.Script(prepared).help(ln, col)
            if not names:
                return {"contents": ""}
            description = names[0].description
            doc = names[0].docstring(raw=True)
    except Exception:
        return {"contents": ""}
    return {"contents": f"```python\n{description}\n```\n\n{doc}".strip()}


def signature(source: str, line: int, column: int) -> dict[str, Any]:
    """Signature help for the call around the cursor."""
    try:
        prepared, ln, col = _prepare(source, line, column)
        with _JEDI_LOCK:
            sigs = jedi.Script(prepared).get_signatures(ln, col)
            signatures = [
                {
                    "label": s.to_string(),
                    "documentation": "",
                    "parameters": [p.to_string() for p in s.params],
                }
                for s in sigs
            ]
            active_parameter = (sigs[0].index or 0) if sigs else 0
    except Exception:
        return {"signatures": [], "active_parameter": 0}
    return {"signatures": signatures, "active_parameter": active_parameter}
