"""Failure paths: a Rust panic, SIGTERM and the installed script (Spec 25 §9, Spec 13 §3.6, §8).

A panic is injected with the hidden ``_core._test_panic()`` hook, patched in for the engine call
of ``vth version``. Every run gets its own HOME, VT_HOME and working folder, and the subprocess
tests signal only the child they started.
"""

import contextlib
import json
import os
import queue
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import IO, Any

import pytest
import typer
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from vector_trading import _core
from vector_trading.cli import runner
from vector_trading.cli.main import app
from vector_trading.host import registry
from vector_trading.server.app import create_app
from vector_trading.services.settings import load_settings
from vector_trading.ta import clear_custom

REPO_ROOT = Path(__file__).resolve().parents[2]
MAIN = "vector_trading.cli.main"
PANIC_MESSAGE = "a panic injected by the test hook"
INTERNAL = {"code": "INTERNAL", "message": PANIC_MESSAGE, "details": {"type": "PanicException"}}


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A temporary HOME, VT_HOME and working folder; no VT_* setting leaks in."""
    for key in [k for k in os.environ if k.startswith("VT_")]:
        monkeypatch.delenv(key)
    user = tmp_path / "user"
    user.mkdir()
    vt_home = tmp_path / "vt"
    (vt_home / "alphas").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(user))
    monkeypatch.setenv("VT_HOME", str(vt_home))
    monkeypatch.chdir(tmp_path)
    return vt_home


@pytest.fixture
def panics(monkeypatch: pytest.MonkeyPatch) -> None:
    """``vth version`` calls the engine; make that call panic in Rust."""
    monkeypatch.setattr(_core, "version", _core._test_panic)


def invoke(home: Path, *args: str) -> Any:
    return CliRunner().invoke(app, [*args, "--home", str(home)])


# -- a Rust panic ---------------------------------------------------------------------------------


def test_the_hook_raises_pyo3_panic_exception() -> None:
    with pytest.raises(_core._PanicException, match=f"^{PANIC_MESSAGE}$") as caught:
        _core._test_panic()
    assert type(caught.value) is _core._PanicException
    assert not isinstance(caught.value, Exception)


@pytest.mark.usefixtures("panics")
def test_a_panic_is_internal_with_exit_2_in_text(home: Path) -> None:
    out = invoke(home, "version")
    assert out.exit_code == 2, out.output
    assert out.stdout == ""
    assert out.stderr.strip() == f"Error [INTERNAL]: {PANIC_MESSAGE}"


@pytest.mark.usefixtures("panics")
def test_a_panic_is_the_internal_envelope_with_json(home: Path) -> None:
    out = invoke(home, "version", "--json")
    assert out.exit_code == 2, out.output
    assert json.loads(out.stdout) == {"ok": False, "schema": "vt.error.v1", "error": INTERNAL}


@pytest.fixture
def client(home: Path) -> Iterator[TestClient]:
    """The application as ``tests/api/conftest.py`` builds it."""
    registry.clear()
    clear_custom()
    settings = load_settings({"VT_HOME": str(home)})
    with TestClient(create_app(settings, web_dist=home / "no_ui")) as c:
        yield c
    registry.clear()


@pytest.mark.usefixtures("panics")
def test_a_panic_through_the_gateway_is_the_same_envelope(client: TestClient) -> None:
    response = client.post("/api/v1/cli", json={"argv": ["version"]})
    assert response.status_code == 200
    assert response.json() == {"ok": False, "schema": "vt.error.v1", "error": INTERNAL}


def test_a_panic_before_the_command_runs_is_internal_in_process(home: Path) -> None:
    """A panic outside the command body (while Typer parses) still returns an envelope."""

    class PanickingRoot:
        def main(self, **_kwargs: Any) -> None:
            _core._test_panic()

    shared = runner.Shared(settings=load_settings({"VT_HOME": str(home)}))
    envelope = runner.run_in_process(PanickingRoot(), ["version"], shared=shared)
    assert envelope == {"ok": False, "schema": "vt.error.v1", "error": INTERNAL}


# -- other BaseException classes keep their behaviour ---------------------------------------------


@pytest.mark.parametrize(
    ("raised", "exit_code"), [(SystemExit(7), 7), (typer.Exit(3), 3), (typer.Abort(), 1)]
)
def test_exits_pass_through_unchanged(
    home: Path, monkeypatch: pytest.MonkeyPatch, raised: BaseException, exit_code: int
) -> None:
    def engine() -> str:
        raise raised

    monkeypatch.setattr(_core, "version", engine)
    out = invoke(home, "version", "--json")
    assert out.exit_code == exit_code
    assert '"INTERNAL"' not in out.output


def test_keyboard_interrupt_still_cancels(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def engine() -> str:
        raise KeyboardInterrupt

    monkeypatch.setattr(_core, "version", engine)
    out = invoke(home, "version", "--json")
    assert out.exit_code == 4
    assert json.loads(out.stdout)["error"]["code"] == "CANCELLED"


def test_generator_exit_is_not_caught(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def engine() -> str:
        raise GeneratorExit

    monkeypatch.setattr(_core, "version", engine)
    with pytest.raises(GeneratorExit):
        invoke(home, "version", "--json")


def test_the_panic_hook_stays_hidden() -> None:
    """Out of ``__all__`` and the stubs, and called by no code of the package."""
    import vector_trading

    stub = (REPO_ROOT / "vector_trading" / "_core.pyi").read_text()
    for name in ("_test_panic", "_PanicException"):
        assert name not in vector_trading.__all__
        assert name not in getattr(_core, "__all__", ())
        assert name not in stub
    callers = [
        path
        for path in (REPO_ROOT / "vector_trading").rglob("*.py")
        if "_test_panic" in path.read_text()
    ]
    assert callers == []


# -- functional: the real entry points in a subprocess --------------------------------------------


def isolated_env(home: Path) -> dict[str, str]:
    """The test process's environment (HOME is already temporary) with only VT_HOME set."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
    env["VT_HOME"] = str(home)
    return env


