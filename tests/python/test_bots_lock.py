"""The bots lock nesting and the CLI paths that rely on it (Spec 31 sections 2.6 and 7.4)."""

from __future__ import annotations

import json
import multiprocessing
import os
import subprocess
import sys
import threading
import time
from contextlib import AbstractContextManager
from multiprocessing.synchronize import Event as MpEvent
from pathlib import Path

import pytest
from typer.testing import CliRunner

from vector_trading.cli.main import app
from vector_trading.services.bots import _lock as lock_module
from vector_trading.services.bots import departments as departments_module
from vector_trading.services.bots import store as store_module
from vector_trading.services.bots._lock import FileLock, bots_lock, is_locked
from vector_trading.services.bots.errors import BotBusy
from vector_trading.services.bots.paths import bots_root


@pytest.fixture
def home(tmp_path: Path) -> Path:
    """A temporary home, as the CLI tests use."""
    (tmp_path / "alphas").mkdir()
    return tmp_path


def run_pbt(home: Path, *args: str) -> tuple[int, str, str]:
    """Run ``pbt`` in process against ``home``."""
    result = CliRunner().invoke(app, [*args, "--home", str(home)])
    return result.exit_code, result.stdout, result.stderr


def ok_data(out: tuple[int, str, str]) -> dict[str, object]:
    """The ``data`` object of a successful ``--json`` envelope."""
    code, stdout, stderr = out
    assert code == 0, stderr + stdout
    envelope = json.loads(stdout)
    assert envelope["ok"] is True
    return envelope["data"]


# -- the lock -------------------------------------------------------------------------------------


def test_a_nested_lock_in_one_thread_does_not_wait(tmp_path: Path) -> None:
    root = bots_root(tmp_path)

    with bots_lock(root, timeout=0.3):  # noqa: SIM117 - the nesting is the subject
        with bots_lock(root, timeout=0.0):
            with bots_lock(root, timeout=0.0):
                pass


def test_a_nested_lock_matches_the_resolved_root(tmp_path: Path) -> None:
    root = bots_root(tmp_path)

    with bots_lock(root, timeout=0.3):  # noqa: SIM117 - the nesting is the subject
        with bots_lock(root / ".." / "bots", timeout=0.0):
            pass


def test_another_thread_waits_until_the_first_releases(tmp_path: Path) -> None:
    root = bots_root(tmp_path)
    attempted = threading.Event()
    acquired = threading.Event()
    failures: list[BaseException] = []

    def worker() -> None:
        attempted.set()
        try:
            with bots_lock(root, timeout=2.0):
                acquired.set()
        except BaseException as exc:  # pragma: no cover - reported by the assert below
            failures.append(exc)

    with bots_lock(root, timeout=0.3):
        thread = threading.Thread(target=worker)
        thread.start()
        assert attempted.wait(timeout=1.0)
        assert not acquired.wait(timeout=0.3), "the second thread must wait for the first"
    thread.join(timeout=3.0)

    assert not thread.is_alive()
    assert failures == []
    assert acquired.is_set()


def test_another_thread_gets_bot_busy_after_the_timeout(tmp_path: Path) -> None:
    root = bots_root(tmp_path)
    started = threading.Event()
    outcomes: list[BaseException] = []

    def worker() -> None:
        started.set()
        try:
            with bots_lock(root, timeout=0.3):
                outcomes.append(AssertionError("the lock was acquired while it was held"))
        except BaseException as exc:  # pragma: no cover - reported by the assert below
            outcomes.append(exc)

    with bots_lock(root, timeout=0.3):
        thread = threading.Thread(target=worker)
        thread.start()
        assert started.wait(timeout=1.0)
        thread.join(timeout=2.0)
        assert not thread.is_alive()

    assert len(outcomes) == 1
    assert isinstance(outcomes[0], BotBusy)
    assert outcomes[0].code == "BOT_BUSY"


def test_the_lock_is_released_after_an_exception(tmp_path: Path) -> None:
    root = bots_root(tmp_path)

    with pytest.raises(RuntimeError, match="boom"):  # noqa: SIM117 - the nesting is tested
        with bots_lock(root, timeout=0.3):
            raise RuntimeError("boom")

    with bots_lock(root, timeout=0.3):
        pass


