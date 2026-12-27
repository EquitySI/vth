"""The state of a live session that outlives its process (Spec 33 section 14.9).

The rules LIV-R7, LIV-R8 and LIV-R9, the standing request, the journal and the orders without a
known result. Each test states what it expects in its own words, never through a helper of the
code. The property tests read their number of cases from ``LOGIC_CASES``.
"""

from __future__ import annotations

import itertools
import json
import os
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st

from vector_trading.connectors.errors import ConnectorError, RateLimited
from vector_trading.connectors.send_journal import Reservation
from vector_trading.connectors.service import AccountRef
from vector_trading.errors import ConfigError
from vector_trading.services import live_session_base as base
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.live_errors import Action, Pauses, action
from vector_trading.services.live_journal import Journal, unanswered
from vector_trading.services.live_want import Want
from vector_trading.services.settings import load_settings

rule = settings(
    max_examples=int(os.environ.get("LOGIC_CASES", "200")),
    deadline=None,
    database=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture],
)
#: For a test whose every case writes files.
with_files = settings(rule, max_examples=int(os.environ.get("LOGIC_CASES", "50")))

KEY = "binance-demo:main"
REF = AccountRef.parse(KEY)
NOW = datetime(2026, 1, 1, 10, tzinfo=UTC)
AT = "2026-01-01T10:00:00Z"
OPTIONS = base.Options(KEY, 1000.0, alpha="steady", dataset="feed")
PLAN = base.Plan("feed", "100 decided bars", "steady", None, "binance_spot", {"weight": 0.2}, {})


