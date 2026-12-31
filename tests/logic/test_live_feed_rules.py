"""The rules of FINAL-7506 on the feed of a live session (Spec 33 section 14.9, Spec 27 section 4.2); a
failure starts with the rule.

``LIV-R32`` runs the real supervisor of the follow list, the real job of a feed and its real loop over a
scripted source. ``LIV-R33`` runs the real session in the world of ``logic.live_world``, where the process
dies at any step. What a rule expects is worked out from the questions that the source got, from the bars
that were in the dataset and from what was on disk, never from what the code says of itself.
"""

from __future__ import annotations

import math
import re
import shutil
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, NamedTuple

import pytest
from hypothesis import HealthCheck, given, settings
from python import venue_double

from logic import live_world
from logic.every import CASES, PHASES, Drawn, drawn, every
from logic.live_world import (
    DEATHS,
    HOUR,
    MEMORY,
    REF,
    START,
    T0,
    Feeds,
    Story,
    World,
    played,
)
from vector_trading.services import follows
from vector_trading.services.jobs import TERMINAL
from vector_trading.services.live_session_base import Files
from vector_trading.services.settings import load_settings

DAY = datetime(2026, 1, 1, tzinfo=UTC)


@pytest.fixture(autouse=True)
def installed(monkeypatch: pytest.MonkeyPatch) -> None:
    venue_double.serve(monkeypatch, *venue_double.CLASSES.values())
    live_world.resolved.cache_clear()  # another file on this worker serves classes of its own


# -- LIV-R32 ---------------------------------------------------------------------------------------


class Network(NamedTuple):
    """What happens to one followed dataset. The times are seconds since the server came up."""

    away: tuple[tuple[int, int], ...] = ()  # when the source answers nothing
    breaks: tuple[int, ...] = ()  # the first question after it ends the job with an unknown error
    restarts: tuple[int, ...] = ()  # when the server is stopped; the next one comes 20 s later
    fails: float = 6.6  # how long a question takes that gets no answer
    pushed: bool = False  # whether the source pushes its bars
    step: int = 1  # how often the supervisor looks
    end: int = 1800


def network_of(rng: Drawn) -> Network:
    away, since = [], 0
    for _ in range(rng.choice((1, 1, 2, 3))):
        since += rng.randint(0, 40) * 10
        until = since + rng.choice((5, 30, 60, 200, 700, 1200))
        away.append((since, until))
        since = until + 1
    return Network(
        tuple(away),
        breaks=tuple(rng.randint(0, 1500) for _ in range(rng.choice((0, 0, 1, 2)))),
        restarts=tuple(sorted(rng.randint(30, 1500) for _ in range(rng.choice((0, 0, 1, 2))))),
        fails=rng.choice((0.0, 6.6, 58.0)),
        pushed=rng.choice((False, False, True)),
        step=rng.choice((1, 4, 7)),
    )


Look = tuple[float, dict[str, Any], str, str | None]


def looks_of(case: Network, home: Path) -> list[Look]:
    """Every look of the supervisor: when it was, what the list shows, and what it must show: the
    state and the error, from the questions that the source got."""
    config = load_settings({"VT_HOME": str(home)}).ensure()
    (config.data_dir / "feed.parquet").write_bytes(b"")
    with follows._editing(config) as items:
        items["feed"] = follows.Follow("feed", "2026-01-01T00:00:00Z")
    now, breaks, restarts = 0.0, list(case.breaks), list(case.restarts)
    looks: list[Look] = []

    def clock() -> datetime:
        return DAY + timedelta(seconds=now)

    def reached(at: datetime) -> bool:
        seconds = (at - DAY).total_seconds()
        if breaks and seconds >= min(breaks):
            breaks.remove(min(breaks))
            raise RuntimeError("nobody knows this error")
        return not any(since <= seconds < until for since, until in case.away)

    def shown() -> dict[str, Any]:
        (item,) = follows.listing(config)["items"]
        return item

    while now < case.end:
        feeds = Feeds(config, clock, reached, fails=case.fails, pushed=case.pushed)
        error: str | None = None
        with feeds.serving():
            while now < case.end and not (restarts and now >= restarts[0]):
                feeds.tick()
                began, job = feeds.jobs[-1]
                asked = [answered for at, answered in feeds.asked if at >= began]
                if asked:
                    error = None if asked[-1] else "the source could not be reached."
                if job.state in TERMINAL and began < clock():  # one that ends at once is seen next
                    error = job.error["message"] if job.error else error
                    state = "waiting"
                else:
                    state = "running" if asked and asked[-1] else "starting"
                looks.append((now, shown(), state, error))
                now += case.step
        if restarts:
            restarts.pop(0)
        looks.append((now, shown(), "stopped", None))
        now += 20
    return looks


