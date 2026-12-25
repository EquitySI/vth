"""The read-only ``plugins`` commands of the desktop app (UX-08o, ``cli/commands/plugins_desktop.py``):
each answers what its REST route answers, from the same service, and none opens a way to change a
plugin. A change stays terminal-only: the change commands are out of the gateway and the app's
allow-list, refuse a bot and a program, and ``plugins offers`` never offers a click or a pairing.
"""

from __future__ import annotations

import base64
import json
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from vector_trading.cli.main import app
from vector_trading.server.app import create_app
from vector_trading.services import data, js_plugins, plugin_change_rules
from vector_trading.services.settings import Settings, load_settings

pytestmark = pytest.mark.integration

HEADERS = {"Sec-Fetch-Site": "same-origin", "Host": "localhost:8000"}
NEW = (
    "plugins asset",
    "plugins catalog",
    "plugins entry",
    "plugins js-datasets",
    "plugins js-file",
    "plugins js-history",
    "plugins offers",
)
CHANGES = (
    "plugins install",
    "plugins update",
    "plugins remove",
    "plugins pin",
    "plugins unpin",
    "plugins js-install",
    "plugins js-remove",
    "plugins js-update",
    "plugins js-use",
    "plugins js-pin",
    "plugins js-unpin",
    "plugins js-prune",
)


