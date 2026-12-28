"""The venue table of Spec 33 section 15 and the ``venues`` array of ``vth connectors list``.

Ten rows in the order of section 15.1, each with its group and its state (section 15.5); a client
labels an account by its row's venue. The array is additive to ``vt.connectors.list.v1``.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner
from venue_double import CLASSES, serve

from vector_trading.cli.main import app
from vector_trading.connectors import registry
from vector_trading.connectors import venues as venues_package
from vector_trading.connectors.models import Environment
from vector_trading.connectors.venues import KNOWN_LIVE, VENUES, install_for, venue_rows

ORDER = ("dnse", "ssi", "alpaca", "ibkr", "binance", "okx", "bybit", "bitget", "gate", "htx")
BUILT = {"dnse", "ssi", "binance", "okx", "bybit"}
KEYS = {
    "venue",
    "name",
    "group",
    "region",
    "sandbox",
    "live",
    "state",
    "capabilities",
    "market_data",
}


def test_the_table_has_the_ten_rows_in_the_order_of_section_15_1() -> None:
    assert tuple(row.venue for row in VENUES) == ORDER
    assert len(set(ORDER)) == 10


def test_every_row_has_its_group_its_state_and_its_connector_ids() -> None:
    groups = {row.venue: row.group for row in VENUES}
    assert groups == {
        "dnse": "stock_brokers",
        "ssi": "stock_brokers",
        "alpaca": "stock_brokers",
        "ibkr": "stock_brokers",
        "binance": "crypto_exchanges",
        "okx": "crypto_exchanges",
        "bybit": "crypto_exchanges",
        "bitget": "crypto_exchanges",
        "gate": "crypto_exchanges",
        "htx": "crypto_exchanges",
    }
    for row in VENUES:
        assert row.state == ("built" if row.venue in BUILT else "planned"), row.venue
        assert row.live == row.venue
        assert row.sandbox in (None, f"{row.venue}-sandbox"), row.venue
    assert {row.venue for row in VENUES if row.sandbox is None} == {"ssi", "htx"}


def test_a_built_venues_live_connector_is_a_known_live_one() -> None:
    for row in VENUES:
        if row.state == "built":
            assert row.live in KNOWN_LIVE, row.venue


def test_the_test_connector_of_a_built_venue_has_a_plugin_and_is_not_in_core() -> None:
    ids = {item["id"] for item in registry.describe_all()}
    for row in VENUES:
        if row.state == "built" and row.sandbox is not None:
            assert row.sandbox not in ids, row.venue
            assert install_for(row.sandbox, Environment.SANDBOX) is not None, row.venue


def test_binances_row_keeps_the_testnet_and_the_demo_connector_belongs_to_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    serve(monkeypatch, *CLASSES.values())
    row = {row.venue: row for row in VENUES}["binance"]
    assert (row.sandbox, row.live) == ("binance-sandbox", "binance")
    listed = {item["id"]: item for item in registry.describe_all()}
    assert {name for name, item in listed.items() if item["venue"] == "binance"} == {
        "binance",
        "binance-demo",
        "binance-sandbox",
    }


def test_capabilities_and_market_data_follow_section_15_2() -> None:
    by_name = {row.venue: row for row in VENUES}
    for row in VENUES:
        assert set(row.capabilities) == {"spot", "perpetual", "margin", "short"}
        assert set(row.capabilities.values()) <= {"yes", "later", "no"}
        assert row.capabilities["spot"] == "yes", row.venue
        assert row.capabilities["margin"] == "later"
        assert row.capabilities["short"] == "later"
    assert {name for name, row in by_name.items() if row.capabilities["perpetual"] == "no"} == {
        "dnse",
        "ssi",
        "alpaca",
        "ibkr",
    }
    assert by_name["dnse"].market_data == {"source": "dnse", "public": True}
    assert by_name["ssi"].market_data == {"source": "vietnam", "public": True}
    assert by_name["alpaca"].market_data == {"source": None, "public": False}
    assert by_name["ibkr"].market_data == {"source": None, "public": False}
    for name in ("binance", "okx", "bybit", "bitget", "gate", "htx"):
        assert by_name[name].market_data == {"source": name, "public": True}


def test_the_rows_match_the_examples_of_section_15_5() -> None:
    rows = {row["venue"]: row for row in venue_rows()}
    assert rows["alpaca"] == {
        "venue": "alpaca",
        "name": "Alpaca Markets",
        "group": "stock_brokers",
        "region": "United States",
        "sandbox": "alpaca-sandbox",
        "live": "alpaca",
        "state": "planned",
        "capabilities": {"spot": "yes", "perpetual": "no", "margin": "later", "short": "later"},
        "market_data": {"source": None, "public": False},
    }
    assert rows["htx"] == {
        "venue": "htx",
        "name": "HTX",
        "group": "crypto_exchanges",
        "region": "global",
        "sandbox": None,
        "live": "htx",
        "state": "planned",
        "capabilities": {"spot": "yes", "perpetual": "later", "margin": "later", "short": "later"},
        "market_data": {"source": "htx", "public": True},
    }


def test_the_table_is_data_that_imports_no_venue_distribution() -> None:
    source = (Path(venues_package.__file__).parent / "table.py").read_text()
    imported = {
        node.module.split(".")[0]
        if isinstance(node, ast.ImportFrom) and node.module
        else alias.name
        for node in ast.walk(ast.parse(source))
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in (node.names if isinstance(node, ast.Import) else [None])
    }
    assert imported <= {"__future__", "dataclasses", "typing"}


def test_venue_rows_are_new_copies_each_call() -> None:
    first = venue_rows()
    first[0]["name"] = "changed"
    first[0]["capabilities"]["spot"] = "no"
    again = venue_rows()
    assert again[0]["name"] == "DNSE"
    assert again[0]["capabilities"]["spot"] == "yes"


def _list(*args: str) -> dict[str, Any]:
    result = CliRunner().invoke(app, ["connectors", "list", *args])
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)


@pytest.fixture
def home(tmp_path: Path) -> Path:
    (tmp_path / "alphas").mkdir()
    return tmp_path


def test_connectors_list_adds_the_venues_array_and_keeps_the_rest(home: Path) -> None:
    document = _list("--json", "--home", str(home))
    assert document["schema"] == "vt.connectors.list.v1"
    data = document["data"]
    assert set(data) == {"connectors", "venues"}
    assert [row["venue"] for row in data["venues"]] == list(ORDER)
    assert all(set(row) == KEYS for row in data["venues"])
    assert data["venues"] == venue_rows()
    assert {"fake", "fake-otp", "binance", "bybit"} <= {item["id"] for item in data["connectors"]}


def test_the_venues_array_holds_no_account_data(home: Path) -> None:
    text = json.dumps(_list("--json", "--home", str(home))["data"]["venues"])
    for word in ("api_key", "secret", "session", "authenticated_at", "max_order_value"):
        assert word not in text


def test_the_text_listing_is_unchanged(home: Path) -> None:
    result = CliRunner().invoke(app, ["connectors", "list", "--home", str(home)])
    assert result.exit_code == 0
    assert result.stdout.splitlines()[0].split()[:2] == ["Id", "Name"]
    assert "stock_brokers" not in result.stdout


# -- the venue list of the account center (``connectors venues``) ------------------------------


def _connector(
    connector_id: str, *, installed: bool = True, module: str = "vector_trading.connectors.x"
) -> dict[str, Any]:
    return {
        "id": connector_id,
        "installed": installed,
        "install": None if installed else KNOWN_LIVE.get(connector_id),
        "fields": [{"name": "api_key"}] if installed else [],
        "auth_steps": [{"id": "credentials"}] if installed else [],
        "halves": [{"module": module}] if installed else [],
    }


def test_readiness_follows_the_package_and_the_accounts() -> None:
    from vector_trading.services.connector_venues import READINESS, venue_list

    rows = [
        _connector("binance"),
        _connector("binance-sandbox"),
        _connector("okx"),
        _connector("okx-sandbox"),
        _connector("bybit", installed=False),
        _connector("bybit-sandbox"),
        _connector("dnse", installed=False),
        _connector("ssi", installed=False),
    ]
    accounts = [{"key": "binance-sandbox:t1"}, {"key": "binance:main"}, {"key": "bybit-sandbox:x"}]
    found = {row["venue"]: row for row in venue_list(rows, accounts)}
    assert list(found) == list(ORDER)
    assert {row["readiness"] for row in found.values()} <= set(READINESS)
    assert (found["binance"]["readiness"], found["binance"]["accounts"]) == ("ready", 2)
    assert found["binance"]["detail"] is None and found["binance"]["package"] is None
    assert found["binance"]["fields"] == [{"name": "api_key"}]
    assert (found["okx"]["readiness"], found["okx"]["accounts"]) == ("needs_setup", 0)
    bybit = found["bybit"]
    assert (bybit["readiness"], bybit["accounts"]) == ("not_installed", 1)
    assert bybit["package"] == "vector-trading-connectors"
    assert bybit["fields"] == [] and bybit["auth_steps"] == []
    assert bybit["sandbox_fields"] == [{"name": "api_key"}]
    for venue in ORDER:
        if venue not in BUILT:
            row = found[venue]
            assert (row["readiness"], row["detail"], row["package"]) == (
                "not_installed",
                "Not built yet.",
                None,
            )
            assert (row["owner"], row["tier"]) == ("equitysi", "official")
    assert all(set(KEYS) <= set(row) for row in found.values())


def test_a_venue_counts_the_accounts_of_every_connector_it_has() -> None:
    """``binance-demo`` is a second test connector of ``binance``, installed or removed since; a
    plugin's connector says its venue in its row."""
    from vector_trading.services.connector_venues import venue_list

    accounts = [{"key": "binance-sandbox:t"}, {"key": "binance-demo:d"}, {"key": "binance-demo:e"}]
    without = {row["venue"]: row for row in venue_list([_connector("binance")], accounts)}
    assert without["binance"]["accounts"] == 3
    assert without["binance"]["readiness"] == "ready"
    assert {row["accounts"] for venue, row in without.items() if venue != "binance"} == {0}

    rows = [_connector("okx"), {**_connector("okx-desk"), "venue": "okx"}]
    found = {row["venue"]: row for row in venue_list(rows, [{"key": "okx-desk:a"}])}
    assert (found["okx"]["accounts"], found["okx"]["readiness"]) == (1, "ready")


