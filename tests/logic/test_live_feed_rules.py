"""The rules of FINAL-7506 on the feed of a live session (Spec 33 section 14.9, Spec 27 section 4.2); a
failure starts with the rule.

``LIV-R32`` runs the real supervisor of the follow list, the real job of a feed and its real loop over a
scripted source. What a rule expects is worked out from the questions that the source got, never from
what the code says of itself.
"""

from __future__ import annotations

import math
import shutil
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, NamedTuple

import pytest
from hypothesis import HealthCheck, given, settings

from logic.every import CASES, PHASES, Drawn, drawn
from logic.live_world import MEMORY, Feeds
from vector_trading.services import follows
from vector_trading.services.jobs import TERMINAL
from vector_trading.services.settings import load_settings

DAY = datetime(2026, 1, 1, tzinfo=UTC)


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
