"""``docker/seed_examples.py``: the example a first start builds in the home of the server."""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "docker" / "seed_examples.py"
DEMOS = ["demo_momentum", "demo_reversion", "demo_trend", "demo_blend"]


VTH = f"{sys.executable} -c 'from vector_trading.cli.main import main; main()'"


def seed(home: Path, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
    base = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
    command = [
        sys.executable,
        str(SCRIPT),
        "--home",
        str(home),
        "--seed-alphas",
        str(ROOT / "alphas"),
    ]
    if "--vth" not in args:
        command += ["--vth", VTH]
    return subprocess.run(
        [*command, *args],
        env={**base, **env},
        capture_output=True,
        text=True,
        check=False,
    )


def vth(home: Path, *args: str) -> dict[str, object]:
    done = subprocess.run(
        [
            sys.executable,
            "-c",
            "from vector_trading.cli.main import main; main()",
            *args,
            "--home",
            str(home),
            "--json",
            "--quiet",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.fixture(scope="module")
def seeded(tmp_path_factory: pytest.TempPathFactory) -> Path:
    home = tmp_path_factory.mktemp("home")
    done = seed(home)
    assert done.returncode == 0, done.stderr
    return home


def test_the_first_start_builds_the_example(seeded: Path) -> None:
    for name in DEMOS:
        assert (seeded / "alphas" / f"{name}.py").is_file()
    assert (seeded / ".examples-seeded").is_file()
    guide = (seeded / "EXAMPLES.md").read_text(encoding="utf-8")
    assert "example_sim" in guide
    assert "this step failed" not in guide
    assert "FAILED" not in (seeded / "examples.log").read_text(encoding="utf-8")
    datasets = vth(seeded, "data", "list")["data"]
    assert "example_sim" in json.dumps(datasets)


def test_the_runs_and_optimizations_are_stored(seeded: Path) -> None:
    data = vth(seeded, "runs", "list")["data"]
    rows = data["items"]  # type: ignore[index]
    kinds = sorted(row["kind"] for row in rows)
    assert kinds == ["backtest"] * 4 + ["compare"] + ["optimization"] * 2
    assert {row["alpha"] for row in rows} == set(DEMOS)


def test_the_bots_and_their_department_exist(seeded: Path) -> None:
    bots = json.dumps(vth(seeded, "bots", "list")["data"])
    for bot in ("demo-researcher", "demo-backtester", "demo-risk"):
        assert bot in bots
    assert "research" in json.dumps(vth(seeded, "departments", "list")["data"])


def test_a_second_start_changes_nothing(seeded: Path) -> None:
    before = (seeded / "examples.log").read_text(encoding="utf-8")
    done = seed(seeded)
    assert done.returncode == 0
    assert done.stdout == ""
    assert (seeded / "examples.log").read_text(encoding="utf-8") == before


def test_it_can_be_turned_off(tmp_path: Path) -> None:
    done = seed(tmp_path, VT_EXAMPLES="0")
    assert done.returncode == 0
    assert list(tmp_path.iterdir()) == []


def test_it_never_overwrites_an_alpha_of_the_home(tmp_path: Path) -> None:
    (tmp_path / "alphas").mkdir()
    mine = tmp_path / "alphas" / "demo_trend.py"
    mine.write_text("# mine\n", encoding="utf-8")
    seed(tmp_path, "--vth", "false")  # the commands all fail; only the copy matters here
    assert mine.read_text(encoding="utf-8") == "# mine\n"
    assert (tmp_path / "alphas" / "demo_momentum.py").is_file()


def test_a_failed_step_is_logged_and_the_rest_still_runs(tmp_path: Path) -> None:
    fake = tmp_path / "fake-vth"
    fake.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = "data" ]; then echo "boom" >&2; exit 5; fi\n'
        f'exec {sys.executable} -c "from vector_trading.cli.main import main; main()" "$@"\n',
        encoding="utf-8",
    )
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    home = tmp_path / "home"
    done = seed(home, "--vth", str(fake))
    assert done.returncode == 0
    log = (home / "examples.log").read_text(encoding="utf-8")
    assert "FAILED   download the simulated dataset" in log
    assert "boom" in log
    assert "ok       create the bot demo-risk" in log
    assert "this step failed" in (home / "EXAMPLES.md").read_text(encoding="utf-8")
    assert "FAILED" in done.stderr
    shutil.rmtree(home / "data", ignore_errors=True)