def pump(stream: IO[str], lines: "queue.Queue[str | None]") -> None:
    for line in stream:
        lines.put(line)
    lines.put(None)


def core_use(pid: int) -> tuple[float, float, bool]:
    """What the threads of ``pid`` did so far, added up: the seconds on a core and the seconds
    that they were ready and waited for one, and whether one of them waits for the machine now,
    ready for a core (``R``) or in the middle of a disk write (``D``) (Linux);
    ``(0.0, 0.0, False)`` where the system does not tell."""
    ran, waited, held = 0.0, 0.0, False
    for task in Path(f"/proc/{pid}/task").glob("*"):
        with contextlib.suppress(OSError, IndexError, ValueError):
            on_core, in_queue = (task / "schedstat").read_text().split()[:2]
            ran, waited = ran + int(on_core) / 1e9, waited + int(in_queue) / 1e9
            held |= (task / "stat").read_text().rpartition(")")[2].split()[0] in ("R", "D")
    return ran, waited, held


def signal_and_wait(proc: "subprocess.Popen[str]", signum: int) -> tuple[int, float]:
    """Send ``signum`` and wait for the end: the exit code, and the seconds ``vth`` itself needed.

    The limit of Spec 13 section 3.6 is for vth to reach its next safe point. It is not vth's time
    while a thread is ready to run and other programs have every core, nor while the disk writes:
    a cancelled sweep stops in about 0.2 s and then stores that it was cancelled, which is three
    syncs, each of them as slow as other programs make the disk. A wait of vth's own counts. The
    kernel adds a wait for a core when it ends, so a wait that began and ended between two looks
    is read from there: on a busy machine this test waits for a core as well.
    """
    not_its_own = 0.0
    sent = seen = time.monotonic()
    ran, waited, _ = core_use(proc.pid)
    proc.send_signal(signum)
    while True:
        time.sleep(0.005)
        now, (ran_now, waited_now, held) = time.monotonic(), core_use(proc.pid)
        if (code := proc.poll()) is not None:
            return code, seen - sent - not_its_own  # up to the last look that found it running
        off_core = now - seen if held else min(now - seen, max(0.0, waited_now - waited))
        not_its_own += max(0.0, off_core - max(0.0, ran_now - ran))
        seen, ran, waited = now, ran_now, waited_now
        assert seen - sent < 120, "the process did not end"


