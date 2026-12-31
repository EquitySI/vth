"""The text of an execution profile as nested mappings, lists and the text of each value (Spec 44
section 2), what each field may be, and the refusal that names both.

The file is data. ``tree`` reads the events of a safe YAML loader and builds nothing but mappings,
lists and the text of each value as it is written, so YAML turns no ``0.2`` into a float and no
``yes`` into a truth value. Tags, anchors, aliases, directives, more than one document, a name that
is written twice and a file nested deeper than the format is are refused.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, Final

from vector_trading.extensions import ids
from vector_trading.lazy import yaml
from vector_trading.services.execution.errors import ExecutionProfileInvalid
from vector_trading.services.execution.profiles.model import SCHEMA, SLICES_MAX, WEEK

__all__ = [
    "ALLOWED", "OPTIONS_MAX", "OPTION_CHARS", "SUMMARY_CHARS", "TITLE_CHARS", "Node", "Value",
    "refusal", "short", "shown", "tree",
]  # fmt: skip

_DEPTH_MAX: Final = 8
TITLE_CHARS: Final = 60
SUMMARY_CHARS: Final = 200
OPTION_CHARS: Final = 200
OPTIONS_MAX: Final = 50

_DURATION_TEXT: Final = "a whole number and s, m or h, such as 90s, 10m or 1h"
_SPAN_TEXT: Final = "times of one day such as 09:00-11:30, the start before the end"
_NAME_TEXT: Final = "lower-case letters, digits and hyphens"

#: What each field may be, by its path in the file.
ALLOWED: Final[dict[str, str]] = {
    "schema": SCHEMA,
    "id": f"1 to {ids.JS_NAME_MAX} {_NAME_TEXT}, starting with a letter or a digit",
    "version": "a version such as 1.0.0 or 1.0.0-rc.1",
    "title": f"one line of 1 to {TITLE_CHARS} characters",
    "summary": f"one line of 1 to {SUMMARY_CHARS} characters",
    "algorithm": "a mapping of name, version and options",
    "algorithm.name": f"the name of an algorithm: 1 to 64 {_NAME_TEXT}",
    "algorithm.version": 'the major version of the algorithm as text, such as "2"',
    "algorithm.options": (
        f"a mapping of at most {OPTIONS_MAX} options, {{}} for none; each one is a number or a "
        f"line of text of at most {OPTION_CHARS} characters"
    ),
    "timing": "a mapping of hours, window, pace, latest_end, pauses, at_end and last_order_before",
    "timing.hours": "always, or a mapping of timezone, days and sessions",
    "timing.hours.timezone": "the name of a time zone, such as Asia/Ho_Chi_Minh or UTC",
    "timing.hours.days": f"a list of different days out of {', '.join(WEEK)}",
    "timing.hours.sessions": f"a list of {_SPAN_TEXT}, no two of which overlap",
    "timing.window": f"more than 0 and at most 24h: {_DURATION_TEXT}",
    "timing.pace": f"5s to 6h: {_DURATION_TEXT}",
    "timing.latest_end": "a mapping of after and before_close",
    "timing.latest_end.after": f"none, or more than 0: {_DURATION_TEXT}",
    "timing.latest_end.before_close": f"none, or more than 0: {_DURATION_TEXT}",
    "timing.pauses": f"none, or a list of {_SPAN_TEXT}, each inside a session",
    "timing.at_end": "last-order, cancel or leave",
    "timing.last_order_before": f"none, or more than 0: {_DURATION_TEXT}",
    "price": "a mapping of first, rest_for and cross_when_behind",
    "price.first": "passive or cross",
    "price.rest_for": f"none, or more than 0: {_DURATION_TEXT}",
    "price.cross_when_behind": f"none, or a whole number of slices from 1 to {SLICES_MAX}",
    "size": "a mapping of largest_slice and volume_share",
    "size.largest_slice": "a mapping of share_of_order and value",
    "size.largest_slice.share_of_order": "a number above 0 and at most 1, such as 0.2",
    "size.largest_slice.value": "none, or a number above 0 in the currency of the caps",
    "size.volume_share": "none, or a mapping of share and over",
    "size.volume_share.share": "a number above 0 and at most 1, such as 0.03",
    "size.volume_share.over": f"1m or more, as bars of one minute are counted: {_DURATION_TEXT}",
    "data": "a mapping of max_quote_age",
    "data.max_quote_age": "more than 0 and at most 5s, such as 3s or 0.5s",
}


def refusal(field: str, what: str, allowed: str | None = None) -> ExecutionProfileInvalid:
    """The refusal of ``field``: ``what`` is wrong, and what is allowed (``ALLOWED`` without a
    text of its own)."""
    text = ALLOWED.get(field, "") if allowed is None else allowed
    end = f" Allowed: {text}." if text else ""
    return ExecutionProfileInvalid(
        f"{field}: {what}.{end}", details={"field": field, "allowed": text}
    )


# ---------------------------------------------------------------------- the text


@dataclass(frozen=True)
class Value:
    """One value as it is written. ``kind`` is ``number`` for a plain decimal number, ``text`` for
    what is text to every YAML reader and ``other`` for an empty value, ``null``, ``yes``, a date
    and any other thing that YAML reads as no text."""

    text: str
    kind: str


Node = Value | list[Any] | dict[str, Any]

_NUMBER = re.compile(r"(?:0|[1-9]\d{0,14})(?:\.\d{1,12})?", re.ASCII)


def shown(text: str) -> str:
    """A value of the file for a message: one short line without control characters."""
    line = "".join(c if c.isprintable() else " " for c in text[:60])
    return f"'{line[:40]}{'...' if len(text) > 40 else ''}'"


def tree(text: str) -> Node:
    """The one document of ``text`` as nested mappings, lists and ``Value``."""
    try:
        return _document(yaml.parse(text, Loader=yaml.SafeLoader))
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        at = "" if mark is None else f" at line {mark.line + 1}"
        raise refusal("file", f"it is not valid YAML{at}", "one YAML document") from None


def _document(events: Iterator[Any]) -> Node:
    resolver = yaml.SafeLoader("")
    root: list[Any] = []
    #: The open mappings and lists: ``(container, path, the key that waits for its value)``.
    stack: list[tuple[Any, str, str | None]] = []
    documents = 0
    for event in events:
        if isinstance(event, yaml.DocumentStartEvent):
            documents += 1
            if documents > 1 or event.tags or event.version:
                raise refusal("file", "it has a second document or a directive", "one document")
        if isinstance(event, yaml.AliasEvent) or getattr(event, "anchor", None) is not None:
            raise refusal("file", "it has an anchor or an alias", "every value written out")
        if getattr(event, "tag", None) is not None:
            raise refusal("file", "it has a tag", "plain values")
        if isinstance(event, (yaml.MappingEndEvent, yaml.SequenceEndEvent)):
            stack.pop()
            continue
        starts = isinstance(event, (yaml.MappingStartEvent, yaml.SequenceStartEvent))
        if not starts and not isinstance(event, yaml.ScalarEvent):
            continue
        parent, path, key = stack[-1] if stack else (root, "", None)
        if isinstance(parent, dict) and key is None:
            if starts:
                raise refusal(path or "file", "a name of a field is not text", "names of fields")
            name = str(event.value)
            where = f"{path}.{name}" if path else name
            if name in parent:
                raise refusal(where if where in ALLOWED else short(where), "it is written twice")
            stack[-1] = (parent, path, name)
            continue
        node = _node(event, resolver)
        if isinstance(parent, dict):
            parent[str(key)] = node
            stack[-1] = (parent, path, None)
            path = f"{path}.{key}" if path else str(key)
        else:
            parent.append(node)
        if starts:
            if len(stack) >= _DEPTH_MAX:
                raise refusal(short(path) or "file", "it is nested too deeply")
            stack.append((node, path, None))
    if not root:
        raise refusal("file", "it is empty", "one YAML document")
    found: Node = root[0]
    return found


def _node(event: Any, resolver: Any) -> Node:
    if isinstance(event, yaml.MappingStartEvent):
        return {}
    if isinstance(event, yaml.SequenceStartEvent):
        return []
    text = str(event.value)
    if not event.implicit[0]:
        return Value(text, "text")  # it is in quotes
    if _NUMBER.fullmatch(text):
        return Value(text, "number")
    plain = resolver.resolve(yaml.ScalarNode, text, (True, False))
    return Value(text, "text" if plain == "tag:yaml.org,2002:str" else "other")


def short(path: str) -> str:
    return "".join(c if c.isprintable() else " " for c in path[:80])
