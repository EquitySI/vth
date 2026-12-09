"""``vth examples generate`` and ``examples status`` (Spec 18 section 8).

Every call runs on a temporary home. The two full runs start real ``vth`` children; the others
replace the children with a fake.
"""

import json
import os
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from typer.testing import CliRunner

from vector_trading.cli.main import app, root_command
from vector_trading.cli.runner import Shared, run_in_process
from vector_trading.errors import CancelledError
from vector_trading.examples import book as example_book
from vector_trading.services import examples as service
from vector_trading.services.settings import load_settings

ROOT = Path(__file__).resolve().parents[2]
DEMOS = ["demo_momentum", "demo_reversion", "demo_trend", "demo_blend"]
BOTS = ["demo-researcher", "demo-backtester", "demo-risk"]
LABELS = [
    "copy the demo alphas",
    "download the simulated dataset example_sim",
    "backtest demo_momentum",
    "backtest demo_reversion",
    "backtest demo_trend",
    "backtest demo_blend",
    "compare demo_trend raw and risk-managed",
    "optimize demo_momentum, train and test",
    "optimize demo_reversion, walk-forward",
    "create the department research",
    "create the bot demo-researcher",
    "create the bot demo-backtester",
    "create the bot demo-risk",
    "backtest the example book example_hedged",
    "write the guide EXAMPLES.md",
]
RESULT_FIELDS = [
    "already",
    "started",
    "finished",
    "done",
    "failed",
    "skipped",
    "steps",
    "created",
    "guide",
]


def vth(home: Path, *args: str) -> tuple[int, str]:
    result = CliRunner().invoke(app, [*args, "--home", str(home)])
    return result.exit_code, result.stdout


def data(home: Path, *args: str) -> Any:
    code, out = vth(home, *args, "--json")
    assert code == 0, out
    return json.loads(out)["data"]


def stream(home: Path, *args: str) -> list[dict[str, Any]]:
    code, out = vth(home, "examples", "generate", *args, "--ndjson")
    assert code == 0, out
    return [json.loads(line) for line in out.splitlines() if line.strip()]


def alerts(home: Path) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = data(home, "alerts", "list")["items"]
    return items


@pytest.fixture(scope="module")
def generated(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, list[dict[str, Any]]]:
    home = tmp_path_factory.mktemp("examples")
    return home, stream(home)


def test_the_stream_sends_each_step_and_then_the_result(
    generated: tuple[Path, list[dict[str, Any]]],
) -> None:
    _home, lines = generated
    assert lines[0]["event"] == "start"
    sent = [line for line in lines if line["event"] == "step"]
    assert [(row["index"], row["state"]) for row in sent] == [
        (index, state) for index in range(1, 16) for state in ("running", "ok")
    ]
    for row in sent:
        assert set(row) == {
            "event",
            "schema",
            "index",
            "total",
            "label",
            "state",
            "error",
            "created",
        }
        assert row["schema"] == "vt.examples.step.v1"
        assert row["total"] == 15
        assert row["label"] == LABELS[row["index"] - 1]
        assert row["error"] is None
    assert sent[5]["created"] == {"runs": [lines[-1]["data"]["created"]["runs"][0]]}
    assert lines[-1]["event"] == "result"
    assert lines[-1]["ok"] is True
    assert lines[-1]["schema"] == "vt.examples.generate.v1"


def test_the_result_lists_every_step_and_what_was_made(
    generated: tuple[Path, list[dict[str, Any]]],
) -> None:
    home, lines = generated
    result = lines[-1]["data"]
    assert list(result) == RESULT_FIELDS
    assert result["already"] is False
    assert (result["done"], result["failed"], result["skipped"]) == (15, 0, 0)
    assert [row["label"] for row in result["steps"]] == LABELS
    assert all(row["state"] == "ok" and row["error"] is None for row in result["steps"])
    created = result["created"]
    assert created["alphas"] == DEMOS
    assert created["datasets"] == ["example_sim"]
    assert len(created["runs"]) == 6
    assert len(created["optimizations"]) == 2
    assert created["departments"] == ["research"]
    assert created["bots"] == BOTS
    assert result["guide"] == "EXAMPLES.md"
    assert result["started"] <= result["finished"]
    guide = (home / "EXAMPLES.md").read_text(encoding="utf-8")
    assert "example_sim" in guide
    assert "not all made" not in guide
    assert "FAILED" not in (home / "examples.log").read_text(encoding="utf-8")


