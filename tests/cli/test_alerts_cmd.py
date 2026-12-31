"""``vth alerts list`` and ``alerts read``: the text and JSON of Spec 30 section 14.7.

Every call runs on a temporary home.
"""

import json
import shutil
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from vector_trading.cli.main import root_command
from vector_trading.cli.runner import Shared, run_in_process
from vector_trading.services.alerts import AlertStore
from vector_trading.services.settings import load_settings

ROOT = Path(__file__).resolve().parents[2]
SCHEMAS = ROOT / "vector_trading" / "cli" / "schemas"
ALPHAS = ROOT / "alphas"


def clock_at(minute: int) -> Callable[[], datetime]:
    return lambda: datetime(2026, 12, 6, 9, minute, tzinfo=UTC)


@pytest.fixture
def two(home: Path) -> Path:
    """The two alerts of the example in section 14.7."""
    db = home / "data" / "vt.sqlite"
    AlertStore(db, clock_at(1)).record(
        "live_halted",
        "critical",
        "binance:main",
        "binance:main",
        "/connectors?account=binance:main",
        "binance:main halted",
        "New orders are refused until someone resumes the account on the PC.",
        {"account": "binance:main", "environment": "LIVE", "reason": "halted from work phone"},
    )
    AlertStore(db, clock_at(2)).record(
        "paper_stopped",
        "info",
        "p_406287ca",
        "p_406287ca",
        "/paper",
        "Paper session p_406287ca stopped",
        "Stopped by its controls (cli) after 1204 bars; equity 8578.57.",
        {"session": "p_406287ca", "alpha": "mom_demo", "reason": "stopped", "by": "cli",
         "error": None, "equity": 8578.57, "bars": 1204},
    )  # fmt: skip
    return home


def valid(envelope: dict[str, Any]) -> dict[str, Any]:
    document = json.loads((SCHEMAS / f"{envelope['schema']}.json").read_text("utf-8"))
    problems = [e.message for e in Draft202012Validator(document).iter_errors(envelope)]
    assert not problems, problems
    data: dict[str, Any] = envelope["data"]
    return data


def ok(out: Any) -> dict[str, Any]:
    assert out.code == 0, out.stderr + out.stdout
    return valid(out.json())


def test_list_text_is_a_table_and_a_counts_line(pbt: Callable[..., Any], two: Path) -> None:
    out = pbt("alerts", "list", "--limit", "1")
    assert out.code == 0, out.stderr
    assert out.stdout == (
        "ID    TIME                  SEVERITY  KIND           READ  SUBJECT\n"
        "al_2  2026-12-06T09:02:00Z  info      paper_stopped  no    "
        "Paper session p_406287ca stopped\n"
        "unread  2  total  2  next  al_2\n"
    )


def test_list_json(pbt: Callable[..., Any], two: Path) -> None:
    data = ok(pbt("alerts", "list", "--json"))
    assert (data["unread"], data["total"], data["worst"]) == (2, 2, "critical")
    assert (data["newest"], data["next"]) == ("al_2", None)
    assert [item["id"] for item in data["items"]] == ["al_2", "al_1"]
    assert data["items"][0]["details"]["equity"] == 8578.57


def test_the_badge_call_has_counts_and_no_items(pbt: Callable[..., Any], two: Path) -> None:
    assert ok(pbt("alerts", "list", "--limit", "0", "--json")) == {
        "unread": 2,
        "total": 2,
        "worst": "critical",
        "newest": "al_2",
        "by_severity": {"info": 1, "warning": 0, "critical": 1},
        "next": None,
        "items": [],
    }
    assert pbt("alerts", "list", "--limit", "0").stdout == "unread  2  total  2  next  -\n"


