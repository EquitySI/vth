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
    _commit,
    _folder,
    _index,
    _install,
    _line,
)
from typer.testing import CliRunner

from vector_trading.cli.main import app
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
