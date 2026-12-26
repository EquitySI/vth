"""Tests for CI pipeline workflows and coverage gates (Spec 20 §8, §9)."""

from __future__ import annotations

import fnmatch
import importlib.util
import json
import os
import re
import shutil
import subprocess
import tomllib
from pathlib import Path
from typing import Any

import pytest
import yaml  # type: ignore[import-untyped]

WORKFLOWS_DIR = Path(".github/workflows")
WORKFLOW_FILES = sorted(path.name for path in WORKFLOWS_DIR.glob("*.yml"))
CI_PULL_REQUEST_JOBS = {
    "lint",
    "types",
    "rust",
    "coverage-rust",
    "dependencies",
    "changes",
    "advisories",
}
WRITE_JOBS = {("release.yml", "publish"), ("mobile-release.yml", "attach")}
PINNED_USES = re.compile(r"^\s*(?:- )?uses: [^@\s]+@[0-9a-f]{40} # \S+$")
# An expression ends at the first "}}" outside a single-quoted string.
EXPRESSION = re.compile(r"\$\{\{((?:'[^']*'|[^'}]|\}(?!\}))*)\}\}")
EVENT_OR_INPUT = re.compile(r"\b(?:github|inputs)\b", re.IGNORECASE)

# Dynamically load check_coverage module from .github/workflows/check_coverage.py
_coverage_script_path = WORKFLOWS_DIR / "check_coverage.py"
_spec = importlib.util.spec_from_file_location("check_coverage", _coverage_script_path)
assert _spec is not None
assert _spec.loader is not None
_check_coverage = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_check_coverage)

OVERALL_THRESHOLD: float = _check_coverage.OVERALL_THRESHOLD
PACKAGE_THRESHOLDS: dict[str, float] = _check_coverage.PACKAGE_THRESHOLDS
PackageCoverageResult = _check_coverage.PackageCoverageResult
evaluate_coverage = _check_coverage.evaluate_coverage
extract_package_name = _check_coverage.extract_package_name
coverage_main = _check_coverage.main


def _load_workflow(filename: str) -> dict[str, Any]:
    """Load and parse a GitHub Actions workflow YAML file."""
    path = WORKFLOWS_DIR / filename
    assert path.is_file(), f"Workflow file not found: {path}"
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    assert isinstance(data, dict), f"Workflow {filename} root must be a dict"
    return data


def test_workflow_files_exist() -> None:
    """Verify that all required workflow files exist."""
    assert WORKFLOWS_DIR.is_dir()
    required_files = [
        "ci.yml",
        "nightly.yml",
        "web.yml",
        "docs.yml",
        "release.yml",
        "check_coverage.py",
    ]
    for filename in required_files:
        assert (WORKFLOWS_DIR / filename).exists(), f"Missing file: {filename}"


def test_ci_workflow_structure() -> None:
    """Verify ci.yml contains its jobs and runs on both events."""
    data = _load_workflow("ci.yml")
    assert "push" in data.get("on", {})
    assert "pull_request" in data.get("on", {})

    jobs = data.get("jobs", {})
    assert set(jobs) == CI_PULL_REQUEST_JOBS | {"test", "coverage"}


def test_lint_job_steps() -> None:
    """Verify lint job executes ruff format check and ruff lint."""
    data = _load_workflow("ci.yml")
    lint_job = data["jobs"]["lint"]
    steps = lint_job.get("steps", [])
    step_runs = [s.get("run", "") for s in steps]

    has_format_check = any("ruff format --check" in cmd for cmd in step_runs)
    has_lint_check = any("ruff check" in cmd for cmd in step_runs)
    assert has_format_check, "lint job must run 'ruff format --check'"
    assert has_lint_check, "lint job must run 'ruff check'"


def test_types_job_steps() -> None:
    """Verify types job executes mypy vector_trading."""
    data = _load_workflow("ci.yml")
    types_job = data["jobs"]["types"]
    steps = types_job.get("steps", [])
    step_runs = [s.get("run", "") for s in steps]

    has_mypy = any("mypy vector_trading" in cmd for cmd in step_runs)
    assert has_mypy, "types job must run 'mypy vector_trading'"


