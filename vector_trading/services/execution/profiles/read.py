"""``read_profile``: the text of a ``vt.exec.profile.v1`` file as a typed execution profile, or a
refusal (Spec 44 sections 2 to 4).

**Nothing is filled in.** A field that is missing, unknown, written twice, empty, of another type or
out of its range refuses the file with ``EXEC_PROFILE_INVALID``, the name of the field and what is
allowed, and so does a file that contradicts itself. ``none`` is a written value.

The file is data: ``document.tree`` gives the text of each value as it is written, and a file above
``MAX_BYTES`` is not parsed. The module is pure but for the time zone names of the computer.
"""

from __future__ import annotations

import functools
import itertools
import re
import zoneinfo
from collections.abc import Callable, Sequence
from datetime import timedelta
from decimal import Decimal
from typing import Any, Final, TypeVar

from vector_trading.errors import ConfigError
from vector_trading.extensions import ids
from vector_trading.extensions.release import VERSION
from vector_trading.services.execution.profiles.document import (
    ALLOWED,
    OPTION_CHARS,
    OPTIONS_MAX,
    SUMMARY_CHARS,
    TITLE_CHARS,
    Node,
    Value,
    refusal,
    short,
    shown,
    tree,
)
from vector_trading.services.execution.profiles.model import (
    SCHEMA,
    SLICES_MAX,
    WEEK,
    Algorithm,
    ExecutionProfile,
    Hours,
    LatestEnd,
    OptionValue,
    Price,
    Size,
    Span,
    Timing,
    VolumeShare,
)

__all__ = ["ALLOWED", "MAX_BYTES", "read_profile", "refusal"]

#: The largest file that is read: as much as the page of a plugin reads of a manifest.
MAX_BYTES: Final = 128_000
_NEVER = timedelta(hours=10**6)

# ---------------------------------------------------------------------- the fields

_T = TypeVar("_T")
_DURATION = re.compile(r"([1-9]\d{0,5})([smh])", re.ASCII)
_AGE = re.compile(r"((?:0|[1-9]\d{0,5})(?:\.\d{1,3})?)s", re.ASCII)
_SPAN = re.compile(r"([01]\d|2[0-3]):([0-5]\d)-(?:([01]\d|2[0-3]):([0-5]\d)|(24):(00))", re.ASCII)
_ALGORITHM = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?", re.ASCII)
_MAJOR = re.compile(r"0|[1-9]\d{0,8}", re.ASCII)
_OPTION = re.compile(r"[A-Za-z_][A-Za-z0-9_-]{0,63}", re.ASCII)
_SECONDS: Final = {"s": 1, "m": 60, "h": 3600}
#: Names that ``zoneinfo`` lists on some computers and that name no place.
_NO_PLACE: Final = frozenset({"localtime", "Factory"})


def _mapping(node: Node, path: str, keys: Sequence[str]) -> dict[str, Any]:
    """``node`` with exactly ``keys``: a missing one is named first, then an unknown one."""
    if not isinstance(node, dict):
        raise refusal(path or "file", "it is not a mapping", None if path else "a mapping")
    under = f"{path}." if path else ""
    for key in keys:
        if key not in node:
            raise refusal(f"{under}{key}", "it is missing")
    for key in node:
        if key not in keys:
            raise refusal(short(f"{under}{key}"), "it is no field", f"only {', '.join(keys)}")
    return node


def _text(node: Node, path: str) -> str:
    if not isinstance(node, Value):
        raise refusal(path, "it is a list or a mapping")
    if node.kind == "text":
        return node.text
    if not node.text:
        raise refusal(path, "it has no value")
    raise refusal(path, f"{shown(node.text)} is no text; write a text like this in quotes")


def _line(node: Node, path: str, most: int) -> str:
    text = _text(node, path)
    if not 1 <= len(text) <= most or not text.isprintable() or not text.strip():
        raise refusal(path, f"{shown(text)} is not allowed")
    return text


def _matched(node: Node, path: str, pattern: re.Pattern[str]) -> str:
    text = _text(node, path)
    if pattern.fullmatch(text) is None:
        raise refusal(path, f"{shown(text)} is not allowed")
    return text


def _choice(node: Node, path: str, choices: Sequence[_T]) -> _T:
    text = _text(node, path)
    for choice in choices:
        if text == choice:
            return choice
    raise refusal(path, f"{shown(text)} is not allowed")


