"""The worker runtime of JS plugins, its contract (Spec 41 sections 8.1, 8.6 to 8.8 and 15.2).

The manifest field ``runtime`` and host API 4, the catalog ``runtime``, the server gate
``require_runtime`` (probed as an attacker would), and the closed vocabulary of the market reads
with the proof that no string of a plugin reaches a remote host."""

from __future__ import annotations

import contextlib
import json
import os
import socket
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import jsonschema
import polars as pl
import pytest
from fastapi.testclient import TestClient

from vector_trading.errors import ConfigError
from vector_trading.extensions import manifest as manifest_module
from vector_trading.extensions.catalog import CATALOG_SCHEMA, parse_catalog
from vector_trading.extensions.manifest import WORKER_ENTRY_MAX_BYTES, parse_js_manifest
from vector_trading.server.app import create_app
from vector_trading.server.routes import system_metrics as gate
from vector_trading.services import data, js_plugins, plugin_js, usage_summary
from vector_trading.services import system_metrics as sampler
from vector_trading.services.settings import Settings, load_settings

pytestmark = pytest.mark.integration

HEADERS = {"Sec-Fetch-Site": "same-origin", "Host": "localhost:8000"}
SYSTEM = ("/api/v1/system/sample", {})
USAGE = ("/api/v1/usage/summary", {"group_by": "day"})
BROKER = ("/api/v1/broker-read/accounts", {})
READS = {"system.read": SYSTEM, "usage.read": USAGE, "broker.read": BROKER}


def manifest(name: str = "glance", **extra: Any) -> dict[str, Any]:
    """A worker plugin with system.read and usage.read; ``extra`` changes any field."""
    body: dict[str, Any] = {
        "schema": "vth.plugin.v1",
        "name": name,
        "title": "Glance",
        "version": "1.0.0",
        "entry": "main.js",
        "host_api": 4,
        "runtime": "worker",
        "permissions": ["system.read", "usage.read", "broker.read"],
        "connect": [],
        "sends": "Nothing leaves the machine.",
    }
    body.update(extra)
    return {key: value for key, value in body.items() if value is not None}


def iframe(name: str = "glance", **extra: Any) -> dict[str, Any]:
    """The same plugin as a page in a frame (host API 3)."""
    return manifest(name, **{"entry": "index.html", "host_api": 3, "runtime": None, **extra})


def install(
    root: Path,
    owner: str,
    body: dict[str, Any],
    version: str = "1.0.0",
    *,
    current: bool = True,
) -> Path:
    """One version folder ``<owner>/<name>/<version>`` with its manifest and entry; ``current``
    makes it the served version."""
    plugin = root / owner / body["name"]
    folder = plugin / version
    folder.mkdir(parents=True)
    (folder / "vth-plugin.json").write_text(
        json.dumps({**body, "version": version}), encoding="utf-8"
    )
    (folder / body["entry"]).write_text("vth.view.render({t: 'Text'});", encoding="utf-8")
    if current:
        point(plugin, version)
    return folder


def point(plugin: Path, version: str) -> None:
    current = {"version": version, "pinned": False, "installed_at": "2026-12-16T00:00:00Z"}
    (plugin / "current.json").write_text(json.dumps(current), encoding="utf-8")


