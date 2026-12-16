"""The view of a worker plugin, ``vth.view.v1`` (Spec 41 section 8.8).

A worker plugin has no document: it sends the host a tree with ``vth.view.render(tree)`` and the
host draws it with its own components. ``vth-view.schema.json`` in this folder is the one source of
truth for that tree. This module interprets it, as ``web/src/plugins/viewSchema.ts`` does for the
host page, and a shared corpus of trees keeps the two in agreement (``tests/python/
test_view_schema.py`` and ``web/src/plugins/viewSchema.test.ts``).

The interpreter reads the keywords the file uses: ``$ref``, ``type``, ``const``, ``enum``,
``properties``, ``required``, ``additionalProperties``, ``propertyNames``, ``items``, ``minItems``,
``maxItems``, ``maxLength``, ``pattern``, ``format`` (``date-time``), ``minimum``, ``maximum``,
``exclusiveMinimum``, ``allOf`` and ``if``/``then``, and the ``x-vth-*`` rules the file explains in
its ``description``. Pure: no disk after the schema is read once, no network, no clock.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from functools import cache
from importlib import resources
from typing import Any, Final, cast

__all__ = [
    "MAX_ISSUES",
    "VIEW_SCHEMA",
    "ViewIssue",
    "is_url_key",
    "load_view_schema",
    "validate_view",
    "view_caps",
]

#: The ``title`` of the schema: the name of the view contract.
VIEW_SCHEMA: Final = "vth.view.v1"
#: The validator stops collecting after this many issues.
MAX_ISSUES: Final = 50

_ISO_DAYS = (31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
_CAMEL = re.compile(r"([a-z0-9])([A-Z])")
_NOT_WORD = re.compile(r"[^a-z0-9]+")


@dataclass(frozen=True)
class ViewIssue:
    """One broken rule: ``rule`` names it, ``path`` is a JSON pointer into the tree (``/`` is the
    root), ``message`` says it in words. Every issue is an ``INVALID`` answer."""

    rule: str
    path: str
    message: str
    code: str = "INVALID"


@cache
def load_view_schema() -> dict[str, Any]:
    """The JSON Schema of ``vth.view.v1``, as shipped."""
    text = resources.files("vector_trading.extensions").joinpath("vth-view.schema.json")
    return cast(dict[str, Any], json.loads(text.read_text(encoding="utf-8")))


def view_caps() -> dict[str, int]:
    """``x-vth-caps`` of the schema: depth, nodes, string, points, series, options, rows,
    columns, tabs, zones and bytes."""
    return dict(load_view_schema()["x-vth-caps"])


def _ascii_lower(text: str) -> str:
    return "".join(chr(ord(c) + 32) if "A" <= c <= "Z" else c for c in text)


def is_url_key(key: str) -> bool:
    """Whether ``key`` carries, or could carry, a URL, a style or a class: it contains one of the
    ``contains`` words of ``x-vth-url-words``, or one of its ``words`` is a word of the key
    (``imageSrc``, ``data-href``, ``formAction``)."""
    words = load_view_schema()["x-vth-url-words"]
    lower = _ascii_lower(key)
    if any(word in lower for word in words["contains"]):
        return True
    split = [w for w in _NOT_WORD.split(_ascii_lower(_CAMEL.sub(r"\1 \2", key))) if w]
    return any(word in words["words"] for word in split)


@cache
def _pattern(pattern: str) -> re.Pattern[str]:
    """A ``pattern`` of the schema read as ECMA-262 reads it: ``$`` is the end of the text, not the
    place before a last newline as in Python, and ``[0-9]`` and ``[A-Z]`` are ASCII."""
    return re.compile(re.sub(r"(?<!\\)\$$", r"\\Z", pattern), re.ASCII)


def _units(text: str) -> int:
    """The length of ``text`` in UTF-16 code units, as a browser counts it."""
    return sum(2 if ord(c) > 0xFFFF else 1 for c in text)


def _well_formed(text: str) -> bool:
    return not any(0xD800 <= ord(c) <= 0xDFFF for c in text)


def _calendar(text: str) -> bool:
    year, month, day = int(text[0:4]), int(text[5:7]), int(text[8:10])
    leap = year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)
    return day <= (_ISO_DAYS[month - 1] if month != 2 or leap else 28)


def _is_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return False
    if isinstance(value, float):
        return math.isfinite(value)
    try:
        return math.isfinite(float(value))
    except OverflowError:
        return False


def _kind(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    if _is_number(value):
        return "number"
    return "other"


def _same(a: Any, b: Any) -> bool:
    """JSON equality of two scalars: ``1`` and ``1.0`` are one number, ``true`` is not ``1``."""
    kind = _kind(a)
    return kind == _kind(b) and (kind in ("null",) or a == b)


def _has_type(value: Any, wanted: str) -> bool:
    kind = _kind(value)
    if wanted == "integer":
        return kind == "number" and float(value).is_integer()
    return kind == wanted


def _js_number(value: int | float) -> str:
    """A number as ``JSON.stringify`` writes it, for the size of a tree."""
    if abs(value) < 1e21 and float(value).is_integer():
        return str(int(value))
    text = repr(float(value))
    if "e" in text:
        mantissa, exponent = text.split("e")
        sign = "-" if exponent.startswith("-") else "+"
        text = f"{mantissa}e{sign}{exponent.lstrip('+-').lstrip('0') or '0'}"
    return text


def _json_size(value: Any) -> int:
    """The UTF-8 length of ``value`` as compact JSON, written the way a browser writes it."""
    if isinstance(value, dict):
        inner = sum(_json_size(str(k)) + 1 + _json_size(v) for k, v in value.items())
        return 2 + inner + max(len(value) - 1, 0)
    if isinstance(value, list):
        return 2 + sum(_json_size(v) for v in value) + max(len(value) - 1, 0)
    if isinstance(value, str):
        return len(json.dumps(value, ensure_ascii=False).encode("utf-8", "surrogatepass"))
    if value is None or isinstance(value, bool):
        return len(json.dumps(value))
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise TypeError("not a JSON value")
    if not _is_number(value):
        return len("null")  # what a browser writes for a number that is not finite
    return len(_js_number(value))


def _nesting(tree: Any, limit: int) -> bool:
    """Whether no list or object in ``tree`` is nested deeper than ``limit``; checked without
    recursion, before anything else walks the tree."""
    stack: list[tuple[Any, int]] = [(tree, 1)]
    while stack:
        value, level = stack.pop()
        if isinstance(value, dict | list):
            if level > limit:
                return False
            inner = value.values() if isinstance(value, dict) else value
            stack.extend((item, level + 1) for item in inner)
    return True


def _pointer(path: str, key: str | int) -> str:
    return f"{path}/{str(key).replace('~', '~0').replace('/', '~1')}"


class _Run:
    def __init__(self, schema: dict[str, Any]) -> None:
        self.schema = schema
        self.caps: dict[str, int] = schema["x-vth-caps"]
        self.controls: list[str] = schema["x-vth-controls"]
        self.issues: list[ViewIssue] = []
        self.nodes = 0
        self.control_keys: set[str] = set()

    def add(self, rule: str, path: str, message: str) -> None:
        if len(self.issues) < MAX_ISSUES:
            self.issues.append(ViewIssue(rule, path or "/", message))

    def resolve(self, schema: dict[str, Any]) -> dict[str, Any]:
        while "$ref" in schema and schema["$ref"].startswith("#/$defs/"):
            schema = self.schema["$defs"][schema["$ref"].removeprefix("#/$defs/")]
        return schema

    def keys(self, value: Any, path: str) -> None:
        """Every key of every object in ``value``: a URL word is refused anywhere."""
        if isinstance(value, dict):
            for key, inner in value.items():
                where = _pointer(path, key)
                if is_url_key(str(key)):
                    message = f"`{key}`: no key carries a URL, a style or a class"
                    self.add("url-prop", where, message)
                self.keys(inner, where)
        elif isinstance(value, list):
            for index, inner in enumerate(value):
                self.keys(inner, _pointer(path, index))

    def strings(self, value: Any, path: str) -> None:
        if isinstance(value, str):
            if not _well_formed(value):
                self.add("type", path or "/", "the text is not well-formed Unicode")
        elif isinstance(value, dict):
            for key, inner in value.items():
                if not _well_formed(str(key)):
                    self.add("type", _pointer(path, key), "the key is not well-formed Unicode")
                self.strings(inner, _pointer(path, key))
        elif isinstance(value, list):
            for index, inner in enumerate(value):
                self.strings(inner, _pointer(path, index))

    def check(self, value: Any, schema: dict[str, Any], path: str, depth: int) -> None:
        if len(self.issues) >= MAX_ISSUES:
            return
        schema = self.resolve(schema)
        if schema.get("x-vth-node"):
            self.nodes += 1
            depth += 1
            if self.nodes == self.caps["nodes"] + 1:
                self.add("nodes", path, f"more than {self.caps['nodes']} nodes")
            if self.nodes > self.caps["nodes"]:
                return
            if depth > self.caps["depth"]:
                self.add("depth", path, f"deeper than {self.caps['depth']} nodes")
                return
        if not self.scalar(value, schema, path):
            return
        if isinstance(value, list):
            self.array(value, schema, path, depth)
        if isinstance(value, dict):
            self.object(value, schema, path, depth)
        for part in schema.get("allOf", []):
            self.conditional(value, part, path, depth)

    def scalar(self, value: Any, schema: dict[str, Any], path: str) -> bool:
        """The checks of one value against one schema; False when the rest does not apply."""
        rule = schema.get("x-vth-rule", "value")
        wanted = schema.get("type")
        if wanted is not None:
            kinds = wanted if isinstance(wanted, list) else [wanted]
            if not any(_has_type(value, kind) for kind in kinds):
                self.add("type", path, f"must be {' or '.join(kinds)}")
                return False
        if "const" in schema and not _same(value, schema["const"]):
            self.add(rule, path, f"must be {schema['const']!r}")
            return False
        if "enum" in schema and not any(_same(value, item) for item in schema["enum"]):
            shown = ", ".join(map(str, schema["enum"][:8]))
            self.add(rule, path, f"must be one of {shown}")
            return False
        if isinstance(value, str):
            return self.text(value, schema, path)
        if _kind(value) == "number":
            return self.number(value, schema, path)
        return True

    def text(self, value: str, schema: dict[str, Any], path: str) -> bool:
        if "maxLength" in schema and _units(value) > schema["maxLength"]:
            self.add("string", path, f"at most {schema['maxLength']} characters")
            return False
        if "pattern" in schema and _pattern(schema["pattern"]).search(value) is None:
            self.add("value", path, "does not have the form this field takes")
            return False
        if schema.get("format") == "date-time" and not _calendar(value):
            self.add("value", path, "is not a calendar date")
            return False
        if schema.get("x-vth-key") and is_url_key(value):
            self.add("url-prop", path, f"`{value}`: no identifier names a URL, a style or a class")
            return False
        return True

    def number(self, value: float, schema: dict[str, Any], path: str) -> bool:
        low, high = schema.get("minimum"), schema.get("maximum")
        floor = schema.get("exclusiveMinimum")
        if (
            (low is not None and value < low)
            or (high is not None and value > high)
            or (floor is not None and value <= floor)
        ):
            self.add("value", path, "is out of range")
            return False
        return True

    def array(self, value: list[Any], schema: dict[str, Any], path: str, depth: int) -> None:
        rule = schema.get("x-vth-rule", "value")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            self.add(rule, path, f"at most {schema['maxItems']} items")
            return
        if "minItems" in schema and len(value) < schema["minItems"]:
            self.add(rule, path, f"at least {schema['minItems']} items")
        if "items" in schema:
            for index, item in enumerate(value):
                self.check(item, schema["items"], _pointer(path, index), depth)
        field = schema.get("x-vth-unique")
        if field is not None:
            self.unique(value, field, path)

    def unique(self, items: list[Any], field: str, path: str) -> None:
        seen: list[Any] = []
        for index, item in enumerate(items):
            if not isinstance(item, dict) or not isinstance(item.get(field), str):
                continue
            if item[field] in seen:
                self.add("key", _pointer(_pointer(path, index), field), f"`{field}` repeats")
            seen.append(item[field])

    def object(self, value: dict[str, Any], schema: dict[str, Any], path: str, depth: int) -> None:
        properties: dict[str, Any] = schema.get("properties", {})
        for name in schema.get("required", []):
            if name not in value:
                rule = self.resolve(properties.get(name, {})).get("x-vth-rule", "required")
                self.add(rule, _pointer(path, name), f"`{name}` is required")
        extra = schema.get("additionalProperties", True)
        names = schema.get("propertyNames")
        for name, inner in value.items():
            where = _pointer(path, name)
            if names is not None:
                self.check(name, names, where, depth)
            if name in properties:
                self.check(inner, properties[name], where, depth)
            elif extra is False:
                if not is_url_key(name):
                    self.add("prop", where, f"`{name}` is not a field here")
            elif isinstance(extra, dict):
                self.check(inner, extra, where, depth)
        if schema.get("x-vth-node"):
            self.control(value, path)
        for rule in schema.get("x-vth-lengths", []):
            self.lengths(value, rule, path)
        for rule in schema.get("x-vth-within", []):
            self.within(value, rule, path)

    def control(self, node: dict[str, Any], path: str) -> None:
        key = node.get("key")
        if node.get("t") in self.controls and isinstance(key, str):
            if key in self.control_keys:
                self.add("key", _pointer(path, "key"), f"two controls have the key `{key}`")
            self.control_keys.add(key)

    def conditional(self, value: Any, part: dict[str, Any], path: str, depth: int) -> None:
        if "if" in part:
            probe = _Run(self.schema)
            probe.scalar_only(value, part["if"])
            if not probe.issues and "then" in part:
                self.check(value, part["then"], path, depth)
            if probe.issues and "else" in part:
                self.check(value, part["else"], path, depth)
        else:
            self.check(value, part, path, depth)

    def scalar_only(self, value: Any, schema: dict[str, Any]) -> None:
        """An ``if``: ``required`` and ``properties`` of ``const`` or ``enum`` only."""
        if not isinstance(value, dict):
            return
        for name in schema.get("required", []):
            if name not in value:
                self.add("required", name, "")
        for name, inner in schema.get("properties", {}).items():
            if name in value:
                self.scalar(value[name], inner, name)

    def lengths(self, value: dict[str, Any], rule: dict[str, Any], path: str) -> None:
        first, *rest = rule["paths"]
        found = [v for v, _ in _walk(value, first, path) if isinstance(v, list)]
        if not found:
            return
        expected = len(found[0])
        for steps in rest:
            for inner, where in _walk(value, steps, path):
                if isinstance(inner, list) and len(inner) != expected:
                    self.add(
                        rule["rule"], where, f"has {len(inner)} items and must have {expected}"
                    )

    def within(self, value: dict[str, Any], rule: dict[str, Any], path: str) -> None:
        allowed = [v for v, _ in _walk(value, rule["in"], path) if isinstance(v, str)]
        if not allowed:
            return
        for inner, where in _walk(value, rule["of"], path):
            if isinstance(inner, str) and inner not in allowed:
                self.add("value", where, f"`{inner}` is none of the names it must be")


def _walk(value: Any, steps: list[str], path: str) -> list[tuple[Any, str]]:
    """The values at ``steps`` under ``value``: ``*`` is every item of a list, ``#keys`` every key
    of an object (as a string), any other step a field."""
    found: list[tuple[Any, str]] = [(value, path)]
    for step in steps:
        after: list[tuple[Any, str]] = []
        for inner, where in found:
            if step == "*" and isinstance(inner, list):
                after.extend((item, _pointer(where, i)) for i, item in enumerate(inner))
            elif step == "#keys" and isinstance(inner, dict):
                after.extend((key, _pointer(where, key)) for key in inner)
            elif isinstance(inner, dict) and step in inner:
                after.append((inner[step], _pointer(where, step)))
        found = after
    return found


def validate_view(tree: Any) -> list[ViewIssue]:
    """The issues of a tree; an empty list means the host may draw it. Never raises: whatever a
    plugin sends is checked. The nesting comes first (at most ``nesting`` levels of lists and
    objects), then the size (at most ``bytes`` of compact JSON), then the text (well-formed
    Unicode) and the keys (no URL word anywhere), then the schema."""
    schema = load_view_schema()
    run = _Run(schema)
    caps = run.caps
    if not _nesting(tree, caps["nesting"]):
        run.add("depth", "/", f"lists and objects nest deeper than {caps['nesting']}")
        return run.issues
    try:
        size = _json_size(tree)
    except (TypeError, ValueError):
        run.add("type", "/", "the tree is not plain JSON")
        return run.issues
    if size > caps["bytes"]:
        run.add("bytes", "/", f"{size} bytes; a view is at most {caps['bytes']}")
        return run.issues
    run.strings(tree, "")
    run.keys(tree, "")
    run.check(tree, schema, "", 0)
    return run.issues