def test_test_job_runs_python_312_with_coverage() -> None:
    """The pull request test job builds the extension once and runs the whole suite."""
    data = _load_workflow("ci.yml")
    test_job = data["jobs"]["test"]

    python_versions = test_job.get("strategy", {}).get("matrix", {}).get("python-version", [])
    assert python_versions == ["3.12"], "3.11 runs nightly, not on every pull request"

    steps = test_job.get("steps", [])
    step_runs = [s.get("run", "") for s in steps]
    assert any("pytest" in cmd and "--cov=vector_trading" in cmd for cmd in step_runs)


def test_coverage_job_checks_the_floors_on_every_part_together() -> None:
    """One job after all parts: a part that failed or sent no data stops it."""
    jobs = _load_workflow("ci.yml")["jobs"]
    job = jobs["coverage"]
    assert job["needs"] == "test"
    assert "if" not in job
    runs = [s.get("run", "") for s in job["steps"]]
    combine = next(i for i, run in enumerate(runs) if "coverage combine" in run)
    check = next(i for i, run in enumerate(runs) if "check_coverage.py coverage.json" in run)
    assert combine < check
    assert "--warn-only" not in runs[check]
    uploads = [
        step["with"]
        for step in jobs["test"]["steps"]
        if "actions/upload-artifact@" in step.get("uses", "")
    ]
    assert [upload["if-no-files-found"] for upload in uploads] == ["error"]


def _files_of_part(arguments: str) -> set[str]:
    """The test files that pytest collects for the arguments of one part."""
    words = arguments.split()
    ignored = [word.split("=", 1)[1] for word in words if word.startswith("--ignore")]
    files: set[str] = set()
    for word in words:
        if word.startswith("-"):
            assert word.startswith(("--ignore=", "--ignore-glob=")), word
        elif Path(word).is_dir():
            files |= {path.as_posix() for path in Path(word).rglob("test_*.py")}
        else:
            files |= {path.as_posix() for path in Path().glob(word)}
    return {
        name
        for name in files
        if not any(
            name.startswith(f"{path}/") or fnmatch.fnmatchcase(name, path) for path in ignored
        )
    }


def test_every_test_file_is_in_exactly_one_part() -> None:
    parts = _load_workflow("ci.yml")["jobs"]["test"]["strategy"]["matrix"]["part"]
    assert len({part["name"] for part in parts}) == len(parts), "a name is used twice"
    found = [name for part in parts for name in _files_of_part(part["tests"])]
    assert len(found) == len(set(found)), "a file is in two parts"
    assert set(found) == {path.as_posix() for path in Path("tests").rglob("test_*.py")}


def test_the_parts_leave_out_only_the_tests_of_other_runs() -> None:
    """The parallel run leaves the serial tests to the pass over all folders, and nothing else."""
    left_out = "not slow and not perf and not reference and not network"
    steps = _load_workflow("ci.yml")["jobs"]["test"]["steps"]
    runs = [step["run"] for step in steps if "pytest" in step.get("run", "")]
    assert len(runs) == 2
    parallel, serial = runs
    assert "pytest ${{ matrix.part.tests }} " in parallel
    assert f'-m "{left_out} and not serial"' in parallel
    assert "pytest tests " in serial
    assert f'-m "serial and {left_out}"' in serial
    for run in runs:
        assert "--deselect" not in run and " -k " not in run


def test_ci_only_validates_and_does_not_double_run() -> None:
    """Pushes to main and pull requests validate; nothing is built for distribution (release.yml)."""
    data = _load_workflow("ci.yml")
    triggers = data["on"]
    assert triggers["push"]["branches"] == ["main"], "a branch push would repeat the PR run"
    assert "pull_request" in triggers
    text = (WORKFLOWS_DIR / "ci.yml").read_text()
    for forbidden in ("tauri build", "maturin build"):
        assert forbidden not in text
    uploads = [
        step.get("with", {}).get("name", "")
        for job in data["jobs"].values()
        for step in job["steps"]
        if "actions/upload-artifact@" in step.get("uses", "")
    ]
    assert not any(name.startswith("wheel") for name in uploads)