class FakeReader:
    """``broker_read.BrokerReader`` with no account: what a served plugin gets."""

    def accounts(self) -> list[dict[str, Any]]:
        return []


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
def client(
    settings: Settings, root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    monkeypatch.setattr(sampler, "sample", lambda wanted=None: {"at": "2026-12-16T00:00:00Z"})
    monkeypatch.setattr(usage_summary, "summary", lambda *_a, **_k: {"rows": [], "revision": "r"})
    app = create_app(settings, web_dist=tmp_path / "no-web-ui")
    with TestClient(app, headers=HEADERS) as started:
        started.app.state.broker_read = FakeReader()  # type: ignore[attr-defined]
        yield started


def answer(client: TestClient, permission: str, plugin: str, **extra: Any) -> tuple[int, str]:
    path, params = READS[permission]
    got = client.get(path, params={"plugin": plugin, **params}, **extra)
    kind = got.json()["error"]["kind"] if got.status_code != 200 else "OK"
    return got.status_code, kind


SERVED = (200, "OK")
REFUSED = (403, "PERMISSION")


# ---------------------------------------------------------------------- the manifest


def test_a_worker_manifest_has_host_api_4_and_one_script() -> None:
    found = parse_js_manifest(json.dumps(manifest()))
    assert (found.runtime, found.host_api, found.entry) == ("worker", 4, "main.js")
    assert found.to_dict()["runtime"] == "worker"
    assert parse_js_manifest(json.dumps(found.to_dict())) == found


def test_an_iframe_manifest_is_the_document_it_was() -> None:
    found = parse_js_manifest(json.dumps(iframe()))
    assert found.runtime == "iframe"
    assert "runtime" not in found.to_dict()
    explicit = parse_js_manifest(json.dumps(iframe(runtime="iframe")))
    assert explicit == found and "runtime" not in explicit.to_dict()


MISMATCHES = [
    ({"host_api": 3}, "a worker plugin declares host_api 4; found 3"),
    ({"host_api": 1}, "a worker plugin declares host_api 4"),
    ({"host_api": "4"}, "a worker plugin declares host_api 4"),
    ({"host_api": True}, "a worker plugin declares host_api 4"),
    ({"entry": "index.html"}, "entry must be a relative path to a .js file"),
    ({"entry": "main.mjs"}, "entry must be a relative path to a .js file"),
    ({"entry": "../main.js"}, "entry must be a relative path to a .js file"),
    ({"runtime": "iframe", "entry": "index.html", "host_api": 4}, "host_api 4 needs runtime"),
    ({"runtime": None, "entry": "index.html", "host_api": 4}, "host_api 4 needs runtime"),
    ({"runtime": "iframe"}, "entry must be a relative path to an .html file"),
    ({"runtime": "Worker"}, 'runtime must be "iframe" or "worker"'),
    ({"runtime": "service"}, 'runtime must be "iframe" or "worker"'),
    ({"runtime": ["worker"]}, 'runtime must be "iframe" or "worker"'),
    ({"connect": ["wss://x.leak.plg50.test"]}, "connect must be empty"),
    (
        {"permissions": ["broker.read"], "connect": ["https://x.leak.plg50.test"]},
        "connect must be empty",
    ),
]


@pytest.mark.parametrize(("changes", "match"), MISMATCHES)
def test_a_manifest_whose_runtime_does_not_match_is_refused(
    changes: dict[str, Any], match: str
) -> None:
    body = manifest(**{k: v for k, v in changes.items() if v is not None})
    for key in (k for k, v in changes.items() if v is None):
        body.pop(key)
    with pytest.raises(ConfigError, match=match):
        parse_js_manifest(json.dumps(body))


def test_a_worker_with_market_read_only_may_list_connect() -> None:
    found = parse_js_manifest(
        json.dumps(manifest(permissions=["market.read"], connect=["wss://stream.example.com"]))
    )
    assert found.connect == ("wss://stream.example.com",)


def test_the_json_schema_agrees_with_the_parser_on_runtime() -> None:
    schema = manifest_module.load_plugin_schema()
    validator = jsonschema.Draft202012Validator(schema)
    for body in (manifest(), iframe(), iframe(runtime="iframe"), manifest(permissions=[])):
        assert validator.is_valid(body), body
    for changes, _ in MISMATCHES:
        body = manifest(**{k: v for k, v in changes.items() if v is not None})
        for key in (k for k, v in changes.items() if v is None):
            body.pop(key)
        if changes.get("host_api") is True or changes.get("host_api") == "4":
            continue  # the schema's enum reads true as 1 and keeps "4" a string: refused anyway
        assert not validator.is_valid(body), changes


def test_the_install_refuses_a_runtime_mismatch_and_copies_nothing(
    tmp_path: Path, root: Path
) -> None:
    source = tmp_path / "bad"
    source.mkdir()
    (source / "vth-plugin.json").write_text(json.dumps(manifest("bad", host_api=3)), "utf-8")
    (source / "main.js").write_text("1;", encoding="utf-8")
    with pytest.raises(ConfigError, match="a worker plugin declares host_api 4"):
        plugin_js.js_install(
            "bad", url=None, commit=None, path=str(source), folder=None, dry_run=True,
            notice=lambda _line: None, progress=lambda *_a, **_k: None,
        )  # fmt: skip
    assert list(root.iterdir()) == []


def test_the_folder_read_refuses_a_runtime_mismatch(root: Path) -> None:
    install(root, "acme", manifest(entry="index.html"))
    with pytest.raises(js_plugins.NotFound):
        js_plugins.find(root, "acme/glance")
    (row,) = js_plugins.list_installed(root)
    assert row["status"] == "broken" and "a .js file" in row["error"]


def test_a_worker_entry_is_one_script_of_at_most_1_mb(root: Path) -> None:
    folder = install(root, "acme", manifest())
    (folder / "main.js").write_bytes(b"/" * WORKER_ENTRY_MAX_BYTES)
    assert js_plugins.find(root, "acme/glance").manifest.runtime == "worker"
    (folder / "main.js").write_bytes(b"/" * (WORKER_ENTRY_MAX_BYTES + 1))
    with pytest.raises(js_plugins.NotFound):
        js_plugins.find(root, "acme/glance")


# ---------------------------------------------------------------------- the catalog


def catalog(runtime: str | None) -> str:
    row: dict[str, Any] = {
        "owner": "acme",
        "name": "glance",
        "title": "Glance",
        "latest": "1.0.0",
        "versions": [{"version": "1.0.0", "folder": "plugins/acme/glance/1.0.0"}],
    }
    if runtime is not None:
        row["runtime"] = runtime
    return json.dumps({"schema": CATALOG_SCHEMA, "plugins": [row]})


def folders(runtime: str) -> Any:
    body = manifest() if runtime == "worker" else iframe()
    return lambda folder: json.dumps(body) if folder == "plugins/acme/glance/1.0.0" else None


def test_the_catalog_runtime_is_the_one_of_the_latest_manifest() -> None:
    worker = parse_catalog(
        catalog("worker"), source_id="community", revision="r", manifest_of=folders("worker")
    )
    assert worker.plugins[0].runtime == "worker"
    for stated in ("iframe", None):
        old = parse_catalog(
            catalog(stated), source_id="community", revision="r", manifest_of=folders("iframe")
        )
        assert old.plugins[0].runtime == "iframe"


@pytest.mark.parametrize(
    ("stated", "actual", "match"),
    [
        ("iframe", "worker", "runtime is iframe, but the manifest of 1.0.0 says worker"),
        (None, "worker", "runtime is iframe, but the manifest of 1.0.0 says worker"),
        ("worker", "iframe", "runtime is worker, but the manifest of 1.0.0 says iframe"),
        ("page", "iframe", 'runtime must be "iframe" or "worker"'),
    ],
)
def test_a_catalog_runtime_written_by_hand_is_refused(
    stated: str | None, actual: str, match: str
) -> None:
    with pytest.raises(ConfigError, match=match):
        parse_catalog(
            catalog(stated), source_id="community", revision="r", manifest_of=folders(actual)
        )


def test_runtime_is_a_field_of_a_js_line_only() -> None:
    row = {
        "owner": "acme", "name": "fees", "title": "Fees", "kind": "profile", "runtime": "worker",
        "latest": "1.0.0",
        "versions": [{"version": "1.0.0", "folder": "profiles/acme/fees/1.0.0"}],
    }  # fmt: skip
    text = json.dumps({"schema": CATALOG_SCHEMA, "plugins": [row]})
    with pytest.raises(ConfigError, match="runtime is a field of a page line only"):
        parse_catalog(text, source_id="community", revision="r", manifest_of=lambda _f: None)


def test_the_catalog_schema_has_the_runtime_field() -> None:
    defs = manifest_module.load_plugin_schema()["$defs"]
    line = jsonschema.Draft202012Validator({"$ref": "#/$defs/catalogJsPlugin", "$defs": defs})
    row = json.loads(catalog("worker"))["plugins"][0]
    assert line.is_valid(row)
    assert not line.is_valid({**row, "runtime": "page"})


# ---------------------------------------------------------------------- the served entry


def test_a_worker_entry_is_served_byte_for_byte(root: Path, client: TestClient) -> None:
    folder = install(root, "acme", manifest())
    got = client.get("/plugins-static/acme/glance/1.0.0/main.js")
    assert got.status_code == 200
    assert got.content == (folder / "main.js").read_bytes()
    assert b"<script" not in got.content


def test_an_iframe_entry_still_gets_the_shim(root: Path, client: TestClient) -> None:
    folder = install(root, "acme", iframe())
    got = client.get("/plugins-static/acme/glance/1.0.0/index.html")
    assert got.status_code == 200
    shim = b'<script src="/plugins-static/acme/glance/1.0.0/__vth__/shim.js"></script>'
    assert got.content == shim + (folder / "index.html").read_bytes()


# ---------------------------------------------------------------------- the gate


@pytest.mark.parametrize("permission", ["system.read", "usage.read"])
def test_a_worker_plugin_of_another_owner_reads_local_data(
    root: Path, client: TestClient, permission: str
) -> None:
    install(root, "acme", manifest())
    assert answer(client, permission, "acme/glance") == SERVED


@pytest.mark.parametrize("permission", ["system.read", "usage.read", "broker.read"])
def test_an_iframe_plugin_of_another_owner_is_refused(
    root: Path, client: TestClient, permission: str
) -> None:
    install(root, "acme", iframe())
    assert answer(client, permission, "acme/glance") == REFUSED


def test_a_worker_plugin_of_another_owner_does_not_read_an_account(
    root: Path, client: TestClient
) -> None:
    install(root, "acme", manifest())
    for path in ("accounts", "snapshot", "quote"):
        got = client.get(
            f"/api/v1/broker-read/{path}",
            params={"plugin": "acme/glance", "account_id": "acct-" + "0" * 16, "symbol": "BTCUSDT"},
        )
        assert (got.status_code, got.json()["error"]["kind"]) == REFUSED, path
        assert "equitysi" in got.json()["error"]["message"]


@pytest.mark.parametrize("permission", ["system.read", "usage.read", "broker.read"])
@pytest.mark.parametrize("body", [iframe(), manifest()], ids=["iframe", "worker"])
def test_a_plugin_of_the_official_owner_reads_all_three(
    root: Path, client: TestClient, permission: str, body: dict[str, Any]
) -> None:
    install(root, "equitysi", body)
    assert answer(client, permission, "equitysi/glance") == SERVED
    assert answer(client, permission, "glance") == (422, "INVALID")  # a bare name is no id


def test_a_worker_whose_manifest_was_swapped_to_iframe_loses_access(
    root: Path, client: TestClient
) -> None:
    folder = install(root, "acme", manifest())
    assert answer(client, "system.read", "acme/glance") == SERVED
    (folder / "vth-plugin.json").write_text(json.dumps(iframe(entry="main.js")), "utf-8")
    assert answer(client, "system.read", "acme/glance") == (404, "NOT_FOUND")
    (folder / "index.html").write_text("<!doctype html>", encoding="utf-8")
    (folder / "vth-plugin.json").write_text(json.dumps(iframe()), "utf-8")
    assert answer(client, "system.read", "acme/glance") == REFUSED
    assert answer(client, "usage.read", "acme/glance") == REFUSED


def test_not_installed_and_no_permission_are_still_refused(root: Path, client: TestClient) -> None:
    assert answer(client, "system.read", "acme/glance") == (404, "NOT_FOUND")
    install(root, "acme", manifest(permissions=["usage.read"]))
    assert answer(client, "system.read", "acme/glance") == REFUSED
    assert answer(client, "usage.read", "acme/glance") == SERVED


def test_require_runtime_reads_the_installed_manifest(root: Path) -> None:
    install(root, "acme", manifest())
    install(root, "beta", iframe())
    assert gate.require_runtime("acme/glance", "system.read") is None
    assert gate.require_runtime("acme/glance", "usage.read") is None
    assert gate.require_runtime("acme/glance", "broker.read").status_code == 403  # type: ignore[union-attr]
    assert gate.require_runtime("beta/glance", "system.read").status_code == 403  # type: ignore[union-attr]
    assert gate.require_runtime("ghost/glance", "system.read").status_code == 404  # type: ignore[union-attr]
    assert gate.require_runtime("Acme/glance", "system.read").status_code == 422  # type: ignore[union-attr]
    assert sorted(gate.WORKER_PERMISSIONS) == ["system.read", "usage.read"]


# ---------------------------------------------------------------------- the gate, as an attacker


def test_a_claim_of_runtime_worker_in_the_request_changes_nothing(
    root: Path, client: TestClient
) -> None:
    install(root, "acme", iframe())
    plugin = {"plugin": "acme/glance"}
    claims: list[dict[str, Any]] = [
        {"params": {**plugin, "runtime": "worker", "host_api": 4, "owner": "equitysi"}},
        {"params": plugin, "headers": {"X-Runtime": "worker"}},
        {"params": plugin, "headers": {"Runtime": "worker", "X-Vth-Owner": "equitysi"}},
        {"params": plugin, "content": json.dumps({"runtime": "worker", "host_api": 4})},
        {"params": plugin, "cookies": {"runtime": "worker"}},
        {"params": [("plugin", "equitysi/glance"), ("plugin", "acme/glance")]},
        {"params": [("plugin", "acme/glance"), ("plugin", "equitysi/glance")]},
    ]
    for permission in ("system.read", "usage.read"):
        path, extra = READS[permission]
        for claim in claims:
            params = claim["params"]
            sent = [*params, *extra.items()] if isinstance(params, list) else {**params, **extra}
            got = client.request(
                "GET", path, params=sent, **{k: v for k, v in claim.items() if k != "params"}
            )
            pair = (got.status_code, got.json()["error"]["kind"])
            # a repeated name may resolve to equitysi/glance, which is not installed
            allowed = [REFUSED, (404, "NOT_FOUND")] if isinstance(params, list) else [REFUSED]
            assert pair in allowed, claim


def test_two_versions_the_gate_reads_the_served_one(root: Path, client: TestClient) -> None:
    install(root, "acme", manifest(), "2.0.0", current=False)
    install(root, "acme", iframe(), "1.0.0")
    assert answer(client, "system.read", "acme/glance") == REFUSED
    point(root / "acme" / "glance", "2.0.0")
    assert answer(client, "system.read", "acme/glance") == SERVED
    point(root / "acme" / "glance", "1.0.0")
    assert answer(client, "usage.read", "acme/glance") == REFUSED


@pytest.mark.parametrize(
    "owner",
    [
        "Equitysi",
        "EQUITYSI",
        "equitysі",  # noqa: RUF001 - a Cyrillic i
        "equіtysi",  # noqa: RUF001 - a Cyrillic i
        "ｅｑｕｉｔｙｓｉ",  # noqa: RUF001 - full-width letters
        "equitysi\u200b",  # a zero-width space
        "equitysi ",
        "equitysi.",
        "equitysi-",
        "equity-si",
    ],
)
def test_an_owner_that_looks_like_the_official_one_is_not_it(
    root: Path, client: TestClient, owner: str
) -> None:
    with contextlib.suppress(OSError):  # a name the file system refuses is not installed
        install(root, owner, iframe())
    status, kind = answer(client, "system.read", f"{owner}/glance")
    assert (status, kind) != SERVED
    assert kind in ("INVALID", "NOT_FOUND", "PERMISSION")


def test_a_symlinked_or_missing_manifest_is_not_installed(
    root: Path, client: TestClient, tmp_path: Path
) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "vth-plugin.json").write_text(json.dumps(manifest()), "utf-8")
    folder = install(root, "acme", iframe())
    (folder / "vth-plugin.json").unlink()
    assert answer(client, "system.read", "acme/glance") == (404, "NOT_FOUND")
    os.symlink(elsewhere / "vth-plugin.json", folder / "vth-plugin.json")
    (folder / "main.js").write_text("1;", encoding="utf-8")
    assert answer(client, "system.read", "acme/glance") == (404, "NOT_FOUND")
    linked = root / "beta" / "glance"
    linked.mkdir(parents=True)
    worker = install(tmp_path / "outside", "beta", manifest())
    os.symlink(worker, linked / "1.0.0")
    point(linked, "1.0.0")
    assert answer(client, "system.read", "beta/glance") == (404, "NOT_FOUND")


