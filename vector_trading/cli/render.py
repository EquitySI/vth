"""Plain-text rendering for command results (Spec 28 section 2).

Text means aligned tables and ``key  value`` blocks: no colour codes, no Markdown, no box
drawing. Every function returns a string; only the runner writes to a stream.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

#: A column: the key in each row, its header, and ``"r"`` to right-align numbers.
Column = tuple[str, str, str]


def cell(value: Any) -> str:
    """One value as table text: ``-`` for none, three significant decimals for floats."""
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return "-"
        if value == int(value) and abs(value) < 1e15:
            return cell(int(value))
        if value != 0 and abs(value) < 0.001:
            return f"{value:.2e}"
        return f"{value:,.4f}".rstrip("0").rstrip(".") if abs(value) < 1000 else f"{value:,.2f}"
    if isinstance(value, int):
        return f"{value:,}" if abs(value) >= 10_000 else str(value)
    if isinstance(value, list | tuple):
        return ", ".join(cell(v) for v in value)
    if isinstance(value, dict):
        return ", ".join(f"{k}={cell(v)}" for k, v in value.items())
    return str(value).replace("\n", " ")


def pct(value: float | None, digits: int = 2, signed: bool = True) -> str:
    """A fraction as a percentage (``0.1234`` -> ``+12.34%``)."""
    if value is None or math.isnan(value) or math.isinf(value):
        return "-"
    return f"{value * 100:+.{digits}f}%" if signed else f"{value * 100:.{digits}f}%"


def money(value: float | None, digits: int = 2) -> str:
    """An amount with thousands separators."""
    if value is None or math.isnan(value) or math.isinf(value):
        return "-"
    return f"{value:,.{digits}f}"


def table(rows: Sequence[Mapping[str, Any]], columns: Sequence[Column], gap: int = 2) -> str:
    """Rows as an aligned table with a header line. An empty list gives ``(none)``."""
    if not rows:
        return "(none)"
    cells = [[cell(row.get(key)) for key, _, _ in columns] for row in rows]
    widths = [
        max(len(header), *(len(line[i]) for line in cells))
        for i, (_, header, _) in enumerate(columns)
    ]

    def line(values: Iterable[str]) -> str:
        parts = []
        for (_, _, align), width, text in zip(columns, widths, values, strict=True):
            parts.append(text.rjust(width) if align == "r" else text.ljust(width))
        return (" " * gap).join(parts).rstrip()

    header = line(h for _, h, _ in columns)
    return "\n".join([header, *(line(c) for c in cells)])


def record(pairs: Sequence[tuple[str, Any]], indent: int = 0) -> str:
    """A ``key  value`` block with the values aligned."""
    if not pairs:
        return ""
    width = max(len(key) for key, _ in pairs)
    pad = " " * indent
    return "\n".join(f"{pad}{key.ljust(width)}  {cell(value)}" for key, value in pairs)


def section(title: str, body: str) -> str:
    """A titled block: the title, then the body, with a blank line after."""
    return f"{title}\n{body}\n" if body else f"{title}\n"


def warning(message: str) -> str:
    """A warning line for the end of a result."""
    return f"Warning: {message}"


def join(*blocks: str) -> str:
    """Blocks separated by one blank line; empty blocks are dropped."""
    return "\n\n".join(b.rstrip("\n") for b in blocks if b and b.strip())


def pairs_of(data: Mapping[str, Any], keys: Sequence[str] | None = None) -> list[tuple[str, Any]]:
    """The scalar entries of a mapping as ``(key, value)`` pairs, in ``keys`` order if given."""
    chosen = keys if keys is not None else list(data)
    return [(k, data[k]) for k in chosen if k in data and not isinstance(data[k], dict | list)]


def generic(data: Any) -> str:
    """A readable form of any JSON-like value, for commands without a dedicated renderer."""
    if isinstance(data, Mapping):
        scalars = [(k, v) for k, v in data.items() if not isinstance(v, dict | list)]
        blocks = [record(scalars)]
        for key, value in data.items():
            if isinstance(value, list) and value and all(isinstance(r, Mapping) for r in value):
                columns = [(k, k, "l") for k in value[0]]
                blocks.append(f"{key}\n{table(value, columns)}")
            elif isinstance(value, list):
                blocks.append(f"{key}\n" + "\n".join(f"  {cell(v)}" for v in value))
            elif isinstance(value, dict):
                blocks.append(f"{key}\n{record(list(value.items()), indent=2)}")
        return join(*blocks)
    if isinstance(data, list):
        if data and all(isinstance(r, Mapping) for r in data):
            return table(data, [(k, k, "l") for k in data[0]])
        return "\n".join(cell(v) for v in data)
    return cell(data)
