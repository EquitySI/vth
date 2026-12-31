"""The file of an execution profile, ``vt.exec.profile.v1`` (Spec 44 sections 2 to 4): every field is
written down, nothing is filled in, and a file that contradicts itself is refused."""

from __future__ import annotations

import copy
from collections.abc import Iterator
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from vector_trading.errors import ConfigError
from vector_trading.extensions.execution_profile_file import parse_execution_profile_file
from vector_trading.services.execution.errors import ExecutionProfileInvalid
from vector_trading.services.execution.profiles import words
from vector_trading.services.execution.profiles.document import ALLOWED
from vector_trading.services.execution.profiles.model import KIND_OF, SLICES_MAX, Span
from vector_trading.services.execution.profiles.read import MAX_BYTES, read_profile

FUTURES = """\
schema: vt.exec.profile.v1
id: futures-even
version: 1.0.0
title: Futures, even slices
summary: Even slices over ten minutes of trading, passive first, the rest before the close.
algorithm: {name: twap, version: "2", options: {}}
timing:
  hours:
    timezone: Asia/Ho_Chi_Minh
    days: [mon, tue, wed, thu, fri]
    sessions: ["09:00-11:30", "13:00-14:30"]
  window: 10m
  pace: 1m
  latest_end: {after: 14m, before_close: 5m}
  pauses: none
  at_end: last-order
  last_order_before: 1m
price: {first: passive, rest_for: 20s, cross_when_behind: 1}
size: {largest_slice: {share_of_order: 0.2, value: none}, volume_share: none}
data: {max_quote_age: 3s}
"""


def test_a_file_without_at_end_is_refused_with_the_name_of_the_field() -> None:
    with pytest.raises(ExecutionProfileInvalid) as refused:
        read_profile(FUTURES.replace("  at_end: last-order\n", ""))
    assert refused.value.code == "EXEC_PROFILE_INVALID"
    assert refused.value.details["field"] == "timing.at_end"
    assert "timing.at_end" in str(refused.value)


# ------------------------------------------------------------------------------- the helpers

#: ``FUTURES`` as nested fields; each leaf is the text of the value as a file writes it.
FIELDS: dict[str, Any] = {
    "schema": "vt.exec.profile.v1", "id": "futures-even", "version": "1.0.0",
    "title": '"Futures, even slices"', "summary": '"Even slices."',
    "algorithm": {"name": "twap", "version": '"2"', "options": "{}"},
    "timing": {
        "hours": {
            "timezone": "Asia/Ho_Chi_Minh", "days": "[mon, tue, wed, thu, fri]",
            "sessions": '["09:00-11:30", "13:00-14:30"]',
        },
        "window": "10m", "pace": "1m", "latest_end": {"after": "14m", "before_close": "5m"},
        "pauses": "none", "at_end": "last-order", "last_order_before": "1m",
    },
    "price": {"first": "passive", "rest_for": "20s", "cross_when_behind": "1"},
    "size": {"largest_slice": {"share_of_order": "0.2", "value": "none"}, "volume_share": "none"},
    "data": {"max_quote_age": "3s"},
}  # fmt: skip


def _text(node: Any) -> str:
    if isinstance(node, str):
        return node
    return "{" + ", ".join(f"{key}: {_text(value)}" for key, value in node.items()) + "}"


def written(**fields: str | None) -> str:
    """The file with each field of ``fields`` (``__`` is a dot) as this text, or without it."""
    tree = copy.deepcopy(FIELDS)
    for name, text in fields.items():
        *parents, last = name.split("__")
        node = tree
        for parent in parents:
            node = node[parent]
        if text is None:
            del node[last]
        else:
            node[last] = text
    return "".join(f"{key}: {_text(value)}\n" for key, value in tree.items())


def refused(text: str | bytes, field: str) -> ExecutionProfileInvalid:
    """The refusal of ``text``: its code, its ``field``, and what is allowed in its message."""
    with pytest.raises(ExecutionProfileInvalid) as error:
        read_profile(text)
    found = error.value
    assert found.code == "EXEC_PROFILE_INVALID"
    assert found.details["field"] == field, str(found)
    assert str(found).startswith(f"{field}: ")
    assert found.details["allowed"] in str(found)
    return found


