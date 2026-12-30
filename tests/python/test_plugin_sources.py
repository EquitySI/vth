"""The plugin source (Spec 41 section 15): the root ``index.json`` of a GitHub repository read by
an HTTPS GET with ``If-None-Match`` (a fake host, and a local server for the real transport), the
ten minutes and the one minute, the stale and offline rules, a revision that never goes down,
``js-install`` by id with ``--version``, ``js-versions`` and ``js-outdated``.

The files of a version come from git: every test reads a real ``file://`` git repository in a
throwaway ``HOME`` (``GIT_PROTOCOL`` is ``file``). No network. A clock the test moves stands for
time.
"""

from __future__ import annotations

import hashlib
import http.server
import json
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from test_plugin_manager import _git, _repo, git_home  # noqa: F401
from typer.testing import CliRunner

from vector_trading.cli import runner
from vector_trading.cli.main import app
from vector_trading.errors import ConfigError, DataError
from vector_trading.extensions import ids, manifest
from vector_trading.extensions.catalog import CatalogEntry, CatalogVersion
from vector_trading.services import js_plugins, plugin_manager
from vector_trading.services.plugin_sources import registry, views
from vector_trading.services.plugin_sources.base import (
    CatalogUnavailable,
    FileMissing,
    FileTooLarge,
    Listing,
    PluginSource,
    SourceCatalog,
    StagedFolder,
)
from vector_trading.services.plugin_sources.index import read_index
from vector_trading.services.plugin_sources.install import js_install_from_catalog
from vector_trading.services.plugin_sources.raw_http import (
    CATALOG_BYTES,
    IMAGE_BYTES,
    RAW_HOST,
    TEXT_BYTES,
    RawHttp,
    Reply,
    raw_path,
)
from vector_trading.services.plugin_sources.raw_source import (
    FRESH_SECONDS,
    RETRY_SECONDS,
    RawSource,
)

REPO = "https://github.com/test/community"
OWNER = ids.MAINTAINER_OWNER
STAMP = "2026-12-14T09:30:00Z"
START = 1_800_000_000.0
KEEP = "The symbols you chart, to the stream."


def _manifest(name: str, version: str, *, permissions: tuple[str, ...] = ()) -> str:
    return json.dumps(
        {
            "schema": "vth.plugin.v1", "name": name, "title": "Demo", "version": version,
            "entry": "index.html", "icon": "chart", "host_api": 1,
            "permissions": list(permissions), "connect": [], "sends": KEEP,
        }
    )  # fmt: skip


def _folder(name: str, version: str, *, body: str | None = None, **kw: Any) -> dict[str, str]:
    base = f"plugins/{name}/{version}"
    return {
        f"{base}/vth-plugin.json": _manifest(name, version, **kw),
        f"{base}/index.html": body if body is not None else f"<p>{version}</p>\n",
    }


def _line(name: str, versions: dict[str, bool], latest: str) -> dict[str, Any]:
    return {
        "name": name, "title": "Demo", "kind": "js", "latest": latest,
        "versions": [
            {"version": v, "folder": f"plugins/{name}/{v}", "yanked": y}
            for v, y in versions.items()
        ],
    }  # fmt: skip


def _index(lines: list[dict[str, Any]], revision: int | None = 1, stamp: str | None = STAMP) -> str:
    document: dict[str, Any] = {"schema": "vth.plugin.catalog.v1", "plugins": lines}
    if revision is not None:
        document["revision"] = revision
    if stamp is not None:
        document["generated_at"] = stamp
    return json.dumps(document, indent=1)


def _commit(repo: Path, files: dict[str, str], message: str = "more") -> str:
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
    _git(repo, "add", "-A")
    done = _git(repo, "commit", "-q", "-m", message)
    assert done.returncode == 0, done.stderr
    return _git(repo, "rev-parse", "HEAD").stdout.strip()


