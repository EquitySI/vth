"""Tests for setup.sh environment setup script (Spec 18 §2, DOC-01)."""

import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SETUP_SH = REPO_ROOT / "setup.sh"
BASH_PATH = shutil.which("bash") or "/bin/bash"
CLI_LINE = re.compile(r'^\s*run_cmd "(vth [^"]*)"$', re.MULTILINE)
SAMPLE_PANEL_LINE = re.compile(r'^SAMPLE_PANEL="([^"$]+)"$', re.MULTILINE)


def run_setup(
    args: list[str] | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Helper to execute setup.sh with given arguments and environment."""
    cmd = [BASH_PATH, str(SETUP_SH)]
    if args:
        cmd.extend(args)
    run_env = os.environ.copy()
    if env:
        run_env.update(env)
    return subprocess.run(
        cmd,
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        env=run_env,
        check=False,
    )


def test_setup_help_option() -> None:
    """setup.sh -h and --help print usage instructions and exit 0."""
    result = run_setup(["--help"])
    assert result.returncode == 0
    assert "Usage: bash setup.sh" in result.stdout
    assert "--no-dev" in result.stdout
    assert "--with" in result.stdout
    assert "--link-cli" in result.stdout
    assert "--link-skill" in result.stdout


def test_setup_invalid_option() -> None:
    """setup.sh with invalid options fails with non-zero exit code."""
    result = run_setup(["--unknown-flag"])
    assert result.returncode != 0
    assert "Unknown option" in result.stderr


def test_setup_with_missing_arg() -> None:
    """setup.sh --with without argument fails with non-zero exit code."""
    result = run_setup(["--with"])
    assert result.returncode != 0
    assert "requires an argument" in result.stderr


def test_setup_link_skill_missing_arg() -> None:
    """setup.sh --link-skill without argument fails with non-zero exit code."""
    result = run_setup(["--link-skill"])
    assert result.returncode != 0
    assert "requires a directory argument" in result.stderr


@pytest.mark.slow
def test_setup_default_run_and_idempotence() -> None:
    """setup.sh runs 8 steps, each printing one line, and is idempotent on second run."""
    # First execution
    res1 = run_setup()
    assert res1.returncode == 0, f"setup.sh failed: {res1.stderr}"
    lines1 = [line for line in res1.stdout.strip().splitlines() if line.strip()]
    assert len(lines1) == 8, f"Expected exactly 8 lines, got: {lines1}"
    for i, line in enumerate(lines1, start=1):
        assert line.startswith(f"[{i}/8]"), f"Line {i} did not start with [{i}/8]: {line}"

    assert "Verified Python" in lines1[0]
    assert lines1[3].startswith(
        ("[4/8] Created working directories", "[4/8] Working directories already exist")
    ), lines1[3]
    assert "Next steps:" in lines1[7]

    # Second execution (idempotence)
    res2 = run_setup()
    assert res2.returncode == 0, f"setup.sh repeat failed: {res2.stderr}"
    lines2 = [line for line in res2.stdout.strip().splitlines() if line.strip()]
    assert len(lines2) == 8, f"Expected exactly 8 lines on repeat, got: {lines2}"
    for i, line in enumerate(lines2, start=1):
        assert line.startswith(f"[{i}/8]"), f"Line {i} did not start with [{i}/8]: {line}"

    assert "already" in lines2[1] or "exists" in lines2[1]
    assert "already installed" in lines2[2]
    assert "already exist" in lines2[3]
    assert lines2[4] == "[5/8] Sample panel already exists (data/sample_panel.parquet)"
    assert "Next steps:" in lines2[7]


@pytest.mark.slow
def test_setup_no_dev_and_with_flags() -> None:
    """setup.sh --no-dev and --with install appropriate extras targets."""
    # Test --no-dev
    res_no_dev = run_setup(["--no-dev"])
    assert res_no_dev.returncode == 0
    lines_no_dev = res_no_dev.stdout.strip().splitlines()
    assert "[3/8]" in lines_no_dev[2]
    assert "(.)" in lines_no_dev[2]

    # Test --with extras
    res_with = run_setup(["--no-dev", "--with", "binance"])
    assert res_with.returncode == 0
    lines_with = res_with.stdout.strip().splitlines()
    assert "[3/8]" in lines_with[2]
    assert "(.[binance])" in lines_with[2]

    # Restore default dev
    res_restore = run_setup()
    assert res_restore.returncode == 0
    lines_restore = res_restore.stdout.strip().splitlines()
    assert "[3/8]" in lines_restore[2]
    assert "(.[dev])" in lines_restore[2]


@pytest.mark.slow
def test_setup_no_writes_outside_repo_by_default(tmp_path: Path) -> None:
    """setup.sh without --link-* flags touches nothing in HOME."""
    fake_home = tmp_path / "fake_home"
    fake_home.mkdir()

    res = run_setup(env={"HOME": str(fake_home)})
    assert res.returncode == 0

    # Ensure no files/directories were created under fake_home
    contents = list(fake_home.iterdir())
    assert contents == [], f"Expected clean fake_home, but found: {contents}"


@pytest.mark.slow
def test_setup_link_skill(tmp_path: Path) -> None:
    """setup.sh --link-skill creates DIR/vector-trading symlink and is idempotent."""
    skill_target_dir = tmp_path / "agent_skills"
    res1 = run_setup(["--link-skill", str(skill_target_dir)])
    assert res1.returncode == 0

    symlink_path = skill_target_dir / "vector-trading"
    assert symlink_path.is_symlink()
    assert symlink_path.resolve() == (REPO_ROOT / "skills" / "vector-trading").resolve()

    lines1 = res1.stdout.strip().splitlines()
    assert "[7/8] Configured optional links" in lines1[6]

    # Second run reports already configured
    res2 = run_setup(["--link-skill", str(skill_target_dir)])
    assert res2.returncode == 0
    lines2 = res2.stdout.strip().splitlines()
    assert "[7/8] Optional links already configured" in lines2[6]


@pytest.mark.slow
def test_setup_link_cli(tmp_path: Path) -> None:
    """setup.sh --link-cli links vth into HOME/.local/bin/vth."""
    fake_home = tmp_path / "home_cli"
    fake_home.mkdir()

    res1 = run_setup(["--link-cli"], env={"HOME": str(fake_home)})
    assert res1.returncode == 0

    cli_symlink = fake_home / ".local" / "bin" / "vth"
    assert cli_symlink.is_symlink()

    lines1 = res1.stdout.strip().splitlines()
    assert "[7/8] Configured optional links" in lines1[6]

    # Second run reports already configured
    res2 = run_setup(["--link-cli"], env={"HOME": str(fake_home)})
    assert res2.returncode == 0
    lines2 = res2.stdout.strip().splitlines()
    assert "[7/8] Optional links already configured" in lines2[6]


@pytest.mark.slow
def test_setup_python_version_check(tmp_path: Path) -> None:
    """setup.sh rejects Python versions below 3.11."""
    bin_dir = tmp_path / "mock_bin"
    bin_dir.mkdir()
    mock_python = bin_dir / "python3"
    mock_python.write_text(
        "#!/usr/bin/env bash\n"
        'if [[ "$*" == *"sys.version_info"* ]]; then\n'
        "    echo '3.10.12 3 10'\n"
        "else\n"
        "    exit 0\n"
        "fi\n"
    )
    mock_python.chmod(mock_python.stat().st_mode | stat.S_IEXEC)

    custom_env = os.environ.copy()
    custom_env["PATH"] = f"{bin_dir}:{custom_env['PATH']}"

    result = run_setup(env=custom_env)
    assert result.returncode != 0
    assert "Python >= 3.11 is required. Found Python 3.10.12." in result.stderr


@pytest.mark.slow
def test_setup_smoke_test_when_cli_03_available(tmp_path: Path) -> None:
    """setup.sh runs and verifies smoke test when CLI-03 commands are available."""
    fake_venv = tmp_path / "mock_cli_venv"
    bin_dir = fake_venv / "bin"
    bin_dir.mkdir(parents=True)
    mock_cli = bin_dir / "vth"
    mock_cli.write_text(
        "#!/usr/bin/env bash\n"
        'if [[ "$*" == *"backtest --help"* ]]; then\n'
        "    echo '--no-save'\n"
        "    exit 0\n"
        "fi\n"
        'if [[ "$*" == *"version"* ]]; then\n'
        "    echo '0.1.0'\n"
        "    exit 0\n"
        "fi\n"
        'if [[ "$*" == *"data validate"* ]]; then\n'
        "    exit 0\n"
        "fi\n"
        'if [[ "$*" == *"backtest -a sample_momentum"* ]]; then\n'
        "    exit 0\n"
        "fi\n"
        "exit 0\n"
    )
    mock_cli.chmod(mock_cli.stat().st_mode | stat.S_IEXEC)

    custom_env = os.environ.copy()
    custom_env["VIRTUAL_ENV"] = str(fake_venv)
    custom_env["PATH"] = f"{bin_dir}:{custom_env['PATH']}"

    result = run_setup(env=custom_env)
    assert result.returncode == 0, f"setup.sh failed: {result.stderr}"
    lines = result.stdout.strip().splitlines()
    assert "[6/8] Smoke test passed" in lines[5]


@pytest.mark.slow
def test_setup_smoke_test_failure_exits_nonzero(tmp_path: Path) -> None:
    """setup.sh reports failing command and exits non-zero if smoke test fails."""
    fake_venv = tmp_path / "mock_cli_fail_venv"
    bin_dir = fake_venv / "bin"
    bin_dir.mkdir(parents=True)
    mock_cli = bin_dir / "vth"
    mock_cli.write_text(
        "#!/usr/bin/env bash\n"
        'if [[ "$*" == *"backtest --help"* ]]; then\n'
        "    echo '--no-save'\n"
        "    exit 0\n"
        "fi\n"
        'if [[ "$*" == *"version"* ]]; then\n'
        "    echo '0.1.0'\n"
        "    exit 0\n"
        "fi\n"
        'if [[ "$*" == *"backtest -a sample_momentum"* ]]; then\n'
        "    echo 'Fatal backtest error' >&2\n"
        "    exit 2\n"
        "fi\n"
        "exit 0\n"
    )
    mock_cli.chmod(mock_cli.stat().st_mode | stat.S_IEXEC)

    custom_env = os.environ.copy()
    custom_env["VIRTUAL_ENV"] = str(fake_venv)
    custom_env["PATH"] = f"{bin_dir}:{custom_env['PATH']}"

    result = run_setup(env=custom_env)
    assert result.returncode != 0
    assert (
        "Command failed: vth backtest -a sample_momentum -d sample_panel --no-save --json"
        in result.stderr
    )


def setup_cli_lines() -> list[str]:
    """Every ``run_cmd "vth ..."`` line of setup.sh, in script order."""
    return CLI_LINE.findall(SETUP_SH.read_text())


def isolated_cli_env(home: Path) -> dict[str, str]:
    """The test's environment with HOME and VT_HOME in ``home`` and no other VT_ or XDG_ value."""
    env = {key: value for key, value in os.environ.items() if not key.startswith(("VT_", "XDG_"))}
    env["HOME"] = str(home)
    env["VT_HOME"] = str(home)
    env["PATH"] = f"{Path(sys.executable).parent}{os.pathsep}{env.get('PATH', '')}"
    return env


def test_setup_cli_lines_cover_steps_5_and_6() -> None:
    """The extraction finds the sample, version, validate and backtest lines (Spec 18 §2.1)."""
    lines = setup_cli_lines()
    for expected in ("vth data sample", "vth version", "vth data validate", "vth backtest"):
        assert any(line == expected or line.startswith(f"{expected} ") for line in lines), (
            f"setup.sh has no run_cmd line for {expected!r}; found {lines}"
        )


@pytest.mark.integration
def test_setup_cli_lines_run_with_the_built_cli(tmp_path: Path) -> None:
    """Every vth line of setup.sh exits 0 with the built CLI in a copy of alphas/."""
    lines = setup_cli_lines()
    assert lines, 'setup.sh has no run_cmd "vth ..." line'
    cli = Path(sys.executable).parent / "vth"
    assert cli.is_file(), f"{cli} is missing: install the package (make install)"

    home = tmp_path / "home"
    shutil.copytree(REPO_ROOT / "alphas", home / "alphas")
    env = isolated_cli_env(home)
    failures = []
    for line in lines:
        proc = subprocess.run(
            [BASH_PATH, "-c", line],
            cwd=str(home),
            capture_output=True,
            text=True,
            env=env,
            timeout=300,
            check=False,
        )
        if proc.returncode != 0:
            failures.append(f"{line}\n  exit {proc.returncode}: {proc.stdout}{proc.stderr}")
    assert not failures, "setup.sh lines failed with the built CLI:\n" + "\n".join(failures)

    sample_panel = SAMPLE_PANEL_LINE.search(SETUP_SH.read_text())
    assert sample_panel, "setup.sh sets no SAMPLE_PANEL path"
    assert (home / sample_panel.group(1)).is_file(), (
        f"vth data sample wrote no {sample_panel.group(1)}, the file step 5 checks"
    )


# ------------------------------------------------------------------ pip in a uv venv (BACK-32)

FAKE_UV = """#!/usr/bin/env bash
echo "uv $*" >> "$SETUP_LOG"
if [ "$1" = "venv" ]; then
    mkdir -p .venv/bin
    printf 'export VIRTUAL_ENV="%s/.venv"\\nexport PATH="%s/.venv/bin:$PATH"\\n' "$PWD" "$PWD" \\
        > .venv/bin/activate
fi
exit 0
"""
FAKE_VTH = '#!/usr/bin/env bash\necho "vth $*" >> "$SETUP_LOG"\nexit 0\n'


def _script(path: Path, text: str) -> None:
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


def _setup_copy(tmp_path: Path, venv_python: str | None) -> tuple[Path, dict[str, str]]:
    """A copy of setup.sh in its own folder, with a fake ``uv`` and ``vth`` first on PATH; with
    ``venv_python`` an existing ``.venv`` whose ``python`` runs that script body."""
    work = tmp_path / "work"
    work.mkdir()
    shutil.copy(SETUP_SH, work / "setup.sh")
    tools = tmp_path / "tools"
    tools.mkdir()
    _script(tools / "uv", FAKE_UV)
    _script(tools / "vth", FAKE_VTH)
    if venv_python is not None:
        bin_dir = work / ".venv" / "bin"
        bin_dir.mkdir(parents=True)
        (bin_dir / "activate").write_text(f'export PATH="{bin_dir}:$PATH"\n')
        _script(bin_dir / "python", venv_python)
    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    env["PATH"] = f"{tools}{os.pathsep}{env['PATH']}"
    env["SETUP_LOG"] = str(tmp_path / "calls.log")
    return work, env


def _run_copy(work: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [BASH_PATH, str(work / "setup.sh"), "--no-data"], cwd=str(work), capture_output=True,
        text=True, env=env, timeout=120, check=False,
    )  # fmt: skip


def _calls(tmp_path: Path) -> list[str]:
    log = tmp_path / "calls.log"
    return log.read_text().splitlines() if log.exists() else []


def test_setup_makes_the_uv_venv_with_pip(tmp_path: Path) -> None:
    """With uv, step 2 runs uv venv --seed, so the venv has the pip vth plugins install runs."""
    work, env = _setup_copy(tmp_path, None)
    result = _run_copy(work, env)
    assert result.returncode == 0, result.stderr
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    assert lines[1] == "[2/8] Created virtual environment (.venv)"
    calls = _calls(tmp_path)
    assert calls[0] == "uv venv --seed .venv"
    assert "uv pip install pip" not in calls


def test_setup_adds_pip_to_an_existing_uv_venv_without_it(tmp_path: Path) -> None:
    """A .venv made by plain uv venv has no pip: step 2 adds it with uv pip install pip."""
    no_pip = '#!/usr/bin/env bash\nif [ "$1 $2" = "-m pip" ]; then exit 1; fi\nexec python3 "$@"\n'
    work, env = _setup_copy(tmp_path, no_pip)
    result = _run_copy(work, env)
    assert result.returncode == 0, result.stderr
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    assert lines[1] == "[2/8] Virtual environment already exists (.venv), pip added"
    calls = _calls(tmp_path)
    assert calls[0] == "uv pip install pip"
    assert not [call for call in calls if call.startswith("uv venv")]


def test_setup_leaves_an_existing_venv_with_pip_alone(tmp_path: Path) -> None:
    has_pip = '#!/usr/bin/env bash\nif [ "$1 $2" = "-m pip" ]; then exit 0; fi\nexec python3 "$@"\n'
    work, env = _setup_copy(tmp_path, has_pip)
    result = _run_copy(work, env)
    assert result.returncode == 0, result.stderr
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    assert lines[1] == "[2/8] Virtual environment already exists (.venv)"
    assert "uv pip install pip" not in _calls(tmp_path)
