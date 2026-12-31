"""The runner of a harness program (Spec 29 section 10): how it starts, what it reads, and that
nothing it started is left when a turn ends. Every program here is a small script of the test."""

from __future__ import annotations

import contextlib
import json
import os
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from vector_trading.errors import CancelledError, ConfigError
from vector_trading.services.chat.drivers.connection import ConnectionClock
from vector_trading.services.chat.harness_run import (
    ERRORS_KEPT,
    KeyGuard,
    Run,
    ask,
    cut_lines,
)

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="process groups of POSIX")

KEY = "mk-9f3Q_marker.key"
#: A program that starts a child, which ignores a polite end, writes both ids and then waits.
FAMILY = """
import os, signal, subprocess, sys, time
code = "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)"
child = subprocess.Popen([sys.executable, "-IS", "-c", code])
with open(sys.argv[1] + ".new", "w") as out:
    out.write(f"{os.getpid()} {child.pid}")
os.replace(sys.argv[1] + ".new", sys.argv[1])
"""


def words(body: str, *more: str) -> list[str]:
    return [sys.executable, "-IS", "-c", body, *more]


def until(true: Callable[[], bool], seconds: float = 20.0) -> None:
    end = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < end, "it did not happen in time"
        time.sleep(0.01)


def runs(pid: int) -> bool:
    """Whether the process is there and is no zombie."""
    try:
        state = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8").rpartition(")")[2].split()[0]
    except FileNotFoundError:
        if Path("/proc/self/stat").exists():
            return False
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        return True
    except ProcessLookupError:
        return False
    return state != "Z"


def reaped(pid: int) -> bool:
    """Whether this process has no child ``pid`` any more, not even a zombie."""
    try:
        os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
    except ChildProcessError:
        return True
    return False


def family(file: Path) -> tuple[int, int]:
    until(file.is_file)
    program, child = file.read_text(encoding="utf-8").split()
    return int(program), int(child)


def gone(file: Path) -> None:
    program, child = family(file)
    assert reaped(program), "the program is left as a zombie or still runs"
    until(lambda: not runs(child), 5.0)


# ---------------------------------------------------------------------------------- how it starts


def test_a_program_gets_its_words_folder_and_environment_and_no_input(tmp_path: Path) -> None:
    body = (
        "import json, os, sys\n"
        "print(json.dumps([sys.argv[1:], os.getcwd(), os.environ.get('ONLY'), 'HOME' in os.environ,"
        " sys.stdin.read(), os.getpgid(0) == os.getpid()]))"
    )
    odd = "a b; $(touch nope) `x` *"
    with Run(words(body, odd), folder=tmp_path, environment={"ONLY": "1"}) as run:
        (line,) = run.lines()
        assert run.end() == (0, "")
    assert json.loads(line) == [[odd], str(tmp_path), "1", False, "", True]
    assert list(tmp_path.iterdir()) == []


def test_a_program_that_is_not_there_is_an_error_with_its_name(tmp_path: Path) -> None:
    with (
        pytest.raises(ConfigError, match=r"Failed to start harness '.*nope'"),
        Run([str(tmp_path / "nope")]),
    ):
        pass


# ---------------------------------------------------------------------------------- what it reads


def test_lines_are_cut_at_the_line_feed_only() -> None:
    said = "a\rb\u2028c\x0bd\x85e\x1cf\n\nlast".encode()
    for size in (1, 2, 3, 1000):
        chunks = (said[at : at + size] for at in range(0, len(said), size))
        assert list(cut_lines(chunks)) == ["a\rb\u2028c\x0bd\x85e\x1cf".encode(), b"", b"last"]
    assert list(cut_lines(iter([]))) == []
    assert list(cut_lines(iter([b"a\n"]))) == [b"a"]


def test_a_line_over_the_limit_is_left_out_and_the_next_one_is_read() -> None:
    chunks: Iterator[bytes] = iter([b"ab", b"cdef", b"gh\nok\nabc", b"defgh"])
    assert list(cut_lines(chunks, limit=5)) == [b"ok"]


def test_a_sign_that_comes_in_two_reads_and_a_line_feed_in_the_middle_of_one() -> None:
    body = (
        "import sys, time\nout = sys.stdout.buffer\n"
        "for part in (b'\\xe2\\x82', b'\\xac\\n', b'x\\xe2\\n\\x82\\xac', b'end'):\n"
        "    out.write(part); out.flush(); time.sleep(0.05)"
    )
    with Run(words(body)) as run:
        lines = list(run.lines())
        run.end()
    # The byte of a line feed ends a line wherever it is; what is broken is so in the output.
    assert lines == ["€".encode(), b"x\xe2", b"\x82\xacend"]


