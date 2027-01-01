"""Every ``vth`` or ``pbt`` command in a ``bash`` block of README.md runs (Spec 18 sections 5 and 6).

The commands run in README order on a temporary home with a temporary ``HOME``, after the steps
``setup.sh`` performs (the sample panel with seed 7). The ``python`` block whose first line is
``# alphas/<name>.py`` is written to the temporary alphas directory first, so the README's alpha is
checked too. A command that would use the network, start a server, run until stopped or call an
agent CLI is in ``NOT_RUN`` with its reason; for those only ``<command words> --help`` runs, which
proves that the command and its subcommands exist.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parent.parent
README = REPO_ROOT / "README.md"
FENCE = re.compile(r"^```(\w*)\s*$")
PROGRAMS = ("vth", "pbt")
TIMEOUT_S = 120

#: Command prefix -> why the test does not run it.
NOT_RUN: dict[str, str] = {
    "vth plugins install": "reads the plugin catalog on the network and asks on a person's terminal",
    "vth examples setup": "reads the plugin catalog on the network and installs its plugins",
    "vth serve": "starts a server that runs until stopped",
    "vth remote pair": "needs a running server",
    "vth remote status": "reads a running server",
    "vth remote devices": "reads a running server's device store",
    "vth remote revoke": "needs a paired device",
    "vth bots schedules daemon": "runs until stopped",
    "vth chat send": "calls an installed agent CLI",
}


def readme_blocks(text: str) -> list[tuple[str, list[str]]]:
    """Return ``(language, lines)`` for every fenced block of ``text``, in order."""
    blocks: list[tuple[str, list[str]]] = []
    language: str | None = None
    lines: list[str] = []
    for line in text.splitlines():
        match = FENCE.match(line)
        if match is None:
            if language is not None:
                lines.append(line)
            continue
        if language is None:
            language = match.group(1)
            lines = []
        else:
            blocks.append((language, lines))
            language = None
    return blocks


def bash_commands(text: str) -> list[list[str]]:
    """Return the argv of every ``vth`` or ``pbt`` command in the ``bash`` blocks of ``text``."""
    commands: list[list[str]] = []
    for language, lines in readme_blocks(text):
        if language != "bash":
            continue
        joined = "\n".join(lines).replace("\\\n", " ")
        for line in joined.splitlines():
            argv = shlex.split(line, comments=True)
            if argv and argv[0] in PROGRAMS:
                commands.append(argv)
    return commands


def alpha_files(text: str) -> dict[str, str]:
    """Return ``{file name: source}`` for every ``python`` block that starts ``# alphas/<name>.py``."""
    files: dict[str, str] = {}
    for language, lines in readme_blocks(text):
        if language != "python" or not lines:
            continue
        match = re.fullmatch(r"# alphas/(\w+\.py)", lines[0].strip())
        if match is not None:
            files[match.group(1)] = "\n".join(lines) + "\n"
    return files


def not_run_prefix(argv: list[str]) -> str | None:
    """The ``NOT_RUN`` key that ``argv`` starts with (``pbt`` counts as ``vth``), or None."""
    words = " ".join(["vth", *argv[1:]])
    for prefix in NOT_RUN:
        if words == prefix or words.startswith(prefix + " "):
            return prefix
    return None


def program(name: str) -> str:
    """The installed console script ``name`` next to this interpreter, else on ``PATH``."""
    beside = Path(sys.executable).parent / name
    if beside.exists():
        return str(beside)
    found = shutil.which(name)
    if found is None:
        pytest.skip(f"{name} is not installed (pip install -e .)")
    return found


def isolated_env(home: Path) -> dict[str, str]:
    """The environment with every ``VT_*`` replaced by the temporary home and no reachable proxy."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
    user_home = home / "user"
    user_home.mkdir(exist_ok=True)
    env.update(
        {
            "VT_HOME": str(home),
            "HOME": str(user_home),
            "XDG_CONFIG_HOME": str(user_home / ".config"),
            "XDG_CACHE_HOME": str(user_home / ".cache"),
            "XDG_DATA_HOME": str(user_home / ".local" / "share"),
            # Any HTTP client that honours a proxy fails fast instead of reaching the network.
            "HTTP_PROXY": "http://127.0.0.1:9",
            "HTTPS_PROXY": "http://127.0.0.1:9",
            "ALL_PROXY": "http://127.0.0.1:9",
            "NO_PROXY": "",
        }
    )
    return env


# Runs argv[1:] as the command line of a new terminal: the child leads its session and the
# foreground process group of a new pseudo-terminal, as a shell with job control starts it. A
# README command is typed by a person, and only that call may name a file (issue 459). Standard
# output and error stay this process's pipes.
TERMINAL = """\
import os, pty, sys
out, err = os.dup(1), os.dup(2)
pid, fd = pty.fork()
if pid == 0:
    os.dup2(out, 1)
    os.dup2(err, 2)
    os.execv(sys.argv[1], sys.argv[1:])
