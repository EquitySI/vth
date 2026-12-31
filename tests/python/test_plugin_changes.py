"""The one-click change API (Spec 41 section 16): the guard refuses every caller it can tell is not
the person's page on this machine, ``apply`` runs exactly the reviewed plan, and each ``prepare``,
``apply`` and ``pin`` call writes one audit line.

A JS plugin changes from any session of the local page. A Python package, a profile and a dataset
need a paired page (``test_plugin_ui_session``); here no page is paired, so they are refused with
``not_ui_session``.

Every test reads a real ``file://`` git repository in a throwaway ``HOME`` (``GIT_PROTOCOL`` is
``file``) and a fake raw host served from its working tree. No network. A clock the test moves
stands for time.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from fastapi.testclient import TestClient
from test_plugin_manager import _git, git_home  # noqa: F401
from test_plugin_sources import (  # noqa: F401
    REPO,
    Clock,
    _commit,
    _index,
    _line,
    clock,
    community,
    raw,
    source,
    store,
)

from vector_trading.extensions import ids, manifest
from vector_trading.server.app import create_app
from vector_trading.server.routes import cli as cli_routes
from vector_trading.server.routes import plugins_changes
from vector_trading.services import plugin_manager
from vector_trading.services.plugin_change_rules import (
    APPLY_LIMIT,
    PREPARE_LIMIT,
    Audit,
    audit_path,
)
from vector_trading.services.plugin_changes import ChangeService
from vector_trading.services.plugin_sources import registry
from vector_trading.services.plugin_sources.raw_source import RawSource
from vector_trading.services.plugin_ui_session import UiSessions
from vector_trading.services.settings import load_settings

BASE = "http://127.0.0.1:8000"
UI = {
    "Origin": BASE,
    "Sec-Fetch-Site": "same-origin",
    "X-Requested-By": "vth-ui",
    "Content-Type": "application/json",
}
PLUGIN = f"{ids.MAINTAINER_OWNER}/demo"
PREPARE = "/api/v1/plugins/changes/prepare"
APPLY = "/api/v1/plugins/changes/apply"
PIN = "/api/v1/plugins/pin"


def host_validator(name: str) -> jsonschema.Draft202012Validator:
    """A validator of one document of the plugin schema (``$defs``), Spec 41 section 16.1."""
    schema = manifest.load_plugin_schema()
    return jsonschema.Draft202012Validator({"$ref": f"#/$defs/{name}", "$defs": schema["$defs"]})


class Held:
    """A spawn that keeps the job until the test runs it: a change that is still running."""

    def __init__(self) -> None:
        self.work: list[Callable[[], None]] = []

    def __call__(self, work: Callable[[], None]) -> None:
        self.work.append(work)

    def run(self) -> None:
        while self.work:
            self.work.pop(0)()


class World:
    def __init__(self, app: Any, service: ChangeService, repo: Path, timer: Clock) -> None:
        self.app, self.service, self.repo, self.clock = app, service, repo, timer

    def client(self, host: str = "127.0.0.1") -> TestClient:
        return TestClient(self.app, base_url=BASE, client=(host, 50000))


def _service(timer: Clock, origin: RawSource, spawn: Callable[..., None] | None = None) -> Any:
    run_now: Callable[[Callable[[], None]], None] = lambda work: work()  # noqa: E731
    ui = UiSessions(clock=timer, wall=timer, present=lambda: False, tell=lambda _t: False)
    return ChangeService(
        clock=timer, wall=timer, spawn=spawn or run_now, sources=lambda: [origin], ui=ui
    )


@pytest.fixture
def world(
    git_home: Path,  # noqa: F811
    store: Path,  # noqa: F811
    source: RawSource,  # noqa: F811
    community: Path,  # noqa: F811
    clock: Clock,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[World]:
    monkeypatch.setattr(registry, "sources", lambda: (source,))
    settings = load_settings({"VT_HOME": str(git_home / "vt")}).ensure()
    app = create_app(settings, web_dist=None, scheduler=False)
    service = _service(clock, source)
    app.state.plugin_changes = service
    with TestClient(app, base_url=BASE, client=("127.0.0.1", 50000)):
        yield World(app, service, community, clock)


@pytest.fixture
def ui(world: World) -> Iterator[TestClient]:
    with world.client() as client:
        yield client


def _prepare(client: TestClient, headers: dict[str, str] | None = None, **body: Any) -> Any:
    request = {"kind": "js", "action": "install", "name": PLUGIN, **body}
    return client.post(PREPARE, content=json.dumps(request), headers=headers or UI)


def _apply(client: TestClient, confirm: str, headers: dict[str, str] | None = None) -> Any:
    return client.post(APPLY, content=json.dumps({"confirm_id": confirm}), headers=headers or UI)


def _confirm(client: TestClient, **body: Any) -> str:
    answer = _prepare(client, **body)
    assert answer.status_code == 200, answer.text
    return str(answer.json()["confirm_id"])


def _refused(answer: Any, reason: str, code: str = "FORBIDDEN") -> None:
    assert answer.status_code != 200, answer.text
    document = answer.json()
    assert host_validator("changeRefusal").is_valid(document), document
    assert (document["code"], document["reason"]) == (code, reason), document


def _audit() -> list[dict[str, Any]]:
    path = audit_path()
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text().splitlines()]


def _current(store: Path) -> dict[str, Any] | None:  # noqa: F811
    path = store / ids.MAINTAINER_OWNER / "demo" / "current.json"
    return json.loads(path.read_text()) if path.is_file() else None


def _job(client: TestClient, job_id: str) -> dict[str, Any]:
    answer = client.get(f"/api/v1/plugins/changes/jobs/{job_id}", headers=UI)
    assert answer.status_code == 200, answer.text
    document: dict[str, Any] = answer.json()
    assert host_validator("changeJob").is_valid(document), document
    return document


# ------------------------------------------------------------------ allowed: the local page


def test_a_local_session_prepares_then_applies_a_js_plugin(
    ui: TestClient,
    world: World,
    store: Path,  # noqa: F811
) -> None:
    head = _git(world.repo, "rev-parse", "HEAD").stdout.strip()
    answer = _prepare(ui)
    assert answer.status_code == 200, answer.text
    document = answer.json()
    review = document["review"]
    assert (review["name"], review["from_version"], review["to_version"]) == (PLUGIN, None, "1.1.0")
    assert (review["commit"], review["source_url"], review["runs_code"]) == (head, REPO, False)
    assert review["manifest"]["sends"] and review["files"] == 2 and review["size_bytes"] > 0
    assert review["widened"] == {
        "permissions": [], "hosts": [], "credentials": [],
        "programs": [], "environment": [], "reads": [], "sends": None,
    }  # fmt: skip
    assert len(document["confirm_id"]) >= 16 and document["expires_at"].endswith("Z")
    assert _current(store) is None, "prepare installs nothing"
    applied = _apply(ui, document["confirm_id"])
    assert applied.status_code == 200, applied.text
    assert host_validator("changeApplyResponse").is_valid(applied.json())
    job = _job(ui, applied.json()["job_id"])
    assert (job["state"], job["error"]) == ("succeeded", None)
    assert job["result"]["status"] == "changed" and job["result"]["after"]["version"] == "1.1.0"
    assert _current(store) == {**_current(store), "version": "1.1.0"}
    lines = _audit()
    assert [(line["step"], line["result"]) for line in lines] == [
        ("prepare", "prepared"),
        ("apply", "changed"),
    ]
    assert all(line["name"] == PLUGIN and line["commit"] == head for line in lines)
    assert all(len(line["session"]) == 16 and line["origin"] == "local" for line in lines)
    assert "confirm" not in audit_path().read_text() and "vth_ui_session" not in str(lines)


def test_owner_dot_slug_names_the_same_plugin(ui: TestClient) -> None:
    answer = _prepare(ui, name=f"{ids.MAINTAINER_OWNER}.demo", version="1.0.0")
    assert answer.status_code == 200, answer.text
    assert answer.json()["review"]["name"] == PLUGIN


def test_update_rollback_pin_and_remove_by_click(
    ui: TestClient,
    store: Path,  # noqa: F811
) -> None:
    def run(**body: Any) -> dict[str, Any]:
        applied = _apply(ui, _confirm(ui, **body))
        assert applied.status_code == 200, applied.text
        return _job(ui, applied.json()["job_id"])

    assert run(version="1.0.0")["state"] == "succeeded"
    update = _prepare(ui, action="update").json()["review"]
    assert (update["from_version"], update["to_version"]) == ("1.0.0", "1.1.0")
    assert run(action="update")["result"]["after"]["version"] == "1.1.0"
    assert run(action="use", version="1.0.0")["state"] == "succeeded"
    assert _current(store)["version"] == "1.0.0"
    pinned = ui.post(
        PIN, content=json.dumps({"kind": "js", "name": PLUGIN, "version": "1.0.0"}), headers=UI
    )
    assert pinned.json() == {"kind": "js", "name": PLUGIN, "pinned": True, "version": "1.0.0"}
    _refused(_prepare(ui, action="update"), "pinned", "INVALID")
    unpinned = ui.post(
        PIN, content=json.dumps({"kind": "js", "name": PLUGIN, "version": None}), headers=UI
    )
    assert unpinned.json()["pinned"] is False
    assert run(action="remove")["result"]["status"] == "changed"
    assert _current(store) is None
    steps = [(line["step"], line["action"], line["result"]) for line in _audit()]
    assert steps.count(("pin", "pin", "changed")) == 1
    assert steps.count(("pin", "unpin", "changed")) == 1
    assert ("prepare", "update", "refused") in steps and ("apply", "remove", "changed") in steps


def test_what_this_machine_offers(ui: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    document = ui.get("/api/v1/plugins/changes", headers={"X-Requested-By": "vth-ui"}).json()
    assert document["local"] is True and document["kinds"]["js"]["changes"] == "click"
    assert document["kinds"]["python"] == {
        **document["kinds"]["python"],
        "changes": "terminal",
        "reason": "no_terminal",
    }
    assert document["kinds"]["profile"]["changes"] == "terminal"
    monkeypatch.setattr(plugin_manager, "_install_mode", lambda: "frozen_sidecar")
    sidecar = ui.get("/api/v1/plugins/changes", headers={"X-Requested-By": "vth-ui"}).json()
    assert sidecar["kinds"]["python"]["changes"] == "none"
    assert sidecar["kinds"]["python"]["reason"] == "frozen_bundle"


def test_old_git_offers_no_js_change(ui: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from vector_trading.services import plugin_change_rules, plugin_changes

    monkeypatch.setattr(plugin_change_rules, "git_version", lambda: (2, 39))
    monkeypatch.setattr(plugin_changes, "git_version", lambda: (2, 39))
    offered = ui.get("/api/v1/plugins/changes", headers={"X-Requested-By": "vth-ui"}).json()
    assert offered["kinds"]["js"]["changes"] == "none" and offered["git"] == "2.39"
    _refused(_prepare(ui), "no_git", "UNAVAILABLE")


# ------------------------------------------------------------------ refused: who is calling


def test_a_bot_credential_is_refused(ui: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    _refused(
        _prepare(ui, headers={**UI, "Authorization": "Bearer vtx_" + "a" * 40}), "not_ui_session"
    )
    monkeypatch.setenv("VT_BOT_ID", "b_research")
    _refused(_prepare(ui), "not_ui_session")


def test_a_worker_credential_is_refused(ui: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    _refused(
        _prepare(ui, headers={**UI, "Authorization": "Bearer dev_" + "b" * 40}), "not_ui_session"
    )
    monkeypatch.setenv("VT_BOT_ORIGIN", "schedule")
    monkeypatch.setenv("VT_BOT_DIR", "/bots/b_worker")
    _refused(_prepare(ui), "not_ui_session")


def test_a_harness_turn_is_refused(ui: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """A harness reaches the server as a program: a plain HTTP call has none of the page's
    headers; run as the harness's own process, the server sees the bot environment."""
    plain = {"Content-Type": "application/json", "User-Agent": "curl/8.5.0"}
    _refused(_prepare(ui, headers=plain), "bad_origin")
    _refused(_prepare(ui, headers={**plain, "Origin": BASE}), "bad_fetch_site")
    monkeypatch.setenv("VT_BOT_ID", "b_chat")
    monkeypatch.setenv("VT_BOT_ORIGIN", "local")
    _refused(_prepare(ui), "not_ui_session")