def _paths(node: Any = None, path: str = "") -> Iterator[str]:
    """Every field of the file at every depth, a mapping before what it holds."""
    for key, value in (FIELDS if node is None else node).items():
        name = f"{path}__{key}" if path else key
        yield name
        if isinstance(value, dict):
            yield from _paths(value, name)


PATHS = list(_paths())
LEAVES = [path for path in PATHS if not any(other.startswith(f"{path}__") for other in PATHS)]


# ------------------------------------------------------------------------------- what is read


def test_the_file_of_the_spec_says_these_values() -> None:
    found = read_profile(FUTURES)
    timing, price, size = found.timing, found.price, found.size
    assert (found.id, found.version, found.title) == (
        "futures-even", "1.0.0", "Futures, even slices",
    )  # fmt: skip
    assert (found.algorithm.name, found.algorithm.version, found.algorithm.options) == (
        "twap", "2", {},
    )  # fmt: skip
    assert timing.hours is not None
    assert (timing.hours.timezone, timing.hours.days) == ("Asia/Ho_Chi_Minh", (0, 1, 2, 3, 4))
    assert timing.hours.sessions == (Span(540, 690), Span(780, 870))
    assert (timing.window, timing.pace) == (timedelta(minutes=10), timedelta(minutes=1))
    assert (timing.latest_end.after, timing.latest_end.before_close) == (
        timedelta(minutes=14), timedelta(minutes=5),
    )  # fmt: skip
    assert (timing.pauses, timing.at_end, timing.last_order_before) == (
        (), "last-order", timedelta(minutes=1),
    )  # fmt: skip
    assert (price.first, price.rest_for, price.cross_when_behind) == (
        "passive", timedelta(seconds=20), 1,
    )  # fmt: skip
    assert (size.share_of_order, size.value, size.volume_share) == (Decimal("0.2"), None, None)
    assert (found.max_quote_age, found.slices) == (timedelta(seconds=3), 10)
    assert read_profile(written(summary=f'"{found.summary}"')) == found


def test_a_number_is_exact_and_a_document_keeps_what_the_file_says() -> None:
    text = written(
        size__largest_slice__share_of_order="0.123456789012", size__largest_slice__value="2500.50",
        size__volume_share="{share: 0.03, over: 30m}", data__max_quote_age="0.5s",
        algorithm__options='{lots: 3, ratio: 0.10, venue: "HNX"}',
    )  # fmt: skip
    found = read_profile(text)
    assert found.size.share_of_order == Decimal("0.123456789012")
    assert found.algorithm.options == {"lots": 3, "ratio": Decimal("0.10"), "venue": "HNX"}
    values = found.values
    assert values["size"] == {
        "largest_slice": {"share_of_order": "0.123456789012", "value": "2500.50"},
        "volume_share": {"share": "0.03", "over": "30m"},
    }
    assert values["algorithm"] == {
        "name": "twap", "version": "2", "options": {"lots": 3, "ratio": "0.10", "venue": "HNX"},
    }  # fmt: skip
    assert values["timing"]["pauses"] == "none" and values["price"]["cross_when_behind"] == 1


@pytest.mark.parametrize("path", PATHS)
def test_each_field_left_out_is_refused_by_its_name(path: str) -> None:
    """EXP-R1: nothing is filled in, at any depth."""
    found = refused(written(**{path: None}), path.replace("__", "."))
    assert "it is missing" in str(found) and found.details["allowed"]


@pytest.mark.parametrize("path", ["", *(p for p in PATHS if p not in LEAVES)])
def test_a_field_that_is_no_field_is_refused_at_every_depth(path: str) -> None:
    tree = copy.deepcopy(FIELDS)
    node = tree
    for part in path.split("__") if path else ():
        node = node[part]
    node["extra"] = "1"
    text = "".join(f"{key}: {_text(value)}\n" for key, value in tree.items())
    where = f"{path.replace('__', '.')}." if path else ""
    assert "only " in str(refused(text, f"{where}extra"))


