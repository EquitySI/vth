"""Click changes of a Python package and a dataset from a paired page (Spec 41 section 16 as
changed by CCR-41-11): ``prepare`` is the install front's dry run, ``apply`` installs the reviewed
catalog line and nothing else, and a removal or a pin works the same way as on the terminal.

The package is ``test_plugin_versions_python``'s (real git and check child, pip faked at its one
process seam); the dataset is ``test_plugin_datasets``'s recipe with a recorded vendor. No network.
"""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import test_plugin_harness_kind as harness
import test_plugin_versions_python as packages
from fastapi.testclient import TestClient
from test_plugin_datasets import DATASET, HOST, Vendor, _recipe, vendor  # noqa: F401
from test_plugin_harness_kind import shelf as harness_shelf  # noqa: F401
from test_plugin_manager import git_home  # noqa: F401
from test_plugin_profiles import ITEM as PROFILE
from test_plugin_profiles import SPOT, Shelf, shelf  # noqa: F401
from test_plugin_sources import Clock
from test_plugin_ui_session import (
    APPLY,
    BASE,
    UI,
    Page,
    make_page,
    pair,
    post,
    refused,
)
from test_plugin_versions_python import EXEC, World, _exec_line, world  # noqa: F401

from vector_trading.connectors.errors import ConnectorConfigError
from vector_trading.connectors.service import ConnectorService
from vector_trading.services import plugin_review_facts
from vector_trading.services.plugin_change_rules import audit_path
from vector_trading.services.settings import load_settings

PIN = "/api/v1/plugins/pin"
PREPARE = "/api/v1/plugins/changes/prepare"


@pytest.fixture
def python_page(world: World, tmp_path: Path) -> Iterator[Page]:  # noqa: F811
    settings = load_settings({"VT_HOME": str(tmp_path / "vt")}).ensure()
    made = make_page(settings, None, Clock())
    with TestClient(made.app, base_url=BASE, client=("127.0.0.1", 50000)):
        yield made


def _job(client: TestClient, answer: Any) -> dict[str, Any]:
    assert answer.status_code == 200, answer.text
    job = client.get(f"/api/v1/plugins/changes/jobs/{answer.json()['job_id']}", headers=UI)
    assert job.status_code == 200, job.text
    document: dict[str, Any] = job.json()
    return document


def _version(world: World) -> str | None:  # noqa: F811
    dist = world.pip.installed(EXEC)
    return None if dist is None else str(dist.version)


def test_the_paired_page_installs_a_python_package(python_page: Page, world: World) -> None:  # noqa: F811
    with python_page.client() as ui:
        refused(post(ui, PREPARE, {"kind": "python", "action": "install", "name": EXEC}),
                "not_ui_session")  # fmt: skip
        pair(ui, python_page.terminal)
        answer = post(ui, PREPARE, {"kind": "python", "action": "install", "name": EXEC})
        assert answer.status_code == 200, answer.text
        review = answer.json()["review"]
        assert (review["kind"], review["to_version"], review["runs_code"]) == (
            "execution", "1.1.0", True,
        )  # fmt: skip
        assert review["commit"] == world.commits["1.1.0"] and review["from_version"] is None
        assert _version(world) is None, "prepare installs nothing"
        job = _job(ui, post(ui, APPLY, {"confirm_id": answer.json()["confirm_id"]}))
    assert (job["state"], job["error"]) == ("succeeded", None), job
    assert job["result"]["after"] == {"version": "1.1.0", "commit": world.commits["1.1.0"]}
    assert _version(world) == "1.1.0"


