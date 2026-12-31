"""Dispatch over loopback: a main and a worker home on one machine (DIST-04).

The worker serves its node routes with uvicorn on 127.0.0.1; the main pairs with it and runs
``backtest --on`` and ``alphas setup --run --on``. Run these with a hard memory cap:
``systemd-run --user --scope -p MemoryMax=2G -p MemorySwapMax=0``.
"""

from __future__ import annotations

import json
import shutil
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tests.services.two_homes import TwoHomes, fake_python, job_rows, ok
from vector_trading.services import data_fingerprint
from vector_trading.services.dispatch import client, dispatcher, readiness, rules
from vector_trading.services.job_registry import JobRegistry
from vector_trading.services.remote import node_client, nodes, pairing, remote_dir
from vector_trading.services.remote.store import RemoteStore
from vector_trading.services.store import Store

RUN = ("backtest", "-a", "sample_momentum", "-d", "sample_panel")
SECRETS = ("SECRET-KEY-BYTES-0001", "SECRET-ACCOUNT-0002", "SECRET-ENV-KEY-0003")
WORKER_MARK = "SECRET-WORKER-KEY-0004"


@pytest.fixture
def homes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TwoHomes]:
    # The worker is a thread of this process, so how soon it answers is a matter of the machine:
    # no test here is about the 10 s after which a main reports a worker that does not answer.
    monkeypatch.setattr(node_client, "TIMEOUT_SECONDS", 60.0)
    made = TwoHomes(tmp_path, monkeypatch)
    try:
        yield made
    finally:
        made.stop()


def _metrics(home: Path, run_id: str) -> dict[str, Any]:
    from vector_trading.services.settings import load_settings

    store = Store(load_settings({"VT_HOME": str(home)}).ensure().db_path)
    try:
        metrics: dict[str, Any] = store.get_run(run_id)["metrics"]
        return metrics
    finally:
        store.close()


def test_a_backtest_runs_on_the_worker_and_its_run_is_imported(homes: TwoHomes) -> None:
    data = ok(homes.main(*RUN, "--on", "worker-box", "--json"))
    where = data["dispatch"]
    assert where["worker_id"] == homes.node["id"]
    assert where["placement"] == "named by you: worker-box"
    assert where["imported"] == {"run_id": data["run_id"], "imported": True}
    # the main holds the run now, with the metrics the worker computed
    shown = ok(homes.main("runs", "show", data["run_id"], "--json"))
    assert shown["run"]["metrics"] == _metrics(homes.worker_home, data["run_id"])
    local = ok(homes.main(*RUN, "--rerun", "--json"))
    assert local["metrics"] == data["metrics"]
    # the dataset was sent with its fingerprint, the spool is empty, the job row tells the story
    sent = homes.worker_home / "data" / "sample_panel.parquet"
    main_file = homes.main_home / "data" / "sample_panel.parquet"
    assert data_fingerprint.fingerprint(sent) == data_fingerprint.fingerprint(main_file)
    assert homes.spool() == []
    (row,) = [r for r in job_rows(homes.main_home) if r["id"] == where["job_id"]]
    assert (row["state"], row["worker_id"], row["target"]) == (
        "succeeded",
        homes.node["id"],
        homes.node["id"],
    )
    assert (row["placement"], row["result_ref"], row["progress"]) == (
        "named by you: worker-box",
        data["run_id"],
        100.0,
    )


def test_a_second_import_of_the_same_run_changes_nothing(homes: TwoHomes) -> None:
    first = ok(homes.main(*RUN, "--on", "worker-box", "--json"))
    again = ok(homes.main(*RUN, "--on", "worker-box", "--json"))  # the worker reuses its run
    assert again["run_id"] == first["run_id"]
    assert again["dispatch"]["imported"] == {"run_id": first["run_id"], "imported": False}


def test_auto_takes_the_only_ready_worker_and_text_says_where(homes: TwoHomes) -> None:
    out = homes.main(*RUN, "--on", "auto")
    assert out.code == 0, out.stderr
    assert "placement: only ready worker: worker-box" in out.stderr
    assert f"ran on worker-box ({homes.node['id']})" in out.stdout


