"""The alerts of a live session (Spec 30 section 14, LIV-R20): it waits, it is back, it stopped.

The first tests hand changes to :class:`LiveAlerts` in front of the real alert store and move a fake
clock. The next ones run whole sessions on the :class:`World` of the runner's own tests, and the
last ones real processes on a scratch home with the in-memory venue. No test opens a socket.
"""

from __future__ import annotations

import json
import math
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st
from logic.every import PHASES
from logic.live_world import Feeds

from tests.cli import test_live_process as processes
from tests.cli.test_live_process import Shared, launch, posix, until, want_of
from tests.cli.test_live_process import world as shared  # noqa: F401 - a fixture
from tests.cli.test_live_session import (  # noqa: F401 - _clean is a fixture of this module too
    KEY,
    Minutes,
    World,
    _clean,
    a_world,
    at,
    down,
)
from vector_trading.connectors.credentials import AccountDocument
from vector_trading.connectors.models import Environment
from vector_trading.connectors.service import AccountRef
from vector_trading.services import (
    follows,
    live,
    live_alerts,
    live_feed,
    live_process,
    live_session_base,
    live_wait,
)
from vector_trading.services.alert_check import connector_alerts
from vector_trading.services.alerts import AlertStore
from vector_trading.services.live_alerts import TOLD_AFTER, LiveAlerts
from vector_trading.services.live_journal import Journal
from vector_trading.services.live_session_base import STOPPED, Change, Files
from vector_trading.services.live_want import Want
from vector_trading.services.settings import load_settings

ROOT = Path(__file__).resolve().parents[2]
REF = AccountRef.parse(KEY)
T0 = datetime(2026, 12, 7, 10, 0, tzinfo=UTC)
SHM = Path("/dev/shm")  # noqa: S108 - mkdtemp makes a private folder in it
MEMORY = SHM if os.access(SHM, os.W_OK) else None
ASLEEP = 3600.0  # the thread that looks does not wake during a test
VENUE_WORDS = "<html>bad gateway at 10.1.2.3, order 991122</html>"


class Desk:
    """One session as :class:`LiveAlerts` sees it: a clock, an account file and who asked."""

    def __init__(self, home: Path, look_every: float = ASLEEP) -> None:
        self.home, self.now, self.asked = home, T0, False
        self.signed_in: datetime | None = T0 - timedelta(hours=8)
        self.ends = T0
        self.stored = True
        self.store = AlertStore(home / "data" / "vt.sqlite", self.clock)
        self.alerts = LiveAlerts(
            self.store,
            home,
            REF,
            self.clock,
            asked=lambda: self.asked,
            document=self.document,
            look_every=look_every,
        )

    def clock(self) -> datetime:
        return self.now

    def document(self) -> AccountDocument | None:
        if not self.stored:
            return None
        return AccountDocument(
            connector=REF.connector,
            account=REF.account,
            environment=Environment.SANDBOX,
            created_at=T0,
            updated_at=T0,
            authenticated_at=self.signed_in,
            session={"expires_at": self.ends.isoformat()},
        )

    def wait(self, **delta: float) -> None:
        """Time passes, and the thread looks."""
        self.now += timedelta(**delta)
        self.alerts.look()

    def waits(self, reason: str) -> None:
        self.alerts(Change("waiting", KEY, self.now, VENUE_WORDS, reason=reason))

    def back(self, reason: str) -> None:
        self.alerts(Change("back", KEY, self.now, "The session goes on.", reason=reason))

    def stops(self, code: str, message: str = "The session ended.") -> None:
        self.alerts(Change("stopped", KEY, self.now, message, code=code))

    def items(self) -> list[dict[str, Any]]:
        """The alerts, oldest first."""
        return list(reversed(self.store.list(limit=200)["items"]))

    def kinds(self) -> list[str]:
        return [item["kind"] for item in self.items()]


@pytest.fixture
def desk(tmp_path: Path) -> Iterator[Desk]:
    made = Desk(tmp_path / "home")
    yield made
    made.alerts._over.set()


def only(items: list[Any], count: int = 1) -> Any:
    """The one item, or all ``count`` of them; any other number fails by an assertion."""
    assert len(items) == count, items
    return items[0] if count == 1 else items


def state(desk: Desk, **values: Any) -> None:
    path = Files(desk.home, REF).state
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({**live_session_base.EMPTY, "v": 1, "state": "running", **values}))


# -- the table of the kinds ------------------------------------------------------------------------


