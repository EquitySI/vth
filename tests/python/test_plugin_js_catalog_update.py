"""A JS plugin installed from the catalog, after it is installed (Spec 41 section 8.2): the
read-only ``js-outdated`` runs from any terminal, and ``update`` and ``js-update`` (one plugin or
``--all``) take it to the catalog's next version through the stage, the checks and the store of an
install.

Every test reads a real ``file://`` git repository in a throwaway ``HOME``, as
``test_plugin_sources`` does. No network.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import test_plugin_sources as shared
from test_plugin_manager import _git, _repo
from test_plugin_sources import (
    OWNER,
    Clock,
    FakeRaw,
    _commit,
    _folder,
    _index,
    _install,
    _line,
    _notice,
    _progress,
)
from typer.testing import CliRunner

from vector_trading.cli import runner
from vector_trading.cli.main import app
from vector_trading.errors import ConfigError
from vector_trading.services import plugin_js_update
from vector_trading.services.plugin_sources import registry
from vector_trading.services.plugin_sources.raw_source import FRESH_SECONDS, RawSource

DEMO = f"{OWNER}/demo"

# The fixtures of the plugin source tests: a throwaway HOME, the store, the clock and the source.
git_home = shared.git_home
store = shared.store
clock = shared.clock
raw = shared.raw
source = shared.source


def _tree(root: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _current(store: Path, name: str = "demo") -> dict[str, Any]:
    document: dict[str, Any] = json.loads((store / OWNER / name / "current.json").read_text())
    return document


@pytest.fixture
def community(git_home: Path, tmp_path: Path) -> Path:
    """A repository with ``demo`` 1.0.0 and its root ``index.json``."""
    files = {
        **_folder("demo", "1.0.0"),
        "index.json": _index([_line("demo", {"1.0.0": False}, "1.0.0")]),
    }
    repo = _repo(tmp_path / "community", files)
    _git(repo, "config", "uploadpack.allowFilter", "true")
    _git(repo, "config", "uploadpack.allowAnySHA1InWant", "true")
    return repo


@pytest.fixture
def shipped(source: RawSource, monkeypatch: pytest.MonkeyPatch) -> RawSource:
    """The fixture repository as the one shipped source, as the commands read it."""
    monkeypatch.setattr(registry, "sources", lambda: [source])
    return source


def _release(
    community: Path, clock: Clock, version: str, *, before: tuple[str, ...] = (), **kw: Any
) -> None:
    """Publish ``version`` of ``demo`` as the catalog's latest, after the cached copy is stale;
    ``before`` are the versions released between 1.0.0 and it."""
    released = dict.fromkeys(("1.0.0", *before, version), False)
    files = {**_folder("demo", version, **kw)}
    for older in before:
        files.update(_folder("demo", older))
    _commit(community, {**files, "index.json": _index([_line("demo", released, version)], 2)})
    clock.after(FRESH_SECONDS + 1)


# ---------------------------------------------------------------------------- js-outdated


def test_js_outdated_runs_from_any_terminal_and_changes_nothing(
    store: Path, community: Path, shipped: RawSource, clock: Clock
) -> None:
    _install("demo", "1.0.0", shipped)
    _release(community, clock, "1.0.1")
    before = _tree(store)
    result = CliRunner().invoke(app, ["plugins", "js-outdated", "--json"])
    assert result.exit_code == 0, result.output
    [row] = json.loads(result.output)["data"]["items"]
    assert (row["name"], row["current"], row["latest"]) == (DEMO, "1.0.0", "1.0.1")
    assert row["update_available"] is True
    text = CliRunner().invoke(app, ["plugins", "js-outdated"])
    assert text.exit_code == 0, text.output
    assert "1.0.1" in text.output
    assert _tree(store) == before


# ------------------------------------------------------------------- update from the catalog


def _typed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runner, "_typed_local", lambda _args: True)


def _run(*args: str) -> tuple[int, dict[str, Any]]:
    result = CliRunner().invoke(app, ["plugins", *args, "--json"])
    return result.exit_code, json.loads(result.stdout)


@pytest.mark.parametrize("command", [("update", "demo"), ("js-update", "demo")])
def test_update_takes_a_catalog_plugin_to_the_next_version(
    store: Path,
    community: Path,
    shipped: RawSource,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
    command: tuple[str, str],
) -> None:
    _install("demo", "1.0.0", shipped)
    _release(community, clock, "1.0.1")
    _typed(monkeypatch)
    code, doc = _run(*command)
    assert code == 0, doc
    assert (doc["data"]["status"], doc["data"]["after"]["version"]) == ("changed", "1.0.1")
    assert _current(store)["version"] == "1.0.1"
    record = json.loads((store / OWNER / "demo" / "1.0.1" / "install.json").read_text())
    assert (record["source"]["kind"], record["source"]["id"]) == ("catalog", "github")
    assert (store / OWNER / "demo" / "1.0.0" / "index.html").is_file()
    again, doc = _run(*command)
    assert (again, doc["data"]["status"]) == (0, "unchanged")


def test_update_names_a_version_with_version_and_to(
    store: Path, community: Path, shipped: RawSource, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install("demo", "1.0.0", shipped)
    _release(community, clock, "1.0.2", before=("1.0.1",))
    _typed(monkeypatch)
    code, doc = _run("update", "demo", "--version", "1.0.1")
    assert (code, doc["data"]["after"]["version"]) == (0, "1.0.1"), doc
    code, doc = _run("js-update", "demo", "--to", "1.0.0")
    assert (code, doc["data"]["after"]["version"]) == (0, "1.0.0"), doc
    assert _current(store)["version"] == "1.0.0"


def test_js_update_all_reports_each_plugin(
    store: Path,
    community: Path,
    raw: FakeRaw,
    shipped: RawSource,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install("demo", "1.0.0", shipped)
    _commit(community, {**_folder("gone", "1.0.0"), "index.json": _index([
        _line("demo", {"1.0.0": False}, "1.0.0"),
        _line("gone", {"1.0.0": False}, "1.0.0"),
    ], 2)})  # fmt: skip
    clock.after(FRESH_SECONDS + 1)
    _install("gone", "1.0.0", shipped)
    _release(community, clock, "1.0.1")
    _typed(monkeypatch)
    code, doc = _run("js-update", "--all")
    items = {item["name"]: item for item in doc["data"]["items"]}
    assert code == 1, doc
    assert (items[DEMO]["status"], items[DEMO]["after"]["version"]) == ("changed", "1.0.1")
    assert items[DEMO]["error"] is None
    assert "no source holds" in items[f"{OWNER}/gone"]["error"]
    assert _current(store)["version"] == "1.0.1"
    assert _current(store, "gone")["version"] == "1.0.0"


def test_js_update_all_skips_a_pinned_plugin_and_a_catalog_that_cannot_be_read(
    store: Path,
    community: Path,
    raw: FakeRaw,
    shipped: RawSource,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install("demo", "1.0.0", shipped)
    _release(community, clock, "1.0.1")
    _typed(monkeypatch)
    assert _run("pin", "demo")[0] == 0
    code, doc = _run("js-update", "--all")
    assert (code, doc["data"]["items"]) == (0, [])
    assert _run("unpin", "demo")[0] == 0
    raw.down = True
    clock.after(FRESH_SECONDS + 1)
    monkeypatch.setattr(registry, "sources", lambda: [_cold(shipped, community, raw, clock)])
    code, doc = _run("js-update", "--all")
    [item] = doc["data"]["items"]
    assert (code, item["status"]) == (1, "unchanged")
    assert "unavailable" in item["error"]
    assert _current(store)["version"] == "1.0.0"


def _cold(source: RawSource, community: Path, raw: FakeRaw, clock: Clock) -> RawSource:
    """The same repository with no cached catalog: a read that fails has nothing to fall back on."""
    return RawSource(
        "github", source.url, cache=community.parent / "cold", clock=clock, http=raw,
        stage_url=community.as_uri(),
    )  # fmt: skip


def test_an_update_that_adds_a_permission_waits_for_accept_changes(
    store: Path, community: Path, shipped: RawSource, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install("demo", "1.0.0", shipped)
    _release(community, clock, "1.0.1", permissions=("market.read",))
    _typed(monkeypatch)
    code, doc = _run("js-update", "demo")
    assert (code, doc["data"]["status"]) == (2, "needs_accept")
    assert doc["data"]["diff"]["permissions"]["added"] == ["market.read"]
    assert _current(store)["version"] == "1.0.0"
    assert not (store / OWNER / "demo" / "1.0.1").exists()
    code, doc = _run("js-update", "demo", "--accept-changes")
    assert (code, doc["data"]["status"]) == (0, "changed")


@pytest.mark.parametrize(
    ("extra", "match"),
    [
        ({"plugins/demo/1.0.1/run.exe": "MZ"}, "not an allowed"),
        ({"plugins/demo/1.0.1/big.txt": "x" * (5 * 1024 * 1024 + 1)}, "5 MB|MB"),
    ],
)
def test_an_update_takes_the_checks_of_an_install(
    store: Path,
    community: Path,
    shipped: RawSource,
    clock: Clock,
    extra: dict[str, str],
    match: str,
) -> None:
    _install("demo", "1.0.0", shipped)
    line = _line("demo", {"1.0.0": False, "1.0.1": False}, "1.0.1")
    _commit(community, {**_folder("demo", "1.0.1"), **extra, "index.json": _index([line], 2)})
    clock.after(FRESH_SECONDS + 1)
    with pytest.raises(ConfigError, match=match):
        plugin_js_update.js_update(
            DEMO, to=None, accept_changes=False, notice=_notice, progress=_progress,
            sources=[shipped],
        )  # fmt: skip
    assert _current(store)["version"] == "1.0.0"
    assert sorted(p.name for p in (store / OWNER / "demo").iterdir()) == ["1.0.0", "current.json"]


def test_install_update_and_rollback(
    store: Path, community: Path, shipped: RawSource, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    _typed(monkeypatch)
    assert _run("install", "demo", "--version", "1.0.0")[0] == 0
    _release(community, clock, "1.0.1")
    assert _run("update", "demo")[1]["data"]["after"]["version"] == "1.0.1"
    code, doc = _run("js-use", "demo", "1.0.0")
    assert (code, doc["data"]["after"]["version"]) == (0, "1.0.0")
    code, doc = _run("js-update", "demo")
    assert (code, doc["data"]["status"], doc["data"]["after"]["version"]) == (0, "changed", "1.0.1")
    assert _current(store)["version"] == "1.0.1"
