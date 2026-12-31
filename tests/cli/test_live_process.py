"""The process of a live session (Spec 33 section 14.9): its start, its end and its request.

The property test runs the code of the process in a thread, on the :class:`World` of the runner's
own tests. The other tests start real processes on a scratch home: the starter and the runner are
this file (:func:`starter` and :func:`runner`), with the in-memory venue and a clock that is a file
of the home. Every order that reaches the venue is a line of ``wire.txt``. No test opens a socket.
"""

from __future__ import annotations

import functools
import json
import logging
import os
import signal
import stat
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import psutil
import pytest
from hypothesis import HealthCheck, Phase, given, settings
from hypothesis import strategies as st

from tests.cli.test_live_session import (  # noqa: F401 - _clean is a fixture of this module too
    KEY,
    MINUTE,
    T0,
    Died,
    Minutes,
    World,
    _clean,
    a_world,
    at,
)
from tests.python.venue_double import write_site
from vector_trading import _core
from vector_trading.connectors.service import AccountRef
from vector_trading.errors import CancelledError, ConfigError
from vector_trading.services import follows, live, live_process, live_session, live_session_base
from vector_trading.services.live_want import Want

ROOT = Path(__file__).resolve().parents[2]
REF = AccountRef.parse(KEY)
rule = settings(
    max_examples=int(os.environ.get("LOGIC_CASES", "10")),
    deadline=None,
    # No shrinking: a failure is often a wait that ran out, and five events are short enough.
    phases=[Phase.explicit, Phase.generate],
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large],
)
posix = pytest.mark.skipif(os.name != "posix", reason="process groups and signals")


# -- the two programs of the tests -----------------------------------------------------------------


class Shared(World):
    """A world of several processes: the clock and the venue's orders are files of the home."""

    def clock(self) -> datetime:
        return datetime.fromisoformat((self.home / "clock.txt").read_text())

    def tick(self, count: int = 0) -> None:
        """``count`` more bars close, and every process sees the time of the test."""
        if count:
            self.now = self.bars[-1] + timedelta(hours=count, minutes=2)
        part = self.home / "clock.part"
        part.write_text(self.now.isoformat())
        part.replace(self.home / "clock.txt")
        if count:
            self.bar(count)

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.method != "GET":
            with (self.home / "wire.txt").open("a") as file:
                file.write(f"{request.method} {request.url.path}\n")
        return super().handler(request)

    def orders(self) -> int:
        wire = self.home / "wire.txt"
        return len(wire.read_text().splitlines()) if wire.exists() else 0


def program(name: str, *args: str) -> list[str]:
    code = (
        f"import sys; sys.path.insert(0, {str(ROOT)!r}); "
        f"from tests.python import venue_double; venue_double.serve_all(); "
        f"from tests.cli import test_live_process as t; sys.exit(t.{name}(*sys.argv[1:]))"
    )
    return [sys.executable, "-c", code, *args]


def runner(key: str) -> int:
    """The process of the session, with nothing injected but the venue and the clock."""
    world = Shared(Path(os.environ["VT_HOME"]))
    return live_process.main([key], connect=world.service, clock=world.clock)


def starter(home: str) -> int:
    """``live start`` in a process of its own, which then stays until it is killed."""
    world = Shared(Path(home))
    try:
        found = launch(world)
        print(found["state"], flush=True)
    except live_session.SessionRefused as exc:
        print(exc.code, flush=True)
    time.sleep(120)
    return 0


def launch(world: World, **changes: Any) -> dict[str, Any]:
    values = {"cancel": world.cancel, "clock": world.clock, "wait": 60.0, **changes}
    values.setdefault("command", lambda key: program("runner", key))
    options = values.pop("options", None) or world.options(poll=0.05)
    return live_process.start(world.settings, options, world.service, **values)


def sleeper(key: str) -> list[str]:
    return [sys.executable, "-c", "import time; time.sleep(60)"]


def exits(code: int) -> Callable[[str], list[str]]:
    return lambda key: [sys.executable, "-c", f"raise SystemExit({code})"]


class Gone:
    """A process that ended before anybody looked."""

    pid = 4711

    def wait(self) -> int:
        return 0