class _Dist:
    """An installed distribution that pip built from the git address ``url``."""

    def __init__(self, url: str) -> None:
        self._url = url

    def read_text(self, _name: str) -> str:
        return json.dumps({"url": self._url, "vcs_info": {"vcs": "git", "commit_id": "a" * 40}})


class _Installed:
    """An installed distribution ``name`` whose ``top_level.txt`` names ``top``."""

    def __init__(self, name: str, top: str) -> None:
        self.metadata = {"Name": name}
        self._top = top

    def read_text(self, name: str) -> str | None:
        return self._top if name == "top_level.txt" else None


def _install(site: Path, name: str, files: list[str], *, top_level: str | None = None) -> Path:
    """Write the package ``name`` with ``files`` to ``site``, as an installer leaves it."""
    info = site / f"{name}-1.0.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0\n")
    for file in files:
        (site / file).parent.mkdir(parents=True, exist_ok=True)
        (site / file).write_text("")
    (info / "RECORD").write_text("".join(f"{file},,\n" for file in files))
    if top_level is not None:
        (info / "top_level.txt").write_text(top_level)
    return info


def test_the_packages_of_the_rows_are_those_of_the_full_map() -> None:
    """The lookup of one name answers as ``packages_distributions`` does, for every name that a
    package of this environment installs (BUILD-07)."""
    from importlib import metadata

    from vector_trading.services.connector_venues import _packages_of

    full = {top: names for top, names in metadata.packages_distributions().items() if top}
    full.pop("vector_trading", None)  # core is never looked up
    # A name with a dot never is the first part of a module.
    full = {top: names for top, names in full.items() if "." not in top}
    assert len(full) > 20
    rows = [_connector(f"c{n}", module=f"{top}.live") for n, top in enumerate(full)]
    found = _packages_of(rows)
    # A package that is on the path twice (pip) is named twice by one of the two.
    assert {top: set(names) for top, names in found.items()} == {
        top: set(names) for top, names in full.items()
    }
    assert set(_packages_of([_connector("one", module="yaml.live")])) == {"yaml"}