def test_a_program_that_fills_the_error_output_first_is_read_to_its_end() -> None:
    body = (
        "import sys\nsys.stderr.write('x' * 3_000_000 + 'the end'); sys.stderr.flush()\n"
        "print('answer'); sys.exit(4)"
    )
    with Run(words(body)) as run:
        assert list(run.lines()) == [b"answer"]
        code, errors = run.end()
    assert code == 4
    assert len(errors) == ERRORS_KEPT
    assert errors.endswith("the end")


def test_a_long_output_of_a_slow_reader_is_whole() -> None:
    body = "import sys\nfor n in range(40000): print(n, 'y' * 200)"
    with Run(words(body)) as run:
        found = 0
        for line in run.lines():
            assert line.startswith(b"%d " % found)
            found += 1
            if found == 1:
                time.sleep(0.3)  # the program must wait, and lose nothing
        assert run.end()[0] == 0
    assert found == 40000


# ---------------------------------------------------------------------------------- how it ends


@pytest.mark.parametrize("first", ["", "print('one', flush=True)\n"], ids=["before", "during"])
def test_stop_before_and_during_the_output_ends_the_whole_family(
    tmp_path: Path, first: str
) -> None:
    file, stop = tmp_path / "ids", threading.Event()
    body = first + FAMILY + "while True: time.sleep(0.05)"
    seen: list[bytes] = []
    with Run(words(body, str(file)), stopped=stop.is_set) as run:
        family(file)
        threading.Timer(0.2, stop.set).start()
        began = time.monotonic()
        seen += run.lines()
        run.end()
    assert run.ended == "stop"
    assert time.monotonic() - began < 10
    assert seen == ([b"one"] if first else [])
    gone(file)


def test_no_line_is_given_after_stop() -> None:
    stop = threading.Event()
    body = "while True: print('x' * 50, flush=True)"
    with Run(words(body), stopped=stop.is_set) as run:
        lines = run.lines()
        next(lines)
        stop.set()
        until(lambda: run.ended == "stop")
        assert list(lines) == []
        run.end()


def test_a_reader_that_stops_reading_ends_the_whole_family(tmp_path: Path) -> None:
    file = tmp_path / "ids"
    body = FAMILY + "while True: print('x' * 1000, flush=True)"
    with contextlib.suppress(RuntimeError), Run(words(body, str(file))) as run:
        next(run.lines())
        raise RuntimeError("the reader ends early")
    gone(file)


def test_a_child_that_outlives_the_program_and_holds_the_output_is_ended(tmp_path: Path) -> None:
    file = tmp_path / "ids"
    body = FAMILY + "print('answer', flush=True); sys.exit(3)"
    began = time.monotonic()
    with Run(words(body, str(file))) as run:
        assert list(run.lines()) == [b"answer"]
        code, _ = run.end()
    assert (code, run.ended) == (3, None)
    assert time.monotonic() - began < 15
    gone(file)


def test_a_child_that_still_writes_after_the_program_is_read(tmp_path: Path) -> None:
    child = "import time\nfor n in range(4): time.sleep(0.3); print(n, flush=True)"
    body = f"import subprocess, sys\nsubprocess.Popen([sys.executable, '-IS', '-c', {child!r}])"
    with Run(words(body)) as run:
        assert list(run.lines()) == [b"0", b"1", b"2", b"3"]
        assert run.end()[0] == 0


def test_a_program_that_closes_its_output_and_goes_on_can_be_stopped(tmp_path: Path) -> None:
    file, stop = tmp_path / "ids", threading.Event()
    body = FAMILY + "os.close(1); os.close(2); time.sleep(60)"
    with Run(words(body, str(file)), stopped=stop.is_set) as run:
        threading.Timer(0.5, stop.set).start()
        run.end()
        assert run.ended == "stop"
    gone(file)


def test_a_program_that_never_reaches_its_service_is_ended_by_the_clock(tmp_path: Path) -> None:
    file, clock = tmp_path / "ids", ConnectionClock(0.3)
    body = "print('trying', flush=True)\n" + FAMILY + "time.sleep(60)"
    with Run(words(body, str(file)), clock=clock) as run:
        for _ in run.lines():
            family(file)
            clock.fail("no route")
        run.end()
    assert run.ended == "connection"
    assert clock.message("demo").endswith("(no route)")
    gone(file)