@pytest.mark.parametrize("reason", ["VENUE", "SETTLING"])
def test_a_venue_that_is_away_is_told_after_five_minutes_and_its_return_once(
    desk: Desk, reason: str
) -> None:
    """The example of LIV-R20: away from 10:00 to 10:12, with a look every few seconds."""
    state(desk, session="l_1", dataset="btc-1h", bar={"at": "2026-12-07T09:00:00Z"})
    desk.waits(reason)
    for _ in range(59):
        desk.wait(seconds=5)
    assert desk.kinds() == []  # 4 min 55 s
    desk.wait(seconds=5)
    waits = only(desk.items())
    for _ in range(84):
        desk.wait(seconds=5)
    desk.back(reason)
    first, second = only(desk.items(), 2)
    assert first == waits
    assert {key: waits[key] for key in waits if key not in ("id", "read", "read_at")} == {
        "kind": "live_session_waiting",
        "severity": "warning",
        "subject": "binance-demo:main waits",
        "message": "The venue has not answered since 10:00 UTC. Nothing is sent. The session goes "
        "on by itself when it answers, and ends after 24 hours.",
        "time": "2026-12-07T10:05:00Z",
        "count": 1,
        "ref": KEY,
        "link": "/live/accounts?account=binance-demo:main",
        "details": {
            "account": KEY,
            "session": "l_1",
            "reason": reason,
            "bar": "2026-12-07T09:00:00Z",
        },
    }
    assert (second["kind"], second["severity"]) == ("live_session_back", "info")
    assert second["subject"] == "binance-demo:main trades again"
    assert second["message"] == (
        "The session came back at 10:12 UTC. Bars that closed meanwhile were not traded."
    )
    assert second["details"] == waits["details"] and second["link"] == waits["link"]


def test_a_feed_that_is_quiet_names_its_dataset(desk: Desk) -> None:
    state(desk, session="l_1", dataset="btc-1h")
    desk.waits("FEED")
    desk.wait(minutes=5)
    item = only(desk.items())
    assert item["message"] == "No new bar of btc-1h since 10:00 UTC. Check: vth data follow --list"
    assert item["details"] == {"account": KEY, "session": "l_1", "reason": "FEED", "bar": None}


def test_a_short_wait_is_told_neither_at_its_begin_nor_at_its_end(desk: Desk) -> None:
    for reason in ("VENUE", "FEED", "SETTLING"):
        desk.waits(reason)
        desk.wait(minutes=4, seconds=59)
        desk.back(reason)
        desk.wait(minutes=20)  # nothing is left over that a later look could tell
    assert desk.kinds() == []


def test_a_wait_that_goes_on_under_another_name_is_one_wait(desk: Desk) -> None:
    """An order is settled by asking the venue: the 5 minutes run from the first of the two."""
    desk.waits("SETTLING")
    desk.wait(minutes=3)
    desk.waits("VENUE")
    desk.wait(minutes=2)
    desk.waits("SETTLING")
    desk.wait(minutes=30)
    desk.back("SETTLING")
    assert desk.kinds() == ["live_session_waiting", "live_session_back"]
    assert "since 10:00 UTC" in desk.items()[0]["message"]


def test_a_wait_for_something_else_begins_its_own_five_minutes(desk: Desk) -> None:
    desk.waits("VENUE")
    desk.wait(minutes=4)
    desk.waits("FEED")
    desk.wait(minutes=4)
    assert desk.kinds() == []
    desk.wait(minutes=1)
    item = only(desk.items())
    assert item["details"]["reason"] == "FEED" and "since 10:04 UTC" in item["message"]


@pytest.mark.parametrize(
    ("ends", "cause"),
    [(T0, "expired"), (T0 + timedelta(hours=1), "required")],
    ids=["the token ran out", "the venue refused a token that is alive"],
)
def test_a_lost_sign_in_is_told_at_once_and_once(desk: Desk, ends: datetime, cause: str) -> None:
    desk.ends = ends
    desk.waits("SIGN_IN")
    item = only(desk.items())
    assert (item["kind"], item["severity"]) == ("needs_sign_in", "warning")
    assert item["details"] == {"account": KEY, "environment": "SANDBOX", "cause": cause}
    # The same lost sign-in is met again: by the server's check, after a restart, at every look.
    desk.wait(minutes=10)
    desk.waits("SIGN_IN")
    assert desk.items() == [item]
    desk.signed_in = desk.now
    desk.back("SIGN_IN")
    assert desk.kinds() == ["needs_sign_in", "live_session_back"]
    desk.wait(minutes=1)
    desk.waits("SIGN_IN")  # the next lost sign-in is news
    assert [item["kind"] for item in desk.items()].count("needs_sign_in") == 1
    assert desk.items()[-1]["count"] == 2


def test_a_sign_in_that_ends_a_wait_for_the_venue_leaves_no_alert_of_the_venue(desk: Desk) -> None:
    desk.waits("VENUE")
    desk.wait(minutes=4)
    desk.waits("SIGN_IN")
    desk.wait(minutes=30)
    assert desk.kinds() == ["needs_sign_in"]


def test_an_account_that_was_removed_raises_no_sign_in_alert(
    desk: Desk, caplog: pytest.LogCaptureFixture
) -> None:
    desk.stored = False
    desk.waits("SIGN_IN")
    assert desk.kinds() == [] and caplog.text == ""