# ---------------------------------------------------------------------- the closed vocabulary

LEAKS = [
    "x.leak.plg50.test",
    "http://x.leak.plg50.test/",
    "https://x.leak.plg50.test/a.parquet",
    "//x.leak.plg50.test",
    "x.leak.plg50.test:443",
    "../x.leak.plg50.test",
    "a/../../x.leak.plg50.test",
    "..",
    "s3://x.leak.plg50.test/bucket/key",
    "gs://x.leak.plg50.test/key",
    "file:///etc/passwd",
    "file:x.leak.plg50.test",
    "\\\\x.leak.plg50.test\\share",
    "sample_panel\n",
    "sample_panel/../sample_panel",
    "*",
]


class Outbound:
    """Every name resolution and every connection a test makes, from Python and its readers."""

    def __init__(self) -> None:
        self.events: list[tuple[str, Any]] = []
        self.reads: list[str] = []
        self.active = False


@pytest.fixture
def outbound(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> Iterator[Outbound]:
    """Fails nothing by itself: it records. An audit hook sees every ``getaddrinfo``,
    ``gethostbyname`` and ``connect`` of Python (sockets, ``urllib``, ``http.client``), and the
    readers of a dataset file (``polars.read_parquet``, ``read_csv``, ``scan_parquet``) record what
    they were given, so a name that reached Polars' own Rust network code would show too."""
    seen = Outbound()

    def hook(event: str, args: tuple[Any, ...]) -> None:
        if seen.active and (
            event.startswith(("socket.getaddrinfo", "socket.gethostbyname", "socket.connect"))
            or event in ("socket.sendto", "socket.sendmsg", "urllib.Request", "http.client.connect")
        ):
            seen.events.append((event, args))

    sys.addaudithook(hook)
    for name in ("read_parquet", "read_csv", "scan_parquet", "scan_csv"):
        real = getattr(pl, name)

        def spy(source: Any, *args: Any, _real: Any = real, **kwargs: Any) -> Any:
            seen.reads.append(str(source) if isinstance(source, str | Path) else "<bytes>")
            return _real(source, *args, **kwargs)

        monkeypatch.setattr(pl, name, spy)
    for name in ("getaddrinfo", "gethostbyname", "create_connection"):

        def refuse(*args: Any, _name: str = name, **_kwargs: Any) -> Any:
            if seen.active:
                seen.events.append((_name, args))
                raise OSError(f"the test blocks the network: {_name}{args[:1]}")
            raise OSError("the network is blocked in this test")

        monkeypatch.setattr(socket, name, refuse)
    seen.active = True
    try:
        yield seen
    finally:
        seen.active = False


@pytest.fixture
def market(root: Path, settings: Settings) -> js_plugins.Installed:
    data.generate_sample(settings, "sample_panel", symbols=2, bars_per_symbol=20, interval="1d")
    install(root, "acme", manifest(permissions=["market.read"], connect=[]))
    return js_plugins.find(root, "acme/glance")


def symbols_of(settings: Settings, plugin: js_plugins.Installed) -> list[str]:
    (row,) = [row for row in js_plugins.datasets(settings, plugin) if row["id"] == "sample_panel"]
    return list(row["symbols"])


def test_no_plugin_string_reaches_a_reader_or_the_network(
    settings: Settings, market: js_plugins.Installed, client: TestClient, outbound: Outbound
) -> None:
    good = symbols_of(settings, market)
    for leak in LEAKS:
        for dataset, symbols in ((leak, good[:1]), ("sample_panel", [leak]), (leak, [leak])):
            # market.history, and the poll of market.subscribe, which reads history the same way
            with pytest.raises((ValueError, js_plugins.NotFound)):
                js_plugins.history(settings, market, dataset, symbols, None, None, 2)
            got = client.get(
                "/api/v1/plugins-js/acme/glance/history",
                params={"dataset": dataset, "symbols": ",".join(symbols), "limit": 2},
            )
            kind = got.json()["error"]["kind"]
            if dataset == leak and leak != "x.leak.plg50.test":
                assert (got.status_code, kind) == (422, "INVALID"), leak
            elif dataset == leak:
                assert (got.status_code, kind) == (404, "NOT_FOUND"), leak  # a well-formed id
            else:
                assert (got.status_code, kind) == (422, "INVALID"), leak
    assert outbound.events == []
    assert not [read for read in outbound.reads if "leak" in read or "passwd" in read]
    ok = client.get(
        "/api/v1/plugins-js/acme/glance/history",
        params={"dataset": "sample_panel", "symbols": good[0], "limit": 3},
    )
    assert ok.status_code == 200 and set(ok.json()["symbol"]) == {good[0]}
    both = js_plugins.history(settings, market, "sample_panel", good, None, None, 4)
    assert set(both["symbol"]) == set(good)
    assert outbound.events == []
    assert outbound.reads and all(
        read == "<bytes>" or Path(read).resolve().is_relative_to(settings.data_dir.resolve())
        for read in outbound.reads
    )


def test_the_audit_hook_sees_a_lookup_and_a_connection(outbound: Outbound) -> None:
    """The control: the hook and the block do record what this proof looks for."""
    with pytest.raises(OSError, match="blocks the network"):
        socket.getaddrinfo("x.leak.plg50.test", 443)
    with pytest.raises(OSError, match="blocks the network"):
        socket.create_connection(("x.leak.plg50.test", 443), timeout=0.1)
    names = [event for event, _ in outbound.events]
    assert "getaddrinfo" in names and "create_connection" in names


def test_a_symbol_that_is_not_listed_is_invalid_and_a_listed_one_reads(
    settings: Settings, market: js_plugins.Installed
) -> None:
    good = symbols_of(settings, market)
    js_plugins.check_words(settings, market, "sample_panel", good)
    js_plugins.check_words(settings, market, "sample_panel", None)
    with pytest.raises(ValueError, match="symbol is not one of"):
        js_plugins.check_words(settings, market, "sample_panel", [*good, "DOGEUSDT"])
    with pytest.raises(js_plugins.NotFound):
        js_plugins.check_words(settings, market, "other_panel", None)
    blind = parse_js_manifest(json.dumps(manifest(permissions=[])))
    with pytest.raises(js_plugins.PluginRefused):
        js_plugins.check_words(settings, js_plugins.Installed(Path(), "1.0.0", blind), "a", None)


def test_read_frame_reads_only_a_file_of_the_data_folder(settings: Settings) -> None:
    """``read_frame`` (``services/data.py``) joins the id to ``data_dir`` after ``ID_RE`` (no ``/``,
    no ``:``, no leading dot), so even a caller that skipped the vocabulary reads a local file or
    nothing: a URL or a path is a ``ConfigError`` before any reader."""
    for leak in LEAKS:
        if leak in ("x.leak.plg50.test", "sample_panel\n"):
            continue
        with pytest.raises(ConfigError):
            data.read_frame(settings, leak)
