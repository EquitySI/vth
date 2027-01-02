"""The rules of the file of an execution profile and of its stored versions (Spec 44): ``EXP-R1``, a
profile that is incomplete, contradicts itself or was changed is refused everywhere, and
``EXP-R11``, a stored version never changes. A failure starts with the rule.

What a file has to do is worked out here in whole seconds, minutes and parts of 10^12 from the drawn
case, never with the reader. The disk is a throwaway home; ``fsync`` is left out, because no case
here is about a computer that loses its power.
"""

from __future__ import annotations

import functools
import json
import os
import shutil
import tempfile
from collections.abc import Iterator
from contextlib import suppress
from datetime import UTC, datetime, timedelta, tzinfo
from typing import Any, NamedTuple
from unittest import mock

import pytest

from logic.every import Drawn, drawn, every
from vector_trading.errors import ConfigError
from vector_trading.services import plugin_exec_profiles
from vector_trading.services.execution.errors import ExecutionProfileInvalid
from vector_trading.services.execution.profiles import read, store
from vector_trading.services.execution.profiles.read import read_profile
from vector_trading.services.settings import Settings, load_settings

WHOLE = 10**12  # a share of 1, in the smallest part that a file can write
FILE = {"kind": "file"}
CATALOG = {"id": "github", "url": "https://github.com/a/b"}


@pytest.fixture(scope="module", autouse=True)
def _quick() -> Iterator[None]:
    with mock.patch.object(os, "fsync", return_value=None):
        yield


@functools.cache
def _home() -> Settings:
    """One scratch home for each process of the test run."""
    folder = tempfile.TemporaryDirectory(prefix="exp-rules-")
    _HELD.append(folder)
    return load_settings({"VT_HOME": folder.name}).ensure()


_HELD: list[tempfile.TemporaryDirectory[str]] = []


def _empty() -> Settings:
    settings = _home()
    shutil.rmtree(store.root(settings), ignore_errors=True)
    return settings


# --------------------------------------------------------------------------- a drawn file


class Case(NamedTuple):
    """A file in numbers: seconds, minutes of the day, parts of 10^12; ``None`` is ``none``."""

    window: int
    pace: int
    after: int | None
    before_close: int | None
    sessions: tuple[tuple[int, int], ...] | None  # None: always
    pauses: tuple[tuple[int, int], ...]
    at_end: str
    last: int | None
    first: str
    rest: int | None
    behind: int | None
    share: int
    value: int | None
    volume: tuple[int, int] | None
    age: int  # milliseconds
    units: int  # which way of writing a time