def r32(case: Network) -> list[Look]:
    home = Path(tempfile.mkdtemp(prefix="vth-live-feed-", dir=MEMORY))
    try:
        looks = looks_of(case, home)
    finally:
        shutil.rmtree(home, ignore_errors=True)
    for now, item, state, error in looks:
        found = (item["state"], item["error"])
        assert found == (state, error), (
            f"LIV-R32: {found} at {now:g} s, expected {(state, error)}\n{case}"
        )
        assert (item["next_try"] is not None) == (state == "waiting"), (now, item)
    return looks


#: Started again after 109 s, no answer for 20 minutes: the first outage of the 24-hour run.
OUTAGE = Network(((0, 1195),))

rule = settings(
    # A case is half an hour of looks, and the gate asks for its number of cases itself.
    max_examples=math.ceil(CASES / 20),
    deadline=None,
    database=None,
    phases=PHASES,
    suppress_health_check=[HealthCheck.too_slow],
)


@rule
@given(case=drawn(network_of))
def test_liv_r32_a_feed_without_an_answer_is_not_at_work(case: Network) -> None:
    """LIV-R32 over outages, ends of the job, restarts of the server, polls and pushes."""
    r32(case)


@pytest.mark.parametrize("fails", [6.6, 58.0], ids=["refused at once", "a dead line"])
@pytest.mark.parametrize("pushed", [False, True], ids=["polled", "pushed"])
def test_a_feed_that_is_started_again_is_not_running(fails: float, pushed: bool) -> None:
    """The example of the rule: the job starts five times and more, and none of it is ``running``."""
    looks = r32(OUTAGE._replace(fails=fails, pushed=pushed, end=1700))
    away = {item["state"] for now, item, *_ in looks if now < 1195}
    assert away == {"starting", "waiting"}, away
    assert looks[-2][1]["state"] == "running" and looks[-2][1]["restarts"] >= 2


# -- LIV-R33 ---------------------------------------------------------------------------------------

LINE = re.compile(
    r"bar (\S+) skipped it closed while the process of the session was away"
    r"|bars (\S+) to (\S+) skipped (\d+) bars closed while the process of the session was away"
)
CALLS = {"state": 14, "line": 6, "reserve": 4, "audit": 4, "account": 4, "submit": 4, "sleep": 12}


def crash_of(rng: Drawn) -> Story:
    """A session that dies up to four times, for minutes or for bars."""
    plan = {}
    for _ in range(rng.randint(1, 4)):
        port = rng.choice(sorted(CALLS))
        plan[(port, rng.randint(1, CALLS[port]))] = rng.choice(DEATHS)
    since = START + 60 + rng.randint(0, 30) * 300  # a start needs a sign-in
    return Story(
        plan,
        orders=rng.choice((1, 1, 2)),
        bars=rng.choice((3, 4, 6)),
        away=((since, since + rng.choice((1500, 4000))),) if rng.randint(0, 3) == 0 else (),
        out=((since, since + rng.choice((3000, 9000))),) if rng.randint(0, 3) == 0 else (),
        step=rng.choice((1500, 900)),
        down=rng.choice((5, 200, HOUR, 2 * HOUR, 3 * HOUR + 600)),
    )