def processes(home: Path) -> list[psutil.Process]:
    """The living processes that run in ``home``: only a session's process does."""
    found = []
    for process in psutil.process_iter():
        try:
            if process.pid == os.getpid() or process.status() == psutil.STATUS_ZOMBIE:
                continue
            if process.cwd() == str(home):
                found.append(process)
        except psutil.Error:
            continue
    return found


@pytest.fixture
def world(tmp_path: Path) -> Iterator[Shared]:
    made = Shared(tmp_path / "home")
    made.tick()
    yield made
    for process in processes(made.home):
        process.kill()


def want_of(world: World) -> dict[str, Any]:
    found = Want(world.home, REF).read()
    assert found is not None
    return found


def until(ready: Callable[[], bool], seconds: float = 60.0) -> None:
    end = time.monotonic() + seconds
    while not ready():
        assert time.monotonic() < end, "nothing came"
        time.sleep(0.02)


# -- LIV-R6: the standing request ------------------------------------------------------------------

EVENTS = ("bar", "signal", "crash", "halt", "error", "stop", "stop file")


@rule
@given(events=st.lists(st.sampled_from(EVENTS), min_size=1, max_size=5))
def test_liv_r6_only_a_person_or_a_final_end_clears_the_request(events: list[str]) -> None:
    """LIV-R6 over any order of bars, signals, crashes, final ends and stops.

    After a signal or a crash the request says exactly what it said, a bar that comes then is not
    traded, and the same request runs again. After a final end or a stop it is ``stopped``.
    """
    with a_world() as world, pytest.MonkeyPatch.context() as patch:
        want = Want(world.home, REF, clock=world.clock)
        options = world.options()
        plan = live_session_base.make_plan(world.settings, KEY, options, world.clock())
        real_finish, real_raised = live_session._Runner._finish, live_session._Runner._raised
        now = {"dies": False, "breaks": False}
        over: list[Any] = []

        def finish(self: Any, ended: Any) -> None:
            if not now["dies"]:  # a dead process writes nothing more
                real_finish(self, ended)

        def raised(self: Any, bar: datetime, exc: BaseException) -> None:
            if now["dies"]:
                raise exc
            real_raised(self, bar, exc)

        def on_request(request: httpx.Request) -> None:
            if now["dies"]:
                raise Died

        async def run_live(*args: Any, **kwargs: Any) -> Any:
            if now["breaks"]:
                raise RuntimeError  # nobody knows this error: the session does not go on
            return await real_run(*args, **kwargs)

        real_run = live.run_live
        patch.setattr(live, "run_live", run_live)
        # A process dies here, never the PC: what was written is there without a sync, and a busy
        # disk does not decide how long the test takes.
        patch.setattr(os, "fsync", lambda number: None)
        patch.setattr(live_session._Runner, "_finish", finish)
        patch.setattr(live_session._Runner, "_raised", raised)
        world.on_request = on_request

        def process() -> None:
            try:
                over.append(
                    live_process.run(
                        world.settings, KEY, world.service, cancel=world.cancel, clock=world.clock
                    )
                )
            except BaseException as exc:
                over.append(exc)

        def begin() -> None:
            before = (world.files.read() or {}).get("session")
            world.cancel = _core.CancelToken()
            over.clear()
            world.thread = threading.Thread(target=process, daemon=True)
            world.thread.start()

            def runs() -> bool:
                assert not over, over
                state = world.files.read()
                return bool(state and state["session"] != before and state["state"] == "running")

            until(runs)

        want.ask_running(options, plan, "user")
        begin()
        for event in events:
            before, sent = want_of(world), len(world.sends())
            if event == "bar":
                name = world.bar().strftime("%Y-%m-%dT%H:%M:%SZ")
                until(lambda name=name: world.status()["bar"] == {  # type: ignore[misc]
                    "at": name, "state": "done", "reason": None})  # fmt: skip
                assert len(world.sends()) == sent + 1 and want_of(world) == before
                continue
            if event == "signal":
                world.cancel.cancel()
            elif event in ("crash", "error"):
                now["dies" if event == "crash" else "breaks"] = True
                world.bar()
            elif event == "halt":
                world.service(lambda: True).halt(KEY, "stop now")
            elif event == "stop":
                live_process.stop(world.settings, KEY, clock=world.clock)
            else:  # ``live stop`` of an earlier vth writes the file only
                live_session.stop(world.settings, KEY, clock=world.clock)
            until(lambda: bool(over))
            assert world.thread is not None
            world.thread.join(30)
            after = want_of(world)
            if event in ("signal", "crash"):
                assert after == before and before["wanted"] == "running"
                assert world.status()["wait"]["reason"] == "RESTART"
                assert world.status()["needs_restart"] is True
            else:
                code = {"halt": "LIVE_SESSION_HALTED", "error": "LIVE_SESSION_ERROR"}.get(
                    event, "LIVE_SESSION_STOPPED"
                )
                assert after["wanted"] == "stopped"
                assert (after["ended"] is None) is (event == "stop")
                assert world.status()["stop"]["code"] == code
            now.update(dies=False, breaks=False)
            world.bar()
            assert len(world.sends()) == sent  # nobody runs, so nobody decides this one
            if event == "halt":
                world.service(lambda: True).resume(KEY)
            if after["wanted"] == "stopped":
                # A process that comes late for a request that is over runs nothing.
                late = live_process.run(
                    world.settings, KEY, world.service, cancel=world.cancel, clock=world.clock
                )
                assert late == 1 and want_of(world) == after
                want.ask_running(options, plan, "user")
            begin()
        world.cancel.cancel()
        until(lambda: bool(over))


