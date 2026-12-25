"""Records runs of the real execution runtime for the TLA+ model (``proofs/tla/ExecRun.tla``), one
event per line: ``PYTHONPATH=tests:. python3 -m logic.exec_record <dir>``.

Every attempt is a process of its own. Where a run says that it dies, the process kills itself with
SIGKILL, and the next attempt finds only what is on disk."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, NamedTuple

from logic.exec_adapter import EXTERNAL
from logic.exec_world import Plan, World


class Story(NamedTuple):
    algo: str
    slices: int
    plan: Plan
    starts: int = 1  # under the plan; one more start follows, in which nothing goes wrong


# The rows of a calm run of two slices, in order: where a process dies after a journal row.
ROWS = ("plan", "started", "priced_0", "slice_0", "priced_1", "slice_1", "last")

STORIES: dict[str, Story] = {
    "calm": Story("twap", 2, {}, 0),
    **{
        f"dies_after_row_{row}": Story("twap", 2, {("row", n): "dies after"})
        for n, row in enumerate(ROWS, 1)
    },
    **{f"dies_after_send_{n - 1}": Story("twap", 2, {("submit", n): "dies after"}) for n in (1, 2)},
    "dies_before_the_plan_row": Story("twap", 2, {("row", 1): "dies before"}),
    "dies_in_the_plan_row": Story("twap", 2, {("row", 1): "torn"}),
    "dies_in_a_priced_row": Story("twap", 2, {("row", 3): "torn"}),
    "dies_in_a_slice_row": Story("twap", 2, {("row", 4): "torn"}),
    "dies_three_times": Story(
        "vwap",
        3,
        {("submit", 1): "dies after", ("row", 5): "dies after", ("submit", 4): "dies before"},
        3,
    ),
    "dies_after_a_cancel": Story(EXTERNAL, 2, {("cancel", 1): "dies after"}),
    "dies_after_the_cancel_row": Story(EXTERNAL, 2, {("row", 5): "dies after"}),
    "other_content": Story(
        "twap", 2, {("submit", 1): "dies after", ("start", 2): "other content"}, 2
    ),
    "cap": Story("twap", 3, {("submit", 2): "cap"}),
    "venue_error": Story("twap", 2, {("submit", 1): "refused"}),
    "no_answer_but_sent": Story("twap", 2, {("submit", 1): "no answer"}),
    "no_answer_and_lost": Story("twap", 2, {("submit", 1): "lost"}),
    "call_hangs": Story("twap", 2, {("submit", 1): "interrupted"}),
    "market_data_fails": Story("vwap", 2, {("snapshot", 2): "refused"}),
    "halt": Story(EXTERNAL, 3, {("submit", 2): "halt"}),
    # the child before still rests: nothing may cancel it after the halt
    "halt_before_a_slice": Story(EXTERNAL, 3, {("sleep", 1): "halt"}),
    "halt_while_cancelling_before_a_slice": Story(EXTERNAL, 3, {("cancel", 1): "halted"}),
    "halt_after_the_last_child": Story("limit", 1, {("sleep", 1): "halt"}),
    "halt_while_cancelling": Story("limit", 1, {("cancel", 1): "halted"}),
    "cancel_fails": Story(EXTERNAL, 2, {("cancel", 1): "refused"}),
    "cancel_comes_too_late": Story("limit", 1, {("cancel", 1): "fills"}),
    "fills_in_time": Story("limit", 1, {("open_orders", 1): "fills"}, 0),
    "algorithm_refuses": Story("twap", 2, {("decide", 2): "refuse"}),
    "algorithm_fails": Story("twap", 2, {("decide", 2): "raise"}),
    "algorithm_changes_the_child": Story("twap", 2, {("decide", 2): "wrong child"}),
    "algorithm_finishes_early": Story("twap", 2, {("decide", 2): "finish"}),
    # each wait before a submit passes the window's end: the child is held back
    "market_data_slow": Story("market", 1, {("snapshot", 1): "slow"}, 1),
    "algorithm_slow": Story("twap", 2, {("decide", 3): "slow"}, 1),
    "cancel_slow": Story(EXTERNAL, 2, {("cancel", 1): "slow"}, 1),
    "journal_slow": Story("market", 1, {("row", 3): "slow"}, 1),
    # the window ends inside the connector service: the child was handed over in time
    "service_slow": Story("limit", 1, {("submit", 1): "slow"}, 1),
    # the algorithm refuses when the window is over: the child before is cancelled all the same
    "refuses_after_the_window": Story(
        EXTERNAL, 2, {("snapshot", 3): "slow", ("decide", 3): "refuse"}, 1
    ),
    # the venue says that it knows no such order, which rests all the same
    "cancel_unknown": Story("limit", 1, {("cancel", 1): "unknown"}),
    "no_answer_and_unread": Story(
        "limit", 1, {("submit", 1): "no answer", ("fills", 1): "refused"}
    ),
    # what an earlier attempt sent: the price, the fills and the orders that rest
    "touch_moved": Story("best-bid-ask", 2, {("submit", 1): "dies after"}),
    "touch_moved_before_the_send": Story("best-bid-ask", 2, {("row", 3): "dies after"}),
    "done_then_after_the_window": Story("market", 1, {("start", 2): "slow"}, 2),
    "rests_after_the_window": Story(
        "limit", 1, {("submit", 1): "dies after", ("start", 2): "slow"}, 2
    ),
    "rests_after_the_window_and_halted": Story(
        "limit",
        1,
        {("submit", 1): "dies after", ("start", 2): "slow", ("open_orders", 1): "halt"},
        2,
    ),
}


def play(name: str, killed: bool = True) -> World:
    algo, slices, plan, starts = STORIES[name]
    return World(algo, slices, plan, killed=killed).play(starts)


def record() -> dict[str, list[dict[str, Any]]]:
    """The events of every run, the same each time."""
    return {name: play(name).events for name in STORIES}


def main(folder: Path) -> None:
    for name, events in record().items():
        lines = "".join(json.dumps(event) + "\n" for event in events)
        (folder / f"{name}.ndjson").write_text(lines, encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
