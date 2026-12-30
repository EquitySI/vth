"""The progress of a click change of a Python package, a dataset and a profile from a paired page
(Spec 41 section 16 as changed by CCR-41-13): the job shows the stages, the notices and the lines
of pip in its log; a cancel stops a package before pip installs it and a dataset's download at its
next request, and a package that is installing can no longer be cancelled.

The package is ``test_plugin_versions_python``'s (real git and check child, pip faked at its one
process seam); the dataset is ``test_plugin_datasets``'s recipe with a recorded vendor; the profile
is ``test_plugin_profiles``'s. No network.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from test_plugin_change_progress import _plan, _valid
from test_plugin_changes import Held, host_validator
from test_plugin_datasets import DATASET, Vendor, _recipe, vendor  # noqa: F401
from test_plugin_manager import git_home  # noqa: F401
from test_plugin_profiles import SPOT, Shelf, shelf  # noqa: F401
from test_plugin_sources import Clock
from test_plugin_ui_session import APPLY, BASE, UI, Page, Terminal, pair, post
from test_plugin_versions_python import EXEC, World, world  # noqa: F401

from vector_trading.extensions import contracts
from vector_trading.server.app import create_app
from vector_trading.services import data as data_service
from vector_trading.services import downloads, plugin_datasets, plugin_lines
from vector_trading.services import plugin_manager as pm
from vector_trading.services.plugin_change_rules import Job, Refused
from vector_trading.services.plugin_changes import ChangeService
from vector_trading.services.plugin_sources import registry
from vector_trading.services.plugin_ui_session import UiSessions
from vector_trading.services.settings import Settings, load_settings

PREPARE = "/api/v1/plugins/changes/prepare"
DATASET_ITEM = f"equitysi/{DATASET}"


class Clicks:
    """A paired page whose change jobs wait until the test runs them."""

    def __init__(self, settings: Settings, held: Shelf | None) -> None:
        self.jobs = Held()
        timer = Clock()
        self.terminal = Terminal()
        sessions = UiSessions(clock=timer, wall=timer, present=lambda: True, tell=self.terminal)
        self.service = ChangeService(
            clock=timer, wall=timer, spawn=self.jobs, sources=lambda: registry.sources(),
            ui=sessions,
        )  # fmt: skip
        self.app = create_app(settings, web_dist=None, scheduler=False)
        self.app.state.plugin_changes = self.service
        self.page = Page(self.app, self.terminal, timer, held)
        self.session = ""

    def client(self) -> TestClient:
        return TestClient(self.app, base_url=BASE, client=("127.0.0.1", 50000))

    def start(self, ui: TestClient, kind: str, name: str) -> str:
        """Pair, review and apply; the job waits. Returns its id."""
        self.session = pair(ui, self.terminal)
        review = post(ui, PREPARE, {"kind": kind, "action": "install", "name": name})
        assert review.status_code == 200, review.text
        applied = post(ui, APPLY, {"confirm_id": review.json()["confirm_id"]})
        assert applied.status_code == 200, applied.text
        return str(applied.json()["job_id"])

    def job(self, ui: TestClient, job_id: str) -> dict[str, Any]:
        answer = ui.get(f"/api/v1/plugins/changes/jobs/{job_id}", headers=UI)
        assert answer.status_code == 200, answer.text
        document: dict[str, Any] = answer.json()
        assert host_validator("changeJob").is_valid(document), document
        return document


@pytest.fixture
def python_clicks(world: World, tmp_path: Path) -> Iterator[Clicks]:  # noqa: F811
    made = Clicks(load_settings({"VT_HOME": str(tmp_path / "vt")}).ensure(), None)
    with TestClient(made.app, base_url=BASE, client=("127.0.0.1", 50000)):
        yield made


@pytest.fixture
def copy_clicks(shelf: Shelf, vendor: Vendor) -> Iterator[Clicks]:  # noqa: F811
    shelf.release("dataset", DATASET, "1.0.0", {"dataset.json": _recipe()})
    shelf.release("profile", "simple-spot", "1.0.0", {"profile.yaml": SPOT})
    made = Clicks(shelf.settings, shelf)
    with TestClient(made.app, base_url=BASE, client=("127.0.0.1", 50000)):
        yield made


def _on_pip(monkeypatch: pytest.MonkeyPatch, step: str, then: Callable[[Path], None]) -> list[str]:
    """Each ``pip install`` writes a line to the job's sink, as real pip does; ``then`` runs at
    the ``step`` (``stage`` or ``install``) with its target folder. Returns the steps run."""
    inner = pm._run
    steps: list[str] = []

    def run(argv: list[str], **kw: Any) -> Any:
        if argv[1:4] == ["-m", "pip", "install"]:
            staged = "--target" in argv
            steps.append("stage" if staged else "install")
            line = plugin_lines.sink()
            assert line is not None, "a click change sends pip's lines to its job"
            line(f"Processing {argv[-1].partition(' @ ')[0]}")
            target = Path(argv[argv.index("--target") + 1]) if staged else Path()
            if steps[-1] == step:
                then(target)
        return inner(argv, **kw)

    monkeypatch.setattr(pm, "_run", run)
    return steps


def _version(world: World) -> str | None:  # noqa: F811
    dist = world.pip.installed(EXEC)
    return None if dist is None else str(dist.version)


# ------------------------------------------------------------------ a Python package


def test_a_package_job_shows_its_stages_and_the_lines_of_pip(
    python_clicks: Clicks,
    world: World,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    steps = _on_pip(monkeypatch, "none", lambda _t: None)
    with python_clicks.client() as ui:
        job_id = python_clicks.start(ui, "python", EXEC)
        python_clicks.jobs.run()
        job = python_clicks.job(ui, job_id)
    assert (job["state"], job["percent"], job["cancel"]) == ("succeeded", 100.0, "closed")
    assert steps == ["stage", "install"]
    labels = [line.partition(":")[0] for line in job["log"] if ": " in line]
    for stage in ("resolve", "inspect", "stage", "check", "install", "verify"):
        assert stage in labels, job["log"]
    assert job["log"].count(f"Processing {EXEC}") == 2
    assert job["download"] is None, "a package downloads no bars"
    assert _version(world) == "1.1.0"


def test_a_cancel_while_pip_stages_installs_nothing_and_removes_the_stage(
    python_clicks: Clicks,
    world: World,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stages: list[Path] = []
    job_id = ""

    def click_cancel(target: Path) -> None:
        stages.append(target)
        python_clicks.service.cancel(python_clicks.session, job_id)

    steps = _on_pip(monkeypatch, "stage", click_cancel)
    with python_clicks.client() as ui:
        job_id = python_clicks.start(ui, "python", EXEC)
        python_clicks.jobs.run()
        job = python_clicks.job(ui, job_id)
    assert (job["state"], job["cancel"], job["stage"]) == ("cancelled", "closed", "stage")
    assert steps == ["stage"], "pip install never ran"
    assert stages and not stages[0].exists(), "the stage folder is removed"
    assert _version(world) is None


def test_a_package_that_installs_can_no_longer_be_cancelled(
    python_clicks: Clicks,
    world: World,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    refusals: list[Refused] = []
    job_id = ""

    def click_cancel(_target: Path) -> None:
        with pytest.raises(Refused) as refused:
            python_clicks.service.cancel(python_clicks.session, job_id)
        refusals.append(refused.value)

    _on_pip(monkeypatch, "install", click_cancel)
    with python_clicks.client() as ui:
        job_id = python_clicks.start(ui, "python", EXEC)
        python_clicks.jobs.run()
        job = python_clicks.job(ui, job_id)
    assert [(r.code, r.reason) for r in refusals] == [("BUSY", "too_late")]
    assert job["state"] == "succeeded" and _version(world) == "1.1.0"


# ------------------------------------------------------------------ a dataset and a profile


def test_a_dataset_job_shows_the_download_and_its_requests(
    copy_clicks: Clicks,
    vendor: Vendor,  # noqa: F811
) -> None:
    with copy_clicks.client() as ui:
        job_id = copy_clicks.start(ui, "dataset", DATASET_ITEM)
        copy_clicks.jobs.run()
        job = copy_clicks.job(ui, job_id)
    assert (job["state"], job["percent"], job["stage"]) == ("succeeded", 100.0, "install")
    assert any(line.startswith("request: binance spot-usdt 1d") for line in job["log"])
    assert "install: downloading" in job["log"]
    assert any(line.startswith("install: AAAUSDT ") for line in job["log"]), job["log"]
    assert job["log"][-1].startswith(f"{DATASET}: downloaded")


def test_a_cancel_stops_a_download_at_its_next_request(
    copy_clicks: Clicks,
    vendor: Vendor,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    served = Vendor.__call__
    seen: list[float | None] = []
    job_id = ""

    def answer(self: Vendor, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/spot-usdt/bars" and not seen:
            seen.append(copy_clicks.service.job(copy_clicks.session, job_id).document()["percent"])
            copy_clicks.service.cancel(copy_clicks.session, job_id)
        return served(self, request)

    monkeypatch.setattr(Vendor, "__call__", answer)
    with copy_clicks.client() as ui:
        job_id = copy_clicks.start(ui, "dataset", DATASET_ITEM)
        copy_clicks.jobs.run()
        job = copy_clicks.job(ui, job_id)
    assert (job["state"], job["cancel"]) == ("cancelled", "closed"), job
    assert seen and seen[0] is not None and 20.0 <= seen[0] < 95.0
    assert len([r for r in vendor.requests if r.url.path == "/spot-usdt/bars"]) == 1
    assert not (copy_clicks.page.shelf.settings.data_dir / f"{DATASET}.parquet").exists()
    assert plugin_datasets.record_of(DATASET_ITEM) is None
    assert (job["download"]["requests_done"], job["download"]["rows"]) == (0, 0)
    assert (job["download"]["symbols"], job["download"]["skipped"]) == (None, None)


def _two_requests(*more: str) -> str:
    """Two requests of the recorded vendor, a symbol each; ``more`` are symbols it does not know."""
    row = json.loads(_recipe())["requests"][0]
    names = [["AAAUSDT"], ["BBBUSDT", *more]]
    return _recipe(requests=[{**row, "symbols": symbols} for symbols in names])


def _watched(clicks: Clicks, monkeypatch: pytest.MonkeyPatch, at: list[str]) -> list[Any]:
    """``download`` of the job ``at[0]`` at each request the vendor gets."""
    served = Vendor.__call__
    seen: list[Any] = []

    def answer(self: Vendor, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/spot-usdt/bars":
            seen.append(clicks.service.job(clicks.session, at[0]).document()["download"])
        return served(self, request)

    monkeypatch.setattr(Vendor, "__call__", answer)
    return seen


def test_a_dataset_job_counts_its_requests_and_rows(
    copy_clicks: Clicks,
    vendor: Vendor,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    copy_clicks.page.shelf.release("dataset", DATASET, "1.1.0", {"dataset.json": _two_requests()})
    at = [""]
    seen = _watched(copy_clicks, monkeypatch, at)
    with copy_clicks.client() as ui:
        at[0] = copy_clicks.start(ui, "dataset", DATASET_ITEM)
        before = copy_clicks.job(ui, at[0])["download"]
        copy_clicks.jobs.run()
        job = copy_clicks.job(ui, at[0])
    nothing = dict.fromkeys(("requests_done", "requests_total", "symbol", "symbols", "skipped"))
    assert before == {**nothing, "rows": 0}, "the download did not start"
    done = [row["requests_done"] for row in seen]
    assert done == sorted(done) and done[0] == 0 and len(set(done)) >= 2, seen
    assert {row["requests_total"] for row in seen} == {job["download"]["requests_total"]}
    assert [row["symbol"] for row in seen][:: len(seen) - 1] == ["AAAUSDT", "BBBUSDT"]
    counts = [row["rows"] for row in seen]
    assert counts == sorted(counts) and counts[-1] > 0
    assert {row["symbols"] for row in seen} == {row["skipped"] for row in seen} == {None}

    info = data_service.dataset_info(copy_clicks.page.shelf.settings, DATASET)
    end = job["download"]
    assert end["requests_done"] == end["requests_total"]
    assert (end["rows"], end["symbol"]) == (info["rows"], None)
    assert (end["symbols"], end["skipped"]) == (2, 0)
    assert sorted(job["result"]) == sorted(contracts.PLUGINS_CHANGE_FIELDS)


def test_a_cancel_that_comes_when_the_file_is_written_is_too_late(
    copy_clicks: Clicks,
    vendor: Vendor,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The file is there: the job ends as installed, never as a dataset without its record."""
    save = downloads.dataset_meta.save
    job_id = ""

    def saved(*args: Any, **kwargs: Any) -> Any:
        done = save(*args, **kwargs)
        copy_clicks.service.cancel(copy_clicks.session, job_id)
        return done

    monkeypatch.setattr(downloads.dataset_meta, "save", saved)
    with copy_clicks.client() as ui:
        job_id = copy_clicks.start(ui, "dataset", DATASET_ITEM)
        copy_clicks.jobs.run()
        job = copy_clicks.job(ui, job_id)
    assert (job["state"], job["cancel"]) == ("succeeded", "closed"), job
    assert plugin_datasets.record_of(DATASET_ITEM) is not None