@pytest.mark.parametrize("path", PATHS)
def test_a_field_written_twice_is_refused_at_every_depth(path: str) -> None:
    *parents, last = path.split("__")
    node: Any = FIELDS
    for part in parents:
        node = node[part]
    once = f"{last}: {_text(node[last])}"
    text = written().replace(f"{once}\n" if not parents else once, f"{once}, {once}", 1)
    if not parents:
        text = written() + f"{once}\n"
    assert "it is written twice" in str(refused(text, path.replace("__", ".")))


@pytest.mark.parametrize("path", LEAVES)
@pytest.mark.parametrize("empty", ["", "null", "~", "Null"])
def test_an_empty_value_and_null_are_no_none(path: str, empty: str) -> None:
    refused(written(**{path: empty}), path.replace("__", "."))


@pytest.mark.parametrize("path", LEAVES)
@pytest.mark.parametrize("other", ["yes", "no", "on", "true", "2026-01-01", "1.0e-1", ".5", "0x1F"])
def test_what_yaml_reads_as_something_else_is_refused(path: str, other: str) -> None:
    refused(written(**{path: other}), path.replace("__", "."))


NONE_IS_ALLOWED = {
    "timing__pauses", "timing__last_order_before", "timing__latest_end__after",
    "timing__latest_end__before_close", "price__rest_for", "price__cross_when_behind",
    "size__largest_slice__value", "size__volume_share",
}  # fmt: skip


@pytest.mark.parametrize("path", [p for p in LEAVES if p not in NONE_IS_ALLOWED])
def test_none_is_a_value_only_where_the_format_says_so(path: str) -> None:
    if path in ("title", "summary", "id", "algorithm__name"):  # any text, so this word too
        assert read_profile(written(**{path: "none"}))
    else:
        refused(written(**{path: "none"}), path.replace("__", "."))


# ------------------------------------------------------------------------------- the ranges

#: Of each bound: the field, the last text that is allowed, the first one past it, and what else
#: the file needs so that only this bound counts.
WIDE = {
    "timing__hours": "always", "timing__latest_end__before_close": "none",
    "timing__latest_end__after": "100h", "size__largest_slice__share_of_order": "1",
}  # fmt: skip
BOUNDS = [
    ("timing__pace", "5s", "4s", {"price__rest_for": "1s"}),
    ("timing__pace", "6h", "21601s", {**WIDE, "timing__window": "24h"}),
    ("timing__window", "24h", "86401s", {**WIDE, "timing__pace": "1h"}),
    ("timing__window", "1000m", "60001s", WIDE),
    ("size__largest_slice__share_of_order", "1", "1.000000000001", {}),
    ("size__largest_slice__share_of_order", "0.1", "0", {}),
    ("size__largest_slice__value", "0.000000000001", "0", {}),
    ("data__max_quote_age", "5s", "5.001s", {}),
    ("data__max_quote_age", "0.001s", "0s", {}),
    ("price__cross_when_behind", "1", "0", {}),
    ("price__cross_when_behind", str(SLICES_MAX), str(SLICES_MAX + 1), {}),
]


@pytest.mark.parametrize(("path", "allowed", "past", "also"), BOUNDS)
def test_a_bound_is_allowed_and_one_step_past_it_is_refused(
    path: str, allowed: str, past: str, also: dict[str, str]
) -> None:
    assert read_profile(written(**{**also, path: allowed}))
    field = "timing.pace" if past == "60001s" else path.replace("__", ".")
    refused(written(**{**also, path: past}), field)


@pytest.mark.parametrize(
    ("share", "over", "field"),
    [
        ("1", "1m", None),
        ("0.000000000001", "60s", None),
        ("0", "30m", "size.volume_share.share"),
        ("1.000000000001", "30m", "size.volume_share.share"),
        ("0.03", "59s", "size.volume_share.over"),
        ("0.03", "none", "size.volume_share.over"),
    ],
)
def test_the_share_of_the_volume_has_its_bounds(share: str, over: str, field: str | None) -> None:
    text = written(size__volume_share=f"{{share: {share}, over: {over}}}")
    if field is None:
        assert read_profile(text).size.volume_share is not None
    else:
        refused(text, field)


