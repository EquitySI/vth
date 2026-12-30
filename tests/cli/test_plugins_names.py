"""The names of plugins as a person types them (Spec 41 section 8.6): ``vth plugins`` from the
catalog to the installed page, with two owners who use one name and a name that another plugin had.

The catalog is made up. Its repository is a real local git repository and its raw host is served
from that; the home and the store are throwaway folders. No network.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from vector_trading.cli import runner
from vector_trading.cli.main import app
from vector_trading.services import js_plugins, plugin_packages
from vector_trading.services import plugin_manager as pm
from vector_trading.services.plugin_sources import registry
from vector_trading.services.plugin_sources.raw_http import Reply
from vector_trading.services.plugin_sources.raw_source import RawSource

GIT = shutil.which("git") or "git"

pytestmark = pytest.mark.integration

REPO = "https://github.com/test/community"
OURS, THEIRS = "equitysi/demo", "kimnt93/demo"
OLD, NEW = "equitysi/old-demo", "kimnt93/new-demo"


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(
        [GIT, *args], cwd=repo, capture_output=True, text=True, check=True, timeout=60
    )
    return done.stdout.strip()


class Shop:
    """The community repository and its raw host. ``read`` is every file asked for that is not the
    catalog."""

    def __init__(self, repo: Path) -> None:
        self.repo, self.commit = repo, ""
        self.lines: list[dict[str, Any]] = []
        self.read: list[str] = []

    def release(self, *plugin_ids: str) -> None:
        """Commit version 1.0.0 of each page."""
        for plugin_id in plugin_ids:
            folder = self.repo / "page" / plugin_id / "src"
            folder.mkdir(parents=True)
            manifest = {
                "schema": "vth.plugin.v1", "name": plugin_id.split("/")[1], "title": "Demo",
                "version": "1.0.0", "entry": "index.html", "host_api": 1, "sends": "nothing",
            }  # fmt: skip
            (folder / "vth-plugin.json").write_text(json.dumps(manifest))
            (folder / "index.html").write_text(f"<p>{plugin_id}</p>\n")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", "release")
        self.commit = _git(self.repo, "rev-parse", "HEAD")

    def publish(self, *plugin_ids: str, **former: str) -> None:
        """The catalog holds these pages in this order; ``former`` is a former name by owner."""
        self.lines = [
            {
                "owner": owner, "name": name, "title": "Demo", "kind": "page", "latest": "1.0.0",
                "versions": [{"version": "1.0.0", "commit": self.commit}],
                **({"former_names": [former[owner]]} if owner in former else {}),
            }
            for owner, name in (plugin_id.split("/") for plugin_id in plugin_ids)
        ]  # fmt: skip

    def get(self, path: str, *, etag: str | None, limit: int, timeout: float = 10.0) -> Reply:
        ref, _, file = path.removeprefix("/test/community/").partition("/")
        if file == "releases.json":
            return Reply(404, None, b"")
        if file == "index.json":
            document = {
                "schema": "vth.plugin.catalog.v3", "revision": 7,
                "generated_at": "2026-12-24T09:00:00Z", "entries": self.lines,
            }  # fmt: skip
            body = json.dumps(document).encode()
        else:
            self.read.append(path)
            shown = subprocess.run(
                [GIT, "show", f"{ref}:{file}"], cwd=self.repo, capture_output=True, check=False
            )
            if shown.returncode != 0:
                return Reply(404, None, b"")
            body = shown.stdout
        return Reply(200, f'"{hashlib.sha256(body).hexdigest()[:16]}"', body)


@pytest.fixture
def shop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Shop:
    home = tmp_path / "home"
    home.mkdir()
    for key in list(os.environ):
        if key.startswith(("GIT_", "VT_")):
            monkeypatch.delenv(key)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("VT_HOME", str(tmp_path / "vt"))
    monkeypatch.setenv(js_plugins.PLUGINS_DIR_ENV, str(tmp_path / "pages"))
    monkeypatch.setattr(pm, "GIT_PROTOCOL", "file")
    monkeypatch.setattr(runner, "_typed_local", lambda _args: True)
    repo = tmp_path / "community"
    repo.mkdir()
    _git(repo, "config", "--global", "user.email", "t@example.test")
    _git(repo, "config", "--global", "user.name", "t")
    _git(repo, "init", "-q", "-b", "main")
    made = Shop(repo)
    made.release(OURS, THEIRS, OLD, NEW)
    source = RawSource("github", REPO, cache=tmp_path / "cache", http=made, stage_url=repo.as_uri())
    monkeypatch.setattr(registry, "sources", lambda: (source,))
    return made


def _vth(*args: str) -> tuple[int, str]:
    """``vth plugins <args>`` typed at a terminal: the exit code and all that it printed."""
    done = CliRunner().invoke(app, ["plugins", *args])
    return done.exit_code, done.output


def _data(*args: str) -> Any:
    code, out = _vth(*args, "--json")
    assert code == 0, out
    return json.loads(out[out.index("{") :])["data"]


def _installed() -> list[str]:
    root = js_plugins.plugins_root()
    return sorted(plugin_id for plugin_id, _folder in js_plugins.plugin_layouts(root))


@pytest.mark.parametrize("order", [(OURS, THEIRS), (THEIRS, OURS)], ids=["ours", "theirs"])
def test_a_name_of_two_owners_installs_nothing_and_lists_both(
    shop: Shop, order: tuple[str, str]
) -> None:
    shop.publish(*order)
    code, out = _vth("install", "demo")
    assert code == 1
    assert "demo is the name of 2 plugins. Give the full id:" in out
    ours, theirs = (out.index(f"vth plugins install {plugin}") for plugin in (OURS, THEIRS))
    assert ours < theirs, "sorted by id, in every order of the catalog"
    assert (_installed(), shop.read) == ([], [])


@pytest.mark.parametrize("plugin_id", [OURS, THEIRS])
def test_a_name_of_one_owner_installs_that_plugin(shop: Shop, plugin_id: str) -> None:
    shop.publish(plugin_id)
    code, out = _vth("install", "demo")
    assert code == 0, out
    assert _installed() == [plugin_id]


def _table(command: str) -> dict[str, list[str]]:
    """The rows of a table by the text of their first column; every cell here is one word."""
    code, out = _vth(command)
    assert code == 0, out
    rows = [line.split() for line in out.splitlines() if line.strip()]
    return {row[0]: row for row in rows}


def test_the_tables_show_the_short_name_of_equitysi_and_the_owner_of_any_other(
    shop: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    shop.publish(OURS, THEIRS)
    rows = _table("catalog")
    assert rows["Name"][:4] == ["Name", "Id", "Kind", "Tier"]
    assert rows["demo"][:4] == ["demo", OURS, "page", "official"]
    assert rows[THEIRS][:4] == [THEIRS, THEIRS, "page", "community"]
    for plugin_id in (OURS, THEIRS):
        assert _vth("install", plugin_id)[0] == 0
    # A source that holds the packages too: ``list`` has no row for one that none holds.
    monkeypatch.setattr(plugin_packages, "offered", lambda _name: True)
    rows = _table("list")
    assert rows["Name"][:5] == ["Name", "Id", "Kind", "Tier", "Status"]
    rows = _table("js-list")
    assert rows["Name"][:3] == ["Name", "Id", "Tier"]
    assert rows["demo"][:3] == ["demo", OURS, "official"]
    assert rows[THEIRS][:3] == [THEIRS, THEIRS, "community"]


def test_remove_takes_the_name_of_the_only_installed_plugin(shop: Shop) -> None:
    shop.publish(OURS, THEIRS)
    assert _data("install", THEIRS)["display_name"] == THEIRS
    assert _installed() == [THEIRS]
    done = _data("remove", "demo")
    assert (done["name"], done["display_name"], done["status"]) == (THEIRS, THEIRS, "changed")
    assert _installed() == []


def test_remove_of_a_name_of_two_installed_plugins_removes_none(shop: Shop) -> None:
    shop.publish(OURS, THEIRS)
    for plugin_id in (OURS, THEIRS):
        assert _vth("install", plugin_id)[0] == 0
    code, out = _vth("remove", "demo")
    assert code == 1
    assert f"vth plugins remove {OURS}" in out and f"vth plugins remove {THEIRS}" in out
    assert _installed() == [OURS, THEIRS]


@pytest.mark.parametrize("order", [(OLD, NEW), (NEW, OLD)], ids=["present", "former"])
def test_a_present_name_wins_over_a_former_one(shop: Shop, order: tuple[str, str]) -> None:
    shop.publish(*order, kimnt93="old-demo")
    code, out = _vth("install", "old-demo")
    assert code == 0, out
    assert _installed() == [OLD]
    code, out = _vth("install", "kimnt93/old-demo")
    assert code == 0, out
    assert f"kimnt93/old-demo is now {NEW}" in out
    assert _installed() == [OLD, NEW]


def test_a_bare_former_name_installs_nothing_and_names_the_command(shop: Shop) -> None:
    shop.publish(NEW, kimnt93="old-demo")
    code, out = _vth("install", "old-demo")
    assert code == 1
    assert f"old-demo is now {NEW}. Run: vth plugins install {NEW}" in " ".join(out.split())
    assert (_installed(), shop.read) == ([], [])


@pytest.mark.parametrize("order", [(OLD, NEW), (NEW, OLD)], ids=["present", "former"])
def test_remove_never_reads_a_present_name_as_a_former_one(
    shop: Shop, order: tuple[str, str]
) -> None:
    shop.publish(*order, kimnt93="old-demo")
    assert _vth("install", NEW)[0] == 0
    code, out = _vth("remove", "old-demo")
    assert code == 1
    assert (
        f"old-demo is {OLD}, which is not installed. {NEW} had this name before. Give the full id."
        in " ".join(out.split())
    )
    assert _installed() == [NEW]
