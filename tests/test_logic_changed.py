"""The logic step of `make check` (`scripts/logic_changed.py`): it runs the gate only when the branch
changed a proved file, and then a missing gate fails. There are two manifests, and each runs only for
its own files.

Each test works in a small repository of its own with `origin/main`; the gate is a script that writes
down its arguments, so no proof runs.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tomllib
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "logic_changed.py"
GIT = shutil.which("git")
RUST = "crates/vt-core/logic.json"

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
        json.dumps({"covered": ["pkg/plan.py", "pkg/algos/*.py", "pkg/logic/**"], "lean": {}}),
    )
    write(folder, RUST, json.dumps({"covered": ["src/money.rs", "src/risk/*.rs"]}))
    for name in (
        "crates/vt-core/src/money.rs",
        "crates/vt-core/src/risk/weights.rs",
        "crates/vt-core/src/other.rs",
        "crates/vt-core/tests/logic_money.rs",
        "crates/vt-core/tests/golden.rs",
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


def run(
    repo: Path, *arguments: str, gate: str | None = None, **more: str
) -> subprocess.CompletedProcess[str]:
    skipped = {"LOGIC_GATE"}
    env = {k: v for k, v in os.environ.items() if k not in skipped and not k.startswith("GIT_")}
    env |= more
    return subprocess.run(
        [sys.executable, str(repo / "scripts/logic_changed.py"), *arguments],
        env=env | ({} if gate is None else {"LOGIC_GATE": gate}),
        capture_output=True,
        text=True,
        check=False,
    )


def fake_gate(
    folder: Path, status: int, missing: tuple[str, ...] = (), rust: int | None = None
) -> str:
    """A gate that exits ``status`` when it runs, or ``rust`` for the Rust manifest, and lacks the
    tools ``missing``."""
    file = folder / "logic_gate.py"
    file.write_text(
        "import os, shutil, sys\n"
        "if sys.argv[1:] == ['setup', '--check']:\n"
        f"    print(*{list(missing)!r}, sep='\\n')\n"
        f"    sys.exit({2 if missing else 0})\n"
        "tools = shutil.which('python3'), shutil.which('cargo')\n"
        "print('gate', *sys.argv[1:], os.getcwd(), *tools, flush=True)\n"
        f"sys.exit({status if rust is None else rust} if '--manifest' in sys.argv else {status})\n",
        encoding="utf-8",
    )
    return str(file)


@pytest.mark.parametrize("option", ["--quick", "--full"])
@pytest.mark.parametrize(
    "name",
    [
        "pkg/other.py",
        "pkg/algos/deep/x.py",
        "docs/new.md",
        "src/money.rs",
        "crates/vt-core/src/other.rs",
        "crates/vt-core/tests/golden.rs",
    ],
)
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
        RUST,
        "crates/vt-core/src/money.rs",
        "crates/vt-core/tests/logic_money.rs",
    ],
)
@pytest.mark.parametrize("committed", [True, False], ids=["committed", "uncommitted"])
def test_a_proved_file_without_the_gate_fails_and_names_its_source(
    repo: Path, name: str, committed: bool
) -> None:
    text = json.dumps({"covered": []}) if name.endswith("logic.json") else "changed\n"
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


@pytest.mark.parametrize(
    ("names", "root", "rust"),
    [
        (["pkg/plan.py"], True, False),
        (["crates/vt-core/src/money.rs"], False, True),
        (["crates/vt-core/src/risk/weights.rs"], False, True),
        (["vector_trading/extensions/logic/ranges.json"], False, True),
        (["pkg/plan.py", "crates/vt-core/tests/logic_money.rs"], True, True),
    ],
)
def test_each_manifest_runs_only_for_its_own_files(
    repo: Path, tmp_path: Path, names: list[str], root: bool, rust: bool
) -> None:
    for name in names:
        write(repo, name, "changed\n")
    done = run(repo, "--full", gate=fake_gate(tmp_path, 0))
    assert done.returncode == 0
    assert (f"gate run --full {repo} " in done.stdout) is root
    assert (f"gate run --full --manifest {RUST} {repo} " in done.stdout) is rust
    assert ("logic: logic.json not run" in done.stdout) is not root
    assert (f"logic: {RUST} not run" in done.stdout) is not rust
    assert run(repo).returncode == 3


@pytest.mark.parametrize(
    ("root", "rust", "status"),
    [(0, 0, 0), (0, 2, 2), (2, 0, 2), (1, 0, 1), (0, 1, 1), (1, 2, 1), (2, 1, 1)],
)
def test_both_manifests_run_and_the_worst_exit_code_stands(
    repo: Path, tmp_path: Path, root: int, rust: int, status: int
) -> None:
    write(repo, "pkg/plan.py", "changed\n")
    write(repo, "crates/vt-core/src/money.rs", "changed\n")
    done = run(repo, "--quick", gate=fake_gate(tmp_path, root, rust=rust))
    assert done.stdout.count("gate run") == 2
    assert done.returncode == status


def test_the_rust_manifest_finds_cargo_beside_the_path(repo: Path, tmp_path: Path) -> None:
    write(repo, "crates/vt-core/src/money.rs", "changed\n")
    write(tmp_path, "home/.cargo/bin/cargo", "#!/bin/sh\n")
    (tmp_path / "home/.cargo/bin/cargo").chmod(0o755)
    assert GIT is not None
    path = str(Path(GIT).parent)
    if shutil.which("cargo", path=path):
        pytest.skip("cargo is beside git")
    done = run(repo, "--quick", gate=fake_gate(tmp_path, 0), HOME=str(tmp_path / "home"), PATH=path)
    assert done.returncode == 0
    assert str(tmp_path / "home/.cargo/bin/cargo") in done.stdout


@pytest.mark.parametrize("tool", ["Lean 4.37.1 is not in x", "everystate 0.4.13 is not in x"])
def test_a_missing_tool_fails_before_the_gate_runs(repo: Path, tmp_path: Path, tool: str) -> None:
    write(repo, "pkg/plan.py", "changed\n")
    done = run(repo, "--quick", gate=fake_gate(tmp_path, 0, (f"missing: {tool}",)))
    assert done.returncode == 1
    assert tool in done.stderr
    assert "gate run" not in done.stdout


def test_the_rust_manifest_needs_no_lean(repo: Path, tmp_path: Path) -> None:
    write(repo, "crates/vt-core/src/money.rs", "changed\n")
    lean = "missing: Lean 4.37.1 is not in x"
    assert run(repo, "--quick", gate=fake_gate(tmp_path, 0, (lean,))).returncode == 0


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


@pytest.mark.parametrize("name", ["logic.json", RUST])
def test_a_manifest_that_cannot_be_read_fails(repo: Path, name: str) -> None:
    write(repo, name, "{")
    assert run(repo, "--quick").returncode == 1


def manifests() -> dict[str, dict[str, Any]]:
    """The manifests of this repository that the script knows, by path."""
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        from logic_changed import MANIFESTS
    finally:
        sys.path.remove(str(ROOT / "scripts"))
    return {name: json.loads((ROOT / name).read_text(encoding="utf-8")) for name in MANIFESTS}


# The rules of the mobile app run with its own packages, from its own folder, and not by `make logic`.
APART = {"apps/mobile/src/logic/logic.json"}


def test_every_manifest_is_known_and_covers_files_that_exist() -> None:
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        from logic_changed import globs_of, matches
    finally:
        sys.path.remove(str(ROOT / "scripts"))
    listed = git(ROOT, "ls-files", "-co", "--exclude-standard").splitlines()
    known = manifests()
    found = {name for name in listed if Path(name).name == "logic.json"}
    assert set(known) == found - APART
    assert found >= APART
    for name, manifest in known.items():
        globs = globs_of(name, manifest["covered"])
        assert [g for g in globs if not any(matches(file, g) for file in listed)] == [], name


def test_no_pytest_suite_of_the_gate_prints_stacks() -> None:
    """The stack print of a slow test can crash Python 3.11 to 3.13, and the gate then calls the rule
    broken. Every other pytest run keeps it."""
    suites = [
        suite["command"]
        for manifest in manifests().values()
        for suite in manifest["tests"]
        if suite["results"] == "pytest" or "pytest" in suite["command"]
    ]
    assert suites
    for command in suites:
        assert ("-o", "faulthandler_timeout=0") in pairwise(command), command
    options = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert options["tool"]["pytest"]["ini_options"]["faulthandler_timeout"] == 300


LOGIC_TESTS = "tests/logic"


def test_each_logic_test_file_runs_in_exactly_one_group() -> None:
    """So the groups together run each test of `tests/logic` once: no group leaves out some tests of a
    file, and one takes every file that no group names, also a new one."""
    groups = [
        suite
        for suite in manifests()["logic.json"]["tests"]
        if any(word.startswith(LOGIC_TESTS) for word in suite["command"])
    ]
    assert not [
        suite["command"] for suite in groups if {"-k", "--deselect"} & set(suite["command"])
    ]

    def runs(command: list[str], file: str) -> bool:
        return bool({LOGIC_TESTS, file} & set(command)) and f"--ignore={file}" not in command

    files = {f"{LOGIC_TESTS}/{path.name}" for path in (ROOT / LOGIC_TESTS).glob("test_*.py")}
    for file in sorted(files | {f"{LOGIC_TESTS}/test_a_new_file.py"}):
        assert sum(runs(suite["command"], file) for suite in groups) == 1, file
    for suite in groups:
        assert set(suite["files"]) == {file for file in files if runs(suite["command"], file)}