def test_an_origin_that_is_not_local_is_refused(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    with world.client("192.168.1.20") as tablet:
        _refused(_prepare(tablet), "not_local")
        offered = tablet.get("/api/v1/plugins/changes", headers={"X-Requested-By": "vth-ui"})
        assert offered.json()["local"] is False
    real = cli_routes._shared

    def remote(request: Any) -> Any:
        shared = real(request)
        shared.extra["origin"] = "remote"
        return shared

    monkeypatch.setattr(cli_routes, "_shared", remote)
    with world.client() as client:
        _refused(_prepare(client), "not_local")
    lines = _audit()
    assert [line["origin"] for line in lines] == ["lan", "remote"]
    assert all(line["result"] == "refused" for line in lines)


def test_remote_mode_has_no_change_route(tmp_path: Path) -> None:
    from vector_trading.server.remote import RemoteConfig

    settings = load_settings({"VT_HOME": str(tmp_path / "vt")}).ensure()
    app = create_app(
        settings,
        web_dist=None,
        scheduler=False,
        remote=RemoteConfig(name="pc", host="127.0.0.1", port=8443),
    )
    paths = {getattr(route, "path", "") for route in app.routes}
    assert not any(path.startswith("/api/v1/plugins") for path in paths)


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"Origin": "http://127.0.0.1:5173"}, "bad_origin"),
        ({"Origin": "http://localhost:5173"}, "bad_origin"),
        ({"Sec-Fetch-Site": "same-site"}, "bad_fetch_site"),
        ({"Sec-Fetch-Site": "cross-site"}, "bad_fetch_site"),
        ({"X-Requested-By": "x"}, "missing_requested_by"),
        ({"Content-Type": "text/plain"}, "bad_content_type"),
        ({"Content-Type": "application/x-www-form-urlencoded"}, "bad_content_type"),
    ],
)
def test_a_request_that_is_not_the_page_is_refused(
    ui: TestClient, change: dict[str, str], reason: str
) -> None:
    _refused(_prepare(ui, headers={**UI, **change}), reason)
    _refused(_apply(ui, "x" * 32, headers={**UI, **change}), reason)


