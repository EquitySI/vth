"""The example fund's setup and undo over a temporary home (Spec 18 sections 8.6 to 8.9).

The commands run for real, in this process: only the child process is replaced.
"""

import fcntl
import json
import os
import shutil
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from vector_trading.cli.main import app
from vector_trading.errors import CancelledError
from vector_trading.host import registry
from vector_trading.services import examples, examples_fund, examples_state
from vector_trading.services import examples_manifest as manifests
from vector_trading.services.job_registry import JobRegistry
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.store import Store

#: Made-up values: what a test must never find in an answer or in a file of the record.
DUMMY = "dummy-value-for-a-test"
CREDENTIALS = {
    "VT_CONNECTORS_BINANCE_SANDBOX_API_KEY": DUMMY,
    "VT_CONNECTORS_BINANCE_SANDBOX_API_SECRET": DUMMY,
}


class Token:
    """A cancel token that a test sets."""

    def __init__(self) -> None:
        self.cancelled = False


def quick(args: Sequence[str]) -> list[str]:
    """The same optimization over two values: the grids of the manifest run in the CLI's test."""
    if args[0] != "optimize":
        return list(args)
    name, values = args[args.index("-g") + 1].split("=")
    small = json.dumps(json.loads(values)[:2])
    return [*args[:7], "-g", f"{name}={small}", "-j", "1", *args[-2:]]


def no_runs(args: Sequence[str]) -> examples.Outcome | None:
    """Every backtest, comparison and optimization fails: for a test that is not about them."""
    if args[0] not in manifests.RUN_COMMANDS:
        return None
    error = {"code": "DATA_ERROR", "message": "not in this test"}
    return examples.Outcome(1, json.dumps({"ok": False, "error": error}), "")