def _is(node: Node, word: str) -> bool:
    return isinstance(node, Value) and node.kind == "text" and node.text == word


def _or_none(node: Node, path: str, read: Callable[[Node, str], _T]) -> _T | None:
    return None if _is(node, "none") else read(node, path)


def _duration(node: Node, path: str) -> timedelta:
    match = _DURATION.fullmatch(_plain(node, path))
    if match is None:
        raise refusal(path, f"{shown(_plain(node, path))} is not allowed")
    return timedelta(seconds=int(match[1]) * _SECONDS[match[2]])


def _plain(node: Node, path: str) -> str:
    """The text of a value whose own pattern says what is allowed, a bare number included."""
    if not isinstance(node, Value):
        raise refusal(path, "it is a list or a mapping")
    if not node.text:
        raise refusal(path, "it has no value")
    return node.text


def _between(low: timedelta, high: timedelta) -> Callable[[Node, str], timedelta]:
    def read(node: Node, path: str) -> timedelta:
        value = _duration(node, path)
        if not low <= value <= high:
            raise refusal(path, f"{shown(_plain(node, path))} is out of range")
        return value

    return read


def _age(node: Node, path: str) -> timedelta:
    match = _AGE.fullmatch(_plain(node, path))
    millis = None if match is None else int(Decimal(match[1]) * 1000)
    if millis is None or not 0 < millis <= 5000:
        raise refusal(path, f"{shown(_plain(node, path))} is not allowed")
    return timedelta(milliseconds=millis)


def _number(node: Node, path: str) -> Decimal:
    if not isinstance(node, Value) or node.kind != "number":
        text = _plain(node, path)
        raise refusal(path, f"{shown(text)} is not a plain number")
    value = Decimal(node.text)
    if value <= 0:
        raise refusal(path, f"{shown(node.text)} is not above 0")
    return value


def _share(node: Node, path: str) -> Decimal:
    value = _number(node, path)
    if value > 1:
        raise refusal(path, f"{value} is above 1")
    return value


def _count(node: Node, path: str) -> int:
    value = _number(node, path)
    if value != int(value) or "." in str(value) or value > SLICES_MAX:
        raise refusal(path, f"{value} is not allowed")
    return int(value)


def _items(node: Node, path: str) -> list[Any]:
    if isinstance(node, Value) and not node.text:
        raise refusal(path, "it has no value")
    if not isinstance(node, list) or not node:
        raise refusal(path, "it is no list with an entry")
    return node


def _spans(node: Node, path: str) -> tuple[Span, ...]:
    """The spans of a list in the order of the day, no two of which overlap."""
    found = []
    for item in _items(node, path):
        text = _text(item, path)
        match = _SPAN.fullmatch(text)
        if match is None:
            raise refusal(path, f"{shown(text)} is not allowed")
        start, end = (int(h) * 60 + int(m) for h, m in (match.group(1, 2), _end(match)))
        if start >= end:
            raise refusal(path, f"{text} does not end after its start on the same day")
        found.append(Span(start, end))
    found.sort()
    for earlier, later in itertools.pairwise(found):
        if later.start < earlier.end:
            raise refusal(path, f"{earlier} and {later} overlap")
    return tuple(found)


def _end(match: re.Match[str]) -> tuple[str, str]:
    return (match[3], match[4]) if match[3] else (match[5], match[6])


@functools.cache
def _zones() -> frozenset[str]:
    return frozenset(zoneinfo.available_timezones()) - _NO_PLACE


def _hours(node: Node, path: str) -> Hours | None:
    if _is(node, "always"):
        return None
    if isinstance(node, Value):
        raise refusal(path, f"{shown(node.text)} is not allowed")
    found = _mapping(node, path, ("timezone", "days", "sessions"))
    zone = _text(found["timezone"], f"{path}.timezone")
    if zone not in _zones():
        raise refusal(f"{path}.timezone", f"this computer knows no time zone {shown(zone)}")
    days = [
        WEEK.index(_choice(item, f"{path}.days", WEEK))
        for item in _items(found["days"], f"{path}.days")
    ]
    if len(set(days)) != len(days):
        raise refusal(f"{path}.days", "a day is written twice")
    return Hours(zone, tuple(sorted(days)), _spans(found["sessions"], f"{path}.sessions"))


