"""The ``runtime`` of a JS line of the catalog, as the core reads it (Spec 41 sections 8.8, 15).

The reader of a repository's ``index.json`` (``plugin_sources.index.read_index``) holds no
manifest: it takes the runtime the line states (``iframe`` when it states none) and refuses one
that is neither ``iframe`` nor ``worker``. The manifest is read at install, and a line whose
runtime is not the one of its latest manifest is refused there, before anything is copied.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from test_plugin_manager import _git, _repo, git_home  # noqa: F401
from test_plugin_sources import REPO, Clock, FakeRaw, _index

from vector_trading.errors import ConfigError
from vector_trading.server.routes import plugins_js
from vector_trading.services import js_plugins
from vector_trading.services.plugin_sources import registry
from vector_trading.services.plugin_sources.index import read_index
from vector_trading.services.plugin_sources.install import js_install_from_catalog
from vector_trading.services.plugin_sources.raw_source import RawSource

PLUGIN = "acme/glance"
FOLDER = "plugins/acme/glance/1.0.0"
KEEP = "Nothing: it reads the numbers of this server only."
WORKER_JS = 'vth.view.render({ t: "Text", props: { text: "up" } });\n'


def _manifest(runtime: str) -> str:
    worker = runtime == "worker"
    body: dict[str, Any] = {
        "schema": "vth.plugin.v1", "name": "glance", "title": "Glance", "version": "1.0.0",
        "entry": "main.js" if worker else "index.html", "host_api": 4 if worker else 2,
        "permissions": ["system.read"], "connect": [], "sends": KEEP,
    }  # fmt: skip
    if worker:
        body["runtime"] = "worker"
    return json.dumps(body)


def _line(runtime: str | None) -> dict[str, Any]:
    line: dict[str, Any] = {
        "owner": "acme", "name": "glance", "title": "Glance", "kind": "js", "latest": "1.0.0",
        "versions": [{"version": "1.0.0", "folder": FOLDER, "yanked": False}],
    }  # fmt: skip
    if runtime is not None:
        line["runtime"] = runtime
    return line


def _files(stated: str | None, actual: str) -> dict[str, str]:
    entry = f"{FOLDER}/main.js" if actual == "worker" else f"{FOLDER}/index.html"
    return {
        f"{FOLDER}/vth-plugin.json": _manifest(actual),
        entry: WORKER_JS if actual == "worker" else "<p>1.0.0</p>\n",
        "index.json": _index([_line(stated)]),
    }


def _source(tmp_path: Path, files: dict[str, str]) -> RawSource:
    repo = _repo(tmp_path / "community", files)
    _git(repo, "config", "uploadpack.allowFilter", "true")
    _git(repo, "config", "uploadpack.allowAnySHA1InWant", "true")
    return RawSource(
        "github", REPO, cache=tmp_path / "cache", clock=Clock(), http=FakeRaw(repo),
        stage_url=repo.as_uri(),
    )  # fmt: skip


def _read(*lines: dict[str, Any]) -> list[Any]:
    index = read_index(_index(list(lines)), source_id="github", revision="r")
    return [listing.entry for listing in index.entries]


def _install(source: RawSource) -> dict[str, Any]:
    return js_install_from_catalog(
        PLUGIN, None, notice=lambda _m: None, progress=lambda *_a, **_k: None, sources=[source]
    )


@pytest.fixture
def store(git_home: Path, monkeypatch: pytest.MonkeyPatch) -> Path:  # noqa: F811
    where = git_home.parent / "plugins-js"
    where.mkdir()
    monkeypatch.setenv(js_plugins.PLUGINS_DIR_ENV, str(where))
    return where


# ------------------------------------------------------------------------ reading the catalog


def test_a_worker_line_is_read_as_a_worker() -> None:
    (entry,) = _read(_line("worker"))
    assert (entry.id, entry.runtime) == (PLUGIN, "worker")


@pytest.mark.parametrize("stated", ["iframe", None])
def test_a_line_without_runtime_or_with_iframe_is_an_iframe(stated: str | None) -> None:
    (entry,) = _read(_line(stated))
    assert entry.runtime == "iframe"


def test_iframe_and_worker_lines_are_read_side_by_side() -> None:
    other = _line(None) | {"name": "chart", "title": "Chart"}
    other["versions"] = [{"version": "1.0.0", "folder": "plugins/acme/chart/1.0.0"}]
    worker, iframe = _read(_line("worker"), other)
    assert (worker.runtime, iframe.runtime) == ("worker", "iframe")


@pytest.mark.parametrize("stated", ["page", "Worker", 4])
def test_a_runtime_that_is_neither_iframe_nor_worker_is_refused(stated: Any) -> None:
    with pytest.raises(ConfigError, match='runtime must be "iframe" or "worker"'):
        _read(_line(stated))


# ------------------------------------------------------------------- the manifest at install


def test_a_worker_line_installs_its_worker_manifest(store: Path, tmp_path: Path) -> None:
    done = _install(_source(tmp_path, _files("worker", "worker")))
    assert (done["status"], done["after"]["version"]) == ("changed", "1.0.0")
    assert (store / "acme" / "glance" / "1.0.0" / "main.js").read_text() == WORKER_JS


@pytest.mark.parametrize(
    ("stated", "actual"), [("worker", "iframe"), ("iframe", "worker"), (None, "worker")]
)
def test_a_line_whose_runtime_is_not_its_manifests_is_refused_at_install(
    stated: str | None, actual: str, store: Path, tmp_path: Path
) -> None:
    said = stated or "iframe"
    match = rf"line of {PLUGIN} says runtime {said}, but the manifest of 1\.0\.0 says {actual}"
    with pytest.raises(ConfigError, match=match):
        _install(_source(tmp_path, _files(stated, actual)))
    assert [p.name for p in store.iterdir() if not p.name.startswith(".")] == []


# ------------------------------------------------------------------------------- the API


def _client(source: RawSource, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(registry, "sources", lambda: (source,))
    app = FastAPI()
    v1 = APIRouter(prefix="/api/v1")
    v1.include_router(plugins_js.catalog)
    app.include_router(v1)
    return TestClient(app)


def test_the_api_lists_a_worker_line(
    store: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _client(_source(tmp_path, _files("worker", "worker")), monkeypatch)
    reply = client.get("/api/v1/plugins/catalog")
    assert reply.status_code == 200, reply.text
    assert [item["id"] for item in reply.json()["entries"]] == [PLUGIN]


def test_the_api_refuses_a_catalog_with_a_runtime_it_does_not_know(
    store: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _client(_source(tmp_path, _files("page", "worker")), monkeypatch)
    reply = client.get("/api/v1/plugins/catalog")
    assert reply.status_code == 503
    assert 'runtime must be \\"iframe\\" or \\"worker\\"' in reply.text