@pytest.mark.parametrize(
    ("path", "text"),
    [
        ("schema", "vt.exec.profile.v2"),
        ("id", "Futures"), ("id", "a/b"), ("id", ".."), ("id", '"a\\n"'), ("id", "x" * 200),
        ("version", "1.0"), ("version", "v1.0.0"), ("version", "1"),
        ("title", '""'), ("title", '"two\\nlines"'), ("title", '"  "'), ("title", "x" * 61),
        ("summary", "x" * 201),
        ("algorithm__name", "Twap"), ("algorithm__name", "../twap"), ("algorithm__version", "2"),
        ("algorithm__version", '"2.1"'), ("algorithm__options", "none"),
        ("algorithm__options", "[a]"), ("algorithm__options", "{a: {b: 1}}"),
        ("algorithm__options", "{a: yes}"), ("algorithm__options", '{"a b": 1}'),
        ("timing__hours__timezone", "Asia/Hanoi"), ("timing__hours__timezone", "localtime"),
        ("timing__hours__timezone", "../../etc/passwd"), ("timing__hours__days", "[]"),
        ("timing__hours__days", "[mon, mon]"), ("timing__hours__days", "[Monday]"),
        ("timing__hours__days", "mon"), ("timing__hours__sessions", "[]"),
        ("timing__hours__sessions", "[9:00-11:30]"), ("timing__hours__sessions", "[09:00-24:01]"),
        ("timing__hours", "never"), ("timing__window", "10"), ("timing__window", "10 m"),
        ("timing__window", "1.5h"), ("timing__window", "0m"), ("timing__window", "-10m"),
        ("timing__pace", "1d"), ("timing__latest_end__after", "0s"), ("timing__at_end", "wait"),
        ("timing__at_end", "last_order"), ("price__first", "mid"), ("price__rest_for", "0s"),
        ("price__cross_when_behind", "1.0"), ("price__cross_when_behind", "-1"),
        ("size__largest_slice__share_of_order", "20%"),
        ("size__largest_slice__share_of_order", '"0.2"'),
        ("size__largest_slice__share_of_order", "0.2000000000001"),
        ("size__largest_slice__value", "-1"), ("size__volume_share", "0.03"),
        ("data__max_quote_age", "1m"), ("data__max_quote_age", "3"),
        ("size__largest_slice__share_of_order", "2e-1"),
    ],
)  # fmt: skip
def test_a_value_of_another_kind_is_refused_with_what_is_allowed(path: str, text: str) -> None:
    field = path.replace("__", ".")
    assert refused(written(**{path: text}), field).details["allowed"]