def test_core_s_connectors_read_no_package(monkeypatch: pytest.MonkeyPatch) -> None:
    """While every loaded connector is core's, no distribution is read: that read was a quarter of
    the start-up of ``connectors list`` (BUILD-07)."""
    from vector_trading.services import connector_venues

    def refuse() -> None:
        raise AssertionError("a package was read")

    monkeypatch.setattr(registry, "_entry_points", list)  # the registry reads only entry points
    monkeypatch.setattr(connector_venues.metadata, "distributions", refuse)
    monkeypatch.setattr(connector_venues.metadata, "packages_distributions", refuse)
    rows = [_connector("fake"), _connector("okx", installed=False)]
    marked = connector_venues.with_owners(iter(rows))
    assert [(row["id"], row["owner"], row["tier"]) for row in marked] == [
        ("fake", "equitysi", "official"),
        ("okx", "equitysi", "official"),
    ]
    assert len(connector_venues.venue_list(rows, [])) == len(ORDER)


def test_an_install_and_a_removal_show_at_the_next_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The owner of a connector is read anew each time, so it is never the one of before a plugin
    was installed or removed (BUILD-07)."""
    import shutil

    from vector_trading.services.connector_venues import with_owners

    monkeypatch.syspath_prepend(str(tmp_path))
    rows = [_connector("mine", module="kim_build07.live")]
    assert with_owners(rows)[0]["owner"] is None
    info = _install(tmp_path, "kimnt93.build07", ["kim_build07/__init__.py", "kim_build07/live.py"])
    row = with_owners(rows)[0]
    assert (row["owner"], row["tier"]) == ("kimnt93", "community")
    shutil.rmtree(info)
    assert with_owners(rows)[0]["owner"] is None


def test_a_name_in_a_package_s_files_is_not_yet_its_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only a top-level module or folder of a package counts, by its files or by its
    ``top_level.txt``, which wins."""
    from vector_trading.services.connector_venues import _packages_of

    monkeypatch.syspath_prepend(str(tmp_path))
    _install(tmp_path, "inner", ["other_b07/kim_build07.py"])
    _install(tmp_path, "single", ["kim_build07.py"])
    _install(tmp_path, "declared", ["kim_build07/a.py"], top_level="else_b07\n")
    rows = [_connector("mine", module="kim_build07")]
    assert _packages_of(rows) == {"kim_build07": ["single"]}