os.close(out)
os.close(err)
while True:
    try:
        if not os.read(fd, 65536):
            break
    except OSError:
        break
sys.exit(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]))
"""


def run(argv: list[str], home: Path) -> subprocess.CompletedProcess[str]:
    """Run ``argv`` (its first word an installed program name) in ``home``, typed on a
    terminal as a person types a README command."""
    return subprocess.run(
        [sys.executable, "-c", TERMINAL, program(argv[0]), *argv[1:]],
        cwd=home,
        stdin=subprocess.DEVNULL,
        env=isolated_env(home),
        capture_output=True,
        text=True,
        timeout=TIMEOUT_S,
        check=False,
    )


def check_ok(argv: list[str], home: Path) -> subprocess.CompletedProcess[str]:
    result = run(argv, home)
    assert result.returncode == 0, (
        f"README command failed with exit {result.returncode}: {shlex.join(argv)}\n"
        f"stdout:\n{result.stdout[-2000:]}\nstderr:\n{result.stderr[-2000:]}"
    )
    return result


@pytest.fixture(scope="module")
def home(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A temporary home as ``setup.sh`` leaves it: the example alphas and the sample panel."""
    root = tmp_path_factory.mktemp("readme_home")
    shutil.copytree(REPO_ROOT / "alphas", root / "alphas")
    for name in ("data", "profiles", "experiments"):
        (root / name).mkdir()
    for name, source in alpha_files(README.read_text(encoding="utf-8")).items():
        (root / "alphas" / name).write_text(source, encoding="utf-8")
    check_ok(["vth", "data", "sample", "sample_panel", "--seed", "7"], root)
    return root


def test_readme_has_runnable_commands() -> None:
    commands = bash_commands(README.read_text(encoding="utf-8"))
    run_now = [argv for argv in commands if not_run_prefix(argv) is None]
    assert len(run_now) >= 3, "the quick start must hold at least three commands"


def test_not_run_entries_are_used() -> None:
    commands = bash_commands(README.read_text(encoding="utf-8"))
    used = {not_run_prefix(argv) for argv in commands} - {None}
    unused = set(NOT_RUN) - used
    assert not unused, f"NOT_RUN names commands the README no longer has: {sorted(unused)}"


def test_readme_alpha_file_is_present() -> None:
    assert alpha_files(README.read_text(encoding="utf-8")), (
        "the README needs one complete alpha file"
    )


def test_every_readme_command_runs(home: Path) -> None:
    for argv in bash_commands(README.read_text(encoding="utf-8")):
        prefix = not_run_prefix(argv)
        if prefix is None:
            check_ok(argv, home)
        else:
            # Only the command words: an option or argument of argv could follow ``--``.
            check_ok([*prefix.split(), "--help"], home)


def profile_rows(text: str) -> dict[str, list[str]]:
    """``{profile id: [market, currency, short, max leverage, lot size]}`` from the README table."""
    rows: dict[str, list[str]] = {}
    for line in text.splitlines():
        match = re.fullmatch(r"\| `(\w+)` \|(.*)\|", line.strip())
        if match is not None:
            rows[match.group(1)] = [cell.strip() for cell in match.group(2).split("|")]
    return rows


def number(value: float) -> str:
    return f"{value:.10f}".rstrip("0").rstrip(".")


def test_profile_table_matches_the_builtin_profiles(home: Path) -> None:
    listed = json.loads(check_ok(["vth", "profiles", "list", "--json"], home).stdout)
    builtin = {item["id"]: item["profile"] for item in listed["data"]["items"] if item["builtin"]}
    table = profile_rows(README.read_text(encoding="utf-8"))
    assert set(table) == set(builtin)
    for profile_id, (_market, currency, short, leverage, lot) in table.items():
        profile = builtin[profile_id]
        assert currency == profile["currency"], profile_id
        assert short == ("yes" if profile["allow_short"] else "no"), profile_id
        assert leverage == number(profile["max_leverage"]), profile_id
        assert lot == number(profile["lot_size"]), profile_id


def test_a_broken_command_fails(home: Path) -> None:
    broken = bash_commands("```bash\nvth backtest -a no_such_alpha -d sample_panel\n```\n")
    assert broken == [["vth", "backtest", "-a", "no_such_alpha", "-d", "sample_panel"]]
    with pytest.raises(AssertionError, match="README command failed"):
        check_ok(broken[0], home)