# ------------------------------------------------------------------------------- contradictions


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"timing__pace": "10m"}, "size.largest_slice.share_of_order"),
        ({"timing__pace": "10m", "size__largest_slice__share_of_order": "1"}, None),
        ({"timing__pace": "601s", "size__largest_slice__share_of_order": "1"}, "timing.pace"),
        ({"timing__latest_end__after": "11m"}, None),
        ({"timing__latest_end__after": "659s"}, "timing.latest_end.after"),
        ({"timing__latest_end__after": "10m"}, "timing.latest_end.after"),
        ({"timing__latest_end__after": "none"}, None),
        ({"price__rest_for": "1m"}, None),
        ({"price__rest_for": "61s"}, "price.rest_for"),
        ({"price__rest_for": "none"}, "price.rest_for"),
        ({"price__first": "cross"}, "price.rest_for"),
        ({"price__first": "cross", "price__rest_for": "none"}, None),
        ({"size__largest_slice__share_of_order": "0.1"}, None),
        ({"size__largest_slice__share_of_order": "0.099999999999"},
         "size.largest_slice.share_of_order"),
        ({"timing__hours__sessions": '["09:00-11:30", "11:30-14:30"]'}, None),
        ({"timing__hours__sessions": '["09:00-11:30", "11:29-14:30"]'}, "timing.hours.sessions"),
        ({"timing__hours__sessions": '["13:00-14:30", "09:00-13:01"]'}, "timing.hours.sessions"),
        ({"timing__hours__sessions": '["00:00-24:00"]'}, None),
        ({"timing__hours__sessions": '["22:00-02:00"]'}, "timing.hours.sessions"),
        ({"timing__hours__sessions": '["09:00-09:00"]'}, "timing.hours.sessions"),
        ({"timing__pauses": '["09:00-11:30"]'}, None),
        ({"timing__pauses": '["08:59-09:30"]'}, "timing.pauses"),
        ({"timing__pauses": '["14:00-14:31"]'}, "timing.pauses"),
        ({"timing__pauses": '["11:00-13:30"]'}, "timing.pauses"),
        ({"timing__pauses": '["10:00-10:30", "10:15-10:45"]'}, "timing.pauses"),
        ({"timing__pauses": "[]"}, "timing.pauses"),
        ({"timing__hours": "always"}, "timing.latest_end.before_close"),
        ({"timing__hours": "always", "timing__latest_end__before_close": "none"}, None),
        ({"timing__hours": "always", "timing__latest_end__after": "none",
          "timing__latest_end__before_close": "none"}, "timing.latest_end.after"),
        ({"timing__hours": "always", "timing__latest_end__before_close": "none",
          "timing__pauses": '["10:00-10:30"]'}, "timing.pauses"),
        ({"timing__last_order_before": "none"}, "timing.last_order_before"),
        ({"timing__at_end": "cancel"}, "timing.last_order_before"),
        ({"timing__at_end": "cancel", "timing__last_order_before": "none"}, None),
        ({"timing__at_end": "leave", "timing__last_order_before": "none",
          "timing__latest_end__after": "10m"}, None),
    ],
)  # fmt: skip
def test_a_contradiction_is_refused_and_its_edge_is_allowed(
    change: dict[str, str], field: str | None
) -> None:
    """EXP-R1: each contradiction at the last step that is allowed and one step past it."""
    if field is None:
        assert read_profile(written(**change))
    else:
        refused(written(**change), field)


def test_whether_the_slices_reach_the_order_is_exact_arithmetic() -> None:
    """Three slices of a third miss the order by a part that a binary number would lose."""
    three = {"timing__window": "3m", "timing__pace": "1m"}
    short = "0.333333333333"
    refused(written(**three, size__largest_slice__share_of_order=short),
            "size.largest_slice.share_of_order")  # fmt: skip
    assert read_profile(written(**three, size__largest_slice__share_of_order="0.333333333334"))
    # a window that is no whole number of slices has one more: 2 minutes and 1 second are three
    assert read_profile(
        written(timing__window="121s", timing__pace="1m",
                size__largest_slice__share_of_order="0.333333333334")
    ).slices == 3  # fmt: skip


# ------------------------------------------------------------------------------- the file is data


@pytest.mark.parametrize(
    "text",
    [
        "", "# only a comment\n", "null\n", "text\n", "- a\n", "{a: 1", "a: [1\n", "\0", "a: \t- b",
        f"---\n{FUTURES}---\n{FUTURES}", f"%YAML 1.1\n---\n{FUTURES}", f"--- &a\n{FUTURES}",
        FUTURES.replace("pauses: none", "pauses: &a none"),
        FUTURES.replace("pauses: none", "pauses: &a none\n  copy: *a"),
        FUTURES.replace("title: ", "title: !!str "),
        FUTURES.replace("title: Futures, even slices", "title: !!python/object/apply:os.getcwd []"),
        FUTURES.replace("price: {first", "price: {<<: {a: b}, first"),
        "? {a: 1}\n: b\n", "x: " + "[" * 500, "x: " + "{a: " * 500, "[" * 60_000,
    ],
)  # fmt: skip
def test_what_is_no_plain_document_is_refused(text: str) -> None:
    with pytest.raises(ExecutionProfileInvalid) as error:
        read_profile(text)
    assert error.value.code == "EXEC_PROFILE_INVALID" and error.value.details["field"]