def hours(text: str) -> int:
    return int((datetime.fromisoformat(text) - T0).total_seconds()) // HOUR


def named(line: str) -> list[int]:
    """The bars that a line of the log names; its number must be theirs."""
    found = LINE.fullmatch(line)
    assert found is not None, line
    if found[1]:
        return [hours(found[1])]
    bars = list(range(hours(found[2]), hours(found[3]) + 1))
    assert len(bars) == int(found[4]) > 1, line
    return bars


def r33(world: World) -> list[list[int]]:
    """Every bar that closed since the start is either dealt with by the session or named as one that
    nobody saw; ``counts.skipped`` holds each of those once. The bars of each line, in order."""
    events = world.book.events
    why = f"\n{world.story}\n" + "\n".join(str(tuple(event)) for event in events)
    dealt: dict[int, set[str]] = {}
    lines: list[list[int]] = []
    again: list[int] = []  # the bars of a line whose process died before the state had their number
    last_start = 0.0
    for event in events:
        if event.what == "start":
            last_start = event.at
        elif event.what == "state" and event.bar > 0 and event.said[1] is not None:
            dealt.setdefault(event.bar, set()).add(event.said[1])
        elif event.what == "unseen":
            bars = named(event.said)
            assert not again or bars[: len(again)] == again, f"LIV-R33: {again} are lost{why}"
            again = bars
        elif event.what == "skipped" and again:
            lines.append(again)
            again = []
    unseen = [bar for bars in lines for bar in bars]
    assert not again, f"LIV-R33: {again} were named and never counted{why}"
    assert len(unseen) == len(set(unseen)), f"LIV-R33: a bar is named twice in {lines}{why}"
    assert not set(unseen) & set(dealt), f"LIV-R33: {lines} were seen, too{why}"
    last = max([*unseen, *dealt, world.newest(last_start) if world.book.start else 0])
    stored = Files(world.home, REF).read()
    assert stored is not None, why
    # A process that died before it wrote its state had no session: the next one begins it.
    missing = set(range(hours(stored["started_at"]) + 1, last + 1)) - set(unseen) - set(dealt)
    assert not missing, f"LIV-R33: nobody names {sorted(missing)}{why}"
    skipped = len(unseen) + sum("skipped" in states for states in dealt.values())
    assert stored["counts"]["skipped"] == skipped, (
        f"LIV-R33: skipped is {stored['counts']['skipped']}, expected {skipped}{why}"
    )
    acted = {event.bar for event in events if event.what in ("decide", "reserve", "submit")}
    assert not acted & set(unseen), f"LIV-R33: {acted & set(unseen)} is decided{why}"
    return lines


#: The example of the rule: gone after the bar 2 was decided, and back when 3 to 5 are there.
AWAY = Story({("sleep", 5): "dies before"}, orders=1, bars=7, step=1500, down=3 * HOUR)


@every(
    drawn(crash_of),
    AWAY,
    parts=2,
)
def test_liv_r33_a_bar_that_was_not_seen_is_counted_once(story: Story) -> None:
    """LIV-R33 over deaths before and after every write, every request and every pause."""
    with played(story) as world:
        r33(world)


@pytest.mark.parametrize("death", DEATHS)
def test_a_second_death_around_the_count_names_every_bar_and_counts_none_twice(death: str) -> None:
    """The process comes back, and dies again at each write of its state in turn: before the count is
    on disk, after it, and before a bar comes between the two."""
    lines, twice = set(), 0
    for write in range(1, 12):
        plan = {("sleep", 5): "dies before", ("state", write): death}
        with played(Story(plan, orders=1, bars=9, down=3 * HOUR)) as world:
            lines.add(tuple(map(tuple, r33(world))))
            twice += len([event for event in world.book.events if event.what == "unseen"]) > len(
                r33(world)
            )
    assert len(lines) > 2, lines
    assert (twice > 0) == (death == "dies before"), twice