def _manifest(**extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "schema": "vth.plugin.v1",
        "name": "demo",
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


def _install(root: Path, **extra: Any) -> Path:
    folder = root / "demo" / "folder"
    folder.mkdir(parents=True)
    (folder / "vth-plugin.json").write_text(json.dumps(_manifest(**extra)), encoding="utf-8")
    (folder / "index.html").write_text(
        "<!doctype html><html><head><title>x</title></head><body>hi</body></html>",
        encoding="utf-8",
    )
    (folder / "app.js").write_text("window.ok = true;", encoding="utf-8")
    (folder / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")
    return folder


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "plugins-js"
    folder.mkdir()
    monkeypatch.setenv(js_plugins.PLUGINS_DIR_ENV, str(folder))
    return folder


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    for name in ("VT_BOT_ID", "VT_HOME", "VT_ALPHAS_DIR", "VT_CONNECTORS"):
        monkeypatch.delenv(name, raising=False)
    home = tmp_path / "home"
    for name in ("data", "alphas", "profiles"):
        (home / name).mkdir(parents=True)
    return load_settings({"VT_HOME": str(home)}).ensure()


@pytest.fixture
def client(settings: Settings, tmp_path: Path) -> Iterator[TestClient]:
    with TestClient(create_app(settings, web_dist=tmp_path / "no-web-ui"), headers=HEADERS) as up:
        yield up


def _run(settings: Settings, *argv: str) -> tuple[int, dict[str, Any]]:
    done = CliRunner().invoke(app, [*argv, "--json", "--home", str(settings.home)])
    return done.exit_code, json.loads(done.stdout)


def _bytes(envelope: dict[str, Any]) -> bytes:
    assert envelope["ok"], envelope
    return base64.b64decode(envelope["data"]["data"])


# ------------------------------------------------------------------- a JS plugin's tab


def test_js_file_serves_what_the_static_route_serves(
    root: Path, settings: Settings, client: TestClient
) -> None:
    _install(root)
    for path in ("index.html", "app.js", "logo.png", js_plugins.SHIM_PATH):
        code, envelope = _run(settings, "plugins", "js-file", "equitysi/demo", "folder", path)
        assert code == 0, envelope
        assert envelope["schema"] == "vt.plugins.js.file.v1"
        served = client.get(f"/plugins-static/equitysi/demo/folder/{path}")
        assert served.status_code == 200
        assert _bytes(envelope) == served.content, path
        media = envelope["data"]["media"].split(";")[0]
        assert media == served.headers["content-type"].split(";")[0]
    # the entry page carries the shim first, at the address the page reads it from
    _, entry = _run(settings, "plugins", "js-file", "demo", "folder", "index.html")
    assert b"/plugins-static/equitysi/demo/folder/__vth__/shim.js" in _bytes(entry)


@pytest.mark.parametrize(
    "path", ["../vth-plugin.json", "install.json", "notes.md", "nothing.js", "a/../../x.js"]
)
def test_js_file_reads_nothing_outside_the_plugin_or_off_the_list(
    root: Path, settings: Settings, path: str
) -> None:
    _install(root)
    (root / "demo" / "folder" / "notes.md").write_text("x", encoding="utf-8")
    code, envelope = _run(settings, "plugins", "js-file", "equitysi/demo", "folder", path)
    assert code == 1
    assert envelope["error"]["code"] == "DATA_ERROR"


def test_js_file_of_a_plugin_that_is_not_installed_is_refused(
    root: Path, settings: Settings
) -> None:
    code, envelope = _run(settings, "plugins", "js-file", "acme/ghost", "folder", "index.html")
    assert (code, envelope["error"]["code"]) == (1, "DATA_ERROR")
    code, envelope = _run(settings, "plugins", "js-file", "Bad Id!", "folder", "index.html")
    assert (code, envelope["error"]["code"]) == (1, "CONFIG_ERROR")


def test_js_datasets_and_history_answer_what_the_routes_answer(
    root: Path, settings: Settings, client: TestClient
) -> None:
    _install(root)
    data.generate_sample(settings, "sample_panel", symbols=2, bars_per_symbol=40, interval="1d")
    code, listed = _run(settings, "plugins", "js-datasets", "equitysi/demo")
    assert code == 0, listed
    assert (
        listed["data"]["datasets"] == client.get("/api/v1/plugins-js/equitysi/demo/datasets").json()
    )
    symbol = listed["data"]["datasets"][0]["symbols"][0]
    argv = ["--dataset", "sample_panel", "--symbols", symbol, "--limit", "5"]
    code, bars = _run(settings, "plugins", "js-history", "equitysi/demo", *argv)
    assert code == 0, bars
    route = client.get(
        "/api/v1/plugins-js/equitysi/demo/history",
        params={"dataset": "sample_panel", "symbols": symbol, "limit": 5},
    ).json()
    assert {key: bars["data"][key] for key in route} == route
    assert len(bars["data"]["close"]) == 5


def test_a_host_read_is_refused_with_the_code_of_the_host_api(
    root: Path, settings: Settings
) -> None:
    _install(root, permissions=[])
    data.generate_sample(settings, "sample_panel", symbols=2, bars_per_symbol=20, interval="1d")
    code, envelope = _run(settings, "plugins", "js-datasets", "equitysi/demo")
    assert code == 1
    assert envelope["error"]["details"] == {"host_code": "PERMISSION"}
    argv = ["plugins", "js-history", "equitysi/demo", "--dataset", "sample_panel"]
    assert _run(settings, *argv)[1]["error"]["details"] == {"host_code": "PERMISSION"}


def test_a_history_read_keeps_to_the_closed_vocabulary(root: Path, settings: Settings) -> None:
    _install(root)
    data.generate_sample(settings, "sample_panel", symbols=2, bars_per_symbol=20, interval="1d")
    base = ["plugins", "js-history", "equitysi/demo", "--dataset"]
    _, bad = _run(settings, *base, "sample_panel", "--symbols", "NOT_LISTED")
    assert bad["error"]["details"] == {"host_code": "INVALID"}
    _, many = _run(settings, *base, "sample_panel", "--limit", "5001")
    assert many["error"]["details"] == {"host_code": "INVALID"}
    _, gone = _run(settings, *base, "nope")
    assert gone["error"]["code"] == "DATA_ERROR"


# ------------------------------------------------------------------- the Plugins page


def test_catalog_entry_and_asset_call_the_services_of_the_routes(
    settings: Settings, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.services.plugin_sources import files, views

    asked: list[Any] = []
    listing = {"schema": "vt.plugins.catalog.v1", "kind": "all", "revision": "abc", "entries": []}
    listing |= {"checked_at": "2026-12-19T00:00:00Z", "changes": "terminal", "reason": None}

    def catalog(kind: str, **_: Any) -> dict[str, Any]:
        asked.append(("catalog", kind))
        return listing

    def entry(item: str, **_: Any) -> dict[str, Any]:
        if item != "equitysi/demo":
            raise files.NotListed(item)
        return {"schema": "vt.plugins.entry.v1", "id": item, "title": "Demo"}

    def asset(source: str, revision: str, path: str, **_: Any) -> tuple[bytes, str]:
        asked.append(("asset", source, revision, path))
        return b"\x89PNG", "image/png"

    monkeypatch.setattr(views, "catalog_listing", catalog)
    monkeypatch.setattr(files, "read_entry", entry)
    monkeypatch.setattr(files, "read_asset", asset)

    code, envelope = _run(settings, "plugins", "catalog", "--kind", "all")
    assert (code, envelope["data"]) == (0, listing)
    assert client.get("/api/v1/plugins/catalog?kind=all").json() == listing
    _, shown = _run(settings, "plugins", "entry", "equitysi/demo")
    assert shown["data"] == client.get("/api/v1/plugins/entry?id=equitysi/demo").json()
    code, missing = _run(settings, "plugins", "entry", "acme/ghost")
    assert (code, missing["error"]["code"]) == (1, "DATA_ERROR")
    _, picture = _run(settings, "plugins", "asset", "default", "abc", "x/cover.png")
    assert _bytes(picture) == b"\x89PNG"
    assert picture["data"]["media"] == "image/png"
    assert asked[0] == ("catalog", "all")
    assert ("asset", "default", "abc", "x/cover.png") in asked


def test_entry_reads_a_version_and_prints_the_two_texts(
    settings: Settings, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.services.plugin_sources import files

    commit, asked = "b" * 40, []
    readme = {"state": "ready", "from": "release", "version": "1.0.1", "commit": commit}
    entry = {
        "schema": "vt.plugins.entry.v1", "id": "equitysi/demo", "title": "Demo", "kind": "js",
        "display_name": "Demo", "revision": "abc", "version": "1.0.1", "commit": commit,
        "description": "What it does.", "changelog": "## 1.0.1\nFaster.",
        "readme": {**readme, "cut": False, "pictures": []},
    }  # fmt: skip

    def read(item: str, *, version: str | None = None, **_: Any) -> dict[str, Any]:
        asked.append(version)
        if version == "9.9.9":
            raise files.NotListed(item)
        return entry

    monkeypatch.setattr(files, "read_entry", read)
    _, shown = _run(settings, "plugins", "entry", "equitysi/demo", "--version", "1.0.1")
    route = client.get("/api/v1/plugins/entry?id=equitysi/demo&version=1.0.1").json()
    assert shown["data"] == route == entry
    code, missing = _run(settings, "plugins", "entry", "equitysi/demo", "--version", "9.9.9")
    assert (code, missing["error"]["code"]) == (1, "DATA_ERROR")
    assert "no item 'equitysi/demo' with version '9.9.9'" in missing["error"]["message"]

    text = CliRunner().invoke(app, ["plugins", "entry", "equitysi/demo"])
    assert text.exit_code == 0, text.output
    for line in ("What it does.", "Faster.", commit, "ready"):
        assert line in text.output
    entry |= {"readme": None, "commit": None}  # an entry of a version 1 catalog
    text = CliRunner().invoke(app, ["plugins", "entry", "equitysi/demo"])
    assert text.exit_code == 0 and "ready" not in text.output
    assert asked == ["1.0.1", "1.0.1", "9.9.9", None, None]


def test_catalog_refuses_an_unknown_kind(settings: Settings) -> None:
    code, envelope = _run(settings, "plugins", "catalog", "--kind", "ruby")
    assert (code, envelope["error"]["code"]) == (1, "CONFIG_ERROR")


# ------------------------------------------------------------------- no change through a command


@pytest.mark.parametrize("git", [(2, 45), None])
@pytest.mark.parametrize("mode", ["editable", "frozen_sidecar"])
def test_offers_never_offer_a_click_or_a_pairing(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, git: Any, mode: str
) -> None:
    from vector_trading.services import plugin_manager

    monkeypatch.setattr(plugin_change_rules, "git_version", lambda: git)
    monkeypatch.setattr(plugin_manager, "_install_mode", lambda: mode)
    code, envelope = _run(settings, "plugins", "offers")
    assert code == 0, envelope
    offers = envelope["data"]
    assert envelope["schema"] == "vt.plugins.changes.v1"
    assert offers["ui_session"] == {"paired": False, "expires_at": None, "can_pair": False}
    for kind, offer in offers["kinds"].items():
        assert offer["changes"] in ("terminal", "none", "by_hand"), (kind, offer)
    reasons = {offer["reason"] for offer in offers["kinds"].values()}
    assert reasons <= {"desktop_app", "no_terminal", "no_git", "frozen_bundle", "windows_python"}
    # what this machine cannot change at all keeps its own reason, as on the page of the server
    page = plugin_change_rules.offered(local=True)["kinds"]
    for kind, offer in offers["kinds"].items():
        if page[kind]["changes"] in ("click", "pair"):
            assert offer["reason"] == "desktop_app"
        else:
            assert offer == page[kind]


def test_offers_stay_terminal_however_the_environment_looks(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.cli import runner

    monkeypatch.setattr(plugin_change_rules, "git_version", lambda: (2, 45))
    monkeypatch.setattr(runner, "_leads_terminal", lambda: True)
    monkeypatch.setattr(sys, "argv", ["vth", "plugins", "offers"])
    _, envelope = _run(settings, "plugins", "offers")
    assert {o["changes"] for o in envelope["data"]["kinds"].values()} <= {"terminal", "none"}


def test_the_new_commands_are_reads_on_the_gateway_and_the_changes_are_not() -> None:
    from vector_trading.cli.runner import REGISTRY

    for name in NEW:
        assert REGISTRY[name].gateway is True, name
    for name in CHANGES:
        assert REGISTRY[name].gateway is False, name
    allowed = {
        row["name"]
        for row in json.loads(
            (
                Path(__file__).resolve().parents[2] / "apps/desktop/src-tauri/allowlist.json"
            ).read_text()
        )
    }
    assert set(NEW) <= allowed
    assert not set(CHANGES) & allowed
    plugins = {name for name in allowed if name.startswith("plugins ")}
    assert not any(word in name for name in plugins for word in ("prepare", "apply", "pair"))


@pytest.mark.parametrize("change", ["js-install", "install", "js-pin"])
def test_a_program_that_starts_vth_as_the_app_does_cannot_change_a_plugin(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    """The app's ``vth`` runs as a child with no terminal: a change is refused before it runs."""
    from vector_trading.cli import runner

    monkeypatch.setattr(runner, "_leads_terminal", lambda: False)
    argv = ["plugins", change, "equitysi/demo"]
    monkeypatch.setattr(sys, "argv", ["vth", *argv])
    code, envelope = _run(settings, *argv)
    assert code == 1
    assert "runs only when a person types it on their own terminal" in envelope["error"]["message"]


@pytest.mark.parametrize("name", NEW)
def test_the_phone_and_the_father_are_refused_the_new_commands(name: str) -> None:
    from vector_trading.services.bots.scopes import FATHER_DENY
    from vector_trading.services.remote.scopes import MOBILE, REFUSED

    assert name in REFUSED and name not in MOBILE
    assert name in FATHER_DENY


def test_the_gateway_runs_a_read_and_refuses_a_change(
    root: Path, settings: Settings, client: TestClient
) -> None:
    _install(root)
    read = client.post(
        "/api/v1/cli", json={"argv": ["plugins", "js-file", "equitysi/demo", "folder", "app.js"]}
    ).json()
    assert read["ok"], read
    assert _bytes(read) == b"window.ok = true;"
    refused = client.post(
        "/api/v1/cli", json={"argv": ["plugins", "js-install", "equitysi/demo", "--path", "x"]}
    ).json()
    assert refused["ok"] is False