def test_a_session_that_came_back_from_a_crash_tells_so_without_a_waiting_alert(desk: Desk) -> None:
    desk.back("RESTART")
    item = only(desk.items())
    assert (item["kind"], item["details"]["reason"]) == ("live_session_back", "RESTART")


def test_the_second_return_needs_a_second_wait(desk: Desk) -> None:
    desk.waits("VENUE")
    desk.wait(minutes=6)
    desk.back("VENUE")
    desk.waits("VENUE")
    desk.wait(minutes=1)
    desk.back("VENUE")  # this one was short
    assert desk.kinds() == ["live_session_waiting", "live_session_back"]


def test_an_end_that_nobody_asked_for_names_its_code_and_the_way_back(desk: Desk) -> None:
    state(desk, session="l_1", bar={"at": "2026-12-07T09:00:00Z"})
    desk.stops("LIVE_SESSION_HALTED", "The account binance-demo:main is halted.")
    item = only(desk.items())
    assert (item["kind"], item["severity"]) == ("live_session_stopped", "critical")
    assert item["subject"] == "binance-demo:main stopped"
    assert item["message"] == (
        "The account binance-demo:main is halted. Code LIVE_SESSION_HALTED. "
        "Start it again with vth live start binance-demo:main"
    )
    assert item["details"] == {
        "account": KEY,
        "session": "l_1",
        "code": "LIVE_SESSION_HALTED",
        "bar": "2026-12-07T09:00:00Z",
    }


def test_only_a_stop_that_was_asked_for_is_quiet(desk: Desk) -> None:
    desk.asked = True
    desk.stops(STOPPED)
    assert desk.kinds() == []
    # A stop file that is there does not hide the error that really ended the session.
    desk.stops("LIVE_SESSION_ERROR")
    desk.asked = False
    desk.stops(STOPPED, "Stopped by a person.")
    first, second = only([item["message"] for item in _all(desk)], 2)
    assert "Code LIVE_SESSION_ERROR." in first
    assert "nobody asked vth to stop it. Code LIVE_SESSION_STOPPED." in second
    assert "Stopped by a person" not in second


def _all(desk: Desk) -> list[dict[str, Any]]:
    """Every alert, also one that a later one of its kind replaced: read from the count."""
    assert sum(item["count"] for item in desk.items()) == len(desk_log(desk))
    return desk_log(desk)


def desk_log(desk: Desk) -> list[dict[str, Any]]:
    return desk.store.kept  # type: ignore[attr-defined,no-any-return]


@pytest.fixture(autouse=True)
def _kept(monkeypatch: pytest.MonkeyPatch) -> None:
    """The store remembers each alert it wrote: an unread one is replaced by the next of its kind."""
    real = AlertStore.record

    def record(self: Any, *args: Any, **kwargs: Any) -> str | None:
        made = real(self, *args, **kwargs)
        if made is not None:
            newest = self.list(limit=1)["items"][0]
            self.kept = [*getattr(self, "kept", []), newest]
        return made

    monkeypatch.setattr(AlertStore, "record", record)


def test_an_end_closes_the_wait(desk: Desk) -> None:
    desk.waits("VENUE")
    desk.wait(minutes=4)
    desk.stops("LIVE_SESSION_FAILING")
    desk.wait(minutes=30)
    assert desk.kinds() == ["live_session_stopped"]


def test_no_alert_holds_the_words_of_the_venue(desk: Desk) -> None:
    """A wait's message can name what the venue said; none of the alerts of a wait takes it over."""
    for reason in ("VENUE", "SETTLING", "FEED", "SIGN_IN"):
        desk.waits(reason)
        desk.wait(minutes=6)
        desk.back(reason)
    told = json.dumps(desk_log(desk))
    assert len(desk_log(desk)) == 8  # a wait and a return for each
    for word in ("gateway", "10.1.2.3", "991122", "html"):
        assert word not in told


@pytest.mark.parametrize(
    "said",
    ["x " * 5000, "\u0661\u0000\u202e" * 400, "", "at /srv/data/secret.key", "a\nb\r\n" * 90],
    ids=["long", "odd", "empty", "a path", "lines"],
)
def test_the_code_and_the_way_back_are_kept_whatever_the_message_is(desk: Desk, said: str) -> None:
    desk.stops("LIVE_SESSION_ERROR", said)
    item = only(desk.items())
    assert item["message"].endswith(
        "Code LIVE_SESSION_ERROR. Start it again with vth live start binance-demo:main"
    )
    assert len(item["message"]) <= 280 and "\n" not in item["message"]
    assert "/srv/data" not in item["message"]


@pytest.mark.parametrize("found", [b"{", b"[]", b"\xff\xfe", None], ids=repr)
def test_an_alert_goes_out_without_a_state_file_that_can_be_read(
    desk: Desk, found: bytes | None
) -> None:
    if found is not None:
        state(desk)
        Files(desk.home, REF).state.write_bytes(found)
    desk.waits("FEED")
    desk.wait(minutes=5)
    desk.stops("LIVE_SESSION_ERROR")
    waits, stopped = only(desk.items(), 2)
    assert waits["message"] == "No new bar since 10:00 UTC. Check: vth data follow --list"
    assert (stopped["details"]["session"], stopped["details"]["bar"]) == (None, None)


