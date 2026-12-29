"""``vth examples generate``, ``status``, ``list``, ``setup`` and ``undo`` (Spec 18 section 8).

Every call runs on a temporary home. The full runs start real ``vth`` children; the others
replace the children with a fake.
"""

import json
import os
import shutil
import sys
import time
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from python.venue_double import CLASSES, serve
from starlette.testclient import TestClient
from typer.testing import CliRunner

from vector_trading.cli.main import app, root_command
from vector_trading.cli.runner import Shared, run_in_process
from vector_trading.connectors.models import SECRET_MASK
from vector_trading.errors import CancelledError
from vector_trading.examples import book as example_book
from vector_trading.server.app import create_app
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
    status = data(home, "examples", "status")
    assert status.pop("fund")["phase"] == "not_set_up"
    assert status == {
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
        def spawn(args: Sequence[str], text: str | None = None) -> service.Outcome:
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


def test_the_example_profile_is_in_the_home_before_a_step_reads_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copied = tmp_path / "profiles" / f"{example_book.PERP_PROFILE}.yaml"
    seen: list[bool] = []

    def answer(args: Sequence[str]) -> None:
        if example_book.PERP_PROFILE in args:
            seen.append(copied.is_file())

    calls = fake_children(monkeypatch, answer)
    data(tmp_path, "examples", "generate")

    assert len(seen) == 7 and all(seen)  # four backtests, the comparison and two optimizations
    assert copied.read_text("utf-8") == example_book.PROFILES[example_book.PERP_PROFILE]
    named = {call[call.index("-p") + 1] for call in calls if "-p" in call}
    assert named == {example_book.PERP_PROFILE}

    copied.write_text("# mine\n" + copied.read_text("utf-8"), encoding="utf-8")
    data(tmp_path, "examples", "generate", "--force")
    assert copied.read_text("utf-8").startswith("# mine")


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
    status = data(tmp_path, "examples", "status")
    assert status.pop("fund")["phase"] == "not_set_up"
    assert status == {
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


# -- the example fund (Spec 18 sections 8.6 to 8.9) --------------------------------------------


def events(home: Path, *args: str) -> list[dict[str, Any]]:
    code, out = vth(home, *args, "--ndjson")
    assert code == 0, out
    return [json.loads(line) for line in out.splitlines() if line.strip()]


def files(home: Path) -> set[str]:
    return {str(path.relative_to(home)) for path in home.rglob("*") if path.is_file()}


def with_plugins(patch: pytest.MonkeyPatch) -> None:
    """The plugins of the two venue accounts of the example are installed."""
    serve(patch, CLASSES["binance-demo"], CLASSES["dnse-sandbox"])


@pytest.fixture(scope="module")
def fund(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[Path, list[dict[str, Any]]]]:
    """A home whose example fund was set up by real child processes, without credentials."""
    with pytest.MonkeyPatch.context() as patch:
        for name in [*os.environ]:
            if name.startswith("VT_CONNECTORS") or name == "VT_DEMO_ONLY":
                patch.delenv(name)
        with_plugins(patch)
        home = tmp_path_factory.mktemp("fund") / "home"
        yield home, events(home, "examples", "setup")


def test_a_setup_returns_twelve_bots_in_five_departments_and_fifteen_steps(
    fund: tuple[Path, list[dict[str, Any]]],
) -> None:
    home, lines = fund
    assert lines[-1]["schema"] == "vt.examples.setup.v1"
    result = lines[-1]["data"]
    assert result["phase"] == "set_up"
    assert len(result["steps"]) == result["done"] == result["total"] == 15
    assert len(result["created"]["bots"]) == 12
    assert len(result["created"]["departments"]) == 5
    assert (len(result["created"]["runs"]), len(result["created"]["optimizations"])) == (6, 2)

    bots = {row["id"]: row for row in data(home, "bots", "list")["items"]}
    assert set(result["created"]["bots"]) == set(bots) - {"father"}
    assert not {"compliance", "execution-trader"} & set(bots)
    departments = {row["id"]: row for row in data(home, "departments", "list")["items"]}
    assert departments["investment"]["head"] == "demo-cio"
    schedules = data(home, "bots", "schedules", "list")["items"]
    assert sorted(row["id"] for row in schedules) == sorted(result["created"]["schedules"])
    assert all(row["enabled"] is False for row in schedules)
    [account] = data(home, "connectors", "accounts")["accounts"]
    assert (account["key"], account["environment"], account["live_enabled"]) == (
        "fake:demo",
        "SANDBOX",
        False,
    )


def test_the_stream_of_a_setup_carries_the_job_the_step_and_its_items(
    fund: tuple[Path, list[dict[str, Any]]],
) -> None:
    home, lines = fund
    sent = [line for line in lines if line["event"] == "step"]
    job = lines[-1]["data"]["job"]
    assert {row["schema"] for row in sent} == {"vt.examples.fund_step.v1"}
    assert {row["job_id"] for row in sent} == {job["id"]}
    last = {row["step"]["index"]: row["step"] for row in sent}
    assert [last[index] for index in range(1, 16)] == lines[-1]["data"]["steps"]
    told = {(item["kind"], item["id"]): item for row in sent for item in row["items"]}
    assert len(told) == 38  # every item but the two agents that are not available
    percents = [line["percent"] for line in lines if line["event"] == "progress"]
    assert percents == sorted(percents)
    assert percents[-1] == 99.9  # the most a progress line says: the result is the end
    found = data(home, "jobs", "show", job["id"])
    assert (found["command"], found["state"]) == ("examples setup", "succeeded")
    status = data(home, "examples", "status")
    assert status["generated"] is False
    assert status["fund"] == lines[-1]["data"]


def test_an_undo_returns_the_home_to_its_state_before(
    fund: tuple[Path, list[dict[str, Any]]], tmp_path: Path
) -> None:
    before = tmp_path / "before"
    data(before, "bots", "list")
    data(before, "connectors", "accounts")
    data(before, "jobs", "list")
    home = tmp_path / "home"
    shutil.copytree(fund[0], home)

    result = data(home, "examples", "undo")

    assert result["phase"] == "undone"
    assert [step["state"] for step in result["steps"]] == ["done"] * 15
    assert result["created"] == {kind: [] for kind in result["created"]}
    assert [row["id"] for row in data(home, "bots", "list")["items"]] == ["father"]
    assert data(home, "departments", "list")["items"] == []
    assert data(home, "bots", "schedules", "list")["items"] == []
    assert data(home, "connectors", "accounts")["accounts"] == []
    assert data(home, "runs", "list")["items"] == []
    # What no command removes: the record, the bars every download leaves in the shared store,
    # the audit log and the empty list of departments, the key of the connector store, the
    # empty lock file of the removed account, and the databases with their logs.
    left = {
        name
        for name in files(home) - files(before)
        if not name.startswith(("data/store/", "data/.lock/")) and "sqlite" not in name
    }
    assert left <= {
        ".examples-fund.json",
        ".examples.lock",
        "bots/audit.log",
        "bots/departments.json",
        "connectors/key",
        "connectors/locks/fake-demo.lock",
        "data/.dataset-v2.json",
    }


def test_an_undo_leaves_the_agents_and_the_schedule_a_person_changed(
    fund: tuple[Path, list[dict[str, Any]]], tmp_path: Path
) -> None:
    home = tmp_path / "home"
    shutil.copytree(fund[0], home)
    data(home, "bots", "move", "demo-analyst", "--department", "risk")
    data(home, "bots", "edit", "demo-pm", "--name", "My PM")
    data(home, "bots", "schedules", "edit", "demo-cio", "morning-brief", "--cron", "30 7 * * *")

    code, text = vth(home, "examples", "undo")

    assert code == 0
    changed = "changed since the setup; left as it is"
    for name in ("demo-analyst", "demo-pm", "morning-brief"):
        assert f"{name}: {changed}" in text
    assert "demo-cio: still has schedules: morning-brief" in text
    bots = {row["id"]: row for row in data(home, "bots", "list")["items"]}
    assert set(bots) == {"father", "demo-analyst", "demo-cio", "demo-pm"}
    assert (bots["demo-pm"]["name"], bots["demo-analyst"]["department"]) == ("My PM", "risk")
    [schedule] = data(home, "bots", "schedules", "list")["items"]
    assert (schedule["id"], schedule["trigger"]["cron"]) == ("morning-brief", "30 7 * * *")
    departments = data(home, "departments", "list")["items"]
    assert [row["id"] for row in departments] == ["investment", "risk"]


def test_the_list_shows_the_credentials_masked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with_plugins(monkeypatch)
    dummy = "dummy-value-for-a-test"
    monkeypatch.setenv("VT_CONNECTORS_BINANCE_DEMO_API_KEY", dummy)
    monkeypatch.delenv("VT_CONNECTORS_BINANCE_DEMO_API_SECRET", raising=False)
    code, out = vth(tmp_path, "examples", "list", "--json")
    assert code == 0
    assert dummy not in out
    answer = json.loads(out)
    assert answer["schema"] == "vt.examples.manifest.v1"
    fields = answer["data"]["accounts"][1]["fields"]
    assert [(field["name"], field["set"]) for field in fields] == [
        ("api_key", True),
        ("api_secret", False),
    ]
    assert {field["value"] for field in fields} == {SECRET_MASK}
    assert len(answer["data"]["steps"]) == len(answer["data"]["undo_steps"]) == 15

    code, text = vth(tmp_path, "examples", "list")
    assert code == 0
    assert dummy not in text
    assert "api_key set, api_secret not set" in text
    assert "vth connectors add binance-demo --account demo" in text


def test_the_binance_account_of_a_setup_is_the_demo_trading_one(
    fund: tuple[Path, list[dict[str, Any]]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The command it gives the person adds it in demo-only mode; it is never enabled."""
    home, lines = fund
    told = [item["id"] for line in lines if line["event"] == "step" for item in line["items"]]
    assert "binance-demo:demo" in told
    assert not [name for name in told if name.startswith("binance-sandbox")]
    guide = (home / "EXAMPLES.md").read_text(encoding="utf-8")
    assert "vth connectors add binance-demo --account demo" in guide

    with_plugins(monkeypatch)
    monkeypatch.setenv("VT_DEMO_ONLY", "1")
    added = tmp_path / "home"
    row = data(added, "examples", "list")["accounts"][1]
    assert row["command"] == "vth connectors add binance-demo --account demo"
    command = [*row["command"].split()[1:], "--fields-file", "-", "--home", str(added)]
    keys = json.dumps({"api_key": "fake-key-0001", "api_secret": "fake-secret-0001"})
    assert CliRunner().invoke(app, command, input=keys).exit_code == 0
    [account] = data(added, "connectors", "accounts")["accounts"]
    assert (account["key"], account["environment"], account["live_enabled"]) == (
        "binance-demo:demo",
        "SANDBOX",
        False,
    )


def test_the_text_of_a_setup_names_what_failed_and_what_waits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in [*os.environ]:
        if name.startswith("VT_CONNECTORS"):
            monkeypatch.delenv(name)
    with_plugins(monkeypatch)
    calls = fake_children(monkeypatch, lambda args: envelope("DATA_ERROR", "no disk space"))
    code, text = vth(tmp_path, "examples", "setup")
    assert code == 0
    assert text.startswith("partial: 15 of 15 steps ended (job jb_")
    assert "no disk space" in text
    assert "dnse-sandbox:demo: credentials not set on this PC" in text
    # What needs a failed item is not tried: no run, agent or schedule.
    assert {tuple(call[:2]) for call in calls} == {
        ("data", "download"),
        ("departments", "create"),
        ("connectors", "add"),
    }
    [alert] = alerts(tmp_path)
    assert alert["kind"] == "examples_done"


def test_a_setup_while_a_generate_runs_is_busy(tmp_path: Path) -> None:
    with service.home_lock(tmp_path):
        for word in ("setup", "undo"):
            code, out = vth(tmp_path, "examples", word, "--json")
            assert code == 1
            assert json.loads(out)["error"]["code"] == "EXAMPLES_BUSY"
        assert data(tmp_path, "examples", "status")["fund"]["busy"] is True
    assert data(tmp_path, "examples", "status")["fund"]["phase"] == "not_set_up"


def test_a_gateway_stream_runs_as_the_job_the_gateway_opened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_children(monkeypatch, lambda args: envelope("DATA_ERROR", "not in this test"))
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    with TestClient(create_app(settings, web_dist=tmp_path / "none")) as client:
        answer = client.post("/api/v1/cli/stream", json={"argv": ["examples", "setup"]})
        assert answer.status_code == 200, answer.text
        sent = [json.loads(line) for line in answer.text.splitlines() if line.strip()]
        jobs = client.post("/api/v1/cli", json={"argv": ["jobs", "list"]}).json()["data"]["items"]
    [job] = [row for row in jobs if row["command"] == "examples setup"]
    told = {event["job_id"] for event in sent if event.get("event") == "step"}
    assert told == {job["id"]}
    assert job["state"] == "succeeded"