def test_a_failed_inner_block_keeps_the_outer_lock(tmp_path: Path) -> None:
    root = bots_root(tmp_path)

    with bots_lock(root, timeout=0.3):
        with pytest.raises(RuntimeError, match="boom"):  # noqa: SIM117 - the nesting is tested
            with bots_lock(root, timeout=0.3):
                raise RuntimeError("boom")
        with bots_lock(root, timeout=0.0):
            pass

    with bots_lock(root, timeout=0.3):
        pass


def _hold_lock_process(root: str, ready: MpEvent, release: MpEvent) -> None:
    with bots_lock(Path(root), timeout=5.0):
        ready.set()
        release.wait(timeout=10.0)


def test_another_process_gets_bot_busy_after_the_timeout(tmp_path: Path) -> None:
    root = bots_root(tmp_path)
    context = multiprocessing.get_context("spawn")
    ready = context.Event()
    release = context.Event()
    process = context.Process(target=_hold_lock_process, args=(str(root), ready, release))
    process.start()
    try:
        assert ready.wait(timeout=10.0), "the child process did not acquire the lock"
        started = time.monotonic()
        with pytest.raises(BotBusy) as exc, bots_lock(root, timeout=0.3):
            pass
        assert exc.value.code == "BOT_BUSY"
        assert time.monotonic() - started >= 0.25
    finally:
        release.set()
        process.join(timeout=10.0)
        if process.is_alive():
            process.terminate()
            process.join(timeout=2.0)


# -- the commands ---------------------------------------------------------------------------------


def test_bots_create_joins_a_department_in_one_lock(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_lock = bots_lock
    acquisitions: list[int] = []

    def short_lock(root: Path, timeout: float = 0.2) -> AbstractContextManager[None]:
        return real_lock(root, timeout=timeout)

    real_try_lock = lock_module._try_lock

    def counting_try_lock(fd: int) -> None:
        real_try_lock(fd)
        acquisitions.append(fd)

    monkeypatch.setattr(store_module, "bots_lock", short_lock)
    monkeypatch.setattr(departments_module, "bots_lock", short_lock)
    monkeypatch.setattr(lock_module, "_try_lock", counting_try_lock)

    ok_data(run_pbt(home, "departments", "create", "research", "--json"))
    ok_data(run_pbt(home, "bots", "list", "--json"))
    acquisitions.clear()

    data = ok_data(run_pbt(home, "bots", "create", "analyst", "--department", "research", "--json"))

    assert data["department"] == "research"
    # The Father bootstrap and the create take the file lock; the nested membership adds none.
    assert len(acquisitions) == 2, "the nested departments write must not take the file lock"
    departments = ok_data(run_pbt(home, "departments", "list", "--json"))
    assert departments["items"][0]["members"] == ["analyst"]


def test_departments_list_and_bots_list_agree_without_a_departments_file(home: Path) -> None:
    ok_data(run_pbt(home, "bots", "create", "scout", "--json"))
    ok_data(run_pbt(home, "bots", "create", "analyst", "--json"))
    assert not (home / "bots" / "departments.json").exists()

    departments = ok_data(run_pbt(home, "departments", "list", "--json"))
    assert departments == {"items": [], "unassigned": ["analyst", "scout"]}

    bots = ok_data(run_pbt(home, "bots", "list", "--json"))
    assert [item["id"] for item in bots["items"]] == ["father", "analyst", "scout"]

    unassigned = ok_data(run_pbt(home, "bots", "list", "--unassigned", "--json"))
    assert [item["id"] for item in unassigned["items"]] == ["analyst", "scout"]


# -- the single-instance file lock (Spec 32 section 8.2) -------------------------------------------

_HOLD_LOCK_SCRIPT = """
import sys
import time
from pathlib import Path

from vector_trading.services.bots._lock import FileLock

lock = FileLock(Path(sys.argv[1]))
if not lock.try_acquire():
    sys.exit(3)
Path(sys.argv[2]).write_text("ready", encoding="utf-8")
deadline = time.monotonic() + 10.0
while not Path(sys.argv[3]).exists():
    if time.monotonic() >= deadline:
        break
    time.sleep(0.01)
lock.release()
"""


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _child_env() -> dict[str, str]:
    env = dict(os.environ)
    repo = str(_repo_root())
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = repo if not existing else repo + os.pathsep + existing
    return env


def _wait_for(
    path: Path, process: subprocess.Popen[bytes], log: Path, timeout: float = 10.0
) -> None:
    deadline = time.monotonic() + timeout
    while not path.exists():
        if process.poll() is not None:
            detail = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
            pytest.fail(f"the child exited with {process.returncode} before the lock: {detail}")
        if time.monotonic() >= deadline:
            pytest.fail("the child did not take the lock in time")
        time.sleep(0.02)


def _stop_child(process: subprocess.Popen[bytes], release: Path) -> None:
    release.write_text("go", encoding="utf-8")
    try:
        process.wait(timeout=10.0)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5.0)


