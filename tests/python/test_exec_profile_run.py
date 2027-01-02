"""One order worked by an execution profile (Spec 44 section 13): what a run does in each case, its
three ends, a rerun after a crash at each step, its journal, and the dry run.

The venue is the scripted one of ``logic.profile_world``; nothing waits for a real clock.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from exec_algos import EvenSteps
from logic import caps_cases
from logic.profile_world import ACCOUNT, PARENT, START, SYMBOL, World, profile_text, quick

from vector_trading.connectors.errors import CallerGone
from vector_trading.connectors.models import Side
from vector_trading.services.execution import profile_choice, profile_report
from vector_trading.services.execution.errors import (
    ExecutionParentConflict,
    ExecutionProfileAlgo,
    ExecutionProfileInvalid,
    ExecutionProfileMissing,
    ExecutionRuleData,
    ExecutionRuleSlice,
    ExecutionRuleTime,
    ExecutionRuleVolume,
)
from vector_trading.services.execution.profile_choice import Pick
from vector_trading.services.execution.profile_journal import Asked, held_order
from vector_trading.services.execution.profile_run import look_gap
from vector_trading.services.execution.profiles import store

#: 09:00-11:30 and 13:00-14:30 in a zone seven hours ahead: 02:00-04:30 and 06:00-07:30 UTC.
HOURS = '{timezone: Asia/Ho_Chi_Minh, days: [mon, tue, wed, thu, fri], sessions: ["09:00-11:30", "13:00-14:30"]}'
SHORT = {
    "window": "30s",
    "pace": "10s",
    "after": "60s",
    "last_order_before": "10s",
    "share": "0.4",
    "rest_for": "5s",
}
SECOND = timedelta(seconds=1)


@contextmanager
def world_of(**story: Any) -> Iterator[World]:
    world = World(**story)
    try:
        yield world
    finally:
        world.close()


def kinds(world: World) -> list[str]:
    return [str(row["row"]).removeprefix("profile_") for row in world.journal()]


def waits(world: World) -> list[tuple[str, str]]:
    return [(r["code"], r["rule"]) for r in world.journal() if r["row"] == "profile_waits"]


def ended(world: World, state: str, code: str | None) -> Any:
    run = world.run()
    assert run is not None
    found = run.errors[-1]["code"] if run.errors else None
    assert (run.state, found) == (state, code), run.errors
    return run


# ---------------------------------------------------------------------- the look


@pytest.mark.parametrize(
    ("pace", "gap"), [("5s", 2), ("20s", 2), ("1m", 6), ("2m", 12), ("150s", 15), ("6h", 15)]
)
def test_a_look_is_a_tenth_of_the_pace_from_2_to_15_seconds(pace: str, gap: int) -> None:
    unit = {"s": 1, "m": 60, "h": 3600}[pace[-1]]
    assert look_gap(timedelta(seconds=int(pace[:-1]) * unit)) == gap * SECOND


@pytest.mark.parametrize(
    ("at_end", "before", "named"), [("last-order", "67s", 664.0), ("cancel", "none", 730.0)]
)
def test_a_run_looks_at_each_second_that_the_rules_name_whatever_that_distance_is(
    at_end: str, before: str, named: float
) -> None:
    """The time of the last order, or the second before the end where everything is taken back."""
    changes = {
        "window": "10m",
        "pace": "5m",
        "after": "731s",
        "at_end": at_end,
        "last_order_before": before,
        "share": "0.5",
        "cross_when_behind": "none",
    }
    with world_of(changes=changes, resting="none") as world:
        world.run()
    looked = {(at - world.start).total_seconds() for at in world.looks}
    assert named in looked
    gaps = [b - a for a, b in zip(world.looks, world.looks[1:], strict=False)]
    assert max(gaps) <= 15 * SECOND


# ---------------------------------------------------------------------- what happens while it runs


def test_a_rule_that_allows_nothing_makes_it_wait_with_one_row() -> None:
    with world_of(no_quote=((60, 180),)) as world:
        run = ended(world, "DONE", None)
    assert run.own.filled == 10
    # The quote is gone, then the run is behind and the largest slice of the minute is out.
    assert waits(world) == [
        ("EXEC_RULE_DATA", "data.max_quote_age"), ("EXEC_RULE_SLICE", "size.largest_slice"),
    ]  # fmt: skip


def test_no_volume_is_one_row_with_its_code() -> None:
    changes = {**SHORT, "volume_share": "{share: 0.1, over: 5m}", "first": "cross",
               "rest_for": "none", "cross_when_behind": "none"}  # fmt: skip
    with world_of(changes=changes, minute_volume=Decimal(4)) as world:
        run = ended(world, "EXPIRED", "EXEC_UNFILLED")
    assert run.own.filled == 2  # a tenth of 5 x 4
    assert ("EXEC_RULE_VOLUME", "size.volume_share") in waits(world)
    assert len(waits(world)) == len(set(waits(world)))


@pytest.mark.parametrize(
    ("fate", "code"), [("cap", "order_value"), ("orders cap", "max_orders_per_day")]
)
def test_a_cap_of_the_account_waits_for_the_next_slice(fate: str, code: str) -> None:
    with world_of(plan={("submit", 2): fate}) as world:
        run = ended(world, "DONE", None)
    refused = next(row for row in world.journal() if row["row"] == "profile_not_sent")
    after = next(send for send in world.sends if send.id > refused["client_order_id"])
    since = datetime.fromisoformat(refused["at"])
    minute = START + (since - START) // timedelta(minutes=1) * timedelta(minutes=1)
    assert after.at >= minute + timedelta(minutes=1)
    assert waits(world) == [("ORDER_CONSTRAINT", code)]
    assert run.own.filled == 10


def test_a_rejected_order_stops_the_run_with_the_code_of_the_venue() -> None:
    with world_of(plan={("submit", 2): "rejected"}) as world:
        run = ended(world, "STOPPED", "ORDER_REJECTED")
    assert len(world.sends) == 2 and run.own.rest == 0
    assert run.own.orders[-1].status == "REJECTED"


@pytest.mark.parametrize("finds", [False, True])
def test_a_send_whose_answer_is_late_is_waited_for(finds: bool) -> None:
    with world_of(plan={("submit", 2): "late"}, finds=finds, resting="all") as world:
        run = ended(world, "DONE", None)
    between = world.sends[2].at - world.sends[1].at
    assert between >= 20 * SECOND and run.own.filled == 10


def test_a_send_without_an_answer_is_read_for_90_seconds_and_shown_as_unknown() -> None:
    with world_of(plan={("submit", 2): "lost"}) as world:
        run = ended(world, "STOPPED", "ORDER_UNKNOWN")
    lost = world.sends[1]
    assert len(world.sends) == 2
    assert 90 * SECOND <= world.now - lost.at <= 92 * SECOND
    assert run.own.rest == lost.qty
    assert run.own.orders[-1].status == "UNKNOWN"


def test_a_cancel_without_an_answer_is_not_sent_again() -> None:
    with world_of(plan={("cancel", 1): "lost"}, resting="none") as world:
        run = ended(world, "STOPPED", "ORDER_UNKNOWN")
    assert [one for _, one in world.cancels] == [world.sends[0].id]
    assert len(world.sends) == 1 and run.own.rest == world.sends[0].qty


def test_a_fill_that_is_read_twenty_seconds_after_the_cancel_is_no_reason_for_a_last_order() -> (
    None
):
    """The example of EXP-R10: the cancel has no answer, then the order fills."""
    changes = {**SHORT, "share": "1", "window": "10s"}
    with world_of(changes=changes, resting="none", plan={("cancel", 1): "late"}) as world:
        fill = world.start + 24 * SECOND  # 19 s after the cancel

        def coming(place: Any = world.place) -> Any:
            def placed(*args: Any) -> Any:
                order = place(*args)
                order.coming = [(fill, order.qty)]
                return order

            return placed

        world.place = coming()  # type: ignore[method-assign]
        run = ended(world, "DONE", None)
    assert run.own.filled == 10 and len(world.sends) == 1


def test_a_halt_writes_nothing_any_more_and_shows_what_is_open() -> None:
    with world_of(halt_after=5, resting="none") as world:
        run = ended(world, "STOPPED", "CONNECTOR_HALTED")
    assert run.halted and len(world.sends) == 1 and world.cancels == []
    assert run.own.rest == 1


def test_a_stop_takes_the_open_order_back_and_waits_for_its_result() -> None:
    with world_of(stop_after=5, resting="none", plan={("cancel", 1): "late"}, finds=True) as world:
        run = ended(world, "STOPPED", "CANCELLED")
    assert len(world.cancels) == 1 and run.own.rest == 0
    assert world.now >= world.cancels[0][0] + 20 * SECOND
    assert run.errors[-1]["exit_code"] == 4


def test_a_venue_that_cannot_be_read_ends_the_run_in_time() -> None:
    """Nothing promises an endless wait, and nothing is said to be settled."""
    plan = {("read", n): "down" for n in range(3, 200)}
    with world_of(changes=SHORT, resting="none", plan=plan) as world:
        run = ended(world, "STOPPED", "ORDER_UNKNOWN")
    assert world.now <= world.start + 170 * SECOND
    assert run.own.rest > 0


# ---------------------------------------------------------------------- the three ends


def test_last_order_crosses_the_rest_once_when_the_open_order_is_settled() -> None:
    with world_of(resting="none", changes={"cross_when_behind": "none", "share": "1"}) as world:
        run = ended(world, "DONE", None)
    last = world.sends[-1]
    assert last.at == world.start + timedelta(minutes=13) and last.qty == 10
    assert run.own.filled == 10 and not any(one.open for one in world.orders.values())


def test_last_order_leaves_a_rest_that_the_largest_slice_does_not_let_out() -> None:
    with world_of(resting="none", changes={"cross_when_behind": "none"}) as world:
        run = ended(world, "EXPIRED", "EXEC_UNFILLED")
    assert run.own.filled == 2 and run.rest == 8


@pytest.mark.parametrize(
    ("at_end", "state", "code"), [("cancel", "EXPIRED", "EXEC_UNFILLED"), ("leave", "DONE", None)]
)
def test_cancel_and_leave_take_the_order_back_and_send_no_other(
    at_end: str, state: str, code: str | None
) -> None:
    changes = {"at_end": at_end, "last_order_before": "none", "cross_when_behind": "none"}
    with world_of(resting="none", changes=changes) as world:
        run = ended(world, state, code)
        report = profile_report.of_run(world.ground(), run)
    assert not any(one.open for one in world.orders.values())
    assert all(send.at < world.start + timedelta(minutes=14) for send in world.sends)
    assert report["execution_profile"]["rest_qty"] == "10" and report["state"] == state


@pytest.mark.parametrize("at_end", ["last-order", "cancel", "leave"])
def test_every_order_is_back_a_second_before_a_break_and_the_end(at_end: str) -> None:
    """Decided at 11:26 by the clock of the market, over the break from 11:30 to 13:00."""
    changes = {
        "hours": HOURS, "before_close": "5m", "at_end": at_end,
        "last_order_before": "1m" if at_end == "last-order" else "none",
        "cross_when_behind": "none", "rest_for": "1m",
    }  # fmt: skip
    start = datetime(2026, 1, 5, 4, 26, tzinfo=UTC)
    with world_of(resting="none", changes=changes, start=start) as world:
        world.run()
    breaks = datetime(2026, 1, 5, 4, 30, tzinfo=UTC), datetime(2026, 1, 5, 6, 0, tzinfo=UTC)
    end = datetime(2026, 1, 5, 6, 10, tzinfo=UTC)
    back = dict((one, at) for at, one in world.cancels)
    for send in world.sends:
        assert not breaks[0] <= send.at < breaks[1] and send.at < end
        closes = breaks[0] if send.at < breaks[0] else end
        if send.id in back:
            assert back[send.id] <= closes - SECOND
    assert breaks[0] - SECOND in back.values()
    assert ("EXEC_RULE_TIME", "timing.hours") in waits(world)


# ---------------------------------------------------------------------- checked before anything


def refused(world: World, error: type[Exception], code: str) -> Exception:
    with pytest.raises(error) as caught:
        world.run()
    assert caught.value.code == code  # type: ignore[attr-defined]
    assert world.journal() == [] and world.sends == [] and world.cancels == []
    return caught.value


def test_each_code_refuses_before_a_row_or_an_order() -> None:
    with world_of() as world:
        store.discard(world.settings, store.LOCAL, "try", None)
        refused(world, ExecutionProfileMissing, "EXEC_PROFILE_MISSING")
    with world_of() as world:
        folder = world.home / "execution-profiles"
        for path in (folder if folder.exists() else world.home).rglob("*.yaml"):
            path.chmod(0o600)
            path.write_text(profile_text(share="0.5"))
        refused(world, ExecutionProfileInvalid, "EXEC_PROFILE_INVALID")
    with world_of(start=datetime(2026, 1, 5, 7, 40, tzinfo=UTC), changes={"hours": HOURS}) as world:
        refused(world, ExecutionRuleTime, "EXEC_RULE_TIME")
    with world_of(qty=Decimal(4)) as world:
        refused(world, ExecutionRuleSlice, "EXEC_RULE_SLICE")
    with world_of(changes={"volume_share": "{share: 0.1, over: 5m}"}, minute_volume=None) as world:
        error = refused(world, ExecutionRuleVolume, "EXEC_RULE_VOLUME")
        assert "vth data follow" in str(error)
    for seed in (0, 1):  # an old quote, and none
        with world_of(no_quote=((0, 60),), seed=seed) as world:
            refused(world, ExecutionRuleData, "EXEC_RULE_DATA")


class OtherMajor(EvenSteps):
    version = "2.0.0"


class NoSteps(EvenSteps):
    contract_revision = 1


@pytest.mark.parametrize("algo", [OtherMajor, NoSteps])
def test_an_algorithm_that_does_not_fit_is_exec_profile_algo(
    algo: type[EvenSteps],
) -> None:
    with world_of(algo=algo) as world:
        refused(world, ExecutionProfileAlgo, "EXEC_PROFILE_ALGO")


# ---------------------------------------------------------------------- the journal and a rerun


def test_the_first_row_holds_all_that_the_run_started_with() -> None:
    with world_of(changes=SHORT) as world:
        stored = store.stored(world.settings, store.LOCAL, "try", "1.0.0")
        world.run()
        first = world.journal()[0]
    told = first["execution_profile"]
    assert stored is not None and first["row"] == "profile_plan"
    assert (told["id"], told["version"], told["sha256"], told["from"]) == (
        "local/try", "1.0.0", stored.sha256, "order",
    )  # fmt: skip
    assert told["values"]["timing"]["pace"] == "10s" and len(told["values"]) >= 4
    assert first["algorithm"] == {"name": "even-steps", "version": "1.0.0"}
    assert first["decision"]["at"] == "2026-01-05T09:00:00Z" and Decimal(first["decision"]["price"])
    assert first["price_unit"] == "USDT"


STEPS = [
    (port, number, how)
    for port, hows in (
        ("row", ("dies", "dies after")),
        ("submit", ("dies", "dies after line", "dies after")),
        ("cancel", ("dies", "dies after")),
        ("read", ("dies",)),
        ("fills", ("dies",)),
        ("quote", ("dies",)),
    )
    for how in hows
    for number in range(1, {"row": 9, "cancel": 4}.get(port, 5))
]


@pytest.mark.parametrize("step", STEPS, ids=lambda step: "-".join(map(str, step)).replace(" ", "-"))
def test_a_rerun_after_a_crash_at_each_step_sends_the_rest_once(step: tuple[str, int, str]) -> None:
    port, number, how = step
    with world_of(changes=SHORT, plan={(port, number): how}, resting="drawn", seed=3) as world:
        run = world.to_the_end()
        rows = world.journal()
    assert world.attempts == 2
    assert sum((one.filled for one in world.orders.values()), Decimal(0)) == run.own.filled <= 10
    for send in world.sends:
        assert sum(filled + rest for _, filled, rest, _ in send.before) + send.qty <= 10
    first = [row for row in rows if row["row"] == "profile_plan"]
    assert len(first) == 1 and first[0]["price_unit"] == "USDT"
    if how == "dies after line":  # nobody knows whether it was sent, and nothing else goes out
        assert run.state == "STOPPED" and run.own.rest == world.sends[-1].qty
        assert run.errors[-1]["code"] == "ORDER_UNKNOWN" and len(world.sends) == number
    else:
        assert run.state in ("DONE", "EXPIRED") and run.own.rest == 0


def crashed(world: World) -> None:
    """The process died while its second order was open."""
    assert world.run() is None and len(world.sends) == 2
    world.plan = {}


MID = {"plan": {("submit", 2): "dies after"}}


def test_a_rerun_follows_the_version_of_its_first_row() -> None:
    with world_of(**MID) as world:
        crashed(world)
        world.install(version="1.1.0", pace="5m", share="0.5")
        run = ended(world, "DONE", None)
    assert run.started.chosen.version == "1.0.0" and run.plan.pace == timedelta(minutes=1)
    assert run.attempt == 2 and max(send.qty for send in world.sends) <= 2


def test_another_profile_or_another_order_under_the_same_parent_id_is_a_conflict() -> None:
    with world_of(**MID) as world:
        crashed(world)
        world.install(version="1.1.0")
        before = len(world.journal()), len(world.cancels)
        for pick in (
            Pick("local/try", "1.1.0", None, "order"),
            Pick("local/b", None, None, "order"),
        ):
            with pytest.raises(ExecutionParentConflict):
                world.run(pick=pick)
        world.qty = Decimal(11)
        with pytest.raises(ExecutionParentConflict):
            world.run()
        assert (len(world.journal()), len(world.cancels)) == before and len(world.sends) == 2


def test_without_a_parent_id_the_same_command_goes_on_with_the_run_that_died() -> None:
    with world_of(**MID) as world:
        assert world.run(parent_id=None) is None
        world.plan = {}
        run = world.run(parent_id=None)
        assert run is not None and run.attempt == 2
        again = world.run(parent_id=None)  # that one has ended: this is a new order
        assert again is not None and again.attempt == 1
        assert again.started.parent_id != run.started.parent_id


#: Two slices of five in a minute: each is a passive order that fills whole while it rests.
TWO = {
    **SHORT, "window": "60s", "pace": "30s", "after": "90s", "share": "0.5", "rest_for": "30s",
    "cross_when_behind": "none",
}  # fmt: skip


def dies_after(kind: str) -> dict[tuple[str, int], str]:
    """The plan by which the process of ``TWO`` dies right after its first row ``kind``."""
    for number in range(1, 40):
        plan = {("row", number): "dies after"}
        with world_of(changes=TWO, resting="all", plan=plan) as world:
            assert world.run() is None
            if kinds(world)[-1] == kind:
                return plan
    raise AssertionError(f"no run dies after the row {kind}")


@pytest.mark.parametrize("later", [1, 40])
def test_a_rerun_goes_on_after_an_order_that_is_settled(later: int) -> None:
    """Behaviour 6 of #1407: what a settled order of an earlier attempt filled counts in the interval
    in which it was read, and in none after it."""
    with world_of(changes=TWO, resting="all", plan=dies_after("settled")) as world:
        assert world.run() is None
        world.plan, world.now = {}, world.now + later * SECOND
        ended(world, "DONE", None)
    assert [send.qty for send in world.sends] == [5, 5]


@pytest.mark.parametrize("plan", [{}, {("submit", 1): "dies after"}], ids=["live", "rerun"])
def test_an_order_that_only_a_look_up_says_is_filled_holds_no_later_one_back(
    plan: dict[tuple[str, int], str],
) -> None:
    """Behaviour 6 of #1407: the list of fills is behind, so only the look-up says that the order is
    filled. What it filled counts in the interval of that answer, not in every later one."""
    story = {"finds": True, "named": True, "lag": 3600.0, "resting": "all", "plan": plan}
    with world_of(changes=TWO, **story) as world:
        if plan:
            assert world.run() is None
            world.plan, world.now = {}, world.now + SECOND
        ended(world, "DONE", None)
    assert [send.qty for send in world.sends] == [5, 5]


@pytest.mark.parametrize("halt_after", [None, 2], ids=["looks", "halt"])
def test_a_row_is_not_older_than_the_fill_that_it_tells_of(halt_after: int | None) -> None:
    """A rerun dates what a row says is filled by the time of the row, so that is a time after the read
    that saw it, not before it. The read of a halt is one of those."""
    slow = {("fills", number): "slow" for number in range(1, 40)}
    # With this seed fills come while a look reads.
    with world_of(changes=TWO, resting="all", plan=slow, seed=13, halt_after=halt_after) as world:
        assert world.run() is not None
    told = [row for row in world.journal() if row["row"] in ("profile_filled", "profile_settled")]
    assert told
    for row in told:
        by = datetime.fromisoformat(row["at"]) + SECOND  # a row's time is cut to the second
        own = [qty for _, id, qty, at in world.fills if id == row["client_order_id"] and at <= by]
        assert sum(own) >= Decimal(row["filled_qty"]), row


def removed(world: World) -> None:
    store.discard(world.settings, store.LOCAL, "try", "1.0.0")


def stored_with_other_content(world: World) -> None:
    removed(world)
    world.install(share="0.5")


def changed_on_the_disk(world: World) -> None:
    (path,) = world.home.glob("execution-profiles/local/try/1.0.0.yaml")
    path.write_text(path.read_text("utf-8").replace("pace: 1m", "pace: 2m"), encoding="utf-8")


@pytest.mark.parametrize(
    ("what", "code"),
    [
        (removed, "EXEC_PROFILE_MISSING"),
        (stored_with_other_content, "EXEC_PROFILE_INVALID"),
        (changed_on_the_disk, "EXEC_PROFILE_INVALID"),
    ],
)
@pytest.mark.parametrize("pick", ["local/try", "try"])
@pytest.mark.parametrize("parent_id", ["p1", None])
def test_a_rerun_without_its_profile_takes_its_orders_back_and_stops(
    what: Callable[[World], None], code: str, pick: str, parent_id: str | None
) -> None:
    """It settles what is open, sends nothing new and stops with the code of its profile."""
    with world_of(**MID, resting="none") as world:
        assert world.run(parent_id=parent_id) is None
        world.plan = {}
        (open_one,) = [one for one in world.orders.values() if one.open]
        sends, cancels = len(world.sends), len(world.cancels)
        what(world)
        wanted = profile_choice.wanted(world.settings, ACCOUNT, pick)
        run = world.run(pick=wanted, parent_id=parent_id)
        assert run is not None and (run.state, run.errors[-1]["code"]) == ("STOPPED", code)
        assert len(world.sends) == sends and run.own.rest == 0
        assert [name for _, name in world.cancels[cancels:]] == [open_one.id]
        assert run.attempt == 2 and not any(one.open for one in world.orders.values())


def test_a_rerun_without_its_profile_writes_nothing_after_a_halt() -> None:
    with world_of(**MID, resting="none") as world:
        crashed(world)
        removed(world)
        before = len(world.sends), len(world.cancels)
        world.halt_after = 0
        run = ended(world, "STOPPED", "CONNECTOR_HALTED")
        assert (len(world.sends), len(world.cancels)) == before and run.own.rest > 0


def test_a_rerun_goes_on_when_the_same_content_is_stored_again() -> None:
    with world_of(**MID) as world:
        crashed(world)
        removed(world)
        world.install()
        ended(world, "DONE", None)


def test_an_unfinished_run_of_yesterday_is_ended_and_the_next_command_is_the_new_order() -> None:
    """Its latest end is over: the command settles it, sends nothing, and says what it filled."""
    with world_of(**MID, resting="none") as world:
        assert world.run(parent_id=None) is None
        world.plan, world.now = {}, world.now + timedelta(days=1)
        sends = len(world.sends)
        old = world.run(parent_id=None)
        assert old is not None and (old.state, old.attempt) == ("EXPIRED", 2)
        assert old.errors[-1]["code"] == "EXEC_UNFILLED"
        assert len(world.sends) == sends and not any(one.open for one in world.orders.values())
        new = world.run(parent_id=None)
        assert new is not None and new.attempt == 1 and len(world.sends) > sends
        assert new.started.parent_id != old.started.parent_id


def test_a_rerun_without_its_algorithm_settles_what_is_open_and_stops() -> None:
    class Newer(EvenSteps):
        version = "1.1.0"

    with world_of(**MID, resting="none") as world:
        crashed(world)
        world.algo = Newer
        run = ended(world, "STOPPED", "EXEC_PROFILE_ALGO")
    assert len(world.sends) == 2 and len(world.cancels) == 2 and run.own.rest == 0


def test_two_processes_never_work_one_run() -> None:
    from vector_trading.services.execution.profile_journal import held_by_one

    with world_of() as world:
        (world.home / "connectors").mkdir(exist_ok=True)
        with held_by_one(world.home, ACCOUNT, "p1"), pytest.raises(ExecutionParentConflict):
            world.run()
        assert world.sends == []


def test_only_a_command_for_the_same_order_and_profile_is_held_back() -> None:
    """The named version, where the choice came from and zeros after the point make no other
    order."""
    with world_of() as world:
        home, asked, pick = world.home, world.asked, world.pick
        with held_order(home, asked, pick, None):
            for same in (
                (replace(asked, qty=Decimal("10.0")), pick),
                (asked, Pick("local/try", "1.0.0", None, "account")),
            ):
                with (
                    pytest.raises(ExecutionParentConflict, match="works this order"),
                    held_order(home, *same, None),
                ):
                    pass
            for other, by in (
                (replace(asked, qty=Decimal(12)), pick),
                (replace(asked, side=Side.SELL), pick),
                (replace(asked, symbol="BBB"), pick),
                (replace(asked, limit_price=Decimal(99)), pick),
                (replace(asked, account="fake:other"), pick),
                (asked, Pick("local/other", None, None, "order")),
            ):
                with held_order(home, other, by, None):
                    pass
            with held_order(home, asked, pick, "p2"):  # it names its run
                pass
        with held_order(home, asked, pick, None):
            pass  # free again, and no file stays
        assert list((home / "connectors").glob("*.lock")) == []


def test_a_command_in_the_second_in_which_the_run_of_its_order_ended_sends_nothing() -> None:
    """Both derive one id. The run was stopped with the whole order left, and the command without
    a parent id does not go on with it."""
    with world_of(changes=SHORT, stop_after=0) as world:
        first = world.run(parent_id=None)
        assert first is not None and first.state == "STOPPED" and world.sends == []
        world.stop_after = world.stopped_at = None
        with pytest.raises(ExecutionParentConflict, match="its run has ended"):
            world.run(parent_id=None)
        assert world.sends == []
        world.now += SECOND
        run = world.run(parent_id=None)
        assert run is not None and run.state == "DONE"
        assert run.started.parent_id != first.started.parent_id


# ---------------------------------------------------------------------- the dry run


TEN = {"window": "10m", "pace": "1m", "share": "0.2"}


def dry(world: World, *, sent: int = 0, value: str = "0", **caps: Any) -> dict[str, Any]:
    """The report of a dry run on an account with these caps and these sends today."""
    ground = world.ground()
    service: Any = ground.service
    service.get_account = lambda target: {
        "max_orders_per_day": None, "max_notional_per_day": None, "caps_currency": "USDT", **caps,
    }  # fmt: skip
    service.sent_today = lambda target: (sent, Decimal(value))

    async def submit(target: str, order: Any, **more: Any) -> dict[str, Any]:
        assert more["dry_run"] is True
        return {"would_submit": True, "risk": {"checks": []}}

    service.submit = submit
    asked = Asked(ACCOUNT, SYMBOL, world.side, world.qty, world.limit)
    with quick(world):
        data = asyncio.run(profile_report.dry_run(ground, asked, world.pick, None))
    assert world.journal() == [] and world.sends == [] and world.looks == []
    return data


def test_a_dry_run_shows_the_schedule_and_writes_nothing() -> None:
    with world_of(changes=TEN) as world:
        data = dry(world)
    assert [row["qty"] for row in data["slices"]] == ["1"] * 10
    assert [row["due_at"][11:16] for row in data["slices"]] == [f"09:0{n}" for n in range(10)]
    told = data["execution_profile"]
    assert told["latest_end"] == "2026-01-05T09:14:00Z" and len(told["rules"]) == 14
    assert told["orders_per_day"] is None and told["value_per_day"] is None
    assert data["errors"] == [] and data["slices"][0]["would_submit"] is True


@pytest.mark.parametrize(("cap", "fits"), [(12, False), (14, True)])
def test_the_orders_of_the_day(cap: int, fits: bool) -> None:
    with world_of(changes=TEN) as world:
        data = dry(world, sent=4, max_orders_per_day=cap)
    row = {"day": "2026-01-05", "planned": 10, "sent": 4, "cap": cap, "fits": fits}
    assert data["execution_profile"]["orders_per_day"] == [row]
    said = profile_report.day_sentences(data)
    assert len(said) == (0 if fits else 1)
    assert fits or all(text in said[0] for text in ("10 orders", "4 were sent", "12", "a rest"))


def test_a_schedule_over_midnight_has_two_days_and_the_second_begins_with_0() -> None:
    start = datetime(2026, 1, 5, 23, 57, tzinfo=UTC)
    with world_of(changes=TEN, start=start) as world:
        data = dry(world, sent=4, max_orders_per_day=7, value="400", max_notional_per_day="700.05")
    told = data["execution_profile"]
    assert [(r["day"], r["planned"], r["sent"], r["fits"]) for r in told["orders_per_day"]] == [
        ("2026-01-05", 3, 4, True), ("2026-01-06", 7, 0, True),
    ]  # fmt: skip
    price = Decimal(data["reference_price"])
    rows = told["value_per_day"]
    assert [Decimal(row["planned"]) for row in rows] == [3 * price, 7 * price]
    assert [Decimal(row["sent"]) for row in rows] == [400, 0]
    assert [row["fits"] for row in rows] == [400 + 3 * price <= Decimal("700.05"), 7 * price <= 700]
    assert {row["currency"] for row in rows} == {"USDT"}


def test_a_value_that_does_not_fit_is_said_and_refuses_nothing() -> None:
    with world_of(changes=TEN) as world:
        data = dry(world, value="100", max_notional_per_day="1000")
    (row,) = data["execution_profile"]["value_per_day"]
    assert row["fits"] is False and data["errors"] == []
    (said,) = profile_report.day_sentences(data)
    assert row["planned"] in said and "100 " in said and "1000" in said


def test_a_dry_run_names_every_rule_that_would_refuse_now() -> None:
    with world_of(qty=Decimal(4), no_quote=((0, 60),), minute_volume=None,
                  changes={"volume_share": "{share: 0.1, over: 5m}"}) as world:  # fmt: skip
        data = dry(world)
    codes = [error["code"] for error in data["errors"]]
    assert codes == ["EXEC_RULE_SLICE", "EXEC_RULE_VOLUME", "EXEC_RULE_DATA"]
    with world_of(changes={"hours": HOURS}, start=datetime(2026, 1, 5, 7, 40, tzinfo=UTC)) as world:
        data = dry(world)
    assert [error["code"] for error in data["errors"]] == ["EXEC_RULE_TIME"] and data[
        "slices"
    ] == []


def test_a_sell_is_worked_the_same_way() -> None:
    with world_of(side=Side.SELL, changes=SHORT) as world:
        assert ended(world, "DONE", None).own.filled == 10


def test_a_dry_run_of_a_rerun_counts_an_order_that_was_answered_as_filled() -> None:
    """The process died after the row `profile_sent`: no row settles the order, and it counts whole."""
    changes = SHORT | {
        "window": "10s",
        "share": "1",
        "first": "cross",
        "rest_for": "none",
        "cross_when_behind": "none",
    }
    with world_of(changes=changes, plan={("row", 4): "dies after"}) as world:
        assert world.run() is None and kinds(world)[-1] == "sent"
        assert [send.qty for send in world.sends] == [10]
        with quick(world):
            ground = world.ground()
            data = asyncio.run(profile_report.dry_run(ground, world.asked, world.pick, PARENT))
    assert (data["filled_qty"], data["unfilled_qty"], data["slices"]) == ("10", "0", [])


# -- what the connector service has for a run --------------------------------------------------------


@pytest.fixture
def desk() -> Iterator[caps_cases.Desk]:
    made = caps_cases.Desk()
    made.caps(max_order_value=Decimal(1_000_000))
    yield made
    made.close()


def hand(desk: caps_cases.Desk, order_id: str, qty: str = "1") -> None:
    order = {"client_order_id": order_id, "symbol": caps_cases.SYMBOL, "qty": qty, "side": "BUY"}
    order |= {"type": "LIMIT", "limit_price": "10.00"}
    caps_cases.RUN(desk.service.submit(caps_cases.TARGET, order, dry_run=False))


def test_a_cancel_that_its_caller_gave_up_is_not_sent(desk: caps_cases.Desk) -> None:
    hand(desk, "run-0001")
    sent = desk.writes()
    with pytest.raises(CallerGone, match="was not sent") as refused:
        caps_cases.RUN(desk.service.cancel(caps_cases.TARGET, "run-0001", abandoned=lambda: True))
    assert refused.value.code == "CANCELLED" and desk.writes() == sent
    caps_cases.RUN(desk.service.cancel(caps_cases.TARGET, "run-0001", abandoned=lambda: False))
    assert desk.writes() == sent + 1


def test_a_cancel_without_a_predicate_asks_nobody(desk: caps_cases.Desk) -> None:
    """Also when the service has one of its own: an order left open is the risky side."""
    hand(desk, "run-0001")
    desk.service._abandoned = lambda: True
    sent = desk.writes()
    caps_cases.RUN(desk.service.cancel(caps_cases.TARGET, "run-0001"))
    assert desk.writes() == sent + 1


def test_the_orders_of_today_and_their_value(desk: caps_cases.Desk) -> None:
    assert desk.service.sent_today(caps_cases.TARGET) == (0, 0)
    hand(desk, "run-0001")
    hand(desk, "run-0002", "2.5")
    assert desk.service.sent_today(caps_cases.TARGET) == (2, Decimal(35))
    desk.now += timedelta(days=1)
    assert desk.service.sent_today(caps_cases.TARGET) == (0, 0)


@pytest.mark.parametrize(
    ("finds", "named", "answers"),
    [(False, False, (False, False)), (True, False, (True, False)), (True, True, (True, True))],
)
def test_which_orders_a_connector_can_look_up(
    finds: bool, named: bool, answers: tuple[bool, bool]
) -> None:
    async def find_order(self: Any, client_order_id: str, **known: Any) -> None:
        raise AssertionError("no venue call")

    extra: dict[str, Any] = {"find_order": find_order} if finds else {}
    venue = type("Finds", (caps_cases.Venue,), extra | {"names_by_client_id": named})
    made = caps_cases.Desk(venue)
    try:
        for unanswered, answer in zip((False, True), answers, strict=True):
            got = made.service.finds_orders(caps_cases.TARGET, unanswered=unanswered)
            assert got is answer, (finds, named, unanswered)
    finally:
        made.close()
