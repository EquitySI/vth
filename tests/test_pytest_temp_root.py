"""The temporary folders of a pytest run: on disk, one root per worktree (tests/conftest.py).

The run tests make a small git worktree that holds this repository's ``tests/conftest.py`` and
``pyproject.toml``, and start real pytest processes in it with a home folder of their own.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import suppress
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parent.parent
VARIABLE = "PYTEST_DEBUG_TEMPROOT"
GIT = shutil.which("git") or "git"
DEADLINE = 180

needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")

# Each test writes a file, tells the outer test where, and reads the file again after the go.
PROBE = """
import os
import time
from pathlib import Path

import pytest

NOTES = Path(os.environ["PROBE_NOTES"])
NAME = os.environ["PROBE_NAME"]


@pytest.mark.parametrize("number", range(4))
def test_probe(tmp_path, number):
    mine = tmp_path / "mine"
    mine.write_text(NAME)
    note = NOTES / f"{NAME}-{number}.new"
    note.write_text(str(tmp_path))
    note.rename(note.with_suffix(".at"))
    deadline = time.monotonic() + 120
    while not (NOTES / f"{NAME}.go").exists():
        assert time.monotonic() < deadline
        time.sleep(0.02)
    assert mine.read_text() == NAME
    assert not (NOTES / f"{NAME}.fail").exists()
