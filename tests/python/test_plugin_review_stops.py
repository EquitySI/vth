"""What the review of a removal says stops working, by name (Spec 41 section 16.1, CCR-41-35):
``stops`` is made from what is installed on this machine, one case for each kind of plugin. A
package is read from its entry points and is never imported: a package that raises when it is
imported is still named, because its removal is the way out. What this home uses of the plugin is
in the same list (CCR-41-36), by name only, and a store that cannot be read is said. No network.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from test_plugin_change_progress_paired import DATASET_ITEM, PREPARE, Clicks, copy_clicks  # noqa: F401
from test_plugin_changes import host_validator
from test_plugin_datasets import DATASET, Vendor, vendor  # noqa: F401
from test_plugin_manager import git_home  # noqa: F401
from test_plugin_profiles import Shelf, shelf  # noqa: F401
from test_plugin_ui_session import APPLY, BASE, pair, post

from vector_trading.connectors.credentials import AccountDocument, FileStore
from vector_trading.connectors.models import Environment
from vector_trading.services import (
    follows,
    plugin_change_rules,
    plugin_datasets,
    plugin_profiles,
    plugin_review_facts,
)
from vector_trading.services.bots import paths
from vector_trading.services.bots.store import BotStore
from vector_trading.services.plugin_sources.removal import (
    MAX_STOPS,
    stops_of_removal,
    uses_of_removal,
)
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
    assert stops_of_removal(settings, "connector", PACKAGE) == [
        {"kind": "unread", "name": "what this plugin adds"},
        {"kind": "unread", "name": "what uses this plugin"},
    ]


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


# ---------------------------------------------------------------------- what uses it (CCR-41-36)


def _account(settings: Settings, connector: str, name: str = "desk") -> Path:
    store = FileStore(settings.home / "connectors")
    at = datetime(2026, 12, 28, tzinfo=UTC)
    secret = {"api_key": "KEY-THAT-STAYS-HERE"}
    store.save(AccountDocument(connector, name, Environment.LIVE, at, at, secret))
    return store.path(connector, name)


def _record(monkeypatch: pytest.MonkeyPatch) -> None:
    """A profile ``tight`` and a dataset ``bars``, as their install records say."""
    monkeypatch.setattr(plugin_profiles, "record_of", lambda _id: {"market_id": "tight"})
    monkeypatch.setattr(plugin_datasets, "record_of", lambda _id: {"dataset_id": "bars"})


def test_the_review_names_the_uses_after_what_the_plugin_adds(
    settings: Settings, package: Any
) -> None:
    package({"vector_trading.connectors": ["okx-desk"]})
    _account(settings, "okx-desk")
    named = stops_of_removal(settings, "connector", PACKAGE)
    assert named == [
        {"kind": "account", "name": "okx-desk:desk"},
        {"kind": "connector", "name": "okx-desk"},
    ]
    assert uses_of_removal(settings, "python", PACKAGE) == named[:1]
    said = json.dumps(named)
    assert "KEY-THAT-STAYS-HERE" not in said and str(settings.home) not in said
    assert "kimnt93_desk" not in sys.modules, "the package is not imported"


def test_what_the_core_serves_too_is_no_use(
    settings: Settings, package: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The core goes on serving the id after the removal."""
    (settings.data_dir / "sim.meta.json").write_text('{"source": "synthetic"}')
    package({"vector_trading.sources": ["synthetic"]})
    assert uses_of_removal(settings, "source", PACKAGE) == []
    monkeypatch.setattr(plugin_profiles, "record_of", lambda _id: {"market_id": "binance_spot"})
    (settings.profiles_dir / "mine.yaml").write_text("market_id: mine\nextends: binance_spot\n")
    assert uses_of_removal(settings, "profile", "equitysi/x") == []


def _broken_account(settings: Settings) -> None:
    _account(settings, "okx-desk").write_bytes(b"broken")


def _broken_names(settings: Settings) -> None:
    _account(settings, "okx-desk")
    (settings.home / "connectors" / "plugins.json").write_text("[]")


