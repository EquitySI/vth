"""The five profiles that left the core (FINAL-5514, Spec 07 section 5): a missing one names its
plugin, a person's own file with such an id wins, only the official plugin may bring the id, and the
installed file has the content hash the core's file had.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from moved_profiles import HASHES, put, text
from test_plugin_manager import git_home  # noqa: F401
from test_plugin_profiles import Shelf, _files, _install, _progress, _say, shelf  # noqa: F401

from vector_trading.errors import ConfigError, ProfileValidationError
from vector_trading.services import plugin_install, plugin_profiles, plugin_starter, profiles
from vector_trading.services.settings import Settings, load_settings

MOVED = {
    "binance_perp": "equitysi/binance-perp",
    "vn_futures_vn30": "equitysi/vn-futures-vn30",
    "vn_stock_hose": "equitysi/vn-stock-hose",
    "vn_stock_hnx": "equitysi/vn-stock-hnx",
    "vn_stock_upcom": "equitysi/vn-stock-upcom",
}
IDS = sorted(MOVED)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return load_settings({"VT_HOME": str(tmp_path / "home")}).ensure()


def _sentence(profile_id: str) -> str:
    plugin = MOVED[profile_id]
    return (
        f"The market profile '{profile_id}' is in the plugin '{plugin}'. "
        f"Run: vth plugins install {plugin}"
    )


def _row(settings: Settings, profile_id: str) -> dict[str, Any]:
    return next(row for row in profiles.list_profiles(settings) if row["id"] == profile_id)


# ---------------------------------------------------------------------- the message


def test_a_file_that_extends_a_moved_profile_names_the_plugin_and_itself(
    settings: Settings,
) -> None:
    mine = settings.profiles_dir / "my_hnx.yaml"
    mine.write_text("extends: vn_stock_hnx\nmarket_id: my_hnx\ntaker_fee_bps: 9\n", "utf-8")
    with pytest.raises(ProfileValidationError) as caught:
        profiles.get_profile(settings, "my_hnx")
    assert str(caught.value) == f"{_sentence('vn_stock_hnx')} (my_hnx.yaml extends it)"
    assert caught.value.details["plugin"] == MOVED["vn_stock_hnx"]
    row = _row(settings, "my_hnx")
    assert row["valid"] is False
    assert row["problems"] == [str(caught.value)]

    put(settings.profiles_dir, "vn_stock_hnx")
    loaded = profiles.get_profile(settings, "my_hnx")
    assert (loaded.market_id, loaded.taker_fee_bps, loaded.lot_size) == ("my_hnx", 9.0, 100.0)


def test_a_chain_names_the_file_that_needs_the_profile(settings: Settings) -> None:
    folder = settings.profiles_dir
    (folder / "base.yaml").write_text("extends: binance_perp\nmarket_id: base\n", "utf-8")
    (folder / "top.yaml").write_text("extends: base\nmarket_id: top\n", "utf-8")
    with pytest.raises(ProfileValidationError, match=r"\(base\.yaml extends it\)$"):
        profiles.get_profile(settings, "top")


def test_a_text_that_extends_a_moved_profile_names_its_own_id(settings: Settings) -> None:
    with pytest.raises(ProfileValidationError, match=r"\(the profile 'mine' extends it\)$"):
        profiles.parse_profile("extends: vn_stock_hnx\nmarket_id: mine\n", settings)


@pytest.mark.parametrize("profile_id", IDS)
def test_each_moved_id_names_its_plugin(settings: Settings, profile_id: str) -> None:
    with pytest.raises(ConfigError) as caught:
        profiles.get_profile(settings, profile_id)
    assert str(caught.value) == _sentence(profile_id)
    assert caught.value.details["plugin"] == MOVED[profile_id]


def test_the_table_and_the_list_of_plugins_agree() -> None:
    listed = {
        item: row.plugin
        for row in plugin_starter.rows()
        if row.kind == "profile"
        for item in row.provides
    }
    assert profiles.MOVED_PROFILES == MOVED == listed


def test_the_core_ships_one_profile() -> None:
    assert [p.name for p in profiles.BUILTIN_DIR.glob("*.yaml")] == ["binance_spot.yaml"]


# ---------------------------------------------------------------------- the content


@pytest.mark.parametrize("profile_id", IDS)
def test_the_file_of_the_plugin_has_the_hash_the_core_had(
    settings: Settings, profile_id: str
) -> None:
    put(settings.profiles_dir, profile_id)
    row = _row(settings, profile_id)
    assert row["profile_hash"][:16] == HASHES[profile_id]
    assert (row["valid"], row["builtin"], row["kind"]) == (True, False, "spot")


# ---------------------------------------------------------------------- who may bring the id


@pytest.mark.parametrize("profile_id", IDS)
def test_a_file_a_person_has_under_the_id_still_loads(
    shelf: Shelf,  # noqa: F811
    profile_id: str,
) -> None:
    own = text(profile_id).replace("description: ", "description: mine, ")
    mine = shelf.settings.profiles_dir / "my_file.yaml"
    mine.write_text(own, encoding="utf-8")
    loaded = profiles.get_profile(shelf.settings, profile_id)
    assert loaded.to_dict()["description"].startswith("mine, ")
    item = MOVED[profile_id].partition("/")[2]
    shelf.release("profile", item, "1.0.0", {"profile.yaml": text(profile_id)})
    with pytest.raises(ConfigError, match="which vth did not install from"):
        _install(shelf, MOVED[profile_id])
    assert mine.read_text("utf-8") == own
    assert _files(shelf) == ["my_file.yaml"]


@pytest.mark.parametrize("profile_id", IDS)
def test_the_official_profile_installs_and_updates(
    shelf: Shelf,  # noqa: F811
    profile_id: str,
) -> None:
    item = MOVED[profile_id]
    name = item.partition("/")[2]
    shelf.release("profile", name, "1.0.0", {"profile.yaml": text(profile_id)})
    changed = text(profile_id).replace("description: ", "description: second, ")
    shelf.release("profile", name, "1.1.0", {"profile.yaml": changed})
    assert _install(shelf, item, version="1.0.0")["status"] == "changed"
    assert _files(shelf) == [f"{profile_id}.yaml"]
    assert _row(shelf.settings, profile_id)["profile_hash"][:16] == HASHES[profile_id]

    updated = plugin_install.update(
        item, None, settings=shelf.settings, notice=_say, progress=_progress
    )
    assert (updated["status"], updated["after"]["version"]) == ("changed", "1.1.0")
    now = profiles.get_profile(shelf.settings, profile_id)
    assert now.to_dict()["description"].startswith("second, ")

    plugin_install.remove(item, settings=shelf.settings, notice=_say, progress=_progress)
    with pytest.raises(ConfigError, match=f"vth plugins install {item}"):
        profiles.get_profile(shelf.settings, profile_id)


@pytest.mark.parametrize("profile_id", IDS)
def test_a_plugin_of_another_owner_is_refused_for_each_id(
    shelf: Shelf,  # noqa: F811
    profile_id: str,
) -> None:
    name = MOVED[profile_id].partition("/")[2]
    shelf.release("profile", name, "1.0.0", {"profile.yaml": text(profile_id)}, owner="kimnt93")
    with pytest.raises(ConfigError) as caught:
        _install(shelf, f"kimnt93/{name}")
    assert f"{profile_id} belongs to the official profile {MOVED[profile_id]}" in str(caught.value)
    assert _files(shelf) == []
    assert plugin_profiles.record_of(f"kimnt93/{name}") is None


def test_the_official_name_from_a_local_folder_does_not_take_the_id(
    shelf: Shelf,  # noqa: F811
) -> None:
    with pytest.raises(ConfigError, match="belongs to the official profile equitysi/binance-perp"):
        plugin_profiles.place_profile(
            "equitysi/binance-perp", "1.0.0", None, text("binance_perp"), src=False,
            source={"kind": "folder"}, settings=shelf.settings, dry_run=False, notice=_say,
        )  # fmt: skip
    assert _files(shelf) == []