@pytest.mark.integration
def test_sigterm_cancels_a_sweep_with_exit_4(home: Path, tmp_path: Path) -> None:
    env = isolated_env(home)
    shutil.copy(REPO_ROOT / "alphas" / "sample_momentum.py", home / "alphas")
    seed = subprocess.run(
        [sys.executable, "-m", MAIN, "data", "sample", "--bars", "1200", "--json"],
        env=env,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert seed.returncode == 0, seed.stderr
    sweep = ["optimize", "-a", "sample_momentum", "-d", "sample_panel", "-g", "lookback=2..1000:1"]
    lines: queue.Queue[str | None] = queue.Queue()
    with (tmp_path / "stderr.log").open("w") as stderr:
        proc = subprocess.Popen(
            [sys.executable, "-m", MAIN, *sweep, "--ndjson"],
            env=env,
            cwd=tmp_path,
            stdout=subprocess.PIPE,
            stderr=stderr,
            text=True,
        )
        try:
            assert proc.stdout is not None
            reader = threading.Thread(target=pump, args=(proc.stdout, lines), daemon=True)
            reader.start()
            events: list[dict[str, Any]] = []
            while not events or events[-1]["event"] != "progress":
                line = lines.get(timeout=120)
                assert line is not None, "the sweep ended before its first progress event"
                events.append(json.loads(line))
            code, elapsed = signal_and_wait(proc, signal.SIGTERM)
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
    while (line := lines.get(timeout=10)) is not None:
        events.append(json.loads(line))
    proc.stdout.close()
    assert code == 4, (tmp_path / "stderr.log").read_text()
    assert elapsed <= 2.0
    assert events[-2]["event"] == "cancelled"
    assert events[-1]["event"] == "error"
    assert events[-1]["error"]["code"] == "CANCELLED"


@pytest.mark.integration
def test_the_installed_script_prints_the_version_envelope(home: Path, tmp_path: Path) -> None:
    script = Path(sys.executable).parent / "vth"
    assert script.is_file(), f"{script} is missing: install the package (make install)"
    proc = subprocess.run(
        [str(script), "version", "--json"],
        env=isolated_env(home),
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    envelope = json.loads(proc.stdout)
    assert envelope["ok"] is True
    assert envelope["schema"] == "vt.version.v1"


#: The real entry point, with a SIGINT delivered to the process as the command starts: after the
#: command is parsed and before it has made its cancel token.
_EARLY_SIGINT = """
import os, signal, sys
from vector_trading.cli import main, runner

real = runner._execute


def execute(fn, env, name, args, kwargs):
    if env._cancel is not None:
        raise SystemExit(90)  # the command already has a token: the test proves nothing
    os.kill(os.getpid(), signal.SIGINT)  # the handler runs here, before the token exists
    return real(fn, env, name, args, kwargs)


runner._execute = execute
sys.argv = ["vth", *sys.argv[1:]]
main.main()
"""


@pytest.mark.integration
@pytest.mark.parametrize("mode", ["--json", "--ndjson"])
def test_a_sigint_before_the_token_exists_cancels_the_command(
    home: Path, tmp_path: Path, mode: str
) -> None:
    """Ctrl-C between start-up and the command's first use of its token (BACK-03): the token is
    cancelled when it is made, so the command ends cancelled with exit 4."""
    env = isolated_env(home)
    shutil.copy(REPO_ROOT / "alphas" / "sample_momentum.py", home / "alphas")
    seed = subprocess.run(
        [sys.executable, "-m", MAIN, "data", "sample", "--bars", "300", "--json"],
        env=env,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert seed.returncode == 0, seed.stderr
    command = ["backtest", "-a", "sample_momentum", "-d", "sample_panel", "--rerun", mode]
    if mode == "--ndjson":
        command = ["optimize", "-a", "sample_momentum", "-d", "sample_panel"]
        command += ["-g", "lookback=2..40:1", mode]
    done = subprocess.run(
        [sys.executable, "-c", _EARLY_SIGINT, *command],
        env=env,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 4, done.stdout + done.stderr
    lines = [json.loads(line) for line in done.stdout.splitlines() if line.strip()]
    if mode == "--json":
        [envelope] = lines
        assert envelope["ok"] is False
        assert envelope["error"]["code"] == "CANCELLED"
    else:
        assert lines[-2]["event"] == "cancelled"
        assert lines[-1]["error"]["code"] == "CANCELLED"
        assert not any(e["event"] == "result" for e in lines)


@pytest.mark.integration
def test_without_a_signal_the_same_command_runs_to_its_result(home: Path, tmp_path: Path) -> None:
    """The control of the test above: the same entry point with no signal ends with exit 0."""
    env = isolated_env(home)
    shutil.copy(REPO_ROOT / "alphas" / "sample_momentum.py", home / "alphas")
    seed = subprocess.run(
        [sys.executable, "-m", MAIN, "data", "sample", "--bars", "300", "--json"],
        env=env,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert seed.returncode == 0, seed.stderr
    probe = _EARLY_SIGINT.replace("os.kill(os.getpid(), signal.SIGINT)", "pass")
    command = ["backtest", "-a", "sample_momentum", "-d", "sample_panel", "--rerun", "--json"]
    done = subprocess.run(
        [sys.executable, "-c", probe, *command],
        env=env,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert json.loads(done.stdout)["ok"] is True