def test_the_alphas_runs_and_bots_are_in_the_home(
    generated: tuple[Path, list[dict[str, Any]]],
) -> None:
    home, lines = generated
    for name in DEMOS:
        copied = (home / "alphas" / f"{name}.py").read_bytes()
        assert copied == (ROOT / "alphas" / f"{name}.py").read_bytes()
    rows = data(home, "runs", "list")["items"]
    assert sorted(row["kind"] for row in rows) == (
        ["backtest"] * 5 + ["compare"] + ["optimization"] * 2
    )
    made = lines[-1]["data"]["created"]
    assert {row["id"] for row in rows} == {*made["runs"], *made["optimizations"]}
    listed = json.dumps(data(home, "bots", "list"))
    assert all(bot in listed for bot in BOTS)


def test_no_run_alert_and_one_examples_alert(
    generated: tuple[Path, list[dict[str, Any]]],
) -> None:
    home, _lines = generated
    [alert] = alerts(home)
    assert alert["kind"] == "examples_done"
    assert alert["severity"] == "info"
    assert (alert["ref"], alert["link"]) == ("examples", "/")
    assert alert["subject"] == "Examples ready"
    assert alert["message"] == "15 of 15 steps done."
    assert alert["details"] == {"done": 15, "failed": 0, "skipped": 0}
    assert "VT_EXAMPLES_RUN" not in os.environ


def test_status_then_a_second_call_and_force(
    generated: tuple[Path, list[dict[str, Any]]],
) -> None:
    home, lines = generated
    first = lines[-1]["data"]
    assert data(home, "examples", "status") == {
        "generated": True,
        "at": first["finished"],
        "done": 15,
        "failed": 0,
        "running": False,
        "guide": "EXAMPLES.md",
    }
    log = (home / "examples.log").read_text(encoding="utf-8")

    again = stream(home)
    assert [line["event"] for line in again] == ["start", "result"]
    assert again[-1]["data"] == {**first, "already": True}
    assert (home / "examples.log").read_text(encoding="utf-8") == log
    assert [alert["count"] for alert in alerts(home)] == [1]

    forced = stream(home, "--force")[-1]["data"]
    assert forced["already"] is False
    assert (forced["done"], forced["failed"], forced["skipped"]) == (15, 0, 0)
    assert forced["created"] == first["created"]  # the stored runs are reused
    assert len(data(home, "runs", "list")["items"]) == 8
    [alert] = alerts(home)
    assert (alert["kind"], alert["count"]) == ("examples_done", 2)


def test_a_failing_step_is_listed_and_the_rest_run(tmp_path: Path) -> None:
    (tmp_path / "alphas").mkdir()
    mine = tmp_path / "alphas" / "demo_trend.py"
    mine.write_text("raise RuntimeError('mine')\n", encoding="utf-8")

    code, out = vth(tmp_path, "examples", "generate")

    assert code == 0, out
    assert mine.read_text(encoding="utf-8") == "raise RuntimeError('mine')\n"
    assert "13 of 15 steps done." in out
    result = data(tmp_path, "examples", "generate")
    failed = [row for row in result["steps"] if row["state"] == "failed"]
    assert [row["label"] for row in failed] == [
        "backtest demo_trend",
        "compare demo_trend raw and risk-managed",
    ]
    assert all(row["error"]["code"] and row["error"]["message"] for row in failed)
    assert (result["done"], result["failed"], result["skipped"]) == (13, 2, 0)
    assert result["created"]["bots"] == BOTS
    [alert] = alerts(tmp_path)
    assert alert["severity"] == "warning"
    assert alert["subject"] == "Examples ready, 2 steps failed"
    assert alert["message"].startswith("13 of 15 steps done; failed: backtest demo_trend (")
    assert str(tmp_path) not in alert["message"]
    assert "FAILED   backtest demo_trend" in (tmp_path / "examples.log").read_text("utf-8")
    assert "not all made" in (tmp_path / "EXAMPLES.md").read_text("utf-8")


# -- with the children replaced ---------------------------------------------------------------


def envelope(code: str, message: str) -> service.Outcome:
    error = {"code": code, "message": message, "details": {}}
    return service.Outcome(1, json.dumps({"ok": False, "error": error}), "")


def fake_children(
    monkeypatch: pytest.MonkeyPatch,
    answer: Callable[[Sequence[str]], service.Outcome | None] = lambda args: None,
) -> list[list[str]]:
    """Replaces the child processes; a command ``answer`` says nothing about succeeds."""
    calls: list[list[str]] = []

    def spawner(_settings: Any, _cancel: Any) -> service.Spawn:
        def spawn(args: Sequence[str]) -> service.Outcome:
            calls.append(list(args))
            chosen = answer(args)
            if chosen is not None:
                return chosen
            body = {"ok": True, "data": {"run_id": f"r_{len(calls):08d}"}}
            return service.Outcome(0, json.dumps(body), "")

        return spawn

    monkeypatch.setattr(service, "_spawner", spawner)
    return calls