def test_a_push_to_main_runs_only_the_unit_tests() -> None:
    """lint, types and Rust are for pull requests; main gets the Python unit tests."""
    jobs = _load_workflow("ci.yml")["jobs"]
    for name in CI_PULL_REQUEST_JOBS:
        assert "github.event_name == 'pull_request'" in jobs[name]["if"], name
    assert "if" not in jobs["test"]
    assert "if" not in jobs["coverage"]


def test_rust_job_checks_format_lint_and_tests() -> None:
    steps = _load_workflow("ci.yml")["jobs"]["rust"]["steps"]
    commands = "\n".join(s.get("run", "") for s in steps)
    assert "cargo fmt --all --check" in commands
    assert "cargo clippy --workspace --all-targets -- -D warnings" in commands
    assert "cargo test --workspace" in commands


def test_the_rust_coverage_floors_are_those_of_the_makefile() -> None:
    makefile = Path("Makefile").read_text(encoding="utf-8")
    match = re.search(r"^COVERAGE_FLOORS := (.+)$", makefile, re.MULTILINE)
    assert match is not None
    job = _load_workflow("ci.yml")["jobs"]["coverage-rust"]
    rows = job["strategy"]["matrix"]["include"]
    assert [f"{row['crate']}:{row['floor']}" for row in rows] == match[1].split()
    command = "make coverage-rust COVERAGE_FLOORS=${{ matrix.crate }}:${{ matrix.floor }}"
    assert command in [step.get("run") for step in job["steps"]]


def test_the_dependency_policy_always_runs_and_the_advisories_also_every_night() -> None:
    jobs = _load_workflow("ci.yml")["jobs"]
    policy = [step.get("run") for step in jobs["dependencies"]["steps"]]
    assert "cargo deny check bans licenses sources" in policy
    assert jobs["dependencies"]["if"] == "github.event_name == 'pull_request'"
    assert "needs.changes.outputs.advisories != 'false'" in jobs["advisories"]["if"]
    for job in (jobs["advisories"], _load_workflow("nightly.yml")["jobs"]["advisories"]):
        assert "cargo deny check advisories" in [step.get("run") for step in job["steps"]]


def test_the_tool_versions_are_those_of_the_makefile() -> None:
    makefile = Path("Makefile").read_text(encoding="utf-8")
    installs: dict[str, set[str]] = {}
    for filename in WORKFLOW_FILES:
        for run in _runs(filename):
            for version, tool in CARGO_INSTALL.findall(run):
                installs.setdefault(tool, set()).add(version)
    for tool, name in (("cargo-deny", "CARGO_DENY"), ("cargo-llvm-cov", "CARGO_LLVM_COV")):
        match = re.search(rf"^{name}_VERSION := (\S+)$", makefile, re.MULTILINE)
        assert match is not None
        assert installs[tool] == {match[1]}, tool


def test_release_workflow_builds_installers_for_every_system() -> None:
    """Installers are built on a tag (or by hand), never on a pull request."""
    data = _load_workflow("release.yml")
    triggers = data["on"]
    assert triggers["push"]["tags"] == ["v*"]
    assert "workflow_dispatch" in triggers
    assert "pull_request" not in triggers
    jobs = data["jobs"]
    assert {"version", "wheels", "desktop", "tui", "publish"} <= set(jobs)
    systems = {row["os"] for row in jobs["desktop"]["strategy"]["matrix"]["include"]}
    assert systems == {"ubuntu-latest", "macos-latest", "windows-latest"}
    bundles = {
        row["os"]: row["bundles"] for row in jobs["desktop"]["strategy"]["matrix"]["include"]
    }
    assert "deb" in bundles["ubuntu-latest"] and "dmg" in bundles["macos-latest"]
    assert "msi" in bundles["windows-latest"]
    assert "startsWith(github.ref, 'refs/tags/v')" in jobs["publish"]["if"]


def test_nightly_workflow_structure() -> None:
    """The nightly run starts by schedule or by hand and never on a pull request."""
    data = _load_workflow("nightly.yml")
    assert set(data["on"]) == {"schedule", "workflow_dispatch"}
    jobs = data["jobs"]
    assert set(jobs) == {"suite", "slow", "perf", "integration", "advisories"}
    markers = {
        name: re.findall(r'-m "([^"]+)"', "\n".join(s.get("run", "") for s in jobs[name]["steps"]))
        for name in ("slow", "perf", "integration")
    }
    assert markers == {
        "slow": ["slow and not perf"],
        "perf": ["perf"],
        "integration": ["integration and not slow"],
    }


