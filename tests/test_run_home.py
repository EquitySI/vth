"""A test run leaves the home folder of the person unchanged (tests/conftest.py).

The chat tests once wrote made-up agent programs into the ``chat/models_cache.json`` of the person,
and the harness programs they started wrote their own files there. Each test here starts a real
pytest run whose ``HOME`` is an empty folder, and looks at what the run left in it.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
#: It asks a made-up opencode for its models, which stores the answer in the home folder.
WRITER = "tests/python/test_chat_model_lists.py"
#: Writes where a program looks for its home, in the test's process and in one that it starts.
PROBE = """
import subprocess
import sys
from pathlib import Path


def test_probe():
    write = "from pathlib import Path; (Path.home() / '{}').write_text('x')"
    exec(write.format("mine"))
    subprocess.run([sys.executable, "-c", write.format("a-child")], check=True)
    assert (Path.home() / "a-child").is_file()
"""


def left_by_a_run(home: Path, *arguments: str) -> list[str]:
    """The files that a pytest run with ``home`` as its home leaves there."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    env |= {"HOME": str(home), "USERPROFILE": str(home), "XDG_CACHE_HOME": str(home / "cache")}
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *arguments],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    return sorted(str(p.relative_to(home)) for p in home.rglob("*") if not p.is_dir())


def test_the_chat_tests_leave_the_home_unchanged(tmp_path: Path) -> None:
    assert left_by_a_run(tmp_path, WRITER) == []


@pytest.mark.parametrize("workers", ["0", "2"])
def test_a_test_and_its_programs_write_into_the_home_of_the_run(
    tmp_path: Path, workers: str
) -> None:
    home, probe = tmp_path / "home", tmp_path / "test_probe.py"
    home.mkdir()
    probe.write_text(PROBE, encoding="utf-8")
    # The probe is outside the repository, so the conftest is loaded by name.
    assert left_by_a_run(home, "-p", "tests.conftest", str(probe), "-n", workers) == []
