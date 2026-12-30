"""The stop control of a paper session (Spec 15 section 8) while the state file is busy.

Another program that holds the write lock of the state file is a second SQLite connection inside
``BEGIN IMMEDIATE``. The sessions replay a small sample dataset in a temporary home: no venue, no
account, no network.
"""

from __future__ import annotations

import inspect
import itertools
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager, suppress
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from hypothesis import HealthCheck, example, given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st

from tests.logic.every import CASES, PHASES
from vector_trading import _core
from vector_trading.errors import CancelledError, PaperError
from vector_trading.services import data, paper, sqlite_wait
from vector_trading.services.settings import Settings, load_settings

BARS = 30
#: The first bar is only stored: a session decides from its second bar on.
WARM_UP = 1
ALPHA = """\
from vector_trading import DataFrame, Series, register_alpha


@register_alpha(name="stop_probe", lookback=1)
def stop_probe(df: DataFrame) -> Series:
    return df["close"] * 0.0 + 0.1
"""


@pytest.fixture(scope="module")
def settings(tmp_path_factory: pytest.TempPathFactory) -> Settings:
    home = tmp_path_factory.mktemp("home")
    (home / "alphas").mkdir()
    (home / "alphas" / "stop_probe.py").write_text(ALPHA)
    made = load_settings({"VT_HOME": str(home)}).ensure()
    data.generate_sample(made, "sample_panel", 3, BARS, "60m", 7)
    return made


@pytest.fixture(autouse=True)
def no_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    """The checks of the alpha before a start are not what is tested here."""
    monkeypatch.setattr(paper.paper_gate, "ready", lambda *args: None)
    # How long a stop and an ending session wait for the row: nobody frees the lock here.
    monkeypatch.setattr(paper, "STOP_SECONDS", 0.2, raising=False)


def session(
    settings: Settings, db: Path, on_bar: Callable[[int], None] | None = None, **options: Any
) -> dict[str, Any]:
    """Run a replay to its end; ``on_bar`` is called with the number of bars traded so far."""
    traded = 0

    def emit(kind: str, payload: dict[str, Any]) -> None:
        nonlocal traded
        if kind == "bar":
            traded += 1
            if on_bar is not None:
                on_bar(traded)

    opts = paper.PaperOptions(
        alpha="stop_probe",
        dataset="sample_panel",
        max_order_value=1e9,
        min_bars=WARM_UP + 1,
        db=db,
        **options,
    )
    feed = paper.DatasetFeed(settings, "sample_panel")
    return paper.run_paper(settings, opts, feed, _core.CancelToken(), emit)


@contextmanager
def held(db: Path, begin: str = "BEGIN IMMEDIATE") -> Iterator[None]:
    """Another program holds the write lock of ``db``."""
    with closing(sqlite3.connect(db, timeout=0, isolation_level=None)) as other:
        other.execute(begin)
        try:
            yield
        finally:
            other.execute("ROLLBACK")


def rows(db: Path, sql: str) -> list[tuple[Any, ...]]:
    with closing(sqlite3.connect(db)) as conn:
        return conn.execute(sql).fetchall()


def test_a_stop_while_the_file_is_locked_ends_the_session_at_the_next_bar(
    settings: Settings, tmp_path: Path
) -> None:
    db = tmp_path / "paper.sqlite3"
    failed: list[str] = []

    def on_bar(traded: int) -> None:
        if traded == 5:
            with held(db):
                try:
                    paper.set_control(db, "stopped")
                except sqlite3.OperationalError as exc:
                    failed.append(str(exc))

    summary = session(settings, db, on_bar)

    assert (failed, summary["bars_processed"], summary["stopped"]) == ([], 5, True)


def test_a_session_ends_while_the_lock_stays_with_another_program(
    settings: Settings, tmp_path: Path
) -> None:
    db = tmp_path / "paper.sqlite3"
    other = sqlite3.connect(db, timeout=0, isolation_level=None)

    def on_bar(traded: int) -> None:
        if traded == 5:
            other.execute("BEGIN IMMEDIATE")
            db.with_name("STOP").touch()

    with closing(other):
        summary = session(settings, db, on_bar)
        assert other.in_transaction

    assert (summary["bars_processed"], summary["stopped"]) == (5, True)


def test_a_session_that_waits_for_a_bar_ends_within_two_seconds_after_the_stop(
    settings: Settings, tmp_path: Path
) -> None:
    db = tmp_path / "paper.sqlite3"
    opts = paper.PaperOptions(
        alpha="stop_probe", dataset="sample_panel", max_order_value=1e9, follow=True, db=db
    )
    waits, token, ended = threading.Event(), _core.CancelToken(), []

    def rest(seconds: float) -> None:
        waits.set()
        time.sleep(seconds)

    # No bar comes: nobody writes to the dataset.
    feed = paper.DatasetFeed(settings, "sample_panel", follow=True, sleep=rest)

    def work() -> None:
        with suppress(CancelledError):
            ended.append(paper.run_paper(settings, opts, feed, token))

    run = threading.Thread(target=work, daemon=True)
    run.start()
    try:
        assert waits.wait(30)
        paper.set_control(db, "stopped")
        run.join(2)
        assert not run.is_alive(), "the session still runs 2 s after the stop"
    finally:
        token.cancel()
        run.join(30)
    assert (ended[0]["stopped"], ended[0]["bars_processed"]) == (True, 0)
    assert feed.over is None  # the feed keeps nothing of the session that is over
    # The files are free: nothing is left beside the state and the STOP file.
    assert {p.name for p in tmp_path.iterdir()} == {"paper.sqlite3", "STOP"}
    assert paper.status(db)["control_state"] == "stopped"