def _algorithm(node: Node) -> Algorithm:
    found = _mapping(node, "algorithm", ("name", "version", "options"))
    name = _matched(found["name"], "algorithm.name", _ALGORITHM)
    version = _matched(found["version"], "algorithm.version", _MAJOR)
    options, path = found["options"], "algorithm.options"
    if not isinstance(options, dict) or len(options) > OPTIONS_MAX:
        raise refusal(path, "it is no mapping of options")
    values: dict[str, OptionValue] = {}
    for key, item in options.items():
        if not _OPTION.fullmatch(key):
            raise refusal(path, f"{shown(key)} is no name of an option")
        if not isinstance(item, Value):
            raise refusal(path, f"{key} is a list or a mapping")
        if item.kind == "number":
            values[key] = Decimal(item.text) if "." in item.text else int(item.text)
        elif item.kind == "text" and item.text.isprintable() and item.text:
            if len(item.text) > OPTION_CHARS:
                raise refusal(path, f"{key} is too long")
            values[key] = item.text
        else:
            raise refusal(path, f"{key}: {shown(item.text)} is neither a plain number nor text")
    return Algorithm(name, version, values)


# ---------------------------------------------------------------------- the file

_FIELDS: Final = (
    "schema", "id", "version", "title", "summary", "algorithm", "timing", "price", "size", "data",
)  # fmt: skip


def read_profile(raw: str | bytes) -> ExecutionProfile:
    """The execution profile that ``raw``, the content of a file, says; ``ExecutionProfileInvalid``
    with the field and what is allowed when it is incomplete, wrong or contradicts itself."""
    size = len(raw) if isinstance(raw, bytes) else len(raw.encode("utf-8", "surrogatepass"))
    if size > MAX_BYTES:
        raise refusal("file", f"it has {size} bytes", f"at most {MAX_BYTES} bytes")
    try:
        text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
    except UnicodeDecodeError:
        raise refusal("file", "it is not UTF-8 text", "UTF-8 text") from None
    found = _mapping(tree(text), "", _FIELDS)
    _choice(found["schema"], "schema", (SCHEMA,))
    name = _text(found["id"], "id")
    try:
        ids.check_js_name(name)
    except ConfigError:
        raise refusal("id", f"{shown(name)} is not allowed") from None
    profile = ExecutionProfile(
        id=name,
        version=_matched(found["version"], "version", VERSION),
        title=_line(found["title"], "title", TITLE_CHARS),
        summary=_line(found["summary"], "summary", SUMMARY_CHARS),
        algorithm=_algorithm(found["algorithm"]),
        timing=_timing(found["timing"]),
        price=_price(found["price"]),
        size=_size(found["size"]),
        max_quote_age=_age(
            _mapping(found["data"], "data", ("max_quote_age",))["max_quote_age"],
            "data.max_quote_age",
        ),
        values=_written(found),
    )
    _check_timing(profile.timing)
    _check_order(profile)
    return profile


def _written(node: Node) -> Any:
    """``node`` for a document: a whole number as a number, every other value as its exact text."""
    if isinstance(node, dict):
        return {key: _written(item) for key, item in node.items()}
    if isinstance(node, list):
        return [_written(item) for item in node]
    return int(node.text) if node.kind == "number" and "." not in node.text else node.text


def _timing(node: Node) -> Timing:
    found = _mapping(
        node, "timing",
        ("hours", "window", "pace", "latest_end", "pauses", "at_end", "last_order_before"),
    )  # fmt: skip
    some = _between(timedelta(seconds=1), _NEVER)
    end = _mapping(found["latest_end"], "timing.latest_end", ("after", "before_close"))
    return Timing(
        hours=_hours(found["hours"], "timing.hours"),
        window=_between(timedelta(seconds=1), timedelta(hours=24))(
            found["window"], "timing.window"
        ),
        pace=_between(timedelta(seconds=5), timedelta(hours=6))(found["pace"], "timing.pace"),
        latest_end=LatestEnd(
            _or_none(end["after"], "timing.latest_end.after", some),
            _or_none(end["before_close"], "timing.latest_end.before_close", some),
        ),
        pauses=_or_none(found["pauses"], "timing.pauses", _spans) or (),
        at_end=_choice(found["at_end"], "timing.at_end", ("last-order", "cancel", "leave")),
        last_order_before=_or_none(found["last_order_before"], "timing.last_order_before", some),
    )