def test_file_lock_is_exclusive_across_processes(tmp_path: Path) -> None:
    lock_file = tmp_path / "locks" / "scheduler.lock"
    ready = tmp_path / "ready"
    release = tmp_path / "release"
    log = tmp_path / "child.log"
    with log.open("wb") as handle:
        process = subprocess.Popen(
            [sys.executable, "-c", _HOLD_LOCK_SCRIPT, str(lock_file), str(ready), str(release)],
            env=_child_env(),
            stdout=handle,
            stderr=subprocess.STDOUT,
        )
    try:
        _wait_for(ready, process, log)
        assert is_locked(lock_file) is True

        contender = FileLock(lock_file)
        assert contender.try_acquire() is False
        assert contender.held is False
    finally:
        _stop_child(process, release)

    assert process.returncode == 0
    assert is_locked(lock_file) is False
    assert FileLock(lock_file).try_acquire() is True


def test_the_operating_system_releases_the_file_lock_when_the_holder_dies(
    tmp_path: Path,
) -> None:
    lock_file = tmp_path / "locks" / "scheduler.lock"
    ready = tmp_path / "ready"
    release = tmp_path / "release"
    log = tmp_path / "child.log"
    with log.open("wb") as handle:
        process = subprocess.Popen(
            [sys.executable, "-c", _HOLD_LOCK_SCRIPT, str(lock_file), str(ready), str(release)],
            env=_child_env(),
            stdout=handle,
            stderr=subprocess.STDOUT,
        )
    try:
        _wait_for(ready, process, log)
        assert is_locked(lock_file) is True
    finally:
        process.kill()
        process.wait(timeout=10.0)

    assert is_locked(lock_file) is False


def test_two_file_lock_instances_in_one_process_conflict(tmp_path: Path) -> None:
    path = tmp_path / "locks" / "run-analyst.lock"
    first = FileLock(path)
    second = FileLock(path)

    assert first.held is False
    assert first.try_acquire() is True
    assert first.held is True
    assert second.try_acquire() is False
    assert second.held is False

    first.release()
    assert first.held is False
    assert second.try_acquire() is True
    second.release()


def test_file_lock_release_is_idempotent(tmp_path: Path) -> None:
    path = tmp_path / "locks" / "scheduler.lock"
    lock = FileLock(path)

    lock.release()
    assert lock.held is False
    assert lock.try_acquire() is True
    lock.release()
    lock.release()
    assert lock.held is False

    later = FileLock(path)
    assert later.try_acquire() is True
    later.release()


def test_file_lock_creates_private_directories_and_file(tmp_path: Path) -> None:
    path = tmp_path / ".schedules" / "locks" / "scheduler.lock"
    lock = FileLock(path)

    assert lock.try_acquire() is True
    try:
        assert path.is_file()
        if os.name == "posix":
            assert (path.parent.stat().st_mode & 0o777) == 0o700
            assert (path.stat().st_mode & 0o777) == 0o600
    finally:
        lock.release()


def test_is_locked_is_false_for_a_missing_file_and_follows_the_holder(tmp_path: Path) -> None:
    path = tmp_path / "locks" / "scheduler.lock"

    assert is_locked(path) is False
    assert not path.parent.exists(), "is_locked must not create the file"

    holder = FileLock(path)
    assert holder.try_acquire() is True
    try:
        assert is_locked(path) is True
    finally:
        holder.release()

    assert is_locked(path) is False