def test_no_credential_reaches_the_worker(homes: TwoHomes, monkeypatch: pytest.MonkeyPatch) -> None:
    connectors = homes.main_home / "connectors"
    connectors.mkdir()
    (connectors / "key").write_text(SECRETS[0])
    (connectors / "acme-main.enc").write_text(SECRETS[1])
    # Both homes share this test's process environment, so the env key is checked on the
    # child in test_dispatch_node; here the third secret sits in an account file.
    (connectors / "acme-paper.enc").write_text(SECRETS[2])
    token = nodes.node_store(homes.main_home).token(homes.node["id"])
    assert token is not None
    sent: list[str] = []
    submit = client.submit

    def spy(home: Path, node: dict[str, Any], job_id: str, spec: dict[str, Any]) -> Any:
        import json

        sent.append(json.dumps(spec))
        return submit(home, node, job_id, spec)

    monkeypatch.setattr(client, "submit", spy)
    ok(homes.main(*RUN, "--on", "worker-box", "--json"))
    assert sent
    for text in sent:
        assert not any(secret in text for secret in SECRETS)
    for path in homes.worker_files():
        content = path.read_bytes()
        for secret in (*SECRETS, token):
            assert secret.encode() not in content, path
    assert not (homes.worker_home / "connectors").exists()


def test_a_cancel_from_another_process_reaches_the_worker(homes: TwoHomes, tmp_path: Path) -> None:
    homes.jobs.python = fake_python(tmp_path)
    registry = JobRegistry(homes.main_settings.data_dir)
    job_id, _ = registry.open(command="backtest", argv=[], stdin=None, kind="stream", caller="user")
    registry.place(job_id, homes.node["id"], "named by you: worker-box")
    spec = {"kind": "backtest", "argv": ["backtest", "--alpha", "x"], "files": {}}
    client.submit(homes.main_home, homes.node, job_id, spec)
    other = JobRegistry(homes.main_settings.data_dir)  # as `vth jobs cancel` in another process
    seen: list[str] = []

    class Hooks(dispatcher.Hooks):
        def sleep(self, seconds: float) -> None:
            job = registry.get(job_id)
            seen.append(str(job and job["state"]))
            if len(seen) == 3:
                other.request_cancel(job_id)
            time.sleep(seconds)

    view = dispatcher.follow(homes.main_home, homes.node, registry, job_id, Hooks(poll=0.1))
    assert view["state"] == "cancelled" and view["error"]["code"] == "CANCELLED"
    assert "running" in seen


def test_a_silent_worker_is_unverifiable_then_lost(homes: TwoHomes, tmp_path: Path) -> None:
    homes.jobs.python = fake_python(tmp_path)
    registry = JobRegistry(homes.main_settings.data_dir, stale=0.3)
    job_id, _ = registry.open(command="backtest", argv=[], stdin=None, kind="stream", caller="user")
    registry.place(job_id, homes.node["id"], "named by you: worker-box")
    spec = {"kind": "backtest", "argv": ["backtest", "--alpha", "x"], "files": {}}
    client.submit(homes.main_home, homes.node, job_id, spec)
    health: list[str | None] = []

    class Hooks(dispatcher.Hooks):
        def sleep(self, seconds: float) -> None:
            job = registry.get(job_id)
            health.append(job and job["health"])
            if len(health) == 2:
                homes.stop()  # the worker goes away mid-job
            time.sleep(seconds)

    with pytest.raises(dispatcher.JobLost, match="unverifiable"):
        dispatcher.follow(
            homes.main_home, homes.node, registry, job_id, Hooks(poll=0.2, lost_after=1.5)
        )
    assert "unverifiable" in health  # first unverifiable, never "stopped"
    job = registry.get(job_id)
    assert job is not None and (job["state"], job["error"]["code"]) == ("lost", "LOST")