def test_only_the_install_or_update_of_a_dataset_has_a_download() -> None:
    for kind, action in (("js", "install"), ("js", "update"), ("dataset", "remove")):
        job = Job("job-1", "s", _plan(kind, action))
        job.step("install", 50.0, "installing", rows=3)
        assert _valid(job)["download"] is None, (kind, action)
    for action in ("install", "update"):
        assert _valid(Job("job-1", "s", _plan("dataset", action)))["download"]["rows"] == 0


def test_the_symbol_of_a_download_is_cut_and_holds_no_control_character() -> None:
    """The symbol is the recipe's or the vendor's text: it is made safe to show."""
    job = Job("job-1", "s", _plan("dataset"))
    job.step("install", 50.0, rows=3, symbol="AAA\x07\x1b[31m" + "x" * 100)
    symbol = _valid(job)["download"]["symbol"]
    assert symbol.startswith("AAA") and symbol.isprintable(), symbol
    assert len(symbol) == 64


def test_a_symbol_without_data_is_counted_as_skipped(
    copy_clicks: Clicks,
    vendor: Vendor,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    served = Vendor.__call__

    def answer(self: Vendor, request: httpx.Request) -> httpx.Response:
        unknown = request.url.params.get("symbol") == "CCCUSDT"
        return httpx.Response(404) if unknown else served(self, request)

    monkeypatch.setattr(Vendor, "__call__", answer)
    recipe = _two_requests("CCCUSDT")
    copy_clicks.page.shelf.release("dataset", DATASET, "1.1.0", {"dataset.json": recipe})
    with copy_clicks.client() as ui:
        job_id = copy_clicks.start(ui, "dataset", DATASET_ITEM)
        copy_clicks.jobs.run()
        job = copy_clicks.job(ui, job_id)
    assert job["state"] == "succeeded", job
    assert (job["download"]["symbols"], job["download"]["skipped"]) == (2, 1)


def test_a_profile_job_shows_what_it_reads_and_writes(copy_clicks: Clicks) -> None:
    with copy_clicks.client() as ui:
        job_id = copy_clicks.start(ui, "profile", "equitysi/simple-spot")
        copy_clicks.jobs.run()
        job = copy_clicks.job(ui, job_id)
    assert (job["state"], job["percent"]) == ("succeeded", 100.0)
    assert job["log"][0] == "inspect: reading profile.yaml"
    assert any("market profile my_spot" in line for line in job["log"]), job["log"]
    assert job["download"] is None
