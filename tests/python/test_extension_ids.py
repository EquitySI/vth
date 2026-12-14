"""The id rules of plugins and packages (``vector_trading/extensions/ids.py``, Spec 41 section 15)."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from vector_trading.errors import ConfigError
from vector_trading.extensions import contracts, ids

REPO = Path(__file__).resolve().parents[2]


# ----------------------------------------------------------------------------- owners


@pytest.mark.parametrize("owner", ["kimnt93", "a-b", "0abc", "a", "a" * 39, "x1-y2-z3"])
def test_a_good_owner_passes(owner: str) -> None:
    assert ids.check_owner(owner) == owner


@pytest.mark.parametrize(
    "owner",
    ["-a", "a-", "a--b", "A_b", "Kimnt93", "a" * 40, "", "js", "a.b", "a/b", "a b", "é"],
)
def test_a_bad_or_reserved_owner_fails(owner: str) -> None:
    with pytest.raises(ConfigError):
        ids.check_owner(owner)


def test_the_maintainer_owner_passes_only_for_a_maintainer() -> None:
    with pytest.raises(ConfigError, match="reserved for the maintainers"):
        ids.check_owner(ids.MAINTAINER_OWNER)
    assert ids.check_owner(ids.MAINTAINER_OWNER, maintainer=True) == ids.MAINTAINER_OWNER


def test_vth_is_reserved_for_everyone() -> None:
    for maintainer in (False, True):
        with pytest.raises(ConfigError, match="reserved"):
            ids.check_owner("vth", maintainer=maintainer)


def test_the_official_owner_is_equitysi_and_vth_is_its_former_name() -> None:
    assert ids.MAINTAINER_OWNER == "equitysi"
    assert ids.FORMER_OWNER == "vth"
    assert {"equitysi", "vth"} <= set(ids.RESERVED_OWNERS)
    with pytest.raises(ConfigError, match="reserved for the maintainers"):
        ids.check_owner("equitysi")
    assert ids.check_owner("equitysi", maintainer=True) == "equitysi"
    for package in ids.LEGACY.values():
        assert package.owner == "equitysi"
    assert ids.LEGACY["vth-data-bybit"].id == "equitysi.bybit"
    assert ids.normalize_js_id("yahoo-chart") == "equitysi/yahoo-chart"
    assert ids.js_parts("yahoo-chart", None) == ("yahoo-chart", "equitysi", "plugins/yahoo-chart")


def test_the_former_official_id_vth_name_reads_as_equitysi_and_nobody_may_use_vth() -> None:
    assert ids.normalize_js_id("vth/yahoo-chart") == "equitysi/yahoo-chart"
    for bad in ("vth/", "vth/../x", "vth/a/b", "vth/X"):
        with pytest.raises(ConfigError):
            ids.normalize_js_id(bad)
    for maintainer in (False, True):
        with pytest.raises(ConfigError, match="reserved"):
            ids.parse_js_id("vth/yahoo-chart", maintainer=maintainer)
        with pytest.raises(ConfigError, match="reserved"):
            ids.js_id("vth", "yahoo-chart", maintainer=maintainer)
        with pytest.raises(ConfigError, match="reserved"):
            ids.python_id("vth", "exec", maintainer=maintainer)


def test_every_other_reserved_owner_fails_even_for_a_maintainer() -> None:
    assert len(ids.RESERVED_OWNERS) == 17
    for owner in ids.RESERVED_OWNERS:
        if owner == ids.MAINTAINER_OWNER:
            continue
        with pytest.raises(ConfigError, match="reserved"):
            ids.check_owner(owner, maintainer=True)


# ----------------------------------------------------------------------------- slugs


@pytest.mark.parametrize("slug", ["ppo", "a", "a1", "vietnam-ssi", "a-1", "a" * 40])
def test_a_good_slug_passes(slug: str) -> None:
    assert ids.check_slug(slug) == slug


@pytest.mark.parametrize("slug", ["1x", "-a", "a-", "a--b", "A", "a_b", "a.b", "", "a" * 41])
def test_a_bad_slug_fails(slug: str) -> None:
    with pytest.raises(ConfigError):
        ids.check_slug(slug)


# ----------------------------------------------------------------------------- ids and paths


def test_the_two_families_build_their_ids() -> None:
    assert ids.python_id("kimnt93", "ppo") == "kimnt93.ppo"
    assert ids.js_id("kimnt93", "yahoo") == "kimnt93/yahoo"
    assert ids.display_id("kimnt93", "ppo") == "kimnt93/ppo"
    maintainer = ids.MAINTAINER_OWNER
    assert ids.python_id(maintainer, "exec", maintainer=True) == f"{maintainer}.exec"
    with pytest.raises(ConfigError):
        ids.python_id(maintainer, "exec")


def test_both_spellings_of_a_python_id_give_the_dot_form() -> None:
    assert ids.parse_python_id("kimnt93.ppo") == ("kimnt93", "ppo")
    assert ids.parse_python_id("kimnt93/ppo") == ("kimnt93", "ppo")
    assert ids.parse_python_id("0abc.vietnam-ssi") == ("0abc", "vietnam-ssi")
    for bad in ("ppo", "kimnt93.1x", "kimnt93.", ".ppo", "js.ppo", "a.b.c", "a/b/c"):
        with pytest.raises(ConfigError):
            ids.parse_python_id(bad)


def test_a_js_id_needs_an_owner_and_a_bare_name_means_the_maintainer_owner() -> None:
    assert ids.parse_js_id("kimnt93/yahoo") == ("kimnt93", "yahoo")
    assert ids.normalize_js_id("kimnt93/yahoo") == "kimnt93/yahoo"
    official = f"{ids.MAINTAINER_OWNER}/yahoo-chart"
    assert ids.normalize_js_id("yahoo-chart") == official
    assert ids.normalize_js_id(official) == official
    for bad in ("kimnt93", "/x", "a/", "a/b/c", "js/x", "A/x", "a/../x", "a/.x"):
        with pytest.raises(ConfigError):
            ids.parse_js_id(bad)
    with pytest.raises(ConfigError):
        ids.normalize_js_id("../x")


def test_the_import_path_turns_hyphens_into_underscores() -> None:
    assert ids.import_path("kimnt93", "ppo") == "vth.community_kimnt93.ppo"
    assert ids.import_path("a-b", "vietnam-ssi") == "vth.community_a_b.vietnam_ssi"
    assert ids.import_path("0abc", "x") == "vth.community_0abc.x"


def test_every_import_path_is_a_python_identifier_path() -> None:
    for owner, slug in (("0abc", "x"), ("a-b", "c-d"), ("kimnt93", "ppo"), ("9", "z9")):
        path = ids.import_path(owner, slug)
        assert all(part.isidentifier() for part in path.split(".")), path


# ----------------------------------------------------------------------------- collisions


def test_two_ids_that_pip_reads_as_one_collide() -> None:
    assert ids.pip_key("my-user.ppo") == ids.pip_key("my.user-ppo") == "my-user-ppo"
    assert ids.find_collisions(["my-user.ppo", "my.user-ppo"]) == [("my-user.ppo", "my.user-ppo")]
    assert ids.find_collisions(["a.b", "a.c", "b.b"]) == []
    assert ids.find_collisions(["A_b.c", "a-b.c"]) == [("A_b.c", "a-b.c")]


# ----------------------------------------------------------------------------- the legacy seven


def test_the_seven_legacy_names_resolve_to_the_maintainer_owner() -> None:
    assert sorted(ids.LEGACY) == [
        "vector-trading-connectors",
        "vector-trading-exec",
        "vth-data-bybit",
        "vth-data-dex",
        "vth-data-hyperliquid",
        "vth-data-okx",
        "vth-data-vietnam-ssi",
    ]
    for name in ids.LEGACY:
        package = ids.legacy_package(name)
        assert package is not None
        assert (package.owner, package.name) == (ids.MAINTAINER_OWNER, name)
        assert package.id == f"{ids.MAINTAINER_OWNER}.{package.slug}"
        assert package.folder.endswith(f"/{package.slug}")
        ids.check_slug(package.slug)
        assert ids.legacy_package(name.replace("-", "_")) is package
    assert ids.LEGACY["vector-trading-connectors"].folder == "broker/connectors"
    assert ids.LEGACY["vector-trading-exec"].folder == "execution/exec"
    assert ids.LEGACY["vth-data-vietnam-ssi"].folder == "data/vietnam-ssi"
    assert ids.legacy_package("kimnt93.ppo") is None


def test_the_legacy_ids_do_not_collide_with_each_other() -> None:
    assert ids.find_collisions([package.name for package in ids.LEGACY.values()]) == []
    assert len({package.id for package in ids.LEGACY.values()}) == 7


# ----------------------------------------------------------------------------- the files


def test_the_catalog_path_is_the_root_index() -> None:
    assert contracts.CATALOG_PATH == "index.json"


def test_the_namespaced_folder_rule_takes_a_dotted_id() -> None:
    import re

    assert re.fullmatch(contracts.NAMESPACED_FOLDER_PATTERN, "execution/kimnt93.ppo")
    assert re.fullmatch(contracts.NAMESPACED_FOLDER_PATTERN, "data/a-b.vietnam-ssi")
    for bad in ("execution/", "execution/.x", "execution/-x", "execution/a/b", "other/x.y"):
        assert not re.fullmatch(contracts.NAMESPACED_FOLDER_PATTERN, bad)


def test_the_module_is_pure() -> None:
    source = (REPO / "vector_trading" / "extensions" / "ids.py").read_text(encoding="utf-8")
    for forbidden in ("import os", "import socket", "import pathlib", "open(", "datetime"):
        assert forbidden not in source


def test_core_ships_no_top_level_vth_package() -> None:
    """``vth`` is an implicit namespace package that community packages share: a ``vth/__init__.py``
    from core would end it (Spec 36 section 4)."""
    maturin = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["tool"][
        "maturin"
    ]
    assert maturin["python-packages"] == ["vector_trading"]
    assert "python-source" not in maturin
    for folder in (REPO, REPO / "vector_trading", REPO / "vector_trading" / "extensions"):
        assert not (folder / "vth").exists(), folder
    assert not [p for p in REPO.glob("*/vth/__init__.py") if ".venv" not in p.parts]
    for pattern in maturin.get("include", []):
        assert not str(pattern).startswith("vth/"), pattern
