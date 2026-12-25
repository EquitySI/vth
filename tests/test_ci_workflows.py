"""Tests for CI pipeline workflows and coverage gates (Spec 20 §8, §9)."""

from __future__ import annotations

import fnmatch
import importlib.util
import json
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
    """Verify ci.yml contains the lint, types, rust, test and coverage jobs."""
    data = _load_workflow("ci.yml")
    assert "push" in data.get("on", {})
    assert "pull_request" in data.get("on", {})

    jobs = data.get("jobs", {})
    assert {"lint", "types", "rust", "test", "coverage"} <= set(jobs)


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
    assert set(data["jobs"]) == {"lint", "types", "rust", "test", "coverage"}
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
    for name in ("lint", "types", "rust"):
        assert jobs[name]["if"] == "github.event_name == 'pull_request'"
    assert "if" not in jobs["test"]
    assert "if" not in jobs["coverage"]


def test_rust_job_checks_format_lint_and_tests() -> None:
    steps = _load_workflow("ci.yml")["jobs"]["rust"]["steps"]
    commands = "\n".join(s.get("run", "") for s in steps)
    assert "cargo fmt --all --check" in commands
    assert "cargo clippy --workspace --all-targets -- -D warnings" in commands
    assert "cargo test --workspace" in commands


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
    """Verify nightly.yml trigger and execution steps."""
    data = _load_workflow("nightly.yml")
    triggers = data.get("on", {})
    assert "schedule" in triggers or "workflow_dispatch" in triggers

    nightly_job = data.get("jobs", {}).get("nightly", {})
    steps = nightly_job.get("steps", [])
    step_runs = "\n".join(s.get("run", "") for s in steps)

    assert "slow" in step_runs
    assert "perf" in step_runs
    assert "HYPOTHESIS_PROFILE" in step_runs or "hypothesis" in step_runs.lower()


def test_web_workflow_structure() -> None:
    """Verify web.yml has path triggers and runs npm checks."""
    data = _load_workflow("web.yml")
    triggers = data.get("on", {})

    assert "push" not in triggers, "a push to main runs the unit tests only (ci.yml)"
    pr_paths = triggers.get("pull_request", {}).get("paths", [])
    assert pr_paths == ["web/**", ".github/workflows/web.yml"]

    web_job = data.get("jobs", {}).get("web", {})
    steps = web_job.get("steps", [])
    step_runs = "\n".join(s.get("run", "") for s in steps)
    assert step_runs.count("npm run check") == 1
    assert "npm ci" in step_runs
    assert "npm install" not in step_runs, "npm ci alone fails on a lock mismatch"
    assert "npm test" not in step_runs, "npm run check already runs the tests"


def test_docs_workflow_structure() -> None:
    """Verify docs.yml has path triggers for README and skills."""
    data = _load_workflow("docs.yml")
    triggers = data.get("on", {})

    assert "push" not in triggers, "a push to main runs the unit tests only (ci.yml)"
    pr_paths = triggers.get("pull_request", {}).get("paths", [])
    assert any("README.md" in p for p in pr_paths)
    assert any("skills/**" in p for p in pr_paths)

    docs_job = data.get("jobs", {}).get("docs", {})
    steps = docs_job.get("steps", [])
    step_runs = "\n".join(s.get("run", "") for s in steps)
    assert "vth --help" in step_runs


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
NPM_RUN = re.compile(r"npm run ([\w:-]+)")
PYTEST_MARKER_LINE = re.compile(r"^\s*pytest -m .* tests/")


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


def test_every_web_workflow_path_matches_a_tracked_file() -> None:
    git = shutil.which("git")
    assert git is not None, "needs git"
    tracked = subprocess.run(
        [git, "ls-files"], capture_output=True, text=True, check=True
    ).stdout.splitlines()
    paths = _load_workflow("web.yml")["on"]["pull_request"]["paths"]
    for pattern in paths:
        assert any(fnmatch.fnmatchcase(name, pattern) for name in tracked), pattern


def test_nightly_pytest_steps_fail_unless_no_test_has_the_marker() -> None:
    lines = [
        line
        for run in _runs("nightly.yml")
        for line in run.splitlines()
        if PYTEST_MARKER_LINE.match(line)
    ]
    assert len(lines) == 4
    for line in lines:
        assert line.rstrip().endswith("|| test $? -eq 5"), line.strip()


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