def test_only_the_perf_job_of_the_nightly_run_sets_the_machine_factor() -> None:
    """Spec 20 section 10: set once, on the runner only. A test that fails then is a slowdown."""
    assert _load_workflow("nightly.yml")["jobs"]["perf"]["env"] == {"VT_PERF_FACTOR": "1.25"}
    texts = [(WORKFLOWS_DIR / name).read_text(encoding="utf-8") for name in WORKFLOW_FILES]
    texts.append(Path("Makefile").read_text(encoding="utf-8"))
    assert sum(len(re.findall(r"VT_PERF_FACTOR *[:?]?[:=]", text)) for text in texts) == 1


def test_the_nightly_suite_is_the_test_job_on_the_oldest_python_and_the_large_profile() -> None:
    nightly = _load_workflow("nightly.yml")
    suite = nightly["jobs"]["suite"]
    test = _load_workflow("ci.yml")["jobs"]["test"]
    matrix = suite["strategy"]["matrix"]
    assert matrix["part"] == test["strategy"]["matrix"]["part"]
    assert matrix["python-version"] == ["3.11", "3.12"]
    assert "matrix.python-version == '3.12' && 'nightly'" in suite["env"]["HYPOTHESIS_PROFILE"]
    plain_help = "_TYPER_FORCE_DISABLE_TERMINAL"
    assert nightly["env"][plain_help] == test["env"][plain_help]

    def selections(job: dict[str, Any]) -> list[str]:
        runs = [step["run"] for step in job["steps"] if "pytest" in step.get("run", "")]
        return [marker for run in runs for marker in re.findall(r'-m "([^"]+)"', run)]

    assert selections(suite) == selections(test)


def test_web_workflow_structure() -> None:
    """The web job runs every npm check once, on a clean install."""
    steps = _load_workflow("web.yml")["jobs"]["web"]["steps"]
    step_runs = "\n".join(s.get("run", "") for s in steps)
    assert step_runs.count("npm run check") == 1
    assert "npm ci" in step_runs
    assert "npm install" not in step_runs, "npm ci alone fails on a lock mismatch"
    assert "npm test" not in step_runs, "npm run check already runs the tests"


def test_the_end_to_end_jobs_run_every_test() -> None:
    jobs = _load_workflow("web.yml")["jobs"]
    parts = jobs["web-e2e"]["strategy"]["matrix"]["part"]
    specs = {path.as_posix() for path in Path("web/e2e").glob("**/*.spec.ts")}
    assert specs
    found: dict[str, list[str]] = {spec: [] for spec in specs}
    for part in parts:
        words, title = part["specs"].split(), ""
        if words[0] == "--":  # the options of Playwright follow the files
            words, title = words[1:-2], " ".join(words[-2:])
        for spec in specs:
            if any(re.search(pattern, spec) for pattern in words):
                found[spec].append(title)
    halves = ["--grep firefox", "--grep-invert firefox"]
    for spec, titles in found.items():
        assert sorted(titles) in ([""], halves), f"{spec}: in no part, or twice: {titles}"
    runs = [step.get("run") for step in jobs["web-e2e"]["steps"]]
    assert 'make web-e2e SPECS="${{ matrix.part.specs }}"' in runs
    assert "make mobile-e2e" in [step.get("run") for step in jobs["mobile-e2e"]["steps"]]


def test_docs_workflow_structure() -> None:
    steps = _load_workflow("docs.yml")["jobs"]["docs"]["steps"]
    assert "vth --help" in "\n".join(s.get("run", "") for s in steps)


# The workflows whose jobs run only when their files changed.
FILTERED = ("ci.yml", "web.yml", "docs.yml", "apps-tui.yml", "apps-desktop.yml")


def _changed_step(filename: str) -> dict[str, Any]:
    steps = _load_workflow(filename)["jobs"]["changes"]["steps"]
    return next(step for step in steps if step.get("id") == "changed")


def _filters(filename: str) -> dict[str, list[str]]:
    lines = _changed_step(filename)["env"]["FILES"].splitlines()
    return {line.split()[0]: line.split()[1:] for line in lines}