def _broken_dataset(settings: Settings) -> None:
    (settings.data_dir / "one.meta.json").write_text("{")


def _broken_follows(settings: Settings) -> None:
    folder = settings.data_dir / follows.FOLDER
    folder.mkdir()
    (folder / "list.json").write_text("{")


def _broken_alpha(settings: Settings) -> None:
    (settings.alphas_dir / "half.py").write_text("def (")


def _broken_profile(settings: Settings) -> None:
    (settings.profiles_dir / "half.yaml").write_text("a: [")


def _broken_strategies(settings: Settings) -> None:
    settings.db_path.write_bytes(b"not a database" * 100)


def _bot(settings: Settings) -> Path:
    BotStore(settings.home, lambda: datetime(2026, 12, 28, tzinfo=UTC)).create("ana", name="Ana")
    return paths.bots_root(settings.home)


def _broken_schedules(settings: Settings) -> None:
    file = paths.schedule_file(_bot(settings), "ana")
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("{")


def _broken_commands(settings: Settings) -> None:
    file = paths.commands_file(_bot(settings), "ana")
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("{")


@pytest.mark.parametrize(
    ("damage", "kind", "what"),
    [
        (_broken_account, "connector", "the accounts"),
        (_broken_names, "connector", "the accounts"),
        (_broken_dataset, "source", "the dataset one"),
        (_broken_follows, "source", "the followed datasets"),
        (_broken_follows, "dataset", "the followed datasets"),
        (_broken_alpha, "profile", "the alpha file half.py"),
        (_broken_profile, "profile", "the market profile half.yaml"),
        (_broken_strategies, "profile", "the saved strategies"),
        (_broken_strategies, "dataset", "the saved strategies"),
        (_broken_schedules, "execution", "the bot ana"),
        (_broken_commands, "profile", "the bot ana"),
    ],
)
def test_a_store_that_cannot_be_read_is_said(
    settings: Settings, package: Any, monkeypatch: pytest.MonkeyPatch, damage: Any, kind: str,
    what: str,
) -> None:  # fmt: skip
    _record(monkeypatch)
    package({f"vector_trading.{group}": ["okx-desk"] for group in
             ("connectors", "sources", "execution")})  # fmt: skip
    plugin_id = PACKAGE if kind in ("connector", "source", "execution") else "kimnt93/x"
    assert uses_of_removal(settings, kind, plugin_id) == []
    damage(settings)
    unread = [i for i in stops_of_removal(settings, kind, plugin_id) if i["kind"] == "unread"]
    assert unread == [{"kind": "unread", "name": what}]


def test_a_database_that_is_locked_is_said(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    _record(monkeypatch)
    real = sqlite3.connect
    with real(settings.db_path) as conn:
        conn.execute("CREATE TABLE strategy_versions (strategy, version, pins_json)")
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **kw: real(*a, **{**kw, "timeout": 0.05}))
    holder = real(settings.db_path, isolation_level=None)
    try:
        holder.execute("BEGIN EXCLUSIVE")
        found = uses_of_removal(settings, "profile", "kimnt93/x")
    finally:
        holder.close()
    assert found == [{"kind": "unread", "name": "the saved strategies"}]


@pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="needs a mode that is obeyed")
@pytest.mark.parametrize(
    ("folder", "kind", "what"),
    [
        ("connectors", "connector", "the accounts"),
        ("bots", "connector", "the bots"),
        ("data_dir", "source", "the datasets"),
        ("alphas_dir", "profile", "the alphas"),
        ("profiles_dir", "profile", "the market profiles"),
    ],
)
def test_a_folder_that_may_not_be_read_is_said(
    settings: Settings, package: Any, monkeypatch: pytest.MonkeyPatch, folder: str, kind: str,
    what: str,
) -> None:  # fmt: skip
    _record(monkeypatch)
    package({"vector_trading.connectors": ["okx-desk"], "vector_trading.sources": ["okx-desk"]})
    named = {"connectors": settings.home / "connectors", "bots": paths.bots_root(settings.home)}
    closed = named.get(folder) or getattr(settings, folder)
    closed.mkdir(parents=True, exist_ok=True)
    closed.chmod(0)
    try:
        found = uses_of_removal(settings, kind, PACKAGE if kind != "profile" else "kimnt93/x")
    finally:
        closed.chmod(0o700)
    assert {"kind": "unread", "name": what} in found