def test_a_page_of_another_site_is_refused_before_the_route(ui: TestClient) -> None:
    """The outer guard (Spec 26 section 4.7) already refuses an origin it does not list."""
    for origin in ("http://evil.example", "http://localhost:8000"):
        answer = _prepare(ui, headers={**UI, "Origin": origin})
        assert answer.status_code == 403
        assert answer.json()["error"]["kind"] == "ORIGIN_NOT_ALLOWED"
    assert _audit() == []


def test_a_missing_requested_by_is_refused(ui: TestClient) -> None:
    headers = {key: value for key, value in UI.items() if key != "X-Requested-By"}
    _refused(_prepare(ui, headers=headers), "missing_requested_by")
    no_site = {key: value for key, value in UI.items() if key != "Sec-Fetch-Site"}
    _refused(_prepare(ui, headers=no_site), "bad_fetch_site")


def test_python_profile_and_dataset_changes_stay_in_the_terminal(ui: TestClient) -> None:
    for kind in ("python", "execution", "source", "connector", "profile", "dataset"):
        _refused(_prepare(ui, kind=kind, name=f"{ids.MAINTAINER_OWNER}.exec"), "not_ui_session")
    pin = {"kind": "python", "name": "vector-trading-exec", "version": "0.1.0"}
    _refused(ui.post(PIN, content=json.dumps(pin), headers=UI), "not_ui_session")