def test_no_pull_request_trigger_has_a_filter() -> None:
    """GitHub leaves a required check of a workflow that did not start waiting for ever."""
    for filename in FILTERED:
        triggers = _load_workflow(filename)["on"]
        assert "pull_request" in triggers, filename
        assert triggers["pull_request"] is None, filename
        assert ("push" in triggers) == (filename == "ci.yml"), "main runs the unit tests only"


def test_every_filtered_job_also_runs_when_the_filter_failed() -> None:
    """A skipped job counts as passed, so only a sure "nothing changed" may skip one."""
    for filename in FILTERED:
        jobs = _load_workflow(filename)["jobs"]
        filters = _filters(filename)
        assert set(jobs["changes"]["outputs"]) == set(filters), filename
        used = set()
        for name, job in jobs.items():
            if job.get("needs") != "changes":
                continue
            condition = job["if"]
            assert condition.startswith("${{ !cancelled() && "), f"{filename}: {name}"
            match = re.search(r"needs\.changes\.outputs\.([\w-]+) != 'false' \}\}$", condition)
            assert match is not None, f"{filename}: {name}"
            used.add(match[1])
        assert used == set(filters), filename


def test_every_filter_names_tracked_files_and_its_own_workflow() -> None:
    git = shutil.which("git")
    assert git is not None, "needs git"
    for filename in FILTERED:
        for job, paths in _filters(filename).items():
            assert f".github/workflows/{filename}" in paths, f"{filename}: {job}"
            for path in paths:
                command = [git, "ls-files", "--", path]
                found = subprocess.run(command, capture_output=True, text=True, check=True).stdout
                assert found, f"{filename}: {job}: {path}"


def test_every_line_of_a_filter_names_a_job_and_then_its_paths() -> None:
    """The first word is the job, never a path: `docs README.md` does not watch the folder docs."""
    for filename in WORKFLOW_FILES:
        jobs = _load_workflow(filename)["jobs"].values()
        lists = [step for job in jobs for step in job["steps"] if "FILES" in step.get("env", {})]
        assert bool(lists) == (filename in FILTERED), filename
    for filename in FILTERED:
        for job, paths in _filters(filename).items():
            assert paths, f"{filename}: {job} has no path"


def _watched(paths: list[str]) -> set[str]:
    git = shutil.which("git")
    assert git is not None, "needs git"
    command = [git, "ls-files", "-z", "--", *paths]
    found = subprocess.run(command, capture_output=True, text=True, check=True).stdout
    return set(found.split("\0")) - {""}


def test_the_docs_job_starts_for_every_file_it_reads() -> None:
    """The documents and the skills, and what `pip install -e .` builds vth from."""
    watched = _watched(_filters("docs.yml")["docs"])
    for path in (
        "docs",
        "README.md",
        "skills",
        "vector_trading",
        "crates",
        "pyproject.toml",
        "Cargo.toml",
        "Cargo.lock",
        "rust-toolchain.toml",
        ".cargo",
    ):
        files = _watched([path])
        assert files, path
        assert files <= watched, f"a change under {path} starts no docs job"


def test_the_filter_compares_the_merge_commit_with_its_base(tmp_path: Path) -> None:
    """The one script of all filters, in a repository with a merge commit as GitHub makes it."""
    scripts = {_changed_step(filename)["run"] for filename in FILTERED}
    assert len(scripts) == 1
    script = scripts.pop()
    git, bash = shutil.which("git"), shutil.which("bash")
    assert git is not None and bash is not None, "needs git and bash"
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp_path),
        "GIT_CONFIG_NOSYSTEM": "1",
        "FILES": "a a\nb b\nold old/x.txt\nall crates/*/Cargo.toml\n",
        "GITHUB_OUTPUT": str(tmp_path / "output"),
    }
    repo = tmp_path / "repo"

    def call(*argv: str) -> None:
        subprocess.run(argv, cwd=repo, env=env, check=True, capture_output=True)

    def commit(message: str) -> None:
        call(git, "add", "-A")
        call(git, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", message)

    def write(name: str, text: str) -> None:
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text, encoding="utf-8")

    def filtered() -> dict[str, str]:
        output = tmp_path / "output"
        output.unlink(missing_ok=True)
        call(bash, "-e", "-c", script)
        return dict(line.split("=") for line in output.read_text(encoding="utf-8").splitlines())

    repo.mkdir()
    call(git, "init", "-q", "-b", "main")
    for name in ("a/1.txt", "b/1.txt", "old/x.txt", "crates/vt/Cargo.toml"):
        write(name, f"{name}\n")
    commit("start")
    assert set(filtered().values()) == {"true"}, "without a base every job runs"
    call(git, "switch", "-qc", "change")
    write("a/2.txt", "new\n")
    call(git, "mv", "old/x.txt", "moved.txt")
    commit("change")
    call(git, "switch", "-q", "main")
    write("b/2.txt", "main moved on\n")
    commit("main moves on")
    call(
        git,
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@example.com",
        "merge",
        "-q",
        "--no-ff",
        "change",
    )
    assert filtered() == {"a": "true", "b": "false", "old": "true", "all": "false"}


