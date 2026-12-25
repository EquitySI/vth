"""One rule for the names of plugins (Spec 41 section 8.6): the pure rule of ``extensions/names.py``
and what the services make of it, from the mark of an installed plugin to a former name and address.

The catalog is made up and is served from memory; packages, profiles and pages are really placed, by
the fake pip and the local repository of ``test_plugin_versions_python``. A test that says "before
any git call" has a git that fails it. No network.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
import test_plugin_versions_python as packages
from fastapi.testclient import TestClient
from test_plugin_datasets import Vendor
from test_plugin_manager import git_home  # noqa: F401
from test_plugin_release_install import _dataset as _recipe_files
from test_plugin_release_install import _profile as _profile_files
from test_plugin_sources import Clock
from test_plugin_ui_session import BASE, PREPARE, UI, make_page, pair, post
from test_plugin_versions_python import EXEC, FOLDER, STAMP, _exec_files, world  # noqa: F401
from typer.testing import CliRunner

from vector_trading.cli import runner
from vector_trading.cli.main import app
from vector_trading.errors import ConfigError
from vector_trading.extensions import names
from vector_trading.extensions.names import Known, Named
from vector_trading.services import (
    dataset_tier,
    js_plugins,
    plugin_datasets,
    plugin_install,
    plugin_js_store,
    plugin_js_update,
    plugin_js_versions,
    plugin_list,
    plugin_packages,
    plugin_pins,
    plugin_profiles,
    plugin_sources,
)
from vector_trading.services import plugin_manager as pm
from vector_trading.services.connector_venues import owner_fields
from vector_trading.services.plugin_sources import lookup, views
from vector_trading.services.plugin_sources.raw_http import Reply
from vector_trading.services.settings import load_settings
from vector_trading.services.sources import Http
from vector_trading.services.sources.binance import BinanceSource

pytestmark = pytest.mark.integration

SHIPPED = "https://git.example.test/catalog/list.git"
CATALOG = {"kind": "catalog"}
OURS = Named("equitysi/demo", "equitysi", "demo", "page", True)
THEIRS = Named("kimnt93/demo", "kimnt93", "demo", "page", False)
FORMER = Named(
    "kimnt93/new-demo", "kimnt93", "new-demo", "page", False, None, ("old-demo",),
    "https://github.com/kimnt93/new-demo",
)  # fmt: skip
PRESENT = Named("equitysi/old-demo", "equitysi", "old-demo", "page", True)
A = "a" * 40


def _git_source(url: str) -> dict[str, Any]:
    return {"kind": "git", "url": url}


# ------------------------------------------------------------------------------ the pure rule


@pytest.mark.parametrize(
    ("source", "official"),
    [
        (CATALOG, True),
        (_git_source("https://github.com/EquitySI/demo"), True),
        (_git_source("https://github.com/equitysi/demo.git"), True),
        (_git_source("https://github.com/EQUITYSI/demo/"), True),
        (_git_source(SHIPPED), True),
        (_git_source("https://github.com/equitysi-x/demo"), False),
        (_git_source("https://github.com.example.test/EquitySI/demo"), False),
        (_git_source("https://git.example.test/EquitySI/demo"), False),
        (_git_source("http://github.com/EquitySI/demo"), False),
        (_git_source("https://github.com/kimnt93/demo"), False),
        (_git_source("https://github.com/EquitySI/.."), False),
        ({"kind": "folder", "path": "/x/EquitySI/demo"}, False),
        ({"kind": "folder", "url": "https://github.com/EquitySI/demo"}, False),
        ({"kind": "git"}, False),
        ({}, False),
        (None, False),
    ],
)
def test_official_is_what_came_from_equitysi(source: Any, official: bool) -> None:
    assert names.is_official("equitysi", source, [SHIPPED]) is official
    assert names.is_official("kimnt93", source, [SHIPPED]) is False, "the owner is needed too"
    assert names.is_official("", source, [SHIPPED]) is False
    shown = names.display_name("equitysi", "demo", official)
    assert shown == ("demo" if official else "equitysi/demo")


def test_a_package_without_an_owner_is_shown_by_its_own_name() -> None:
    assert names.display_name("", "my-feed", False) == "my-feed"
    assert names.display_name("kimnt93", "demo", False) == "kimnt93/demo"


def _known(*plugins: Named, lines: tuple[Named, ...] | None = None) -> Known:
    return Known(plugins, plugins if lines is None else lines, installed=lines is not None)


def _chosen(text: str, known: Known, command: str = "install") -> tuple[str, str | None]:
    choice = names.resolve(text, known, command=command)
    assert choice is not None, text
    return choice.plugin.id, choice.notice


@pytest.mark.parametrize("order", [(OURS, THEIRS), (THEIRS, OURS)], ids=["ours", "theirs"])
def test_the_steps_of_a_typed_name_for_two_owners(order: tuple[Named, Named]) -> None:
    feed = Named("equitysi.bybit", "equitysi", "bybit", "source", True, "vth-data-bybit")
    known = _known(*order, feed)
    for text in ("equitysi/demo", "equitysi.demo", "vth/demo"):
        assert _chosen(text, known) == ("equitysi/demo", None)
    assert _chosen("kimnt93/demo", known) == ("kimnt93/demo", None)
    for text in ("vth-data-bybit", "VTH_Data.Bybit", "bybit", "equitysi.bybit"):
        assert _chosen(text, known) == ("equitysi.bybit", None)
    with pytest.raises(ConfigError) as error:
        names.resolve("demo", known, command="install")
    assert str(error.value) == (
        "demo is the name of 2 plugins. Give the full id:\n"
        "  equitysi/demo  page  official   vth plugins install equitysi/demo\n"
        "  kimnt93/demo   page  community  vth plugins install kimnt93/demo"
    )
    assert names.resolve("nobody", known, command="install") is None
    assert names.resolve("nobody/demo", known, command="install") is None


def test_a_page_and_a_package_of_one_owner_are_told_apart_by_the_id() -> None:
    package = Named("kimnt93.demo", "kimnt93", "demo", "connector", False, "kimnt93.demo")
    known = _known(THEIRS, package)
    assert _chosen("kimnt93.demo", known)[0] == "kimnt93.demo"
    assert _chosen("kimnt93/demo", known)[0] == "kimnt93/demo"
    with pytest.raises(ConfigError, match=r"vth plugins install kimnt93\.demo"):
        names.resolve("demo", known, command="install")


def test_a_former_name_leads_on_but_a_bare_one_installs_nothing() -> None:
    notice = "kimnt93/old-demo is now kimnt93/new-demo"
    assert _chosen("kimnt93/old-demo", _known(FORMER)) == ("kimnt93/new-demo", notice)
    with pytest.raises(ConfigError) as error:
        names.resolve("old-demo", _known(FORMER), command="install")
    assert str(error.value) == (
        "old-demo is now kimnt93/new-demo. Run: vth plugins install kimnt93/new-demo"
    )
    here = _known(FORMER, lines=(FORMER,))
    assert _chosen("old-demo", here, "remove") == (
        "kimnt93/new-demo", "old-demo is now kimnt93/new-demo",
    )  # fmt: skip


@pytest.mark.parametrize("lines", [(PRESENT, FORMER), (FORMER, PRESENT)], ids=["now", "before"])
def test_a_present_name_is_never_read_as_a_former_one(lines: tuple[Named, Named]) -> None:
    assert _chosen("old-demo", _known(*lines)) == ("equitysi/old-demo", None)
    with pytest.raises(ConfigError) as error:
        names.resolve("old-demo", _known(FORMER, lines=lines), command="remove")
    assert str(error.value) == (
        "old-demo is equitysi/old-demo, which is not installed. kimnt93/new-demo had this name "
        "before. Give the full id."
    )


@pytest.mark.parametrize(
    ("typed", "read"),
    [
        ("https://github.com/kimnt93/old-demo", "https://github.com/kimnt93/new-demo"),
        ("https://GitHub.com/KimNT93/Old-Demo.git", "https://github.com/kimnt93/new-demo"),
        ("https://github.com/kimnt93/new-demo.git", "https://github.com/kimnt93/new-demo.git"),
        ("https://github.com/EquitySI/old-demo", "https://github.com/EquitySI/old-demo"),
        ("https://git.example.test/kimnt93/old-demo", "https://git.example.test/kimnt93/old-demo"),
        ("https://github.com/kimnt93/other", "https://github.com/kimnt93/other"),
    ],
)
def test_a_former_address_leads_to_the_present_repository(typed: str, read: str) -> None:
    assert names.current_address(typed, [OURS, FORMER]) == read


# ------------------------------------------------------------------- a machine with a catalog


def _line(plugin_id: str, kind: str = "page", *former: str, **more: Any) -> dict[str, Any]:
    """A line of the version 3 catalog, with its own repository when it had another name."""
    owner, name = plugin_id.split("/")
    line = {
        "owner": owner, "name": name, "title": "Demo", "kind": kind, "latest": "1.0.0",
        "versions": [{"version": "1.0.0", "commit": A}], **more,
    }  # fmt: skip
    if former:
        line |= {
            "former_names": list(former),
            "repository": f"https://github.com/{owner}/{name}",
        }
    return line


class Host:
    """The raw host of the catalog; it holds no other file."""

    def __init__(self) -> None:
        self.lines: list[dict[str, Any]] = []

    def get(self, path: str, *, etag: str | None, limit: int, timeout: float = 10.0) -> Reply:
        if not path.endswith("/main/index.json"):
            return Reply(404, None, b"")
        document = {
            "schema": "vth.plugin.catalog.v3", "revision": 1, "generated_at": STAMP,
            "entries": self.lines,
        }  # fmt: skip
        return Reply(200, None, json.dumps(document).encode())


class Machine:
    def __init__(self, world: packages.World, host: Host, clock: Clock, folder: Path) -> None:  # noqa: F811
        self.world, self.host, self.clock, self.folder = world, host, clock, folder
        self.settings = load_settings({"VT_HOME": str(folder / "vt")}).ensure()

    def publish(self, *lines: dict[str, Any]) -> None:
        """This catalog is the local copy too."""
        self.host.lines = list(lines)
        self.clock.after(700)
        self.world.source.catalog()

    def page(self, plugin_id: str, source: dict[str, Any] | None = None) -> Path:
        """Install version 1.0.0 of a page; ``source`` is then written as where it came from.
        Returns its ``install.json``."""
        made = self.folder / plugin_id.replace("/", "-")
        made.mkdir(exist_ok=True)
        manifest = {
            "schema": "vth.plugin.v1", "name": plugin_id.split("/")[1], "title": "Demo",
            "version": "1.0.0", "entry": "index.html", "host_api": 1, "sends": "nothing",
        }  # fmt: skip
        (made / "vth-plugin.json").write_text(json.dumps(manifest))
        (made / "index.html").write_text("<p>demo</p>")
        _js_install(plugin_id, path=str(made))
        root = js_plugins.plugins_root()
        record = js_plugins.plugin_folder(root, plugin_id) / "1.0.0" / "install.json"
        if source is not None:
            written = json.loads(record.read_text())
            record.write_text(json.dumps({**written, "source": source, "commit": A}))
        return record


@pytest.fixture
def machine(
    world: packages.World,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Machine:
    monkeypatch.setenv("VT_HOME", str(tmp_path / "vt"))
    monkeypatch.setenv(js_plugins.PLUGINS_DIR_ENV, str(tmp_path / "pages"))
    host, clock = Host(), Clock()
    monkeypatch.setattr(world.source, "_http", host)
    monkeypatch.setattr(world.source, "_clock", clock)
    return Machine(world, host, clock, tmp_path)


def _js_install(plugin_id: str, **at: Any) -> dict[str, Any]:
    given = {"url": None, "commit": None, "path": None, "folder": None, "dry_run": False, **at}
    return plugin_js_versions.js_install(plugin_id, notice=_say, progress=_say, **given)


def _say(*_args: Any) -> None:
    return None


def _change(
    machine: Machine, action: str, name: str, notice: Callable[[str], None] = _say
) -> dict[str, Any]:
    common: dict[str, Any] = {"settings": machine.settings, "notice": notice, "progress": _say}
    if action == "remove":
        return plugin_install.remove(name, **common)
    return plugin_install.update(name, None, **common)


def _no_git(monkeypatch: pytest.MonkeyPatch) -> None:
    def run(argv: list[str], **_kw: Any) -> Any:
        raise AssertionError(f"no process may start: {argv}")

    monkeypatch.setattr(pm, "_run", run)
    monkeypatch.setattr(plugin_sources, "_run", run)


# ------------------------------------------------------------------------- the mark of a page


@pytest.mark.parametrize(
    ("source", "tier"),
    [
        ({"kind": "catalog", "id": "github", "url": "x", "index_commit": A}, "official"),
        (_git_source("https://github.com/equitysi/demo"), "official"),
        (_git_source("https://github.com/equitysi-x/demo"), "community"),
        (None, "community"),
    ],
    ids=["catalog", "address", "stranger", "folder"],
)
def test_the_mark_of_an_installed_page_follows_its_source(
    machine: Machine, source: dict[str, Any] | None, tier: str
) -> None:
    machine.page("equitysi/demo", source)
    [row] = plugin_js_store.js_list()["items"]
    shown = "demo" if tier == "official" else "equitysi/demo"
    assert (row["name"], row["tier"], row["display_name"]) == ("demo", tier, shown)


def test_a_catalog_row_says_its_name_address_and_former_names(machine: Machine) -> None:
    machine.publish(_line("equitysi/demo"), _line("kimnt93/new-demo", "page", "old-demo"))
    rows = {row["id"]: row for row in views.catalog_listing("all")["entries"]}
    ours, theirs = rows["equitysi/demo"], rows["kimnt93/new-demo"]
    assert (ours["display_name"], ours["repository"], ours["former_names"]) == ("demo", None, [])
    assert theirs["display_name"] == "kimnt93/new-demo"
    assert theirs["repository"] == "https://github.com/kimnt93/new-demo"
    assert theirs["former_names"] == ["old-demo"]


def test_the_mark_of_a_connector_follows_its_package(monkeypatch: pytest.MonkeyPatch) -> None:
    class Dist:
        def __init__(self, url: str) -> None:
            self.direct = json.dumps(
                {"url": url, "vcs_info": {"vcs": "git", "commit_id": A}, "subdirectory": "x"}
            )

        def read_text(self, _name: str) -> str:
            return self.direct

    dists = {
        "equitysi.okx": Dist("https://github.com/equitysi/okx"),
        "equitysi.gate": Dist("https://github.com/equitysi-x/gate"),
    }
    monkeypatch.setattr(pm, "_distribution", dists.get)
    top = {"okx_live": ["equitysi.okx"], "gate_live": ["equitysi.gate"], "feed": ["my-feed"]}

    def fields(module: str, installed: bool = True) -> dict[str, Any]:
        row = {"installed": installed, "halves": [{"module": module}] if installed else []}
        return owner_fields(row, top)

    assert fields("vector_trading.connectors.fake") == {"owner": "equitysi", "tier": "official"}
    assert fields("", installed=False) == {"owner": "equitysi", "tier": "official"}
    assert fields("okx_live") == {"owner": "equitysi", "tier": "official"}
    assert fields("gate_live") == {"owner": "equitysi", "tier": "community"}
    assert fields("feed") == {"owner": "", "tier": "community"}


def test_a_package_without_an_owner_is_nobodys(monkeypatch: pytest.MonkeyPatch) -> None:
    who = plugin_packages.identity("My.Feed")
    assert (who.id, who.owner, who.display) == ("my-feed", "", "My.Feed")
    monkeypatch.setattr(pm, "_distribution", lambda _name: None)
    assert plugin_list.shown_fields("my-feed") == {
        "display": "my-feed", "display_name": "my-feed", "tier": "community",
    }  # fmt: skip


def _dataset(plugin_id: str, source: dict[str, Any] | None) -> None:
    name = plugin_id.partition("/")[2]
    record = {
        "schema": plugin_datasets.RECORD_SCHEMA, "id": plugin_id, "dataset_id": name,
        "version": "1.0.0", "commit": None, "source": source,
    }  # fmt: skip
    plugin_datasets._save(name, record)


@pytest.mark.parametrize(
    ("source", "tier"),
    [
        ({"id": "github", "url": SHIPPED}, "official"),
        (None, "official"),  # an older record: only the catalog wrote one
        (_git_source("https://github.com/EquitySI/majors"), "official"),
        (_git_source("https://github.com/equitysi-x/majors"), "community"),
        ({"kind": "folder", "path": "/x/EquitySI/majors"}, "community"),
    ],
    ids=["catalog", "older", "address", "stranger", "folder"],
)
def test_the_mark_of_a_dataset_is_the_one_of_its_plugin(
    machine: Machine, source: dict[str, Any] | None, tier: str
) -> None:
    _dataset("equitysi/majors", source)
    _dataset("kimnt93/minors", source)
    assert dataset_tier.item_fields("equitysi/majors") == {
        "tier": tier, "owner": "equitysi", "plugin": "equitysi/majors",
    }  # fmt: skip
    assert dataset_tier.item_fields("kimnt93/minors")["tier"] == "community"
    [ours, theirs] = plugin_list._copies()
    assert (ours["tier"], theirs["tier"]) == (tier, "community")


def test_an_id_that_no_record_names_is_not_official(machine: Machine) -> None:
    assert dataset_tier.item_fields("equitysi/majors")["tier"] == "community"
    assert dataset_tier.item_fields(None) == dataset_tier.NOT_INSTALLED
    assert dataset_tier.NOT_INSTALLED["tier"] == "official", "what no plugin installed"


@pytest.fixture
def vendor(monkeypatch: pytest.MonkeyPatch) -> None:
    """The recorded data vendor behind the download job of a recipe."""
    served = Vendor()
    monkeypatch.setattr(BinanceSource, "_info", {})

    def http(cancel: Any, log: Any) -> Http:
        return Http(httpx.MockTransport(served), cancel=cancel, log=log, sleep=lambda _s: None)

    monkeypatch.setattr(plugin_datasets, "_http", http)


def _told(*command: str) -> list[dict[str, Any]]:
    done = CliRunner().invoke(app, [*command, "--json"])
    assert done.exit_code == 0, done.output
    data = json.loads(done.stdout)["data"]
    return data if isinstance(data, list) else data["items"]


def test_a_plugin_from_a_folder_has_one_mark_in_every_list(
    machine: Machine, vendor: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``vth plugins list``, ``vth data list``, ``vth profiles list`` and a typed name, of a real
    install from a folder and of the same plugin as the catalog records it."""
    monkeypatch.setattr(runner, "_typed_local", lambda _args: True)
    made = machine.folder / "made"
    for name, text in {
        **_profile_files("1.0.1", "spot/src"),
        **_recipe_files("1.0.1", "data/src"),
    }.items():
        (made / name).parent.mkdir(parents=True, exist_ok=True)
        (made / name).write_text(text)
    for plugin_id, folder in (("equitysi/simple-spot", "spot"), ("equitysi/majors-1d", "data")):
        argv = ["plugins", "install", plugin_id, "--path", str(made / folder), "--json"]
        done = CliRunner().invoke(app, argv)
        assert done.exit_code == 0, done.output

    def marks() -> dict[str, set[str]]:
        listed = {row["name"]: {row["tier"]} for row in _told("plugins", "list")}
        for command in ("data", "profiles"):
            for row in _told(command, "list"):
                if row["plugin"] is not None:
                    listed[row["plugin"]].add(row["tier"])
        for plugin in lookup.installed():
            if plugin.kind in ("profile", "dataset"):
                listed[plugin.id].add("official" if plugin.official else "community")
        return {name: listed[name] for name in ("equitysi/simple-spot", "equitysi/majors-1d")}

    assert marks() == {"equitysi/simple-spot": {"community"}, "equitysi/majors-1d": {"community"}}
    for folder in (plugin_profiles.records_dir(), plugin_datasets.records_dir()):
        [record] = folder.glob("*.json")
        written = json.loads(record.read_text())
        assert written["source"]["kind"] == "folder"
        source = {"id": "github", "url": SHIPPED}
        record.write_text(json.dumps({**written, "source": source, "commit": A}))
    assert marks() == {"equitysi/simple-spot": {"official"}, "equitysi/majors-1d": {"official"}}