def test_a_request_with_another_field_is_invalid(ui: TestClient) -> None:
    _refused(_prepare(ui, url="https://github.com/evil/repo"), "bad_request", "INVALID")
    _refused(_prepare(ui, commit="a" * 40), "bad_request", "INVALID")
    _refused(
        ui.post(APPLY, content=json.dumps({"confirm_id": "x" * 32, "a": 1}), headers=UI),
        "bad_request",
        "INVALID",
    )
    _refused(ui.post(PREPARE, content="not json", headers=UI), "bad_request", "INVALID")


# ------------------------------------------------------------------ refused: the confirmation


def test_a_reused_confirm_id_is_refused(ui: TestClient, store: Path) -> None:  # noqa: F811
    confirm = _confirm(ui)
    assert _apply(ui, confirm).status_code == 200
    _refused(_apply(ui, confirm), "confirm_used")
    _refused(_apply(ui, "z" * 32), "confirm_unknown")


def test_an_expired_confirm_id_is_refused(
    ui: TestClient,
    world: World,
    store: Path,  # noqa: F811
) -> None:
    confirm = _confirm(ui)
    world.clock.after(121)
    _refused(_apply(ui, confirm), "confirm_expired")
    assert _current(store) is None


def test_a_confirm_id_from_another_session_is_refused(
    ui: TestClient,
    world: World,
    store: Path,  # noqa: F811
) -> None:
    confirm = _confirm(ui)
    with world.client() as other:
        _refused(_apply(other, confirm), "confirm_other_session")
        other.cookies.set(plugins_changes.SESSION_COOKIE, "forged-session-id-of-32-characters")
        _refused(_apply(other, confirm), "confirm_unknown")
    _refused(_apply(ui, confirm), "confirm_unknown")  # void once another session showed it
    assert _current(store) is None


