"""The plugin source (Spec 41 section 15): the root ``index.json`` of a git repository read over
git with a cache keyed by the ``ls-remote`` SHA, the stale and offline rules, a revision that never
goes down, ``js-install`` by id with ``--version``, ``js-versions`` and ``js-outdated``.

Every test reads a real ``file://`` git repository in a throwaway ``HOME`` (``GIT_PROTOCOL`` is
``file``): no network. A clock the test moves stands for time.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from test_plugin_manager import _git, _repo, git_home  # noqa: F401
from typer.testing import CliRunner

from vector_trading.cli import runner
from vector_trading.cli.main import app
from vector_trading.errors import ConfigError
from vector_trading.extensions import manifest
from vector_trading.extensions.catalog import CatalogEntry, CatalogVersion
from vector_trading.services import js_plugins, plugin_manager
from vector_trading.services.plugin_sources import registry, views
from vector_trading.services.plugin_sources.base import (
    CatalogUnavailable,
    FileMissing,
    Listing,
    PluginSource,
    SourceCatalog,
    StagedFolder,
)
from vector_trading.services.plugin_sources.git_source import (
    FRESH_SECONDS,
    RETRY_SECONDS,
    GitSource,
)
from vector_trading.services.plugin_sources.index import read_index
from vector_trading.services.plugin_sources.install import js_install_from_catalog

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


@pytest.fixture
def source(community: Path, tmp_path: Path, clock: Clock) -> GitSource:
    return GitSource("github", community.as_uri(), cache=tmp_path / "cache", clock=clock)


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


def _heads(calls: list[list[str]]) -> int:
    return sum(1 for argv in calls if "ls-remote" in argv and "HEAD" in argv)


def _fetches(calls: list[list[str]]) -> int:
    return sum(1 for argv in calls if "fetch" in argv)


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


def test_the_catalog_is_read_with_one_shallow_treeless_fetch(
    source: GitSource, community: Path, seen: list[list[str]]
) -> None:
    catalog = source.catalog()
    assert [item.id for item in catalog.entries] == ["vth/demo"]
    assert catalog.commit == _git(community, "rev-parse", "HEAD").stdout.strip()
    assert (catalog.index_revision, catalog.generated_at, catalog.offline) == (1, STAMP, False)
    assert catalog.entries[0].entry.latest == "1.1.0"
    fetch = next(argv for argv in seen if "fetch" in argv)
    assert fetch[fetch.index("--depth") : fetch.index("--depth") + 2] == ["--depth", "1"]
    assert "--filter=tree:0" in fetch
    assert (_heads(seen), _fetches(seen)) == (1, 1)
    assert (source.repository / "HEAD").is_file()


def test_a_copy_younger_than_ten_minutes_is_not_checked(
    source: GitSource, clock: Clock, seen: list[list[str]]
) -> None:
    first = source.catalog()
    clock.after(FRESH_SECONDS - 1)
    assert source.catalog() == first
    assert (_heads(seen), _fetches(seen)) == (1, 1)


def test_the_same_head_after_ten_minutes_is_checked_but_not_fetched(
    source: GitSource, clock: Clock, seen: list[list[str]]
) -> None:
    first = source.catalog()
    clock.after(FRESH_SECONDS + 1)
    again = source.catalog()
    assert again.commit == first.commit
    assert (_heads(seen), _fetches(seen)) == (2, 1)
    clock.after(30)
    source.catalog()  # fresh again: the ten minutes count from the last check
    assert _heads(seen) == 2


def test_a_new_head_is_fetched_once(
    source: GitSource, community: Path, clock: Clock, seen: list[list[str]]
) -> None:
    first = source.catalog()
    new = _commit(
        community,
        {**_folder("demo", "1.2.0"), "index.json": _index(
            [_line("demo", {"1.0.0": False, "1.1.0": False, "1.2.0": False}, "1.2.0")], 2)},
    )  # fmt: skip
    clock.after(FRESH_SECONDS + 1)
    catalog = source.catalog()
    assert (catalog.commit, catalog.index_revision) == (new, 2)
    assert catalog.commit != first.commit
    assert catalog.entries[0].entry.latest == "1.2.0"
    assert (_heads(seen), _fetches(seen)) == (2, 2)


def test_a_source_is_asked_at_most_once_per_minute(
    source: GitSource, clock: Clock, seen: list[list[str]]
) -> None:
    source.catalog()
    clock.after(RETRY_SECONDS - 1)
    source.catalog(refresh=True)
    source.catalog(refresh=True)
    assert _heads(seen) == 1
    clock.after(2)
    source.catalog(refresh=True)
    assert _heads(seen) == 2


def test_the_cache_is_read_by_another_object_of_the_same_source(
    source: GitSource, community: Path, tmp_path: Path, clock: Clock, seen: list[list[str]]
) -> None:
    source.catalog()
    other = GitSource("github", community.as_uri(), cache=tmp_path / "cache", clock=clock)
    assert other.catalog().entries[0].id == "vth/demo"
    assert (_heads(seen), _fetches(seen)) == (1, 1)


# ------------------------------------------------------------- stale, offline and refused


def _break_remote(community: Path) -> Path:
    moved = community.with_name("community-gone")
    shutil.move(community, moved)
    return moved


def test_a_failed_read_serves_the_last_good_copy_marked_offline(
    source: GitSource, community: Path, clock: Clock, seen: list[list[str]]
) -> None:
    first = source.catalog()
    _break_remote(community)
    clock.after(FRESH_SECONDS + 1)
    stale = source.catalog()
    assert stale.offline is True
    assert stale.error
    assert stale.as_of == f"as of {STAMP}, offline"
    assert (stale.commit, stale.entries) == (first.commit, first.entries)
    calls = len(seen)
    clock.after(RETRY_SECONDS - 1)
    assert source.catalog().offline is True
    assert len(seen) == calls  # the minute holds after a failure too


def test_a_failed_read_with_no_copy_is_unavailable(
    community: Path, tmp_path: Path, clock: Clock
) -> None:
    _break_remote(community)
    empty = GitSource("github", community.as_uri(), cache=tmp_path / "fresh", clock=clock)
    with pytest.raises(CatalogUnavailable, match="catalog unavailable"):
        empty.catalog()
    clock.after(RETRY_SECONDS + 1)
    with pytest.raises(CatalogUnavailable, match="catalog unavailable"):
        empty.catalog()


def test_a_lower_revision_is_refused_and_the_copy_stays(
    source: GitSource, community: Path, clock: Clock
) -> None:
    line = _line("demo", {"1.0.0": False, "1.1.0": False}, "1.1.0")
    _commit(community, {"index.json": _index([line], 5)}, "five")
    five = source.catalog()
    assert five.index_revision == 5
    _commit(community, {"index.json": _index([line], 3)}, "three")
    clock.after(FRESH_SECONDS + 1)
    refused = source.catalog()
    assert refused.offline is True
    assert refused.commit == five.commit
    assert refused.error is not None and "rolled back" in refused.error
    clock.after(RETRY_SECONDS + 1)
    new = _commit(community, {"index.json": _index([line], 6)}, "six")
    assert source.catalog().commit == new


def test_an_equal_revision_is_taken(source: GitSource, community: Path, clock: Clock) -> None:
    source.catalog()
    new = _commit(community, {"README.md": "x\n"}, "readme")
    clock.after(FRESH_SECONDS + 1)
    assert source.catalog().commit == new


def test_a_catalog_that_breaks_a_rule_is_never_taken(
    source: GitSource, community: Path, clock: Clock
) -> None:
    first = source.catalog()
    bad = _line("demo", {"1.0.0": True, "1.1.0": False}, "1.0.0")  # latest is yanked
    _commit(community, {"index.json": _index([bad], 2)}, "bad")
    clock.after(FRESH_SECONDS + 1)
    stale = source.catalog()
    assert (stale.offline, stale.commit) == (True, first.commit)
    assert stale.error is not None and "yanked" in stale.error


def test_an_index_over_one_megabyte_is_refused(
    community: Path, tmp_path: Path, clock: Clock
) -> None:
    _commit(community, {"index.json": _index([], 2) + " " * 1_000_001}, "big")
    empty = GitSource("github", community.as_uri(), cache=tmp_path / "big", clock=clock)
    with pytest.raises(CatalogUnavailable, match="larger"):
        empty.catalog()


def test_the_index_is_read_from_git_and_never_from_a_web_host() -> None:
    source_dir = Path(registry.__file__).parent
    for file in source_dir.glob("*.py"):
        text = file.read_text(encoding="utf-8")
        assert "raw.githubusercontent" not in text, file
        for word in (
            "urllib.request",
            "http.client",
            "socket",
            "httpx",
            "aiohttp",
            "import requests",
        ):
            assert word not in text, (word, file)


# ----------------------------------------------------------------------- install by id


def _installed(store: Path, version: str, name: str = "demo") -> Path:
    return js_plugins.version_folder(js_plugins.plugin_folder(store, f"vth/{name}"), version)


def _current(store: Path, name: str = "demo") -> dict[str, Any]:
    folder = js_plugins.plugin_folder(store, f"vth/{name}")
    data: dict[str, Any] = json.loads((folder / "current.json").read_text())
    return data


def test_install_by_id_resolves_latest(store: Path, source: GitSource, community: Path) -> None:
    done = _install(source_=source)
    head = _git(community, "rev-parse", "HEAD").stdout.strip()
    assert (done["status"], done["name"]) == ("changed", "vth/demo")
    assert done["after"] == {"version": "1.1.0", "commit": head}
    assert _current(store)["version"] == "1.1.0"
    assert (_installed(store, "1.1.0") / "index.html").read_text() == "<p>1.1.0</p>\n"
    record = json.loads((_installed(store, "1.1.0") / "install.json").read_text())
    assert record["source"]["kind"] == "catalog" and record["source"]["id"] == "github"
    assert record["source"]["index_commit"] == head and record["commit"] == head


def test_install_with_latest_is_the_same_as_no_version(store: Path, source: GitSource) -> None:
    assert _install("demo", "latest", source)["after"]["version"] == "1.1.0"


def test_install_names_a_version(store: Path, source: GitSource) -> None:
    done = _install("demo", "1.0.0", source)
    assert done["after"]["version"] == "1.0.0"
    assert _current(store)["version"] == "1.0.0"


def test_install_of_a_version_the_catalog_does_not_hold_is_refused(
    store: Path, source: GitSource
) -> None:
    with pytest.raises(ConfigError, match=r"no version 9\.9\.9"):
        _install("demo", "9.9.9", source)
    with pytest.raises(ConfigError, match="no source holds vth/ghost"):
        _install("ghost", None, source)
    assert not list(store.iterdir())


def test_a_dry_run_changes_nothing(store: Path, source: GitSource) -> None:
    done = _install("demo", None, source, dry_run=True)
    assert (done["status"], done["after"]) == ("dry_run", None)
    assert [p.name for p in store.iterdir() if not p.name.startswith(".")] == []


def test_a_yanked_version_installs_only_when_it_is_named(
    store: Path, community: Path, source: GitSource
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
    fake = FakeSource({"vth/demo": entry}, {})
    with pytest.raises(ConfigError, match=r"latest version of vth/demo, 1\.1\.0, is yanked"):
        _install("demo", None, fake)
    assert fake.staged == []


def test_a_catalog_with_a_yanked_latest_is_refused_whole(
    community: Path, tmp_path: Path, clock: Clock
) -> None:
    bad = _line("demo", {"1.0.0": False, "1.1.0": True}, "1.1.0")
    _commit(community, {"index.json": _index([bad], 2)}, "bad")
    empty = GitSource("github", community.as_uri(), cache=tmp_path / "bad", clock=clock)
    with pytest.raises(CatalogUnavailable, match="yanked"):
        empty.catalog()


def test_a_released_folder_that_changed_is_refused(
    store: Path, source: GitSource, community: Path, clock: Clock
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
    store: Path, source: GitSource, community: Path, clock: Clock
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
    store: Path, source: GitSource, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = source.catalog()
    real = plugin_manager._run

    def down(argv: list[str], **kwargs: Any) -> Any:
        if "ls-remote" in argv and "HEAD" in argv:
            return subprocess.CompletedProcess(argv, 128, "", "fatal: unable to access\n")
        return real(argv, **kwargs)

    monkeypatch.setattr(plugin_manager, "_run", down)
    clock.after(FRESH_SECONDS + 1)
    said: list[str] = []
    done = _install("demo", None, source, notice=said.append)
    assert done["status"] == "changed" and done["after"]["commit"] == first.commit
    assert any("offline" in line for line in said)
    assert source.catalog().offline is True


@pytest.mark.parametrize(
    ("make", "match"),
    [
        (lambda repo: (repo / "plugins/demo/1.1.0/link.html").symlink_to("index.html"), "symbolic"),
        (lambda repo: (repo / "plugins/demo/1.1.0/run.exe").write_text("MZ"), "not an allowed"),
        (
            lambda repo: (repo / "plugins/demo/1.1.0/big.json").write_text(
                "version https://git-lfs.github.com/spec/v1\noid sha256:aa\nsize 1\n"
            ),
            "Git LFS",
        ),
    ],
)
def test_a_folder_with_a_link_a_bad_type_or_an_lfs_pointer_is_refused(
    store: Path,
    community: Path,
    tmp_path: Path,
    clock: Clock,
    make: Callable[[Path], None],
    match: str,
) -> None:
    make(community)
    _git(community, "add", "-A")
    _git(community, "commit", "-q", "-m", "hostile")
    fresh = GitSource("github", community.as_uri(), cache=tmp_path / "hostile", clock=clock)
    with pytest.raises(ConfigError, match=match):
        _install("demo", None, fresh)
    assert not list(store.iterdir())


def test_a_folder_whose_manifest_is_another_version_is_refused(
    store: Path, community: Path, tmp_path: Path, clock: Clock
) -> None:
    _commit(community, _folder("demo", "1.1.0", body="x") | {
        "plugins/demo/1.1.0/vth-plugin.json": _manifest("demo", "1.0.5")})  # fmt: skip
    fresh = GitSource("github", community.as_uri(), cache=tmp_path / "other", clock=clock)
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

    def stage(self, listing: Listing, version: str, commit: str, into: Path) -> StagedFolder:
        self.staged.append(version)
        (into / "vth-plugin.json").write_text(_manifest(listing.entry.name, version))
        (into / "index.html").write_text(f"<p>{version}</p>\n")
        return StagedFolder(into, commit, f"content-{version}")

    def read_file(self, commit: str, path: str, *, limit: int) -> bytes:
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
    fake = FakeSource({"vth/thing": _fake_entry()}, {})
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
    assert outdated["items"][0]["name"] == "vth/thing"


def test_the_first_source_that_holds_an_item_wins(store: Path) -> None:
    first = FakeSource({}, {})
    second = FakeSource({"vth/thing": _fake_entry()}, {})
    done = js_install_from_catalog(
        "thing", None, notice=_notice, progress=_progress, sources=[first, second]
    )
    assert done["after"]["version"] == "2.0.0"


# ------------------------------------------------------------- versions, outdated, the list


def test_js_versions_lists_the_catalog_against_the_store(
    store: Path, source: GitSource, community: Path
) -> None:
    _install("demo", "1.0.0", source)
    doc = views.js_versions("demo", sources=[source])
    head = _git(community, "rev-parse", "HEAD").stdout.strip()
    assert doc == {
        "name": "vth/demo", "source": "github", "revision": head, "latest": "1.1.0",
        "versions": [
            {"version": "1.1.0", "yanked": False, "installed": False, "current": False},
            {"version": "1.0.0", "yanked": False, "installed": True, "current": True},
        ],
    }  # fmt: skip


def test_js_outdated_finds_an_update_and_what_it_adds(
    store: Path, community: Path, source: GitSource, clock: Clock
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
            "name": "vth/demo", "current": "1.0.0", "latest": "1.2.0", "pinned": False,
            "yanked": False, "update_available": True, "adds_permission": True,
            "adds_host": False,
        }
    ]  # fmt: skip


def test_js_outdated_skips_a_pinned_plugin_and_flags_a_yanked_current(
    store: Path, community: Path, source: GitSource, clock: Clock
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

    return plugin_js_versions.js_pin("demo", None, notice=_notice, progress=_progress)


def test_js_outdated_has_no_latest_for_a_plugin_the_catalog_does_not_hold(
    store: Path, source: GitSource, tmp_path: Path
) -> None:
    other = tmp_path / "mine"
    other.mkdir()
    (other / "vth-plugin.json").write_text(_manifest("mine", "0.1.0"))
    (other / "index.html").write_text("x")
    from vector_trading.services import plugin_js_versions

    plugin_js_versions.js_install(
        "mine", url=None, commit=None, path=str(other), folder=None, dry_run=False,
        notice=_notice, progress=_progress,
    )  # fmt: skip
    [row] = views.js_outdated(sources=[source])["items"]
    assert (row["name"], row["latest"], row["update_available"]) == ("vth/mine", None, False)


def test_js_outdated_marks_a_source_that_could_not_be_read(
    store: Path, community: Path, tmp_path: Path, clock: Clock
) -> None:
    _break_remote(community)
    empty = GitSource("github", community.as_uri(), cache=tmp_path / "none", clock=clock)
    doc = views.js_outdated(sources=[empty], clock=clock)
    assert doc["sources"][0]["status"] == "failed"
    assert doc["sources"][0]["revision"] is None and "unavailable" in doc["sources"][0]["error"]


def test_the_catalog_listing_follows_the_published_schema(store: Path, source: GitSource) -> None:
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
    assert views.catalog_listing("python", sources=[source])["entries"] == []
    with pytest.raises(ConfigError, match="kind must be js or python"):
        views.catalog_listing("ruby", sources=[source])


def test_the_catalog_listing_says_offline(
    store: Path, source: GitSource, community: Path, clock: Clock
) -> None:
    source.catalog()
    _break_remote(community)
    clock.after(FRESH_SECONDS + 1)
    assert views.catalog_listing("js", sources=[source])["reason"] == f"as of {STAMP}, offline"


# ------------------------------------------------------------------ the shipped list


def test_the_default_source_is_data_and_names_one_https_repository() -> None:
    text = registry.DEFAULT_LIST.read_text(encoding="utf-8")
    [entry] = registry.parse_list(text)
    assert entry["id"] == "github"
    assert entry["url"].startswith("https://github.com/") and entry["url"].count("/") == 4
    [one] = registry.default_sources()
    assert (one.id, one.url, one.hosts) == (entry["id"], entry["url"], ("github.com",))


def test_no_code_names_the_repository() -> None:
    root = Path(registry.__file__).parents[2]
    for file in root.rglob("*.py"):
        assert "github.com/EquitySI" not in file.read_text(encoding="utf-8"), file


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
    index = read_index(text, source_id="github", commit="a" * 40)
    assert (index.revision, index.generated_at) == (7, STAMP)
    assert [item.id for item in index.entries] == ["vth/demo", "kimnt93/yahoo"]
    owned = index.entries[1]
    assert owned.entry_dir == "plugins/kimnt93/yahoo"
    assert owned.entry.display == "kimnt93/yahoo"


def test_the_same_name_under_two_owners_is_two_items() -> None:
    text = _index([_owned("alice", "chart"), _owned("bob", "chart")])
    index = read_index(text, source_id="github", commit="a" * 40)
    assert [item.id for item in index.entries] == ["alice/chart", "bob/chart"]
    with pytest.raises(ConfigError, match="repeats"):
        read_index(
            _index([_owned("bob", "chart"), _owned("bob", "chart")]), source_id="g", commit="b" * 40
        )


def test_an_id_that_is_not_owner_slash_name_is_refused_by_the_parser() -> None:
    line = {**_owned("alice", "chart"), "id": "bob/chart"}
    with pytest.raises(ConfigError, match="id must be alice/chart"):
        read_index(_index([line]), source_id="github", commit="a" * 40)
    with pytest.raises(ConfigError, match="reserved"):
        read_index(_index([_owned("admin", "chart")]), source_id="github", commit="a" * 40)
