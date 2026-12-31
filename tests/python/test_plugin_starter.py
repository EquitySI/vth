"""The starter list, the one message of a missing plugin, and what a home misses (Spec 37 section
14). The core has no connector of a venue; ``without`` takes other ids out of it, as the packages that move
them to plugins do. The homes
are throwaway folders; nothing opens a socket and nothing is installed.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from order_double import no_sockets
from venue_double import CLASSES, serve

from vector_trading.connectors import registry
from vector_trading.connectors.credentials import AccountDocument, FileStore
from vector_trading.connectors.demo_guard import ORDER_ROWS
from vector_trading.connectors.errors import (
    ConnectorConfigError,
    ConnectorEnvironmentUnavailable,
    ConnectorNotFound,
)
from vector_trading.connectors.models import Environment
from vector_trading.errors import ConfigError, ProfileValidationError
from vector_trading.services import follows, plugin_needs, plugin_starter, profiles
from vector_trading.services.bots.commands import CommandRegistry
from vector_trading.services.bots.schedule_store import ScheduleStore
from vector_trading.services.bots.store import BotStore
from vector_trading.services.bots.triggers import TriggerInput
from vector_trading.services.chat import harness_find
from vector_trading.services.chat.harnesses import KNOWN_DRIVERS
from vector_trading.services.execution.algos import BUILTIN_ALGOS, OFFICIAL_PACKAGES, get_algo
from vector_trading.services.execution.errors import ExecutionParam
from vector_trading.services.plugin_review_facts import distribution_of
from vector_trading.services.plugin_sources import lookup
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.sources import MOVED, SOURCES, source_class

NOW = datetime(2026, 12, 28, tzinfo=UTC)
GROUPS = {
    "crypto": [
        "equitysi/binance-demo", "equitysi/okx-sandbox", "equitysi/bybit-sandbox",
        "equitysi/binance-market-data", "equitysi/binance-perp",
    ],
    "vietnam": [
        "equitysi/dnse-sandbox", "equitysi/dnse-market-data", "equitysi/vn-futures-vn30",
        "equitysi/vn-stock-hose", "equitysi/vn-stock-hnx", "equitysi/vn-stock-upcom",
    ],
    "global": ["equitysi/yahoo-market-data", "equitysi/tradingview-market-data"],
    "execution": [
        "equitysi/twap", "equitysi/vwap", "equitysi/best-bid-ask", "equitysi/futures-even",
        "equitysi/thin-market", "equitysi/crypto-around-the-clock",
    ],
    "chat": ["equitysi/claude-code", "equitysi/codex", "equitysi/antigravity"],
}  # fmt: skip
#: The harness, the plugin and the program of each row of the group ``chat``.
HARNESSES = [
    ("claude", "equitysi/claude-code"), ("codex", "equitysi/codex"),
    ("agy", "equitysi/antigravity"), ("devin", "kimnt93/devin"), ("grok", "kimnt93/grok"),
    ("omp", "kimnt93/oh-my-pi"), ("opencode", "kimnt93/opencode"), ("pi", "kimnt93/pi"),
    ("qwen", "kimnt93/qwen-code"),
]  # fmt: skip


def without(
    patch: pytest.MonkeyPatch, tmp_path: Path, *,
    sources: tuple[str, ...] = (), markets: tuple[str, ...] = (), algos: tuple[str, ...] = (),
) -> None:  # fmt: skip
    """The core without these ids, and no plugin of the machine that serves them."""
    patch.setattr(registry, "_entry_points", list)
    patch.setattr(registry, "_REGISTRY", {})
    len(SOURCES)  # read the installed ones first
    for source_id in sources:
        patch.delitem(SOURCES, source_id, raising=False)
    if markets:
        folder = tmp_path / "builtin-profiles"
        shutil.copytree(profiles.BUILTIN_DIR, folder)
        for market in markets:
            (folder / f"{market}.yaml").unlink(missing_ok=True)
        patch.setattr(profiles, "BUILTIN_DIR", folder)
    for name in algos:
        patch.delitem(BUILTIN_ALGOS, name, raising=False)


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch) -> None:
    """No socket, no copy of the catalog and no program of a harness on this machine unless a test
    gives one."""
    no_sockets(monkeypatch)
    monkeypatch.setattr(harness_find, "program_named", lambda _names: False)
    monkeypatch.setattr(lookup, "lines", lambda: ())


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.setenv("VT_HOME", str(tmp_path / "vt"))
    return load_settings({"VT_HOME": str(tmp_path / "vt")}).ensure()


# --------------------------------------------------------------------------- the list


def test_the_groups_hold_the_plugins_of_the_spec_in_order() -> None:
    held = {name: [r.plugin for r in plugin_starter.in_group(name)] for name in GROUPS}
    assert held == GROUPS and tuple(GROUPS) == plugin_starter.GROUPS
    assert [r.plugin for r in plugin_starter.in_group()] == [p for g in GROUPS.values() for p in g]
    with pytest.raises(ConfigError, match="no starter group is called 'stocks'; known: crypto"):
        plugin_starter.in_group("stocks")


def test_the_group_chat_offers_the_programs_of_this_computer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows = [row for row in plugin_starter.rows() if row.group == "chat"]
    assert [(row.provides[0], row.plugin) for row in rows] == HARNESSES
    assert [row.programs for row in rows] == [row.provides for row in rows]
    assert {row.provides[0] for row in rows} == set(KNOWN_DRIVERS)
    assert {row.kind for row in rows} == {"harness"}

    def offered() -> list[str]:
        return [row.plugin for row in plugin_starter.in_group("chat")]

    assert offered() == GROUPS["chat"], "none is found: the official ones"
    monkeypatch.setattr(harness_find, "program_named", lambda names: names in (("pi",), ("codex",)))
    assert offered() == ["equitysi/codex", "kimnt93/pi"]
    listed = {row["plugin"]: row.get("program_found") for row in plugin_starter.group_rows()}
    assert [plugin for plugin, found in listed.items() if found] == offered()
    assert [plugin for plugin, found in listed.items() if found is False] == [
        plugin for _name, plugin in HARNESSES if plugin not in offered()
    ]
    assert listed["equitysi/twap"] is None, "only the group chat says it"


def test_the_connector_rows_name_the_packages_of_the_order_table() -> None:
    table = {
        connector_id: row.package
        for connector_id, row in ORDER_ROWS.items()
        if row.package not in (None, "equitysi.demo-connector")  # the example of the docs
    }
    listed = {
        connector_id: distribution_of(row.plugin.replace("/", "."))
        for row in plugin_starter.rows()
        if row.kind == "connector"
        for connector_id in row.provides
    }
    assert listed == table


def test_the_data_source_rows_are_those_of_moved() -> None:
    listed = {
        source_id: row.plugin
        for row in plugin_starter.rows()
        if row.kind == "dataset"
        for source_id in row.provides
    }
    assert listed == MOVED


def test_the_profile_and_algorithm_rows_name_ids_the_core_had() -> None:
    held = {
        kind: {i for row in plugin_starter.rows() if row.kind == kind for i in row.provides}
        for kind in ("profile", "execution")
    }
    assert held["profile"] == set(profiles.MOVED_PROFILES)
    assert held["execution"] == set(OFFICIAL_PACKAGES)
    for row in plugin_starter.rows():
        if row.kind == "profile":
            assert row.provides == (row.plugin.partition("/")[2].replace("-", "_"),)


def test_the_list_names_no_host_and_no_address() -> None:
    text = plugin_starter.LIST.read_text(encoding="utf-8")
    assert "://" not in text and ".com" not in text and "www" not in text
    for row in plugin_starter.rows():
        assert row.line.endswith(".") and "\n" not in row.line and len(row.line) < 100


# --------------------------------------------------------------------------- the message


def test_a_missing_connector_says_its_plugin(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    without(monkeypatch, tmp_path)
    cases = [
        ("dnse-sandbox", Environment.SANDBOX, "dnse-sandbox", "equitysi/dnse-sandbox"),
        ("binance", Environment.LIVE, "binance", "equitysi/connectors"),
        # an account made before the sandbox connectors
        ("binance", Environment.SANDBOX, "binance-sandbox", "equitysi/binance-demo"),
    ]
    for connector_id, environment, named, plugin in cases:
        with pytest.raises((ConnectorNotFound, ConnectorEnvironmentUnavailable)) as caught:
            registry.resolve(connector_id, environment)
        code, exit_code = caught.value.code, caught.value.exit_code
        error = plugin_starter.connector_error(caught.value)
        assert str(error) == (
            f"The connector '{named}' is in the plugin '{plugin}'. "
            f"Run: vth plugins install {plugin}"
        )
        assert error.details["plugin"] == plugin
        assert (error.code, error.exit_code) == (code, exit_code)


def test_another_connector_error_keeps_its_text(monkeypatch: pytest.MonkeyPatch) -> None:
    serve(monkeypatch, CLASSES["binance-demo"], CLASSES["binance-sandbox"])
    kept: list[Exception] = [
        ConnectorConfigError("the cap is not a number"),
        ConnectorNotFound("nope", ["fake"]),
        # installed, but asked for real money: the plugin would not serve it either
        ConnectorEnvironmentUnavailable("binance-demo", "LIVE", served=["SANDBOX"]),
        ConnectorEnvironmentUnavailable("binance", "SANDBOX", served=["LIVE"]),
        ConfigError("the start is after the end"),
    ]
    for error in kept:
        text, details = str(error), dict(getattr(error, "details", None) or {})
        assert plugin_starter.connector_error(error) is error
        assert str(error) == text and dict(getattr(error, "details", None) or {}) == details


def test_a_missing_source_profile_and_algorithm_say_their_plugin(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, settings: Settings
) -> None:
    without(
        monkeypatch, tmp_path, sources=("binance", "vietnam"), markets=("vn_stock_hose",),
        algos=("twap",),
    )  # fmt: skip
    own = "extends: vn_stock_hose\nmarket_id: mine\n"
    cases: list[tuple[Any, type[Exception], str, str]] = [
        (lambda: source_class("binance"), ConfigError, "data source 'binance'",
         "equitysi/binance-market-data"),
        (lambda: source_class("vietnam"), ConfigError, "data source 'vietnam'",
         "equitysi/vietnam-ssi"),
        (lambda: profiles.find_profile(settings, "vn_stock_hose"), ConfigError,
         "market profile 'vn_stock_hose'", "equitysi/vn-stock-hose"),
        (lambda: profiles.parse_profile(own, settings), ProfileValidationError,
         "market profile 'vn_stock_hose'", "equitysi/vn-stock-hose"),
        (lambda: get_algo("twap"), ExecutionParam, "algorithm 'twap'", "equitysi/twap"),
    ]  # fmt: skip
    for call, kind, what, plugin in cases:
        with pytest.raises(kind) as caught:
            call()
        assert str(caught.value).startswith(
            f"The {what} is in the plugin '{plugin}'. Run: vth plugins install {plugin}"
        )
        assert type(caught.value) is kind
        assert caught.value.details["plugin"] == plugin  # type: ignore[attr-defined]


def test_an_id_no_plugin_serves_keeps_its_refusal(settings: Settings) -> None:
    with pytest.raises(ConfigError, match="unknown data source 'nope'"):
        source_class("nope")
    with pytest.raises(ConfigError, match="profile 'nope' was not found"):
        profiles.find_profile(settings, "nope")
    with pytest.raises(ExecutionParam, match="algorithm 'nope' is not built in or installed"):
        get_algo("nope")
    assert plugin_starter.sentence("connector", "nope") is None


def test_a_plugin_the_catalog_does_not_list_has_no_command(monkeypatch: pytest.MonkeyPatch) -> None:
    from vector_trading.extensions.names import Named

    line = Named("equitysi.connectors", "equitysi", "connectors", "connector", True, None, ())
    monkeypatch.setattr(lookup, "lines", lambda: (line,))
    assert plugin_starter.sentence("connector", "dnse-sandbox") == (
        "The connector 'dnse-sandbox' is in the plugin 'equitysi/dnse-sandbox', which is not in "
        "the catalog yet."
    )
    assert str(plugin_starter.sentence("connector", "okx")).endswith(
        "Run: vth plugins install equitysi/connectors"
    )


# --------------------------------------------------------------------------- what a home misses


def _account(settings: Settings, connector: str, environment: Environment) -> None:
    FileStore(settings.home / "connectors").save(
        AccountDocument(connector, "desk", environment, created_at=NOW, updated_at=NOW, fields={})
    )


def _dataset(settings: Settings, dataset_id: str, *legs: str) -> None:
    """The sidecar of a dataset downloaded from ``legs``, in the oldest shape that is read."""
    parts = [{"source": s, "market": "spot", "symbols": ["A"]} for s in legs]
    meta = {**parts[0], "interval": "1d", **({"legs": parts} if len(parts) > 1 else {})}
    (settings.data_dir / f"{dataset_id}.meta.json").write_text(json.dumps(meta))


def _alpha(settings: Settings, profile: str) -> None:
    (settings.alphas_dir / "pair.py").write_text(
        "from vector_trading import register_alpha\n\n"
        "raise RuntimeError('reading a home runs no alpha')\n\n"
        "@register_alpha(name='pair', targets=[{'id': 'a', 'venue': 'x', 'kind': 'spot',"
        f" 'symbol': 'A', 'profile': '{profile}'}}])\ndef pair(df):\n    return df\n"
    )


def _strategy(settings: Settings, *profile_ids: str) -> None:
    """A strategy with one version for each profile, the last the newest."""
    from vector_trading.services import alpha_sources

    with alpha_sources.connect(settings.db_path) as conn:
        conn.execute("INSERT INTO strategies VALUES ('blend', '2026-12-01T00:00:00Z')")
        for number, profile in enumerate(profile_ids, 1):
            conn.execute(
                "INSERT INTO strategy_versions (strategy, version, created, created_by, note, "
                "fit_run, pins_json) VALUES ('blend', ?, '2026-12-01T00:00:00Z', 't', '', 'r', ?)",
                (number, json.dumps({"profile": {"id": profile, "content": ""}})),
            )
        conn.commit()


def _bot(settings: Settings) -> ScheduleStore:
    BotStore(settings.home, lambda: NOW).create("analyst", name="Analyst")
    return ScheduleStore(settings.home, lambda: NOW)


def _command(settings: Settings, tmp_path: Path, name: str, *args: str) -> None:
    program = tmp_path / "bin" / "vth"
    program.parent.mkdir(exist_ok=True)
    program.write_text("#!/bin/sh\n")
    program.chmod(0o755)
    CommandRegistry(settings.home, lambda: NOW).register(
        "analyst", name, program=str(program), args=args
    )


def _missing(settings: Settings) -> dict[tuple[str, str], tuple[str, ...]]:
    home = plugin_needs.needs(settings)
    assert home.unread == ()
    return {(need.kind, need.id): need.places for need in home.needs}


def test_a_home_that_needs_nothing_misses_nothing(settings: Settings) -> None:
    assert _missing(settings) == {}
    _account(settings, "fake", Environment.SANDBOX)
    _dataset(settings, "sim", "synthetic")
    _alpha(settings, "binance_spot")
    assert _missing(settings) == {} and plugin_needs.needs(settings).rows == ()


def test_the_connectors_of_the_accounts_are_found(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    without(monkeypatch, tmp_path)
    _account(settings, "dnse-sandbox", Environment.SANDBOX)
    serve(monkeypatch, CLASSES["okx-sandbox"])
    _account(settings, "okx-sandbox", Environment.SANDBOX)  # its plugin is installed
    _account(settings, "ssi", Environment.LIVE)
    _account(settings, "binance", Environment.SANDBOX)  # made before the sandbox connectors
    assert _missing(settings) == {
        ("connector", "binance-sandbox"): ("account binance:desk",),
        ("connector", "dnse-sandbox"): ("account dnse-sandbox:desk",),
        ("connector", "ssi"): ("account ssi:desk",),
    }
    assert [row.plugin for row in plugin_needs.needs(settings).rows] == [
        "equitysi/binance-demo", "equitysi/dnse-sandbox", "equitysi/connectors",
    ]  # fmt: skip


def test_the_sources_of_datasets_and_follows_are_found(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    without(monkeypatch, tmp_path, sources=("binance", "okx", "dnse"))
    _dataset(settings, "one", "binance")
    _dataset(settings, "both", "binance", "okx")
    folder = settings.data_dir / follows.FOLDER
    folder.mkdir()
    item = {"dataset": "one", "since": "2026-12-01T00:00:00Z"}
    (folder / "list.json").write_text(json.dumps({"schema": follows.SCHEMA, "items": [item]}))
    assert _missing(settings) == {
        ("dataset", "binance"): ("dataset both", "dataset one", "follow one"),
        ("dataset", "okx"): ("dataset both",),
    }


def test_the_profiles_of_alphas_strategies_and_extends_are_found(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    gone = ("vn_stock_hose", "vn_stock_hnx", "vn_stock_upcom", "binance_perp")
    without(monkeypatch, tmp_path, markets=gone)
    _alpha(settings, "vn_stock_hose")
    _strategy(settings, "vn_stock_upcom", "vn_stock_hnx")  # the first version is no longer used
    (settings.profiles_dir / "mine.yaml").write_text("extends: binance_perp\nmarket_id: mine\n")
    assert _missing(settings) == {
        ("profile", "binance_perp"): ("profile mine.yaml",),
        ("profile", "vn_stock_hnx"): ("strategy blend version 2",),
        ("profile", "vn_stock_hose"): ("alpha pair",),
    }
    with sqlite3.connect(settings.db_path) as conn:  # an account still runs version 1
        conn.execute(
            "INSERT INTO account_assignments (account, action, strategy, version, effective_from,"
            " preview_id, gates_json, by, at) VALUES ('fake:a', 'assign', 'blend', 1, '', '',"
            " '[]', 't', '')"
        )
    assert _missing(settings)["profile", "vn_stock_upcom"] == ("strategy blend version 1",)


def test_the_algorithms_and_downloads_of_schedules_are_found(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    without(monkeypatch, tmp_path, sources=("yahoo", "dnse", "okx"), algos=("twap", "vwap"))
    store = _bot(settings)
    _command(settings, tmp_path, "slice", "exec", "run", "--algo", "twap")
    _command(settings, tmp_path, "bars", "data", "download", "--id", "w", "-s", "yahoo")
    legs = json.dumps([{"source": "okx", "market": "spot-usdt", "symbols": ["A"]}])
    _command(settings, tmp_path, "legs", "data", "download", "--id", "l", "--legs", legs)
    _command(settings, tmp_path, "unused", "exec", "run", "--algo=best-bid-ask")
    for name in ("slice", "bars", "legs"):
        store.add("analyst", name, trigger=TriggerInput(cron="0 1 * * *"), kind="command",
                  command=name)  # fmt: skip
    store.add(
        "analyst", "ask", trigger=TriggerInput(cron="0 2 * * *"), paused=True,
        prompt="Don't wait. Run `vth exec run --algo vwap --dry-run`, then\n"
        "vth data download --id dnse_stock_1d && vth exec status",
    )  # fmt: skip
    assert _missing(settings) == {
        ("dataset", "dnse"): ("schedule analyst/ask",),
        ("dataset", "okx"): ("schedule analyst/legs",),
        ("dataset", "yahoo"): ("schedule analyst/bars",),
        ("execution", "twap"): ("schedule analyst/slice",),
        ("execution", "vwap"): ("schedule analyst/ask",),
    }


def test_an_id_no_row_provides_is_given_with_its_place(settings: Settings) -> None:
    _dataset(settings, "old", "my-vendor")
    home = plugin_needs.needs(settings)
    assert [(n.kind, n.id, n.places, n.plugin) for n in home.unknown] == [
        ("dataset", "my-vendor", ("dataset old",), None)
    ]
    assert home.rows == ()


def test_reading_a_home_writes_nothing_and_says_what_it_cannot_read(settings: Settings) -> None:
    _dataset(settings, "old", "my-vendor")
    (settings.home / "connectors").mkdir(exist_ok=True)
    (settings.home / "connectors" / "fake-desk.enc").write_bytes(b"broken")
    before = sorted((p, p.stat().st_mtime_ns) for p in settings.home.rglob("*"))
    home = plugin_needs.needs(settings)
    assert sorted((p, p.stat().st_mtime_ns) for p in settings.home.rglob("*")) == before
    assert [need.id for need in home.needs] == ["my-vendor"]
    assert len(home.unread) == 1 and home.unread[0].startswith("the accounts of this home cannot")