def test_a_send_that_raises_is_settled_and_the_session_goes_on() -> None:
    """The POST ends with an error nobody knows, so the order may be at the venue: it is asked for
    by reading, sent once, and the request goes on saying ``running``."""
    with a_world() as world:
        Want(world.home, REF, clock=world.clock).ask_running(
            world.options(),
            live_session_base.make_plan(world.settings, KEY, world.options(), world.clock()),
            "user",
        )
        real = world.handler

        def handler(request: httpx.Request) -> httpx.Response:
            answer = real(request)
            if request.method == "POST" and len(world.sends()) == 1:
                raise RuntimeError
            return answer

        world.handler = handler  # type: ignore[method-assign]
        ended = world.play("02:30")
        assert len(world.sends()) == len(set(world.sends())) == len(world.hours()) == 3
        assert (ended["counts"]["failed"], ended["counts"]["decided"]) == (1, 2)
        assert ("waiting", "SETTLING") in world.told() and ("back", "SETTLING") in world.told()
        assert (world.files.read() or {})["stop"]["code"] == "LIVE_SESSION_STOPPED"
        assert want_of(world)["wanted"] == "running"


@pytest.mark.parametrize("newer", [False, True], ids=["a stop", "a newer request"])
def test_a_runner_that_comes_up_after_its_request_is_over_decides_nothing(
    world: Shared, monkeypatch: pytest.MonkeyPatch, newer: bool
) -> None:
    """The request changes after the process read it and before it holds the runner lock, so
    there is no stop file: only the request can tell the runner."""
    want = Want(world.home, REF, clock=world.clock)
    options = world.options()
    plan = live_session_base.make_plan(world.settings, KEY, options, world.clock())
    want.ask_running(options, plan, "user")
    real, looks = live_session._Runner._account, []

    def account(self: Any) -> Any:
        looks.append(1)
        if len(looks) == 1:
            live_process.stop(world.settings, KEY, clock=world.clock)
            if newer:
                want.ask_running(options, plan, "user")
        return real(self)

    monkeypatch.setattr(live_session._Runner, "_account", account)
    over: list[int] = []
    world.thread = threading.Thread(
        target=lambda: over.append(
            live_process.run(
                world.settings, KEY, world.service, cancel=world.cancel, clock=world.clock
            )
        ),
        daemon=True,
    )
    world.thread.start()
    world.thread.join(20)
    ended = not world.thread.is_alive()
    world.cancel.cancel()
    assert ended and over == [0] and world.reached == []
    assert want_of(world)["wanted"] == ("running" if newer else "stopped")


# -- LIV-R16: one runner, and it outlives its starter ----------------------------------------------


