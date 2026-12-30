"""``vth plugins catalog`` (CCR-41-13): every item of the catalog of every kind, next to what is
installed, with its tier and hosts; ``--kind connector`` keeps the broker packages alone, as
``GET /api/v1/plugins/catalog?kind=connector`` does.

The source is a ``RawSource`` whose raw host is served from memory, so nothing opens a socket; the
home is a throwaway folder.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from vector_trading.cli.main import app
from vector_trading.server.app import create_app
from vector_trading.services import js_plugins, plugin_datasets
from vector_trading.services.plugin_sources import registry
from vector_trading.services.plugin_sources.raw_http import Reply
from vector_trading.services.plugin_sources.raw_source import RawSource
from vector_trading.services.settings import load_settings

REPO = "https://github.com/test/community"
COMMIT = "a" * 40
BROKER_HOST = "https://api.broker.example"
BROKER = "broker/connectors"


def _image(name: str, size: int, alt: str | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"path": f"{BROKER}/assets/{name}", "sha256": "b" * 64, "bytes": size}
    return out if alt is None else {**out, "alt": alt}


LINES: list[dict[str, Any]] = [
    {
        "name": "demo", "title": "Demo", "kind": "js", "latest": "1.0.0",
        "versions": [{"version": "1.0.0", "folder": "plugins/demo/1.0.0", "yanked": False}],
    },
    {
        "name": "vector-trading-connectors", "title": "Brokers", "kind": "connector",
        "folder": BROKER, "latest": "1.0.0", "hosts": [BROKER_HOST],
        "versions": [{"version": "1.0.0", "commit": COMMIT, "yanked": False}],
        "summary": "Brokers for live trading.", "tags": ["broker"], "license": "MIT",
        "support_url": "https://support.broker.example/issues", "cover": _image("cover.webp", 1000),
        "screenshots": [_image("a.webp", 2000, "The order list"), _image("b.webp", 3000, "The fills of a day")],
    },
    {
        "owner": "kimnt93", "name": "vn30-1d", "title": "VN30 daily", "kind": "dataset",
        "latest": "1.1.0",
        "versions": [
            {"version": v, "folder": f"datasets/kimnt93/vn30-1d/{v}", "yanked": False}
            for v in ("1.0.0", "1.1.0")
        ],
    },
]  # fmt: skip


INDEX, RELEASES = "/test/community/main/index.json", "/test/community/main/releases.json"


class Memory:
    """The raw host: ``index.json`` and ``releases.json`` of the repository, and nothing else."""

    def __init__(self) -> None:
        self.paths: list[str] = []
        self.released: dict[str, Any] = {"kimnt93/vn30-1d": {"1.1.0": "2026-12-18T08:00:00Z"}}

    def get(self, path: str, *, etag: str | None, limit: int, timeout: float = 10.0) -> Reply:
        self.paths.append(path)
        if path == RELEASES:
            times = {"schema": "vth.plugin.releases.v1", "released": self.released}
            return Reply(200, '"r1"', json.dumps(times).encode())
        if path != INDEX:
            return Reply(404, None, b"")
        document = {
            "schema": "vth.plugin.catalog.v1", "revision": 7,
            "generated_at": "2026-12-18T09:00:00Z", "plugins": LINES,
        }  # fmt: skip
        return Reply(200, '"v7"', json.dumps(document).encode())


@pytest.fixture
def host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Memory:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("VT_HOME", str(tmp_path / "vt"))
    monkeypatch.setenv(js_plugins.PLUGINS_DIR_ENV, str(tmp_path / "plugins-js"))
    memory = Memory()
    source = RawSource("github", REPO, cache=tmp_path / "cache", http=memory)
    monkeypatch.setattr(registry, "sources", lambda: (source,))
    record = {
        "schema": "vt.plugins.dataset.v1", "id": "kimnt93/vn30-1d", "version": "1.0.0",
        "commit": COMMIT, "source": {"id": "github", "url": REPO}, "dataset_id": "vn30-1d",
        "pinned": False, "installed_at": "2026-12-18T09:00:00Z",
    }  # fmt: skip
    folder = plugin_datasets.records_dir()
    folder.mkdir(parents=True)
    (folder / "vn30-1d.json").write_text(json.dumps(record))
    return memory


def _run(*args: str) -> tuple[int, dict[str, Any]]:
    result = CliRunner().invoke(app, ["plugins", "catalog", *args, "--json"])
    return result.exit_code, json.loads(result.stdout)


def test_the_catalog_lists_every_kind_with_installed_tier_and_hosts(host: Memory) -> None:
    code, document = _run()
    assert code == 0, document
    assert document["schema"] == "vt.plugins.catalog.v1"
    data = document["data"]
    assert data["kind"] == "all" and data["revision"] and data["reason"] is None
    rows = {row["id"]: row for row in data["entries"]}
    assert list(rows) == ["equitysi/demo", "equitysi.connectors", "kimnt93/vn30-1d"]
    assert [(r["kind"], r["tier"], r["installed"]) for r in rows.values()] == [
        ("js", "official", False),
        ("connector", "official", False),
        ("dataset", "community", True),
    ]
    assert rows["equitysi.connectors"]["hosts"] == [BROKER_HOST]
    dataset = rows["kimnt93/vn30-1d"]
    assert (dataset["current"], dataset["latest"], dataset["update_available"]) == (
        "1.0.0", "1.1.0", True,
    )  # fmt: skip
    assert host.paths == [INDEX, RELEASES], "one read of the one host"


def test_the_command_and_the_route_say_when_each_version_was_released(
    host: Memory, tmp_path: Path
) -> None:
    from vector_trading.extensions import manifest

    code, document = _run()
    assert code == 0, document
    rows = {row["id"]: row["versions"] for row in document["data"]["entries"]}
    assert [(v["version"], v["released_at"]) for v in rows["kimnt93/vn30-1d"]] == [
        ("1.0.0", None),
        ("1.1.0", "2026-12-18T08:00:00Z"),
    ]
    assert {v["released_at"] for v in rows["equitysi/demo"]} == {None}, "no time, never today"
    settings = load_settings({"VT_HOME": str(tmp_path / "vt")}).ensure()
    with TestClient(create_app(settings, web_dist=None, scheduler=False)) as client:
        answer = client.get("/api/v1/plugins/catalog", params={"kind": "all"})
    assert answer.status_code == 200, answer.text
    assert {row["id"]: row["versions"] for row in answer.json()["entries"]} == rows
    check = jsonschema.Draft202012Validator(
        {"$ref": "#/$defs/catalogListing", "$defs": manifest.load_plugin_schema()["$defs"]}
    )
    check.validate(document["data"])
    assert host.paths == [INDEX, RELEASES], "the same two files, read once"


def test_kind_connector_keeps_the_brokers_alone(host: Memory) -> None:
    code, document = _run("--kind", "connector")
    assert code == 0, document
    assert [row["kind"] for row in document["data"]["entries"]] == ["connector"]
    code, document = _run("--kind", "nope")
    assert code != 0 and document["ok"] is False
    assert "connector" in document["error"]["message"]


def test_the_text_is_one_aligned_table(host: Memory) -> None:
    result = CliRunner().invoke(app, ["plugins", "catalog"])
    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    assert lines[0].split() == [
        "Name",
        "Id",
        "Kind",
        "Tier",
        "Installed",
        "Current",
        "Latest",
        "Hosts",
    ]
    assert lines[1].split() == ["demo", "equitysi/demo", "page", "official", "no", "1.0.0"]
    assert BROKER_HOST in lines[2] and lines[2].split()[4] == "no"
    assert lines[3].split()[:7] == [
        "kimnt93/vn30-1d", "kimnt93/vn30-1d", "dataset", "community", "yes", "1.0.0", "1.1.0",
    ]  # fmt: skip
    assert "revision" in result.stdout and "{" not in result.stdout


def test_the_route_filters_connectors_too(host: Memory, tmp_path: Path) -> None:
    settings = load_settings({"VT_HOME": str(tmp_path / "vt")}).ensure()
    with TestClient(create_app(settings, web_dist=None, scheduler=False)) as client:
        answer = client.get("/api/v1/plugins/catalog", params={"kind": "connector"})
        assert answer.status_code == 200, answer.text
        assert [row["id"] for row in answer.json()["entries"]] == ["equitysi.connectors"]
        [row] = answer.json()["entries"]
        assert (row["adds"], row["icon"], row["restart_pending"]) == (None, "plug", False)
        assert client.get("/api/v1/plugins/catalog", params={"kind": "nope"}).status_code == 422


def test_entries_say_what_they_add_their_icon_and_a_pending_restart(
    host: Memory, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.extensions import manifest
    from vector_trading.services.plugin_sources import views

    code, document = _run()
    assert code == 0, document
    rows = {row["id"]: row for row in document["data"]["entries"]}
    assert [(r["adds"], r["icon"], r["restart_pending"]) for r in rows.values()] == [
        (None, "puzzle", False),
        (None, "plug", False),
        ("vn30-1d", "grid", False),
    ]
    check = jsonschema.Draft202012Validator(
        {"$ref": "#/$defs/catalogListing", "$defs": manifest.load_plugin_schema()["$defs"]}
    )
    check.validate(document["data"])
    monkeypatch.setattr(views, "restart_pending", lambda name: name == "vector-trading-connectors")
    code, document = _run("--kind", "connector")
    assert [row["restart_pending"] for row in document["data"]["entries"]] == [True]
    assert host.paths == [INDEX, RELEASES], "no file of the source is read"


def test_a_connector_package_with_one_venue_adds_it_and_a_built_in_profile_its_market(
    host: Memory, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.connectors import venues
    from vector_trading.extensions.catalog import CatalogEntry, CatalogVersion
    from vector_trading.services.plugin_sources import views

    one = CatalogEntry(
        "kimnt93.htx", "HTX", "connector", "broker/kimnt93.htx", "1.0.0",
        (CatalogVersion("1.0.0", None, COMMIT, False),), "kimnt93", "htx",
    )  # fmt: skip
    assert views._adds(one, one.id) is None, "no venue of the table ships from this package"
    monkeypatch.setitem(venues.KNOWN_LIVE, "htx", "kimnt93.htx")
    assert views._adds(one, one.id) == "htx"
    profile = CatalogEntry(
        "binance-spot", "Binance spot", "profile", None, "1.0.0",
        (CatalogVersion("1.0.0", None, None, False, "binance_spot"),),
    )  # fmt: skip
    assert views._adds(profile, profile.id) == "binance_spot"
    community = CatalogEntry(
        "vn-stocks", "VN stocks", "profile", None, "1.0.0",
        (CatalogVersion("1.0.0", "profiles/kimnt93/vn-stocks/1.0.0", None, False),), "kimnt93",
    )  # fmt: skip
    assert views._adds(community, community.id) is None, "its id is only in its profile.yaml"


# ------------------------------------------------------------------------------ BACK-31


class _Dist:
    """An installed distribution with a version and no ``direct_url.json`` (an index install)."""

    def __init__(self, version: str) -> None:
        self.version = version

    def read_text(self, name: str) -> str | None:
        return None


def _broker_row(*args: str) -> dict[str, Any]:
    code, document = _run("--kind", "connector", *args)
    assert code == 0, document
    [row] = document["data"]["entries"]
    return row


def test_a_package_pin_reaches_the_catalog_row(
    host: Memory, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.services import plugin_manager, plugin_pins

    found = {"vector-trading-connectors": _Dist("0.9.0")}
    monkeypatch.setattr(plugin_manager, "_distribution", found.get)
    row = _broker_row()
    assert (row["installed"], row["current"], row["latest"]) == (True, "0.9.0", "1.0.0")
    assert (row["pinned"], row["update_available"]) == (False, True)

    plugin_pins.pin("connector", "equitysi.connectors", "0.9.0")
    row = _broker_row()
    assert (row["pinned"], row["update_available"]) == (True, False)

    plugin_pins.unpin("equitysi.connectors")
    assert (_broker_row()["pinned"], _broker_row()["update_available"]) == (False, True)


def test_a_pin_of_a_package_that_is_not_installed_offers_no_update(
    host: Memory, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.services import plugin_manager, plugin_pins

    monkeypatch.setattr(plugin_manager, "_distribution", lambda name: None)
    plugin_pins.pin("connector", "equitysi.connectors", "0.9.0")
    row = _broker_row()
    assert (row["installed"], row["pinned"], row["update_available"]) == (False, True, False)


def _profile_record(pinned: bool = False) -> None:
    from vector_trading.services import plugin_profiles

    record = {
        "schema": plugin_profiles.RECORD_SCHEMA, "id": "equitysi/vn-stocks", "version": "1.0.0",
        "commit": COMMIT, "source": {"id": "github", "url": REPO}, "market_id": "vn_stocks",
        "file": "vn_stocks.yaml", "sha256": "c" * 64, "pinned": pinned,
        "installed_at": "2026-12-18T09:00:00Z",
    }  # fmt: skip
    folder = plugin_profiles.records_dir()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "vn_stocks.json").write_text(json.dumps(record))


def _list(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    from vector_trading.services import plugin_manager

    monkeypatch.setattr(plugin_manager, "_distribution", lambda name: None)
    monkeypatch.setattr(plugin_manager, "_distributions", lambda: [])
    result = CliRunner().invoke(app, ["plugins", "list", "--json"])
    assert result.exit_code == 0, result.output
    data: dict[str, Any] = json.loads(result.stdout)["data"]
    return data


def test_plugins_list_shows_installed_profiles_and_datasets(
    host: Memory, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.extensions import contracts

    _profile_record()
    assert _run()[0] == 0  # the local copy of the catalog the list reads
    data = _list(monkeypatch)
    copies = [item for item in data["items"] if item["kind"] in ("profile", "dataset")]
    assert [(i["name"], i["kind"], i["owner"], i["tier"]) for i in copies] == [
        ("equitysi/vn-stocks", "profile", "equitysi", "official"),
        ("kimnt93/vn30-1d", "dataset", "kimnt93", "community"),
    ]
    profile, dataset = copies
    assert (profile["provides"], profile["version"], profile["status"]) == (
        ["vn_stocks"], "1.0.0", "ok",
    )  # fmt: skip
    assert profile["latest"] is None, "the catalog has no line for it"
    assert dataset["source"] == {"kind": "catalog", "id": "github", "url": REPO}
    assert (dataset["latest"], dataset["update_available"], dataset["pinned"]) == (
        "1.1.0", True, False,
    )  # fmt: skip
    assert (dataset["display"], dataset["slug"], dataset["group"]) == (
        "kimnt93/vn30-1d",
        "vn30-1d",
        None,
    )
    for item in data["items"]:
        assert list(item) == list(contracts.PLUGINS_LIST_ITEM_FIELDS)
        assert item["kind"] in contracts.PLUGINS_LIST_ITEM_KINDS
        assert item["tier"] == ("official" if item["owner"] == "equitysi" else "community")


def test_a_pinned_copy_offers_no_update_and_a_bad_record_is_skipped(
    host: Memory, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.services import plugin_datasets

    folder = plugin_datasets.records_dir()
    record = json.loads((folder / "vn30-1d.json").read_text())
    (folder / "vn30-1d.json").write_text(json.dumps({**record, "pinned": True}))
    bad = {**record, "id": "not an id", "dataset_id": "other"}
    (folder / "other.json").write_text(json.dumps(bad))
    assert _run()[0] == 0
    [dataset] = [i for i in _list(monkeypatch)["items"] if i["kind"] == "dataset"]
    assert (dataset["pinned"], dataset["update_available"]) == (True, False)


def test_the_list_text_has_the_id_and_the_tier(
    host: Memory, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.services import plugin_manager

    _list(monkeypatch)
    monkeypatch.setattr(plugin_manager, "_distribution", lambda name: None)
    result = CliRunner().invoke(app, ["plugins", "list"])
    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    assert lines[0].split()[:4] == ["Name", "Id", "Kind", "Tier"]
    [row] = [line for line in lines if line.startswith("kimnt93/vn30-1d")]
    assert row.split()[:4] == ["kimnt93/vn30-1d", "kimnt93/vn30-1d", "dataset", "community"]


# ------------------------------------------------------------------------------ BACK-51

WHEEL_FILE = "wheels/equitysi.connectors/0.9.0/equitysi_connectors-0.9.0-py3-none-any.whl"
WHEEL_SHA = "d" * 64


def _wheel_install(tmp_path: Path) -> Any:
    """The broker package 0.9.0 as an install from a catalog wheel left it, before packages
    became Python only and built from their source: a dist-info with ``direct_url.json`` of the
    staged wheel."""
    from importlib import metadata

    info = tmp_path / "site" / "equitysi_connectors-0.9.0.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: equitysi.connectors\nVersion: 0.9.0\n"
    )
    staged = (tmp_path / "stage" / WHEEL_FILE.rpartition("/")[2]).as_uri()
    direct = {"url": staged, "archive_info": {"hashes": {"sha256": WHEEL_SHA}}}
    (info / "direct_url.json").write_text(json.dumps(direct))
    return metadata.PathDistribution(info)


def test_a_package_installed_from_a_former_catalog_wheel_still_lists_as_other(
    host: Memory, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.extensions import manifest
    from vector_trading.services import plugin_manager

    found = {"vector-trading-connectors": _wheel_install(tmp_path)}
    monkeypatch.setattr(plugin_manager, "_distribution", found.get)
    code, document = _run()
    assert code == 0, document
    rows = {row["id"]: row for row in document["data"]["entries"]}
    assert rows["equitysi.connectors"]["installed_from"] == {
        "kind": "other", "url": f"file://{tmp_path}/stage/{WHEEL_FILE.rpartition('/')[2]}",
    }  # fmt: skip
    assert rows["equitysi.connectors"]["current"] == "0.9.0", "it stays installed"
    assert rows["equitysi.connectors"]["source"] == "github", "the catalog source id stays"
    assert rows["equitysi/demo"]["installed_from"] is None, "a JS plugin"
    dataset = rows["kimnt93/vn30-1d"]
    assert dataset["installed"] and dataset["installed_from"] is None, "an installed dataset"
    check = jsonschema.Draft202012Validator(
        {"$ref": "#/$defs/catalogListing", "$defs": manifest.load_plugin_schema()["$defs"]}
    )
    check.validate(document["data"])
    assert host.paths == [INDEX, RELEASES], "no other read"


def test_the_route_gives_the_same_field_and_null_once_the_package_is_gone(
    host: Memory, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.services import plugin_manager

    found = {"vector-trading-connectors": _wheel_install(tmp_path)}
    monkeypatch.setattr(plugin_manager, "_distribution", found.get)
    settings = load_settings({"VT_HOME": str(tmp_path / "vt")}).ensure()
    with TestClient(create_app(settings, web_dist=None, scheduler=False)) as client:
        answer = client.get("/api/v1/plugins/catalog", params={"kind": "connector"})
        assert answer.status_code == 200, answer.text
        [row] = answer.json()["entries"]
        assert row["installed_from"]["kind"] == "other"
        found.clear()
        [row] = client.get("/api/v1/plugins/catalog", params={"kind": "connector"}).json()[
            "entries"
        ]
        assert (row["installed"], row["installed_from"]) == (False, None)


def test_an_installed_profile_has_no_installed_from(
    host: Memory, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sys

    from vector_trading.services import plugin_manager

    _profile_record()
    monkeypatch.setattr(plugin_manager, "_distribution", lambda name: None)
    profile = {
        "owner": "equitysi", "name": "vn-stocks", "title": "VN stocks", "kind": "profile",
        "latest": "1.0.0",
        "versions": [{"version": "1.0.0", "folder": "profiles/equitysi/vn-stocks/1.0.0"}],
    }  # fmt: skip
    monkeypatch.setattr(sys.modules[__name__], "LINES", [*LINES, profile])
    code, document = _run("--kind", "profile")
    assert code == 0, document
    [row] = document["data"]["entries"]
    assert (row["kind"], row["installed"], row["installed_from"]) == ("profile", True, None)