# ------------------------------------------------------------------------------ a former id


def _profile(plugin_id: str) -> Path:
    record = {
        "schema": plugin_profiles.RECORD_SCHEMA, "id": plugin_id, "market_id": "old_market",
        "version": "1.0.0", "commit": A, "pinned": False, "sha256": "0" * 64,
    }  # fmt: skip
    plugin_profiles._save("old_market", record)
    return plugin_profiles.records_dir() / "old_market.json"


def test_an_installed_plugin_under_a_former_id_is_told_where_it_went(
    machine: Machine, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = machine.page("kimnt93/old-page", _git_source("https://github.com/kimnt93/old-page"))
    profile = _profile("kimnt93/old-market")
    monkeypatch.setattr(
        pm, "_distribution", lambda name: _Package() if name == "kimnt93.old-venue" else None
    )
    monkeypatch.setattr(pm, "_distributions", lambda: [_Package()])
    machine.publish(
        _line("kimnt93/new-page", "page", "old-page"),
        _line("kimnt93/new-market", "profile", "old-market"),
        _line("kimnt93/new-venue", "connector", "old-venue", package="kimnt93.new-venue"),
    )
    _no_git(monkeypatch)
    before = page.read_bytes(), profile.read_bytes()
    for text, was, now in (
        ("old-page", "kimnt93/old-page", "kimnt93/new-page"),
        ("old-market", "kimnt93/old-market", "kimnt93/new-market"),
        ("old-venue", "kimnt93.old-venue", "kimnt93.new-venue"),
    ):
        said = (
            f"{was} is now {now}. Run: vth plugins remove {was}, then: vth plugins install {now}."
        )
        if "venue" in now:
            said += (
                f" Your accounts are kept. The page of {now} says whether you must add them again."
            )
        for typed in (text, was):
            with pytest.raises(ConfigError) as error:
                _change(machine, "update", typed)
            assert str(error.value) == said
    with pytest.raises(ConfigError, match="is now kimnt93/new-page"):
        plugin_js_update.js_update(
            "old-page", to=None, accept_changes=False, notice=_say, progress=_say
        )
    assert (page.read_bytes(), profile.read_bytes()) == before


class _Package:
    """An installed connector package of the former id ``kimnt93/old-venue``."""

    version = "1.0.0"

    def __init__(self) -> None:
        self.metadata = {"Name": "kimnt93.old-venue"}
        self.files: list[Any] = []

    @property
    def entry_points(self) -> list[Any]:
        from importlib.metadata import EntryPoint

        return [EntryPoint("old", "old_venue:Live", "vector_trading.connectors")]

    def read_text(self, name: str) -> str | None:
        return None


def test_a_pin_under_a_former_id_counts_for_the_present_one(machine: Machine) -> None:
    machine.publish(
        _line("kimnt93/new-venue", "connector", "old-venue", package="kimnt93.new-venue")
    )
    plugin_pins.pin("connector", "kimnt93.old-venue", "1.0.0")
    assert plugin_pins.pinned("kimnt93.new-venue") == "1.0.0"
    assert plugin_pins.unpin("kimnt93.new-venue") is True
    assert plugin_pins.pinned("kimnt93.old-venue") is None


# ------------------------------------------------------------------------- a former address

OLD_URL, NEW_URL = "https://github.com/kimnt93/old-demo", "https://github.com/kimnt93/new-demo"


class _Asked(Exception):
    """The first git call of a change, with its arguments."""


def _first_git(monkeypatch: pytest.MonkeyPatch) -> None:
    """A git that fails the test when it is asked for the former address, and stops the change at
    the first call that names another one."""

    def run(argv: list[str], **_kw: Any) -> Any:
        assert not any("old-demo" in word for word in argv), argv
        if argv[:2] == ["git", "--version"]:
            return pm.subprocess.CompletedProcess(argv, 0, "git version 2.51.0\n", "")
        raise _Asked(" ".join(argv))

    monkeypatch.setattr(pm, "_run", run)
    monkeypatch.setattr(plugin_sources, "_run", run)


def test_a_typed_former_address_is_replaced_before_any_git_call(
    machine: Machine, monkeypatch: pytest.MonkeyPatch
) -> None:
    machine.publish(_line("kimnt93/new-demo", "page", "old-demo"))
    told: list[str] = []
    _no_git(monkeypatch)
    assert lookup.address(OLD_URL, told.append) == NEW_URL
    assert told == [f"{OLD_URL} is now {NEW_URL}"]
    _first_git(monkeypatch)
    with pytest.raises(_Asked, match=NEW_URL):
        _js_install("kimnt93/new-demo", url=OLD_URL, folder="src")


def test_a_recorded_former_address_is_replaced_before_any_git_call(
    machine: Machine, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = {"kind": "git", "url": OLD_URL, "folder": "src"}
    record = machine.page("kimnt93/new-demo", source)
    before = record.read_bytes()
    machine.publish(_line("kimnt93/new-demo", "page", "old-demo"))
    _first_git(monkeypatch)
    with pytest.raises(_Asked, match=NEW_URL):
        _change(machine, "update", "kimnt93/new-demo")
    assert record.read_bytes() == before, "the record is written by a change that succeeds"


def test_the_next_update_of_a_package_writes_its_present_address(
    machine: Machine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The package came from the former address of a repository that the catalog lists."""
    world = machine.world  # noqa: F811
    old = world.commits["1.0.0"]
    world.publish([packages._exec_line(world, {"1.0.0": False}, "1.0.0")])
    monkeypatch.setattr(world.source, "_http", world.raw)
    machine.clock.after(700)
    packages._install(EXEC, "1.0.0")
    direct = next(world.site.glob("*.dist-info/direct_url.json"))
    assert json.loads(direct.read_text())["vcs_info"]["commit_id"] == old
    here = world.repo.as_uri()
    former = here + "-before"
    direct.write_text(direct.read_text().replace(here, former))
    monkeypatch.setattr(
        names, "current_address", lambda url, _lines: here if url == former else url
    )
    _change(machine, "update", EXEC)
    direct = next(world.site.glob("*.dist-info/direct_url.json"))
    assert json.loads(direct.read_text())["url"] == here


# ------------------------------------------------------------------ where nobody can answer


@pytest.mark.parametrize("at", [{"path": "x"}, {"url": "https://github.com/kimnt93/demo"}])
def test_an_address_or_a_folder_needs_the_full_id(
    machine: Machine, monkeypatch: pytest.MonkeyPatch, at: dict[str, str]
) -> None:
    _no_git(monkeypatch)
    with pytest.raises(ConfigError, match="give the full id <owner>/<name>"):
        _js_install("demo", **at)


def test_the_change_api_and_the_entry_route_read_no_bare_name(machine: Machine) -> None:
    machine.publish(
        _line("equitysi/demo"), _line("kimnt93/new-demo", "page", "old-demo"),
    )  # fmt: skip
    page = make_page(machine.settings, None, machine.clock)
    with TestClient(page.app, base_url=BASE, client=("127.0.0.1", 50000)) as ui:
        pair(ui, page.terminal)
        for name in ("demo", "old-demo", "kimnt93/old-demo"):
            body = {"action": "install", "kind": "js", "name": name}
            answer = post(ui, PREPARE, body)
            assert answer.status_code != 200, name
            assert "manifest" not in answer.json()
            found = ui.get("/api/v1/plugins/entry", params={"id": name}, headers=UI)
            assert found.status_code == 404, (name, found.text)


def test_two_owners_keep_their_own_dry_run(machine: Machine) -> None:
    for plugin_id in ("equitysi/demo", "kimnt93/demo"):
        machine.page(plugin_id)
        _js_install(plugin_id, path=str(machine.folder / plugin_id.replace("/", "-")), dry_run=True)
    kept = js_plugins.plugins_root() / ".reviews"
    (kept / "demo.json").write_text("{}")
    assert sorted(path.name for path in kept.iterdir()) == [
        "demo.json", "equitysi.demo.json", "kimnt93.demo.json",
    ]  # fmt: skip
    found = [row["plugin_id"] for row in plugin_js_store.js_list()["reviews"]]
    assert sorted(found) == ["equitysi/demo", "kimnt93/demo"], "an older file is ignored"
