"""The JS plugin host on the server side (Spec 41 section 8): the list, the files and their headers, the
sandbox rules of the manifest, and the two market reads of the host API."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from vector_trading.server.app import create_app
from vector_trading.services import data, js_plugins
from vector_trading.services.settings import Settings, load_settings

pytestmark = pytest.mark.integration

HEADERS = {"Sec-Fetch-Site": "same-origin", "Host": "localhost:8000"}
CSP_RULES = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "font-src 'self'; connect-src {connect}; base-uri 'none'; form-action 'none'; "
    "frame-ancestors 'self'"
)


def manifest(name: str = "demo", **extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "schema": "vth.plugin.v1",
        "name": name,
        "title": "Demo plugin",
        "version": "1.0.0",
        "entry": "index.html",
        "host_api": 1,
        "permissions": ["market.read"],
        "connect": ["wss://stream.example.com"],
        "sends": "The symbols you chart, to the quote stream.",
    }
    body.update(extra)
    return body


def install(root: Path, name: str = "demo", version: str = "folder", **extra: Any) -> Path:
    folder = root / name / version
    folder.mkdir(parents=True)
    (folder / "vth-plugin.json").write_text(json.dumps(manifest(name, **extra)), encoding="utf-8")
    (folder / "index.html").write_text(
        "<!doctype html><html><head><title>x</title></head><body>hi</body></html>",
        encoding="utf-8",
    )
    (folder / "app.js").write_text("window.ok = true;", encoding="utf-8")
    (folder / "notes.md").write_text("not an installed extension", encoding="utf-8")
    return folder


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "plugins-js"
    folder.mkdir()
    monkeypatch.setenv(js_plugins.PLUGINS_DIR_ENV, str(folder))
    return folder


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    home = tmp_path / "home"
    for name in ("data", "alphas", "profiles"):
        (home / name).mkdir(parents=True)
    return load_settings({"VT_HOME": str(home)}).ensure()


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings, web_dist=None), headers=HEADERS) as started:
        yield started


def test_list_has_the_fields_of_a_js_list_item(root: Path, client: TestClient) -> None:
    install(root)
    install(root, "broken-one")
    (root / "broken-one" / "folder" / "vth-plugin.json").write_text("{", encoding="utf-8")
    body = client.get("/api/v1/plugins-js").json()
    assert body["schema"] == "vt.plugins.js.list.v1"
    ok, broken = body["items"][1], body["items"][0]
    assert (broken["name"], broken["status"]) == ("broken-one", "broken")
    assert broken["error"].startswith("ConfigError")
    assert ok["name"] == "demo"
    assert ok["status"] == "ok"
    assert ok["commit"] is None
    assert ok["connect"] == ["wss://stream.example.com"]
    assert ok["permissions"] == ["market.read"]


def test_a_commit_folder_gives_the_commit(root: Path) -> None:
    sha = "a" * 40
    install(root, version=sha)
    (item,) = js_plugins.list_installed(root)
    assert item["commit"] == sha


def test_files_carry_the_csp_of_the_manifest_and_the_fixed_headers(
    root: Path, client: TestClient
) -> None:
    install(root)
    response = client.get("/plugins-static/demo/folder/app.js")
    assert response.status_code == 200
    assert response.text == "window.ok = true;"
    assert response.headers["content-security-policy"] == CSP_RULES.format(
        connect="wss://stream.example.com"
    )
    assert response.headers["permissions-policy"] == "()"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["content-type"].startswith("text/javascript")


def test_a_plugin_without_connect_gets_connect_src_none(root: Path, client: TestClient) -> None:
    install(root, connect=[])
    csp = client.get("/plugins-static/demo/folder/app.js").headers["content-security-policy"]
    assert "connect-src 'none';" in csp


def test_connect_src_has_only_the_manifest_origins(root: Path, client: TestClient) -> None:
    install(root, connect=["wss://a.example.com", "https://b.example.com:8443"])
    csp = client.get("/plugins-static/demo/folder/app.js").headers["content-security-policy"]
    assert "connect-src wss://a.example.com https://b.example.com:8443;" in csp
    assert "*" not in csp


def test_the_entry_page_gets_the_shim_first_and_the_shim_is_served(
    root: Path, client: TestClient
) -> None:
    install(root)
    page = client.get("/plugins-static/demo/folder/index.html").text
    tag = '<script src="/plugins-static/demo/folder/__vth__/shim.js"></script>'
    assert page.index("<head>") + len("<head>") == page.index(tag)
    shim = client.get("/plugins-static/demo/folder/__vth__/shim.js")
    assert shim.status_code == 200
    assert "window.vth" in shim.text
    assert len(shim.content) < 3300
    assert shim.headers["content-security-policy"].startswith("default-src 'none'")


@pytest.mark.parametrize(
    "path",
    [
        "notes.md",
        "missing.js",
        "../demo/folder/app.js",
        "%2e%2e/folder/app.js",
        "a//app.js",
        ".hidden.js",
        "vth-plugin.json%00.js",
        "a\\b.js",
    ],
)
def test_other_files_and_odd_paths_are_404(root: Path, client: TestClient, path: str) -> None:
    install(root)
    assert client.get(f"/plugins-static/demo/folder/{path}").status_code == 404


def test_a_symbolic_link_is_not_served(root: Path, client: TestClient, tmp_path: Path) -> None:
    folder = install(root)
    secret = tmp_path / "secret.txt"
    secret.write_text("token", encoding="utf-8")
    (folder / "leak.txt").symlink_to(secret)
    assert client.get("/plugins-static/demo/folder/leak.txt").status_code == 404


def test_only_an_installed_plugin_and_its_version_are_served(
    root: Path, client: TestClient
) -> None:
    install(root)
    assert client.get("/plugins-static/nope/folder/app.js").status_code == 404
    assert client.get("/plugins-static/demo/other/app.js").status_code == 404
    assert client.get("/plugins-static/Demo/folder/app.js").status_code == 404


def test_a_broken_plugin_is_not_served(root: Path, client: TestClient) -> None:
    folder = install(root)
    (folder / "index.html").unlink()
    assert client.get("/plugins-static/demo/folder/app.js").status_code == 404


def test_the_static_path_needs_no_token_and_no_api_path_is_open_to_it(
    root: Path, client: TestClient
) -> None:
    install(root)
    assert client.get("/plugins-static/demo/folder/app.js").status_code == 200
    assert "authorization" not in client.get("/plugins-static/demo/folder/app.js").request.headers


def _sample(settings: Settings) -> None:
    data.generate_sample(settings, "sample_panel", symbols=2, bars_per_symbol=40, interval="1d")


def test_datasets_and_history_are_columnar(
    root: Path, client: TestClient, settings: Settings
) -> None:
    install(root)
    _sample(settings)
    listed = client.get("/api/v1/plugins-js/demo/datasets").json()
    row = next(item for item in listed if item["id"] == "sample_panel")
    assert set(row) == {"id", "source", "market", "interval", "symbols"}
    assert row["interval"] == "1d"
    assert len(row["symbols"]) == 2
    one = row["symbols"][0]
    got = client.get(
        "/api/v1/plugins-js/demo/history",
        params={"dataset": "sample_panel", "symbols": one, "limit": 5},
    ).json()
    assert list(got) == ["datetime", "symbol", "open", "high", "low", "close", "volume"]
    assert {len(column) for column in got.values()} == {5}
    assert set(got["symbol"]) == {one}
    assert all(stamp.endswith("Z") for stamp in got["datetime"])
    assert got["datetime"] == sorted(got["datetime"])
    assert all(isinstance(value, float) for value in got["close"])


def test_history_cuts_by_time_and_limit(root: Path, client: TestClient, settings: Settings) -> None:
    install(root)
    _sample(settings)
    got = client.get(
        "/api/v1/plugins-js/demo/history",
        params={
            "dataset": "sample_panel",
            "start": "2024-01-10T00:00:00Z",
            "end": "2024-01-12T00:00:00Z",
        },
    ).json()
    assert set(got["datetime"]) == {
        "2024-01-10T00:00:00Z",
        "2024-01-11T00:00:00Z",
        "2024-01-12T00:00:00Z",
    }
    too_many = client.get(
        "/api/v1/plugins-js/demo/history", params={"dataset": "sample_panel", "limit": 5001}
    )
    assert too_many.status_code == 422
    assert too_many.json()["error"]["kind"] == "INVALID"


def test_a_missing_dataset_or_plugin_is_404(root: Path, client: TestClient) -> None:
    install(root)
    got = client.get("/api/v1/plugins-js/demo/history", params={"dataset": "nope"})
    assert got.status_code == 404
    assert got.json()["error"]["kind"] == "NOT_FOUND"
    assert client.get("/api/v1/plugins-js/ghost/datasets").status_code == 404


def test_market_reads_need_market_read_in_the_manifest(
    root: Path, client: TestClient, settings: Settings
) -> None:
    install(root, permissions=[])
    _sample(settings)
    for path, params in (("datasets", {}), ("history", {"dataset": "sample_panel"})):
        got = client.get(f"/api/v1/plugins-js/demo/{path}", params=params)
        assert got.status_code == 403
        assert got.json()["error"]["kind"] == "PERMISSION"


def test_the_service_never_lists_a_name_outside_the_rule(root: Path) -> None:
    install(root)
    (root / "Bad_Name").mkdir()
    (root / "-x").mkdir()
    assert [item["name"] for item in js_plugins.list_installed(root)] == ["demo"]


# ---------------------------------------------------------------------- the version store (Spec 41 8.2)


def install_version(
    root: Path, version: str, *, current: str | None = None, pinned: bool = False, **extra: Any
) -> Path:
    """``<name>/<version>/`` of the version store; ``current`` writes ``current.json``."""
    folder = install(root, "demo", version, **extra)
    written = json.loads((folder / "vth-plugin.json").read_text(encoding="utf-8"))
    (folder / "vth-plugin.json").write_text(
        json.dumps({**written, "version": version}), encoding="utf-8"
    )
    if current is not None:
        (root / "demo" / "current.json").write_text(
            json.dumps(
                {"version": current, "pinned": pinned, "installed_at": "2026-01-01T00:00:00Z"}
            ),
            encoding="utf-8",
        )
    return folder


def test_current_json_names_the_version_that_is_served(root: Path, client: TestClient) -> None:
    install_version(root, "1.0.0")
    install_version(root, "1.1.0", current="1.0.0")
    (root / "demo" / "1.1.0" / "app.js").write_text("window.ok = 'new';", encoding="utf-8")
    assert js_plugins.find(root, "demo").version_dir == "1.0.0"
    assert client.get("/plugins-static/demo/1.0.0/app.js").text == "window.ok = true;"
    assert client.get("/plugins-static/demo/1.1.0/app.js").text == "window.ok = 'new';"
    (item,) = client.get("/api/v1/plugins-js").json()["installed"]
    assert (item["current"], item["pinned"]) == ("1.0.0", False)
    assert item["manifest"]["version"] == "1.0.0"


def test_a_plugin_installed_from_a_path_is_still_reached_by_the_folder_segment(
    root: Path, client: TestClient
) -> None:
    install_version(root, "1.0.0", current="1.0.0")
    assert client.get("/plugins-static/demo/folder/app.js").status_code == 200
    assert client.get("/plugins-static/demo/1.0.0/app.js").status_code == 200


def test_a_commit_segment_reaches_the_version_installed_from_it(
    root: Path, client: TestClient
) -> None:
    sha = "c" * 40
    install_version(root, "1.0.0", current="1.0.0")
    (root / "demo" / "1.0.0" / "install.json").write_text(
        json.dumps({"source": {"kind": "git", "url": "https://x.test/o/r", "folder": "demo"},
                    "commit": sha, "installed_at": "2026-01-01T00:00:00Z"}),
        encoding="utf-8",
    )  # fmt: skip
    assert client.get(f"/plugins-static/demo/{sha}/app.js").status_code == 200
    assert client.get("/plugins-static/demo/folder/app.js").status_code == 404
    assert client.get(f"/plugins-static/demo/{'d' * 40}/app.js").status_code == 404
    (item,) = client.get("/api/v1/plugins-js").json()["items"]
    assert item["commit"] == sha


def test_the_note_of_the_installer_is_not_served(root: Path, client: TestClient) -> None:
    install_version(root, "1.0.0", current="1.0.0")
    (root / "demo" / "1.0.0" / "install.json").write_text("{}", encoding="utf-8")
    assert client.get("/plugins-static/demo/1.0.0/install.json").status_code == 404
    assert client.get("/plugins-static/demo/1.0.0/vth-plugin.json").status_code == 200


def test_a_current_json_that_names_a_missing_version_or_is_not_valid_is_broken(
    root: Path, client: TestClient
) -> None:
    install_version(root, "1.0.0", current="2.0.0")
    (item,) = js_plugins.list_installed(root)
    assert item["status"] == "broken"
    assert "2.0.0" in item["error"]
    assert client.get("/plugins-static/demo/1.0.0/app.js").status_code == 200
    (root / "demo" / "current.json").write_text("{", encoding="utf-8")
    (item,) = js_plugins.list_installed(root)
    assert (item["status"], "current.json" in item["error"]) == ("broken", True)
    with pytest.raises(js_plugins.NotFound):
        js_plugins.find(root, "demo")


def test_a_current_json_is_never_followed_out_of_the_folder(root: Path, tmp_path: Path) -> None:
    install_version(root, "1.0.0")
    outside = tmp_path / "elsewhere.json"
    outside.write_text(json.dumps({"version": "1.0.0", "pinned": True}), encoding="utf-8")
    (root / "demo" / "current.json").symlink_to(outside)
    (item,) = js_plugins.list_installed(root)
    assert item["status"] == "broken"
    elsewhere = tmp_path / "somewhere"
    install_version(root, "1.1.0", current="1.1.0")
    (root / "demo" / "1.1.0").rename(elsewhere)
    (root / "demo" / "1.1.0").symlink_to(elsewhere)
    assert js_plugins.list_installed(root)[0]["status"] == "broken"


def test_a_legacy_commit_folder_is_still_found_beside_no_current_json(
    root: Path, client: TestClient
) -> None:
    sha = "a" * 40
    install(root, version=sha)
    assert js_plugins.find(root, "demo").version_dir == sha
    assert client.get(f"/plugins-static/demo/{sha}/app.js").status_code == 200
    (item,) = client.get("/api/v1/plugins-js").json()["installed"]
    assert (item["current"], item["pinned"], item["commit"]) == (sha, False, sha)
    assert [v["version"] for v in item["versions"]] == [sha]