def test_a_connector_s_owner_is_the_owner_of_its_distribution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The mark follows the address the package came from (CCR-41-23); core and a venue that is not
    installed stay official."""
    from vector_trading.services import plugin_manager
    from vector_trading.services.connector_venues import owner_fields

    came_from = {"vector-trading-connectors": _Dist("https://github.com/EquitySI/connectors")}
    monkeypatch.setattr(plugin_manager, "_distribution", came_from.get)

    packages = {
        "kim_okx": ["kimnt93.okx"],
        "vector_trading_connectors": ["vector-trading-connectors"],
    }
    core = owner_fields(_connector("fake", module="vector_trading.connectors.fake"), packages)
    assert core == {"owner": "equitysi", "tier": "official"}
    maintained = owner_fields(
        _connector("okx", module="vector_trading_connectors.okx.live"), packages
    )
    assert maintained == {"owner": "equitysi", "tier": "official"}
    came_from["vector-trading-connectors"] = _Dist("https://github.com/equitysi-x/connectors")
    elsewhere = owner_fields(
        _connector("okx", module="vector_trading_connectors.okx.live"), packages
    )
    assert elsewhere == {"owner": "equitysi", "tier": "community"}
    community = owner_fields(_connector("okx", module="kim_okx.live"), packages)
    assert community == {"owner": "kimnt93", "tier": "community"}
    loose = owner_fields(_connector("mine", module="my_connector_file"), packages)
    assert loose == {"owner": None, "tier": "community"}
    absent = owner_fields(_connector("bybit", installed=False), packages)
    assert absent == {"owner": "equitysi", "tier": "official"}


def test_connectors_venues_lists_every_venue_and_no_account_data(home: Path) -> None:
    result = CliRunner().invoke(app, ["connectors", "venues", "--json", "--home", str(home)])
    assert result.exit_code == 0, result.output
    document = json.loads(result.stdout)
    assert document["schema"] == "vt.connectors.venues.v1"
    rows = document["data"]["venues"]
    assert [row["venue"] for row in rows] == list(ORDER)
    assert all(row["accounts"] == 0 for row in rows)
    for word in ("api_secret_value", "session", "authenticated_at", "max_order_value"):
        assert word not in json.dumps(rows)
    text = CliRunner().invoke(app, ["connectors", "venues", "--home", str(home)]).stdout
    assert text.splitlines()[0].split()[:4] == ["Venue", "Name", "Tier", "Readiness"]


def test_connectors_list_rows_carry_owner_and_tier(home: Path) -> None:
    rows = {row["id"]: row for row in _list("--json", "--home", str(home))["data"]["connectors"]}
    assert (rows["fake"]["owner"], rows["fake"]["tier"]) == ("equitysi", "official")
    assert (rows["binance"]["owner"], rows["binance"]["tier"]) == (
        "equitysi",
        "official",
    )
    assert {row["tier"] for row in rows.values()} <= {"official", "community"}


def test_a_venue_row_names_the_package_of_its_live_connector(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vector_trading.services import connector_venues, plugin_review_facts
    from vector_trading.services.connector_venues import venue_list

    monkeypatch.setattr(registry, "_entry_points", list)
    changed = {"vector-trading-connectors"}
    monkeypatch.setattr(plugin_review_facts, "restart_pending", lambda name: name in changed)
    monkeypatch.setattr(
        connector_venues.metadata,
        "distributions",
        lambda: [
            _Installed("vector-trading-connectors", "vector_trading_connectors"),
            _Installed("kim.okx", "kim"),
        ],
    )
    rows = [
        _connector("binance", module="vector_trading_connectors.binance.live"),
        _connector("okx", module="kim.okx.live"),
        _connector("bybit", installed=False),
        _connector("dnse", module="vector_trading.connectors.dnse"),
    ]
    found = {row["venue"]: row for row in venue_list(rows, [])}
    assert (found["binance"]["plugin"], found["binance"]["restart_pending"]) == (
        "equitysi.connectors",
        True,
    )
    assert (found["okx"]["plugin"], found["okx"]["restart_pending"]) == ("kim.okx", False)
    assert found["bybit"]["plugin"] == "equitysi.connectors", "the package to install"
    assert found["dnse"]["plugin"] is None, "a connector of core is no plugin"
    assert (found["alpaca"]["plugin"], found["alpaca"]["restart_pending"]) == (None, False)


def test_a_venue_row_names_the_missing_plugins_and_what_reads_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vector_trading.connectors import demo_guard
    from vector_trading.services import plugin_starter
    from vector_trading.services.connector_venues import venue_list

    monkeypatch.setattr(plugin_starter, "listed", lambda plugin: plugin == "equitysi/connectors")
    serve(monkeypatch, *(cls for name, cls in CLASSES.items() if name != "dnse-sandbox"))
    rows = registry.describe_all()
    found = {row["venue"]: row for row in venue_list(rows, [])}
    assert found["dnse"]["missing"] == [
        {
            "connector": "dnse", "environment": "LIVE", "plugin": "equitysi/connectors",
            "listed": True,
            "message": "The connector 'dnse' is in the plugin 'equitysi/connectors'. "
            "Run: vth plugins install equitysi/connectors",
        },
        {
            "connector": "dnse-sandbox", "environment": "SANDBOX",
            "plugin": "equitysi/dnse-sandbox", "listed": False,
            "message": "The connector 'dnse-sandbox' is in the plugin 'equitysi/dnse-sandbox', "
            "which is not in the catalog yet.",
        },
    ]  # fmt: skip
    assert [item["connector"] for item in found["binance"]["missing"]] == ["binance"]
    assert found["dnse"]["detail"] == found["dnse"]["missing"][0]["message"]
    assert found["ibkr"]["missing"] == []
    # the packages of the order table may order; one the check refuses is read only
    assert all(row["reads_only"] == [] for row in found.values())
    monkeypatch.setattr(
        demo_guard, "ORDER_ROWS", {k: v for k, v in demo_guard.ORDER_ROWS.items() if k != "okx-sandbox"}
    )  # fmt: skip
    found = {row["venue"]: row for row in venue_list(rows, [])}
    assert (found["okx"]["reads_only"], found["binance"]["reads_only"]) == (["SANDBOX"], [])