class Clock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> float:
        return self.now

    def after(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def community(git_home: Path, tmp_path: Path) -> Path:  # noqa: F811
    """A repository with ``demo`` 1.0.0 and 1.1.0 and their root ``index.json``."""
    files = {**_folder("demo", "1.0.0"), **_folder("demo", "1.1.0")}
    files["index.json"] = _index([_line("demo", {"1.0.0": False, "1.1.0": False}, "1.1.0")])
    repo = _repo(tmp_path / "community", files)
    _git(repo, "config", "uploadpack.allowFilter", "true")
    _git(repo, "config", "uploadpack.allowAnySHA1InWant", "true")
    return repo


@pytest.fixture
def store(git_home: Path, monkeypatch: pytest.MonkeyPatch) -> Path:  # noqa: F811
    where = git_home.parent / "plugins-js"
    where.mkdir()
    monkeypatch.setenv(js_plugins.PLUGINS_DIR_ENV, str(where))
    return where


class FakeRaw:
    """The raw host, served from the working tree of the fixture repository: it answers a path
    under ``/test/community/main/`` with the file, honours ``If-None-Match`` and records every
    request as ``(path, etag sent)``."""

    prefix = "/test/community/main/"

    def __init__(self, repo: Path) -> None:
        self.repo = repo
        self.requests: list[tuple[str, str | None]] = []
        self.down = False

    def get(self, path: str, *, etag: str | None, limit: int, timeout: float = 10.0) -> Reply:
        self.requests.append((path, etag))
        if self.down:
            raise DataError("cannot read raw.githubusercontent.com: OSError")
        assert path.startswith(self.prefix), path
        file = self.repo / path[len(self.prefix) :]
        if not file.is_file():
            return Reply(404, None, b"")
        body = file.read_bytes()
        tag = f'"{hashlib.sha256(body).hexdigest()[:16]}"'
        if etag == tag:
            return Reply(304, tag, b"")
        if len(body) > limit:
            raise FileTooLarge(f"{file.name} is larger than {limit} bytes")
        return Reply(200, tag, body)


@pytest.fixture
def raw(community: Path) -> FakeRaw:
    return FakeRaw(community)


@pytest.fixture
def source(community: Path, raw: FakeRaw, tmp_path: Path, clock: Clock) -> RawSource:
    return RawSource(
        "github", REPO, cache=tmp_path / "cache", clock=clock, http=raw,
        stage_url=community.as_uri(),
    )  # fmt: skip


@pytest.fixture
def seen(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """Every process the source starts through the one seam, as its argv."""
    real = plugin_manager._run
    calls: list[list[str]] = []

    def run(argv: list[str], **kwargs: Any) -> Any:
        calls.append(list(argv))
        return real(argv, **kwargs)

    monkeypatch.setattr(plugin_manager, "_run", run)
    return calls


def _fresh(tmp_path: Path, name: str, community: Path, raw: FakeRaw, clock: Clock) -> RawSource:
    return RawSource(
        "github", REPO, cache=tmp_path / name, clock=clock, http=raw, stage_url=community.as_uri()
    )


def _notice(_message: str) -> None:
    return None


def _progress(*_args: Any, **_kwargs: Any) -> None:
    return None


def _install(
    plugin: str = "demo", version: str | None = None, source_: Any = None, **kw: Any
) -> dict[str, Any]:
    return js_install_from_catalog(
        plugin, version, notice=kw.pop("notice", _notice), progress=_progress,
        sources=None if source_ is None else [source_], **kw,
    )  # fmt: skip


# ------------------------------------------------------------------------ reading the catalog

INDEX, RELEASES = "/test/community/main/index.json", "/test/community/main/releases.json"
#: What one read of the catalog asks for, in this order. The repository here has no releases.json.
READ = [INDEX, RELEASES]


def test_the_catalog_is_two_https_gets_and_no_git_process(
    source: RawSource, raw: FakeRaw, seen: list[list[str]]
) -> None:
    catalog = source.catalog()
    assert [item.id for item in catalog.entries] == [f"{OWNER}/demo"]
    assert (catalog.index_revision, catalog.generated_at, catalog.offline) == (1, STAMP, False)
    assert catalog.entries[0].entry.latest == "1.1.0"
    assert raw.requests == [(INDEX, None), (RELEASES, None)]
    assert seen == []  # no ls-remote, no fetch: git is for staging only


def test_a_copy_younger_than_ten_minutes_is_not_checked(
    source: RawSource, clock: Clock, raw: FakeRaw
) -> None:
    first = source.catalog()
    clock.after(FRESH_SECONDS - 1)
    assert source.catalog() == first
    assert [path for path, _etag in raw.requests] == READ


def test_a_304_reuses_the_cache(source: RawSource, clock: Clock, raw: FakeRaw) -> None:
    first = source.catalog()
    clock.after(FRESH_SECONDS + 1)
    again = source.catalog()
    assert again.revision == first.revision and again.entries == first.entries
    assert again.offline is False
    asked = [etag for path, etag in raw.requests if path == INDEX]
    assert [etag is not None for etag in asked] == [False, True]
    assert asked[1] is not None and asked[1].startswith('"')
    clock.after(30)
    source.catalog()  # fresh again: the ten minutes count from the last check
    assert [path for path, _etag in raw.requests] == READ * 2


def test_a_new_body_is_read_once(
    source: RawSource, community: Path, clock: Clock, raw: FakeRaw
) -> None:
    first = source.catalog()
    _commit(
        community,
        {**_folder("demo", "1.2.0"), "index.json": _index(
            [_line("demo", {"1.0.0": False, "1.1.0": False, "1.2.0": False}, "1.2.0")], 2)},
    )  # fmt: skip
    clock.after(FRESH_SECONDS + 1)
    catalog = source.catalog()
    assert catalog.index_revision == 2
    assert catalog.revision != first.revision
    assert catalog.entries[0].entry.latest == "1.2.0"
    assert [path for path, _etag in raw.requests] == READ * 2


def test_a_source_is_asked_at_most_once_per_minute(
    source: RawSource, clock: Clock, raw: FakeRaw
) -> None:
    source.catalog()
    clock.after(RETRY_SECONDS - 1)
    source.catalog(refresh=True)
    source.catalog(refresh=True)
    assert [path for path, _etag in raw.requests] == READ
    clock.after(2)
    source.catalog(refresh=True)
    assert [path for path, _etag in raw.requests] == READ * 2


def test_the_cache_is_read_by_another_object_of_the_same_source(
    source: RawSource, community: Path, raw: FakeRaw, tmp_path: Path, clock: Clock
) -> None:
    source.catalog()
    other = RawSource("github", REPO, cache=tmp_path / "cache", clock=clock, http=raw)
    assert other.catalog().entries[0].id == f"{OWNER}/demo"
    assert [path for path, _etag in raw.requests] == READ


# ------------------------------------------------------------- stale, offline and refused


def test_a_failed_read_serves_the_last_good_copy_marked_offline(
    source: RawSource, clock: Clock, raw: FakeRaw
) -> None:
    first = source.catalog()
    raw.down = True
    clock.after(FRESH_SECONDS + 1)
    stale = source.catalog()
    assert stale.offline is True
    assert stale.error
    assert stale.as_of == f"as of {STAMP}, offline"
    assert (stale.revision, stale.entries) == (first.revision, first.entries)
    calls = len(raw.requests)
    clock.after(RETRY_SECONDS - 1)
    assert source.catalog().offline is True
    assert len(raw.requests) == calls  # the minute holds after a failure too


def test_a_failed_read_with_no_copy_is_unavailable(
    raw: FakeRaw, tmp_path: Path, clock: Clock
) -> None:
    raw.down = True
    empty = RawSource("github", REPO, cache=tmp_path / "fresh", clock=clock, http=raw)
    with pytest.raises(CatalogUnavailable, match="catalog unavailable"):
        empty.catalog()
    clock.after(RETRY_SECONDS + 1)
    with pytest.raises(CatalogUnavailable, match="catalog unavailable"):
        empty.catalog()


def test_a_lower_revision_is_refused_and_the_copy_stays(
    source: RawSource, community: Path, clock: Clock
) -> None:
    line = _line("demo", {"1.0.0": False, "1.1.0": False}, "1.1.0")
    _commit(community, {"index.json": _index([line], 5)}, "five")
    five = source.catalog()
    assert five.index_revision == 5
    _commit(community, {"index.json": _index([line], 3)}, "three")
    clock.after(FRESH_SECONDS + 1)
    refused = source.catalog()
    assert refused.offline is True
    assert refused.revision == five.revision
    assert refused.error is not None and "rolled back" in refused.error
    clock.after(RETRY_SECONDS + 1)
    _commit(community, {"index.json": _index([line], 6)}, "six")
    assert source.catalog().index_revision == 6


def test_an_equal_revision_is_taken(source: RawSource, community: Path, clock: Clock) -> None:
    first = source.catalog()
    line = {**_line("demo", {"1.0.0": False, "1.1.0": False}, "1.1.0"), "title": "Demo two"}
    _commit(community, {"index.json": _index([line], 1)}, "same revision, new title")
    clock.after(FRESH_SECONDS + 1)
    taken = source.catalog()
    assert taken.revision != first.revision
    assert taken.entries[0].entry.title == "Demo two"


def test_a_catalog_that_breaks_a_rule_is_never_taken(
    source: RawSource, community: Path, clock: Clock
) -> None:
    first = source.catalog()
    bad = _line("demo", {"1.0.0": True, "1.1.0": False}, "1.0.0")  # latest is yanked
    _commit(community, {"index.json": _index([bad], 2)}, "bad")
    clock.after(FRESH_SECONDS + 1)
    stale = source.catalog()
    assert (stale.offline, stale.revision) == (True, first.revision)
    assert stale.error is not None and "yanked" in stale.error


def test_an_oversize_body_is_refused(
    community: Path, raw: FakeRaw, tmp_path: Path, clock: Clock
) -> None:
    _commit(community, {"index.json": _index([], 2) + " " * 1_000_001}, "big")
    empty = RawSource("github", REPO, cache=tmp_path / "big", clock=clock, http=raw)
    with pytest.raises(CatalogUnavailable, match="larger"):
        empty.catalog()


def test_a_host_other_than_raw_githubusercontent_is_refused(tmp_path: Path) -> None:
    for url in (
        "https://gitlab.com/test/community",
        "https://github.com.example.com/test/community",
        "https://example.com/test/community",
        "https://github.com/test",
    ):
        with pytest.raises(ConfigError, match=r"github\.com"):
            RawSource("other", url, cache=tmp_path / "c")
    for host in ("example.com", "github.com", "raw.githubusercontent.com.evil.test"):
        with pytest.raises(ConfigError, match="reads from that host only"):
            RawHttp(host=host)
    with pytest.raises(ConfigError, match="reads from that host only"):
        RawHttp(host="example.com", secure=False)
    with pytest.raises(ConfigError, match="not a path"):
        raw_path(REPO, "../etc/passwd")


def test_a_file_the_host_does_not_have_is_not_asked_for_again_for_ten_minutes(
    source: RawSource, raw: FakeRaw, clock: Clock
) -> None:
    def asked() -> int:
        before = len(raw.requests)
        with pytest.raises(FileMissing):
            source.read_file("js/demo/README.md", limit=100)
        return len(raw.requests) - before

    assert [asked(), asked()] == [1, 0]
    clock.after(FRESH_SECONDS - 1)
    assert asked() == 0
    clock.after(2)
    assert asked() == 1
    # a picture of the catalog is asked for again at once: "try again" must try again
    for _ in range(2):
        before = len(raw.requests)
        with pytest.raises(FileMissing):
            source.read_file("js/demo/none.png", limit=100, sha256="0" * 64)
        assert len(raw.requests) == before + 1


def test_what_the_source_sends_names_the_readme_and_its_pictures(source: RawSource) -> None:
    """The sentence that the page and ``vth plugins source list`` show (Spec 37 section 12)."""
    assert (
        "also at the commit of a release: a plugin's README.md and the pictures it names when you "
        "open the plugin"
    ) in source.sends
    assert "no credential, cookie or identifier of this machine, you or" in source.sends
    assert source.hosts == ("raw.githubusercontent.com", source.hosts[1])


def test_the_raw_source_fetches_no_prebuilt_wheel(source: RawSource) -> None:
    from vector_trading.services.plugin_sources import raw_http

    assert (CATALOG_BYTES, IMAGE_BYTES, TEXT_BYTES) == (1_000_000, 400_000, 20_000)
    assert not hasattr(raw_http, "WHEEL_BYTES")
    assert not hasattr(source, "fetch_wheel")  # a package is built from its source, never a wheel


def test_the_pinned_host_is_a_constant_and_no_repository_url_is_in_the_code() -> None:
    assert RAW_HOST == "raw.githubusercontent.com"
    package = Path(registry.__file__).parents[2]
    for file in package.rglob("*.py"):
        assert "github.com/EquitySI" not in file.read_text(encoding="utf-8"), file
    source_dir = Path(registry.__file__).parent
    for file in source_dir.glob("*.py"):
        text = file.read_text(encoding="utf-8")
        if file.name == "raw_http.py":
            continue
        for word in (
            "http.client",
            "socket",
            "urllib.request",
            "httpx",
            "aiohttp",
            "import requests",
        ):
            assert word not in text, (word, file)


class _Server:
    """A local HTTP server for the real transport: a table of ``path -> (status, headers, body)``
    and the requests it received."""

    def __init__(self) -> None:
        self.routes: dict[str, tuple[int, dict[str, str], bytes]] = {}
        self.received: list[tuple[str, dict[str, str]]] = []
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                outer.received.append((self.path, dict(self.headers.items())))
                status, headers, body = outer.routes.get(self.path, (404, {}, b""))
                self.send_response(status)
                for key, value in headers.items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args: Any) -> None:
                return None

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def transport(self) -> RawHttp:
        return RawHttp(host="127.0.0.1", port=self.server.server_address[1], secure=False)

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def server() -> Iterator[_Server]:
    running = _Server()
    yield running
    running.close()


def test_the_transport_sends_only_standard_headers_and_if_none_match(server: _Server) -> None:
    server.routes["/a/b/main/index.json"] = (200, {"ETag": '"v1"', "Content-Length": "2"}, b"{}")
    transport = server.transport()
    first = transport.get("/a/b/main/index.json", etag=None, limit=100)
    assert (first.status, first.etag, first.body) == (200, '"v1"', b"{}")
    server.routes["/a/b/main/index.json"] = (304, {}, b"")
    again = transport.get("/a/b/main/index.json", etag='"v1"', limit=100)
    assert again.status == 304
    sent = [{key.lower() for key in headers} for _path, headers in server.received]
    assert sent[0] == {"host", "user-agent", "accept-encoding"}
    assert sent[1] == {"host", "user-agent", "accept-encoding", "if-none-match"}
    assert server.received[1][1]["If-None-Match"] == '"v1"'


def test_a_redirect_is_refused_and_not_followed(server: _Server) -> None:
    server.routes["/a/b/main/index.json"] = (
        302, {"Location": "http://127.0.0.1:1/elsewhere", "Content-Length": "0"}, b"",
    )  # fmt: skip
    with pytest.raises(ConfigError, match="redirect"):
        server.transport().get("/a/b/main/index.json", etag=None, limit=100)
    assert [path for path, _headers in server.received] == ["/a/b/main/index.json"]


def test_a_body_over_the_cap_is_refused_with_or_without_a_length(server: _Server) -> None:
    server.routes["/a/b/main/big.png"] = (200, {"Content-Length": "500"}, b"x" * 500)
    with pytest.raises(FileTooLarge):
        server.transport().get("/a/b/main/big.png", etag=None, limit=100)
    server.routes["/a/b/main/stream.png"] = (200, {}, b"x" * 500)  # closes the connection
    with pytest.raises(FileTooLarge):
        server.transport().get("/a/b/main/stream.png", etag=None, limit=100)
    assert server.transport().get("/a/b/main/none", etag=None, limit=100).status == 404


def test_a_host_that_cannot_be_reached_is_a_data_error() -> None:
    gone = RawHttp(host="127.0.0.1", port=1, secure=False)
    with pytest.raises(DataError, match=r"^no network connection to raw\.githubusercontent\.com"):
        gone.get("/a/b/main/index.json", etag=None, limit=100, timeout=2.0)


# ----------------------------------------------------------------------- install by id


def _installed(store: Path, version: str, name: str = "demo") -> Path:
    return js_plugins.version_folder(js_plugins.plugin_folder(store, f"{OWNER}/{name}"), version)


def _current(store: Path, name: str = "demo") -> dict[str, Any]:
    folder = js_plugins.plugin_folder(store, f"{OWNER}/{name}")
    data: dict[str, Any] = json.loads((folder / "current.json").read_text())
    return data


def test_install_by_id_resolves_latest(store: Path, source: RawSource, community: Path) -> None:
    done = _install(source_=source)
    head = _git(community, "rev-parse", "HEAD").stdout.strip()
    assert (done["status"], done["name"]) == ("changed", f"{OWNER}/demo")
    assert done["after"] == {"version": "1.1.0", "commit": head}
    assert _current(store)["version"] == "1.1.0"
    assert (_installed(store, "1.1.0") / "index.html").read_text() == "<p>1.1.0</p>\n"
    record = json.loads((_installed(store, "1.1.0") / "install.json").read_text())
    assert record["source"]["kind"] == "catalog" and record["source"]["id"] == "github"
    assert record["source"]["index_commit"] == head and record["commit"] == head


def test_install_with_latest_is_the_same_as_no_version(store: Path, source: RawSource) -> None:
    assert _install("demo", "latest", source)["after"]["version"] == "1.1.0"


def test_install_names_a_version(store: Path, source: RawSource) -> None:
    done = _install("demo", "1.0.0", source)
    assert done["after"]["version"] == "1.0.0"
    assert _current(store)["version"] == "1.0.0"


def test_install_of_a_version_the_catalog_does_not_hold_is_refused(
    store: Path, source: RawSource
) -> None:
    with pytest.raises(ConfigError, match=r"no version 9\.9\.9"):
        _install("demo", "9.9.9", source)
    with pytest.raises(ConfigError, match="no source holds ghost"):
        _install("ghost", None, source)
    assert not list(store.iterdir())


def test_a_dry_run_changes_nothing(store: Path, source: RawSource) -> None:
    done = _install("demo", None, source, dry_run=True)
    assert (done["status"], done["after"]) == ("dry_run", None)
    assert [p.name for p in store.iterdir() if not p.name.startswith(".")] == []


def test_a_yanked_version_installs_only_when_it_is_named(
    store: Path, community: Path, source: RawSource
) -> None:
    line = _line("demo", {"1.0.0": True, "1.1.0": False}, "1.1.0")
    _commit(community, {"index.json": _index([line], 2)}, "yank")
    said: list[str] = []
    done = _install("demo", "1.0.0", source, notice=said.append)
    assert done["after"]["version"] == "1.0.0"
    assert any("yanked" in line for line in said)


def test_a_latest_that_is_yanked_is_refused(store: Path) -> None:
    """The parser never lets one through, so a source that hands one back is a bug: refused."""
    entry = CatalogEntry(
        "demo", "Demo", "js", None, "1.1.0",
        (
            CatalogVersion("1.0.0", "plugins/demo/1.0.0", None, False),
            CatalogVersion("1.1.0", "plugins/demo/1.1.0", None, True),
        ),
    )  # fmt: skip
    fake = FakeSource({f"{OWNER}/demo": entry}, {})
    with pytest.raises(ConfigError, match=rf"latest version of {OWNER}/demo, 1\.1\.0, is yanked"):
        _install("demo", None, fake)
    assert fake.staged == []


def test_a_catalog_with_a_yanked_latest_is_refused_whole(
    community: Path, raw: FakeRaw, tmp_path: Path, clock: Clock
) -> None:
    bad = _line("demo", {"1.0.0": False, "1.1.0": True}, "1.1.0")
    _commit(community, {"index.json": _index([bad], 2)}, "bad")
    empty = _fresh(tmp_path, "bad", community, raw, clock)
    with pytest.raises(CatalogUnavailable, match="yanked"):
        empty.catalog()


def test_a_released_folder_that_changed_is_refused(
    store: Path, source: RawSource, community: Path, clock: Clock
) -> None:
    _install("demo", "1.0.0", source)
    line = _line("demo", {"1.0.0": False, "1.1.0": False}, "1.1.0")
    _commit(
        community,
        {**_folder("demo", "1.0.0", body="<p>swapped</p>\n"), "index.json": _index([line], 2)},
        "edit a released folder",
    )
    clock.after(FRESH_SECONDS + 1)
    with pytest.raises(ConfigError, match="never changes"):
        _install("demo", "1.0.0", source)
    assert (_installed(store, "1.0.0") / "index.html").read_text() == "<p>1.0.0</p>\n"


def test_a_released_folder_that_did_not_change_is_not_copied_again(
    store: Path, source: RawSource, community: Path, clock: Clock
) -> None:
    _install("demo", "1.0.0", source)
    _install("demo", "1.1.0", source)
    line = _line("demo", {"1.0.0": False, "1.1.0": False}, "1.1.0")
    _commit(community, {"index.json": _index([line], 2)}, "regenerated")
    clock.after(FRESH_SECONDS + 1)
    done = _install("demo", "1.0.0", source)  # installed, other files than none: only made current
    assert done["after"]["version"] == "1.0.0"
    assert _current(store)["version"] == "1.0.0"
    again = _install("demo", "1.0.0", source)
    assert again["status"] == "unchanged"


def test_a_stale_catalog_still_installs_what_it_lists(
    store: Path, source: RawSource, community: Path, clock: Clock, raw: FakeRaw
) -> None:
    source.catalog()
    raw.down = True
    clock.after(FRESH_SECONDS + 1)
    said: list[str] = []
    done = _install("demo", None, source, notice=said.append)
    head = _git(community, "rev-parse", "HEAD").stdout.strip()
    assert done["status"] == "changed" and done["after"] == {"version": "1.1.0", "commit": head}
    assert any("offline" in line for line in said)
    assert source.catalog().offline is True


@pytest.mark.parametrize(
    ("make", "match"),
    [
        (lambda repo: (repo / "plugins/demo/1.1.0/link.html").symlink_to("index.html"), "symbolic"),
        (lambda repo: (repo / "plugins/demo/1.1.0/run.exe").write_text("MZ"), "not an allowed"),
        (
            lambda repo: (repo / ".gitattributes").write_text("*.json filter=lfs -text\n"),
            "Git LFS",
        ),
    ],
)
def test_a_folder_with_a_link_a_bad_type_or_an_lfs_attribute_is_refused(
    store: Path,
    community: Path,
    raw: FakeRaw,
    tmp_path: Path,
    clock: Clock,
    make: Callable[[Path], None],
    match: str,
) -> None:
    make(community)
    _git(community, "add", "-A")
    _git(community, "commit", "-q", "-m", "hostile")
    fresh = _fresh(tmp_path, "hostile", community, raw, clock)
    with pytest.raises(ConfigError, match=match):
        _install("demo", None, fresh)
    assert not list(store.iterdir())


def test_a_folder_whose_manifest_is_another_version_is_refused(
    store: Path, community: Path, raw: FakeRaw, tmp_path: Path, clock: Clock
) -> None:
    _commit(community, _folder("demo", "1.1.0", body="x") | {
        "plugins/demo/1.1.0/vth-plugin.json": _manifest("demo", "1.0.5")})  # fmt: skip
    fresh = _fresh(tmp_path, "other", community, raw, clock)
    with pytest.raises(ConfigError, match=r"holds version 1\.0\.5"):
        _install("demo", None, fresh)


# ------------------------------------------------------------------- a second source


class FakeSource:
    """A source with no git: a second entry of the list, as a later service would be."""

    id = "service"
    url = "https://service.example.test/plugins"
    hosts = ("service.example.test",)
    sends = "one request to service.example.test"

    def __init__(self, entries: dict[str, CatalogEntry], files: dict[str, bytes]) -> None:
        self.entries = entries
        self.files = files
        self.staged: list[str] = []

    def catalog(self, *, refresh: bool = False) -> SourceCatalog:
        rows = tuple(Listing(i, e, f"plugins/{e.name}", None, ()) for i, e in self.entries.items())
        return SourceCatalog(self.id, "f" * 40, 7, STAMP, STAMP, False, None, rows)

    def stage(self, listing: Listing, version: str, into: Path) -> StagedFolder:
        self.staged.append(version)
        (into / "vth-plugin.json").write_text(_manifest(listing.entry.name, version))
        (into / "index.html").write_text(f"<p>{version}</p>\n")
        return StagedFolder(into, "e" * 40, f"content-{version}")

    def read_file(self, path: str, *, limit: int, sha256: str | None = None) -> bytes:
        if path not in self.files:
            raise FileMissing(path)
        return self.files[path]


def _fake_entry(name: str = "thing", latest: str = "2.0.0") -> CatalogEntry:
    return CatalogEntry(
        name, "Thing", "js", None, latest,
        tuple(
            CatalogVersion(v, f"plugins/{name}/{v}", None, False) for v in ("1.0.0", latest)
        ),
    )  # fmt: skip


def test_a_fake_second_source_works_with_no_core_change(store: Path) -> None:
    fake = FakeSource({f"{OWNER}/thing": _fake_entry()}, {})
    assert isinstance(fake, PluginSource)
    assert not isinstance(object(), PluginSource)
    done = _install("thing", None, fake)
    assert (done["status"], done["after"]["version"]) == ("changed", "2.0.0")
    assert fake.staged == ["2.0.0"]
    record = json.loads((_installed(store, "2.0.0", "thing") / "install.json").read_text())
    assert record["source"]["id"] == "service" and record["source"]["url"] == fake.url
    versions = views.js_versions("thing", sources=[fake])
    assert versions["source"] == "service" and versions["revision"] == "f" * 40
    outdated = views.js_outdated(sources=[fake])
    assert outdated["sources"] == [
        {"id": "service", "revision": "f" * 40, "status": "ok", "error": None}
    ]
    assert outdated["items"][0]["name"] == f"{OWNER}/thing"


def test_the_first_source_that_holds_an_item_wins(store: Path) -> None:
    first = FakeSource({}, {})
    second = FakeSource({f"{OWNER}/thing": _fake_entry()}, {})
    done = js_install_from_catalog(
        "thing", None, notice=_notice, progress=_progress, sources=[first, second]
    )
    assert done["after"]["version"] == "2.0.0"


# ------------------------------------------------------------- versions, outdated, the list


def test_js_versions_lists_the_catalog_against_the_store(store: Path, source: RawSource) -> None:
    _install("demo", "1.0.0", source)
    doc = views.js_versions("demo", sources=[source])
    head = source.catalog().revision
    assert doc == {
        "name": f"{OWNER}/demo", "source": "github", "revision": head, "latest": "1.1.0",
        "versions": [
            {"version": "1.1.0", "yanked": False, "installed": False, "current": False},
            {"version": "1.0.0", "yanked": False, "installed": True, "current": True},
        ],
        "display_name": "demo",
    }  # fmt: skip


def test_js_outdated_finds_an_update_and_what_it_adds(
    store: Path, community: Path, source: RawSource, clock: Clock
) -> None:
    _install("demo", "1.0.0", source)
    line = _line("demo", {"1.0.0": False, "1.1.0": False, "1.2.0": False}, "1.2.0")
    _commit(
        community,
        {**_folder("demo", "1.2.0", permissions=("market.read",)), "index.json": _index([line], 2)},
    )
    clock.after(FRESH_SECONDS + 1)
    doc = views.js_outdated(sources=[source], clock=clock)
    assert doc["checked_at"] == "2027-01-15T08:10:01Z"
    assert doc["sources"][0]["status"] == "ok"
    assert doc["items"] == [
        {
            "name": f"{OWNER}/demo", "current": "1.0.0", "latest": "1.2.0", "pinned": False,
            "yanked": False, "update_available": True, "adds_permission": True,
            "adds_host": False, "display_name": "demo",
        }
    ]  # fmt: skip


def test_js_outdated_skips_a_pinned_plugin_and_flags_a_yanked_current(
    store: Path, community: Path, source: RawSource, clock: Clock
) -> None:
    _install("demo", "1.0.0", source)
    pinned = plugin_js_pin()
    assert pinned["status"] == "changed"
    line = _line("demo", {"1.0.0": True, "1.1.0": False}, "1.1.0")
    _commit(community, {"index.json": _index([line], 2)})
    clock.after(FRESH_SECONDS + 1)
    [row] = views.js_outdated(sources=[source], clock=clock)["items"]
    assert (row["pinned"], row["update_available"], row["yanked"]) == (True, False, True)


def plugin_js_pin() -> dict[str, Any]:
    from vector_trading.services import plugin_js_versions

    return plugin_js_versions.js_pin(f"{OWNER}/demo", None, notice=_notice, progress=_progress)


def test_js_outdated_has_no_latest_for_a_plugin_the_catalog_does_not_hold(
    store: Path, source: RawSource, tmp_path: Path
) -> None:
    other = tmp_path / "mine"
    other.mkdir()
    (other / "vth-plugin.json").write_text(_manifest("mine", "0.1.0"))
    (other / "index.html").write_text("x")
    from vector_trading.services import plugin_js_versions

    plugin_js_versions.js_install(
        f"{OWNER}/mine", url=None, commit=None, path=str(other), folder=None, dry_run=False,
        notice=_notice, progress=_progress,
    )  # fmt: skip
    [row] = views.js_outdated(sources=[source])["items"]
    assert (row["name"], row["latest"], row["update_available"]) == (f"{OWNER}/mine", None, False)


def test_js_outdated_marks_a_source_that_could_not_be_read(
    store: Path, community: Path, raw: FakeRaw, tmp_path: Path, clock: Clock
) -> None:
    raw.down = True
    empty = _fresh(tmp_path, "none", community, raw, clock)
    doc = views.js_outdated(sources=[empty], clock=clock)
    assert doc["sources"][0]["status"] == "failed"
    assert doc["sources"][0]["revision"] is None and "unavailable" in doc["sources"][0]["error"]


def test_the_catalog_listing_follows_the_published_schema(store: Path, source: RawSource) -> None:
    _install("demo", "1.0.0", source)
    document = views.catalog_listing("js", sources=[source])
    schema = manifest.load_plugin_schema()
    check = jsonschema.Draft202012Validator(
        {"$ref": "#/$defs/catalogListing", "$defs": schema["$defs"]}
    )
    check.validate(document)
    [entry] = document["entries"]
    assert (entry["name"], entry["installed"], entry["current"]) == ("demo", True, "1.0.0")
    assert (entry["latest"], entry["update_available"]) == ("1.1.0", True)
    assert document["reason"] is None
    assert (entry["id"], entry["owner"], entry["tier"]) == (f"{OWNER}/demo", OWNER, "official")
    assert entry["repo_url"] == REPO and entry["source"] == "github"
    assert [(v["version"], v["installed"], v["commit"]) for v in entry["versions"]] == [
        ("1.0.0", True, None),
        ("1.1.0", False, None),
    ]
    assert views.catalog_listing("python", sources=[source])["entries"] == []
    assert views.catalog_listing("all", sources=[source])["entries"] == [entry]
    assert views.catalog_listing("profile", sources=[source])["entries"] == []
    assert views.catalog_listing("connector", sources=[source])["entries"] == []
    assert views.catalog_listing("page", sources=[source])["entries"] == [entry]
    assert entry["kind"] == "js" and entry["plugin_kind"] == "page" and entry["wheels"] == []
    with pytest.raises(ConfigError, match="kind must be one of profile, connector, dataset"):
        views.catalog_listing("ruby", sources=[source])


def test_the_catalog_listing_says_offline(
    store: Path, source: RawSource, raw: FakeRaw, clock: Clock
) -> None:
    source.catalog()
    raw.down = True
    clock.after(FRESH_SECONDS + 1)
    assert views.catalog_listing("js", sources=[source])["reason"] == f"as of {STAMP}, offline"


# ------------------------------------------------------------------ the shipped list


def test_the_default_source_is_data_and_names_one_https_repository() -> None:
    text = registry.DEFAULT_LIST.read_text(encoding="utf-8")
    [entry] = registry.parse_list(text)
    assert entry["id"] == "github"
    assert entry["url"].startswith("https://github.com/") and entry["url"].count("/") == 4
    [one] = registry.default_sources()
    assert (one.id, one.url, one.hosts) == (entry["id"], entry["url"], (RAW_HOST, "github.com"))


@pytest.mark.parametrize(
    ("edit", "match"),
    [
        (lambda d: d.clear(), "list of 1 to"),
        (lambda d: d.append(dict(d[0])), "repeats an id"),
        (lambda d: d[0].update(kind="js"), "object with id and url"),
        (lambda d: d[0].pop("url"), "object with id and url"),
        (lambda d: d[0].update(id="Git Hub"), "id must match"),
        (lambda d: d[0].update(url="http://github.com/a/b"), "--url must look like https"),
        (lambda d: d[0].update(url="https://user:pw@github.com/a/b"), "--url must look like"),
        (lambda d: d[0].update(url="https://github.com/a/../b"), "--url must look like"),
        (lambda d: d[0].update(title=""), "title must be one line"),
    ],
)
def test_a_list_that_breaks_a_rule_is_refused(edit: Callable[[Any], Any], match: str) -> None:
    sources = json.loads(registry.DEFAULT_LIST.read_text(encoding="utf-8"))
    edit(sources)
    with pytest.raises(ConfigError, match=match):
        registry.parse_list(json.dumps(sources))


def test_nothing_adds_a_source() -> None:
    text = Path(registry.__file__).read_text(encoding="utf-8")
    assert "environ" not in text and "entry_points" not in text and "expanduser" not in text
    assert not [n for n in dir(registry) if "add" in n.lower() and "source" in n.lower()]


# --------------------------------------------------------------------------- the commands


def test_source_list_prints_the_entry() -> None:
    result = CliRunner().invoke(app, ["plugins", "source", "list"])
    assert result.exit_code == 0, result.output
    [entry] = registry.parse_list(registry.DEFAULT_LIST.read_text(encoding="utf-8"))
    assert entry["url"] in result.output and "github.com" in result.output
    data = json.loads(CliRunner().invoke(app, ["plugins", "source", "list", "--json"]).output)
    assert data["data"]["sources"][0]["id"] == "github"


def test_source_add_and_remove_are_usage_errors() -> None:
    for args in (["add", "x"], ["add", "x", "--url", "https://github.com/a/b"], ["remove", "x"]):
        result = CliRunner().invoke(app, ["plugins", "source", *args])
        assert result.exit_code == 2, (args, result.output)
        assert "No such command" in result.output


def test_a_version_with_a_url_or_a_path_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner, "_typed_local", lambda _args: True)
    result = CliRunner().invoke(
        app, ["plugins", "js-install", "demo", "--path", str(tmp_path), "--version", "1.0.0"]
    )
    assert result.exit_code != 0
    assert "--version works with an install by id" in result.output