def _matrix_jobs(filename: str) -> set[str]:
    jobs = _load_workflow(filename)["jobs"]
    return {name for name, job in jobs.items() if "strategy" in job and "needs" in job}


def test_a_filtered_matrix_job_has_one_check_to_require() -> None:
    """A skipped matrix job reports one check under its unexpanded name, which nobody can require."""
    assert _matrix_jobs("web.yml") == {"web-e2e"}
    assert _matrix_jobs("apps-tui.yml") == {"tui"}
    assert not any(_matrix_jobs(name) for name in ("ci.yml", "docs.yml", "apps-desktop.yml"))
    for filename, name in (("web.yml", "web-e2e"), ("apps-tui.yml", "tui")):
        job = _load_workflow(filename)["jobs"][f"{name}-result"]
        assert job["name"] == name
        assert job["needs"] == ["changes", name]
        assert job["if"] == "${{ always() }}"
        assert job["steps"][0]["env"] == {
            "CHANGED": f"${{{{ needs.changes.outputs.{name} }}}}",
            "RESULT": f"${{{{ needs.{name}.result }}}}",
        }


@pytest.mark.parametrize(
    ("changed", "result", "passes"),
    [
        ("true", "success", True),
        ("", "success", True),
        ("false", "skipped", True),
        ("true", "skipped", False),
        ("", "skipped", False),
        ("true", "failure", False),
        ("true", "cancelled", False),
        ("false", "cancelled", False),
    ],
)
def test_the_check_of_a_matrix_passes_only_when_its_parts_passed_or_had_nothing_to_do(
    changed: str, result: str, passes: bool
) -> None:
    bash = shutil.which("bash")
    assert bash is not None, "needs bash"
    for filename, name in (("web.yml", "web-e2e"), ("apps-tui.yml", "tui")):
        script = _load_workflow(filename)["jobs"][f"{name}-result"]["steps"][0]["run"]
        done = subprocess.run(
            [bash, "-e", "-c", script],
            env={"PATH": os.environ["PATH"], "CHANGED": changed, "RESULT": result},
            capture_output=True,
            check=False,
        )
        assert (done.returncode == 0) is passes, filename


def test_the_names_of_the_pull_request_checks_are_unique() -> None:
    """A required check is known by its name alone, whatever the workflow."""
    names = [
        job.get("name", key)
        for filename in FILTERED
        for key, job in _load_workflow(filename)["jobs"].items()
    ]
    assert len(names) == len(set(names))


def test_coverage_gate_thresholds_match_spec() -> None:
    """Verify thresholds in check_coverage.py strictly match Spec 20 §8."""
    # 90% tier
    for pkg in ["core", "portfolio", "risk", "engine"]:
        assert PACKAGE_THRESHOLDS[pkg] == 90.0

    # 85% tier
    for pkg in ["ta", "data", "optimize", "store"]:
        assert PACKAGE_THRESHOLDS[pkg] == 85.0

    # 75% tier
    assert PACKAGE_THRESHOLDS["cli"] == 75.0

    # 80% tier (M5)
    assert PACKAGE_THRESHOLDS["paper"] == 80.0

    # Whole package
    assert OVERALL_THRESHOLD == 85.0