# -- it never fails its caller ---------------------------------------------------------------------


@pytest.mark.parametrize("port", ["asked", "document", "record"])
def test_whatever_breaks_stays_here_and_is_logged(
    desk: Desk, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, port: str
) -> None:
    def broken(*args: Any, **kwargs: Any) -> Any:
        raise OSError(VENUE_WORDS)

    if port == "record":
        monkeypatch.setattr(AlertStore, "record", broken)
    else:
        monkeypatch.setattr(desk.alerts, f"_{port}", broken)
    raised = []
    for change in (
        lambda: desk.waits("SIGN_IN"),
        lambda: desk.waits("VENUE"),
        lambda: desk.wait(minutes=6),
        lambda: desk.back("VENUE"),
        lambda: desk.stops(STOPPED),
    ):
        try:
            change()
        except OSError as exc:
            raised.append(exc)
    assert raised == []
    assert "raised no alert: OSError" in caplog.text and "gateway" not in caplog.text


def test_a_store_that_cannot_be_written_fails_nobody(
    desk: Desk, caplog: pytest.LogCaptureFixture
) -> None:
    (desk.home / "data" / "vt.sqlite").mkdir(parents=True)
    desk.waits("VENUE")
    desk.wait(minutes=6)
    desk.stops("LIVE_SESSION_ERROR")
    assert "the live_session_waiting alert of binance-demo:main was not written" in caplog.text
    assert "the live_session_stopped alert of binance-demo:main was not written" in caplog.text


def test_a_thread_looks_at_the_clock_and_ends_with_the_session(tmp_path: Path) -> None:
    """Nothing calls ``look`` here: a wait has one change only, at its begin."""
    desk = Desk(tmp_path / "home", look_every=0.01)
    desk.waits("VENUE")
    thread = desk.alerts._thread
    assert thread is not None and thread.daemon
    desk.now += timedelta(minutes=5)
    until(lambda: desk.kinds() == ["live_session_waiting"], 20)
    desk.back("VENUE")
    desk.waits("FEED")
    assert desk.alerts._thread is thread
    desk.stops("LIVE_SESSION_ERROR")
    thread.join(20)
    assert not thread.is_alive()


def test_the_runner_looks_often_enough() -> None:
    assert timedelta(minutes=5) == TOLD_AFTER and 0 < live_alerts.LOOK_SECONDS <= 15


# -- LIV-R20 ---------------------------------------------------------------------------------------

REASONS = ("VENUE", "SETTLING", "FEED", "SIGN_IN")
LENGTHS = (1, 40, 299, 300, 301, 720, 4000)
steps = st.one_of(
    st.tuples(st.just("wait"), st.sampled_from(REASONS)),
    st.tuples(st.just("time"), st.sampled_from(LENGTHS)),
    st.tuples(st.just("back"), st.booleans()),  # whether the person signed in meanwhile
    st.tuples(st.just("restart"), st.just(None)),
)
ends = st.sampled_from(
    [("LIVE_SESSION_STOPPED", True), ("LIVE_SESSION_STOPPED", False), ("LIVE_SESSION_HALTED", True),
     ("LIVE_SESSION_FAILING", False)]
)  # fmt: skip
rule = settings(
    max_examples=int(os.environ.get("LOGIC_CASES", "60")),
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture],
)


def expected(story: list[tuple[str, Any]], end: tuple[str, bool]) -> list[str]:
    """What the table of Spec 30 section 14.2 allows for ``story``, worked out from its waits."""
    told: list[str] = []
    waits_for, lasted, known, sign_in_told = None, 0, False, False
    for what, value in story:
        if what == "time":
            before, lasted = lasted, lasted + value
            if waits_for in ("venue", "feed") and before < 300 <= lasted:
                told.append("live_session_waiting")
                known = True
        elif what == "wait":
            wanted = {"VENUE": "venue", "SETTLING": "venue", "FEED": "feed"}.get(value, "person")
            if wanted == waits_for:
                continue
            waits_for, lasted = wanted, 0
            if wanted == "person":
                known = True
                if not sign_in_told:
                    told.append("needs_sign_in")
                    sign_in_told = True
        elif what == "restart" or waits_for is not None:
            if known or what == "restart":
                told.append("live_session_back")
            if what == "back" and value:
                sign_in_told = False
            waits_for, known = None, False
    code, asked = end
    return told if code == "LIVE_SESSION_STOPPED" and asked else [*told, "live_session_stopped"]