def _owned(owner: str, name: str, version: str = "1.0.0") -> dict[str, Any]:
    return {
        "owner": owner, "name": name, "title": "Owned", "kind": "js", "latest": version,
        "versions": [{"version": version, "folder": f"plugins/{owner}/{name}/{version}"}],
    }  # fmt: skip


def test_the_index_reads_owner_ids_and_the_stamps_through_the_one_parser() -> None:
    text = _index([_line("demo", {"1.0.0": False}, "1.0.0"), _owned("kimnt93", "yahoo")], 7)
    index = read_index(text, source_id="github", revision="a" * 40)
    assert (index.revision, index.generated_at) == (7, STAMP)
    assert [item.id for item in index.entries] == [f"{OWNER}/demo", "kimnt93/yahoo"]
    owned = index.entries[1]
    assert owned.entry_dir == "plugins/kimnt93/yahoo"
    assert owned.entry.display == "kimnt93/yahoo"


def test_the_same_name_under_two_owners_is_two_items() -> None:
    text = _index([_owned("alice", "chart"), _owned("bob", "chart")])
    index = read_index(text, source_id="github", revision="a" * 40)
    assert [item.id for item in index.entries] == ["alice/chart", "bob/chart"]
    with pytest.raises(ConfigError, match="repeats"):
        read_index(
            _index([_owned("bob", "chart"), _owned("bob", "chart")]),
            source_id="g",
            revision="b" * 40,
        )