def test_the_size_limit_holds_to_the_byte_and_bytes_must_be_text() -> None:
    room = MAX_BYTES - len(FUTURES.encode()) - 2
    assert read_profile(FUTURES + "#" + "x" * room + "\n")
    assert "at most 128000 bytes" in str(refused(FUTURES + "#" + "x" * (room + 1) + "\n", "file"))
    assert "UTF-8" in str(refused(b"\xff\xfe", "file"))
    assert read_profile(FUTURES.encode()) == read_profile(FUTURES)


def test_a_refusal_shows_no_control_character_and_no_long_text() -> None:
    found = str(refused(written(title='"\\e[31m' + "x" * 5000 + '"'), "title"))
    assert "\x1b" not in found and len(found) < 200


def test_the_name_and_the_version_of_an_entry_are_those_of_its_file() -> None:
    assert parse_execution_profile_file(FUTURES, name="futures-even", version="1.0.0")
    for more, field in (({"name": "thin-market"}, "id"), ({"version": "1.0.1"}, "version")):
        with pytest.raises(ConfigError) as error:  # it is a bad file like any other for an install
            parse_execution_profile_file(FUTURES, **more)
        assert isinstance(error.value, ExecutionProfileInvalid)
        assert error.value.details["field"] == field


# ------------------------------------------------------------------------------- the words

HARD = {
    "algorithm", "timing.hours", "timing.latest_end", "timing.pauses", "timing.at_end",
    "size.largest_slice", "size.volume_share", "data.max_quote_age",
}  # fmt: skip
AIMS = {
    "timing.window", "timing.pace", "timing.last_order_before", "price.first", "price.rest_for",
    "price.cross_when_behind",
}  # fmt: skip


def test_the_kind_of_each_rule_is_fixed_and_no_file_changes_it() -> None:
    assert {field for field, kind in KIND_OF.items() if kind == "hard"} == HARD
    assert {field for field, kind in KIND_OF.items() if kind == "aim"} == AIMS
    assert "no field" in str(refused(written(data="{max_quote_age: 3s, kind: aim}"), "data.kind"))
    others = written(
        timing__hours="always", timing__latest_end__before_close="none", timing__at_end="cancel",
        timing__last_order_before="none", price__first="cross", price__rest_for="none",
        price__cross_when_behind="none", size__largest_slice__value="1000",
        size__volume_share="{share: 0.03, over: 30m}",
    )  # fmt: skip
    for text in (FUTURES, others):
        rows = words.rules(read_profile(text))
        assert [(row["field"], row["kind"]) for row in rows] == list(KIND_OF.items())
        assert all(row["text"].endswith(".") and "\n" not in row["text"] for row in rows)
        assert all(set(row) == {"field", "kind", "text"} for row in rows)


def test_a_sentence_says_the_value_of_the_file() -> None:
    said = {row["field"]: row["text"] for row in words.rules(read_profile(FUTURES))}
    assert "Monday, Tuesday, Wednesday, Thursday and Friday" in said["timing.hours"]
    assert "09:00-11:30 and 13:00-14:30" in said["timing.hours"]
    assert "Asia/Ho_Chi_Minh" in said["timing.hours"] and "holidays" in said["timing.hours"]
    assert "10 minutes" in said["timing.window"] and "10 slices" in said["timing.pace"]
    assert "14 minutes" in said["timing.latest_end"] and "5 minutes" in said["timing.latest_end"]
    assert "0.2 of the order" in said["size.largest_slice"]
    assert "3 seconds" in said["data.max_quote_age"]


def test_every_field_of_the_format_says_what_is_allowed() -> None:
    assert {path.replace("__", ".") for path in PATHS} <= set(ALLOWED)
    assert set(KIND_OF) <= set(ALLOWED)
    assert not [text for text in ALLOWED.values() if not text or text.endswith(".")]


def test_the_file_of_the_checker_is_one_of_these_files() -> None:
    from vector_trading import extensions

    base = Path(extensions.__file__).parent / "check_fixtures" / "_base" / "execution-profile"
    text = (base / "src" / "execution-profile.yaml").read_text(encoding="utf-8")
    assert parse_execution_profile_file(text, name="demo", version="1.0.0")