def test_the_limit_of_the_review_never_leaves_out_what_could_not_be_checked(
    settings: Settings, package: Any
) -> None:
    package({"vector_trading.sources": [f"venue{at:03}" for at in range(MAX_STOPS + 9)]})
    for at in range(30):
        (settings.data_dir / f"bad{at:02}.meta.json").write_text("{")
    named = stops_of_removal(settings, "source", PACKAGE)
    unread = [item["name"] for item in named if item["kind"] == "unread"]
    assert len(named) == MAX_STOPS
    assert unread == ["21 more", *(f"the dataset bad{at:02}" for at in range(9))]
    assert len(uses_of_removal(settings, "source", PACKAGE)) == 30, "the terminal shows them all"


#: What the removal of a chat harness stops. The terminal names it; the page, which skips a kind it
#: does not know, learns the words with FINAL-7609, and then this is empty.
NOT_ON_THE_PAGE_YET = {"agent", "chat", "default", "harness"}


def test_the_contract_and_the_page_know_every_kind(copy_clicks: Clicks) -> None:  # noqa: F811
    review = host_validator("changeReview").schema["$defs"]["changeReview"]
    kinds = review["properties"]["stops"]["items"]["properties"]["kind"]["enum"]
    page = Path(__file__).parents[2] / "web" / "src" / "api" / "plugins.ts"
    line = next(row for row in page.read_text(encoding="utf-8").splitlines()
                if row.startswith("export type StoppedKind"))  # fmt: skip
    page_kinds = re.findall(r'"([a-z]+)"', line)
    assert kinds == sorted(kinds) and set(kinds) >= NOT_ON_THE_PAGE_YET
    assert page_kinds == [kind for kind in kinds if kind not in NOT_ON_THE_PAGE_YET]


def test_only_the_paired_page_of_this_computer_reads_the_names(copy_clicks: Clicks) -> None:  # noqa: F811
    """Spec 41 section 16.3 is as it was: a device on the network, and the local page before it is
    paired, are refused before anything is read, and the refusal names nothing."""
    settings = copy_clicks.page.shelf.settings
    removal = {"kind": "profile", "action": "remove", "name": "equitysi/simple-spot"}
    with copy_clicks.client() as ui:
        pair(ui, copy_clicks.terminal)
        added = post(ui, PREPARE, {**removal, "action": "install"}).json()
        assert post(ui, APPLY, {"confirm_id": added["confirm_id"]}).status_code == 200
        copy_clicks.jobs.run()
        (settings.profiles_dir / "mine.yaml").write_text("market_id: tight\nextends: my_spot\n")
        review = post(ui, PREPARE, removal).json()["review"]
        assert review["stops"] == [
            {"kind": "market", "name": "my_spot"},
            {"kind": "profile", "name": "tight"},
        ]
        contract = host_validator("changeReview")
        stops = contract.schema["$defs"]["changeReview"]["properties"]["stops"]
        assert contract.evolve(schema=stops).is_valid(review["stops"])
        cookies = dict(ui.cookies)
    for client, reason in (
        (("192.168.1.20", 50000), "not_local"),
        (("127.0.0.1", 50001), "not_ui_session"),
    ):
        with TestClient(copy_clicks.app, base_url=BASE, client=client) as other:
            if reason == "not_local":  # even with the cookie of the paired page
                other.cookies.update(cookies)
            answer = post(other, PREPARE, removal)
        assert answer.status_code != 200 and answer.json()["reason"] == reason, answer.text
        assert "tight" not in answer.text and "my_spot" not in answer.text