def test_read_one_then_mark_all_read(pbt: Callable[..., Any], two: Path) -> None:
    one = ok(pbt("alerts", "read", "al_1", "--json"))
    assert one == {"marked": 1, "unread": 1, "worst": "info", "newest": "al_2"}
    assert [i["id"] for i in ok(pbt("alerts", "list", "--unread", "--json"))["items"]] == ["al_2"]
    rest = pbt("alerts", "read", "al_2", "--through")
    assert rest.stdout == "marked  1  unread  0\n"
    done = ok(pbt("alerts", "read", "al_2", "--through", "--json"))
    assert done == {"marked": 0, "unread": 0, "worst": None, "newest": "al_2"}


def test_before_gives_the_next_page(pbt: Callable[..., Any], two: Path) -> None:
    data = ok(pbt("alerts", "list", "--before", "al_2", "--json"))
    assert [i["id"] for i in data["items"]] == ["al_1"]


def test_an_empty_home(pbt: Callable[..., Any], home: Path) -> None:
    assert ok(pbt("alerts", "list", "--json")) == {
        "unread": 0,
        "total": 0,
        "worst": None,
        "newest": None,
        "by_severity": {"info": 0, "warning": 0, "critical": 0},
        "next": None,
        "items": [],
    }
    assert pbt("alerts", "list").stdout == "(none)\nunread  0  total  0  next  -\n"


def test_an_unknown_id_is_alert_not_found(pbt: Callable[..., Any], two: Path) -> None:
    out = pbt("alerts", "read", "al_40", "--json")
    assert out.code == 1
    assert out.json()["error"] == {
        "code": "ALERT_NOT_FOUND",
        "message": "no alert al_40: it was deleted or replaced by a newer alert",
        "details": {"id": "al_40"},
    }
    text = pbt("alerts", "read", "al_40")
    assert text.code == 1 and "ALERT_NOT_FOUND" in text.stderr and text.stdout == ""


@pytest.mark.parametrize(
    "argv",
    [
        ("alerts", "read", "40"),
        ("alerts", "list", "--limit", "201"),
        ("alerts", "list", "--limit", "-1"),
        ("alerts", "list", "--before", "x"),
    ],
)
def test_a_bad_id_or_limit_is_a_config_error(
    pbt: Callable[..., Any], two: Path, argv: tuple[str, ...]
) -> None:
    out = pbt(*argv, "--json")
    assert out.code == 1 and out.json()["error"]["code"] == "CONFIG_ERROR"


def test_the_gateway_runs_both_commands(two: Path) -> None:
    shared = Shared(settings=load_settings({"VT_HOME": str(two)}))
    listed = run_in_process(root_command(), ["alerts", "list", "--limit", "1"], shared=shared)
    assert valid(listed)["newest"] == "al_2"
    argv = ["alerts", "read", "--through", "--", "al_2"]
    assert valid(run_in_process(root_command(), argv, shared=shared))["marked"] == 2


def test_a_backtest_leaves_an_alert_the_commands_show(pbt: Callable[..., Any], home: Path) -> None:
    shutil.copy(ALPHAS / "sample_momentum.py", home / "alphas" / "sample_momentum.py")
    assert pbt("data", "sample", "--bars", "300").code == 0
    run = pbt("backtest", "-a", "sample_momentum", "-d", "sample_panel", "--json")
    assert run.code == 0, run.stderr
    run_id = run.json()["data"]["run_id"]
    (item,) = ok(pbt("alerts", "list", "--json"))["items"]
    assert (item["kind"], item["ref"], item["link"]) == (
        "run_finished",
        run_id,
        f"/research/runs/{run_id}",
    )


def test_list_json_counts_the_unread_by_severity(pbt: Callable[..., Any], two: Path) -> None:
    data = ok(pbt("alerts", "list", "--limit", "1", "--json"))
    assert data["by_severity"] == {"info": 1, "warning": 0, "critical": 1}
    ok(pbt("alerts", "read", "al_1", "--json"))
    data = ok(pbt("alerts", "list", "--unread", "--json"))
    assert data["by_severity"] == {"info": 1, "warning": 0, "critical": 0}