@rule
@given(story=st.lists(steps, max_size=10), end=ends)
def test_liv_r20_one_alert_for_each_change(
    story: list[tuple[str, Any]], end: tuple[str, bool]
) -> None:
    """LIV-R20 over any order of waits, returns, restarts and time, and each kind of end."""
    home = Path(tempfile.mkdtemp(prefix="vth-live-alerts-", dir=MEMORY))
    desk = Desk(home)
    waits_for = None
    try:
        for what, value in story:
            if what == "time":
                for part in (value // 2, value - value // 2):  # many looks tell no more than one
                    desk.wait(seconds=part)
                desk.wait(seconds=0)
            elif what == "wait":
                desk.waits(value)
                waits_for = value
            elif what == "restart":
                desk.back("RESTART")
                waits_for = None
            elif waits_for is not None:
                desk.now += timedelta(seconds=1)
                if value:
                    desk.signed_in = desk.now
                desk.back(waits_for)
                waits_for = None
                desk.now += timedelta(seconds=1)
        desk.asked = end[1]
        desk.stops(end[0])
        desk.wait(hours=1)
        desk.store.list(limit=0)
        found = [item["kind"] for item in getattr(desk.store, "kept", [])]
        assert found == expected(story, end)
    finally:
        desk.alerts._over.set()
        shutil.rmtree(home, ignore_errors=True)


# -- whole sessions --------------------------------------------------------------------------------


def telling(world: World) -> LiveAlerts:
    """The alerts of the sessions of ``world``, as the process of a session makes them."""
    want = Want(world.home, REF, clock=world.clock)
    made = live_process._alerts(
        world.settings, REF, world.clock, lambda: live_process._stop_wanted(want, world.files, 0)
    )
    world.changes = SimpleNamespace(append=made)  # type: ignore[assignment]
    return made


def alerts_of(world: World) -> list[dict[str, Any]]:
    return list(reversed(AlertStore(world.settings.db_path, world.clock).list()["items"]))


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path / "home")


def test_a_session_that_loses_its_venue_for_twelve_minutes_tells_twice(world: World) -> None:
    """Eight reads fail; the person hears of one wait and one return."""
    told = telling(world)
    fails = down(world)
    tries: list[datetime] = []

    def away(request: Any) -> None:
        tries.append(world.clock())
        fails(request)

    world.on_request = away
    seen: list[list[str]] = []

    def look() -> None:
        world.until(lambda: told._what == "venue")
        told.look()
        seen.append([item["kind"] for item in alerts_of(world)])

    story = [
        ("00:06", look),
        ("00:08", look),
        ("00:13", look),
        ("00:14", lambda: setattr(world, "on_request", lambda request: None)),
    ]
    ended = world.play("00:55", story)
    assert ended["counts"]["decided"] == 1 and len(set(tries)) >= 5
    assert seen == [[], ["live_session_waiting"], ["live_session_waiting"]]
    waits, back, stopped = only(alerts_of(world), 3)
    assert f"since {tries[0]:%H:%M} UTC" in waits["message"]
    assert waits["details"]["session"] == ended["session"]
    assert back["kind"] == "live_session_back"
    # ``play`` ends it like a signal: nobody asked, so the person hears of it.
    assert (stopped["kind"], stopped["details"]["code"]) == ("live_session_stopped", STOPPED)


@pytest.mark.parametrize("trouble", ["cannot be written", "hangs"])
def test_a_store_in_trouble_never_reaches_the_session(
    world: World, monkeypatch: pytest.MonkeyPatch, trouble: str
) -> None:
    held, calls = threading.Event(), []

    def record(self: Any, *args: Any, **kwargs: Any) -> None:
        calls.append(args[0])
        if trouble == "hangs":
            held.wait(60)
        raise OSError("no space")

    monkeypatch.setattr(AlertStore, "record", record)
    monkeypatch.setattr(live_wait, "_TELL_SECONDS", 0.2)
    told = telling(world)
    world.on_request = down(world)

    def look() -> None:
        world.until(lambda: told._what == "venue")
        threading.Thread(target=told.look, daemon=True).start()
        world.until(lambda: bool(calls))

    story = [("00:08", look), ("00:10", lambda: setattr(world, "on_request", lambda request: None))]
    began = time.monotonic()
    try:
        ended = world.play("02:30", story)
    finally:
        held.set()
    assert ended["counts"]["decided"] == 3 and len(world.sends()) == 3
    assert calls[0] == "live_session_waiting" and time.monotonic() - began < 40


# -- a whole outage of the network -----------------------------------------------------------------


