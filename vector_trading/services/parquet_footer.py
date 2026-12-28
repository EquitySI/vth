"""The column statistics in the footer of a Parquet file, for ``data inspect`` (Spec 14, section 6).

Part of :mod:`vector_trading.services.data_read`, in a file of its own for the size limit.
"""

from __future__ import annotations

from contextlib import nullcontext
from pathlib import Path
from typing import Any, BinaryIO

#: A footer larger than this is not read here.
_FOOTER_LIMIT = 64 << 20


def _footer(file: Path | BinaryIO) -> dict[str, list[tuple[Any, ...]]]:
    """Per top-level column, ``(null count, least, greatest, physical type)`` of each row group
    as the footer of ``file`` states them (the least and greatest as stored bytes); empty when
    the footer cannot be read here, and the caller then reads the columns."""
    try:
        with file.open("rb") if isinstance(file, Path) else nullcontext(file) as handle:
            handle.seek(-8, 2)
            tail = handle.read(8)
            size = int.from_bytes(tail[:4], "little")
            if tail[4:] != b"PAR1" or not 0 < size <= _FOOTER_LIMIT:
                return {}  # not Parquet, an encrypted footer, or too large
            handle.seek(-8 - size, 2)
            meta = _Compact(handle.read(size)).struct(0)
        found: dict[str, list[tuple[Any, ...]]] = {}
        for group in meta.get(4, []):
            for chunk in group.get(1, []):
                column = chunk.get(3, {})
                path = column.get(3, [])
                if len(path) != 1:
                    continue  # a leaf of a nested column: that column is read
                stats = column.get(12, {})
                least, greatest = stats.get(6, stats.get(2)), stats.get(5, stats.get(1))
                row = (stats.get(3), least, greatest, column.get(1))
                found.setdefault(path[0].decode(), []).append(row)
        return found
    except (OSError, ValueError, IndexError, AttributeError, TypeError, RecursionError):
        return {}


class _Compact:
    """The Thrift compact protocol, as much as a Parquet footer needs: a struct reads as a dict
    of field id to value, a list as a list, a map as a list of pairs. Every size is checked
    against the bytes left, and nesting is bounded."""

    def __init__(self, raw: bytes) -> None:
        self.raw = raw
        self.at = 0

    def byte(self) -> int:
        value = self.raw[self.at]
        self.at += 1
        return value

    def varint(self) -> int:
        value = shift = 0
        while True:
            part = self.byte()
            value |= (part & 0x7F) << shift
            if part < 0x80:
                return value
            shift += 7
            if shift > 63:
                raise ValueError("a varint longer than 64 bits")

    def zigzag(self) -> int:
        value = self.varint()
        return (value >> 1) ^ -(value & 1)

    def take(self, size: int) -> bytes:
        if self.at + size > len(self.raw):
            raise ValueError("a field runs past the footer")
        self.at += size
        return self.raw[self.at - size : self.at]

    def count(self, size: int) -> int:
        if size > len(self.raw) - self.at:  # each element takes a byte at least
            raise ValueError("more elements than bytes")
        return size

    def struct(self, depth: int) -> dict[int, Any]:
        fields: dict[int, Any] = {}
        field = 0
        while (head := self.byte()) != 0:
            field = field + (head >> 4) if head >> 4 else self.zigzag()
            fields[field] = self.value(head & 0x0F, depth, in_struct=True)
        return fields

    def value(self, kind: int, depth: int, in_struct: bool = False) -> Any:
        if depth > 16:
            raise ValueError("nested too deep")
        if kind in (1, 2):  # a boolean: the type itself in a struct, a byte in a list
            return kind == 1 if in_struct else self.byte() == 1
        if kind == 3:
            return self.byte()
        if kind in (4, 5, 6):
            return self.zigzag()
        if kind == 7:
            return self.take(8)
        if kind == 8:
            return self.take(self.varint())
        if kind in (9, 10):
            head = self.byte()
            size = self.count(self.varint() if head >> 4 == 15 else head >> 4)
            return [self.value(head & 0x0F, depth + 1) for _ in range(size)]
        if kind == 11:
            size = self.count(self.varint())
            kinds = self.byte() if size else 0
            return [
                (self.value(kinds >> 4, depth + 1), self.value(kinds & 0x0F, depth + 1))
                for _ in range(size)
            ]
        if kind == 12:
            return self.struct(depth + 1)
        raise ValueError(f"unknown compact type {kind}")