def test_a_step_whose_input_failed_is_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def answer(args: Sequence[str]) -> service.Outcome | None:
        if args[0] == "data":
            return service.Outcome(5, "", "boom\n")
        if args[0] == "departments":
            return envelope("DEPARTMENT_EXISTS", "department 'research' exists")
        if args[:3] == ("bots", "create", "demo-backtester"):
            return envelope("BOT_INVALID", "no bot template 'backtester'")
        if args[:3] == ("bots", "create", "demo-risk"):
            return envelope("BOT_EXISTS", "bot 'demo-risk' exists")
        return None

    calls = fake_children(monkeypatch, answer)

    result = data(tmp_path, "examples", "generate")

    states = [row["state"] for row in result["steps"]]
    assert states == ["ok", "failed", *["skipped"] * 7, "ok", "ok", "failed", "ok", "skipped", "ok"]
    assert (result["done"], result["failed"], result["skipped"]) == (5, 2, 8)
    assert result["steps"][1]["error"] == {"code": "INTERNAL", "message": "boom"}
    assert result["steps"][2]["error"] is None
    assert result["created"]["datasets"] == []
    assert result["created"]["departments"] == ["research"]
    assert result["created"]["bots"] == ["demo-researcher", "demo-risk"]
    assert [call[0] for call in calls] == ["data", "departments", "bots", "bots", "bots"]
    assert all(call[-2:] == ["--json", "--quiet"] for call in calls)
    [alert] = alerts(tmp_path)
    assert alert["details"] == {"done": 5, "failed": 2, "skipped": 8}