@posix
def test_liv_r16_the_runner_outlives_its_starter(world: Shared) -> None:
    """The starter's whole process group is killed; the next bar is decided and one order sent.
    Then a stop ends it, and the bar after that is left alone."""
    first = subprocess.Popen(
        program("starter", str(world.home)), stdout=subprocess.PIPE, start_new_session=True
    )
    assert first.stdout is not None
    assert first.stdout.readline().decode().strip() == "running"
    (process,) = processes(world.home)
    assert os.getsid(process.pid) == process.pid and process.terminal() is None
    os.killpg(first.pid, signal.SIGKILL)
    first.wait(30)
    first.stdout.close()
    world.tick(1)
    until(lambda: world.status()["bar"] is not None and world.status()["bar"]["state"] == "done")
    assert world.orders() == 1 and world.status()["state"] == "running"
    done = live_process.stop(world.settings, KEY, clock=world.clock)
    assert (done["state"], done["stop"]["code"]) == ("stopped", "LIVE_SESSION_STOPPED")
    assert (done["wanted"], done["needs_restart"]) == (False, False)
    until(lambda: not processes(world.home))
    world.tick(1)
    assert world.orders() == 1


@posix
def test_two_starts_at_once_give_one_session(world: Shared) -> None:
    both = [
        subprocess.Popen(
            program("starter", str(world.home)), stdout=subprocess.PIPE, start_new_session=True
        )
        for _ in range(2)
    ]
    try:
        answers = []
        for one in both:
            assert one.stdout is not None
            answers.append(one.stdout.readline().decode().strip())
        assert sorted(answers) == ["LIVE_SESSION_RUNNING", "running"]
        assert len(processes(world.home)) == 1 and want_of(world)["wanted"] == "running"
        # A third one, of either kind, is refused and changes nothing.
        before = want_of(world)
        for start in (launch, in_front):
            with pytest.raises(live_session.SessionRefused) as caught:
                start(world)
            assert caught.value.code == "LIVE_SESSION_RUNNING"
        assert want_of(world) == before and world.status()["state"] == "running"
    finally:
        for one in both:
            one.kill()
            one.wait(30)
            if one.stdout is not None:
                one.stdout.close()