def _slices(window: int, pace: int) -> int:
    return -(-window // pace)


def good(d: Drawn) -> Case:
    """A file that keeps every rule, most often at the edge of one."""
    pace = d.choice((5, 6, 60, 61, 90, 3599, 21_600, d.randint(5, 21_600)))
    most = min(1000, 86_400 // pace)
    slices = min(most, d.choice((1, 2, 3, 7, most, d.randint(1, most))))
    window = pace * slices - (d.randint(0, pace - 1) if slices > 1 else 0)
    at_end = d.choice(("last-order", "last-order", "cancel", "leave"))
    last = d.choice((1, 60, d.randint(1, 900))) if at_end == "last-order" else None
    needed = window + (last or 0)
    after = d.choice((needed, needed, needed + 1, needed + d.randint(0, 9999)))
    first = d.choice(("passive", "passive", "cross"))
    least = -(-WHOLE // _slices(window, pace))
    sessions: tuple[tuple[int, int], ...] | None = None
    pauses: tuple[tuple[int, int], ...] = ()
    before = None
    if d.randint(0, 3):
        start = d.randint(0, 600)
        middle = start + d.randint(1, 300)
        again = middle + d.choice((0, 1, 90))
        sessions = (
            (start, middle),
            (again, d.choice((1440, again + 1, d.randint(again + 1, 1440)))),
        )
        before = d.choice((None, 1, 300))
        after_or_none: int | None = d.choice((None, after))
        if d.randint(0, 1):
            left = d.randint(start, middle - 1)
            pauses = ((left, d.choice((middle, d.randint(left + 1, middle)))),)
    else:
        after_or_none = after
    return Case(
        window, pace, after_or_none, before, sessions, pauses, at_end, last, first,
        d.choice((1, pace, d.randint(1, pace))) if first == "passive" else None,
        d.choice((None, 1, 1000, d.randint(1, 1000))),
        d.choice((least, least, WHOLE, d.randint(least, WHOLE))),
        d.choice((None, 1, WHOLE * 2500)),
        d.choice((None, (1, 60), (WHOLE, 61), (d.randint(1, WHOLE), d.randint(60, 9999)))),
        d.choice((1, 500, 3000, 5000)), d.randint(0, 1),
    )  # fmt: skip


def near(d: Drawn) -> Case:
    """A file in which one or two numbers moved by a step, or a word was changed."""
    case = good(d)
    for _ in range(d.randint(0, 2)):
        case = _moved(d, case)
    return case


def _moved(d: Drawn, case: Case) -> Case:
    step = d.choice((-1, 1))
    name = d.choice(
        ("window", "pace", "pace", "after", "after", "last", "rest", "share", "share", "sessions",
         "sessions", "pauses", "pauses", "at_end", "first", "before_close", "behind", "volume",
         "age", "always", "limits")
    )  # fmt: skip
    if name in ("window", "pace", "after", "last", "rest", "share", "behind"):
        value = getattr(case, name)
        if value is None:
            return case._replace(**{name: d.choice((1, 60))})
        if step < 0 and name in ("after", "last", "rest") and not d.randint(0, 3):
            return case._replace(**{name: None})
        return case._replace(**{name: max(0, value + step)})
    if name in ("sessions", "pauses"):
        spans = getattr(case, name) or ()
        if not spans:
            return case._replace(pauses=((600, 601),))
        at = d.randint(0, len(spans) - 1)
        start, end = spans[at]
        moved = (start + step, end) if d.randint(0, 1) else (start, end + step)
        if not all(0 <= minute <= 1440 for minute in moved):
            return case
        return case._replace(**{name: (*spans[:at], moved, *spans[at + 1 :])})
    if name == "at_end":
        return case._replace(at_end=d.choice(("last-order", "cancel", "leave")))
    if name == "first":
        return case._replace(first=d.choice(("passive", "cross")))
    if name == "before_close":
        return case._replace(before_close=None if case.before_close else 60)
    if name == "volume":
        return case._replace(volume=d.choice(((0, 60), (WHOLE + 1, 60), (1, 59))))
    if name == "age":
        return case._replace(age=d.choice((0, 5001)))
    if name == "limits":
        over: tuple[dict[str, Any], ...] = (
            {"window": 86_401, "pace": 21_600, "after": None, "share": WHOLE},
            {"pace": 21_601, "window": 43_200, "after": None, "share": WHOLE},
            {"pace": 4, "window": 40, "after": None, "share": WHOLE},
            {"pace": 5, "window": 5001, "after": None, "share": WHOLE},
            {"share": WHOLE + 1}, {"behind": 0}, {"behind": 1001}, {"value": 0},
        )  # fmt: skip
        return case._replace(**d.choice(over))
    return case._replace(sessions=None)


def broken(case: Case) -> set[str]:
    """The fields that a rule of the issue refuses in ``case``: none means it is a good file."""
    found: set[str] = set()

    def refuse(when: bool, field: str) -> None:
        if when:
            found.add(field)

    window, pace, last = case.window, case.pace, case.last
    refuse(not 1 <= window <= 24 * 3600, "timing.window")
    refuse(not 5 <= pace <= 6 * 3600, "timing.pace")
    refuse(pace > window, "timing.pace")
    refuse(pace > 0 and _slices(window, pace) > 1000, "timing.pace")
    refuse(case.after == 0 or (case.after or window + (last or 0)) < window + (last or 0),
           "timing.latest_end.after")  # fmt: skip
    refuse(last == 0, "timing.last_order_before")
    refuse((case.at_end == "last-order") != (last is not None), "timing.last_order_before")
    refuse(case.rest == 0 or (case.rest or 0) > pace, "price.rest_for")
    refuse((case.first == "passive") != (case.rest is not None), "price.rest_for")
    refuse(case.behind is not None and not 1 <= case.behind <= 1000, "price.cross_when_behind")
    refuse(not 1 <= case.share <= WHOLE, "size.largest_slice.share_of_order")
    refuse(pace > 0 and case.share * _slices(window, pace) < WHOLE,
           "size.largest_slice.share_of_order")  # fmt: skip
    refuse(case.value == 0, "size.largest_slice.value")
    if case.volume is not None:
        refuse(not 1 <= case.volume[0] <= WHOLE, "size.volume_share.share")
        refuse(case.volume[1] < 60, "size.volume_share.over")
    refuse(not 0 < case.age <= 5000, "data.max_quote_age")
    if case.sessions is None:
        refuse(case.after is None, "timing.latest_end.after")
        refuse(case.before_close is not None, "timing.latest_end.before_close")
        refuse(bool(case.pauses), "timing.pauses")
    else:
        refuse(_crossed(case.sessions), "timing.hours.sessions")
        for start, end in case.pauses:
            inside = any(a <= start and end <= b for a, b in case.sessions)
            refuse(not inside, "timing.pauses")
    refuse(_crossed(case.pauses), "timing.pauses")
    return found


def _crossed(spans: tuple[tuple[int, int], ...]) -> bool:
    """Whether a span is empty or two of them share a minute."""
    minutes = [minute for start, end in spans for minute in range(start, end)]
    return any(end <= start for start, end in spans) or len(set(minutes)) != len(minutes)


# --------------------------------------------------------------------------- the file as text


def _time(seconds: int | None, units: int) -> str:
    if seconds is None:
        return "none"
    if units and seconds and seconds % 3600 == 0:
        return f"{seconds // 3600}h"
    return f"{seconds // 60}m" if units and seconds and seconds % 60 == 0 else f"{seconds}s"


def _part(parts: int | None) -> str | int:
    if parts is None:
        return "none"
    whole, rest = divmod(parts, WHOLE)
    return whole if rest == 0 else f"{whole}.{rest:012d}"


def _spans(spans: tuple[tuple[int, int], ...]) -> list[str]:
    return ["-".join(f"{m // 60:02d}:{m % 60:02d}" for m in span) for span in spans]


def content(case: Case, name: str = "even", version: str = "1.0.0") -> dict[str, Any]:
    """What the file of ``case`` says, field by field: also what a reader has to answer."""

    def time(seconds: int | None) -> str:
        return _time(seconds, case.units)

    hours: Any = "always"
    if case.sessions is not None:
        hours = {"timezone": "UTC", "days": ["mon", "sun"], "sessions": _spans(case.sessions)}
    whole, millis = divmod(case.age, 1000)
    return {
        "schema": "vt.exec.profile.v1", "id": name, "version": version, "title": "Even",
        "summary": "Even slices.",
        "algorithm": {"name": "twap", "version": "2", "options": {}},
        "timing": {
            "hours": hours, "window": time(case.window), "pace": time(case.pace),
            "latest_end": {"after": time(case.after), "before_close": time(case.before_close)},
            "pauses": _spans(case.pauses) or "none", "at_end": case.at_end,
            "last_order_before": time(case.last),
        },
        "price": {
            "first": case.first, "rest_for": time(case.rest),
            "cross_when_behind": "none" if case.behind is None else case.behind,
        },
        "size": {
            "largest_slice": {"share_of_order": _part(case.share), "value": _part(case.value)},
            "volume_share": "none" if case.volume is None
            else {"share": _part(case.volume[0]), "over": time(case.volume[1])},
        },
        "data": {"max_quote_age": f"{whole}.{millis:03d}s" if millis else f"{whole}s"},
    }  # fmt: skip


#: The texts that YAML would read as a number or a time without quotes.
_QUOTED = {"2"}


def text(node: Any) -> str:
    if isinstance(node, dict):
        return "{" + ", ".join(f"{key}: {text(value)}" for key, value in node.items()) + "}"
    if isinstance(node, list):
        return "[" + ", ".join(f'"{value}"' for value in node) + "]"
    return f'"{node}"' if node in _QUOTED else str(node)


def written(said: dict[str, Any]) -> str:
    return "".join(f"{key}: {text(value)}\n" for key, value in said.items())


# --------------------------------------------------------------------------- EXP-R1


def _save(settings: Settings, data: str) -> Any:
    return store.publish(settings, store.LOCAL, data.encode(), source=FILE)


def _install(settings: Settings, data: str, item: str = "a1/even", version: str = "1.0.0") -> Any:
    return plugin_exec_profiles.place_profile(
        item, version, "a" * 40, data, source=CATALOG, settings=settings, dry_run=False,
        notice=lambda _line: None,
    )  # fmt: skip


def _plant(settings: Settings, data: str) -> None:
    """The file with a record that fits it, as if a vth without the rule had stored it."""
    folder = store.root(settings) / "local" / "even"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "1.0.0.yaml").write_bytes(data.encode())
    record = {
        "schema": "vt.exec.profile.record.v1", "id": "local/even", "version": "1.0.0",
        "sha256": store.hashlib.sha256(data.encode()).hexdigest(), "source": FILE, "commit": None,
        "stored_at": "2026-01-01T00:00:00Z",
    }  # fmt: skip
    (folder / "1.0.0.json").write_text(json.dumps(record))


def _refused_everywhere(data: str, fields: set[str], why: str) -> None:
    """Refused when it is saved, installed and used, each time by one of ``fields``."""
    settings = _empty()
    for way in (_save, _install):
        with pytest.raises(ExecutionProfileInvalid) as refused:
            way(settings, data)
        assert refused.value.details["field"] in fields, f"EXP-R1 {why}: {refused.value}"
        assert not store.root(settings).exists(), f"EXP-R1 {why}: something was stored"
    _plant(settings, data)
    with pytest.raises(ExecutionProfileInvalid) as refused:
        store.load(settings, "local", "even", "1.0.0")
    assert refused.value.details["field"] in fields, f"EXP-R1 {why}: {refused.value}"


#: The file of the issue, but that ``after`` is as short as it may be.
EVEN = Case(
    600, 60, 660, 300, ((540, 690), (780, 870)), (), "last-order", 60, "passive", 20, 1,
    WHOLE // 5, None, None, 3000, 1,
)  # fmt: skip


# window 10m, after 10m and last_order_before 1m is the contradiction of the issue
@every(drawn(near, 96), EVEN, EVEN._replace(after=600), parts=4)
def test_exp_r1_a_file_is_taken_exactly_when_it_keeps_every_bound(case: Case) -> None:
    said, fields = content(case), broken(case)
    if fields:
        _refused_everywhere(written(said), fields, f"{case} breaks {fields}")
        return
    try:
        found = read_profile(written(said))
    except ExecutionProfileInvalid as error:
        raise AssertionError(f"EXP-R1 {case} keeps every rule: {error}") from error
    assert found.values == said, f"EXP-R1 {case}: the answer is not what the file says"
    assert found.slices == _slices(case.window, case.pace)


def _paths(said: dict[str, Any], under: str = "") -> list[str]:
    found = []
    for key, value in said.items():
        found.append(f"{under}{key}")
        if isinstance(value, dict):
            found += _paths(value, f"{under}{key}.")
    return found


def _without(d: Drawn) -> tuple[Case, str]:
    case = good(d)
    return case, d.choice(_paths(content(case)))


@every(drawn(_without, 96), (EVEN, "timing.at_end"), (EVEN, "size"), parts=4)
def test_exp_r1_a_file_without_a_field_is_refused_and_nothing_is_filled_in(
    drawn_: tuple[Case, str],
) -> None:
    case, path = drawn_
    said = content(case)
    *parents, last = path.split(".")
    node = said
    for parent in parents:
        node = node[parent]
    del node[last]
    _refused_everywhere(written(said), {path}, f"{case} without {path}")


CHANGES = ("other", "less", "more", "gone", "neighbour", "neighbour and record", "no record")


def _changed(d: Drawn) -> tuple[Case, str, int, int]:
    return good(d), d.choice(CHANGES), d.randint(0, 10**6), d.randint(1, 255)


@every(drawn(_changed, 112), (EVEN, "other", 300, 1), (EVEN, "gone", 0, 1), parts=4)
def test_exp_r1_a_stored_file_that_was_changed_is_not_used_and_nothing_takes_its_place(
    drawn_: tuple[Case, str, int, int],
) -> None:
    case, change, place, by = drawn_
    settings = _empty()
    held = _save(settings, written(content(case)))[0]
    other = _save(settings, written(content(case, version="1.1.0")))[0]
    data = bytearray(held.path.read_bytes())
    place %= len(data)
    if change == "other":
        data[place] = (data[place] + by) % 256
    elif change == "less":
        del data[place]
    elif change == "more":
        data.insert(place, by)
    held.path.write_bytes(data)
    if change == "gone":
        held.path.unlink()
    elif change == "neighbour":
        held.path.write_bytes(other.path.read_bytes())
    elif change == "neighbour and record":
        for end in (".yaml", ".json"):
            held.path.with_suffix(end).write_bytes(other.path.with_suffix(end).read_bytes())
    elif change == "no record":
        held.path.with_suffix(".json").unlink()
    try:
        used = store.load(settings, "local", "even", "1.0.0")[1]
    except ConfigError:
        used = None
    assert used is None, f"EXP-R1 a file with the change {change!r} was used: {case}"
    assert store.load(settings, "local", "even", "1.1.0")[1].values["version"] == "1.1.0"


def test_exp_r1_the_drawn_files_are_of_both_sorts() -> None:
    """The generator draws files that are taken and files that break each field with a bound."""
    import random

    source, seen, taken = random.Random(7), set(), 0  # noqa: S311
    for _ in range(6000):
        fields = broken(near(Drawn(source.randbytes(96))))
        seen |= fields
        taken += not fields
    assert taken > 1500
    assert seen == {
        "timing.window", "timing.pace", "timing.latest_end.after", "timing.latest_end.before_close",
        "timing.pauses", "timing.hours.sessions", "timing.last_order_before", "price.rest_for",
        "price.cross_when_behind", "size.largest_slice.share_of_order", "size.largest_slice.value",
        "size.volume_share.share", "size.volume_share.over", "data.max_quote_age",
    }  # fmt: skip


# --------------------------------------------------------------------------- EXP-R11

VERSIONS = ("1.0.0", "1.1.0", "2.0.0-rc.1")
STEPS = ("save", "save", "install", "install", "remove", "remove all", "pin", "damage", "crash")


class Step(NamedTuple):
    do: str
    owner: str
    version: str
    pace: str
    at: int


def _history(d: Drawn) -> list[Step]:
    return [
        Step(d.choice(STEPS), d.choice(("local", "a1")), d.choice(VERSIONS),
             d.choice(("1m", "2m")), d.randint(1, 3))
        for _ in range(d.randint(2, 9))
    ]  # fmt: skip


@functools.cache
def _file(version: str, pace: str) -> str:
    case = good(Drawn(b"\0"))._replace(
        window=600, pace=60, after=900, at_end="cancel", last=None, first="cross", rest=None,
        share=WHOLE,
    )  # fmt: skip
    said = content(case, version=version)
    said["timing"]["pace"] = pace
    return written(said)


#: The reader is a pure function, and EXP-R1 is about it: here each file is read once.
_read_once = functools.cache(read_profile)


class _Crash(BaseException):
    """The process ends here."""


def _publish(settings: Settings, step: Step) -> str:
    """The status of the change; ``refused`` when it was refused, ``crashed`` when it ended."""
    real, count = os.replace, 0

    def replace(*args: Any) -> None:
        nonlocal count
        count += 1
        if step.do == "crash" and count == step.at:
            raise _Crash
        real(*args)

    data = _file(step.version, step.pace)
    with mock.patch.object(os, "replace", replace):
        try:
            if step.owner == "local":
                return "changed" if _save(settings, data)[2] else "unchanged"
            return str(_install(settings, data, version=step.version)["status"])
        except ExecutionProfileInvalid as error:
            return "refused" if error.details["field"] == "version" else f"EXP-R11 {error}"
        except _Crash:
            return "crashed"


def _tree(settings: Settings) -> dict[tuple[str, str], tuple[bytes, bytes]]:
    """``(owner, version) -> (file, record)`` of every version with a record, as bytes."""
    found = {}
    for record in store.root(settings).glob("*/even/*.json"):
        if record.name != "pin.json":
            file = record.with_suffix(".yaml")
            data = file.read_bytes() if file.exists() else b""
            found[record.parent.parent.name, record.stem] = (data, record.read_bytes())
    return found


@every(
    drawn(_history, 64),
    # 1.0.0 with another pace takes no place; 1.1.0 stands beside it
    [Step("install", "a1", "1.0.0", "1m", 1), Step("install", "a1", "1.0.0", "2m", 1),
     Step("install", "a1", "1.1.0", "2m", 1)],
    [Step("save", "local", "1.0.0", "1m", 1), Step("crash", "local", "1.1.0", "1m", 2),
     Step("save", "local", "1.0.0", "2m", 1), Step("save", "local", "1.1.0", "2m", 1)],
    [Step("save", "local", "1.0.0", "1m", 1), Step("damage", "local", "1.0.0", "1m", 1),
     Step("save", "local", "1.0.0", "2m", 1), Step("save", "local", "1.0.0", "1m", 1)],
    [Step("install", "a1", "1.0.0", "1m", 1), Step("install", "a1", "1.1.0", "1m", 1),
     Step("remove", "a1", "1.1.0", "1m", 1)],
    parts=4,
)  # fmt: skip
def test_exp_r11_no_change_of_the_store_changes_a_stored_version(history: list[Step]) -> None:
    with (
        mock.patch.object(store, "read_profile", _read_once),
        mock.patch.object(read, "read_profile", _read_once),
        mock.patch.object(store, "datetime", _Seconds()),
    ):
        _follow(_empty(), history)


class _Seconds:
    """The clock of the store, with a second of its own for each change: a record has its time in
    whole seconds, so one that is written anew within the same second would look untouched."""

    def __init__(self) -> None:
        self.at = datetime(2026, 1, 5, tzinfo=UTC)

    def now(self, zone: tzinfo) -> datetime:
        self.at += timedelta(seconds=1)
        return self.at.astimezone(zone)


def _follow(settings: Settings, history: list[Step]) -> None:
    paces: dict[tuple[str, str], str] = {}  # what was stored, and is not removed
    disk: dict[tuple[str, str], tuple[bytes, bytes]] = {}  # the bytes it has to have
    for step in history:
        key, wanted = (step.owner, step.version), _file(step.version, step.pace).encode()
        why = f"EXP-R11 {step} in {history}"
        if step.do in ("save", "install", "crash"):
            pinned = store.pinned(settings, step.owner, "even")
            before, status = paces.get(key), _publish(settings, step)
            after = _tree(settings)
            if before not in (None, step.pace):
                assert status == "refused", f"{why}: another content was taken"
            elif status == "crashed":  # the old state or the new one
                if before is None and key in after:
                    paces[key] = step.pace
            else:
                assert status in ("changed", "unchanged"), f"{why}: {status}"
                pin_moves = step.owner != "local" and pinned not in (None, step.version)
                changes = before is None or disk[key][0] != wanted or pin_moves
                assert status == ("changed" if changes else "unchanged"), why
                paces[key] = step.pace
            if key in after and paces.get(key) == step.pace and status != "refused":
                # a file that was damaged may come back, and only with the content of its record
                record = disk[key][1] if before is not None else after[key][1]
                file = after[key][0] if status == "crashed" and before is not None else wanted
                disk[key] = (file, record)
        elif step.do in ("remove", "remove all"):
            only = step.version if step.do == "remove" else None
            gone = [k for k in paces if k[0] == step.owner and only in (None, k[1])]
            told = plugin_exec_profiles.remove_stored(settings, step.owner, "even", only)
            assert sorted(told) == sorted(version for _owner, version in gone), why
            for one in gone:
                del paces[one], disk[one]
        elif step.do == "pin" and key in paces:
            store.set_pin(settings, step.owner, "even", step.version)
        elif step.do == "damage" and key in paces:
            path = store.root(settings) / step.owner / "even" / f"{step.version}.yaml"
            path.write_bytes(b"x")
            disk[key] = (b"x", disk[key][1])
        assert _tree(settings) == disk, f"{why}: a stored version changed"
    for (owner, version), pace in paces.items():
        with suppress(ConfigError):  # a damaged one is refused
            values = store.load(settings, owner, "even", version)[1].values
            assert (values["version"], values["timing"]["pace"]) == (version, pace), "EXP-R11"
            continue
        assert disk[owner, version][0] == b"x", f"EXP-R11 {owner} {version} is refused: {history}"
