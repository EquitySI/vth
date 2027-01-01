"""``vth usage summary`` (Spec 41 section 8.6): the sums of the stored turns, and how many turns
they leave out."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from tests.cli.conftest import Out
from tests.python.fake_harness_plugin import made_harnesses
from tests.python.test_usage_summary import SECRETS, turn
from vector_trading.services import usage_summary
from vector_trading.services.chat.harnesses import get_db_path
from vector_trading.services.chat.store import ChatStore

__all__ = ["made_harnesses"]
pytestmark = pytest.mark.usefixtures("made_harnesses")


@pytest.fixture
def stored(home: Path) -> Path:
    store = ChatStore(get_db_path(home))
    turn(store, "2026-12-01", {"input_tokens": 10, "output_tokens": 5, "total_cost_usd": 0.5})
    turn(store, "2026-12-02", {"input_tokens": 1, "output_tokens": 2}, model="haiku")
    turn(store, "2026-12-02", {"input_tokens": 100}, harness="codex", model="gpt")
    turn(store, "2026-12-02", None, harness="grok", model="grok")
    turn(store, "2026-12-03", None, harness="grok", model="grok")
    return home


def _data(pbt: Callable[..., Out], *args: str) -> dict[str, Any]:
    out = pbt("usage", "summary", *args, "--json")
    assert out.code == 0, out.stderr + out.stdout
    assert out.json()["schema"] == "vt.usage.summary.v1"
    assert not [word for word in SECRETS if word in out.stdout]
    data: dict[str, Any] = out.json()["data"]
    return data


@pytest.mark.parametrize(
    ("by", "rows"),
    [
        ("harness", [("claude", 2, 11, 7), ("codex", 1, 100, None)]),
        ("model", [("gpt", 1, 100, None), ("haiku", 1, 1, 2), ("opus", 1, 10, 5)]),
        ("day", [("2026-12-01", 1, 10, 5), ("2026-12-02", 2, 101, 2)]),
    ],
)
def test_the_sums_and_the_turns_they_leave_out(
    pbt: Callable[..., Out], stored: Path, by: str, rows: list[tuple[Any, ...]]
) -> None:
    data = _data(pbt, "--by", by)

    found = [(r["key"], r["turns"], r["input_tokens"], r["output_tokens"]) for r in data["rows"]]
    assert found == rows
    assert data["unknown_turns"] == 2
    assert data["rows"] == usage_summary.summary(get_db_path(stored), by)["rows"]


def test_since_is_included_and_until_is_not(pbt: Callable[..., Out], stored: Path) -> None:
    data = _data(
        pbt, "--by", "day", "--since", "2026-12-02T00:00:00Z", "--until", "2026-12-03T12:00:00Z"
    )
    assert [row["key"] for row in data["rows"]] == ["2026-12-02"]
    assert data["unknown_turns"] == 1  # the one at 12:00 of the third is not before it


def test_a_home_without_chats_has_no_rows(pbt: Callable[..., Out]) -> None:
    data = _data(pbt, "--by", "harness")
    assert data == {"by": "harness", "since": None, "until": None, "rows": [], "unknown_turns": 0}
    assert "turns with unknown use  0" in pbt("usage", "summary", "--by", "harness").stdout


@pytest.mark.parametrize("args", [("--by", "session"), ("--by", "day", "--since", "yesterday")])
def test_a_bad_option_is_a_config_error(pbt: Callable[..., Out], args: tuple[str, ...]) -> None:
    out = pbt("usage", "summary", *args, "--json")
    assert out.code == 1
    assert out.json()["error"]["code"] == "CONFIG_ERROR"
    assert "group_by" not in out.stdout