@posix
def test_the_real_command_line_starts_a_process_that_a_signal_ends(
    world: Shared, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``vth live start`` as a person types it: nothing is injected. No bar comes, so no venue is
    called. SIGTERM ends the runner and leaves the request; ``live status`` says so."""
    wire = tmp_path / "wire.txt"
    path = write_site(tmp_path / "site", tmp_path / "book", wire, "binance-demo")
    monkeypatch.setenv("PYTHONPATH", path)

    def vth(*args: str) -> Any:
        env = {**os.environ, "VT_HOME": str(world.home), "VT_BOT_ID": ""}
        command = [sys.executable, "-m", "vector_trading.cli.main", *args, "--json"]
        done = subprocess.run(command, env=env, capture_output=True, timeout=100, check=False)
        return done.returncode, json.loads(done.stdout)

    code, out = vth(
        "live", "start", KEY, "-a", "steady", "-d", "feed", "--max-order-value", "98765"
    )
    assert (code, out.get("ok")) == (0, True), out
    assert (out["data"]["state"], out["data"]["wanted"]) == ("running", True)
    assert out["data"]["max_order_value"] == 98765
    assert out["warnings"] == ["No feed keeps 'feed' current. Run: vth data follow feed"]
    (process,) = processes(world.home)
    assert process.cmdline()[-3:] == ["-m", "vector_trading.services.live_process", KEY]
    assert "98765" not in " ".join(process.cmdline())
    before = want_of(world)
    process.send_signal(signal.SIGTERM)
    until(lambda: not world.files.locked())
    assert want_of(world) == before and before["wanted"] == "running"
    code, out = vth("live", "status", KEY)
    assert (out["data"]["state"], out["data"]["needs_restart"]) == ("waiting", True)
    assert out["data"]["wait"]["reason"] == "RESTART" and out["data"]["stop"] is None
    code, out = vth("live", "stop", KEY)
    assert (code, out["data"]["wanted"], out["data"]["needs_restart"]) == (0, False, False)
    log = live_process.log_path(world.home, REF)
    assert stat.S_IMODE(log.stat().st_mode) == 0o600
    assert "a signal ended the process; the request stays" in log.read_text()
    assert not wire.exists()


# -- a start that fails ----------------------------------------------------------------------------


def _refused(world: World, **changes: Any) -> live_session.SessionRefused:
    """A start that is refused: its request is cleared, and nothing was sent."""
    with pytest.raises(live_session.SessionRefused) as caught:
        launch(world, **changes)
    assert want_of(world)["wanted"] == "stopped"
    assert world.status()["state"] == "stopped" and world.status()["needs_restart"] is False
    assert world.reached == []
    return caught.value


def test_a_refusal_of_the_process_is_the_answer_of_the_start(world: Shared) -> None:
    """The account is halted after the checks and before the process looks."""

    def halted(key: str) -> list[str]:
        world.service(lambda: True).halt(KEY, "not now")
        return program("runner", key)

    refused = _refused(world, command=halted)
    assert refused.code == "LIVE_SESSION_HALTED" and "is halted" in str(refused)
    assert want_of(world)["ended"]["code"] == "LIVE_SESSION_HALTED"


@pytest.mark.parametrize(
    ("command", "wait", "code", "words"),
    [
        (exits(7), 30.0, "LIVE_SESSION_ERROR", "ended with exit code 7 before it ran"),
        (exits(3), 30.0, "LIVE_SESSION_RUNNING", "One account has one session"),
        (sleeper, 0.3, "LIVE_SESSION_TIMEOUT", "did not run within 0.3 s"),
        (lambda key: ["/no/such/program"], 30.0, "LIVE_SESSION_ERROR", "could not be started"),
    ],
    ids=["it dies", "another runner", "it hangs", "no program"],
)
def test_a_process_that_does_not_run_clears_the_request(
    world: Shared, command: Any, wait: float, code: str, words: str
) -> None:
    refused = _refused(world, command=command, wait=wait)
    assert refused.code == code and words in str(refused)
    assert want_of(world)["ended"]["code"] == code and str(world.home) not in str(refused)
    until(lambda: not processes(world.home))


def test_a_start_that_is_cancelled_clears_the_request(world: Shared) -> None:
    threading.Timer(0.3, world.cancel.cancel).start()
    with pytest.raises(CancelledError):
        launch(world, command=sleeper)
    assert want_of(world)["wanted"] == "stopped"


@pytest.mark.parametrize("when", ["while it checks", "while the process comes up"])
def test_a_stop_during_the_start_wins(
    world: Shared, monkeypatch: pytest.MonkeyPatch, when: str
) -> None:
    def stop() -> None:
        assert live_process.stop(world.settings, KEY, clock=world.clock)["state"] == "stopped"

    def command(key: str) -> list[str]:
        if when != "while it checks":
            stop()
        return program("runner", key)

    real = live_session.make_plan

    def slow(*args: Any) -> Any:
        if when == "while it checks":
            stop()
        return real(*args)

    monkeypatch.setattr(live_session, "make_plan", slow)
    assert _refused(world, command=command).code == "LIVE_SESSION_STOPPED"
    until(lambda: not processes(world.home))
    assert world.orders() == 0 and not world.files.locked()


@pytest.mark.parametrize(
    "changes",
    [
        {"max_order_value": None},
        {"max_order_value": float("inf")},
        {"max_orders_per_bar": 0},
        {"poll": 0.0},
        {"dataset": None},
        {"alpha": "other"},
    ],
    ids=str,
)
def test_a_start_refuses_what_the_runner_refuses_and_writes_nothing(
    world: Shared, changes: Any
) -> None:
    words = []
    for call in (
        lambda: launch(world, options=world.options(**changes)),
        lambda: world.run(**changes),
    ):
        with pytest.raises((ConfigError, live_session.SessionRefused)) as caught:
            call()
        words.append(str(caught.value))
    assert words[0] == words[1]
    assert Want(world.home, REF).read() is None and not world.files.state.exists()


def test_a_start_leaves_a_request_that_cannot_be_read(world: Shared) -> None:
    path = Want(world.home, REF).path
    path.write_bytes(b"{")
    with pytest.raises(live_session.SessionRefused) as caught:
        launch(world, command=sleeper)
    assert caught.value.code == "LIVE_SESSION_STATE" and path.read_bytes() == b"{"


# -- ``--foreground`` ------------------------------------------------------------------------------


def in_front(world: World) -> dict[str, Any]:
    return live_process.foreground(
        world.settings,
        world.options(),
        world.service,
        cancel=world.cancel,
        emit=lambda name, payload: world.events.append((name, payload)),
        gone=lambda: world.gone,
        clock=world.clock,
    )


@pytest.mark.parametrize(
    ("how", "code"),
    [
        ("ctrl-c", "LIVE_SESSION_STOPPED"),
        ("gone", "LIVE_SESSION_STOPPED"),
        ("stop", "LIVE_SESSION_STOPPED"),
        ("halt", "LIVE_SESSION_HALTED"),
    ],
)
def test_a_session_in_front_ends_as_before_and_clears_its_request(
    world: Shared, how: str, code: str
) -> None:
    """Also after an earlier session, whose request says ``stopped``."""
    live_process.stop(world.settings, KEY, clock=world.clock)
    found: list[Any] = []
    thread = threading.Thread(target=lambda: found.append(in_front(world)), daemon=True)
    thread.start()
    world.until(lambda: bool(world.events) or bool(found))
    assert (world.status()["state"], world.status()["wanted"]) == ("running", True)
    assert want_of(world).get("foreground") is True
    world.tick(1)
    world.until(lambda: world.events[-1][1]["bar"] is not None and world.orders() == 1)
    world.until(lambda: world.events[-1][1]["bar"]["state"] == "done")
    if how == "ctrl-c":
        world.cancel.cancel()
    elif how == "gone":
        world.gone = True
    elif how == "stop":
        live_process.stop(world.settings, KEY, clock=world.clock)
    else:
        world.service(lambda: True).halt(KEY, "stop now")
    thread.join(30)
    (ended,) = found
    assert (ended["state"], ended["stop"]["code"]) == ("stopped", code)
    assert (ended["wanted"], ended["needs_restart"]) == (False, False)
    assert [name for name, _ in world.events] == ["session", "bar", "bar", "stopped"]


# -- the stop --------------------------------------------------------------------------------------


def test_a_stop_without_a_runner_writes_the_request(world: Shared) -> None:
    done = live_process.stop(world.settings, KEY, actor="bot:analyst", clock=world.clock)
    assert (done["state"], done["wanted"]) == ("stopped", False)
    assert (want_of(world)["wanted"], want_of(world)["by"]) == ("stopped", "bot:analyst")


def test_a_stop_ends_the_runner_also_when_the_request_cannot_be_read(world: Shared) -> None:
    world.start()
    Want(world.home, REF).path.write_bytes(b"{")
    with pytest.raises(live_session.SessionRefused) as caught:
        live_process.stop(world.settings, KEY, clock=world.clock)
    assert caught.value.code == "LIVE_SESSION_STATE" and not world.files.locked()


# -- the environment, the command and the log ------------------------------------------------------


def test_the_environment_of_the_process_is_a_short_list(world: World) -> None:
    given = {
        "PATH": "/bin",
        "HOME": "/h",
        "VT_HOME": "relative",
        "VT_DATA_DIR": "elsewhere",
        "VT_PLUGINS_JS_DIR": "/p",
        "VT_DEMO_ONLY": "1",
        "VT_CONNECTORS_KEY": "k",
        "VT_CONNECTORS_BINANCE_API_KEY": "a",
        # None of these: a bot's identity, a cancel file, code to load, another program's token.
        "VT_BOT_ID": "analyst",
        "VT_CANCEL_FILE": "/c",
        "VT_CONNECTORS": "module:Class",
        "VT_UNSAFE_IMPORTS": "1",
        "PYTHONPATH": "/x",
        "LD_PRELOAD": "/x",
        "GITHUB_TOKEN": "t",
        "XVT_DATA_DIR": "/x",
    }
    made = world.settings
    assert live_process.child_env(made, given) == {
        "PATH": "/bin",
        "HOME": "/h",
        "VT_HOME": str(made.home),
        "VT_DATA_DIR": str(made.data_dir),
        "VT_ALPHAS_DIR": str(made.alphas_dir),
        "VT_PROFILES_DIR": str(made.profiles_dir),
        "VT_DB_PATH": str(made.db_path),
        "VT_PLUGINS_JS_DIR": "/p",
        "VT_DEMO_ONLY": "1",
        "VT_CONNECTORS_KEY": "k",
        "VT_CONNECTORS_BINANCE_API_KEY": "a",
    }


def test_the_packaged_app_runs_the_process_through_its_own_command(
    world: Shared, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The frozen program has no ``python -m``; the same words run the process here."""
    with monkeypatch.context() as patch:
        patch.setattr(sys, "frozen", True, raising=False)
        words = live_process.child_command(KEY)
        env = live_process.child_env(world.settings)
    assert words == [sys.executable, "live", "start", KEY, "--foreground"]
    assert env[live_process.MARK] == "1"
    assert live_process.MARK not in live_process.child_env(world.settings)
    # A comeback has a mark of its own, which is one for the packaged app too.
    spawned: list[Any] = []
    monkeypatch.setattr(live_process, "_spawn", lambda *args: spawned.append(args) or Gone())
    assert live_process.come_back(world.settings, KEY) == 4711
    (command, _, more) = spawned[0]
    assert command == live_process.child_command(KEY)
    assert more == {live_process.MARK: live_process.COMEBACK} and live_process.COMEBACK != "1"
    done = subprocess.run(
        [sys.executable, "-m", "vector_trading.cli.main", *words[1:]],
        env=env, cwd=ROOT, capture_output=True, timeout=100, check=False,
    )  # fmt: skip
    # Nobody asked for a session, so the process has nothing to run. Without the mark the same
    # words are a start that lacks its limit.
    assert (done.returncode, done.stdout, done.stderr) == (1, b"", b"")
    assert "nothing to run" in live_process.log_path(world.home, REF).read_text()


def test_the_log_keeps_one_older_file_and_nothing_of_other_loggers(world: World) -> None:
    path = live_process.log_path(world.home, REF)
    with live_process._log(world.home, REF) as log:
        logging.getLogger("httpx").error("signature=secret-word")
        for number in range(2600):
            log.info("%d %s", number, "x" * 1000)
    older = path.with_name(path.name + ".1")
    assert sorted(p.name for p in path.parent.glob("*.live.log*")) == [path.name, older.name]
    assert 0 < path.stat().st_size <= 1 << 20 and older.stat().st_size <= 1 << 20
    assert "secret-word" not in path.read_text() + older.read_text()
    if os.name == "posix":
        assert {stat.S_IMODE(p.stat().st_mode) for p in (path, older)} == {0o600}


# -- the bars that closed while the process was away (LIV-R33) ---------------------------------------


@pytest.fixture
def minutes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Minutes:
    """A world of one-minute bars whose session runs by ``live_process.run`` on its clock."""
    made = Minutes(tmp_path / "home")
    real = live_session.start
    monkeypatch.setattr(
        live_session, "start", functools.partial(real, monotonic=made.monotonic, sleep=made.sleep)
    )
    # A process that is killed writes no end of its session.
    monkeypatch.setattr(live_session._Runner, "_finish", lambda self, ended: None)
    asks(made)
    return made


def asks(world: Minutes) -> None:
    """A person asks for the session, as ``live start`` does."""
    options = world.options(poll=5.0)
    plan = live_session_base.make_plan(world.settings, KEY, options, world.clock())
    Want(world.home, REF, clock=world.clock).ask_running(options, plan, "user")


def lives(world: Minutes, until: datetime, comeback: bool = True) -> dict[str, Any]:
    """One process of the session, which is killed at ``until``; the status it left."""

    def killed() -> None:
        raise Died

    world.story = {until: killed}
    with pytest.raises(Died):
        live_process.run(
            world.settings, KEY, world.service, cancel=world.cancel, clock=world.clock,
            comeback=comeback,
        )  # fmt: skip
    world.story = None
    return world.status()


def away(world: Minutes, seconds: int) -> None:
    """The process is gone that long; the feed of the dataset goes on."""
    for _ in range(seconds):
        world._to(world.clock() + timedelta(seconds=1))
        world.second()


def logged(world: World) -> list[str]:
    """What the log says of starts and of bars that were left out, without its times."""
    lines = live_process.log_path(world.home, REF).read_text().splitlines()
    said = [line.partition(" ")[2] for line in lines]
    return [line for line in said if " runs, " in line or " skipped " in line]


GONE = "closed while the process of the session was away"


@pytest.mark.parametrize(
    ("seconds", "count", "line"),
    [
        (19, 1, f"bar 2026-01-01T00:03:00Z skipped it {GONE}"),
        (180, 3, f"bars 2026-01-01T00:03:00Z to 2026-01-01T00:05:00Z skipped 3 bars {GONE}"),
    ],
)
def test_the_bars_that_closed_while_the_process_was_away_are_named_and_counted(
    minutes: Minutes, seconds: int, count: int, line: str
) -> None:
    before = lives(minutes, at("00:03") + timedelta(seconds=1), comeback=False)
    assert (before["counts"]["skipped"], before["counts"]["decided"]) == (0, 3)
    assert before["bar"]["at"] == "2026-01-01T00:02:00Z"
    away(minutes, seconds)
    shown = lives(minutes, minutes.clock() + timedelta(seconds=2))
    runs = f"{shown['session']} runs, request 1"
    assert logged(minutes) == [runs, runs, line]
    assert shown["session"] == before["session"] and shown["back"]["count"] == 1
    assert shown["counts"] == {**before["counts"], "skipped": count}
    assert shown["bar"] == before["bar"]  # the claim of a bar does not move
    # The next bar is decided, and none of those.
    after = lives(minutes, minutes.clock() + 2 * MINUTE)
    first = 3 + count
    assert minutes.minutes() == [0, 1, 2, first, first + 1]
    assert after["counts"]["skipped"] == count and after["counts"]["decided"] == 5
    assert set(after) == set(before)  # ``live status`` has no key more
    assert "unseen_to" not in json.dumps(after)


def test_two_deaths_without_a_bar_between_them_count_no_bar_twice(minutes: Minutes) -> None:
    lives(minutes, at("00:03") + timedelta(seconds=1), comeback=False)
    away(minutes, 180)
    second = lives(minutes, minutes.clock() + timedelta(seconds=1))
    assert (second["counts"]["skipped"], second["bar"]["at"]) == (3, "2026-01-01T00:02:00Z")
    away(minutes, 1)
    third = lives(minutes, minutes.clock() + timedelta(seconds=1))
    assert third["counts"]["skipped"] == 3 and third["back"]["count"] == 2
    away(minutes, 57)  # two more bars close
    away(minutes, 60)
    fourth = lives(minutes, minutes.clock() + timedelta(seconds=1))
    assert fourth["counts"]["skipped"] == 5
    assert [line for line in logged(minutes) if GONE in line] == [
        f"bars 2026-01-01T00:03:00Z to 2026-01-01T00:05:00Z skipped 3 bars {GONE}",
        f"bars 2026-01-01T00:06:00Z to 2026-01-01T00:07:00Z skipped 2 bars {GONE}",
    ]
    assert minutes.minutes() == [0, 1, 2]


def test_a_new_start_begins_at_zero_and_names_nothing(minutes: Minutes) -> None:
    lives(minutes, at("00:03") + timedelta(seconds=1), comeback=False)
    away(minutes, 180)
    old = lives(minutes, minutes.clock() + timedelta(seconds=1))
    away(minutes, 120)
    asks(minutes)
    new = lives(minutes, minutes.clock() + timedelta(seconds=1), comeback=False)
    assert new["session"] != old["session"] and new["counts"]["skipped"] == 0
    assert (minutes.files.read() or {})["unseen_to"] is None
    assert len([line for line in logged(minutes) if GONE in line]) == 1


def test_a_bar_that_closes_while_a_new_session_starts_was_not_missed(
    minutes: Minutes, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It is history by the first look at the dataset, and no process was away."""
    real = live_session.load_priced

    def slow(*args: Any) -> Any:
        found = real(*args)
        away(minutes, 60)
        return found

    monkeypatch.setattr(live_session, "load_priced", slow)
    new = lives(minutes, minutes.clock() + timedelta(seconds=62), comeback=False)
    assert minutes.bars[-1] > datetime.fromisoformat(new["started_at"])
    assert (new["counts"]["skipped"], new["counts"]["decided"]) == (0, 0)
    assert not [line for line in logged(minutes) if GONE in line]


def test_a_state_file_from_before_this_key_is_read(minutes: Minutes) -> None:
    lives(minutes, at("00:03") + timedelta(seconds=1), comeback=False)
    state = json.loads(minutes.files.state.read_bytes())
    del state["unseen_to"]
    minutes.files.state.write_text(json.dumps(state))
    away(minutes, 180)
    assert lives(minutes, minutes.clock() + timedelta(seconds=1))["counts"]["skipped"] == 3


def test_a_followed_dataset_gives_no_warning(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    said = live_process.no_feed(world.settings, "btc-1h")
    assert said == "No feed keeps 'btc-1h' current. Run: vth data follow btc-1h"
    item = follows.Follow("btc-1h", "2026-01-01T00:00:00Z")
    monkeypatch.setattr(follows, "followed", lambda settings: [item])
    assert live_process.no_feed(world.settings, "btc-1h") is None