def test_an_id_that_is_not_owner_slash_name_is_refused_by_the_parser() -> None:
    line = {**_owned("alice", "chart"), "id": "bob/chart"}
    with pytest.raises(ConfigError, match="id must be alice/chart"):
        read_index(_index([line]), source_id="github", revision="a" * 40)
    with pytest.raises(ConfigError, match="reserved"):
        read_index(_index([_owned("admin", "chart")]), source_id="github", revision="a" * 40)


def test_every_kind_reads_and_the_python_listing_holds_only_packages(
    store: Path, source: RawSource, community: Path, clock: Clock
) -> None:
    package = {
        "owner": "alice", "slug": "ppo", "name": "alice.ppo", "title": "PPO", "kind": "execution",
        "folder": "execution/alice.ppo", "latest": "1.0.0",
        "versions": [{"version": "1.0.0", "commit": "a" * 40}],
    }  # fmt: skip
    profile = {
        "owner": OWNER, "name": "vn", "title": "Vietnam", "kind": "profile", "latest": "1.0.0",
        "versions": [{"version": "1.0.0", "built_in": "vn"}],
    }  # fmt: skip
    line = _line("demo", {"1.0.0": False, "1.1.0": False}, "1.1.0")
    _commit(community, {"index.json": _index([line, package, profile], 2)}, "kinds")
    catalog = source.catalog()
    assert [(item.id, item.entry.kind) for item in catalog.entries] == [
        (f"{OWNER}/demo", "js"), ("alice.ppo", "execution"), (f"{OWNER}/vn", "profile"),
    ]  # fmt: skip
    assert catalog.entries[1].entry_dir == "execution/alice.ppo"
    assert [e["name"] for e in views.catalog_listing("python", sources=[source])["entries"]] == [
        "alice.ppo"
    ]
    assert [e["name"] for e in views.catalog_listing("js", sources=[source])["entries"]] == ["demo"]
