"""Tests for setup.sh environment setup script (Spec 18 §2, DOC-01)."""

import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SETUP_SH = REPO_ROOT / "setup.sh"
BASH_PATH = shutil.which("bash") or "/bin/bash"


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
    assert "Working directories" in lines1[3]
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
    assert "Command failed: vth backtest -a sample_momentum --no-save --json" in result.stderr
