"""Fixtures for every test (Spec 26 section 4.7, Spec 20 section 6).

Every ``TestClient`` calls a loopback base URL, and the ``golden`` fixture compares a value with a
file under ``tests/golden/`` or, on request, rewrites that file. The temporary folders of a run are
on disk below ``~/.cache/vth-pytest``, in a folder of its own worktree. A run has a home folder of
its own there, so no test and no program a test starts writes into the home of the person.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import warnings
from collections.abc import Mapping, MutableMapping
from contextlib import suppress
from pathlib import Path
from typing import Any

import psutil
import pytest
from starlette.testclient import TestClient

GOLDEN_ROOT = Path(__file__).resolve().parent / "golden"
WORKTREE = Path(__file__).resolve().parent.parent
TEMP_ROOT_VARIABLE = "PYTEST_DEBUG_TEMPROOT"


class GoldenRewrittenWarning(UserWarning):
    """A golden file was rewritten because ``--update-golden`` or ``UPDATE_GOLDEN=1`` asked."""


def use_worktree_temp_root(worktree: Path, environ: MutableMapping[str, str]) -> None:
    """Point pytest at ``~/.cache/vth-pytest/<hash of the worktree>``, unless the caller chose.

    pytest makes one numbered, locked folder per run below it, and a ``--basetemp`` still wins.
    The root is outside the worktree because some tests need a folder that is in no repository.
    """
    if environ.get(TEMP_ROOT_VARIABLE):
        return
    name = hashlib.sha256(str(worktree).encode()).hexdigest()[:12]
    root = Path.home() / ".cache" / "vth-pytest" / name
    root.mkdir(parents=True, exist_ok=True)
    unlock_killed_runs(root)
    environ[TEMP_ROOT_VARIABLE] = str(root)


def unlock_killed_runs(root: Path) -> None:
    """Remove the lock of each run whose process is gone, so the next cleanup deletes its folder.

    A killed run cannot remove its lock, and pytest would keep the folder for three days.
    """
    for lock in root.glob("pytest-of-*/pytest-*/.lock"):
        # ValueError: a run that starts now has made its lock and not yet written its process id.
        with suppress(OSError, ValueError):
            if not psutil.pid_exists(int(lock.read_text(encoding="utf-8"))):
                lock.unlink()


#: Variables that lead a program past ``HOME`` to the person's folders.
REAL_FOLDERS = (
    "XDG_CACHE_HOME",
    "XDG_CONFIG_HOME",
    "XDG_DATA_HOME",
    "XDG_STATE_HOME",
    "CLAUDE_CONFIG_DIR",
    "CODEX_HOME",
    "VT_HOME",
    "VT_ALPHAS_DIR",
    "VT_DATA_DIR",
    "VT_DB_PATH",
    "VT_PROFILES_DIR",
)
#: The Rust toolchain of the person, which ``cargo`` looks for in the home folder.
TOOLCHAINS = (".cargo", ".rustup")


def use_own_home(home: Path, environ: MutableMapping[str, str]) -> None:
    """Make ``home`` the home folder of this process and of every program it starts."""
    home.mkdir(parents=True)
    for name in TOOLCHAINS:
        real = Path.home() / name
        if real.is_dir():
            (home / name).symlink_to(real, target_is_directory=True)
    for name in REAL_FOLDERS:
        environ.pop(name, None)
    environ["HOME"] = environ["USERPROFILE"] = str(home)


def remove_homes_of_killed_runs(root: Path) -> None:
    """Remove ``home-<process id>`` of each run whose process is gone."""
    for home in root.glob("home-*"):
        with suppress(ValueError):
            if not psutil.pid_exists(int(home.name.removeprefix("home-"))):
                shutil.rmtree(home, ignore_errors=True)


def pytest_configure(config: pytest.Config) -> None:
    use_worktree_temp_root(WORKTREE, os.environ)
    worker = getattr(config, "workerinput", None)
    if worker is not None:  # an xdist worker: a folder inside the home of the run that started it
        use_own_home(Path.home() / worker["workerid"], os.environ)
    else:
        root = Path(os.environ[TEMP_ROOT_VARIABLE])
        remove_homes_of_killed_runs(root)
        home = root / f"home-{os.getpid()}"
        shutil.rmtree(home, ignore_errors=True)
        use_own_home(home, os.environ)
        config.add_cleanup(lambda: shutil.rmtree(home, ignore_errors=True))
    # Registered here, not in pyproject.toml, so a run that overrides the markers option keeps it.
    config.addinivalue_line(
        "markers",
        "serial: compares wall times on the whole machine; make check runs it after the workers",
    )


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--update-golden",
        action="store_true",
        default=False,
        help="rewrite the golden files under tests/golden/ whose content differs (UPDATE_GOLDEN=1)",
    )


def update_requested(flag: bool, environ: Mapping[str, str]) -> bool:
    """The rewrite runs only with ``--update-golden`` or with ``UPDATE_GOLDEN`` exactly ``1``."""
    return flag or environ.get("UPDATE_GOLDEN") == "1"


def golden_text(value: Any) -> str:
    """The text a rewrite writes: sorted keys, two-space indent and a final newline."""
    return json.dumps(value, indent=2, sort_keys=True) + "\n"


class Golden:
    """Compares a value with a golden file under ``root``, or rewrites the file on request."""

    def __init__(self, root: Path, update: bool) -> None:
        self.root = root
        self.update = update

    def check_json(self, name: str, actual: Any) -> None:
        """Pass when ``actual`` equals the JSON in ``root / name``.

        Without the update request a different or missing file fails and nothing is written. With
        it, a different or missing file is rewritten and a ``GoldenRewrittenWarning`` names it; an
        equal file is left byte for byte.
        """
        path = self.root / name
        exists = path.exists()
        expected = json.loads(path.read_text(encoding="utf-8")) if exists else None
        if exists and expected == actual:
            return
        if self.update:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(golden_text(actual), encoding="utf-8")
            warnings.warn(f"rewrote golden file {name}", GoldenRewrittenWarning, stacklevel=2)
            return
        hint = "rerun with --update-golden only if the change is intended (tests/golden/README.md)"
        if not exists:
            pytest.fail(f"golden file {name} does not exist; {hint}")
        assert actual == expected, f"golden file {name} differs; {hint}"


@pytest.fixture
def golden_root() -> Path:
    """The directory that ``golden`` names its files from; a test may override it."""
    return GOLDEN_ROOT


@pytest.fixture
def golden(request: pytest.FixtureRequest, golden_root: Path) -> Golden:
    flag = bool(request.config.getoption("--update-golden"))
    return Golden(golden_root, update_requested(flag, os.environ))


@pytest.fixture(autouse=True)
def loopback_test_client(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every ``TestClient`` calls ``http://127.0.0.1`` unless the test gives a ``base_url``.

    A loopback IP literal passes the Host rule and, without Fetch Metadata, the read rule, as
    curl on loopback does. The two list variables start empty; monkeypatch restores them, and
    whatever ``serve`` wrote, after the test.
    """
    original = TestClient.__init__

    def init(self: TestClient, *args: Any, **kwargs: Any) -> None:
        if len(args) < 2:
            kwargs.setdefault("base_url", "http://127.0.0.1")
        original(self, *args, **kwargs)

    monkeypatch.setattr(TestClient, "__init__", init)
    monkeypatch.setenv("VT_ALLOWED_HOSTS", "")
    monkeypatch.setenv("VT_ALLOWED_ORIGINS", "")