def test_extract_package_name() -> None:
    """Verify extracting package name from file paths."""
    assert extract_package_name("vector_trading/core/series.py") == "core"
    assert extract_package_name("vector_trading/ta/ts.py") == "ta"
    assert extract_package_name("vector_trading/portfolio/reconciler.py") == "portfolio"
    assert extract_package_name("vector_trading/cli/main.py") == "cli"
    assert extract_package_name("tests/test_something.py") is None


def test_evaluate_coverage_passing() -> None:
    """Verify evaluate_coverage with passing statistics."""
    sample_data = {
        "files": {
            "vector_trading/core/types.py": {
                "summary": {"covered_lines": 95, "num_statements": 100}
            },
            "vector_trading/ta/ts.py": {"summary": {"covered_lines": 90, "num_statements": 100}},
        },
        "totals": {"covered_lines": 185, "num_statements": 200},
    }
    pkg_results, overall_res, all_passed = evaluate_coverage(sample_data)
    assert all_passed is True
    assert overall_res.passed is True
    assert overall_res.coverage_pct == 92.5

    core_res = next(r for r in pkg_results if r.name == "core")
    assert core_res.passed is True
    assert core_res.coverage_pct == 95.0

    portfolio_res = next(r for r in pkg_results if r.name == "portfolio")
    assert portfolio_res.passed is True  # Skipped because num_statements == 0
    assert portfolio_res.coverage_pct is None


def test_evaluate_coverage_failing() -> None:
    """Verify evaluate_coverage with failing statistics."""
    sample_data = {
        "files": {
            "vector_trading/core/types.py": {
                "summary": {"covered_lines": 80, "num_statements": 100}  # 80% < 90%
            },
        },
        "totals": {"covered_lines": 80, "num_statements": 100},  # 80% < 85%
    }
    pkg_results, overall_res, all_passed = evaluate_coverage(sample_data)
    assert all_passed is False
    assert overall_res.passed is False

    core_res = next(r for r in pkg_results if r.name == "core")
    assert core_res.passed is False
    assert core_res.coverage_pct == 80.0


def test_check_coverage_main_cli(tmp_path: Path) -> None:
    """Verify check_coverage.py CLI exit codes."""
    cov_file = tmp_path / "coverage.json"

    # Failing data
    failing_data = {
        "files": {
            "vector_trading/core/types.py": {
                "summary": {"covered_lines": 50, "num_statements": 100}
            }
        },
        "totals": {"covered_lines": 50, "num_statements": 100},
    }
    with open(cov_file, "w", encoding="utf-8") as f:
        json.dump(failing_data, f)

    # In strict mode, exit code should be 1
    exit_code_strict = coverage_main([str(cov_file), "--strict"])
    assert exit_code_strict == 1

    # In warn-only mode, exit code should be 0
    exit_code_warn = coverage_main([str(cov_file), "--warn-only"])
    assert exit_code_warn == 0


def _steps(data: dict[str, Any]) -> list[dict[str, Any]]:
    return [step for job in data["jobs"].values() for step in job.get("steps", [])]


def _event_or_input_expressions(run: str) -> list[str]:
    return [body for body in EXPRESSION.findall(run) if EVENT_OR_INPUT.search(body)]


def test_there_are_eight_workflows() -> None:
    assert len(WORKFLOW_FILES) == 8


def test_every_action_is_pinned_to_a_commit_with_its_release_named() -> None:
    for filename in WORKFLOW_FILES:
        text = (WORKFLOWS_DIR / filename).read_text(encoding="utf-8")
        for line in text.splitlines():
            if "uses:" in line and "uses: ./" not in line:
                assert PINNED_USES.match(line), f"{filename}: {line.strip()}"


def test_workflows_read_by_default_and_only_two_jobs_write() -> None:
    for filename in WORKFLOW_FILES:
        data = _load_workflow(filename)
        assert data["permissions"] == {"contents": "read"}, filename
        for name, job in data["jobs"].items():
            expected = {"contents": "write"} if (filename, name) in WRITE_JOBS else None
            assert job.get("permissions") == expected, f"{filename}: {name}"
        text = (WORKFLOWS_DIR / filename).read_text(encoding="utf-8")
        writes = sum(1 for job in WRITE_JOBS if job[0] == filename)
        assert text.count("contents: write") == writes, filename


