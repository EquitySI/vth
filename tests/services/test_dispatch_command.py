"""Command schedules on a worker (FINAL-09): placement, the run on the worker, its result, and the
ways it must not run.

A main and a worker home on one machine over loopback (``two_homes``); every program is a fake
script run by this Python. Run with a memory cap: ``systemd-run --user --scope -p MemoryMax=2G``.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import signal
import sys
import threading
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

from tests.services.two_homes import TwoHomes, job_rows, ok
from vector_trading.cli import runner as cli_runner
from vector_trading.errors import ConfigError
from vector_trading.services.agent_events import AgentEvents
from vector_trading.services.alerts import AlertStore
from vector_trading.services.bots.errors import BotError, ScheduleInvalid
from vector_trading.services.bots.paths import bots_root, run_log_file, schedule_file
from vector_trading.services.bots.schedule_model import RunRequest, load_schedules_file
from vector_trading.services.bots.schedule_runner import Runner
from vector_trading.services.bots.schedule_store import ScheduleStore
from vector_trading.services.bots.store import BotStore
from vector_trading.services.dispatch import (
    client,
    command_job,
    command_run,
    command_spec,
    dispatcher,
    importer,
    readiness,
    recovery,
    retry,
    rules,
)
from vector_trading.services.dispatch.command_run import CommandDispatch
from vector_trading.services.job_registry import JobRegistry
from vector_trading.services.remote import node_client

pytestmark = pytest.mark.skipif(os.name != "posix", reason="the fake programs need POSIX")

HELLO = "import os\nprint('hello from', os.environ['VT_BOT_ID'], os.path.basename(os.getcwd()))\n"
WAIT = (
    "import pathlib, sys, time\n"
    "pathlib.Path(sys.argv[1]).write_text('on')\n"
    "end = time.monotonic() + 60\n"
    "while time.monotonic() < end and not pathlib.Path(sys.argv[2]).exists():\n"
    "    time.sleep(0.05)\n"
    "print('waited')\n"
)


def _now() -> datetime:
    return datetime.now(UTC)


def _until(what: Callable[[], Any], seconds: float = 60.0) -> Any:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        found = what()
        if found:
            return found
        time.sleep(0.05)
    raise AssertionError("timed out")


class Fund(TwoHomes):
    """The two homes, and a bot ``ops`` at the main whose commands are fake scripts."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        super().__init__(tmp_path, monkeypatch)
        self.tmp = tmp_path
        monkeypatch.setenv("VT_NODE_COMMANDS", "1")
        path = os.pathsep.join([os.path.dirname(sys.executable), os.environ.get("PATH", "")])
        monkeypatch.setenv("PATH", path)
        monkeypatch.setattr(cli_runner, "_leads_terminal", lambda: True)
        self.patch = monkeypatch
        ok(self.main("bots", "create", "ops", "--json"))

    def command(self, name: str, source: str, *options: str, args: tuple[str, ...] = ()) -> Path:
        """Register ``name``: this Python with a pinned script and its arguments."""
        script = self.tmp / f"{name}.py"
        script.write_text(source, encoding="utf-8")
        argv = ["bots", "commands", "add", "ops", name, "--program", sys.executable]
        given = [f"--arg={arg}" for arg in (str(script), *args)]
        words = [*argv, *given, "--file", str(script), *options, "--json"]
        with self.patch.context() as patch:
            patch.setattr(sys, "argv", ["vth", *words])
            ok(self.main(*words))
        return script

    def schedule(self, name: str, on: str = "worker-box") -> dict[str, Any]:
        argv = ["bots", "schedules", "add", "ops", f"{name}5", "--command", name]
        return ok(self.main(*argv, "--every", "5m", "--on", on, "--json"))

    def run(self, name: str) -> dict[str, Any]:
        out = self.main("bots", "schedules", "run", "ops", f"{name}5", "--json")
        data: dict[str, Any] = out.json()["data"]
        assert out.code == (0 if data["status"] == "ok" else 1), out.stderr
        return data

    def request(self, name: str) -> RunRequest:
        return RunRequest(self.main_home, "ops", f"{name}5", "schedule", "scheduler", None)

    def start(self, name: str, **options: Any) -> tuple[Runner, dict[str, Any], Callable[[], Any]]:
        """Start a run as the scheduler does, in a thread; returns its runner, the running line
        and a call that waits for what ``finish`` returned."""
        runner = Runner(self.main_home, _now)
        if options:
            detach = runner._detach
            runner.dispatch = CommandDispatch(self.main_home, _now, detach=detach, **options)
        request = self.request(name)
        claim = runner.claim("ops", 2)
        started = runner.start(request, claim)
        box: list[Any] = []
        thread = threading.Thread(target=lambda: box.append(runner.finish(request, claim, started)))
        thread.start()

        def end() -> Any:
            thread.join(60)
            assert box, "the run did not end"
            return box[0]

        return runner, started, end

    def last(self) -> dict[str, Any]:
        return ScheduleStore(self.main_home, _now).runs("ops")[0]

    def recovery(self) -> recovery.Main:
        registry = JobRegistry(self.main_settings.data_dir)
        return recovery.Main(self.main_home, self.main_settings, None, registry)

    def log(self, run_id: str) -> str:
        return run_log_file(bots_root(self.main_home), "ops", run_id).read_text(encoding="utf-8")