def test_a_package_line_that_moved_after_the_review_is_refused(
    python_page: Page,
    world: World,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(world.source, "_clock", python_page.clock)
    with python_page.client() as ui:
        pair(ui, python_page.terminal)
        answer = post(ui, PREPARE, {"kind": "python", "action": "install", "name": EXEC})
        assert answer.status_code == 200, answer.text
        line = _exec_line(world, {"1.0.0": False, "1.1.0": False}, "1.1.0")
        line["versions"][1]["commit"] = world.commits["1.2.0"]
        world.publish([line], revision=2)
        python_page.clock.now += 61  # the catalog is read again at most once a minute
        refused(post(ui, APPLY, {"confirm_id": answer.json()["confirm_id"]}), "commit_moved")
    assert _version(world) is None


def test_the_paired_page_pins_and_removes_a_python_package(
    python_page: Page,
    world: World,  # noqa: F811
) -> None:
    with python_page.client() as ui:
        pair(ui, python_page.terminal)
        answer = post(ui, PREPARE, {"kind": "python", "action": "install", "name": EXEC})
        assert _job(ui, post(ui, APPLY, {"confirm_id": answer.json()["confirm_id"]}))["state"] == (
            "succeeded"
        )
        pinned = post(ui, PIN, {"kind": "python", "name": EXEC, "version": "1.1.0"})
        assert pinned.status_code == 200, pinned.text
        assert (pinned.json()["pinned"], pinned.json()["version"]) == (True, "1.1.0")
        refused(
            post(ui, PREPARE, {"kind": "python", "action": "update", "name": EXEC}),
            "pinned",
            "INVALID",
        )
        removal = post(ui, PREPARE, {"kind": "python", "action": "remove", "name": EXEC})
        assert removal.status_code == 200, removal.text
        assert removal.json()["review"]["from_version"] == "1.1.0"
        assert removal.json()["review"]["accounts"] == [], "an execution package has no account"
        assert removal.json()["review"]["accounts_error"] is None
        job = _job(ui, post(ui, APPLY, {"confirm_id": removal.json()["confirm_id"]}))
    assert job["state"] == "succeeded", job
    assert _version(world) is None


class _Entry:
    """The connector entry point of the installed distribution ``name``."""

    def __init__(self, name: str) -> None:
        self.dist = type("Dist", (), {"name": name})()


def test_the_review_of_a_removal_names_the_accounts_it_makes_unavailable(
    python_page: Page,
    world: World,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """As ``vth plugins remove`` does, and only for a removal: an install has neither field. A
    package that does not load cannot name its accounts, and can still be removed."""
    asked: list[str] = []
    unloaded: list[str] = []

    def accounts(_self: ConnectorService, plugin: str) -> list[str]:
        asked.append(plugin)
        if unloaded:
            raise ConnectorConfigError(unloaded[0])
        return ["binance-demo:try", "binance:main"]

    monkeypatch.setattr(ConnectorService, "accounts_of_plugin", accounts)
    removal = {"kind": "python", "action": "remove", "name": EXEC}
    with python_page.client() as ui:
        pair(ui, python_page.terminal)
        answer = post(ui, PREPARE, {"kind": "python", "action": "install", "name": EXEC})
        assert not {"accounts", "accounts_error"} & set(answer.json()["review"])
        _job(ui, post(ui, APPLY, {"confirm_id": answer.json()["confirm_id"]}))
        monkeypatch.setattr(
            plugin_review_facts.metadata, "entry_points", lambda **_kw: [_Entry(EXEC)]
        )
        named = post(ui, PREPARE, removal).json()["review"]
        unloaded.append(f"the plugin '{EXEC}' does not load: no module")
        unknown = post(ui, PREPARE, removal)
    assert asked == [EXEC, EXEC]
    assert (named["accounts"], named["accounts_error"]) == (
        ["binance-demo:try", "binance:main"],
        None,
    )
    assert unknown.status_code == 200, "the removal is the way out"
    assert unknown.json()["review"]["accounts"] == []
    assert "does not load" in unknown.json()["review"]["accounts_error"]
    assert _version(world) == "1.1.0", "a review removes nothing"


@pytest.fixture
def dataset_page(shelf: Shelf, vendor: Vendor) -> Iterator[Page]:  # noqa: F811
    shelf.release("dataset", DATASET, "1.0.0", {"dataset.json": _recipe()})
    made = make_page(shelf.settings, shelf, Clock())
    with TestClient(made.app, base_url=BASE, client=("127.0.0.1", 50000)):
        yield made


def test_the_review_of_a_profile_shows_the_file_that_apply_writes(
    shelf: Shelf,  # noqa: F811
    caplog: pytest.LogCaptureFixture,
) -> None:
    shelf.release("profile", "simple-spot", "1.0.0", {"profile.yaml": SPOT})
    made = make_page(shelf.settings, shelf, Clock())
    request = {"kind": "profile", "action": "install", "name": PROFILE}
    with TestClient(made.app, base_url=BASE, client=("127.0.0.1", 50000)), made.client() as ui:
        pair(ui, made.terminal)
        answer = post(ui, PREPARE, request)
        assert answer.status_code == 200, answer.text
        manifest = answer.json()["review"]["manifest"]
        assert manifest["path"] == str(shelf.settings.profiles_dir / "my_spot.yaml")
        assert not Path(manifest["path"]).exists()
        job = _job(ui, post(ui, APPLY, {"confirm_id": answer.json()["confirm_id"]}))
    assert job["state"] == "succeeded", job
    assert Path(manifest["path"]).read_bytes() == manifest["text"].encode()
    lines = audit_path().read_text(encoding="utf-8")
    assert '"step":"apply"' in lines.replace(" ", "")
    for secret in (manifest["path"], "my_spot", "taker_fee_bps"):
        assert secret not in lines, "the audit names the plugin, not its file"
        assert secret not in caplog.text
    assert "taker_fee_bps" not in str(job), "the file text is in the review only"


def test_the_paired_page_installs_a_dataset(dataset_page: Page, vendor: Vendor) -> None:  # noqa: F811
    item = f"equitysi/{DATASET}"
    parquet = dataset_page.shelf.settings.data_dir / f"{DATASET}.parquet"
    with dataset_page.client() as ui:
        refused(post(ui, PREPARE, {"kind": "dataset", "action": "install", "name": item}),
                "not_ui_session")  # fmt: skip
        pair(ui, dataset_page.terminal)
        answer = post(ui, PREPARE, {"kind": "dataset", "action": "install", "name": item})
        assert answer.status_code == 200, answer.text
        review = answer.json()["review"]
        assert (review["kind"], review["runs_code"]) == ("dataset", False)
        assert review["widened"]["hosts"] == [HOST]
        assert (review["manifest"]["requests"], review["manifest"]["symbols"]) == (1, 2)
        [asked] = review["manifest"]["recipe"]["requests"]
        assert (asked["symbols"], asked["group"]) == (["AAAUSDT", "BBBUSDT"], None)
        assert vendor.requests == [] and not parquet.exists(), "prepare sends nothing"
        job = _job(ui, post(ui, APPLY, {"confirm_id": answer.json()["confirm_id"]}))
    assert (job["state"], job["error"]) == ("succeeded", None), job
    assert parquet.is_file()
    assert {f"{r.url.scheme}://{r.url.host}" for r in vendor.requests} == {HOST}


# ------------------------------------------------------------------ the update of a chat harness


@pytest.mark.parametrize("kept", [True, False], ids=["compared", "not compared"])
def test_the_paired_page_names_what_an_update_of_a_harness_adds_and_installs_it(
    harness_shelf: World,  # noqa: F811
    tmp_path: Path,
    kept: bool,
) -> None:
    """The page asks for its yes on these names (CCR-41-41), so ``apply`` is that yes: the install
    does not stop a second time as the terminal does without ``--accept-changes``."""
    shop = harness_shelf
    made = make_page(load_settings({"VT_HOME": str(tmp_path / "vt")}).ensure(), None, Clock())
    first = str(packages._git(shop.repo, "rev-parse", "HEAD").stdout.strip())
    change = {"kind": "harness", "name": harness.PLUGIN}
    with made.client() as ui:
        pair(ui, made.terminal)
        review = post(ui, PREPARE, {**change, "action": "install"}).json()
        assert _job(ui, post(ui, APPLY, {"confirm_id": review["confirm_id"]}))["state"] == (
            "succeeded"
        )
        if not kept:
            shutil.rmtree(Path.home() / ".vector-trading" / "plugins" / "readme")
        files = harness.package_files(
            "1.1.0", f"harness/{harness.PLUGIN}/1.1.0",
            ('programs = ["demo-agent"]', 'programs = ["demo-agent", "other-agent"]'),
            (harness.SENDS, "Your words."),
        )  # fmt: skip
        commits = {"1.0.0": first, "1.1.0": packages._commit(shop.repo, files)}
        harness.publish(shop, harness.catalog_line(commits, "1.1.0"), revision=2)
        shutil.rmtree(shop.pip.tmp / "cache", ignore_errors=True)

        answer = post(ui, PREPARE, {**change, "action": "update"})
        assert answer.status_code == 200, answer.text
        review = answer.json()["review"]
        assert (review["from_version"], review["to_version"]) == ("1.0.0", "1.1.0")
        assert review["compared"] is kept
        nothing: dict[str, Any] = {"permissions": [], "hosts": [], "credentials": []}
        if kept:
            assert review["widened"] == {
                **nothing, "programs": ["other-agent"], "environment": [], "reads": [],
                "sends": {"old": harness.SENDS, "new": "Your words."},
            }  # fmt: skip
        else:
            assert review["widened"] == {
                **nothing, "programs": ["demo-agent", "other-agent"],
                "environment": ["DEMO_AGENT_CONFIG"], "reads": ["~/.demo-agent/settings.json: model"],
                "sends": {"old": None, "new": "Your words."},
            }  # fmt: skip
        job = _job(ui, post(ui, APPLY, {"confirm_id": answer.json()["confirm_id"]}))
        assert job["state"] == "succeeded", (job["error"], job["log"])
    done = shop.pip.installed(harness.PACKAGE)
    assert done is not None and done.version == "1.1.0"


def test_a_review_that_showed_nothing_new_is_no_yes_to_something_new(
    harness_shelf: World,  # noqa: F811
    tmp_path: Path,
) -> None:
    """Between the review and the click the manifest of the installed version went away: what the
    person saw had no box, so the install stops as on the terminal."""
    shop = harness_shelf
    made = make_page(load_settings({"VT_HOME": str(tmp_path / "vt")}).ensure(), None, Clock())
    first = str(packages._git(shop.repo, "rev-parse", "HEAD").stdout.strip())
    change = {"kind": "harness", "name": harness.PLUGIN}
    with made.client() as ui:
        pair(ui, made.terminal)
        review = post(ui, PREPARE, {**change, "action": "install"}).json()
        job = _job(ui, post(ui, APPLY, {"confirm_id": review["confirm_id"]}))
        assert job["state"] == "succeeded", (job["error"], job["log"])
        files = harness.package_files("1.1.0", f"harness/{harness.PLUGIN}/1.1.0")
        commits = {"1.0.0": first, "1.1.0": packages._commit(shop.repo, files)}
        harness.publish(shop, harness.catalog_line(commits, "1.1.0"), revision=2)
        shutil.rmtree(shop.pip.tmp / "cache", ignore_errors=True)
        review = post(ui, PREPARE, {**change, "action": "update"}).json()
        assert not any(review["review"]["widened"].values()) and review["review"]["compared"]
        shutil.rmtree(Path.home() / ".vector-trading" / "plugins" / "readme")
        job = _job(ui, post(ui, APPLY, {"confirm_id": review["confirm_id"]}))
    assert job["state"] == "failed" and "cannot be read" in str(job["error"]), job
    done = shop.pip.installed(harness.PACKAGE)
    assert done is not None and done.version == "1.0.0"