def test_a_restart_voids_the_confirm_id(
    ui: TestClient,
    world: World,
    source: RawSource,  # noqa: F811
    store: Path,  # noqa: F811
) -> None:
    confirm = _confirm(ui)
    world.app.state.plugin_changes = _service(world.clock, source)
    _refused(_apply(ui, confirm), "confirm_unknown")
    settings = load_settings({"VT_HOME": str(Path.home() / "vt2")}).ensure()
    restarted = create_app(settings, web_dist=None, scheduler=False)
    with TestClient(restarted, base_url=BASE, client=("127.0.0.1", 50000)) as fresh:
        fresh.cookies.update(ui.cookies)
        _refused(_apply(fresh, confirm), "confirm_unknown")
    assert _current(store) is None


# ------------------------------------------------------------------ refused: the plan moved


def test_a_commit_that_moved_between_prepare_and_apply_is_refused(
    ui: TestClient,
    world: World,
    store: Path,  # noqa: F811
) -> None:
    confirm = _confirm(ui)
    _commit(world.repo, {"README.md": "moved\n"})
    _refused(_apply(ui, confirm), "commit_moved")
    assert _current(store) is None
    assert _audit()[-1]["reason"] == "commit_moved" and _audit()[-1]["to"] == "1.1.0"


def test_a_yanked_version_needs_allow_yanked(
    ui: TestClient,
    world: World,
    store: Path,  # noqa: F811
) -> None:
    yanked = _index([_line("demo", {"1.0.0": True, "1.1.0": False}, "1.1.0")])
    _commit(world.repo, {"index.json": yanked})
    world.clock.after(700)
    _refused(_prepare(ui, version="1.0.0"), "yanked_not_allowed")
    answer = _prepare(ui, version="1.0.0", allow_yanked=True)
    assert answer.status_code == 200 and answer.json()["review"]["yanked"] is True


def test_a_version_yanked_after_the_review_is_refused(
    ui: TestClient,
    world: World,
    store: Path,  # noqa: F811
) -> None:
    confirm = _confirm(ui, version="1.0.0")
    _commit(
        world.repo,
        {"index.json": _index([_line("demo", {"1.0.0": True, "1.1.0": False}, "1.1.0")])},
    )
    world.clock.after(70)
    _refused(_apply(ui, confirm), "yanked_not_allowed")
    assert _current(store) is None


# ------------------------------------------------------------------ refused: limits


def test_prepare_is_limited_per_minute(ui: TestClient, world: World) -> None:
    for _ in range(PREPARE_LIMIT):
        _refused(_prepare(ui, action="fly"), "bad_request", "INVALID")
    _refused(_prepare(ui), "rate_limited", "RATE_LIMITED")
    world.clock.after(61)
    _refused(_prepare(ui, action="fly"), "bad_request", "INVALID")


def test_apply_is_limited_per_hour(ui: TestClient, world: World) -> None:
    for _ in range(APPLY_LIMIT):
        _refused(_apply(ui, "q" * 32), "confirm_unknown")
    _refused(_apply(ui, "q" * 32), "rate_limited", "RATE_LIMITED")
    world.clock.after(3601)
    _refused(_apply(ui, "q" * 32), "confirm_unknown")