@pytest.fixture
def fund(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Fund]:
    # The worker is a thread of this process, so how soon it answers is a matter of the machine:
    # a run skipped after the 10 s of the client would say nothing about the code under test.
    monkeypatch.setattr(node_client, "TIMEOUT_SECONDS", 60.0)
    made = Fund(tmp_path, monkeypatch)
    try:
        yield made
    finally:
        made.stop()


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Every job spec the main sends."""
    specs: list[dict[str, Any]] = []
    submit = client.submit

    def spy(home: Path, node: dict[str, Any], job_id: str, spec: dict[str, Any]) -> Any:
        specs.append(spec)
        return submit(home, node, job_id, spec)

    monkeypatch.setattr(client, "submit", spy)
    return specs


def alerts_of(fund: Fund) -> list[dict[str, Any]]:
    """The alerts of the main."""
    items: list[dict[str, Any]] = AlertStore(fund.main_settings.db_path, _now).list()["items"]
    return items


def events_of(fund: Fund) -> list[dict[str, Any]]:
    """The activity rows that the runs of the main left; an alert is none of them."""
    items = AgentEvents(fund.main_home, fund.main_settings.db_path, _now).list()["items"]
    return [item for item in items if item["type"] == "agent"]


# -- a run on the worker ---------------------------------------------------------------------------


def test_a_run_on_the_worker_ends_ok_with_its_node_its_job_and_its_log(fund: Fund) -> None:
    fund.command("hello", HELLO)
    assert fund.schedule("hello")["on"] == fund.node["id"]
    run = fund.run("hello")
    assert (run["status"], run["exit_code"], run["error"]) == ("ok", 0, None)
    assert run["node_id"] == fund.node["id"]
    (row,) = [r for r in job_rows(fund.main_home) if r["id"] == run["job_id"]]
    assert (row["command"], row["state"], row["target"]) == (
        "bots command",
        "succeeded",
        fund.node["id"],
    )
    text = fund.log(run["run_id"])
    assert "hello from ops work" in text and f"on worker {fund.node['id']}" in text
    assert fund.spool() == []  # the worker keeps nothing of the job
    shown = ok(fund.main("bots", "schedules", "show", "ops", "hello5", "--json"))
    assert (shown["on"], shown["last_run"]["status"]) == (fund.node["id"], "ok")
    assert fund.last() == run


def test_the_program_gets_an_environment_built_from_nothing(
    fund: Fund, monkeypatch: pytest.MonkeyPatch, sent: list[dict[str, Any]]
) -> None:
    monkeypatch.setenv("WORKER_PRIVATE", "worker-private-value")
    monkeypatch.setenv("FUND_REGION", "eu")
    fund.command("env", "import json, os\nprint(json.dumps(dict(os.environ)))\n",
                 "--env", "FUND_REGION", "--env", "LANG")  # fmt: skip
    fund.schedule("env")
    run = fund.run("env")
    text = fund.log(run["run_id"])
    seen = json.loads(next(line for line in text.splitlines() if line.startswith("{")))
    assert seen["FUND_REGION"] == "eu" and seen["VT_RUN_ID"] == run["run_id"]
    assert "WORKER_PRIVATE" not in seen
    assert {k for k in seen if k.startswith("VT_")} == {"VT_BOT_ID", "VT_RUN_ID"}
    assert sent[0]["env"] == {"FUND_REGION": "eu"}  # LANG is the worker's own
    assert set(sent[0]) == set(command_spec.SPEC_FIELDS)
    assert str(fund.tmp) not in json.dumps({**sent[0], "files": []})  # no path of the main


@pytest.mark.parametrize(
    ("source", "options", "status", "code", "exit_code"),
    [
        ("print('bad')\nraise SystemExit(3)\n", (), "failed", "SCHEDULE_FAILED", 3),
        ("import time\nprint('slow', flush=True)\ntime.sleep(60)\n", ("--timeout-seconds", "1"),
         "timeout", "SCHEDULE_TIMEOUT", None),
    ],
)  # fmt: skip
def test_a_command_that_fails_ends_its_run_and_its_job_so(
    fund: Fund, source: str, options: tuple[str, ...], status: str, code: str, exit_code: int | None
) -> None:
    fund.command("work", source, *options)
    fund.schedule("work")
    run = fund.run("work")
    assert (run["status"], run["error"]["code"], run["exit_code"]) == (status, code, exit_code)
    assert ("bad" if exit_code else "slow") in fund.log(run["run_id"])
    (row,) = job_rows(fund.main_home)
    assert (row["state"], row["error"]["code"]) == ("failed", code)
    assert len(alerts_of(fund)) == 1
    alert = alerts_of(fund)[0]
    assert (alert["kind"], alert["ref"], alert["count"]) == ("run_failed", run["run_id"], 1)
    assert (alert["subject"], alert["details"]["code"]) == ("ops: a scheduled command failed", code)


@pytest.mark.parametrize(
    ("source", "options", "status", "alerts", "events"),
    [
        ("raise SystemExit(3)\n", (), "failed", ["run_failed"], []),
        ("import time\ntime.sleep(60)\n", ("--timeout-seconds", "1"),
         "timeout", ["run_failed"], []),
        (HELLO, (), "ok", [], ["finished"]),
    ],
)  # fmt: skip
def test_a_run_on_the_worker_is_told_in_one_place(
    fund: Fund, source: str, options: tuple[str, ...], status: str,
    alerts: list[str], events: list[str],
) -> None:  # fmt: skip
    """One row, not two (Spec 30 section 14.14): an alert for a bad end, an activity row for ``ok``."""
    fund.command("work", source, *options)
    fund.schedule("work")
    assert fund.run("work")["status"] == status
    assert [(item["kind"], item["count"]) for item in alerts_of(fund)] == [(k, 1) for k in alerts]
    assert [item["kind"] for item in events_of(fund)] == events


def test_a_program_the_worker_does_not_have_fails_there(
    fund: Fund, monkeypatch: pytest.MonkeyPatch
) -> None:
    fund.command("hello", HELLO)
    fund.schedule("hello")
    monkeypatch.setenv("PATH", str(fund.tmp / "nowhere"))
    run = fund.run("hello")
    assert run["status"] == "failed" and "is not on the worker's PATH" in run["error"]["message"]


def test_a_cancel_stops_the_program_on_the_worker(fund: Fund) -> None:
    on, off = fund.tmp / "on", fund.tmp / "off"
    fund.command("wait", WAIT, args=(str(on), str(off)))
    fund.schedule("wait")
    _runner, _started, end = fund.start("wait", poll=0.05)
    _until(on.exists)
    job_id = fund.last()["job_id"]
    ok(fund.main("jobs", "cancel", job_id, "--json"))
    run = end()
    assert (run["status"], run["error"]["code"]) == ("failed", "CANCELLED")
    assert job_rows(fund.main_home)[0]["state"] == "cancelled"
    assert alerts_of(fund) == []  # the person who cancelled knows


# -- placement -------------------------------------------------------------------------------------


def test_a_worker_without_the_flag_skips_the_run_and_refuses_the_job_itself(
    fund: Fund, monkeypatch: pytest.MonkeyPatch, sent: list[dict[str, Any]]
) -> None:
    fund.command("hello", HELLO)
    fund.schedule("hello")
    assert "bots command" in readiness.accepts()
    monkeypatch.delenv("VT_NODE_COMMANDS")
    assert "bots command" not in readiness.report(fund.settings)["accepts"]
    run = fund.run("hello")
    assert (run["status"], run["reason"], run["exit_code"]) == ("skipped", "placement", None)
    assert "vth serve --node --accept-commands" in run["error"]["message"]
    assert (run["node_id"], run["job_id"], run["log"]) == (None, None, None)
    assert sent == [] and job_rows(fund.main_home) == []
    # a main that sends the job all the same is refused by the worker, and nothing is written
    with pytest.raises(client.WorkerRefused, match="--accept-commands") as refused:
        client.submit(fund.main_home, fund.node, "jb_0000000000aa", _spec())
    assert (refused.value.kind, refused.value.status) == ("COMMANDS_REFUSED", 403)
    assert fund.spool() == []


def test_a_worker_that_is_away_or_busy_skips_the_run_and_nothing_else_takes_it(
    fund: Fund, sent: list[dict[str, Any]]
) -> None:
    fund.command("hello", HELLO)
    fund.schedule("hello")
    # It runs until the cancel below: a job that ends by itself frees the worker for the run when
    # the start of the run gets there later than that.
    other = _spec(sleep=600, timeout_s=600)
    client.submit(fund.main_home, fund.node, "jb_0000000000bb", other)
    sent.clear()
    _runner, _started, end = fund.start("hello", start_wait=0.01)
    run = end()
    assert (run["status"], run["reason"]) == ("skipped", "placement")
    assert "runs another job" in run["error"]["message"]
    client.cancel(fund.main_home, fund.node, "jb_0000000000bb")
    fund.stop()
    away = fund.run("hello")
    assert (away["status"], away["reason"]) == ("skipped", "placement")
    assert "unverifiable" in away["error"]["message"] and away["job_id"] is None


def test_a_silent_worker_loses_the_run_with_no_retry(
    fund: Fund, sent: list[dict[str, Any]]
) -> None:
    on, off = fund.tmp / "on", fund.tmp / "off"
    fund.command("wait", WAIT, args=(str(on), str(off)))
    fund.schedule("wait")
    clock = [0.0]
    _runner, _started, end = fund.start("wait", monotonic=lambda: clock[0], poll=0.05)
    _until(on.exists)
    fund.stop()
    time.sleep(0.5)
    assert fund.last()["status"] == "running"  # silence is not an end
    clock[0] = dispatcher.LOST_SECONDS + 1
    run = end()
    assert (run["status"], run["error"]["code"]) == ("failed", "LOST")
    assert "unverifiable" in run["error"]["message"]
    (row,) = job_rows(fund.main_home)
    assert (row["state"], row["id"]) == ("lost", run["job_id"])
    assert len(sent) == 1
    with pytest.raises(ConfigError):  # nor by a person: a command may have effects
        retry.argv_on(row, "worker-box")
    assert fund.main("jobs", "retry", row["id"], "--json").code == 1


def test_a_start_with_no_answer_is_lost_not_skipped(
    fund: Fund, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.services.remote.node_client import NodeUnreachable

    def silent(*_args: Any) -> Any:
        raise NodeUnreachable("no answer")

    fund.command("hello", HELLO)
    fund.schedule("hello")
    monkeypatch.setattr(client, "submit", silent)
    monkeypatch.setattr(client, "status", silent)
    _runner, _started, end = fund.start("hello", start_wait=0.01)
    run = end()
    assert (run["status"], run["error"]["code"]) == ("failed", "LOST")


# -- what stays on the main ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("options", "says"),
    [
        (("--secret-env", "FAKE_VALUE"), "uses secrets"),
        (("--secret-out", "FAKE_VALUE"), "uses secrets"),
        (("--cwd", "/"), "working directory"),
        (("--env", "BROKER_API_KEY"), "looks like a credential"),
        (("--arg=http://user:pw@host.invalid/",), "looks like a credential"),
    ],
)
def test_a_command_with_secrets_cannot_be_placed(
    fund: Fund, sent: list[dict[str, Any]], options: tuple[str, ...], says: str
) -> None:
    fund.command("login", HELLO, *options)
    argv = ("bots", "schedules", "add", "ops", "login5", "--command", "login", "--every", "5m")
    refused = fund.main(*argv, "--on", "worker-box", "--json").json()["error"]
    assert (refused["code"], refused["details"]["reason"]) == ("SCHEDULE_INVALID", "on")
    assert says in refused["message"]
    # registered again with secrets after its schedule was placed: the run stays unsent
    fund.command("plain", HELLO)
    fund.schedule("plain")
    fund.command("plain", HELLO, "--replace", *options)
    run = fund.run("plain")
    assert (run["status"], run["reason"]) == ("skipped", "placement")
    assert says in run["error"]["message"]
    assert sent == [] and job_rows(fund.main_home) == []


def test_a_schedule_names_one_known_worker(fund: Fund) -> None:
    fund.command("hello", HELLO)
    add = ("bots", "schedules", "add", "ops", "x5", "--every", "5m", "--json")
    for on in ("auto", "nobody", "n_0000000000000000", "../main"):
        out = fund.main(*add, "--command", "hello", "--on", on)
        assert out.json()["error"]["details"]["reason"] == "on", on
    store = ScheduleStore(fund.main_home, _now)
    fund.schedule("hello", "main")
    path = schedule_file(bots_root(fund.main_home), "ops")
    assert '"on"' not in path.read_text()  # an older vth still reads a file with no worker
    assert store.edit("ops", "hello5", on=fund.node["id"])["on"] == fund.node["id"]
    assert store.get("ops", "hello5")["on"] == fund.node["id"]
    fund.command("login", HELLO, "--secret-env", "FAKE_VALUE")
    with pytest.raises(ScheduleInvalid, match="uses secrets"):
        store.edit("ops", "hello5", command="login")
    assert store.edit("ops", "hello5", command="login", on="main")["on"] == "main"
    raw = json.loads(path.read_text())
    raw["schedules"][0]["on"] = "auto"
    with pytest.raises(ScheduleInvalid, match="auto"):
        load_schedules_file(json.dumps(raw).encode(), bot_id="ops")


def test_a_changed_pinned_file_stops_the_run_before_the_job(
    fund: Fund, sent: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    script = fund.command("hello", HELLO)
    fund.schedule("hello")
    script.write_text("print('swapped')\n", encoding="utf-8")
    run = fund.run("hello")
    assert (run["status"], run["error"]["code"]) == ("failed", "COMMAND_CHANGED")
    # swapped after the pin was checked and before the bytes were read
    script.write_text(HELLO, encoding="utf-8")
    verify = command_run.CommandRegistry.verify

    def late(self: Any, bot_id: str, name: str) -> Any:
        record = verify(self, bot_id, name)
        script.write_text("print('swapped')\n", encoding="utf-8")
        return record

    monkeypatch.setattr(command_run.CommandRegistry, "verify", late)
    assert fund.run("hello")["error"]["code"] == "COMMAND_CHANGED"
    assert sent == [] and job_rows(fund.main_home) == []


# -- a restart of the main -------------------------------------------------------------------------


def test_a_restart_of_the_main_leaves_the_run_to_recovery(fund: Fund) -> None:
    on, off = fund.tmp / "on", fund.tmp / "off"
    fund.command("wait", WAIT, args=(str(on), str(off)))
    fund.command("hello", HELLO)
    fund.schedule("wait")
    fund.schedule("hello", "main")
    runner, started, end = fund.start("wait", poll=0.05)
    _until(on.exists)
    runner.shutdown()  # the main stops; the program goes on
    left = end()
    assert left["status"] == "running" and left["job_id"]
    again = Runner(fund.main_home, _now)
    assert again.repair() == 0
    assert fund.last()["status"] == "running"
    # the bot still runs: another of its schedules does not start beside it
    busy = fund.run("hello")
    assert (busy["status"], busy["reason"]) == ("skipped", "overlap")
    off.write_text("off")
    main = fund.recovery()

    def replayed() -> bool:
        recovery.replay(main)
        return bool(fund.recovery().registry.get(left["job_id"])["state"] == "succeeded")

    _until(replayed)
    runs = ScheduleStore(fund.main_home, _now).runs("ops", "wait5")
    assert [(r["run_id"], r["status"], r["exit_code"]) for r in runs] == [
        (started["run_id"], "ok", 0)
    ]
    assert "waited" in fund.log(started["run_id"])
    assert fund.spool() == []
    assert fund.run("hello")["status"] == "ok"


def test_the_next_run_of_the_bot_takes_an_end_nobody_took(fund: Fund) -> None:
    """``schedules daemon`` has no replay: the run that follows asks about the one left open."""
    on, off = fund.tmp / "on", fund.tmp / "off"
    fund.command("wait", WAIT, args=(str(on), str(off)))
    fund.schedule("wait")
    runner, started, end = fund.start("wait", poll=0.05)
    _until(on.exists)
    runner.shutdown()
    end()
    off.write_text("off")
    _until(lambda: not fund.jobs._procs)
    assert fund.run("wait")["status"] == "ok"
    runs = {r["run_id"]: r["status"] for r in ScheduleStore(fund.main_home, _now).runs("ops")}
    assert runs[started["run_id"]] == "ok"


def test_a_new_bot_never_gets_the_log_of_a_deleted_one(fund: Fund) -> None:
    on, off = fund.tmp / "on", fund.tmp / "off"
    fund.command("wait", WAIT, args=(str(on), str(off)))
    fund.schedule("wait")
    runner, started, end = fund.start("wait", poll=0.05)
    _until(on.exists)
    runner.shutdown()
    end()
    store = BotStore(fund.main_home, _now)
    store.delete("ops", purge=True)
    store.create("ops", name="Ops")
    off.write_text("off")
    main = fund.recovery()
    _until(lambda: recovery.replay(main) == [])
    assert ScheduleStore(fund.main_home, _now).runs("ops") == []
    assert not run_log_file(bots_root(fund.main_home), "ops", started["run_id"]).exists()


def test_a_bundle_of_another_run_or_bot_is_refused(tmp_path: Path) -> None:
    out = tmp_path / "result.tar"
    outcome = command_job._outcome("ok", exit_code=0, log="x")
    command_job.export(_spec(), outcome, out)
    assert importer.read_command(out, "ops", "hello", RUN_ID)["status"] == "ok"
    for named in (("qa", "hello", RUN_ID), ("ops", "other", RUN_ID), ("ops", "hello", "h.x")):
        with pytest.raises(ConfigError, match="is not the one of run"):
            importer.read_command(out, *named)
    for bad in ({"status": "great"}, {"exit_code": True}, {"log": 1}, {"error": {"code": 1}}):
        command_job.export(_spec(), {**outcome, **bad}, out)
        with pytest.raises(ConfigError, match="malformed"):
            importer.read_command(out, "ops", "hello", RUN_ID)


# -- the worker's own check ------------------------------------------------------------------------

RUN_ID = "hello5.20261122T050000Z"


def _file(name: str = "a.py", data: bytes = b"x = 1\n", sha: str | None = None) -> dict[str, str]:
    digest = hashlib.sha256(data).hexdigest() if sha is None else sha
    return {"name": name, "sha256": digest, "content": base64.b64encode(data).decode()}


def _spec(sleep: float = 0, **fields: Any) -> dict[str, Any]:
    return {
        "kind": "bots command",
        "bot_id": "ops",
        "command_id": "hello",
        "run_id": RUN_ID,
        "program": os.path.basename(sys.executable),
        "args": ["-c", f"import time; time.sleep({sleep})"],
        "files": [_file()],
        "env": {"REGION": "eu"},
        "timeout_s": 60,
        **fields,
    }


def test_the_worker_takes_a_good_spec() -> None:
    clean = rules.check_spec(_spec())
    assert (clean["datasets"], clean["plugins"]) == ([], [])
    big = [_file(f"f{i}.py", b"x" * command_spec.MAX_FILE_BYTES) for i in range(2)]
    rules.check_spec(_spec(files=big, timeout_s=6 * 3600))


BIG = b"x" * (command_spec.MAX_FILE_BYTES + 1)


@pytest.mark.parametrize(
    "fields",
    [
        {"program": "/bin/sh"},
        {"program": "../sh"},
        {"program": "..\\sh"},
        {"program": ".."},
        {"program": "-sh"},
        {"program": ""},
        {"program": "sh\n"},
        {"files": [_file("../a.py")]},
        {"files": [_file("/tmp/a.py")]},  # noqa: S108
        {"files": [_file(".bashrc")]},
        {"files": [_file("a\x00.py")]},
        {"files": [_file("a.py"), _file("A.py")]},
        {"files": [_file(sha="0" * 64)]},
        {"files": [_file(sha="x")]},
        {"files": [_file(data=BIG)]},
        {"files": [{**_file(), "content": "!!"}]},
        {"files": [{**_file(), "mode": "0777"}]},
        {"files": [_file(f"f{i}.py") for i in range(17)]},
        {"files": {"a.py": "x"}},
        {"env": {"LD_PRELOAD": "/tmp/x.so"}},  # noqa: S108
        {"env": {"DYLD_INSERT_LIBRARIES": "x"}},
        {"env": {"PATH": "/tmp"}},  # noqa: S108
        {"env": {"Path": "/tmp"}},  # noqa: S108
        {"env": {"HOME": "/tmp"}},  # noqa: S108
        {"env": {"VT_HOME": "/tmp"}},  # noqa: S108
        {"env": {"VT_RUN_ID": "x"}},
        {"env": {"A=B": "x"}},
        {"env": {"BROKER_TOKEN": "x"}},
        {"env": {"REGION": "sk-0000"}},
        {"env": {"REGION": "a\x00b"}},
        {"env": {"REGION": 1}},
        {"env": {f"N{i}": "x" for i in range(17)}},
        {"args": "-c"},
        {"args": ["x"] * 65},
        {"args": ["password=hunter2"]},
        {"timeout_s": 6 * 3600 + 1},
        {"timeout_s": 0},
        {"timeout_s": True},
        {"timeout_s": "60"},
        {"bot_id": "../ops"},
        {"command_id": "a b"},
        {"run_id": "../../x"},
        {"shell": True},
        {"cwd": "/"},
        {"secret_env": ["X"]},
        {"argv": ["backtest"]},
    ],
)
def test_the_worker_refuses_a_bad_spec(fields: dict[str, Any]) -> None:
    with pytest.raises(ConfigError):
        rules.check_spec(_spec(**fields))


def test_a_missing_field_is_refused_and_the_kind_has_no_argv_form() -> None:
    for key in command_spec.SPEC_FIELDS:
        with pytest.raises(ConfigError):
            rules.check_spec({k: v for k, v in _spec().items() if k != key})
    for call in (
        rules.options,
        lambda k: rules.build_argv(k, {}),
        lambda k: rules.parse_argv(k, []),
    ):
        with pytest.raises(ConfigError, match="placed by its schedule"):
            call("bots command")


def test_the_worker_checks_over_the_wire_and_runs_a_job_id_once(fund: Fund) -> None:
    bad = _spec(files=[_file("../../evil.py")])
    with pytest.raises(client.WorkerRefused) as refused:
        client.submit(fund.main_home, fund.node, "jb_0000000000cc", bad)
    assert refused.value.status == 422 and fund.spool() == []
    job_id = "jb_0000000000dd"
    client.submit(fund.main_home, fund.node, job_id, _spec(sleep=1))
    # the same job id with another bot's spec starts nothing: it is the first job
    other = _spec(bot_id="qa", args=["-c", "open('ran-twice', 'w')"])
    assert client.submit(fund.main_home, fund.node, job_id, other)["job_id"] == job_id
    folder = fund.worker_home / "node" / "spool" / job_id
    assert json.loads((folder / "job.json").read_text())["command"]["bot_id"] == "ops"
    assert (folder / "work").stat().st_mode & 0o777 == 0o700
    view = _until(
        lambda: (v := client.status(fund.main_home, fund.node, job_id))["state"] != "running" and v
    )
    assert view["envelope"]["data"]["bot_id"] == "ops" and not list(folder.rglob("ran-twice"))


# -- the job's process -----------------------------------------------------------------------------

TREE = (
    "import os, subprocess, sys, time\n"
    "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
    "open(sys.argv[1], 'w').write(f'{os.getpid()} {child.pid}')\n"
    "time.sleep(60 if sys.argv[2] == 'stay' else 0)\n"
)


def _gone(pid: int) -> bool:
    """True once the process ended (a zombie that waits for its parent counts)."""
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0]
    except (FileNotFoundError, ProcessLookupError):
        return True
    return state == "Z"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="reads /proc")
@pytest.mark.parametrize("how", ["ends", "killed"])
def test_no_process_of_the_command_outlives_its_job(fund: Fund, tmp_path: Path, how: str) -> None:
    pids_file = tmp_path / "pids"
    data = TREE.encode()
    spec = _spec(
        files=[_file("tree.py", data)],
        args=["tree.py", str(pids_file), "stay" if how == "killed" else "go"],
    )
    job_id = "jb_0000000000ee"
    client.submit(fund.main_home, fund.node, job_id, spec)
    pids = _until(lambda: pids_file.exists() and pids_file.read_text().split())
    if how == "killed":  # the job's process is killed: it stops nothing itself
        _until((fund.jobs.folder / job_id / command_job.GROUP_FILE).exists)
        fund.jobs._procs[job_id].send_signal(signal.SIGKILL)
    _until(lambda: all(_gone(int(pid)) for pid in pids))


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the limit is Linux's")
def test_the_program_cannot_raise_its_memory_limit(fund: Fund) -> None:
    fund.command(
        "limit", "import resource\nprint('limit', *resource.getrlimit(resource.RLIMIT_DATA))\n"
    )
    fund.schedule("limit")
    text = fund.log(fund.run("limit")["run_id"])
    soft, hard = next(li for li in text.splitlines() if li.startswith("limit ")).split()[1:]
    assert soft == hard == str(fund.jobs.memory_mib << 20)


# -- the flag at the worker ------------------------------------------------------------------------


@mock.patch.dict(os.environ)  # serve sets VT_REMOTE and more for its own process
def test_only_the_flag_at_the_worker_turns_commands_on(
    fund: Fund, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.cli.commands import serve

    seen: list[str | None] = []
    monkeypatch.setattr(serve, "_uvicorn", lambda *_a, **_k: seen.append(os.environ.get(FLAG)))
    base = ("serve", "--node", "--host", "127.0.0.1", "--port", "8799")
    assert fund.worker("serve", "--accept-commands", "--json").code == 1
    monkeypatch.setenv(FLAG, "1")
    out = fund.worker(*base)
    assert "ACCEPTED" not in out.stderr and seen == [None]  # an inherited value counts for nothing
    out = fund.worker(*base, "--accept-commands")
    assert "ACCEPTED" in out.stderr and seen == [None, "1"]
    monkeypatch.delenv("VT_NODE")
    assert readiness.accepts() == []


FLAG = readiness.COMMANDS_ENV


def test_a_spec_from_a_changed_definition_is_refused(fund: Fund) -> None:
    """The registry file edited by hand: the pin no longer matches, so nothing is built."""
    fund.command("hello", HELLO)
    path = bots_root(fund.main_home) / ".schedules" / "commands" / "ops.json"
    path.write_text(path.read_text().replace('"timeout_seconds": 300', '"timeout_seconds": 301'))
    with pytest.raises(BotError, match="outside vth"):
        command_run.CommandRegistry(fund.main_home, _now).verify("ops", "hello")