class Outage(Minutes):
    """A session whose dataset the real follow list keeps current, with the real alert store, all on
    one clock. ``away`` is when the network of the PC is gone: the feed gets no bar then, and the bars
    that closed come at once after it.
    """

    def __init__(self, root: Path, *away: tuple[datetime, datetime], fails: float = 6.6) -> None:
        super().__init__(root)
        self.away = away
        with follows._editing(self.settings) as items:
            items["feed"] = follows.Follow("feed", "2025-12-31T00:00:00Z")
        self.feeds = Feeds(self.settings, self.clock, self.online, self.write, fails=fails)
        #: The changes that the alerts have dealt with.
        self.dealt: list[Change] = []
        #: ``live status`` at each second in which its message was another one.
        self.said: list[dict[str, Any]] = []
        self._written = 0  # when the state file was written last
        self._store = AlertStore(self.settings.db_path, self.clock)
        self._teller = LiveAlerts(
            self._store, self.home, REF, self.clock,
            asked=lambda: True, document=lambda: None, look_every=ASLEEP,
        )  # fmt: skip
        self.changes = SimpleNamespace(append=self._change)  # type: ignore[assignment]

    def online(self, moment: datetime) -> bool:
        return not any(since <= moment < until for since, until in self.away)

    def _change(self, change: Change) -> None:
        self._teller(change)
        self.dealt.append(change)

    def alerts(self) -> list[tuple[datetime, str]]:
        """When each alert was raised, and its kind."""
        kept = getattr(self._store, "kept", [])
        return [(datetime.fromisoformat(item["time"]), item["kind"]) for item in kept]

    def second(self) -> None:
        """The feed and the supervisor go on; every 5 s the alerts look at the wait."""
        self.feeds.tick()
        written = self.files.state.stat().st_mtime_ns if self.files.state.exists() else 0
        if written != self._written:  # the session said something new, and the alerts hear it first
            self._written = written
            wait = (self.files.read() or {}).get("wait") or {}
            if wait.get("message") != (self.said[-1] if self.said else {}).get("message"):
                self.said.append(wait)
            self.until(lambda: len(self.dealt) >= len(self.events_of("waiting", "resumed")))
        if self.clock().second % live_alerts.LOOK_SECONDS == 0:
            self._teller.look()

    def events_of(self, *kinds: str) -> list[tuple[str, datetime]]:
        """The lines of the session journal of these kinds, or all of them: what it is and when."""
        lines = Journal(self.home, REF).read()
        return [
            (line["event"], datetime.fromisoformat(line["at"]))
            for line in lines
            if line["event"] in kinds or not kinds
        ]

    def play(self, end: str, story: Any = (), **changes: Any) -> dict[str, Any]:
        with self.feeds.serving():
            ended = super().play(end, story, **{"poll": 5.0, **changes})
        self.until(lambda: bool(self.dealt) and self.dealt[-1].kind == "stopped")
        return ended


DAY = at("00:00")
Away = tuple[tuple[int, int], ...]
#: The network is away from 00:05 to 00:25, in seconds since 00:00.
TWENTY = ((300, 1500),)


@st.composite
def outages(draw: st.DrawFn) -> tuple[Away, float]:
    """Up to three outages that are over by 00:35, and how long a poll takes that gets no answer."""
    found, since = [], draw(st.integers(20, 600))
    for length in draw(st.lists(st.sampled_from([20, 60, 150, 400, 700, 1200]), max_size=3)):
        if since + length > 2100:
            break
        found.append((since, since + length))
        since += length + draw(st.integers(5, 400))
    return tuple(found), draw(st.sampled_from([0.5, 6.6, 58.0]))


def silences(world: Outage) -> list[tuple[float, float]]:
    """From the questions that the source got: when the last new bar came before each answer, and
    that answer, wherever more than the three intervals lie between them."""
    answers = [(moment - DAY).total_seconds() for moment, good in world.feeds.asked if good]
    found, bar_came = [], answers[0]
    for before, answer in pairwise(answers):
        if answer - bar_came > 180:
            found.append((bar_came, answer))
        if answer // 60 > before // 60:
            bar_came = answer
    return found


# One case is a session of 45 minutes, and the phase ``explain`` would make each of them slower.
@settings(rule, max_examples=math.ceil(rule.max_examples / 40), phases=PHASES)
@given(case=outages())
@example(case=(TWENTY, 6.6))
@example(case=(TWENTY, 58.0))
def test_liv_r20_an_outage_is_one_wait(case: tuple[Away, float]) -> None:
    """LIV-R20 over drawn outages: the feed is started again again and again meanwhile, and the session
    waits once for each time without an answer. A wait of five minutes is told once, and so is its end."""
    away, fails = case
    home = Path(tempfile.mkdtemp(prefix="vth-live-outage-", dir=MEMORY))
    world = Outage(
        home, *[(at_second(since), at_second(until)) for since, until in away], fails=fails
    )
    try:
        world.play("00:45")
        kinds = [kind for kind, _ in world.events_of()]
        moments = [moment for _, moment in world.events_of("waiting", "resumed")]
        waits = list(zip(moments[::2], moments[1::2], strict=True))
        seen = f"{len(waits)} waits: {[(f'{a:%T}', f'{b:%T}') for a, b in waits]}, {case}"
        assert kinds == ["started", *["waiting", "resumed"] * len(waits), "stopped"], seen
        # A bar is taken by the second look after it came, and a look is 5 s: 10 s are in between.
        silent = silences(world)
        sure = [one for one in silent if one[1] - one[0] > 195]
        assert len(sure) <= len(waits) <= len(silent), f"{seen}, silent {silent}"
        told: list[tuple[datetime, str]] = []
        for since, back in waits:
            assert any(
                180 < (since - at_second(came)).total_seconds() <= 195
                and 0 <= (back - at_second(answer)).total_seconds() <= 5
                for came, answer in silent
            ), f"{seen}, silent {silent}"
            if back - since >= TOLD_AFTER:
                told += [
                    (since + TOLD_AFTER, "live_session_waiting"), (back, "live_session_back")
                ]  # fmt: skip
        assert world.alerts() == told, seen
    finally:
        shutil.rmtree(home, ignore_errors=True)