def _price(node: Node) -> Price:
    found = _mapping(node, "price", ("first", "rest_for", "cross_when_behind"))
    some = _between(timedelta(seconds=1), _NEVER)
    return Price(
        first=_choice(found["first"], "price.first", ("passive", "cross")),
        rest_for=_or_none(found["rest_for"], "price.rest_for", some),
        cross_when_behind=_or_none(found["cross_when_behind"], "price.cross_when_behind", _count),
    )


def _volume(node: Node, path: str) -> VolumeShare:
    found = _mapping(node, path, ("share", "over"))
    minutes = _between(timedelta(minutes=1), _NEVER)
    return VolumeShare(
        _share(found["share"], f"{path}.share"), minutes(found["over"], f"{path}.over")
    )


def _size(node: Node) -> Size:
    found = _mapping(node, "size", ("largest_slice", "volume_share"))
    path = "size.largest_slice"
    largest = _mapping(found["largest_slice"], path, ("share_of_order", "value"))
    return Size(
        share_of_order=_share(largest["share_of_order"], f"{path}.share_of_order"),
        value=_or_none(largest["value"], f"{path}.value", _number),
        volume_share=_or_none(found["volume_share"], "size.volume_share", _volume),
    )


# ---------------------------------------------------------------------- contradictions


def _check_timing(timing: Timing) -> None:
    """The contradictions of the hours, the window and the end."""
    after, before_close = timing.latest_end.after, timing.latest_end.before_close
    if timing.pace > timing.window:
        raise refusal(
            "timing.pace", "it is longer than the window", "at most as long as timing.window"
        )
    if -(-timing.window // timing.pace) > SLICES_MAX:
        raise refusal(
            "timing.pace", f"the window would have more than {SLICES_MAX} slices",
            f"timing.window divided by timing.pace is at most {SLICES_MAX}",
        )  # fmt: skip
    if timing.hours is None:
        if after is None:
            raise refusal(
                "timing.latest_end.after", "with hours always nothing ends the run",
                "a time such as 28m when timing.hours is always",
            )  # fmt: skip
        if before_close is not None:
            raise refusal(
                "timing.latest_end.before_close", "with hours always there is no close",
                "none when timing.hours is always",
            )  # fmt: skip
        if timing.pauses:
            raise refusal(
                "timing.pauses", "with hours always there is no session and no time zone",
                "none when timing.hours is always",
            )  # fmt: skip
    for pause in timing.pauses:
        sessions = () if timing.hours is None else timing.hours.sessions
        if not any(session.holds(pause) for session in sessions):
            raise refusal("timing.pauses", f"{pause} is not inside a session")
    if timing.at_end == "last-order" and timing.last_order_before is None:
        raise refusal(
            "timing.last_order_before", "at_end is last-order, and no time is kept for it",
            "a time such as 1m when timing.at_end is last-order",
        )  # fmt: skip
    if timing.at_end != "last-order" and timing.last_order_before is not None:
        raise refusal(
            "timing.last_order_before", f"at_end is {timing.at_end}, which sends no last order",
            "none unless timing.at_end is last-order",
        )  # fmt: skip
    needed = timing.window + (timing.last_order_before or timedelta(0))
    if after is not None and needed > after:
        raise refusal(
            "timing.latest_end.after",
            "the window and the time for the last order are longer than it",
            "at least timing.window and timing.last_order_before together",
        )


def _check_order(profile: ExecutionProfile) -> None:
    """The contradictions of the price and the size with the pace."""
    price, slices = profile.price, profile.slices
    if price.first == "cross" and price.rest_for is not None:
        raise refusal(
            "price.rest_for", "an order that crosses does not rest",
            "none when price.first is cross",
        )  # fmt: skip
    if price.first == "passive" and price.rest_for is None:
        raise refusal(
            "price.rest_for", "it does not say how long a passive order rests",
            "a time such as 20s when price.first is passive",
        )  # fmt: skip
    if price.rest_for is not None and price.rest_for > profile.timing.pace:
        raise refusal(
            "price.rest_for", "a passive order would rest longer than the pace",
            "at most as long as timing.pace",
        )  # fmt: skip
    share = profile.size.share_of_order
    if share * slices < 1:
        raise refusal(
            "size.largest_slice.share_of_order",
            f"{slices} slices of at most {share} of the order cannot reach the order",
            f"at least 1 divided by the {slices} slices of the window",
        )
