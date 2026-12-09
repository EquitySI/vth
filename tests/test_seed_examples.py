"""``docker/seed_examples.py``: the first start of the server calls ``vth examples generate``."""

from __future__ import annotations

import json
import os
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
    command = [sys.executable, str(SCRIPT), "--home", str(home)]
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


def fake_vth(folder: Path, body: str, code: int = 0) -> tuple[str, Path]:
    """A ``vth`` that writes down its arguments, prints ``body`` and ends with ``code``."""
    calls = folder / "calls"
    answer = folder / "answer.json"
    answer.write_text(body, encoding="utf-8")
    script = folder / "fake-vth"
    script.write_text(
        f'#!/bin/sh\necho "$@" >> "{calls}"\ncat "{answer}"\nexit {code}\n', encoding="utf-8"
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return str(script), calls


def result(*states: str, already: bool = False) -> str:
    steps = [
        {"index": index, "label": f"step {index}", "state": state, "error": None}
        for index, state in enumerate(states, start=1)
    ]
    data = {"already": already, "done": states.count("ok"), "steps": steps}
    return json.dumps({"ok": True, "schema": "vt.examples.generate.v1", "data": data})


@pytest.fixture(scope="module")
def seeded(tmp_path_factory: pytest.TempPathFactory) -> Path:
    home = tmp_path_factory.mktemp("home")
    done = seed(home)
    assert done.returncode == 0, done.stderr
    assert "examples: 15 of 15 steps done" in done.stdout
    return home


def test_the_first_start_builds_the_example(seeded: Path) -> None:
    for name in DEMOS:
        assert (seeded / "alphas" / f"{name}.py").is_file()
    assert (seeded / ".examples-seeded").is_file()
    guide = (seeded / "EXAMPLES.md").read_text(encoding="utf-8")
    assert "example_sim" in guide
    assert "not all made" not in guide
    assert "FAILED" not in (seeded / "examples.log").read_text(encoding="utf-8")
    datasets = vth(seeded, "data", "list")["data"]
    assert "example_sim" in json.dumps(datasets)


def test_the_runs_and_optimizations_are_stored(seeded: Path) -> None:
    data = vth(seeded, "runs", "list")["data"]
    rows = data["items"]  # type: ignore[index]
    kinds = sorted(row["kind"] for row in rows)
    assert kinds == ["backtest"] * 5 + ["compare"] + ["optimization"] * 2
    assert {row["alpha"] for row in rows} == {*DEMOS, "example_hedged"}  # the book run is named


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


def test_it_calls_the_command_once_and_the_marker_stops_the_next_start(tmp_path: Path) -> None:
    command, calls = fake_vth(tmp_path, result("ok", "ok"))
    home = tmp_path / "home"

    first = seed(home, "--vth", command)
    assert first.returncode == 0, first.stderr
    assert "examples: 2 of 2 steps done" in first.stdout
    (home / ".examples-seeded").write_text("{}\n", encoding="utf-8")  # what the command writes
    assert seed(home, "--vth", command).stdout == ""
    seed(home, "--vth", command, "--force")

    said = calls.read_text(encoding="utf-8").splitlines()
    assert said == [
        f"examples generate --home {home} --json --quiet",
        f"examples generate --home {home} --json --quiet --force",
    ]


def test_it_can_be_turned_off(tmp_path: Path) -> None:
    done = seed(tmp_path, VT_EXAMPLES="0")
    assert done.returncode == 0
    assert list(tmp_path.iterdir()) == []


def test_it_never_overwrites_an_alpha_of_the_home(tmp_path: Path) -> None:
    (tmp_path / "alphas").mkdir()
    mine = tmp_path / "alphas" / "demo_trend.py"
    mine.write_text("# mine\n", encoding="utf-8")
    done = seed(tmp_path)
    assert done.returncode == 0, done.stderr
    assert mine.read_text(encoding="utf-8") == "# mine\n"
    assert (tmp_path / "alphas" / "demo_momentum.py").is_file()
    # A failed step is logged and the rest still runs.
    assert "examples: FAILED backtest demo_trend" in done.stderr
    log = (tmp_path / "examples.log").read_text(encoding="utf-8")
    assert "FAILED   backtest demo_trend" in log
    assert "ok       create the bot demo-risk" in log


def test_a_command_that_cannot_start_is_logged_and_tried_again(tmp_path: Path) -> None:
    error = {"code": "EXAMPLES_BUSY", "message": "Examples are being generated already."}
    command, calls = fake_vth(tmp_path, json.dumps({"ok": False, "error": error}), code=1)
    home = tmp_path / "home"

    done = seed(home, "--vth", command)
    seed(home, "--vth", command)

    assert done.returncode == 1
    assert "EXAMPLES_BUSY" in done.stderr
    assert "EXAMPLES_BUSY" in (home / "examples.log").read_text(encoding="utf-8")
    assert not (home / ".examples-seeded").exists()
    assert len(calls.read_text(encoding="utf-8").splitlines()) == 2