def test_the_write_lock_is_free_while_the_alpha_runs(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "paper.sqlite3"
    real, free = paper.evaluate, []

    def evaluate(*args: Any) -> Any:
        try:
            with held(db):
                free.append(True)
        except sqlite3.OperationalError:
            free.append(False)
        return real(*args)

    monkeypatch.setattr(paper, "evaluate", evaluate)
    session(settings, db)

    assert free == [True] * (BARS - WARM_UP)


def test_status_and_table_answer_while_a_writer_holds_the_file(
    settings: Settings, tmp_path: Path
) -> None:
    db = tmp_path / "paper.sqlite3"
    seen: list[Any] = []

    def on_bar(traded: int) -> None:
        if traded == 5:
            with held(db, "BEGIN EXCLUSIVE"):
                try:
                    seen.append(paper.status(db)["counts"]["decisions"])
                    seen.append(len(paper.read_table(db, "equity")["datetime"]))
                except sqlite3.OperationalError as exc:
                    seen.append(str(exc))

    session(settings, db, on_bar)

    assert seen == [5, 5]


def test_a_new_session_after_a_stop_trades_every_bar(settings: Settings, tmp_path: Path) -> None:
    db = tmp_path / "paper.sqlite3"

    def stop(traded: int) -> None:
        if traded == 5:
            paper.set_control(db, "stopped")

    assert session(settings, db, stop)["bars_processed"] == 5

    fresh = session(settings, db, new_session=True)

    assert (fresh["bars_processed"], fresh["stopped"]) == (BARS - WARM_UP, False)
    assert not db.with_name("STOP").exists()


def test_a_stop_given_while_a_new_session_starts_is_for_that_session(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "paper.sqlite3"
    session(settings, db)
    paper.set_control(db, "stopped")
    # The checks of the alpha before a start take seconds; the stop comes in them.
    monkeypatch.setattr(
        paper.paper_gate, "ready", lambda *args: paper.set_control(db, "stopped") and None
    )

    fresh = session(settings, db, new_session=True)

    assert (fresh["bars_processed"], fresh["stopped"]) == (0, True)


def test_a_new_session_without_a_state_file_takes_the_old_stop_file_away(
    settings: Settings, tmp_path: Path
) -> None:
    db = tmp_path / "paper.sqlite3"
    db.with_name("STOP").write_text("stop\n")

    fresh = session(settings, db, new_session=True)

    assert (fresh["bars_processed"], fresh["stopped"]) == (BARS - WARM_UP, False)


@pytest.mark.parametrize("flatten", [False, True])
def test_the_stop_and_flatten_of_an_older_version_still_count(
    settings: Settings, tmp_path: Path, flatten: bool
) -> None:
    """Its STOP file has one word, and the control row says whether to flatten."""
    db = tmp_path / "paper.sqlite3"

    def on_bar(traded: int) -> None:
        if traded == 5:
            with closing(sqlite3.connect(db)) as conn, conn:
                conn.execute(
                    "UPDATE control SET state = 'stopped', flatten_on_stop = ?", (flatten,)
                )
            db.with_name("STOP").write_text("stop\n")

    summary = session(settings, db, on_bar)

    assert summary["stopped"] and bool(summary["positions"]) is not flatten
    assert summary["bars_processed"] == (7 if flatten else 5)


def test_a_stop_answers_when_nothing_of_the_state_file_can_be_read(
    settings: Settings, tmp_path: Path
) -> None:
    db = tmp_path / "paper.sqlite3"
    session(settings, db)  # it has ended: the file is out of WAL mode, a reader has to wait
    shape = set(paper.set_control(db, "running"))
    with held(db, "BEGIN EXCLUSIVE"):
        answer = paper.set_control(db, "stopped", flatten=True)

    assert "The control row was not written" in answer.pop("warning")
    assert set(answer) == shape
    assert (answer["control_state"], answer["stop_file"]) == ("stopped", True)
    assert db.with_name("STOP").read_text() == "stop flatten\n"


def test_a_stop_without_a_stop_file_counts_through_the_row_or_fails_loudly(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "paper.sqlite3"
    session(settings, db)

    def full(*args: Any) -> None:
        raise OSError("no space left")

    monkeypatch.setattr(paper.os, "replace", full)
    answer = paper.set_control(db, "stopped")
    assert "The STOP file was not written (no space left)" in answer["warning"]
    assert paper.status(db)["control_state"] == "stopped"
    with held(db), pytest.raises(PaperError, match="was not told to stop"):
        paper.set_control(db, "stopped")
    assert [p.name for p in tmp_path.iterdir()] == ["paper.sqlite3"]


def test_a_resume_that_fails_keeps_the_stop(settings: Settings, tmp_path: Path) -> None:
    db = tmp_path / "paper.sqlite3"
    session(settings, db)
    paper.set_control(db, "stopped")
    real = sqlite3.connect

    class Failing(sqlite3.Connection):
        def commit(self) -> None:
            if self.in_transaction:
                raise sqlite3.OperationalError("disk I/O error")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            paper, "_open", lambda path, timeout=0: real(path, timeout=timeout, factory=Failing)
        )
        with pytest.raises(sqlite3.OperationalError, match="disk I/O"):
            paper.set_control(db, "running")

    assert db.with_name("STOP").read_text() == "stop now\n"
    assert paper.status(db)["control_state"] == "stopped"


# -- the rules ------------------------------------------------------------------------------------
#
# PAP-R1  After a stop (`paper stop`, or a STOP file made by hand) no bar is traded, and the session
#         ends within one loop iteration, whoever has the write lock.
# PAP-R2  `paper stop` always answers, and its answer says that the control row was not written
#         exactly when it was not.
# PAP-R3  After `paper stop --flatten` the session goes on until it holds nothing, and no longer;
#         it opens nothing.
# PAP-R4  The last command that answered counts: after a resume every bar is traded, after a pause
#         none, and a resume that failed leaves the stop as it was. A session that has read a stop
#         ends: a later command is for the next start.
# PAP-R5  The session has the write lock only while it writes one bar: it is free while the alpha
#         runs and between bars, and the file always holds whole bars.
# PAP-R6  `paper status` and `paper table` answer at once, with the bars traded so far, whoever has
#         the write lock.
# PAP-R7  `--new-session` trades every bar and keeps the old state and the old STOP file; when it is
#         interrupted, no stop is lost and the next `--new-session` works.
# PAP-R8  Waiting for the lock, a pause of the machine, a stop and a restart change no fill, no
#         equity row and no decision.
# PAP-R9  `--new-session` while a session still runs is refused and changes nothing.
#
# A case is a script: at a moment of a bar somebody does something. The moments: before the bar; once
# the session has read the control; while the alpha runs; once it has read the control again, just
# before it takes the lock; while it waits for the lock; once the bar is written. Everything runs in one thread on a clock of the test, and
# SQLite's own wait is off, so nothing depends on the speed of the machine.

SHORT = 9
MOMENTS = ("before", "read", "alpha", "begin", "written", "waiting")
COMMANDS = {"stop": "stopped", "flatten": "stopped", "pause": "paused", "resume": "running"}
Script = tuple[tuple[int, str, str], ...]
#: A script of the wait: the time in ticks, and what somebody does then.
Plan = tuple[tuple[int, str], ...]


class World:
    """One session of ``SHORT`` bars and the others that touch its files."""

    def __init__(self, settings: Settings, root: Path, script: Script) -> None:
        self.settings, self.script = settings, script
        self.db = root / "paper.sqlite3"
        self.now = 0.0
        self.bar = 0
        self.other: sqlite3.Connection | None = None
        self.in_command = False
        self.polls = 0
        #: What the last command that answered wants: the state, and whether to flatten.
        self.want = ("running", False)
        self.wanted: list[tuple[str, bool]] = []  # since the bar began
        self.traded: list[int] = []
        self.stopped_at: int | None = None
        self.answers: list[tuple[dict[str, Any], bool]] = []
        self.look: Callable[[str], None] = lambda moment: None
        self.reads = 0
        #: The session has read a stop where it decides, or has done a flatten: a later command
        #: is for the next start.
        self.ending = False
        #: What went wrong at a moment. The session takes an error of its alpha for a bad alpha.
        self.problems: list[Exception] = []

    # the clock
    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += 1.0
        if self.in_command:
            return
        self.polls += 1
        self.at("waiting")
        if self.polls > 3:
            self.do("unlock")

    # what happens
    def at(self, moment: str) -> None:
        try:
            self.act(moment)
        except Exception as problem:
            self.problems.append(problem)
            raise

    def read(self) -> None:
        """The session has read the control and does not have the lock."""
        self.reads += 1
        if self.reads > 1 and self.want == ("stopped", False):
            self.ending = True
        if self.reads <= 2:
            self.at(("read", "begin")[self.reads - 1])

    def act(self, moment: str) -> None:
        self.look(moment)
        if moment == "written" and self.rows("SELECT 1 FROM events WHERE code = 'STOPPED'"):
            self.ending = True  # that bar closed the last position of a flatten
        for bar, when, action in self.script:
            if (bar, when) == (self.bar, moment):
                self.do(action)
        self.script = tuple(s for s in self.script if s[:2] != (self.bar, moment))

    def do(self, action: str) -> None:
        if action == "lock" and self.other is None:
            self.other = sqlite3.connect(self.db, timeout=0, isolation_level=None)
            self.other.execute("BEGIN EXCLUSIVE")
        elif action == "unlock" and self.other is not None:
            self.other.close()
            self.other = None
        elif action == "touch":
            self.db.with_name("STOP").touch()
            self.command("stopped", self.want == ("stopped", True))
        elif action in COMMANDS:
            state, flatten = COMMANDS[action], action == "flatten"
            written = "SELECT COUNT(*) FROM events WHERE code = 'CONTROL_STOPPED'"
            before = self.rows(written)
            try:
                with self.command_time():
                    answer = paper.set_control(self.db, state, flatten=flatten)
            except PaperError:
                assert state != "stopped", "PAP-R2: a stop raised"
                assert self.other is not None, f"PAP-R4: {action} failed with the lock free"
                return
            self.command(state, flatten)
            if state == "stopped":
                self.answers.append((answer, self.rows(written) != before))

    @contextmanager
    def command_time(self) -> Iterator[None]:
        """A command that waits: the time it takes is not taken from the wait of the session."""
        now, self.in_command = self.now, True
        try:
            yield
        finally:
            self.now, self.in_command = now, False

    def command(self, state: str, flatten: bool) -> None:
        self.want = (state, flatten)
        self.wanted.append(self.want)
        self.stopped_at = self.bar if self.want == ("stopped", False) else None

    def rows(self, sql: str) -> list[tuple[Any, ...]]:
        return rows(self.db, sql)

    # the session
    def run(self, **options: Any) -> dict[str, Any]:
        world = self

        class Feed(paper.DatasetFeed):
            def history(self) -> list[paper.Batch]:
                return []

            def batches(self, cancel: Any) -> Iterator[paper.Batch]:
                for world.bar, batch in enumerate(BATCHES):
                    world.wanted = [world.want]
                    world.polls = world.reads = 0
                    world.at("before")
                    yield batch

        def emit(kind: str, payload: dict[str, Any]) -> None:
            if kind == "bar":
                world.traded.append(world.bar)
                world.at("written")

        opts = paper.PaperOptions(
            alpha="stop_probe",
            dataset="sample_panel",
            max_order_value=1e9,
            min_bars=WARM_UP + 1,
            db=self.db,
            **options,
        )
        feed = Feed(self.settings, "sample_panel")
        try:
            return paper.run_paper(self.settings, opts, feed, _core.CancelToken(), emit)
        finally:
            if self.problems:
                raise self.problems[0]

    def tables(self) -> list[list[tuple[Any, ...]]]:
        """What a session leaves, without its id and the times of the computer."""
        return [
            self.rows("SELECT * FROM bars ORDER BY datetime, symbol"),
            self.rows("SELECT * FROM equity ORDER BY datetime"),
            self.rows("SELECT * FROM decisions ORDER BY datetime, symbol"),
            self.rows(
                "SELECT fill_id, datetime, symbol, side, qty, price, fee, pnl, reason FROM fills"
                " ORDER BY fill_id"
            ),
        ]


BATCHES: list[paper.Batch] = []


def quick(path: Path, timeout: float = 0) -> sqlite3.Connection:
    """No wait of SQLite's own, and no wait for the disk: no test here cuts the power."""
    conn = sqlite3.connect(path, timeout=0)
    conn.execute("PRAGMA synchronous=OFF")
    return conn


@pytest.fixture
def world(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Callable[[Script], World]]:
    BATCHES[:] = paper.DatasetFeed(settings, "sample_panel")._batches()[:SHORT]
    made: list[World] = []
    real_evaluate = paper.evaluate

    def evaluate(*args: Any) -> Any:
        made[-1].at("alpha")
        return real_evaluate(*args)

    real_control = paper._control_now

    def control_now(conn: sqlite3.Connection, db: Path) -> Any:
        found = real_control(conn, db)
        if not conn.in_transaction:
            made[-1].read()
        return found

    class Clock:
        monotonic = staticmethod(lambda: made[-1].monotonic())
        sleep = staticmethod(lambda seconds: made[-1].sleep(seconds))

    monkeypatch.setattr(paper, "evaluate", evaluate)
    monkeypatch.setattr(paper, "_control_now", control_now)
    monkeypatch.setattr(paper, "_time", Clock)
    monkeypatch.setattr(sqlite_wait, "time", Clock)
    monkeypatch.setattr(paper, "_open", quick)
    monkeypatch.setattr(paper.alerts_service, "paper_stopped", lambda *args, **kwargs: None)

    def new(script: Script) -> World:
        if made:
            made[-1].do("unlock")
        root = tmp_path / f"w{len(made)}"
        root.mkdir()
        made.append(World(settings, root, script))
        return made[-1]

    yield new
    made[-1].do("unlock")


def scripts(*actions: str, most: int = 6) -> st.SearchStrategy[Script]:
    step = st.tuples(
        st.integers(WARM_UP, SHORT - 1), st.sampled_from(MOMENTS), st.sampled_from(actions)
    )
    # A wait needs a lock taken before it: half of the scripts begin with one.
    lock = st.tuples(st.integers(WARM_UP, 5), st.sampled_from(MOMENTS[:5]), st.just("lock"))
    first = st.one_of(st.just(()), lock.map(lambda one: (one,)))
    rest = st.lists(step, max_size=most).map(tuple)
    return st.tuples(first, rest).map(lambda two: two[0] + two[1])


EVERYTHING = ("lock", "unlock", "stop", "flatten", "touch", "pause", "resume")


def every(cases: st.SearchStrategy[Script], *fixed: Script) -> Callable[..., Any]:
    """A case runs a session on real files, so a test draws a fifth of ``LOGIC_CASES``."""

    def decorate(test: Callable[[Any, Script], None]) -> Any:
        run: Callable[..., None]
        if next(iter(inspect.signature(test).parameters)) == "wait":

            def run(wait: Any, script: Plan) -> None:
                test(wait, script)

        else:

            def run(world: Any, script: Script) -> None:
                test(world, script)

        run.__name__, run.__doc__ = test.__name__, test.__doc__
        checked = given(script=cases)(run)
        for script in fixed:
            checked = example(script=script)(checked)
        return hypothesis_settings(
            max_examples=max(200, CASES // 5),
            deadline=None,
            database=None,
            phases=PHASES,
            suppress_health_check=[HealthCheck.function_scoped_fixture],
        )(checked)

    return decorate


@every(
    scripts(*EVERYTHING),
    ((3, "alpha", "lock"), (3, "alpha", "stop")),
    ((3, "written", "lock"), (4, "waiting", "stop")),
    ((3, "written", "lock"), (4, "waiting", "touch")),
    ((3, "alpha", "flatten"), (3, "alpha", "stop")),
    ((3, "begin", "stop"),),
)
def test_pap_r1_after_a_stop_no_bar_is_traded(world: Any, script: Script) -> None:
    w = world(script)
    trades: list[tuple[int, tuple[str, bool]]] = []
    w.look = lambda moment: trades.append((w.bar, w.want)) if moment == "written" else None
    summary = w.run()
    for bar, want in trades:
        assert want != ("stopped", False), f"PAP-R1: bar {bar} was traded after the stop: {script}"
    if w.stopped_at is not None:
        assert summary["stopped"], f"PAP-R1: the summary does not say stopped: {script}"
        # The iteration of the stop, or the next one when that bar was already written.
        assert w.bar <= w.stopped_at + 1, f"PAP-R1: ended at bar {w.bar}: {script}"


@every(
    scripts("lock", "unlock", "stop", "flatten"),
    ((3, "alpha", "lock"), (3, "alpha", "stop")),
    ((3, "written", "stop"),),
)
def test_pap_r2_a_stop_answers_and_says_when_the_row_was_not_written(
    world: Any, script: Script
) -> None:
    w = world(script)
    w.run()
    for answer, written in w.answers:
        assert answer["stop_file"] and answer["control_state"] == "stopped", f"PAP-R2: {answer}"
        # A flatten that needs a later bar says so in the same warning (PAP-R14).
        says = "The control row was not written" in answer.get("warning", "")
        assert says == (not written), f"PAP-R2: {written=} {answer=}: {script}"


@every(
    scripts("lock", "unlock", "flatten", "pause", "resume"),
    ((4, "alpha", "flatten"),),
    ((4, "written", "lock"), (4, "written", "flatten")),
    ((4, "alpha", "lock"), (4, "waiting", "flatten")),
)
def test_pap_r3_flatten_ends_the_session_when_it_holds_nothing(world: Any, script: Script) -> None:
    # The last command is a flatten, early enough for the bars that fill it.
    w = world((*[s for s in script if s[0] < 5], (5, "before", "flatten")))
    summary = w.run()
    assert summary["stopped"] and not summary["positions"], f"PAP-R3: {summary}: {script}"
    # Bar 5 orders what closes the positions and bar 6 fills it.
    assert w.bar <= 6, f"PAP-R3: it went on to bar {w.bar}: {script}"
    since = paper._iso(BATCHES[5].time)
    raw = dict(w.rows("SELECT datetime, MAX(ABS(raw_weight)) FROM decisions GROUP BY datetime"))
    opened = {stamp for stamp, weight in raw.items() if stamp >= since and weight}
    assert not opened, f"PAP-R3: it opened something at {opened}: {script}"
    assert w.rows("SELECT details FROM events WHERE code = 'STOPPED'") == [
        ('{"flatten": true}',)
    ], f"PAP-R3: {script}"


@every(
    scripts(*EVERYTHING),
    ((3, "alpha", "pause"), (5, "waiting", "resume")),
    ((3, "written", "pause"), (3, "written", "resume")),
    ((3, "written", "flatten"), (3, "written", "resume")),
    ((3, "written", "stop"), (3, "written", "lock"), (3, "written", "resume")),
)
def test_pap_r4_the_last_command_that_answered_counts(world: Any, script: Script) -> None:
    w = world(script)
    states: dict[int, list[tuple[str, bool]]] = {}
    w.look = lambda moment: states.__setitem__(w.bar, w.wanted)
    summary = w.run()
    if w.want[0] != "stopped" and not w.ending:
        assert (w.bar, summary["stopped"]) == (SHORT - 1, False), f"PAP-R4: ended: {script}"
    for bar, wanted in states.items():
        during = {state for state, _ in wanted}
        if during == {"running"} and bar >= WARM_UP:
            assert bar in w.traded, f"PAP-R4: bar {bar} was not traded: {script}"
        if during == {"paused"}:
            assert bar not in w.traded, f"PAP-R4: bar {bar} was traded in a pause: {script}"


@every(
    scripts("lock", "unlock", "pause", "resume", "stop", "flatten"),
    ((3, "alpha", "lock"),),
)
def test_pap_r5_the_lock_is_held_for_one_whole_bar(world: Any, script: Script) -> None:
    w = world(script)

    def look(moment: str) -> None:
        if w.other is None:
            try:
                with held(w.db):
                    pass
            except sqlite3.OperationalError as exc:
                raise AssertionError(f"PAP-R5: {exc} at bar {w.bar}, {moment}: {script}") from exc
        stored = [r[0] for r in w.rows("SELECT datetime FROM equity ORDER BY datetime")]
        traded = [paper._iso(BATCHES[bar].time) for bar in w.traded]
        assert stored == traded, f"PAP-R5: {stored} for {traded} at {moment}: {script}"
        parts = w.rows("SELECT datetime FROM bars GROUP BY datetime HAVING COUNT(*) != 3")
        assert parts == [], f"PAP-R5: half a bar {parts} at {moment}: {script}"

    w.look = look
    w.run()


@every(scripts("lock", "unlock", "stop"), ((3, "alpha", "lock"),))
def test_pap_r6_a_reader_does_not_wait(world: Any, script: Script) -> None:
    w = world(script)

    def look(moment: str) -> None:
        before = w.now
        try:
            counts = paper.status(w.db)["counts"]["decisions"]
            table = paper.read_table(w.db, "equity").get("datetime", [])
        except sqlite3.OperationalError as exc:
            raise AssertionError(f"PAP-R6: {exc} at {moment}: {script}") from exc
        assert w.now == before, f"PAP-R6: a reader waited: {script}"
        assert (counts, len(table)) == (len(w.traded),) * 2, f"PAP-R6: {counts}, {table}: {script}"

    w.look = look
    w.run()


@every(
    scripts(*EVERYTHING),
    ((3, "written", "touch"),),
    ((3, "written", "lock"), (3, "written", "stop")),
    ((3, "written", "lock"), (3, "written", "stop"), (3, "written", "unlock")),
)
def test_pap_r7_a_new_session_trades_every_bar_and_keeps_the_old_files(
    world: Any, script: Script
) -> None:
    broken = (None, 0, 1)[len(script) % 3]  # the move at which `--new-session` is interrupted
    w = world(script)
    w.run()
    w.do("unlock")
    stop, old = w.db.with_name("STOP"), w.tables()
    said = stop.read_bytes() if stop.exists() else None
    if broken is not None:
        renames = 0
        real = Path.rename

        def rename(path: Path, target: Path, real: Any = real, broken: int = broken) -> Path:
            nonlocal renames
            renames += 1
            if renames > broken:
                raise KeyboardInterrupt
            return real(path, target)

        with pytest.MonkeyPatch.context() as patch, suppress(KeyboardInterrupt):
            patch.setattr(Path, "rename", rename)
            paper._set_aside(w.db, paper._stop_mark(w.db))
        if said is not None:
            assert stop.exists(), f"PAP-R7: the stop was lost at move {broken}: {script}"
    w.script, w.traded, w.want = (), [], ("running", False)
    fresh = w.run(new_session=True)
    assert (fresh["bars_processed"], fresh["stopped"]) == (SHORT - WARM_UP, False), (
        f"PAP-R7: {fresh['bars_processed']} bars, move {broken}: {script}"
    )
    (archive,) = w.db.parent.glob("paper.*.old")
    kept = [path.read_bytes() for path in w.db.parent.glob("paper.*.STOP")]
    assert kept == ([] if said is None else [said]), f"PAP-R7: {kept}: {script}"
    assert not stop.exists()
    w.db = archive
    assert w.tables() == old, f"PAP-R7: the archive differs: {script}"


@every(
    scripts("lock", "unlock", "stop", "touch"),
    ((3, "alpha", "stop"),),
    ((3, "written", "lock"), (4, "waiting", "touch")),
)
def test_pap_r8_a_wait_a_stop_and_a_restart_change_no_result(world: Any, script: Script) -> None:
    calm = world(())
    calm.run()
    w = world(script)
    while True:
        w.run()
        if not check(w):
            break
        w.do("unlock")
        w.do("resume")
    assert w.tables() == calm.tables(), f"PAP-R8: {script}"


def check(w: World) -> bool:
    """True when a stop ended the session before its last bar."""
    return w.want[0] == "stopped" and len(w.traded) < SHORT - WARM_UP


@every(scripts("lock", "stop", "touch", "pause", "resume"), ((3, "written", "stop"),))
def test_pap_r9_a_new_session_is_refused_while_one_runs(world: Any, script: Script) -> None:
    w = world(script)

    def look(moment: str) -> None:
        files = {p.name for p in w.db.parent.iterdir()}
        with w.command_time(), pytest.raises(PaperError, match="Nothing was archived"):
            paper._set_aside(w.db, paper._stop_mark(w.db))
        assert {p.name for p in w.db.parent.iterdir()} == files, f"PAP-R9: {script}"

    w.look = look
    w.run()


# -- the rules of the wait ------------------------------------------------------------------------
#
# A session that follows a dataset and has no new bar, on an hourly dataset for up to an hour.
#
# PAP-R10  A stop in the wait ends the session within one second, whoever has the write lock, and
#          leaves its files free. Allowed: a stop at 2.0 s, over at 2.9 s. Refused: over with the
#          next bar. (A session that has its bar and waits for the lock ends as PAP-R1 says, and
#          tries for STOP_SECONDS to write that it did.)
# PAP-R11  `stop --flatten` in the wait ends the session within one second when it holds nothing and
#          has ordered nothing. Else it goes on until the next bars close the positions, at the
#          prices of those bars; a symbol without a bar stays open. Refused: a fill, or an end with
#          a position, before the next bar.
# PAP-R12  A pause, a resume and a flatten in the wait are told by the session at its next look, each
#          once, and `paper status` shows them at once.
# PAP-R13  The wait changes nothing: it holds no lock, writes nothing, reads an unchanged dataset no
#          second time, and the same bars give the same fills, equity and decisions as without a look.
# PAP-R14  The answer of `stop --flatten` says that it needs the next bars exactly when it does.
#
# A case is a script of times in the wait and what somebody does then: a command, a lock, or a bar
# that is written to the dataset, whole or first without one of its symbols. The clock is the test's.

TICK = 0.05
END = 240  # 12 s, in which six polls look for bars
OLD = 3  # bars that are there before the session starts


class Wait:
    """One session that follows a dataset, and the others that touch its files."""

    def __init__(self, settings: Settings, root: Path, plan: Plan, looks: bool = True) -> None:
        self.settings, self.looks = settings, looks
        self.plan = sorted(plan, key=lambda step: step[0])
        self.db = root / "paper.sqlite3"
        self.now = 0.0
        self.token = _core.CancelToken()
        self.other: sqlite3.Connection | None = None
        self.bars, self.files, self.reads = OLD, 1, 0
        self.want, self.since = ("running", False), 0.0
        self.resting = self.stopped_resting = False
        self.in_command = False
        self.told: list[str] = []
        self.traded: list[float] = []
        self.answers: list[tuple[float, bool, dict[str, Any]]] = []
        self.look: Callable[[], None] = lambda: None
        self.over_at: float | None = None
        self.write(self.bars)

    def write(self, bars: int, without: int = 0) -> None:
        """Replace the dataset, as a live job does."""
        rows = [(b.time, *row) for b in BATCHES[:bars] for row in b.rows]
        columns = ["datetime", "symbol", "open", "high", "low", "close", "volume"]
        frame = pl.DataFrame(rows[: len(rows) - without], schema=columns, orient="row")
        data.write_parquet_atomic(frame, self.settings.data_dir / "followed.parquet")

    def sleep(self, seconds: float) -> None:
        """A wait for the lock; the time of a command that waits is not the session's."""
        self.advance(max(seconds, TICK))

    def rest(self, seconds: float) -> None:
        """The wait for a bar."""
        self.look()
        self.resting = True
        self.advance(seconds)
        self.resting = False

    def advance(self, seconds: float) -> None:
        until = round(self.now + seconds, 6)
        while not self.in_command and self.plan and self.plan[0][0] * TICK <= until:
            when, action = self.plan.pop(0)
            self.now = max(self.now, when * TICK)
            self.do(action)
        self.now = until
        if not self.in_command and until >= END * TICK:
            self.do("unlock")
            self.token.cancel()

    def do(self, action: str) -> None:
        if action == "lock" and self.other is None:
            self.other = sqlite3.connect(self.db, timeout=0, isolation_level=None)
            self.other.execute("BEGIN EXCLUSIVE")
        elif action == "unlock" and self.other is not None:
            self.other.close()
            self.other = None
        elif action in ("bar", "part") and self.bars < SHORT:
            whole = action == "bar"
            self.bars += whole
            self.files += 1
            self.write(self.bars + (not whole), without=not whole)
        elif action == "touch":
            self.db.with_name("STOP").touch()
            self.command("stopped", self.want == ("stopped", True))
        elif action in COMMANDS:
            state, flatten = COMMANDS[action], action == "flatten"
            now, self.in_command = self.now, True
            try:
                answer = paper.set_control(self.db, state, flatten=flatten)
            except PaperError:
                assert self.other is not None and state != "stopped", action
                return
            finally:
                self.now, self.in_command = now, False
            self.command(state, flatten)
            self.answers.append((self.now, flatten, answer))

    def command(self, state: str, flatten: bool) -> None:
        if (state, flatten) != self.want:
            self.want, self.since = (state, flatten), self.now
            self.stopped_resting = self.resting

    def run(self) -> dict[str, Any] | None:
        """The summary, or None for a session that still waited at the end of the script."""
        world = self

        class Feed(paper.DatasetFeed):
            def __setattr__(self, name: str, value: Any) -> None:
                if name != "over" or world.looks:  # without the look: the feed of a live session
                    super().__setattr__(name, value)
                else:
                    super().__setattr__(name, None)

        def emit(kind: str, payload: dict[str, Any]) -> None:
            if kind == "bar":
                world.traded.append(world.now)
            elif kind == "notice":
                world.told.append(payload["message"])

        opts = paper.PaperOptions(
            alpha="stop_probe",
            dataset="followed",
            max_order_value=1e9,
            min_bars=WARM_UP + 1,
            follow=True,
            db=self.db,
        )
        feed = Feed(self.settings, "followed", follow=True, poll=2.0, sleep=self.rest)
        try:
            return paper.run_paper(self.settings, opts, feed, self.token, emit)
        except CancelledError:
            return None
        finally:
            self.over_at = self.now

    def rows(self, sql: str) -> list[tuple[Any, ...]]:
        return rows(self.db, sql)

    tables = World.tables


@pytest.fixture
def wait(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Callable[..., Wait]]:
    BATCHES[:] = paper.DatasetFeed(settings, "sample_panel")._batches()[:SHORT]
    made: list[Wait] = []
    real_read = data.read_frame

    def read_frame(*args: Any) -> Any:
        made[-1].reads += 1
        return real_read(*args)

    class Clock:
        monotonic = staticmethod(lambda: made[-1].now)
        sleep = staticmethod(lambda seconds: made[-1].sleep(seconds))

    monkeypatch.setattr(paper, "_time", Clock)
    monkeypatch.setattr(sqlite_wait, "time", Clock)
    monkeypatch.setattr(paper, "STOP_SECONDS", 5.0)
    monkeypatch.setattr(paper, "_open", quick)
    monkeypatch.setattr(paper.data_service, "read_frame", read_frame)
    monkeypatch.setattr(paper.alerts_service, "paper_stopped", lambda *args, **kwargs: None)

    def new(plan: Plan, looks: bool = True) -> Wait:
        if made:
            made[-1].do("unlock")
        root = tmp_path / f"f{len(made)}"
        root.mkdir()
        made.append(Wait(settings, root, plan, looks))
        return made[-1]

    yield new
    made[-1].do("unlock")


def plans(*actions: str) -> st.SearchStrategy[Plan]:
    """Bars at any time, and up to six of ``actions``."""
    step = st.tuples(st.integers(1, END - 30), st.sampled_from(actions))
    bar = st.tuples(st.integers(1, END - 30), st.sampled_from(("bar", "bar", "part")))
    return st.tuples(st.lists(bar, max_size=5), st.lists(step, max_size=6)).map(
        lambda two: (*two[0], *two[1])
    )


HELD = ((1, "bar"), (45, "bar"), (90, "bar"))  # ordered at 4.0 s, held from 6.0 s on


@every(
    plans(*EVERYTHING),
    ((3, "stop"),),
    ((3, "lock"), (4, "stop")),
    (*HELD, (150, "lock"), (151, "touch")),
    ((1, "bar"), (3, "lock"), (100, "stop")),
    ((1, "lock"), (41, "bar"), (118, "stop")),  # in the last step before a look for bars
)
def test_pap_r10_a_stop_in_the_wait_ends_the_session_within_a_second(
    wait: Any, script: Plan
) -> None:
    w = wait(script)
    stop = ("stopped", False)

    def look() -> None:
        assert w.want != stop, f"PAP-R10: it waits on after the stop at {w.since}: {script}"

    w.look = look
    summary = w.run()
    if w.want == stop:
        late = w.over_at - w.since
        most = 1.0 if w.stopped_resting else 1.0 + paper.STOP_SECONDS
        assert late <= most, f"PAP-R10: over {late:.2f} s after the stop: {script}"
        assert summary and summary["stopped"], f"PAP-R10: {summary}: {script}"
        assert not [at for at in w.traded if at > w.since], f"PAP-R10: traded: {script}"
        if w.other is None:
            names = {path.name for path in w.db.parent.iterdir()}
            assert names == {"paper.sqlite3", "STOP"}, f"PAP-R10: {names}: {script}"
            shown = paper.status(w.db)
            ends = w.rows("SELECT details FROM events WHERE code = 'STOPPED'")
            if w.told and "its state file does not say so" in w.told[-1]:  # it was locked
                assert "lock" in {action for _, action in script}, f"PAP-R10: {w.told}: {script}"
                assert shown["stop_file"] and not ends, f"PAP-R10: {ends}: {script}"
            else:
                assert shown["control_state"] == "stopped", f"PAP-R10: {script}"
                assert ends == [('{"flatten": false}',)], f"PAP-R10: {ends}: {script}"


def last_flatten(script: Plan, at: int) -> Plan:
    """``script`` with a flatten as its last command."""
    kept = [s for s in script if s[1] in ("bar", "part") or (s[0] < at and s[1] != "touch")]
    return (*kept, (at, "unlock"), (at, "flatten"))


@every(
    plans("lock", "unlock", "pause", "resume"),
    (),
    HELD,
    ((1, "bar"), (45, "bar")),
    ((1, "bar"), (45, "bar"), (90, "bar"), (160, "bar"), (200, "bar")),
    ((1, "part"), (81, "bar"), (82, "bar"), (121, "part")),
)
def test_pap_r11_a_flatten_in_the_wait_closes_at_the_next_bars_only(
    wait: Any, script: Plan
) -> None:
    script = last_flatten(script, 150)
    w = wait(script)
    summary = w.run()
    after = [at for at in w.traded if at > w.since]
    held = w.rows(
        "SELECT symbol, SUM(CASE side WHEN 'BUY' THEN qty ELSE -qty END) FROM fills GROUP BY symbol"
    )
    if summary is None:
        assert "The positions close at" in " ".join(w.told), f"PAP-R11: {w.told}: {script}"
        whole = "part" not in {action for _, action in script}
        assert len(after) < 2 or not whole, f"PAP-R11: two bars did not end it: {script}"
        return
    assert summary["stopped"] and not summary["positions"], f"PAP-R11: {summary}: {script}"
    assert all(abs(qty) < 1e-9 for _, qty in held), f"PAP-R11: {held}: {script}"
    if not after:
        assert w.over_at - w.since <= 1.0, f"PAP-R11: over at {w.over_at}: {script}"
    assert w.rows("SELECT details FROM events WHERE code = 'STOPPED'") == [
        ('{"flatten": true}',)
    ], f"PAP-R11: {script}"
    # Every fill has its row in the dataset, and the open of that row but for the slippage.
    frame = pl.read_parquet(w.settings.data_dir / "followed.parquet")
    opens = {(paper._iso(at), symbol): price for at, symbol, price in
             frame.select("datetime", "symbol", "open").iter_rows()}  # fmt: skip
    for when, symbol, price in w.rows("SELECT datetime, symbol, price FROM fills"):
        there = opens.get((when, symbol))
        assert there and abs(price / there - 1) < 0.001, (
            f"PAP-R11: {symbol} filled at {price} at {when}, its bar has {there}: {script}"
        )


@every(
    plans(*EVERYTHING),
    ((3, "pause"), (30, "resume"), (60, "pause")),
    ((3, "pause"), (4, "resume")),
    (*HELD, (150, "flatten"), (170, "resume")),
)
def test_pap_r12_the_session_tells_each_change_once(wait: Any, script: Plan) -> None:
    w = wait(script)
    words = {"paused": "paused", "running": "running", "stopped": "The positions close"}
    changes = [words["running"]]

    def look() -> None:
        told = ["running", *w.told]
        assert told[-1].startswith(words[w.want[0]]), f"PAP-R12: {told} for {w.want}: {script}"
        assert paper.status(w.db)["control_state"] == w.want[0], f"PAP-R12: {script}"
        if changes[-1] != words[w.want[0]]:
            changes.append(words[w.want[0]])
        assert len(told) == len(changes), f"PAP-R12: {told}, seen {changes}: {script}"

    # A hand-made STOP file is not in the row that `status` shows, and a lock keeps the row as it is.
    w.plan = [step for step in w.plan if step[1] not in ("touch", "lock")]
    w.look = look
    w.run()


@every(
    plans("lock", "unlock", "pause", "resume", "flatten"),
    ((1, "part"), (30, "bar"), (45, "bar")),
    (*HELD, (150, "flatten"), (160, "bar")),
    ((1, "bar"), (45, "pause"), (90, "bar"), (130, "resume")),
)
def test_pap_r13_the_wait_changes_nothing(wait: Any, script: Plan) -> None:
    w = wait(script)
    last: list[Any] = [None, 0]
    looks = itertools.count()

    def look() -> None:
        if next(looks) % 4:  # what was written stays, so a later look finds it too
            return
        if w.other is None:
            with held(w.db):  # raises when the session has the lock
                pass
        own = w.rows("SELECT id FROM events WHERE code NOT LIKE 'CONTROL_%'")
        seen = [*w.tables(), own]
        if last[0] is not None and len(w.traded) == last[1] and len(seen[0]) == len(last[0][0]):
            assert seen == last[0], f"PAP-R13: the wait wrote something: {script}"
        last[:] = [seen, len(w.traded)]
        # The start reads it once for the history and once for the first look.
        assert w.reads <= w.files + 1, f"PAP-R13: read {w.reads} times: {script}"

    w.look = look
    summary = w.run()
    found, traded = w.tables(), len(w.traded)
    calm = wait(script, looks=False)
    calm.run()
    if summary is not None and summary["stopped"] and len(calm.traded) > traded:
        # The flatten had nothing to close and ended it: without the look it takes the next bar too.
        assert not summary["positions"], f"PAP-R13: {script}"
        last_bar = max((row[0] for row in found[1]), default="")
        # The fills have their time in the second column, the other tables in the first.
        same = [
            [r for r in table if r[at] <= last_bar]
            for table, at in zip(calm.tables()[1:], (0, 0, 1), strict=True)
        ]
        assert found[1:] == same, f"PAP-R13: other results: {script}"
        return
    assert found[1:] == calm.tables()[1:], f"PAP-R13: other results: {script}"


@every(
    plans("pause", "resume"),
    (),
    HELD,
    ((1, "bar"),),
    ((1, "bar"), (45, "bar"), (110, "pause")),
)
def test_pap_r14_the_answer_of_a_flatten_says_that_it_needs_bars(wait: Any, script: Plan) -> None:
    w = wait(last_flatten([s for s in script if s[0] < 150], 150))
    summary = w.run()
    ((_, _, answer),) = [one for one in w.answers if one[1]]
    says = "The positions close at the open of the next bars" in answer.get("warning", "")
    # A session that needs no bar takes none after the flatten and ends.
    needs = summary is None or w.traded[-1:] > [w.since]
    assert says == needs, f"PAP-R14: {says=} {summary=}: {script}"
