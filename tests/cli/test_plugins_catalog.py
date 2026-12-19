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


class Memory:
    """The raw host: ``index.json`` of the repository, and nothing else."""

    def __init__(self) -> None:
        self.paths: list[str] = []

    def get(self, path: str, *, etag: str | None, limit: int, timeout: float = 10.0) -> Reply:
        self.paths.append(path)
        if path != "/test/community/main/index.json":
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
    assert host.paths == ["/test/community/main/index.json"], "one read of the one host"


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
    assert lines[0].split() == ["Id", "Kind", "Tier", "Installed", "Current", "Latest", "Hosts"]
    assert lines[1].split() == ["equitysi/demo", "js", "official", "no", "1.0.0"]
    assert BROKER_HOST in lines[2] and lines[2].split()[3] == "no"
    assert lines[3].split()[:6] == [
        "kimnt93/vn30-1d", "dataset", "community", "yes", "1.0.0", "1.1.0",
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
    assert host.paths == ["/test/community/main/index.json"], "no file of the source is read"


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