def test_a_clock_that_was_cleared_lets_the_program_go_on() -> None:
    clock = ConnectionClock(0.2)
    clock.fail("no route")
    clock.clear()
    with Run(words("import time; time.sleep(0.6); print('answer')"), clock=clock) as run:
        assert list(run.lines()) == [b"answer"]
        assert run.end()[0] == 0
    assert run.ended is None


def test_a_carriage_return_in_the_error_output_is_the_end_of_a_line() -> None:
    body = "import sys; sys.stderr.buffer.write(b'10%\\r90%\\r\\nbad key\\nend\\r')"
    with Run(words(body)) as run:
        assert list(run.lines()) == []
        assert run.end() == (0, "10%\n90%\nbad key\nend\n")
    asked = ask(words(body), 20.0)
    assert asked is not None and asked.errors == "10%\n90%\nbad key\nend\n"


# ------------------------------------------------------------------------------------ one question


def test_ask_gives_the_answer_and_the_exit_code() -> None:
    asked = ask(words("import sys; print('1.2'); sys.stderr.write('w'); sys.exit(2)"), 20.0)
    assert asked is not None
    assert (asked.code, asked.output, asked.errors) == (2, "1.2", "w")
    assert ask(["/nope/nothing"], 1.0) is None


def test_ask_ends_a_program_that_never_answers(tmp_path: Path) -> None:
    file = tmp_path / "ids"
    began = time.monotonic()
    assert ask(words(FAMILY + "time.sleep(60)", str(file)), 0.6) is None
    assert time.monotonic() - began < 10
    if file.is_file():
        gone(file)


def test_a_stop_while_a_question_waits_is_a_stop(tmp_path: Path) -> None:
    file, stop = tmp_path / "ids", threading.Event()
    threading.Timer(0.5, stop.set).start()
    with pytest.raises(CancelledError):
        ask(words(FAMILY + "time.sleep(60)", str(file)), 60.0, stopped=stop.is_set)
    if file.is_file():
        gone(file)


# ------------------------------------------------------------------------------------- the key


def pieces(text: str, size: int) -> list[str]:
    return [text[at : at + size] for at in range(0, len(text), size)]


@pytest.mark.parametrize("size", [1, 2, 7, 100])
@pytest.mark.parametrize(
    "said",
    [
        f"bad key {KEY}.",
        f"a word x{KEY}y with it",
        f"{KEY}{KEY}",
        f"{KEY[:5]}\n{KEY[5:]}",
        f"{KEY[:5]}\x1b[1;31m{KEY[5:]}\x1b[0m",
        f"{KEY[:4]}{KEY}",
        "".join(f"\\u{ord(ch):04x}" for ch in KEY),
    ],
    ids=["plain", "in-a-word", "twice", "wrapped", "coloured", "starts-again", "escaped"],
)
def test_the_key_never_comes_out_of_a_text_in_pieces(said: str, size: int) -> None:
    guard = KeyGuard(KEY)
    shown = "".join(guard.feed(part) for part in pieces(said, size)) + guard.flush()
    assert "[redacted]" in shown
    assert shown == guard.clean(said)
    assert not guard.holds(shown)


def test_a_text_without_the_key_comes_out_as_it_was() -> None:
    said = f"mk-9f3 {KEY[:-1]} and mk-\nmore \\ \\u00 \x1b[0m done {KEY[:6]}"
    for key in (KEY, None, ""):
        guard = KeyGuard(key)
        shown = "".join(guard.feed(part) for part in pieces(said, 3)) + guard.flush()
        assert shown == said
        assert guard.clean(said) == said
        assert not guard.holds(said)


def test_a_piece_is_shown_as_soon_as_it_cannot_be_the_key() -> None:
    guard = KeyGuard(KEY)
    assert guard.feed("hello mk") == "hello "
    assert guard.feed("ay") == "mkay"
    assert guard.flush() == ""


def test_the_key_is_found_in_every_text_of_a_table() -> None:
    guard = KeyGuard(KEY)
    held = {"n": 1, f"x{KEY}": [KEY, {"deep": (f"{KEY}!", None, 1.5)}]}
    clean = guard.deep(held)
    assert KEY not in repr(clean)
    assert clean == {"n": 1, "x[redacted]": ["[redacted]", {"deep": ["[redacted]!", None, 1.5]}]}