def test_a_result_that_fails_its_hash_is_not_imported_and_stays_in_the_spool(
    homes: TwoHomes, monkeypatch: pytest.MonkeyPatch
) -> None:
    ok(homes.main(*RUN, "--on", "worker-box", "--json"))  # the dataset is on the worker now
    monkeypatch.setattr(dispatcher.data_fingerprint, "content_sha256", lambda path: "0" * 64)
    out = homes.main(*RUN, "--rerun", "--on", "worker-box", "--json")
    assert out.code == 1
    assert "does not match the hash" in out.json()["error"]["message"]
    assert len(homes.spool()) == 1
    failed = [r for r in job_rows(homes.main_home) if r["state"] == "failed"]
    assert len(failed) == 1 and failed[0]["worker_id"] == homes.node["id"]


def test_a_named_worker_that_does_not_answer_is_refused_not_swapped(homes: TwoHomes) -> None:
    homes.stop()
    out = homes.main(*RUN, "--on", "worker-box", "--json")
    assert out.code == 1
    message = out.json()["error"]["message"]
    assert "cannot take this backtest: unverifiable" in message
    assert "it was not checked, so nothing is known missing there" in message
    assert job_rows(homes.main_home) == []  # nothing was placed


# -- the job page's data: log tail, result hash, starts (UX11-03) ----------------------------------


def test_jobs_show_has_the_workers_log_and_the_imported_hash(homes: TwoHomes) -> None:
    data = ok(homes.main(*RUN, "--on", "worker-box", "--json"))
    job_id = data["dispatch"]["job_id"]
    shown = ok(homes.main("jobs", "show", job_id, "--log", "--json"))
    assert (shown["starts"], shown["failed_starts"], shown["start_error"]) == (1, 0, None)
    assert shown["result_sha256"] is not None and len(shown["result_sha256"]) == 64
    assert shown["imported_at"] is not None
    log = shown["log"]
    assert log and all(set(x) == {"at", "text", "error"} for x in log)
    assert len(log) <= 200
    assert not any(x["error"] for x in log)
    plain = ok(homes.main("jobs", "show", job_id, "--json"))
    assert "log" not in plain and plain["result_sha256"] == shown["result_sha256"]
    text = homes.main("jobs", "show", job_id, "--log").stdout
    assert shown["result_sha256"] in text and log[-1]["text"] in text
    listed = ok(
        homes.main("jobs", "list", "--worker", "worker-box", "--kind", "backtest", "--json")
    )
    assert [j["id"] for j in listed["items"]] == [job_id]
    assert ok(homes.main("jobs", "list", "--worker", "main", "--json"))["items"] == []
    assert ok(homes.main("jobs", "list", "--kind", "optimize", "--json"))["items"] == []