def at_second(seconds: float) -> datetime:
    return DAY + timedelta(seconds=seconds)


def test_twenty_minutes_without_a_network_are_one_wait_and_two_alerts(tmp_path: Path) -> None:
    """The example of the rule, and the orders of it: those of a session whose feed was away."""
    world = Outage(tmp_path / "home", (at("00:05"), at("00:25")))
    shown: list[list[str]] = []
    look = ("00:12", lambda: shown.append([kind for _, kind in world.alerts()]))
    ended = world.play("00:30", [look])
    assert [kind for kind, _ in world.events_of()] == ["started", "waiting", "resumed", "stopped"]
    since, back = at_second(440), at_second(1630)  # 00:07:20 and 00:27:10
    assert [moment for _, moment in world.events_of("waiting", "resumed")] == [since, back]
    assert shown == [[]]
    assert world.alerts() == [
        (since + TOLD_AFTER, "live_session_waiting"),
        (back, "live_session_back"),
    ]
    assert world.minutes() == [0, 1, 2, 3, 4, 27, 28, 29]
    assert (ended["counts"]["decided"], ended["counts"]["skipped"]) == (8, 22)


def test_a_quiet_market_with_a_feed_that_answers_is_no_wait(tmp_path: Path) -> None:
    world = Outage(tmp_path / "home")
    world.closes = at("00:05")
    ended = world.play("00:40")
    assert [kind for kind, _ in world.events_of()] == ["started", "stopped"]
    assert world.alerts() == [] and world.minutes() == [0, 1, 2, 3, 4, 5]
    assert ended["counts"]["skipped"] == 0


def test_a_wait_says_what_is_true_and_keeps_its_begin_when_the_cause_changes(
    tmp_path: Path,
) -> None:
    """The network goes, then the server, then the entry of the list, then the list itself."""
    world = Outage(tmp_path / "home", (at("00:05"), at("00:40")))

    def unreadable() -> None:
        (world.settings.data_dir / follows.FOLDER / "list.json").write_text("{")

    story = [
        ("00:09", world.feeds.stop),
        ("00:10", lambda: follows.unfollow(world.settings, "feed")),
        ("00:11", unreadable),
    ]
    world.play("00:20", story)
    causes = [
        "its feed gets no data now and tries again by itself. Check the network of this PC; "
        "'vth data follow --list' shows the last error.",
        "no vth serve runs, so its feed does not either. Start vth serve; the feed then goes on by "
        "itself.",
        "nothing follows it. Run 'vth data follow feed' and keep vth serve running.",
        "the follow list cannot be read. See 'vth data follow --list'.",
    ]
    since = {"reason": "FEED", "since": "2026-01-01T00:07:20Z", "next_try": None}
    assert world.said[:4] == [
        {**since, "message": f"No bar of 'feed' came for 3 intervals: {cause}"} for cause in causes
    ]
    assert [kind for kind, _ in world.events_of()] == ["started", "waiting", "stopped"]
    assert world.alerts() == [(at_second(740), "live_session_waiting")]


@pytest.mark.parametrize("feed", ["running", "starting"])
def test_the_feed_of_another_dataset_says_nothing_of_this_one(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, feed: str
) -> None:
    other = "starting" if feed == "running" else "running"
    items = [{"dataset": "a", "state": other}, {"dataset": "feed", "state": feed}]
    monkeypatch.setattr(follows, "listing", lambda _: {"running": True, "items": items})
    why = live_feed.no_answer(load_settings({"VT_HOME": str(tmp_path)}), "feed", 3)
    assert (why is None) == (feed == "running"), why


# -- who asked for the end -------------------------------------------------------------------------


def test_what_counts_as_a_request_to_stop(world: World) -> None:
    want = Want(world.home, REF, clock=world.clock)
    options = world.options()
    plan = live_session_base.make_plan(world.settings, KEY, options, world.clock())

    def asked(rev: int) -> bool:
        return live_process._stop_wanted(want, world.files, rev)

    assert asked(1) is False  # no request at all
    rev = want.ask_running(options, plan, "user")["rev"]
    assert asked(rev) is False
    assert asked(rev - 1) is True  # a newer start
    kept = want.path.read_bytes()
    want.path.write_bytes(b"{")
    assert asked(rev) is False  # a damaged file asks for nothing
    world.files.stop.write_text("")
    assert asked(rev) is True
    world.files.stop.unlink()
    want.path.write_bytes(kept)
    live_process.stop(world.settings, KEY, actor="bot:analyst", clock=world.clock)
    world.files.stop.unlink(missing_ok=True)
    assert asked(rev) is True and asked(want_of(world)["rev"]) is True


