"""One install path feeds the JS plugin host: what ``vth plugins js-install`` writes is what the
server lists (``/api/v1/plugins-js``) and serves (``/plugins-static/``) (Spec 41 sections 8 and 9).

Every test installs with the real command code in a throwaway ``HOME`` (a local folder, or a
real ``file://`` git repository), then asks the real server routes through the test client. A
dry-run review, a broken plugin and the reviews folder are never served or listed as a plugin.
"""

# ruff: noqa: F811

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from test_plugin_manager import _git, _head, _repo, git_home  # noqa: F401
from test_plugin_manager_js import (
    FILES,
    MANIFEST,
    NAME,
    _cli,
    _commit,
    _install,
    _installed_root,
    _local,
    commands,  # noqa: F401
    home,  # noqa: F401
    repo,  # noqa: F401
)

from vector_trading.server.app import create_app
from vector_trading.services import js_plugins, plugin_js
from vector_trading.services import plugin_manager as pm
from vector_trading.services.settings import Settings, load_settings

pytestmark = pytest.mark.integration

HEADERS = {"Sec-Fetch-Site": "same-origin", "Host": "localhost:8000"}


@pytest.fixture
def client(home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.delenv(js_plugins.PLUGINS_DIR_ENV, raising=False)
    monkeypatch.setattr(pm, "_install_mode", lambda: "pip_wheel")
    assert js_plugins.plugins_root() == _installed_root()  # one folder for both sides
    data = home / "vth-data"
    for name in ("data", "alphas", "profiles"):
        (data / name).mkdir(parents=True)
    settings: Settings = load_settings({"VT_HOME": str(data)}).ensure()
    # No built web UI: its fallback would answer an unmatched path with index.html.
    app = create_app(settings, web_dist=home / "no-web-ui")
    with TestClient(app, headers=HEADERS) as started:
        yield started


def _listing(client: TestClient) -> dict[str, Any]:
    answer = client.get("/api/v1/plugins-js")
    assert answer.status_code == 200
    body: dict[str, Any] = answer.json()
    assert body["schema"] == "vt.plugins.js.list.v1"
    return body


# ------------------------------------------------------------- an installed plugin is served


def test_a_plugin_installed_from_a_folder_is_listed_and_its_files_are_served(
    tmp_path: Path, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = _local(tmp_path)
    done = _cli(["plugins", "js-install", f"equitysi/{NAME}", "--path", str(folder)], monkeypatch)
    assert done.exit_code == 0, done.stdout
    body = _listing(client)
    assert list(body) == ["schema", "changes", "cli", "items", "installed", "reviews"]
    (item,) = body["items"]
    assert (item["name"], item["status"], item["commit"], item["error"]) == (NAME, "ok", None, None)
    assert item["source"] == {"kind": "folder", "path": str(folder)}
    assert (item["permissions"], item["connect"]) == (
        ["market.read"],
        ["wss://stream.fixture.test"],
    )
    (plugin,) = body["installed"]
    assert plugin["manifest"] == MANIFEST
    assert plugin["status"] == "ok"
    assert body["reviews"] == []

    entry = client.get(f"/plugins-static/equitysi/{NAME}/folder/index.html")
    assert entry.status_code == 200
    assert entry.headers["content-type"].startswith("text/html")
    assert (
        f"/plugins-static/equitysi/{NAME}/folder/__vth__/shim.js" in entry.text
    )  # the host shim first
    assert 'src="main.js"' in entry.text
    policy = entry.headers["content-security-policy"]
    assert "connect-src wss://stream.fixture.test;" in policy
    assert "default-src 'none'" in policy
    assert entry.headers["permissions-policy"] == "()"
    script = client.get(f"/plugins-static/equitysi/{NAME}/folder/main.js")
    assert (script.status_code, script.text) == (200, FILES["main.js"])
    assert client.get(f"/plugins-static/equitysi/{NAME}/folder/assets/logo.svg").status_code == 200
    assert client.get(f"/plugins-static/equitysi/{NAME}/folder/install.json").status_code == 404
    manifest = client.get(f"/plugins-static/equitysi/{NAME}/folder/vth-plugin.json")
    assert (manifest.status_code, json.loads(manifest.text)) == (200, MANIFEST)  # public, as .json


def test_a_plugin_installed_from_a_git_folder_is_served_under_its_commit(
    repo: Path, commands: Any, client: TestClient
) -> None:
    head = _head(repo)
    commands()
    (item,) = _listing(client)["items"]
    assert (item["name"], item["commit"], item["status"]) == (NAME, head, "ok")
    assert item["source"] == {"kind": "git", "url": repo.as_uri(), "commit": head, "folder": NAME}
    base = f"/plugins-static/{NAME}/{head}"
    assert client.get(f"{base}/index.html").status_code == 200
    assert client.get(f"{base}/main.js").text == FILES["main.js"]
    assert client.get(f"/plugins-static/{NAME}/folder/index.html").status_code == 404
    # a newer commit replaces the old version: one folder, one URL
    second = _commit(repo, {f"{NAME}/main.js": "console.log('two');\n"})
    commands()
    (item,) = _listing(client)["items"]
    assert item["commit"] == second
    assert client.get(f"/plugins-static/{NAME}/{second}/main.js").text == "console.log('two');\n"
    assert client.get(f"{base}/main.js").status_code == 404


def test_the_two_views_of_the_list_name_the_same_plugins_in_the_same_order(
    tmp_path: Path, client: TestClient
) -> None:
    other = {**MANIFEST, "name": "a-chart"}
    _install(
        name="a-chart", path=str(_local(tmp_path, {**FILES, "vth-plugin.json": json.dumps(other)}))
    )
    _install(path=str(_local(tmp_path / "two")))
    body = _listing(client)
    names = [item["name"] for item in body["items"]]
    assert names == ["a-chart", NAME]
    assert [plugin["manifest"]["name"] for plugin in body["installed"]] == names


def test_the_list_of_the_command_is_the_list_of_the_route(
    tmp_path: Path, client: TestClient
) -> None:
    _install(path=str(_local(tmp_path)))
    body = _listing(client)
    expected = plugin_js.js_list()
    # The route adds the plugin id <owner>/<name> to each item (PLG-20); the rest is the command's.
    assert [item.pop("id") for item in body["items"]] == [f"equitysi/{NAME}"]
    assert {key: body[key] for key in expected} == expected


def test_a_removed_plugin_is_gone_from_the_host(tmp_path: Path, client: TestClient) -> None:
    _install(path=str(_local(tmp_path)))
    assert client.get(f"/plugins-static/{NAME}/folder/main.js").status_code == 200
    plugin_js.js_remove(NAME, notice=print, progress=lambda *a, **k: None)
    assert client.get(f"/plugins-static/{NAME}/folder/main.js").status_code == 404
    assert _listing(client)["items"] == []


# ------------------------------------------------------------- what the host must not serve


def test_a_dry_run_review_is_no_plugin_to_the_host(
    repo: Path, commands: Any, client: TestClient
) -> None:
    head = _head(repo)
    commands(dry_run=True)
    body = _listing(client)
    assert (body["items"], body["installed"]) == ([], [])
    (review,) = body["reviews"]
    assert (review["manifest"]["name"], review["commit"]) == (NAME, head)
    assert client.get(f"/plugins-static/{NAME}/{head}/index.html").status_code == 404
    assert client.get(f"/plugins-static/{NAME}/folder/index.html").status_code == 404
    assert client.get(f"/api/v1/plugins-js/{NAME}/datasets").status_code == 404
    assert not (_installed_root() / NAME).exists()


def test_the_reviews_folder_is_neither_listed_nor_served(
    repo: Path, commands: Any, client: TestClient
) -> None:
    commands(dry_run=True)
    review = f"equitysi.{NAME}.json"
    kept = _installed_root() / ".reviews" / review
    assert kept.is_file()
    for path in (
        f"/plugins-static/.reviews/{review}",
        f"/plugins-static/.reviews/x/{review}",
        f"/plugins-static/%2Ereviews/folder/{review}",
        f"/plugins-static/{NAME}/..%2F.reviews/{review}",
        f"/plugins-static/{NAME}/%2E%2E/.reviews/{review}",
    ):
        answer = client.get(path)
        # a 404, or the app shell (the page of the web app, when a build exists): never the file
        shell = answer.text.lstrip().lower().startswith("<!doctype html")
        assert answer.status_code == 404 or shell, path
        assert "vth.plugin.v1" not in answer.text and "staged_at" not in answer.text, path
    assert client.get("/api/v1/plugins-js/.reviews/datasets").status_code == 404
    assert [item["name"] for item in _listing(client)["items"]] == []
    # a review of a plugin that is installed does not make a second copy of it
    commands()
    assert not kept.exists()
    assert [item["name"] for item in _listing(client)["items"]] == [NAME]


def test_a_broken_plugin_is_listed_as_broken_and_never_served(
    tmp_path: Path, client: TestClient
) -> None:
    _install(path=str(_local(tmp_path)))
    (_installed_root() / NAME / "folder" / "index.html").unlink()
    body = _listing(client)
    (item,) = body["items"]
    assert (item["status"], item["commit"]) == ("broken", None)
    assert "the entry file index.html is missing" in item["error"]
    (plugin,) = body["installed"]
    assert (plugin["status"], plugin["manifest"]["name"]) == ("broken", NAME)
    assert plugin["error"] == item["error"]
    assert client.get(f"/plugins-static/{NAME}/folder/main.js").status_code == 404
    assert client.get(f"/api/v1/plugins-js/{NAME}/datasets").status_code == 404


def test_a_refused_install_leaves_nothing_for_the_host(tmp_path: Path, client: TestClient) -> None:
    folder = _local(tmp_path)
    (folder / "run.py").write_text("x\n")
    with pytest.raises(Exception, match="not an allowed file type"):
        _install(path=str(folder))
    assert _listing(client)["items"] == []
    assert client.get(f"/plugins-static/{NAME}/folder/main.js").status_code == 404


def test_a_symbolic_link_cannot_be_planted_and_is_not_served(
    tmp_path: Path, client: TestClient
) -> None:
    _install(path=str(_local(tmp_path)))
    secret = tmp_path / "secret.txt"
    secret.write_text("token")
    (_installed_root() / NAME / "folder" / "leak.txt").symlink_to(secret)
    assert client.get(f"/plugins-static/{NAME}/folder/leak.txt").status_code == 404
    assert client.get(f"/plugins-static/{NAME}/folder/main.js").status_code == 200


def test_the_host_keeps_serving_a_folder_that_was_put_there_by_hand(
    tmp_path: Path, client: TestClient
) -> None:
    _install(path=str(_local(tmp_path)))
    (_installed_root() / NAME / "install.json").unlink()
    (item,) = _listing(client)["items"]
    assert (item["status"], item["source"]) == ("ok", None)
    assert client.get(f"/plugins-static/{NAME}/folder/main.js").status_code == 200


def test_the_install_writes_where_the_host_reads_when_the_folder_is_named_by_the_environment(
    tmp_path: Path, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    elsewhere = tmp_path / "elsewhere"
    monkeypatch.setenv(js_plugins.PLUGINS_DIR_ENV, str(elsewhere))
    _install(path=str(_local(tmp_path)))
    assert (elsewhere / NAME / "folder" / "index.html").is_file()
    assert not _installed_root().exists()
    assert client.get(f"/plugins-static/{NAME}/folder/index.html").status_code == 200