def test_one_change_at_a_time(
    ui: TestClient,
    world: World,
    source: RawSource,  # noqa: F811
    store: Path,  # noqa: F811
) -> None:
    held = Held()
    world.app.state.plugin_changes = _service(world.clock, source, held)
    first, second = _confirm(ui, version="1.0.0"), _confirm(ui)
    job_id = _apply(ui, first).json()["job_id"]
    assert _job(ui, job_id)["state"] == "running"
    _refused(_apply(ui, second), "change_running", "BUSY")
    _refused(_prepare(ui), "change_running", "BUSY")
    _refused(
        ui.post(
            PIN, content=json.dumps({"kind": "js", "name": PLUGIN, "version": None}), headers=UI
        ),
        "change_running",
        "BUSY",
    )
    held.run()
    assert _job(ui, job_id)["state"] == "succeeded"
    assert _current(store)["version"] == "1.0.0"


def test_a_job_is_read_only_by_its_session(ui: TestClient, world: World) -> None:
    job_id = _apply(ui, _confirm(ui)).json()["job_id"]
    with world.client() as other:
        answer = other.get(f"/api/v1/plugins/changes/jobs/{job_id}", headers=UI)
        _refused(answer, "unknown_job", "NOT_FOUND")


def test_the_audit_holds_no_secret(tmp_path: Path) -> None:
    audit = Audit(tmp_path / "audit.jsonl", wall=lambda: 0.0)
    audit.write(
        step="prepare",
        name="evil\nname",
        session="secret-session",
        result="refused",
        reason="bad_request",
    )
    line = json.loads((tmp_path / "audit.jsonl").read_text())
    assert line["name"] is None and "secret-session" not in json.dumps(line)
    assert len(line["session"]) == 16 and line["time"] == "1970-01-01T00:00:00Z"


# ------------------------------------------------------------------ the review facts (CCR-41-14)


def test_a_js_review_has_no_package_facts(ui: TestClient) -> None:
    review = _prepare(ui).json()["review"]
    assert (review["distribution"], review["imports_as"], review["contract_revision"]) == (
        None,
        None,
        None,
    )


def test_a_package_review_names_its_distribution_import_path_and_revision(
    world: World,
) -> None:
    from vector_trading.services.plugin_review_facts import review_facts

    request = {"action": "install", "allow_yanked": False}
    built = {"kind": "source", "contract_revision": 2, "hosts": [], "sends": "", "credentials": []}
    plan = world.service._plan(
        "s1", "kimnt93.ppo", request, kind="source", from_version=None, to_version="1.0.0",
        commit="c" * 40, source_url=REPO, manifest=built, old=None,
    )  # fmt: skip
    review = plan.review
    assert (review["distribution"], review["imports_as"], review["contract_revision"]) == (
        "kimnt93.ppo",
        "vth.community_kimnt93.ppo",
        2,
    )
    assert review_facts("connector", "equitysi.connectors", None) == {
        "distribution": "vector-trading-connectors",
        "imports_as": "vector_trading_connectors",
        "contract_revision": None,
    }
    assert review_facts("source", "vth-data-bybit", {"contract_revision": 1})["imports_as"] == (
        "vth_data_bybit"
    )
    for kind in ("js", "profile", "dataset"):
        assert set(review_facts(kind, "kimnt93/x", built).values()) == {None}


def test_restart_pending_follows_the_install_time_and_the_loaded_modules(tmp_path: Path) -> None:
    import os
    from importlib import metadata

    from vector_trading.services.plugin_review_facts import restart_pending

    info = tmp_path / "kimnt93.ppo-1.0.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text("Metadata-Version: 2.1\nName: kimnt93.ppo\nVersion: 1.0.0\n")
    (info / "RECORD").write_text("kimnt93.ppo-1.0.0.dist-info/METADATA,,\n")
    os.utime(info / "METADATA", (1000.0, 1000.0))
    dist = metadata.PathDistribution(info)

    def held(name: str) -> metadata.Distribution | None:
        return dist if name == "kimnt93.ppo" else None

    assert restart_pending("kimnt93.ppo", started=lambda: 2000.0, find=held) is False
    assert restart_pending("kimnt93.ppo", started=lambda: 500.0, find=held) is True
    loaded = {"vth.community_kimnt93.gone": object()}
    assert restart_pending("kimnt93.gone", find=held, modules=loaded) is True, "removed, loaded"
    assert restart_pending("kimnt93.other", find=held, modules=loaded) is False
    assert restart_pending(None) is False
