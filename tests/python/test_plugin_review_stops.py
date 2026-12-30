"""What the review of a removal says stops working, by name (Spec 41 section 16.1, CCR-41-35):
``stops`` is made from what is installed on this machine, one case for each kind of plugin. A
package is read from its entry points and is never imported: a package that raises when it is
imported is still named, because its removal is the way out. No network.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest
from test_plugin_change_progress_paired import DATASET_ITEM, PREPARE, Clicks, copy_clicks  # noqa: F401
from test_plugin_changes import host_validator
from test_plugin_datasets import DATASET, Vendor, vendor  # noqa: F401
from test_plugin_manager import git_home  # noqa: F401
from test_plugin_profiles import Shelf, shelf  # noqa: F401
from test_plugin_ui_session import APPLY, pair, post

from vector_trading.services import plugin_change_rules, plugin_review_facts
from vector_trading.services.plugin_review_facts import MAX_STOPS, stops_of_removal
from vector_trading.services.settings import Settings, load_settings

PACKAGE = "kimnt93.desk"


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return load_settings({"VT_HOME": str(tmp_path / "vt")}).ensure()


@pytest.fixture
def package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Install a distribution of ``entries`` (group -> names) whose module raises on import."""
    site = tmp_path / "site"
    site.mkdir()
    (site / "kimnt93_desk.py").write_text("raise RuntimeError('imported')\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(site))

    def install(entries: dict[str, list[str]]) -> None:
        info = site / "kimnt93_desk-1.0.0.dist-info"
        info.mkdir()
        meta = f"Metadata-Version: 2.1\nName: {PACKAGE}\nVersion: 1.0.0\n"
        (info / "METADATA").write_text(meta, encoding="utf-8")
        text = "".join(
            f"[{group}]\n" + "".join(f"{name} = kimnt93_desk:Thing\n" for name in names)
            for group, names in entries.items()
        )
        (info / "entry_points.txt").write_text(text, encoding="utf-8")

    return install


@pytest.mark.parametrize(
    ("group", "kind"),
    [
        ("vector_trading.connectors", "connector"),
        ("vector_trading.sources", "source"),
        ("vector_trading.execution", "execution"),
    ],
)
def test_a_package_names_what_its_entry_points_add(
    settings: Settings, package: Any, group: str, kind: str
) -> None:
    package({group: ["okx"], "console_scripts": ["okx-tool"]})
    assert stops_of_removal(settings, kind, PACKAGE) == [{"kind": kind, "name": "okx"}]
    assert "kimnt93_desk" not in sys.modules, "the package is not imported"


def test_a_package_with_a_source_and_a_connector_gives_both_in_order(
    settings: Settings, package: Any
) -> None:
    package(
        {"vector_trading.sources": ["okx", "bybit"], "vector_trading.connectors": ["okx", "okx"]}
    )
    named = [
        {"kind": "connector", "name": "okx"},
        {"kind": "source", "name": "bybit"},
        {"kind": "source", "name": "okx"},
    ]
    assert stops_of_removal(settings, "connector", PACKAGE) == named
    assert stops_of_removal(settings, "python", PACKAGE) == named, "the kind of the change request"


def test_at_most_fifty_are_named(settings: Settings, package: Any) -> None:
    package({"vector_trading.sources": [f"venue{at:03}" for at in range(MAX_STOPS + 9)]})
    named = stops_of_removal(settings, "source", PACKAGE)
    assert MAX_STOPS == 50
    assert [row["name"] for row in named] == [f"venue{at:03}" for at in range(MAX_STOPS)]


@pytest.mark.parametrize("kind", ["js", "page"])
def test_a_page_names_its_tab_by_its_title(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    asked: list[tuple[str, str]] = []

    def manifest(plugin_id: str, version: str) -> dict[str, Any]:
        asked.append((plugin_id, version))
        return {"title": "Yahoo chart"}

    layout = type("Layout", (), {"current": "1.1.0"})()
    monkeypatch.setattr(plugin_change_rules, "installed", lambda _id: layout)
    monkeypatch.setattr(plugin_change_rules, "manifest_at", manifest)
    named = stops_of_removal(settings, kind, "equitysi/yahoo-chart")
    assert named == [{"kind": "tab", "name": "Yahoo chart"}]
    assert asked == [("equitysi/yahoo-chart", "1.1.0")]


def test_a_name_is_cut_and_holds_no_control_character(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The name is the author's text: it is made safe to show, as every other text of a plugin."""
    title = "Bell\x07\x1b[31m " + "x" * 300
    layout = type("Layout", (), {"current": "1.0.0"})()
    monkeypatch.setattr(plugin_change_rules, "installed", lambda _id: layout)
    monkeypatch.setattr(plugin_change_rules, "manifest_at", lambda *_: {"title": title})
    [stop] = stops_of_removal(settings, "js", "kimnt93/bell")
    assert stop["name"].startswith("Bell") and stop["name"].isprintable(), stop
    assert len(stop["name"]) == 200


@pytest.mark.parametrize(
    ("kind", "plugin_id"),
    [
        ("js", "kimnt93/none"),
        ("connector", "kimnt93.none"),
        ("profile", "kimnt93/none"),
        ("dataset", "kimnt93/none"),
        ("another", "kimnt93/none"),
    ],
)
def test_nothing_found_is_an_empty_list(settings: Settings, kind: str, plugin_id: str) -> None:
    assert stops_of_removal(settings, kind, plugin_id) == []


def test_a_record_that_cannot_be_read_stops_no_removal(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(_name: str) -> Any:
        raise OSError("unreadable")

    monkeypatch.setattr(plugin_review_facts, "_installed", broken)
    assert stops_of_removal(settings, "connector", PACKAGE) == []


def test_the_review_of_a_profile_and_of_a_dataset_names_them(
    copy_clicks: Clicks,  # noqa: F811
    vendor: Vendor,  # noqa: F811
) -> None:
    """Through the change API: an install has no ``stops``, a removal has, and the answer is plain
    data that any caller can print."""
    found: dict[str, Any] = {}
    with copy_clicks.client() as ui:
        pair(ui, copy_clicks.terminal)
        for kind, name in (("profile", "equitysi/simple-spot"), ("dataset", DATASET_ITEM)):
            added = post(ui, PREPARE, {"kind": kind, "action": "install", "name": name}).json()
            assert "stops" not in added["review"]
            assert post(ui, APPLY, {"confirm_id": added["confirm_id"]}).status_code == 200
            copy_clicks.jobs.run()
            removal = post(ui, PREPARE, {"kind": kind, "action": "remove", "name": name}).json()
            found[kind] = removal["review"]["stops"]
    assert found == {
        "profile": [{"kind": "market", "name": "my_spot"}],
        "dataset": [{"kind": "dataset", "name": DATASET}],
    }
    contract = host_validator("changeReview")
    stops = contract.schema["$defs"]["changeReview"]["properties"]["stops"]
    assert all(contract.evolve(schema=stops).is_valid(named) for named in found.values())
    assert not contract.evolve(schema=stops).is_valid([{"kind": "another", "name": "x"}])
    settings = copy_clicks.page.shelf.settings
    assert json.dumps(stops_of_removal(settings, "dataset", DATASET_ITEM))