"""


@pytest.fixture(scope="module")
def conftest() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "temp_root_conftest", ROOT / "tests" / "conftest.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def git(folder: Path, *arguments: str) -> str:
    identity = ("-c", "user.name=t", "-c", "user.email=t@example.test")
    return subprocess.run(
        [GIT, *identity, *arguments], cwd=folder, capture_output=True, text=True, check=True
    ).stdout


class Runs:
    """Real pytest runs of ``PROBE`` in a linked git worktree, whose ``.git`` is a file."""

    def __init__(self, folder: Path) -> None:
        main = folder / "main"
        (main / "tests" / "deep").mkdir(parents=True)
        for name in ("tests/conftest.py", "pyproject.toml", ".gitignore"):
            shutil.copyfile(ROOT / name, main / name)
        (main / "tests" / "deep" / "test_probe.py").write_text(PROBE, encoding="utf-8")
        git(main, "init", "--quiet")
        git(main, "add", ".")
        git(main, "commit", "--quiet", "--no-verify", "-m", "probe")
        self.worktree = folder / "linked"
        git(main, "worktree", "add", "--quiet", str(self.worktree))
        assert (self.worktree / ".git").is_file()
        self.home = folder / "home"
        self.home.mkdir()
        self.notes = folder / "notes"
        self.notes.mkdir()
        self.started: list[subprocess.Popen[str]] = []

    def start(
        self, name: str, *options: str, folder: str = ".", temp_root: Path | None = None
    ) -> subprocess.Popen[str]:
        env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
        env |= {"PROBE_NOTES": str(self.notes), "PROBE_NAME": name, "HOME": str(self.home)}
        if temp_root is not None:
            env[VARIABLE] = str(temp_root)
        process = subprocess.Popen(
            [sys.executable, "-m", "pytest", "-q", *options],
            cwd=self.worktree / folder,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        self.started.append(process)
        return process

    def go(self, name: str) -> None:
        (self.notes / f"{name}.go").touch()

    def finish(self, process: subprocess.Popen[str], code: int = 0) -> None:
        output, _ = process.communicate(timeout=DEADLINE)
        assert process.returncode == code, output

    def run(
        self,
        name: str,
        *options: str,
        fails: bool = False,
        folder: str = ".",
        temp_root: Path | None = None,
    ) -> set[Path]:
        """One whole run; returns its base folders."""
        self.go(name)
        if fails:
            (self.notes / f"{name}.fail").touch()
        self.finish(self.start(name, *options, folder=folder, temp_root=temp_root), int(fails))
        return self.places(name)

    def places(self, name: str) -> set[Path]:
        """The parents of the folders that the tests of this run have had so far."""
        return {
            Path(note.read_text(encoding="utf-8")).parent
            for note in self.notes.glob(f"{name}-*.at")
        }

    @property
    def root(self) -> Path:
        """The one root that the runs of this worktree made."""
        (root,) = (self.home / ".cache" / "vth-pytest").iterdir()
        return root

    def kept(self) -> list[str]:
        return sorted(
            p.name for p in self.root.glob("pytest-of-*/*") if p.is_dir() and not p.is_symlink()
        )


@pytest.fixture
def runs(tmp_path: Path) -> Iterator[Runs]:
    made = Runs(tmp_path)
    yield made
    for process in made.started:
        with suppress(ProcessLookupError):
            process.kill()
        process.communicate()


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "home"
    folder.mkdir()
    monkeypatch.setenv("HOME", str(folder))
    return folder


def test_the_root_of_this_worktree_is_on_disk_and_not_under_tmp(conftest: ModuleType) -> None:
    assert conftest.WORKTREE == ROOT
    environ: dict[str, str] = {}
    conftest.use_worktree_temp_root(ROOT, environ)
    root = Path(environ[VARIABLE])
    assert root.parent == Path.home() / ".cache" / "vth-pytest"
    assert root.is_dir()
    assert Path("/tmp") not in root.parents  # noqa: S108
    assert ROOT not in root.parents


@pytest.mark.parametrize("value", ["", None])
def test_an_unset_or_empty_value_gets_the_root(
    conftest: ModuleType, tmp_path: Path, home: Path, value: str | None
) -> None:
    environ = {} if value is None else {VARIABLE: value}
    conftest.use_worktree_temp_root(tmp_path, environ)
    (root,) = (home / ".cache" / "vth-pytest").iterdir()
    assert environ == {VARIABLE: str(root)}


def test_the_value_of_the_caller_wins(conftest: ModuleType, tmp_path: Path, home: Path) -> None:
    environ = {VARIABLE: "/chosen/by/the/caller"}
    conftest.use_worktree_temp_root(tmp_path, environ)
    assert environ == {VARIABLE: "/chosen/by/the/caller"}
    assert list(home.iterdir()) == []


@pytest.mark.usefixtures("home")
def test_two_worktrees_have_two_roots(conftest: ModuleType, tmp_path: Path) -> None:
    roots = []
    for name in ("one", "two", "one"):
        environ: dict[str, str] = {}
        conftest.use_worktree_temp_root(tmp_path / name, environ)
        roots.append(environ[VARIABLE])
    assert roots[0] != roots[1]
    assert roots[0] == roots[2]


def test_only_the_lock_of_a_dead_process_is_removed(conftest: ModuleType, tmp_path: Path) -> None:
    ended = subprocess.Popen([sys.executable, "-c", ""])
    ended.wait()
    locks = {}
    for name, text in (("dead", str(ended.pid)), ("live", str(os.getpid())), ("starting", "")):
        folder = tmp_path / "pytest-of-someone" / f"pytest-{name}"
        folder.mkdir(parents=True)
        locks[name] = folder / ".lock"
        locks[name].write_text(text, encoding="utf-8")
    conftest.unlock_killed_runs(tmp_path)
    assert {name: lock.exists() for name, lock in locks.items()} == {
        "dead": False,
        "live": True,
        "starting": True,
    }


@needs_git
def test_a_run_leaves_the_worktree_clean(runs: Runs) -> None:
    (base,) = runs.run("failed", "-p", "no:xdist", fails=True)
    assert base.parent.parent == runs.root
    assert (base / "test_probe_0_0" / "mine").is_file()
    assert git(runs.worktree, "status", "--porcelain", "--untracked-files=all") == ""


@needs_git
def test_a_run_from_a_subfolder_uses_the_same_root(runs: Runs) -> None:
    (base,) = runs.run("deep", "-p", "no:xdist", folder="tests/deep")
    assert base.parent.parent == runs.root


@needs_git
def test_a_run_keeps_the_folder_that_its_caller_chose(runs: Runs, tmp_path: Path) -> None:
    (tmp_path / "chosen").mkdir()
    (base,) = runs.run("variable", "-p", "no:xdist", temp_root=tmp_path / "chosen")
    assert base.parent.parent == tmp_path / "chosen"
    assert list(runs.home.iterdir()) == []
    workers = runs.run("option", "-n", "2", f"--basetemp={tmp_path / 'given'}")
    assert workers == {tmp_path / "given" / "popen-gw0", tmp_path / "given" / "popen-gw1"}


@needs_git
def test_old_runs_do_not_pile_up(runs: Runs) -> None:
    ended = subprocess.Popen([sys.executable, "-c", ""])
    ended.wait()
    (first,) = runs.run("first", "-p", "no:xdist", fails=True)
    (first / ".lock").write_text(str(ended.pid), encoding="utf-8")  # as if it was killed
    (second,) = runs.run("second", "-p", "no:xdist", fails=True)
    assert second != first
    assert runs.kept() == [second.name]
    runs.run("third", "-p", "no:xdist")
    assert runs.kept() == [second.name], "a run that passed leaves no folder"


@needs_git
def test_two_runs_at_once_keep_their_own_folders(runs: Runs) -> None:
    started = {name: runs.start(name, "-n", "2") for name in ("one", "two")}
    deadline = time.monotonic() + DEADLINE
    while any(len(runs.places(name)) < 2 for name in started):
        assert time.monotonic() < deadline
        assert all(process.poll() is None for process in started.values())
        time.sleep(0.02)
    bases = {name: {place.parent for place in runs.places(name)} for name in started}
    assert [len(found) for found in bases.values()] == [1, 1]
    assert bases["one"] != bases["two"]
    assert all(base.parent.parent == runs.root for found in bases.values() for base in found)
    # The first run ends, and cleans up, while the second still needs its files.
    runs.go("one")
    runs.finish(started["one"])
    assert all(place.is_dir() for place in runs.places("two"))
    runs.go("two")
    runs.finish(started["two"])
    assert {place.name for place in runs.places("two")} == {"popen-gw0", "popen-gw1"}