def test_the_steps_are_the_commands_of_the_spec(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = fake_children(monkeypatch)

    data(tmp_path, "examples", "generate")

    assert [call[0] for call in calls] == [
        "data",
        *["backtest"] * 4,
        "compare",
        *["optimize"] * 2,
        "departments",
        *["bots"] * 3,
        "backtest",
    ]
    book = calls[-1]
    assert book[:2] == ["backtest", "--book-json"]
    assert json.loads(book[2]) == example_book.book_mapping()
    words = {word for call in calls for word in call}
    assert "synthetic" in words
    # Bots are created, never started; no step opens a chat or sets a schedule.
    assert not {"chat", "send", "run", "schedules"} & words
    assert all(call[1] == "create" for call in calls if call[0] == "bots")


def test_a_second_call_while_one_runs_is_busy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = fake_children(monkeypatch)
    with service.home_lock(tmp_path):
        code, out = vth(tmp_path, "examples", "generate", "--json")
        assert code == 1
        assert json.loads(out)["error"]["code"] == "EXAMPLES_BUSY"
        assert data(tmp_path, "examples", "status")["running"] is True
    assert calls == []
    assert not (tmp_path / ".examples-seeded").exists()
    assert data(tmp_path, "examples", "status") == {
        "generated": False,
        "at": None,
        "done": 0,
        "failed": 0,
        "running": False,
        "guide": None,
    }


def test_the_lock_leaves_the_permissions_of_the_home(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    home.chmod(0o755)
    before = home.stat().st_mode
    with service.home_lock(home):
        pass
    assert home.stat().st_mode == before


def test_a_home_that_cannot_be_written_does_not_start(tmp_path: Path) -> None:
    taken = tmp_path / "a-file"
    taken.write_text("not a folder\n", encoding="utf-8")

    code, out = vth(taken, "examples", "generate", "--json")

    assert code == 1
    assert json.loads(out)["error"]["code"] == "CONFIG_ERROR"
    assert "not writable" in json.loads(out)["error"]["message"]


def test_a_cancelled_run_leaves_no_marker_and_no_alert(tmp_path: Path) -> None:
    class Token:
        cancelled = False

    token = Token()
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()

    def spawn(_args: Sequence[str]) -> service.Outcome:
        token.cancelled = True
        return service.Outcome(4, "", "cancelled\n")

    with pytest.raises(CancelledError):
        service.generate(settings, None, cancel=token, spawn=spawn)

    assert not (tmp_path / ".examples-seeded").exists()
    assert alerts(tmp_path) == []
    assert data(tmp_path, "examples", "status")["generated"] is False


def test_cancelling_stops_the_running_child(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Token:
        cancelled = True

    sleeper = [sys.executable, "-c", "import time; time.sleep(120)"]
    monkeypatch.setattr(service, "child_argv", lambda args: sleeper)
    spawn = service._spawner(load_settings({"VT_HOME": str(tmp_path)}), Token())
    started = time.monotonic()

    with pytest.raises(CancelledError):
        spawn(("version",))

    assert time.monotonic() - started < 60


def test_a_child_gets_the_folders_and_the_quiet_flag(tmp_path: Path) -> None:
    settings = load_settings({"VT_HOME": str(tmp_path), "VT_DATA_DIR": str(tmp_path / "elsewhere")})
    env = service.child_env(settings)
    assert env["VT_EXAMPLES_RUN"] == "1"
    assert env["VT_HOME"] == str(tmp_path)
    assert env["VT_DATA_DIR"] == str(tmp_path / "elsewhere")
    assert service.child_argv(["version"])[-1] == "version"


def test_a_frozen_executable_is_its_own_vth(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert service.child_argv(["version"]) == [sys.executable, "version"]


def test_a_marker_of_the_old_container_script_counts_as_generated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = fake_children(monkeypatch)
    (tmp_path / ".examples-seeded").write_text("2026-12-01T08:00:00+00:00\n", encoding="utf-8")

    status = data(tmp_path, "examples", "status")
    result = data(tmp_path, "examples", "generate")

    assert (status["generated"], status["at"]) == (True, "2026-12-01T08:00:00Z")
    assert result["already"] is True
    assert result["steps"] == []
    assert calls == []
    assert alerts(tmp_path) == []


def test_the_gateway_runs_both(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_children(monkeypatch)
    shared = Shared(settings=load_settings({"VT_HOME": str(tmp_path)}).ensure())
    seen: list[dict[str, Any]] = []

    done = run_in_process(root_command(), ["examples", "generate"], shared=shared, emit=seen.append)
    status = run_in_process(root_command(), ["examples", "status"], shared=shared)

    assert done["ok"] is True
    assert done["data"]["done"] == 15
    assert [event["event"] for event in seen].count("step") == 30
    assert status["data"]["generated"] is True


# -- the example book (Spec 18 section 8.2, step 14) -------------------------------------------


def test_the_example_book_has_its_profiles_data_and_file_and_one_run(
    generated: tuple[Path, list[dict[str, Any]]],
) -> None:
    home, lines = generated
    stock = data(home, "profiles", "show", example_book.STOCK_PROFILE)
    future = data(home, "profiles", "show", example_book.FUTURE_PROFILE)
    assert (stock["kind"], future["kind"]) == ("stock", "future")
    assert (home / "example_book.yaml").read_text("utf-8") == example_book.BOOK_YAML
    assert example_book.FUTURES_DATASET in json.dumps(data(home, "data", "list"))
    frame = pl.read_parquet(home / "data" / f"{example_book.FUTURES_DATASET}.parquet")
    assert frame["contract"].n_unique() > 40  # a contract each month of four years
    [book_run] = [
        row
        for row in data(home, "runs", "list")["items"]
        if row["book"] == {"name": example_book.BOOK_NAME, "legs": 2}
    ]
    assert book_run["id"] in lines[-1]["data"]["created"]["runs"]
    shown = data(home, "runs", "show", book_run["id"])
    stocks, hedge = shown["book"]["legs"]
    assert (stocks["kind"], hedge["kind"]) == ("stock", "future")
    assert any(event["kind"] == "ROLL" for event in hedge["events"])
    assert any(event["kind"] == "ROLL" for event in shown["run"]["events"])
    assert shown["book"]["common_days"] > 500
    series = data(home, "runs", "series", book_run["id"], "--leg", "hedge")
    assert len(series["equity"]) > 500


def test_the_example_book_step_keeps_the_files_a_person_changed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    service.prepare_book(settings)
    mine = settings.profiles_dir / f"{example_book.STOCK_PROFILE}.yaml"
    mine.write_text("# mine\n" + mine.read_text("utf-8"), encoding="utf-8")
    book = tmp_path / "example_book.yaml"
    book.write_text("# mine\n", encoding="utf-8")
    before = (settings.data_dir / f"{example_book.FUTURES_DATASET}.parquet").read_bytes()

    service.prepare_book(settings)

    assert mine.read_text("utf-8").startswith("# mine")
    assert book.read_text("utf-8") == "# mine\n"
    assert (settings.data_dir / f"{example_book.FUTURES_DATASET}.parquet").read_bytes() == before