class Home:
    """A temporary home, its settings and the commands its jobs ran."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.settings: Settings = load_settings({"VT_HOME": str(root)}).ensure()
        self.commands: list[list[str]] = []
        self.events: list[dict[str, Any]] = []
        self.answer: Callable[[Sequence[str]], examples.Outcome | None] = lambda args: None

    def vth(self, *args: str, text: str | None = None) -> examples.Outcome:
        registry.clear()  # a new process knows no alpha of another home
        result = CliRunner().invoke(app, [*args, "--home", str(self.root)], input=text)
        return examples.Outcome(result.exit_code, result.stdout, result.stderr)

    def data(self, *args: str) -> Any:
        outcome = self.vth(*args, "--json")
        assert outcome.exit_code == 0, outcome.stdout
        return json.loads(outcome.stdout)["data"]

    def spawn(self, args: Sequence[str], text: str | None = None) -> examples.Outcome:
        self.commands.append(list(args))
        chosen = self.answer(args)
        if chosen is not None:
            return chosen
        with pytest.MonkeyPatch.context() as patch:
            patch.setenv("VT_EXAMPLES_RUN", "1")
            return self.vth(*quick(args), text=text)

    def job(self, kind: str, **options: Any) -> dict[str, Any]:
        self.commands.clear()
        self.events.clear()
        options.setdefault("on_event", self.events.append)
        result: dict[str, Any] = getattr(examples_fund, kind)(
            self.settings,
            Store(self.settings.db_path),
            env=os.environ,
            spawn=self.spawn,
            **options,
        )
        return result

    def has(self) -> dict[str, list[str]]:
        """What the commands of the program say this home holds."""
        accounts = self.data("connectors", "accounts")["accounts"]
        return {
            "alphas": sorted(path.name for path in self.settings.alphas_dir.glob("*.py")),
            "datasets": sorted(path.name for path in self.settings.data_dir.glob("*.parquet")),
            "runs": sorted(row["id"] for row in self.data("runs", "list")["items"]),
            "departments": sorted(r["id"] for r in self.data("departments", "list")["items"]),
            # The chief of staff is there from the first command about agents.
            "bots": sorted(
                row["id"] for row in self.data("bots", "list")["items"] if row["id"] != "father"
            ),
            "accounts": sorted(row["key"] for row in accounts),
            "files": sorted(p.name for p in self.root.iterdir() if p.is_file()),
        }


def item(result: dict[str, Any], kind: str, name: str) -> dict[str, Any]:
    found: dict[str, Any] = next(
        row for row in result["items"] if (row["kind"], row["id"]) == (kind, name)
    )
    return found


@pytest.fixture(scope="module", autouse=True)
def _no_credentials() -> Iterator[None]:
    with pytest.MonkeyPatch.context() as patch:
        for name in [*os.environ]:
            if name.startswith("VT_CONNECTORS") or name == "VT_DEMO_ONLY":
                patch.delenv(name)
        yield


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict[str, Any]]:
    """A home that was set up once with no credentials, for every worker; a test copies it."""
    base = tmp_path_factory.getbasetemp()
    shared = (base.parent if "PYTEST_XDIST_WORKER" in os.environ else base) / "example-fund"
    shared.mkdir(exist_ok=True)
    kept = shared / "result.json"
    with (shared / "lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not kept.exists():
            kept.write_text(json.dumps(Home(shared / "home").job("setup")), encoding="utf-8")
    result: dict[str, Any] = json.loads(kept.read_text("utf-8"))
    return shared / "home", result


@pytest.fixture
def home(built: tuple[Path, dict[str, Any]], tmp_path: Path) -> Home:
    root = tmp_path / "home"
    shutil.copytree(built[0], root)
    return Home(root)


def test_a_setup_makes_every_item_and_the_accounts_say_what_they_need(
    built: tuple[Path, dict[str, Any]],
) -> None:
    result = built[1]
    failed = [row for row in result["items"] if row["error"]]
    assert failed == []
    assert result["phase"] == "set_up"
    assert (result["done"], result["total"]) == (15, 15)
    assert [step["state"] for step in result["steps"]] == [*["done"] * 13, "needs_secret", "done"]
    assert result["steps"][13]["reason"] == (
        "2 of 3 accounts need a secret: binance-sandbox:demo, dnse-sandbox:demo"
    )
    assert result["needs"] == {"secrets": 2, "otp": 1}
    assert item(result, "account", "fake:demo")["state"] == "done"
    assert item(result, "agent", "compliance")["state"] == "not_available"
    made = [row for row in result["items"] if row["owned"]]
    assert len(made) == 36  # 40 less two agents not available and two accounts without a secret


def test_a_second_setup_changes_nothing(home: Home) -> None:
    before = home.has()
    result = home.job("setup")
    assert home.commands == []
    assert home.has() == before
    states = {step["state"] for step in result["steps"]}
    assert states == {"skipped", "needs_secret"}
    assert result["phase"] == "set_up"
    # What the first setup made is still the example's own, so an undo removes it.
    assert sum(row["owned"] for row in result["items"]) == 36


def test_an_undo_returns_the_home_to_its_state_before(home: Home, tmp_path: Path) -> None:
    empty = Home(tmp_path / "empty").has()
    result = home.job("undo")
    assert [row["error"] for row in result["items"] if row["error"]] == []
    assert result["phase"] == "undone"
    assert [step["state"] for step in result["steps"]] == ["done"] * 15
    assert result["created"] == {key: [] for key in result["created"]}
    after = home.has()
    after["files"] = [name for name in after["files"] if not name.startswith(".examples")]
    empty["files"] = [name for name in empty["files"] if not name.startswith(".examples")]
    assert after == empty

    again = home.job("undo")
    assert home.commands == []
    assert {step["state"] for step in again["steps"]} == {"skipped"}


def test_an_undo_leaves_what_the_person_had_and_what_they_changed(tmp_path: Path) -> None:
    home = Home(tmp_path / "home")
    own = home.settings.alphas_dir / "demo_trend.py"
    examples.copy_demo_alphas(home.settings.alphas_dir, ("demo_trend",))
    own.write_text(own.read_text("utf-8") + "\n# mine\n", encoding="utf-8")
    home.data("departments", "create", "research", "--name", "My research")
    home.data("bots", "create", "demo-researcher", "--name", "Mine", "--department", "research")
    home.answer = no_runs
    home.job("setup")
    changed = home.settings.alphas_dir / "demo_blend.py"
    changed.write_text(changed.read_text("utf-8") + "\n# changed\n", encoding="utf-8")
    home.data("bots", "create", "my-bot", "--name", "Mine", "--department", "data")

    result = home.job("undo")

    assert result["phase"] == "undone"
    assert home.has()["alphas"] == ["demo_blend.py", "demo_trend.py"]
    assert home.has()["departments"] == ["data", "research"]
    assert home.has()["bots"] == ["demo-researcher", "my-bot"]
    assert item(result, "alpha", "demo_trend")["reason"] == examples_fund.NOT_OURS
    assert item(result, "alpha", "demo_blend")["reason"] == examples_fund.CHANGED
    assert item(result, "agent", "demo-researcher")["reason"] == examples_fund.NOT_OURS
    assert item(result, "department", "data")["reason"] == "still has agents: my-bot"

    home.data("bots", "delete", "my-bot")
    again = home.job("undo")
    assert home.has()["departments"] == ["research"]
    assert home.has()["alphas"] == ["demo_blend.py", "demo_trend.py"]
    assert item(again, "alpha", "demo_blend")["reason"] == examples_fund.CHANGED


def test_an_agent_someone_used_goes_to_the_trash(home: Home) -> None:
    (home.root / "bots" / "demo-pm" / "notes.md").write_text("my notes\n", encoding="utf-8")
    home.job("undo")
    [used] = [args for args in home.commands if args[:3] == ["bots", "delete", "demo-pm"]]
    [untouched] = [args for args in home.commands if args[:3] == ["bots", "delete", "demo-cio"]]
    assert "--purge" not in used
    assert "--purge" in untouched


def test_an_account_with_its_credentials_set_is_added_and_no_value_is_kept(
    home: Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, value in CREDENTIALS.items():
        monkeypatch.setenv(name, value)
    result = home.job("setup")
    assert item(result, "account", "binance-sandbox:demo")["state"] == "done"
    assert item(result, "account", "dnse-sandbox:demo")["state"] == "needs_secret"
    [add] = [args for args in home.commands if args[:2] == ["connectors", "add"]]
    assert add[2:7] == ["binance-sandbox", "--account", "demo", "--env", "sandbox"]
    with_values = [
        path
        for path in home.root.rglob("*")
        if path.is_file() and DUMMY.encode() in path.read_bytes()
    ]
    assert with_values == []
    assert DUMMY not in json.dumps([result, home.events, home.commands])

    undone = home.job("undo")
    assert undone["phase"] == "undone"
    assert home.has()["accounts"] == []


def test_no_command_of_a_setup_or_an_undo_can_trade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, value in CREDENTIALS.items():
        monkeypatch.setenv(name, value)
    home = Home(tmp_path / "home")
    home.answer = no_runs
    home.job("setup")
    assert {args[0] for args in home.commands} == {args[0] for args in manifests.COMMANDS} - {
        "alphas",
        "runs",
    }
    ran = [*home.commands]
    home.job("undo")
    ran += home.commands
    words = {word for args in ran for word in args}
    assert not {"submit", "live", "--live", "paper", "enable", "chat", "run"} & words
    for args in ran:
        manifests.check_args(args)
        if args[:2] == ["connectors", "add"]:
            assert args[args.index("--env") + 1] == "sandbox"
        if args[:3] == ["bots", "schedules", "add"]:
            assert "--paused" in args


def test_demo_only_mode_adds_no_fake_account(home: Home, monkeypatch: pytest.MonkeyPatch) -> None:
    home.job("undo")
    monkeypatch.setenv("VT_DEMO_ONLY", "1")
    home.settings = load_settings({"VT_HOME": str(home.root), "VT_DEMO_ONLY": "1"})
    result = home.job("setup")
    fake = item(result, "account", "fake:demo")
    assert (fake["state"], fake["reason"]) == ("skipped", examples_fund.DEMO_ONLY)
    assert not any(args[0] == "connectors" for args in home.commands)


def test_a_failed_command_fails_its_item_and_the_next_setup_repairs_it(home: Home) -> None:
    lost = home.data("examples", "status")["fund"]["created"]["runs"][0]
    home.data("runs", "delete", lost, "--yes")
    home.data("data", "delete", "example_sim")
    error = {"code": "DATA_ERROR", "message": "no disk space"}
    home.answer = lambda args: (
        examples.Outcome(1, json.dumps({"ok": False, "error": error}), "")
        if args[0] == "data"
        else None
    )
    result = home.job("setup")
    assert result["phase"] == "partial"
    assert [args[0] for args in home.commands] == ["data"]
    assert [step["state"] for step in result["steps"][:4]] == [
        "skipped",
        "failed",
        *["skipped"] * 2,
    ]
    assert result["steps"][1]["error"] == error
    assert result["steps"][2]["reason"] == examples_fund.DEPENDENT
    assert result["steps"][3]["reason"] == examples_fund.ALREADY
    assert result["done"] == 15

    home.answer = lambda args: None
    repaired = home.job("setup")
    assert [args[0] for args in home.commands] == ["data", "backtest"]
    assert repaired["phase"] == "set_up"
    assert [step["state"] for step in repaired["steps"][:4]] == [
        "skipped",
        "done",
        "done",
        "skipped",
    ]


def test_events_follow_the_record_and_the_job_is_durable(home: Home) -> None:
    seen: list[tuple[int, int]] = []

    def check(event: dict[str, Any]) -> None:
        status = examples_state.status(home.root)
        assert status["phase"] == "undoing"
        assert status["job"]["id"] == event["job_id"]
        assert status["steps"][event["step"]["index"] - 1] == event["step"]
        assert all("mark" not in row and "print" not in row for row in event["items"])
        seen.append((event["step"]["index"], status["done"]))

    result = home.job("undo", on_event=check)
    assert [index for index, _done in seen] == sorted(index for index, _done in seen)
    assert seen[-1] == (15, 15)
    job = JobRegistry(home.settings.data_dir).get(result["job"]["id"])
    assert job is not None
    assert (job["command"], job["state"]) == ("examples undo", "succeeded")


def test_a_cancelled_setup_keeps_its_record_and_an_undo_cleans_up(tmp_path: Path) -> None:
    home = Home(tmp_path / "home")
    token = Token()

    def stopped(args: Sequence[str]) -> examples.Outcome | None:
        token.cancelled = args[0] == "compare"
        return examples.Outcome(-15, "", "") if token.cancelled else None

    home.answer = stopped
    with pytest.raises(CancelledError):
        home.job("setup", cancel=token)
    status = examples_state.status(home.root)
    assert status["phase"] == "partial"
    assert [step["state"] for step in status["steps"]] == [*["done"] * 3, *["waiting"] * 12]

    def too_late(args: Sequence[str]) -> None:
        token.cancelled = args[0] == "compare"

    token.cancelled = False
    home.answer = too_late  # the comparison ended before the cancel reached it
    with pytest.raises(CancelledError):
        home.job("setup", cancel=token)
    status = examples_state.status(home.root)
    assert [step["state"] for step in status["steps"]][3:5] == ["done", "waiting"]

    home.answer = lambda args: None
    assert home.job("undo")["phase"] == "undone"
    assert home.has()["runs"] == []
    assert home.has()["alphas"] == []


def test_a_job_whose_process_stopped_is_lost(home: Home) -> None:
    path = home.root / examples_state.STATE_FILE
    record = json.loads(path.read_text("utf-8"))
    record["phase"] = "running"
    record["steps"][4]["state"] = "running"
    path.write_text(json.dumps(record), encoding="utf-8")
    status = examples_state.status(home.root)
    assert status["phase"] == "partial"
    assert status["steps"][4]["error"]["code"] == "LOST"
    assert home.job("setup")["phase"] == "set_up"


def test_a_second_job_names_the_one_that_runs(home: Home) -> None:
    refused: list[examples.ExamplesBusy] = []

    def answer(args: Sequence[str]) -> None:
        if not refused:
            with pytest.raises(examples.ExamplesBusy) as caught:
                examples_fund.setup(home.settings, None, env={}, spawn=home.spawn)
            refused.append(caught.value)

    home.answer = answer
    result = home.job("undo")
    assert refused[0].details == {"job_id": result["job"]["id"], "kind": "undo"}


def test_a_gateway_call_keeps_the_job_the_gateway_opened(home: Home) -> None:
    jobs = JobRegistry(home.settings.data_dir)
    token = Token()
    job_id, _new = jobs.open(
        command="examples setup",
        argv=["examples", "setup"],
        stdin=None,
        kind="stream",
        caller="local",
    )
    jobs.start(job_id, token)
    result = home.job("setup", cancel=token, registry=jobs)
    assert result["job"]["id"] == job_id
    assert len(jobs.list_jobs(command="examples setup")) == 2  # the fixture's and this one
