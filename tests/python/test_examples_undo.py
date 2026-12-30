"""The example fund's setup and undo over a temporary home (Spec 18 sections 8.6 to 8.9).

The commands run for real, in this process: only the child process is replaced.
"""

import fcntl
import gc
import json
import os
import shutil
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner
from venue_double import CLASSES, serve

from vector_trading.cli.main import app
from vector_trading.errors import CancelledError
from vector_trading.host import registry
from vector_trading.services import examples, examples_fund, examples_state
from vector_trading.services import examples_manifest as manifests
from vector_trading.services.bots.instructions import materialize
from vector_trading.services.job_registry import JobRegistry
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.store import Store

#: Made-up values: what a test must never find in an answer or in a file of the record.
DUMMY = "dummy-value-for-a-test"
CREDENTIALS = {
    "VT_CONNECTORS_BINANCE_DEMO_API_KEY": DUMMY,
    "VT_CONNECTORS_BINANCE_DEMO_API_SECRET": DUMMY,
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

    def change(self, *args: str, text: str | None = None) -> None:
        outcome = self.vth(*args, text=text)
        assert outcome.exit_code == 0, outcome.stdout + outcome.stderr


def item(result: dict[str, Any], kind: str, name: str) -> dict[str, Any]:
    found: dict[str, Any] = next(
        row for row in result["items"] if (row["kind"], row["id"]) == (kind, name)
    )
    return found


@pytest.fixture(scope="module", autouse=True)
def _plugins_and_no_credentials() -> Iterator[None]:
    """The plugins of the two example accounts are installed; the environment names no key."""
    with pytest.MonkeyPatch.context() as patch:
        serve(patch, CLASSES["binance-demo"], CLASSES["dnse-sandbox"])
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
            # The job registry leaves its connection to the garbage collector (issue #1348), and the
            # last one to close removes the -wal and -shm files: not while another worker copies.
            gc.collect()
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
        "2 of 3 accounts need a secret: binance-demo:demo, dnse-sandbox:demo"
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

    notes = [step["reason"] for step in result["steps"]]
    assert notes[8] == f"data: still has agents: my-bot; research: {examples_fund.NOT_OURS}"
    assert f"demo_blend: {examples_fund.CHANGED}" in notes[14]

    home.data("bots", "delete", "my-bot")
    again = home.job("undo")
    assert home.has()["departments"] == ["research"]
    assert home.has()["alphas"] == ["demo_blend.py", "demo_trend.py"]
    assert item(again, "alpha", "demo_blend")["reason"] == examples_fund.CHANGED


def test_an_undo_removes_the_example_profile_only_while_it_is_unchanged(
    home: Home, tmp_path: Path
) -> None:
    name = f"{examples.PROFILE}.yaml"
    copied = home.settings.profiles_dir / name
    assert copied.is_file()
    generated = Home(tmp_path / "generated")  # `vth examples generate` ran in this one too
    changed = Home(tmp_path / "changed")
    for other in (generated, changed):
        shutil.copytree(home.root, other.root, dirs_exist_ok=True)
    (generated.root / examples.MARKER).write_text("2026-12-29 00:00:00 UTC\n", encoding="utf-8")
    own = changed.settings.profiles_dir / name
    own.write_text("# mine\n" + own.read_text("utf-8"), encoding="utf-8")

    for each in (home, generated, changed):
        assert each.job("undo")["phase"] == "undone"

    assert not copied.exists()
    assert (generated.settings.profiles_dir / name).is_file()
    assert own.read_text("utf-8").startswith("# mine")


def test_an_agent_someone_used_goes_to_the_trash(home: Home) -> None:
    (home.root / "bots" / "demo-pm" / "notes.md").write_text("my notes\n", encoding="utf-8")
    home.job("undo")
    [used] = [args for args in home.commands if args[:3] == ["bots", "delete", "demo-pm"]]
    [untouched] = [args for args in home.commands if args[:3] == ["bots", "delete", "demo-cio"]]
    assert "--purge" not in used
    assert "--purge" in untouched


SKILL = "---\nname: my-notes\ndescription: Takes notes.\n---\nTake notes.\n"
AGENT_CHANGES: dict[str, tuple[tuple[str, ...], str | None]] = {
    "name": (("bots", "edit", "demo-analyst", "--name", "My analyst"), None),
    "description": (("bots", "edit", "demo-analyst", "--description", "Mine"), None),
    "harness": (("bots", "edit", "demo-analyst", "--harness", "claude"), None),
    "model": (("bots", "edit", "demo-analyst", "--model", "my-model"), None),
    "reasoning": (("bots", "edit", "demo-analyst", "--reasoning", "high"), None),
    "disabled": (("bots", "disable", "demo-analyst"), None),
    "department": (("bots", "move", "demo-analyst", "--department", "risk"), None),
    "instructions": (("bots", "agent", "set", "demo-analyst", "-"), "Only read.\n"),
    "soul": (("bots", "soul", "set", "demo-analyst", "-"), "Be short.\n"),
    "skill": (("bots", "skills", "set", "demo-analyst", "my-notes", "-"), SKILL),
    "skill off": (("bots", "skills", "disable", "demo-analyst", "schedules"), None),
}
SCHEDULE = ("bots", "schedules", "edit", "demo-cio", "morning-brief")
SCHEDULE_CHANGES: dict[str, tuple[tuple[str, ...], str | None]] = {
    "cron": ((*SCHEDULE, "--cron", "30 7 * * *"), None),
    "name": ((*SCHEDULE, "--name", "My brief"), None),
    "prompt": ((*SCHEDULE, "-"), "Write one line."),
    "harness": ((*SCHEDULE, "--harness", "claude"), None),
    "timeout": ((*SCHEDULE, "--timeout", "7m"), None),
    "resumed": (("bots", "schedules", "resume", "demo-cio", "morning-brief"), None),
}


def without_settings(home: Home) -> None:
    """Rewrite the record as a setup of the version before the settings were in a mark."""
    path = home.root / examples_state.STATE_FILE
    record = json.loads(path.read_text("utf-8"))
    for row in record["items"]:
        row.pop("changed", None)
        if row["kind"] in ("agent", "schedule") and row["mark"]:
            row["mark"] = row["mark"].split(" ")[0]
    path.write_text(json.dumps(record), encoding="utf-8")


@pytest.mark.parametrize(
    ("change", "version"),
    [*((change, "this") for change in AGENT_CHANGES),
     *((change, "earlier") for change in ("name", "department", "instructions", "skill"))],
)  # fmt: skip
def test_an_agent_the_person_changed_stays_and_so_does_its_department(
    home: Home, change: str, version: str
) -> None:
    if version == "earlier":
        without_settings(home)
    args, text = AGENT_CHANGES[change]
    home.change(*args, text=text)
    kept = home.data("bots", "show", "demo-analyst")

    result = home.job("undo")

    assert home.has()["bots"] == ["demo-analyst"]
    assert home.data("bots", "show", "demo-analyst") == kept
    agent = item(result, "agent", "demo-analyst")
    assert (agent["state"], agent["reason"]) == ("skipped", examples_fund.CHANGED)
    department = "risk" if change == "department" else "research"
    assert home.has()["departments"] == [department]
    assert item(result, "department", department)["reason"] == "still has agents: demo-analyst"
    [step] = [row for row in result["steps"] if "demo-analyst" in (row["reason"] or "")][:1]
    assert step["state"] == "done"  # the others of the step were removed
    assert step["reason"] == f"demo-analyst: {examples_fund.CHANGED}"
    assert result["phase"] == "undone"


@pytest.mark.parametrize(
    ("change", "version"),
    [
        *((change, "this") for change in SCHEDULE_CHANGES),
        ("cron", "earlier"),
        ("timeout", "earlier"),
    ],
)
def test_a_schedule_the_person_changed_stays_with_its_agent(
    home: Home, change: str, version: str
) -> None:
    if version == "earlier":
        without_settings(home)
    args, text = SCHEDULE_CHANGES[change]
    home.change(*args, text=text)
    kept = home.data("bots", "schedules", "list")["items"]

    result = home.job("undo")

    [left] = home.data("bots", "schedules", "list")["items"]
    assert left["updated_at"] == next(r for r in kept if r["id"] == "morning-brief")["updated_at"]
    schedule = item(result, "schedule", "morning-brief")
    assert (schedule["state"], schedule["reason"]) == ("skipped", examples_fund.CHANGED)
    assert item(result, "agent", "demo-cio")["reason"] == "still has schedules: morning-brief"
    assert home.has()["bots"] == ["demo-cio"]
    assert home.has()["departments"] == ["investment"]

    # The agent and its department are still the example's own: without the schedule they go.
    home.change("bots", "schedules", "delete", "demo-cio", "morning-brief")
    home.job("undo")
    assert home.has()["bots"] == home.has()["departments"] == []


def test_an_unchanged_fund_of_an_earlier_version_is_removed(home: Home) -> None:
    without_settings(home)
    result = home.job("undo")
    assert [step["state"] for step in result["steps"]] == ["done"] * 15
    assert home.has()["bots"] == home.has()["departments"] == []
    assert not any(
        "--purge" not in args for args in home.commands if args[:2] == ["bots", "delete"]
    )


def test_a_used_agent_of_an_earlier_version_stays(home: Home) -> None:
    """Nothing of that setup tells its settings from what a chat wrote."""
    without_settings(home)
    materialize(home.root / "bots", "demo-pm", "CLAUDE.md")
    result = home.job("undo")
    assert home.has()["bots"] == ["demo-pm"]
    assert item(result, "agent", "demo-pm")["reason"] == examples_fund.CHANGED


@pytest.mark.parametrize("version", ["this", "earlier"])
def test_a_change_is_still_one_after_another_setup(home: Home, version: str) -> None:
    if version == "earlier":
        without_settings(home)
    home.change("bots", "edit", "demo-pm", "--name", "My PM")
    home.job("setup")
    for _again in range(2):
        result = home.job("undo")
        assert home.has()["bots"] == ["demo-pm"]
        assert item(result, "agent", "demo-pm")["reason"] == examples_fund.CHANGED


def test_an_agent_that_only_chatted_goes_to_the_trash(home: Home) -> None:
    """A turn writes the tail of AGENTS.md, a copy for the harness and files: no setting."""
    materialize(home.root / "bots", "demo-pm", "CLAUDE.md")
    home.change("bots", "memory", "append", "demo-pm", "-", text="A note.")
    home.job("undo")
    [used] = [args for args in home.commands if args[:3] == ["bots", "delete", "demo-pm"]]
    assert "--purge" not in used
    assert home.has()["bots"] == []
    assert [path.name.split(".")[0] for path in (home.root / "bots/.trash").iterdir()] == [
        "demo-pm"
    ]


def test_a_copy_of_the_instructions_that_a_person_wrote_is_a_change(home: Home) -> None:
    (home.root / "bots" / "demo-pm" / "CLAUDE.md").write_text("Mine.\n", encoding="utf-8")
    home.job("undo")
    assert home.has()["bots"] == ["demo-pm"]


def test_an_account_with_its_credentials_set_is_added_and_no_value_is_kept(
    home: Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, value in CREDENTIALS.items():
        monkeypatch.setenv(name, value)
    result = home.job("setup")
    assert item(result, "account", "binance-demo:demo")["state"] == "done"
    assert item(result, "account", "dnse-sandbox:demo")["state"] == "needs_secret"
    [add] = [args for args in home.commands if args[:2] == ["connectors", "add"]]
    assert add[2:7] == ["binance-demo", "--account", "demo", "--env", "sandbox"]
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


def test_an_account_without_its_plugin_is_left_out_and_the_step_says_why(
    home: Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.connectors import registry as connectors

    home.change("connectors", "remove", "fake:demo", "--yes")
    monkeypatch.setattr(connectors, "_REGISTRY", {})
    serve(monkeypatch, CLASSES["dnse-sandbox"])
    said = (
        "The connector 'binance-demo' is in the plugin 'equitysi/binance-demo'. "
        "Run: vth plugins install equitysi/binance-demo"
    )
    told: list[dict[str, Any]] = []
    monkeypatch.setattr(examples, "_record_alert", lambda _s, _c, result: told.append(result))
    result = home.job("setup")
    left = item(result, "account", "binance-demo:demo")
    assert (left["state"], left["reason"], left["owned"]) == ("skipped", said, False)
    assert item(result, "account", "fake:demo")["state"] == "done"
    [step] = [step for step in result["steps"] if step["index"] == manifests.ACCOUNT_STEP]
    assert step["state"] == "needs_secret" and f"binance-demo:demo: {said}" in step["reason"]
    assert result["phase"] == "partial" and told[0]["skipped"] == 1 and told[0]["failed"] == 0
    assert "binance-demo:demo" not in result["created"]["accounts"]
    # no account of the step waits for a secret: it is skipped, though the fake one was made
    monkeypatch.setattr(connectors, "_entry_points", list)
    monkeypatch.setattr(connectors, "_REGISTRY", {})
    home.change("connectors", "remove", "fake:demo", "--yes")
    [step] = [s for s in home.job("setup")["steps"] if s["index"] == manifests.ACCOUNT_STEP]
    assert step["state"] == "skipped" and "equitysi/dnse-sandbox" in step["reason"]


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
