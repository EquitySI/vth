"""The logic step of `make check` (`scripts/logic_changed.py`): it runs the gate only when the branch
changed a proved file, and then a missing gate fails.

Each test works in a small repository of its own with `origin/main`; the gate is a script that writes
down its arguments, so no proof runs.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "logic_changed.py"
GIT = shutil.which("git")

pytestmark = pytest.mark.skipif(GIT is None, reason="git is not installed")


def git(folder: Path, *arguments: str) -> str:
    assert GIT is not None
    names = [part for key in ("user.name", "user.email") for part in ("-c", f"{key}=test")]
    done = subprocess.run(
        [GIT, *names, "-c", "commit.gpgsign=false", *arguments],
        cwd=folder,
        env={key: value for key, value in os.environ.items() if not key.startswith("GIT_")},
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


def write(folder: Path, name: str, text: str = "x\n") -> None:
    file = folder / name
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """One commit that is also `origin/main`, with the script in it."""
    folder = tmp_path / "repo"
    write(
        folder,
        "logic.json",
        json.dumps({"covered": ["pkg/plan.py", "pkg/algos/*.py", "pkg/logic/**"]}),
    )
    for name in (
        "pkg/plan.py",
        "pkg/other.py",
        "pkg/algos/twap.py",
        "pkg/algos/deep/x.py",
        "README.md",
    ):
        write(folder, name)
    write(folder, "scripts/logic_changed.py", SCRIPT.read_text(encoding="utf-8"))
    git(folder, "init", "-q", "-b", "main")
    git(folder, "add", ".")
    git(folder, "commit", "-q", "-m", "base")
    git(folder, "update-ref", "refs/remotes/origin/main", "HEAD")
    return folder


def run(repo: Path, *arguments: str, gate: str | None = None) -> subprocess.CompletedProcess[str]:
    skipped = {"LOGIC_GATE"}
    env = {k: v for k, v in os.environ.items() if k not in skipped and not k.startswith("GIT_")}
    return subprocess.run(
        [sys.executable, str(repo / "scripts/logic_changed.py"), *arguments],
        env=env | ({} if gate is None else {"LOGIC_GATE": gate}),
        capture_output=True,
        text=True,
        check=False,
    )


def fake_gate(folder: Path, status: int, missing: tuple[str, ...] = ()) -> str:
    """A gate that exits ``status`` when it runs, and lacks the tools ``missing``."""
    file = folder / "logic_gate.py"
    file.write_text(
        "import os, shutil, sys\n"
        "if sys.argv[1:] == ['setup', '--check']:\n"
        f"    print(*{list(missing)!r}, sep='\\n')\n"
        f"    sys.exit({2 if missing else 0})\n"
        "print('gate', *sys.argv[1:], os.getcwd(), shutil.which('python3'))\n"
        f"sys.exit({status})\n",
        encoding="utf-8",
    )
    return str(file)


@pytest.mark.parametrize("option", ["--quick", "--full"])
@pytest.mark.parametrize("name", ["pkg/other.py", "pkg/algos/deep/x.py", "docs/new.md"])
def test_nothing_proved_changed_needs_no_gate(repo: Path, option: str, name: str) -> None:
    base = git(repo, "rev-parse", "HEAD")
    write(repo, name, "changed\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "change")
    done = run(repo, option)
    assert done.returncode == 0
    assert done.stdout == f"logic: not run, no proved file changed since {base}\n"


@pytest.mark.parametrize(
    "name",
    [
        "logic.json",
        "proofs/lean/Exec/Model.lean",
        "tests/logic/test_rules.py",
        "pkg/plan.py",
        "pkg/algos/twap.py",
        "pkg/logic/fixtures/a/b.toml",
    ],
)
@pytest.mark.parametrize("committed", [True, False], ids=["committed", "uncommitted"])
def test_a_proved_file_without_the_gate_fails_and_names_its_source(
    repo: Path, name: str, committed: bool
) -> None:
    text = json.dumps({"covered": []}) if name == "logic.json" else "changed\n"
    write(repo, name, text)
    if committed:
        git(repo, "add", ".")
        git(repo, "commit", "-q", "-m", "change")
    done = run(repo, "--quick")
    assert done.returncode == 1
    assert name in done.stderr
    assert "https://github.com/kimnt93/swe-skills" in done.stderr
    assert "1b163771d9d0903e85860123438af613049c46b8" in done.stderr
    assert run(repo).returncode == 3


def test_a_deleted_proved_file_counts(repo: Path) -> None:
    (repo / "pkg/plan.py").unlink()
    assert run(repo, "--quick").returncode == 1


def test_a_gate_path_that_is_no_file_fails(repo: Path, tmp_path: Path) -> None:
    write(repo, "pkg/plan.py", "changed\n")
    done = run(repo, "--quick", gate=str(tmp_path / "missing.py"))
    assert done.returncode == 1
    assert "LOGIC_GATE" in done.stderr


@pytest.mark.parametrize(
    ("option", "words"), [("--quick", "gate run"), ("--full", "gate run --full")]
)
@pytest.mark.parametrize("status", [0, 1, 2])
def test_the_gate_runs_in_the_repository_and_its_exit_code_stands(
    repo: Path, tmp_path: Path, option: str, words: str, status: int
) -> None:
    write(repo, "pkg/plan.py", "changed\n")
    done = run(repo, option, gate=fake_gate(tmp_path, status))
    assert done.returncode == status
    python = Path(sys.executable).parent / "python3"
    assert f"{words} {repo} {python}" in done.stdout


@pytest.mark.parametrize("tool", ["Lean 4.37.1 is not in x", "everystate 0.4.13 is not in x"])
def test_a_missing_tool_fails_before_the_gate_runs(repo: Path, tmp_path: Path, tool: str) -> None:
    write(repo, "pkg/plan.py", "changed\n")
    done = run(repo, "--quick", gate=fake_gate(tmp_path, 0, (f"missing: {tool}",)))
    assert done.returncode == 1
    assert tool in done.stderr
    assert "gate run" not in done.stdout


def test_missing_java_is_left_to_the_gate(repo: Path, tmp_path: Path) -> None:
    write(repo, "pkg/plan.py", "changed\n")
    java = "missing: Java is not installed; only `run --full` uses it"
    assert run(repo, "--quick", gate=fake_gate(tmp_path, 0, (java,))).returncode == 0


def test_a_script_that_is_no_gate_fails(repo: Path, tmp_path: Path) -> None:
    write(repo, "pkg/plan.py", "changed\n")
    write(tmp_path, "logic_gate.py", "raise SystemExit('not a gate')\n")
    assert run(repo, "--quick", gate=str(tmp_path / "logic_gate.py")).returncode == 1


def test_without_origin_main_it_fails(repo: Path) -> None:
    git(repo, "update-ref", "-d", "refs/remotes/origin/main")
    done = run(repo, "--quick")
    assert done.returncode == 1
    assert "cannot tell whether a proved file changed since origin/main" in done.stderr


def test_a_manifest_that_cannot_be_read_fails(repo: Path) -> None:
    write(repo, "logic.json", "{")
    assert run(repo, "--quick").returncode == 1


def test_every_covered_glob_of_the_project_names_a_file() -> None:
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        from logic_changed import matches
    finally:
        sys.path.remove(str(ROOT / "scripts"))
    listed = git(ROOT, "ls-files", "-co", "--exclude-standard").splitlines()
    covered = json.loads((ROOT / "logic.json").read_text(encoding="utf-8"))["covered"]
    assert [glob for glob in covered if not any(matches(name, glob) for name in listed)] == []