@pytest.fixture(autouse=True)
def _no_disk(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test cuts the power, and a busy disk makes every write slow."""
    monkeypatch.setattr(os, "fsync", lambda descriptor: None)


@pytest.fixture
def home(tmp_path: Path) -> Path:
    (tmp_path / "connectors" / "locks").mkdir(parents=True)
    return tmp_path


def want_of(home: Path) -> Want:
    return Want(home, REF, clock=lambda: NOW, lock_wait=0.1)


def files_of(home: Path) -> base.Files:
    return base.Files(home, REF)


def refused(call: Callable[[], Any]) -> str:
    with pytest.raises(base.SessionRefused) as caught:
        call()
    return caught.value.code


# -- LIV-R7: one shown state -----------------------------------------------------------------------

REQUESTS = ("none", "running", "stopped", "ended")
STORED = ("none", "running", "stopped", *base.WAITS)
_ANY = None
#: (request, runner state, lock held, stop asked, supervisor alive) -> state, wait.reason,
#: needs_restart. ``_ANY`` stands for every value and ``"waits"`` for a state that holds a wait.
TABLE: list[tuple[tuple[Any, ...], tuple[str, str | None, bool]]] = [
    # A runner holds the lock.
    ((("none", "running"), ("none", "stopped"), True, _ANY, _ANY), ("starting", None, False)),
    ((("none", "running"), ("running",), True, False, _ANY), ("running", None, False)),
    ((("none", "running"), base.WAITS, True, False, _ANY), ("waiting", "same", False)),
    ((("none", "running"), ("running", *base.WAITS), True, True, _ANY), ("stopping", None, False)),
    ((("stopped", "ended"), _ANY, True, _ANY, _ANY), ("stopping", None, False)),
    # Nobody holds the lock.
    ((("running",), _ANY, False, _ANY, True), ("waiting", "RESTART", False)),
    ((("running",), _ANY, False, _ANY, False), ("waiting", "RESTART", True)),
    ((("stopped", "ended"), _ANY, False, _ANY, _ANY), ("stopped", None, False)),
    ((("none",), ("none",), False, _ANY, _ANY), ("none", None, False)),
    ((("none",), ("stopped",), False, _ANY, _ANY), ("stopped", None, False)),
    ((("none",), ("running", *base.WAITS), False, _ANY, _ANY), ("stopped", None, True)),
]


def _fits(row: tuple[Any, ...], case: tuple[Any, ...]) -> bool:
    return all(
        want is _ANY or (value in want if isinstance(want, tuple) else value is want)
        for want, value in zip(row, case, strict=True)
    )


def _wait(reason: str) -> dict[str, Any]:
    return {"reason": reason, "since": AT, "next_try": None, "message": "words"}


def _stored(kind: str) -> dict[str, Any]:
    ran = kind != "stopped"
    stop = None if ran else {"code": "LIVE_SESSION_FAILING", "message": "m", "cause": "X"}
    return {
        **base.EMPTY,
        "v": 1,
        "session": "l_00000001",
        "state": "running" if ran else "stopped",
        "stop": stop,
        "wait": _wait(kind) if kind in base.WAITS else None,
        "checked_at": AT,
    }


def _lay_out(home: Path, request: str, stored: str, stop_asked: bool) -> None:
    want, files = want_of(home), files_of(home)
    for path in (want.path, files.state, files.stop):
        path.unlink(missing_ok=True)
    if request != "none":
        rev = want.ask_running(OPTIONS, PLAN, "user")["rev"]
        if request == "stopped":
            want.ask_stopped(rev, "user")
        elif request == "ended":
            assert want.end(rev, {"code": "LIVE_SESSION_HALTED", "message": "halted"})
    if stored != "none":
        files.write(_stored(stored))
    if stop_asked:
        files.stop.write_bytes(b"stop\n")


def test_liv_r7_every_combination_has_one_state(home: Path) -> None:
    config = load_settings({"VT_HOME": str(home)})
    files = files_of(home)
    lock = FileLock(files.lock)
    cases = 0
    for request, stored, stop_asked in itertools.product(REQUESTS, STORED, (False, True)):
        _lay_out(home, request, stored, stop_asked)
        for locked, supervised in itertools.product((False, True), repeat=2):
            case = (request, stored, locked, stop_asked, supervised)
            rows = [shown for row, shown in TABLE if _fits(row, case)]
            assert len(rows) == 1, f"LIV-R7: {case} has {len(rows)} rows in the table"
            state, reason, restart = rows[0]
            if locked:
                assert lock.try_acquire()
            try:
                seen = base.status(config, KEY, supervised=supervised, clock=lambda: NOW)
            finally:
                lock.release()
            why = (seen["wait"] or {}).get("reason")
            assert (seen["state"], why, seen["needs_restart"]) == (
                state,
                stored if reason == "same" else reason,
                restart,
            ), f"LIV-R7: {case}"
            assert seen["wanted"] is (request == "running")
            # A person is told why nothing runs, and is not told so while something does.
            assert (seen["stop"] is not None) == (state == "stopped" and _has_reason(case)), case
            cases += 1
    assert cases == 256


def _has_reason(case: tuple[Any, ...]) -> bool:
    """A session that a person stopped before it wrote any state ended for no other reason."""
    request, stored, *_ = case
    return not (request == "stopped" and stored == "none")


@pytest.mark.parametrize("held", [False, True])
def test_a_wait_and_an_end_reach_the_view(home: Path, held: bool) -> None:
    config = load_settings({"VT_HOME": str(home)})
    lock = FileLock(files_of(home).lock)
    if held:
        assert lock.try_acquire()
        _lay_out(home, "running", "VENUE", False)
        assert base.status(config, KEY)["wait"] == _wait("VENUE")
        lock.release()
        return
    _lay_out(home, "ended", "running", False)
    assert base.status(config, KEY)["stop"] == {
        "code": "LIVE_SESSION_HALTED",
        "message": "halted",
        "cause": None,
    }
    _lay_out(home, "running", "running", False)
    want = want_of(home)
    assert want.crashed(1, NOW + timedelta(minutes=3))
    wait = base.status(config, KEY, supervised=True)["wait"]
    assert (wait["reason"], wait["since"]) == ("RESTART", "2026-01-01T10:03:00Z")


def test_a_session_without_a_process_says_what_brings_it_back(home: Path) -> None:
    """With a server that supervises the home, and without one: then the words hold the command
    that starts the same session. ``status`` finds the server by its lock."""
    config = load_settings({"VT_HOME": str(home)})
    options = replace(OPTIONS, max_order_value=1500.5, max_orders_per_bar=7, dataset="my feed")
    want_of(home).ask_running(options, PLAN, "user")
    alone = base.status(config, KEY, clock=lambda: NOW)
    assert alone["wait"] == {
        "reason": "RESTART",
        "since": AT,
        "next_try": None,
        "message": "The process of the session is gone. It comes back when vth serve runs. Start "
        "vth serve, or run: vth live start binance-demo:main --alpha steady --dataset 'my feed' "
        "--max-order-value 1500.5 --max-orders-per-bar 7",
    }
    assert (alone["state"], alone["needs_restart"], alone["stop"]) == ("waiting", True, None)
    server = FileLock(home / "connectors" / "live-supervisor.lock")
    assert server.try_acquire()
    seen = base.status(config, KEY, clock=lambda: NOW)
    server.release()
    assert (seen["state"], seen["needs_restart"]) == ("waiting", False)
    assert seen["wait"]["message"] == (
        "The process of the session is gone. It is started again by itself."
    )
    state = {**_stored("running"), "bar": {"at": AT, "state": "deciding", "reason": None}}
    files_of(home).write(state)
    cut = base.status(config, KEY, clock=lambda: NOW)["wait"]["message"]
    assert cut.endswith(f"It was deciding bar {AT}: that bar is not decided again. "
                        f"Check 'vth connectors orders {KEY}'.")  # fmt: skip


@pytest.mark.parametrize("supervised", [False, True])
def test_a_session_in_front_does_not_wait_for_a_comeback(home: Path, supervised: bool) -> None:
    config = load_settings({"VT_HOME": str(home)})
    want = want_of(home)
    made = want.ask_running(OPTIONS, PLAN, "user", foreground=True)
    assert made.get("foreground") is True and want.read() == made
    assert "foreground" not in want.ask_running(
        OPTIONS, PLAN, "user"
    )  # a later one is not in front
    want.ask_running(OPTIONS, PLAN, "user", foreground=True)
    seen = base.status(config, KEY, supervised=supervised, clock=lambda: NOW)
    assert (seen["state"], seen["wait"], seen["needs_restart"]) == ("stopped", None, True)
    assert seen["stop"]["code"] == "LIVE_SESSION_INTERRUPTED"
    assert "start it again" in seen["stop"]["message"]


@pytest.mark.parametrize("value", [False, None, 1, "yes"])
def test_a_request_with_another_mark_is_not_read(home: Path, value: Any) -> None:
    want = want_of(home)
    made = want.ask_running(OPTIONS, PLAN, "user")
    want.path.write_text(json.dumps({**made, "foreground": value}))
    assert refused(want.read) == "LIVE_SESSION_STATE"


def test_a_state_file_from_before_this_change_reads_with_the_new_keys_empty(home: Path) -> None:
    old = {key: value for key, value in _stored("stopped").items() if key not in ("wait", "back")}
    files = files_of(home)
    files.state.write_text(json.dumps(old))
    seen = base.status(load_settings({"VT_HOME": str(home)}), KEY)
    assert (seen["wanted"], seen["wait"], seen["back"]) == (
        False,
        None,
        {"count": 0, "last_at": None},
    )
    assert (seen["state"], seen["session"], seen["stop"]) == ("stopped", "l_00000001", old["stop"])


@pytest.mark.parametrize("change", [{"wait": "VENUE"}, {"wait": _wait("TEA")}, {"back": 3}])
def test_a_state_with_a_broken_wait_is_not_read(home: Path, change: dict[str, Any]) -> None:
    files_of(home).state.write_text(json.dumps({**_stored("running"), **change}))
    assert refused(files_of(home).read) == "LIVE_SESSION_STATE"


# -- LIV-R8: one action for each code --------------------------------------------------------------

WAIT_VENUE = Action("wait", "VENUE")
WAIT_SIGN_IN = Action("wait", "SIGN_IN")
SIGN_IN_THEN_SETTLE = Action("wait", "SIGN_IN", settle=True)
SETTLE = Action("settle", "SETTLING", settle=True)
GO_ON, END = Action("go_on"), Action("end")
ACTIONS: dict[str, tuple[Action, Action]] = {
    "VENUE_UNAVAILABLE": (WAIT_VENUE, SETTLE),
    "CONNECTOR_RATE_LIMITED": (WAIT_VENUE, SETTLE),
    "CONNECTOR_AUTH_REQUIRED": (WAIT_SIGN_IN, SIGN_IN_THEN_SETTLE),
    "CONNECTOR_AUTH_FAILED": (WAIT_SIGN_IN, SIGN_IN_THEN_SETTLE),
    "CONNECTOR_CHALLENGE_EXPIRED": (WAIT_SIGN_IN, SIGN_IN_THEN_SETTLE),
    "ORDER_UNKNOWN": (SETTLE, SETTLE),
    "LIVE_SESSION_TIMEOUT": (SETTLE, SETTLE),  # a bar over its time
    "ORDER_CONSTRAINT": (GO_ON, GO_ON),
    "ORDER_REJECTED": (GO_ON, GO_ON),
}


def _codes(cls: type[ConnectorError]) -> Iterator[str]:
    yield cls.code
    for child in cls.__subclasses__():
        yield from _codes(child)


#: Every code the package has today, and the names of errors that have none.
KNOWN = sorted(
    {*_codes(ConnectorError), "SOMETHING_NEW", "KeyError", "CANCELLED", "", "venue_unavailable"}
    | {v for v in vars(base).values() if isinstance(v, str) and v.startswith("LIVE_SESSION_")}
)


def test_the_codes_of_the_table_exist() -> None:
    assert set(ACTIONS) <= set(KNOWN)
    assert {"LIVE_SESSION_CRASHING", "LIVE_SESSION_UNSETTLED"} <= set(KNOWN)


@rule
@given(code=st.sampled_from(KNOWN) | st.text(max_size=30), handed_over=st.booleans())
@example(code="VENUE_UNAVAILABLE", handed_over=False)
@example(code="VENUE_UNAVAILABLE", handed_over=True)
@example(code="SOMETHING_NEW", handed_over=False)
def test_liv_r8_an_unknown_code_ends(code: str, handed_over: bool) -> None:
    expected = ACTIONS.get(code, (END, END))[handed_over]
    found = action(code, handed_over)
    assert found == expected, f"LIV-R8: {code!r}, {handed_over}: expected {expected}, got {found}"


@pytest.mark.parametrize("handed_over", [False, True])
def test_liv_r8_every_code_of_today(handed_over: bool) -> None:
    for code in KNOWN:
        assert action(code, handed_over) == ACTIONS.get(code, (END, END))[handed_over], code


# -- LIV-R9: the pauses ----------------------------------------------------------------------------

DAY = 24 * 3600.0
#: The pause after the first, second, ... failed read in a row, as the rule lists them.
LISTED = (5, 10, 20, 40, 80, 160, 300)
asked = st.one_of(
    st.none(),
    st.sampled_from([0, -1, 5, 40, 120, 300, 301, 899.5, 900, 901, 5000, 10**400]),
    st.sampled_from([float("inf"), float("nan"), float("-inf"), "120", True, [1]]),
    st.floats(0, 2000),
)
#: What happens at one read: how long it takes, whether it works, what the venue asks for.
#: A long read stands for a PC that slept.
read = st.tuples(
    st.sampled_from([0.0, 0.0, 0.0, 1.0, 30.0, 3600.0, DAY - 1, DAY]),
    st.sampled_from([False] * 9 + [True]),
    asked,
)


@rule
@given(reads=st.lists(read, min_size=1, max_size=12), start=st.sampled_from([0.0, 1e6]))
@example(reads=[(0.0, False, None)] * 9, start=0.0)
@example(reads=[(0.0, False, 120), (0.0, False, 5000)], start=0.0)
@example(reads=[(0.0, False, None), (DAY - 60, True, None), (0.0, False, None)], start=0.0)
@example(reads=[(0.0, False, None), (DAY - 5, False, None)], start=0.0)
def test_liv_r9_the_pauses_and_the_end(reads: list[tuple[float, bool, Any]], start: float) -> None:
    clock = [start]
    pauses = Pauses(lambda: clock[0])
    row, first = 0, None  # failed reads in a row, and when the first of them came
    for takes, good, retry_after in reads:
        clock[0] += takes
        if good:
            pauses.good()
            row, first = 0, None
            assert not pauses.over(), "LIV-R9: a good read starts the count again"
            continue
        first = clock[0] if first is None else first
        found = pauses.failed(retry_after)
        if clock[0] - first >= DAY:
            assert found is None and pauses.over(), f"LIV-R9: {clock[0] - first} s, got {found}"
            return
        expected = float(LISTED[min(row, 6)])
        if type(retry_after) in (int, float) and retry_after > expected:
            expected = float(min(retry_after, 900))
        assert found == expected, f"LIV-R9: failure {row + 1}, {retry_after!r}: got {found}"
        assert 5 <= found <= 900
        clock[0] += found
        row += 1
        assert pauses.over() == (clock[0] - first >= DAY), "LIV-R9: 24 h after the first failure"


def test_liv_r9_a_venue_that_stays_away_is_left_after_a_day() -> None:
    clock = [100.0]
    pauses = Pauses(lambda: clock[0])
    tries = 0
    while not pauses.over():
        tries += 1
        assert clock[0] < 100.0 + DAY, "LIV-R9: still trying after 24 h"
        pause = pauses.failed()
        assert pause is not None
        clock[0] += pause
    assert pauses.failed() is None
    assert tries == 7 + (DAY - 615) // 300 + 1  # 615 s for the first seven, then every 300 s


# -- the standing request --------------------------------------------------------------------------


def test_a_request_holds_what_a_comeback_needs(home: Path) -> None:
    want = want_of(home)
    assert want.read() is None
    asked_for = want.ask_running(OPTIONS, PLAN, "bot:trader")
    assert want.read() == asked_for
    assert asked_for == {
        "v": 1,
        "wanted": "running",
        "rev": 1,
        "options": {
            "alpha": "steady",
            "dataset": "feed",
            "max_order_value": 1000.0,
            "max_orders_per_bar": 50,
            "poll": 5.0,
        },
        "plan": {
            "dataset": "feed",
            "evidence": "100 decided bars",
            "alpha": "steady",
            "strategy": None,
            "profile": "binance_spot",
            "params": {"weight": 0.2},
            "risk": {},
        },
        "by": "bot:trader",
        "at": AT,
        "crashes": [],
        "ended": None,
    }
    assert base.Plan(**asked_for["plan"]) == PLAN
    assert want.path.name == "binance%2Ddemo-main.live.want.json"
    if os.name == "posix":
        assert want.path.stat().st_mode & 0o777 == 0o600


#: One call: what it is, and how far its ``rev`` is from the current one.
calls = st.lists(
    st.tuples(st.sampled_from(["start", "stop", "end", "crash", "lose"]), st.integers(-2, 0)),
    max_size=8,
)


@with_files
@given(steps=calls)
@example(steps=[("start", 0), ("start", 0), ("end", -1), ("crash", -1), ("stop", -1)])
def test_only_the_current_request_changes(
    tmp_path_factory: pytest.TempPathFactory, steps: list[tuple[str, int]]
) -> None:
    """An old ``rev`` changes nothing, a stop always wins, and ``rev`` only rises."""
    root = tmp_path_factory.getbasetemp() / "wants"
    want = want_of(root)
    want.path.unlink(missing_ok=True)
    rev, crashes = 0, 0
    for number, (step, off) in enumerate(steps):
        before = want.read()
        named = max(0, rev + off)
        if step == "start":
            after = want.ask_running(OPTIONS, PLAN, "user")
            assert (after["wanted"], after["crashes"], after["ended"]) == ("running", [], None)
            assert after["rev"] == (0 if before is None else rev) + 1
            rev, crashes = after["rev"], 0
        elif step == "stop":
            after = want.ask_stopped(named, "user")
            assert after["wanted"] == "stopped" and after["rev"] > max(named, 0)
            assert before is None or after["rev"] == rev + 1
            rev = after["rev"]
        elif step == "lose":
            want.path.unlink(missing_ok=True)
        else:
            if step == "end":
                done = want.end(named, {"code": "LIVE_SESSION_ERROR", "message": "m"})
            else:
                done = want.crashed(named, NOW + timedelta(seconds=number))
            current = before is not None and named == rev and before["wanted"] == "running"
            assert done is current
            after = want.read()
            if not current:
                assert after == before
                continue
            assert after is not None and after["rev"] == rev
            crashes += step == "crash"
            assert len(after["crashes"]) == crashes
            assert (after["ended"] is None) == (after["wanted"] == "running") == (step == "crash")


def test_only_the_crashes_of_the_last_hour_are_kept(home: Path) -> None:
    want = want_of(home)
    want.ask_running(OPTIONS, PLAN, "user")
    for minutes in (0, 1, 60, 61, 122):
        assert want.crashed(1, NOW + timedelta(minutes=minutes))
        kept = {
            0: ["10:00"],
            1: ["10:00", "10:01"],
            60: ["10:00", "10:01", "11:00"],
            61: ["10:01", "11:00", "11:01"],
            122: ["12:02"],
        }[minutes]
        found = want.read()
        assert found is not None
        assert [at[11:16] for at in found["crashes"]] == kept


def test_a_stop_without_a_request_is_kept(home: Path) -> None:
    """The file is gone while the runner of request 4 lives: it must see a newer one."""
    found = want_of(home).ask_stopped(4, "user")
    assert (found["wanted"], found["rev"], found["plan"]) == ("stopped", 5, None)
    assert want_of(home).read() == found


def _bad_requests() -> list[bytes]:
    good = {
        "v": 1, "wanted": "running", "rev": 1, "by": "user", "at": AT, "crashes": [],
        "ended": None,
        "options": {"alpha": "a", "dataset": "d", "max_order_value": 1.0,
                    "max_orders_per_bar": 5, "poll": 5.0},
        "plan": {"dataset": "d", "evidence": "e", "alpha": "a", "strategy": None,
                 "profile": None, "params": {}, "risk": {}},
    }  # fmt: skip
    options, plan = good["options"], good["plan"]
    assert isinstance(options, dict) and isinstance(plan, dict)
    changes: list[dict[str, Any]] = [
        {"v": 2}, {"v": True}, {"wanted": "yes"}, {"rev": 0}, {"rev": "1"}, {"by": None},
        {"at": "now"}, {"crashes": None}, {"crashes": ["now"]}, {"ended": {}}, {"more": 1},
        {"ended": {"code": "X", "message": "m", "at": AT}},
        {"options": None}, {"plan": None}, {"options": None, "plan": None},
        *({"options": {**options, "max_order_value": bad}}
          for bad in (None, 0, -1, True, "5", float("nan"), float("inf"), 10**400)),
        *({"options": {**options, "max_orders_per_bar": bad}} for bad in (None, 0, 1.5, True)),
        *({"options": {**options, "poll": bad}} for bad in (None, 0, 3601, float("nan"))),
        {"options": {**options, "alpha": 1}}, {"options": {"alpha": "a"}},
        {"plan": {**plan, "alpha": ""}}, {"plan": {**plan, "strategy": "s@1"}},
        {"plan": {**plan, "dataset": ""}}, {"plan": {**plan, "params": []}},
        {"plan": {**plan, "risk": None}}, {"plan": {"alpha": "a"}},
    ]  # fmt: skip
    text = json.dumps(good)
    broken = [b"", b"{", b"[]", b"null", b"\xff", b"[" * 100_000, text[:-2].encode()]
    return [*broken, *(json.dumps({**good, **change}).encode() for change in changes)]


def test_a_request_that_cannot_be_read_starts_nothing_and_stays(home: Path) -> None:
    """A lost limit above all: a request without ``max_order_value`` is not a request."""
    want = want_of(home)
    for data in _bad_requests():
        want.path.write_bytes(data)
        for call in (
            want.read,
            lambda: want.ask_running(OPTIONS, PLAN, "user"),
            lambda: want.ask_stopped(1, "user"),
            lambda: want.end(1, {"code": "X", "message": "m"}),
            lambda: want.crashed(1, NOW),
            lambda: base.status(load_settings({"VT_HOME": str(home)}), KEY),
        ):
            assert refused(call) == "LIVE_SESSION_STATE", data[:200]
        assert want.path.read_bytes() == data


def test_a_request_that_could_not_be_read_again_is_not_written(home: Path) -> None:
    for options, plan in (
        (base.Options(KEY, None), PLAN),
        (base.Options(KEY, float("inf")), PLAN),
        (OPTIONS, base.Plan("feed", "words")),
        (OPTIONS, base.Plan("feed", "words", "steady", params={"weight": float("nan")})),
    ):
        with pytest.raises(ConfigError):
            want_of(home).ask_running(options, plan, "user")
    assert want_of(home).read() is None


def test_a_change_waits_for_the_lock_of_the_request(home: Path) -> None:
    want = want_of(home)
    lock = FileLock(want.lock)
    assert lock.try_acquire()
    with pytest.raises(RateLimited):
        want.ask_running(OPTIONS, PLAN, "user")
    assert want.read() is None  # a reader needs no lock
    lock.release()
    assert want.ask_running(OPTIONS, PLAN, "user")["rev"] == 1


# -- on disk before the call returns ---------------------------------------------------------------


def test_the_folder_is_synced_after_the_rename(home: Path, monkeypatch: Any) -> None:
    """A rename that is not on disk brings the state before back after a power cut."""
    files, want = files_of(home), want_of(home)
    seen: list[tuple[Path, list[Any]]] = []

    def sync(folder: Path) -> None:
        kept = [
            json.loads(p.read_bytes()) if p.exists() else None for p in (files.state, want.path)
        ]
        seen.append((folder, [kept[0] and kept[0]["session"], kept[1] and kept[1]["rev"]]))

    monkeypatch.setattr(base, "sync_folder", sync)
    files.write({**_stored("running"), "session": "l_1"})
    files.write({**_stored("running"), "session": "l_2"})
    want.ask_running(OPTIONS, PLAN, "user")
    folder = home / "connectors"
    assert seen == [(folder, ["l_1", None]), (folder, ["l_2", None]), (folder, ["l_2", 1])]


@pytest.mark.skipif(os.name != "posix", reason="only POSIX syncs a folder")
def test_the_sync_reaches_the_folder_and_its_failure_is_not_hidden(
    home: Path, monkeypatch: Any
) -> None:
    synced: list[int] = []
    monkeypatch.setattr(os, "fsync", lambda descriptor: synced.append(os.fstat(descriptor).st_ino))
    files_of(home).write(_stored("running"))
    assert synced == [files_of(home).state.stat().st_ino, (home / "connectors").stat().st_ino]

    def broken(folder: Path) -> None:
        raise OSError(5, "Input/output error")

    monkeypatch.setattr(base, "sync_folder", broken)
    with pytest.raises(OSError, match="Input/output"):
        files_of(home).write(_stored("running"))


# -- the journal -----------------------------------------------------------------------------------


def _event(name: str = "started", **more: Any) -> dict[str, Any]:
    return {"at": AT, "session": "l_00000001", "event": name, **more}


def _settled(order_id: str, result: str = "at_venue", venue: str | None = "7") -> dict[str, Any]:
    return _event("settled", client_order_id=order_id, result=result, venue_order_id=venue)


@pytest.fixture
def journal(home: Path) -> Iterator[Journal]:
    lock = FileLock(files_of(home).lock)
    assert lock.try_acquire()
    yield Journal(home, REF, lock)
    lock.release()


def test_the_journal_numbers_its_lines_and_the_first_result_counts(journal: Journal) -> None:
    assert (journal.read(), journal.settled()) == ([], {})
    for name in ("started", "waiting", "resumed", "back", "stopped"):
        journal.append(_event(name))
    journal.append(_settled("a-1", "not_at_venue", None))
    journal.append(_settled("a-1", "at_venue"))
    lines = journal.read()
    assert [line["seq"] for line in lines] == [1, 2, 3, 4, 5, 6, 7]
    assert lines[0] == {**_event(), "v": 1, "seq": 1}
    assert journal.settled() == {"a-1": lines[5]}
    assert journal.path.name == "binance%2Ddemo-main.live.jsonl"
    if os.name == "posix":
        assert journal.path.stat().st_mode & 0o777 == 0o600


def test_only_the_holder_of_the_runner_lock_writes(home: Path) -> None:
    other = FileLock(home / "connectors" / "locks" / "other.lock")
    assert other.try_acquire()
    for lock in (None, FileLock(files_of(home).lock), other):
        with pytest.raises(RuntimeError):
            Journal(home, REF, lock).append(_event())
    assert not Journal(home, REF).path.exists()
    other.release()


@pytest.mark.parametrize(
    "event",
    [
        _event("bar"), _event(more=1), {"event": "started"}, _event("settled"),
        _settled("a", "maybe"), _settled(""), {**_event(), "at": "now"}, {**_event(), "session": ""},
    ],
)  # fmt: skip
def test_an_event_that_is_not_one_is_not_written(journal: Journal, event: dict[str, Any]) -> None:
    with pytest.raises((ValueError, KeyError)):
        journal.append(event)
    assert not journal.path.exists()


def test_every_line_is_synced_before_append_returns(journal: Journal, monkeypatch: Any) -> None:
    synced: list[tuple[int, bytes]] = []

    def sync(descriptor: int) -> None:
        synced.append((os.fstat(descriptor).st_ino, journal.path.read_bytes()))

    monkeypatch.setattr(os, "fsync", sync)
    for _ in range(2):  # the first line also syncs the folder of the new file
        journal.append(_event())
        file = journal.path.stat().st_ino
        assert (file, journal.path.read_bytes()) in synced


#: Order ids with every character that could make a cut line look whole.
names = st.text(st.sampled_from('ab}{"\\\n,é'), min_size=1, max_size=6)


@with_files
@given(steps=st.lists(st.tuples(names, st.none() | st.floats(0, 1)), min_size=1, max_size=8))
@example(steps=[("a", None), ("b", 0.5), ("c", 0.0), ("d", 0.9), ("e", None)])
@example(steps=[("a}", 0.99), ("b", 0.02), ("c", None)])
def test_a_cut_line_is_left_out_and_no_confirmed_one_is_lost(
    tmp_path_factory: pytest.TempPathFactory, steps: list[tuple[str, float | None]]
) -> None:
    """Each step appends a line; with a number the process dies with that part of it written."""
    root = tmp_path_factory.getbasetemp() / "journals"
    lock = FileLock(files_of(root).lock)
    assert lock.try_acquire()
    journal = Journal(root, REF, lock)
    journal.path.unlink(missing_ok=True)
    expected: list[str] = []
    try:
        for order_id, cut in steps:
            before = journal.path.read_bytes() if journal.path.exists() else b""
            journal.append(_settled(order_id))
            after = journal.path.read_bytes()
            assert after.startswith(before), "the journal only grows"
            whole = len(after) - len(before)
            kept = whole if cut is None else int(cut * whole)
            journal.path.write_bytes(after[: len(before) + kept])
            # All but the newline is a whole line: every byte of its content is there.
            if kept >= whole - 1:
                expected.append(order_id)
            assert [line["client_order_id"] for line in journal.read()] == expected
            assert set(journal.settled()) == set(expected)
    finally:
        lock.release()


def test_a_line_cut_at_any_byte_is_left_out(journal: Journal) -> None:
    """Also right after a ``}`` of its own text: it must not pass for a damaged line."""
    journal.append(_settled("a"))
    before = journal.path.read_bytes()
    journal.append(_settled('}"}', venue="}"))
    after = journal.path.read_bytes()
    for size in range(len(before), len(after) - 1):
        journal.path.write_bytes(after[:size])
        assert list(journal.settled()) == ["a"], after[:size]
        journal.append(_settled("b"))
        assert list(journal.settled()) == ["a", "b"]
    assert after[len(before) :].count(b"}") == 1


def test_a_cut_last_line_is_ended_with_a_newline(journal: Journal) -> None:
    journal.append(_settled("a"))
    whole = journal.path.read_bytes()
    journal.path.write_bytes(whole + b'{"at":"2026')
    assert list(journal.settled()) == ["a"]
    journal.append(_settled("b"))
    assert journal.path.read_bytes().startswith(whole + b'{"at":"2026\n{')
    assert list(journal.settled()) == ["a", "b"]


@pytest.mark.parametrize(
    "damage",
    [
        lambda lines: [lines[0], lines[1][:20], lines[2]],  # a part is gone
        lambda lines: [lines[0], b"\0" * len(lines[1]), lines[2]],
        lambda lines: [lines[0], lines[1].replace(b'"at_venue"', b'"at_"'), lines[2]],
        lambda lines: [lines[0], lines[1].replace(b'"v":1', b'"v":2'), lines[2]],
        lambda lines: [lines[0], lines[2]],
        lambda lines: [lines[0], lines[2], lines[1]],
        lambda lines: [lines[0], lines[1], lines[1], lines[2]],
        lambda lines: [lines[0], lines[1], lines[2].replace(b'":"', b'"."')],
        lambda lines: [lines[1], lines[2]],
    ],
)
def test_a_damaged_line_stops_everything(
    journal: Journal, damage: Callable[[list[bytes]], list[bytes]]
) -> None:
    for name in "abc":
        journal.append(_settled(name))
    data = b"\n".join(damage(journal.path.read_bytes().splitlines())) + b"\n"
    journal.path.write_bytes(data)
    for call in (journal.read, journal.settled, lambda: journal.append(_event())):
        assert refused(call) == "LIVE_SESSION_STATE"
    assert journal.path.read_bytes() == data


# -- the orders without a known result -------------------------------------------------------------


def _id(number: int) -> str:
    return f"binance-demo-main-1767261600-BTCUSDT-{number}"


def _row(order_id: str, **changes: Any) -> dict[str, Any]:
    row = {"action": "submit", "client_order_id": order_id, "dry_run": False, "sent": True}
    return {**row, **changes}


ACK = {"result": {"status": "FILLED", "submitted_at": AT}}


def _error(code: str) -> dict[str, Any]:
    return {"error": {"code": code, "message": "m"}}


#: What the audit and the session journal say of one sent order -> whether its result is known.
SEEN: dict[str, tuple[list[dict[str, Any]], bool]] = {
    "no row: the process died": ([], False),
    "an acknowledgement": ([ACK], True),
    "refused by the venue": ([_error("ORDER_REJECTED")], True),
    "refused by a constraint": ([_error("ORDER_CONSTRAINT")], True),
    "unknown": ([_error("ORDER_UNKNOWN")], False),
    "no answer": ([_error("VENUE_UNAVAILABLE")], False),
    "too fast": ([_error("CONNECTOR_RATE_LIMITED")], False),
    "signed out": ([_error("CONNECTOR_AUTH_REQUIRED")], False),
    "an id the venue has": ([_error("ORDER_DUPLICATE")], False),
    "a code nobody knows": ([_error("SOMETHING_NEW")], False),
    "an empty result": ([{"result": None}], False),
    "a result without a time": ([{"result": {"status": "NEW"}}], False),
    "a dry run": ([{**ACK, "dry_run": True}], False),
    "a cancel": ([{**ACK, "action": "cancel"}], False),
    "a repeat that was refused before the send": (
        [_error("ORDER_UNKNOWN"), {**_error("ORDER_REJECTED"), "sent": False}],
        False,
    ),
    "no row, then a repeat that was refused before the send": (
        [{**_error("ORDER_CONSTRAINT"), "sent": False}],
        False,
    ),
    "unknown, then a second send refused": (
        [_error("ORDER_UNKNOWN"), _error("ORDER_REJECTED")],
        False,
    ),
    "unknown, then a repeat with the answer": ([_error("ORDER_UNKNOWN"), ACK], True),
}


@with_files
@given(orders=st.lists(st.tuples(st.sampled_from(sorted(SEEN)), st.booleans()), max_size=8))
@example(orders=[(name, False) for name in SEEN])
def test_an_order_is_unanswered_until_a_file_holds_its_result(
    tmp_path_factory: pytest.TempPathFactory, orders: list[tuple[str, bool]]
) -> None:
    root = tmp_path_factory.getbasetemp() / "orders"
    lock = FileLock(files_of(root).lock)
    assert lock.try_acquire()
    journal = Journal(root, REF, lock)
    journal.path.unlink(missing_ok=True)
    sends, audit, expected = {}, [], []
    for number, (name, settled) in enumerate(orders):
        order_id = _id(number)
        sends[order_id] = Reservation(order_id, AT, None, None)
        rows, known = SEEN[name]
        audit += [_row(order_id, **row) for row in rows]
        if settled:
            journal.append(_settled(order_id, "day_over", None))
        if not known and not settled:
            expected.append(order_id)
    lock.release()
    assert unanswered(sends, audit, journal) == expected


def test_only_the_orders_of_the_runner_are_asked_for(home: Path) -> None:
    others = ["c1", "binance-demo-main-BTCUSDT-1", "binance-demo-main2-1767261600-BTCUSDT-1"]
    sends = {name: Reservation(name, AT, None, None) for name in (*others, _id(1))}
    assert unanswered(sends, [_row("x"), {}], Journal(home, REF)) == [_id(1)]


def test_a_change_names_its_code_or_its_reason() -> None:
    change = base.Change("waiting", KEY, NOW, "words", reason="VENUE")
    assert (change.kind, change.code, change.reason) == ("waiting", None, "VENUE")