def test_a_start_the_worker_does_not_take_is_sent_again(
    homes: TwoHomes, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.services.remote import node_client

    monkeypatch.setattr(dispatcher.Hooks, "start_wait", 0.0)
    submit = client.submit
    tries: list[str] = []

    def flaky(home: Path, node: dict[str, Any], job_id: str, spec: dict[str, Any]) -> Any:
        tries.append(job_id)
        if len(tries) == 1:
            raise node_client.NodeUnreachable("worker did not answer (ConnectError)")
        if len(tries) == 2:
            raise client.WorkerRefused("BUSY", "the worker runs another job", 409)
        return submit(home, node, job_id, spec)

    monkeypatch.setattr(client, "submit", flaky)
    data = ok(homes.main(*RUN, "--on", "worker-box", "--json"))
    job_id = data["dispatch"]["job_id"]
    shown = ok(homes.main("jobs", "show", job_id, "--json"))
    assert (shown["state"], shown["starts"], shown["failed_starts"]) == ("succeeded", 3, 2)
    assert shown["start_error"]["code"] == "BUSY"
    assert tries == [job_id] * 3


def test_a_job_that_fails_three_starts_fails(
    homes: TwoHomes, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.services.remote import node_client

    monkeypatch.setattr(dispatcher.Hooks, "start_wait", 0.0)

    def down(home: Path, node: dict[str, Any], job_id: str, spec: dict[str, Any]) -> Any:
        raise node_client.NodeUnreachable("worker did not answer (ConnectError)")

    monkeypatch.setattr(client, "submit", down)
    out = homes.main(*RUN, "--on", "worker-box", "--json")
    assert out.code == 1
    assert "did not take job" in out.json()["error"]["message"]
    (row,) = job_rows(homes.main_home)
    shown = ok(homes.main("jobs", "show", row["id"], "--json"))
    assert (shown["state"], shown["error"]["code"]) == ("failed", "START_FAILED")
    assert (shown["starts"], shown["failed_starts"]) == (3, 3)


def test_a_refusal_a_new_start_would_get_too_is_not_sent_again(
    homes: TwoHomes, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    def full(home: Path, node: dict[str, Any], job_id: str, spec: dict[str, Any]) -> Any:
        calls.append(job_id)
        raise client.WorkerRefused("SPOOL_FULL", "results wait in the worker's spool", 507)

    monkeypatch.setattr(client, "submit", full)
    out = homes.main(*RUN, "--on", "worker-box", "--json")
    assert out.code == 1 and len(calls) == 1
    shown = ok(homes.main("jobs", "show", calls[0], "--json"))
    assert (shown["starts"], shown["failed_starts"]) == (1, 1)


# -- an alpha's setup on a worker: the whole matrix as one job (UX11-27) ----------------------------

SETUP = (
    "alphas",
    "setup",
    "sample_momentum",
    "-d",
    "sample_panel",
    "--grid",
    "lookback=10..12",
    "--mode",
    "grid",
    "--run",
)


def _bundles(monkeypatch: pytest.MonkeyPatch, folder: Path) -> list[Path]:
    """Keep a copy of each result bundle the main imports (the dispatcher removes its own)."""
    from vector_trading.services.dispatch import importer

    kept: list[Path] = []
    real = importer.import_run

    def spy(store: Any, bundle: Path) -> dict[str, Any]:
        copy = folder / f"bundle-{len(kept)}.tar"
        shutil.copy(bundle, copy)
        kept.append(copy)
        return real(store, bundle)

    monkeypatch.setattr(importer, "import_run", spy)
    return kept


def _main_store(homes: TwoHomes) -> Store:
    return Store(homes.main_settings.db_path)


def test_a_three_trial_setup_runs_on_the_worker_and_its_runs_are_imported(
    homes: TwoHomes,
) -> None:
    data = ok(homes.main(*SETUP, "--on", "worker-box", "--json"))
    where = data["dispatch"]
    assert (where["worker_id"], where["placement"]) == (
        homes.node["id"],
        "named by you: worker-box",
    )
    run = data["run"]
    assert run["trials"] == 3 and len(run["runs"]) == 3
    (cell,) = run["cells"]
    assert cell["status"] == "done" and cell["trials"] == 3 and cell["run_id"] in run["runs"]
    imported = where["imported"]
    assert imported["imported"] is True
    assert [r["run_id"] for r in imported["runs"]] == run["runs"]
    assert all(r["imported"] for r in imported["runs"])
    # every run is in the main's store now, with the worker's metrics and the resolved setup
    for run_id in run["runs"]:
        shown = ok(homes.main("runs", "show", run_id, "--json"))["run"]
        assert shown["metrics"] == _metrics(homes.worker_home, run_id)
    store = _main_store(homes)
    try:
        record = store.get_run(cell["run_id"])["request"]["setup"]
    finally:
        store.close()
    assert record["source_hash"] == data["spec"]["source_hash"]
    assert record["params"]["lookback"] in (10, 11, 12)
    assert homes.spool() == []
    (row,) = [r for r in job_rows(homes.main_home) if r["id"] == where["job_id"]]
    assert (row["command"], row["state"], row["worker_id"]) == (
        "alphas setup",
        "succeeded",
        homes.node["id"],
    )
    assert "--on" not in row["argv"] and row["argv"][:3] == ["alphas", "setup", "sample_momentum"]


def test_the_cells_of_the_matrix_are_forwarded_from_the_worker(homes: TwoHomes) -> None:
    out = homes.main(*SETUP, "--on", "worker-box", "--ndjson")
    assert out.code == 0, out.stderr
    lines = [json.loads(line) for line in out.stdout.splitlines() if line.strip()]
    cells = [x for x in lines if x.get("event") == "cell"]
    assert cells and cells[-1]["cell"]["status"] == "done" and cells[-1]["cell"]["trials"] == 3
    keys = {c["key"] for c in cells}
    final = lines[-1]["data"]
    assert keys == {c["key"] for c in final["run"]["cells"]}
    assert [x["event"] for x in lines if x.get("event") == "finished"] == ["finished"]
    # each change of a cell is forwarded once
    seen = [(c["key"], json.dumps(c["cell"], sort_keys=True)) for c in cells]
    assert len(seen) == len(set(seen))
    text = homes.main(*SETUP, "--on", "worker-box")
    assert text.code == 0, text.stderr
    assert "3 trials, 3 runs stored" in text.stdout
    assert f"ran on worker-box ({homes.node['id']})" in text.stdout


def test_a_reimport_of_the_setup_bundle_changes_nothing(
    homes: TwoHomes, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from vector_trading.services.dispatch import importer

    kept = _bundles(monkeypatch, tmp_path)
    data = ok(homes.main(*SETUP, "--on", "worker-box", "--json"))
    (bundle,) = kept
    found = importer.manifest(bundle)
    assert found["kind"] == "runs"
    assert [r["run_id"] for r in found["runs"]] == data["run"]["runs"]
    store = _main_store(homes)
    try:
        before = store.list_runs()[0]
        again = importer.import_run(store, bundle)
        assert again["imported"] is False
        assert [r["imported"] for r in again["runs"]] == [False, False, False]
        assert store.list_runs()[0] == before
    finally:
        store.close()
    # a second setup makes new runs on the worker; the first three stay as they were
    second = ok(homes.main(*SETUP, "--on", "worker-box", "--json"))
    assert second["dispatch"]["imported"]["imported"] is True
    assert not set(second["run"]["runs"]) & set(data["run"]["runs"])
    for run_id in data["run"]["runs"]:
        shown = ok(homes.main("runs", "show", run_id, "--json"))["run"]
        assert shown["metrics"] == _metrics(homes.worker_home, run_id)


def test_a_setup_bundle_whose_run_does_not_match_its_hash_imports_nothing(
    homes: TwoHomes, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import io
    import tarfile

    from vector_trading.errors import ConfigError
    from vector_trading.services.dispatch import importer

    kept = _bundles(monkeypatch, tmp_path)
    ok(homes.main(*SETUP, "--on", "worker-box", "--json"))
    (bundle,) = kept
    with tarfile.open(bundle) as tar:
        members = {
            m.name: tar.extractfile(m).read()  # type: ignore[union-attr]
            for m in tar.getmembers()
        }
    body = json.loads(members["run.json"])
    body["runs"][-1]["error"] = "changed on the way"
    members["run.json"] = json.dumps(body).encode()
    bad = tmp_path / "bad.tar"
    with tarfile.open(bad, "w") as tar:
        for name, content in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(content)
            tar.addfile(info, io.BytesIO(content))
    fresh = Store(tmp_path / "fresh.sqlite3")
    try:
        with pytest.raises(ConfigError, match="does not match its hash"):
            importer.import_run(fresh, bad)
        assert fresh.list_runs()[0] == 0  # all or nothing: not even the runs before it
        assert importer.import_run(fresh, bundle)["imported"] is True
        assert fresh.list_runs()[0] == 3
    finally:
        fresh.close()


def test_a_setup_on_a_worker_carries_no_credential(
    homes: TwoHomes, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import tarfile

    connectors = homes.main_home / "connectors"
    connectors.mkdir()
    (connectors / "key").write_text(SECRETS[0])
    (connectors / "acme-main.enc").write_text(SECRETS[1])
    token = nodes.node_store(homes.main_home).token(homes.node["id"])
    assert token is not None
    # a worker that holds venue credentials of its own takes no setup
    (homes.worker_home / "connectors").mkdir()
    (homes.worker_home / "connectors" / "key").write_text(WORKER_MARK)
    refused = homes.main(*SETUP, "--on", "worker-box", "--json")
    assert refused.code == 1 and "holds venue credentials" in refused.json()["error"]["message"]
    shutil.rmtree(homes.worker_home / "connectors")
    sent: list[str] = []
    submit = client.submit

    def spy(home: Path, node: dict[str, Any], job_id: str, spec: dict[str, Any]) -> Any:
        sent.append(json.dumps(spec))
        return submit(home, node, job_id, spec)

    monkeypatch.setattr(client, "submit", spy)
    kept = _bundles(monkeypatch, tmp_path)
    ok(homes.main(*SETUP, "--on", "worker-box", "--json"))
    (spec,) = [json.loads(text) for text in sent]
    assert set(spec) == {"kind", "argv", "files", "datasets", "plugins"}
    assert spec["kind"] == "alphas setup" and list(spec["files"]) == ["sample_momentum.py"]
    for text in sent:
        assert not any(secret in text for secret in (*SECRETS, token))
    for path in homes.worker_files():
        content = path.read_bytes()
        for secret in (*SECRETS, token, WORKER_MARK):
            assert secret.encode() not in content, path
    # the bundle holds the run rows and the alpha's source, nothing else
    (bundle,) = kept
    with tarfile.open(bundle) as tar:
        assert sorted(tar.getnames()) == ["manifest.json", "run.json"]
        body = json.loads(tar.extractfile("run.json").read())  # type: ignore[union-attr]
    assert set(body) == {"runs", "run_series", "run_steps", "run_artifacts", "alpha_sources"}
    (source,) = body["alpha_sources"]
    assert source["source"] == spec["files"]["sample_momentum.py"]
    for secret in (*SECRETS, token, WORKER_MARK):
        assert secret.encode() not in bundle.read_bytes()


def test_a_refused_setup_is_not_placed(homes: TwoHomes) -> None:
    out = homes.main(*SETUP, "--profile", "none", "--on", "worker-box", "--json")
    assert out.code == 1 and "is refused" in out.json()["error"]["message"]
    read = homes.main(*SETUP[:-1], "--on", "worker-box", "--json")
    assert read.code == 1 and "give --run too" in read.json()["error"]["message"]
    assert job_rows(homes.main_home) == []


# -- where a job may run, asked before it starts: the same answer as the start (jobs places) --------

PLUGIN = {"name": "vth-ta-extra", "version": "1.2.0"}
PLACES = ("jobs", "places", "setup", "--alpha", "sample_momentum", "--dataset", "sample_panel")


@pytest.fixture
def workers(
    homes: TwoHomes, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[TwoHomes, TwoHomes, dict[str, Any]]]:
    """One main with two workers for a job that needs a dataset and a plugin: the first worker has
    the plugin and not the dataset, the second (its node row is the third value) the dataset and
    not the plugin."""
    second = TwoHomes(tmp_path / "second", monkeypatch)
    try:
        code = RemoteStore(remote_dir(second.worker_home) / "remote.sqlite3").create_code(
            ttl_seconds=300, label="main", scope="worker"
        )
        node = node_client.add(homes.main_home, second.url, pairing.format_code(code.code), None)
        for file in (homes.main_home / "data").glob("sample_panel*"):
            shutil.copy(file, second.settings.data_dir)
        report = readiness.report

        def told(settings: Any) -> dict[str, Any]:
            plugins = [] if settings.home == second.worker_home else [{**PLUGIN, "kind": "source"}]
            return {**report(settings), "plugins": plugins}

        monkeypatch.setattr(readiness, "report", told)
        monkeypatch.setattr(readiness, "installed_plugins", lambda: [{**PLUGIN, "kind": "source"}])
        monkeypatch.setattr(rules, "plugin_versions", lambda sources: [PLUGIN])
        yield homes, second, node
    finally:
        second.stop()


def test_the_places_of_a_job_and_its_start_agree(
    workers: tuple[TwoHomes, TwoHomes, dict[str, Any]],
) -> None:
    homes, _, second = workers
    out = homes.main(*PLACES, "--json")
    data = ok(out)
    assert data["needs"]["plugins"] == [PLUGIN]
    (needed,) = data["needs"]["datasets"]
    rows = {w["id"]: w for w in data["workers"]}
    first = homes.node["id"]
    assert set(rows) == {first, second["id"]}
    assert (rows[first]["ok"], rows[first]["send"]) == (True, ["sample_panel"])
    assert rows[first]["missing_dataset"] == {**needed, "sent": True}
    assert rows[first]["missing_plugin"] is None
    assert (rows[second["id"]]["ok"], rows[second["id"]]["send"]) == (False, [])
    assert rows[second["id"]]["missing_dataset"] is None
    assert rows[second["id"]]["missing_plugin"] == {**PLUGIN, "has": None}
    assert job_rows(homes.main_home) == [] and homes.spool() == []
    assert not (homes.worker_home / "data" / "sample_panel.parquet").exists()  # nothing was sent

    # the start refuses the second worker with the same reasons, and auto takes the first
    refused = homes.main(*SETUP, "--on", second["id"], "--json")
    assert refused.code == 1
    assert refused.json()["error"]["details"]["reasons"] == {
        second["id"]: "; ".join(rows[second["id"]]["reasons"])
    }
    started = ok(homes.main(*SETUP, "--on", "auto", "--json"))
    assert started["dispatch"]["worker_id"] == first
    assert (homes.worker_home / "data" / "sample_panel.parquet").is_file()
    after = {w["id"]: w for w in ok(homes.main(*PLACES, "--json"))["workers"]}
    assert (after[first]["missing_dataset"], after[first]["send"]) == (None, [])


def test_the_places_of_a_job_tell_nothing_else_of_a_worker(
    workers: tuple[TwoHomes, TwoHomes, dict[str, Any]],
) -> None:
    homes, second_homes, second = workers
    walk = ("--source", "synthetic", "--market", "random-walk", "--symbols", "AAA")
    days = ("--interval", "1d", "--start", "2024-01-01", "--end", "2024-02-01")
    ok(homes.worker("data", "download", "--id", "secret_panel", *walk, *days, "--json"))
    second_homes.stop()  # its call ends in an error that names its address
    store = nodes.node_store(homes.main_home)
    held = store.list_nodes()
    out = homes.main(*PLACES, "--json")
    rows = {w["id"]: w for w in ok(out)["workers"]}
    silent = rows[second["id"]]
    assert (silent["state"], silent["checked"], silent["ok"]) == ("unverifiable", False, None)
    assert silent["missing_dataset"] is None and silent["missing_plugin"] is None
    assert silent["load"] is None and silent["reasons"] == []
    never = [str(homes.main_home), str(homes.worker_home), "127.0.0.1", "secret_panel", ".parquet"]
    for node, port in ((homes.node, homes.port), (second, second_homes.port)):
        token = store.token(node["id"])
        assert token is not None
        never += [f":{port}", token, node["public_key"]]
    text = homes.main(*PLACES)
    assert text.code == 0, text.stderr
    for shown in (out.stdout, text.stdout):
        assert not [word for word in never if word in shown]
    # asking is not a check: what the main knows of its workers stays as it was
    assert store.list_nodes() == held


def test_a_download_of_a_free_source_travels_as_its_places_say(homes: TwoHomes) -> None:
    argv = ("data", "download", "--id", "walk", "--source", "synthetic", "--market", "random-walk")
    argv += ("--symbols", "AAA", "--interval", "1d", "--start", "2024-01-01", "--end", "2024-02-01")
    ok(homes.main(*argv, "--json"))
    data = ok(homes.main("jobs", "places", "download", "--dataset", "walk", "--json"))
    assert data["needs"] == {
        "kind": "data download",
        "datasets": [],
        "plugins": [],
        "needs_login": False,
    }
    (row,) = data["workers"]
    assert (row["id"], row["ok"], row["missing_dataset"]) == (homes.node["id"], True, None)
    started = ok(homes.main(*argv, "--on", "auto", "--json"))
    assert started["dispatch"]["worker_id"] == homes.node["id"]