@pytest.mark.parametrize(
    ("how", "kinds"),
    [
        ("ctrl-c", []),
        ("gone", []),
        ("stop", []),
        ("halt", ["live_halted", "live_session_stopped"]),
        ("error", ["live_session_stopped"]),
    ],
)
def test_a_session_in_front_tells_only_an_end_that_nobody_asked_for(
    shared: Shared,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    how: str,
    kinds: list[str],
) -> None:
    async def breaks(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError(VENUE_WORDS)

    found: list[Any] = []

    def work() -> None:
        found.append(processes.in_front(shared))

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    shared.until(lambda: bool(shared.events) or bool(found))
    if how == "ctrl-c":
        shared.cancel.cancel()
    elif how == "gone":
        shared.gone = True
    elif how == "stop":
        live_process.stop(shared.settings, KEY, clock=shared.clock)
    elif how == "halt":
        halting(shared)
    else:
        monkeypatch.setattr(live, "run_live", breaks)
        shared.tick(1)
    thread.join(30)
    assert found and found[0]["state"] == "stopped"
    items = alerts_of(shared)
    assert sorted(item["kind"] for item in items) == kinds
    assert "gateway" not in json.dumps(items)


def halting(world: World) -> None:
    store = AlertStore(world.settings.db_path, world.clock)
    world.service(lambda: True, on_alert=connector_alerts(store)).halt(KEY, "stop now")


# -- real processes --------------------------------------------------------------------------------


def program(name: str, *args: str) -> list[str]:
    code = (
        f"import sys; sys.path[:0] = [{str(ROOT)!r}, {str(ROOT / 'tests')!r}]; "
        f"from tests.python import venue_double; venue_double.serve_all(); "
        f"from tests.python import test_live_alerts as t; sys.exit(t.{name}(*sys.argv[1:]))"
    )
    return [sys.executable, "-c", code, *args]


def breaking(key: str) -> int:
    """The process of a session whose decision ends on an error that nobody knows."""

    async def breaks(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError(VENUE_WORDS)

    live.run_live = breaks  # type: ignore[assignment]
    return processes.runner(key)


def vth(home: Path, *args: str) -> dict[str, Any]:
    """``vth`` as a person types it: another process, with nothing injected."""
    env = {**os.environ, "VT_HOME": str(home), "VT_BOT_ID": ""}
    command = [sys.executable, "-m", "vector_trading.cli.main", *args, "--json"]
    done = subprocess.run(command, env=env, capture_output=True, timeout=100, check=False)
    assert done.returncode == 0, done.stdout
    answer: dict[str, Any] = json.loads(done.stdout)
    return answer["data"]


def unread(home: Path) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = vth(home, "alerts", "list", "--unread")["items"]
    return items


@posix
def test_a_process_that_ends_on_an_error_is_one_alert_and_a_stop_is_none(
    shared: Shared,  # noqa: F811
) -> None:
    launch(shared, command=lambda key: program("breaking", key))
    shared.tick(1)
    until(lambda: not shared.files.locked())
    until(lambda: not processes.processes(shared.home))
    item = only(unread(shared.home))
    assert (item["kind"], item["severity"], item["count"]) == (
        "live_session_stopped",
        "critical",
        1,
    )
    assert item["details"]["account"] == KEY
    assert item["details"]["code"] == "LIVE_SESSION_ERROR" == shared.status()["stop"]["code"]
    assert item["details"]["bar"] == shared.status()["bar"]["at"]
    assert item["message"].endswith(f"Start it again with vth live start {KEY}")
    assert "gateway" not in json.dumps(item) and str(shared.home) not in json.dumps(item)
    # The next session is stopped by a person: nothing is added.
    assert launch(shared)["state"] == "running"
    assert vth(shared.home, "live", "stop", KEY)["state"] == "stopped"
    until(lambda: not processes.processes(shared.home))
    assert unread(shared.home) == [item]


@posix
def test_a_signal_that_ends_a_process_is_told_and_a_dead_store_does_not_hold_it(
    shared: Shared,  # noqa: F811
) -> None:
    launch(shared)
    (process,) = processes.processes(shared.home)
    process.send_signal(signal.SIGTERM)
    until(lambda: not processes.processes(shared.home))
    item = only(unread(shared.home))
    assert item["kind"] == "live_session_stopped" and "nobody asked vth" in item["message"]
    # Now another program holds the store's file: the runner ends all the same.
    launch(shared)
    (process,) = processes.processes(shared.home)
    with closing(sqlite3.connect(shared.settings.db_path, isolation_level=None)) as conn:
        conn.execute("BEGIN IMMEDIATE")
        process.send_signal(signal.SIGTERM)
        until(lambda: not processes.processes(shared.home), 40)
        conn.execute("ROLLBACK")
    assert shared.status()["state"] == "waiting" and unread(shared.home) == [item]