def test_no_workflow_runs_untrusted_triggers_or_self_hosted_runners() -> None:
    for filename in WORKFLOW_FILES:
        text = (WORKFLOWS_DIR / filename).read_text(encoding="utf-8")
        for forbidden in ("pull_request_target", "workflow_run", "self-hosted"):
            assert forbidden not in text, f"{filename}: {forbidden}"


def test_no_run_step_expands_event_or_input_values_into_shell() -> None:
    for filename in WORKFLOW_FILES:
        for step in _steps(_load_workflow(filename)):
            run = step.get("run", "")
            assert not _event_or_input_expressions(run), f"{filename}: {step.get('name', run)}"


@pytest.mark.parametrize(
    "run",
    [
        "echo ${{ github.ref_name }}",
        "echo ${{github.ref_name}}",
        "echo ${{  github.ref_name }}",
        "echo ${{ github['ref_name'] }}",
        "echo ${{ format('{0}', github.ref_name) }}",
        "echo ${{ format('{{0}} {0}', github.ref_name) }}",
        "echo ${{ GitHub.ref_name }}",
        "echo ${{inputs.dry_run}}",
        "echo ${{ matrix.os }} ${{\n github.head_ref }}",
    ],
)
def test_the_run_guard_catches_every_spelling_of_an_event_or_input_value(run: str) -> None:
    assert _event_or_input_expressions(run)


def test_the_run_guard_allows_values_the_workflow_declares() -> None:
    run = 'cp "apps/${{ matrix.binary }}" "$RUNNER_TEMP/github-${{ matrix.file }}"'
    assert not _event_or_input_expressions(run)


FALLBACK = re.compile(r"\|\|\s*(?:true|echo)\b")
PIP_EXTRAS = re.compile(r"pip install -e ['\"]?\.\[([^\]]*)\]")
CARGO_INSTALL = re.compile(r"cargo install --locked --version (\S+) (\S+)")
NPM_RUN = re.compile(r"npm run ([\w:-]+)")


def _runs(filename: str) -> list[str]:
    return [step.get("run", "") for step in _steps(_load_workflow(filename))]


def test_no_run_step_hides_a_failure() -> None:
    for filename in WORKFLOW_FILES:
        for run in _runs(filename):
            assert not FALLBACK.search(run), f"{filename}: {run.strip()}"


def test_every_installed_extra_exists_in_pyproject() -> None:
    pyproject = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))
    extras = set(pyproject["project"]["optional-dependencies"])
    for filename in WORKFLOW_FILES:
        for run in _runs(filename):
            for group in PIP_EXTRAS.findall(run):
                for extra in group.split(","):
                    assert extra.strip() in extras, f"{filename}: .[{group}]"


def test_every_npm_script_the_web_workflow_runs_exists() -> None:
    package = json.loads(Path("web/package.json").read_text(encoding="utf-8"))
    runs = "\n".join(_runs("web.yml"))
    scripts = NPM_RUN.findall(runs)
    assert scripts
    for script in scripts:
        assert script in package["scripts"], script


def test_no_pytest_step_accepts_a_selection_without_tests() -> None:
    """pytest ends with 5 when it selects no test, and the step must fail then."""
    for filename in ("ci.yml", "nightly.yml"):
        lines = [run for run in _runs(filename) if "pytest " in run]
        assert lines, filename
        for run in lines:
            assert "$?" not in run, f"{filename}: {run}"


def test_release_tui_files_are_named_vth_tui() -> None:
    rows = _load_workflow("release.yml")["jobs"]["tui"]["strategy"]["matrix"]["include"]
    files = {row["os"]: row["file"] for row in rows}
    assert files == {
        "ubuntu-latest": "vth-tui-linux-x86_64",
        "macos-latest": "vth-tui-macos-arm64",
        "windows-latest": "vth-tui-windows-x86_64.exe",
    }
    for row in rows:
        expected = "vth-tui.exe" if row["os"] == "windows-latest" else "vth-tui"
        assert row["binary"] == expected, row


def test_release_notes_name_the_product() -> None:
    text = (WORKFLOWS_DIR / "release.yml").read_text(encoding="utf-8")
    assert 'f"Vector Trading Harness {tag}"' in text
