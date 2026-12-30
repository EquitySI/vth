"""Market profiles from the catalog through the one install front (Spec 37 section 2 as changed by
CCR-37-15, Spec 41 section 17.3): ``vth plugins install|update|remove|pin <id>`` of a ``profile``
item copies one validated ``profile.yaml`` to the profiles folder and nothing else.

The repository is a real ``file://`` git repository in a throwaway ``HOME`` (``GIT_PROTOCOL`` is
``file``) and its ``index.json`` is served by a fake raw host. No network, no code runs.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import moved_profiles
import pytest
from test_plugin_manager import _git, git_home  # noqa: F401
from test_plugin_versions_python import REPO, FakeRaw, _commit, _index
from typer.testing import CliRunner

from vector_trading.cli import runner
from vector_trading.cli.main import app
from vector_trading.errors import ConfigError
from vector_trading.extensions import contracts
from vector_trading.services import plugin_install, plugin_profiles, profiles
from vector_trading.services.plugin_sources import registry
from vector_trading.services.plugin_sources.raw_source import RawSource
from vector_trading.services.settings import Settings, load_settings

BODY = (
    'currency: USDT\ntimezone: UTC\ntrading_sessions: ["00:00-24:00"]\n'
    "trading_days_per_year: 365\nallow_short: false\nlot_size: 0.00001\ntaker_fee_bps: 5.0\n"
)
SPOT = f"market_id: my_spot\nkind: spot\n{BODY}"
ITEM = "equitysi/simple-spot"


@dataclass
class Shelf:
    """A community repository of copy items: ``release`` commits a version folder and publishes
    every released version in ``index.json``."""

    repo: Path
    raw: FakeRaw
    settings: Settings
    lines: dict[tuple[str, str, str], list[str]] = field(default_factory=dict)

    def release(
        self, kind: str, name: str, version: str, files: dict[str, str], owner: str = "equitysi",
        yanked: bool = False,
    ) -> str:  # fmt: skip
        top = contracts.CATALOG_KIND_FOLDER[kind]  # type: ignore[index]
        folder = f"{top}/{owner}/{name}/{version}"
        commit = _commit(self.repo, {f"{folder}/{k}": v for k, v in files.items()})
        self.lines.setdefault((kind, owner, name), []).append(version)
        self._yanked = {**getattr(self, "_yanked", {}), (owner, name, version): yanked}
        self.publish()
        return commit

    def publish(self) -> None:
        plugins: list[dict[str, Any]] = []
        for (kind, owner, name), versions in self.lines.items():
            top = contracts.CATALOG_KIND_FOLDER[kind]  # type: ignore[index]
            rows = [
                {"version": v, "folder": f"{top}/{owner}/{name}/{v}",
                 "yanked": self._yanked[(owner, name, v)]}
                for v in versions
            ]  # fmt: skip
            plugins.append(
                {"owner": owner, "name": name, "title": f"A {kind}", "kind": kind,
                 "latest": versions[-1], "versions": rows}
            )  # fmt: skip
        self.raw.index = _index(plugins, revision=len(self.raw.index) + 1)


@pytest.fixture
def shelf(git_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Shelf:  # noqa: F811
    repo = tmp_path / "community"
    repo.mkdir()
    assert _git(repo, "init", "-q").returncode == 0
    _commit(repo, {"README.md": "community\n"})
    raw = FakeRaw()
    source = RawSource("github", REPO, cache=tmp_path / "cache", http=raw, stage_url=repo.as_uri())
    monkeypatch.setattr(registry, "sources", lambda: (source,))
    monkeypatch.setenv("VT_HOME", str(tmp_path / "home"))
    settings = load_settings({"VT_HOME": str(tmp_path / "home")}).ensure()
    return Shelf(repo, raw, settings)


def _say(_line: str) -> None:
    return None


def _progress(*_args: Any, **_kwargs: Any) -> None:
    return None


def _install(shelf: Shelf, text: str = ITEM, version: str | None = None, **kw: Any) -> Any:
    return plugin_install.install(
        text, version, settings=shelf.settings, notice=kw.pop("notice", _say),
        progress=_progress, **kw,
    )  # fmt: skip


def _files(shelf: Shelf) -> list[str]:
    folder = shelf.settings.profiles_dir
    return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []


# ---------------------------------------------------------------------- install


@pytest.mark.parametrize("text", [ITEM, "simple-spot"])
def test_a_simplest_spot_profile_installs_as_one_file(shelf: Shelf, text: str) -> None:
    commit = shelf.release("profile", "simple-spot", "1.0.0", {"profile.yaml": SPOT})
    requests = shelf.raw.requests
    result = _install(shelf, text)
    assert list(result) == list(contracts.PLUGINS_CHANGE_FIELDS)
    assert (result["action"], result["name"], result["status"]) == ("install", ITEM, "changed")
    assert result["after"] == {"version": "1.0.0", "commit": commit}
    assert result["manifest"] == {"kind": "profile", "market_id": "my_spot", "file": "my_spot.yaml"}
    assert result["restart_required"] is False
    assert _files(shelf) == ["my_spot.yaml"]
    text_now = (shelf.settings.profiles_dir / "my_spot.yaml").read_text()
    assert text_now == f"# installed from {ITEM} 1.0.0 {commit}\n{SPOT}"
    assert shelf.raw.requests - requests <= 1  # the catalog read; the file came through git
    record = plugin_profiles.record_of(ITEM)
    assert record is not None and (record["market_id"], record["pinned"]) == ("my_spot", False)
    assert _install(shelf)["status"] == "unchanged"


def test_a_dry_run_writes_nothing(shelf: Shelf) -> None:
    shelf.release("profile", "simple-spot", "1.0.0", {"profile.yaml": SPOT})
    assert _install(shelf, dry_run=True)["status"] == "dry_run"
    assert _files(shelf) == []
    assert plugin_profiles.record_of(ITEM) is None


def test_the_review_shows_the_path_and_the_bytes_the_install_writes(shelf: Shelf) -> None:
    commit = shelf.release("profile", "simple-spot", "1.0.0", {"profile.yaml": SPOT})
    review = _install(shelf, dry_run=True)["manifest"]
    target = shelf.settings.profiles_dir / "my_spot.yaml"
    assert {k: review[k] for k in ("kind", "market_id", "file", "path")} == {
        "kind": "profile", "market_id": "my_spot", "file": "my_spot.yaml", "path": str(target),
    }  # fmt: skip
    assert review["text"].startswith(f"# installed from {ITEM} 1.0.0 {commit}\n")
    assert not target.exists()
    assert _install(shelf)["status"] == "changed"
    assert Path(review["path"]).read_bytes() == review["text"].encode()


def test_the_review_shows_the_text_of_a_file_with_the_setup_object_under_profile(
    shelf: Shelf,
) -> None:
    """What is written is the setup object alone, so that is what the review shows."""
    setup = f"market_id: my_spot\nkind: spot\n{BODY}# Phí <script>alert(1)</script>\n"
    shelf.release("profile", "simple-spot", "1.0.0", {"profile.yaml": _v1(setup)})
    review = _install(shelf, dry_run=True)["manifest"]
    assert "changelog" not in review["text"] and "market_id: my_spot" in review["text"]
    _install(shelf)
    assert Path(review["path"]).read_bytes() == review["text"].encode()


def test_a_profile_whose_written_text_is_over_the_limit_is_refused(shelf: Shelf) -> None:
    """The review shows the whole file, so it holds at most ``PROFILE_BYTES`` with its comment."""
    room = plugin_profiles.PROFILE_BYTES - len(SPOT) - 3
    shelf.release("profile", "simple-spot", "1.0.0", {"profile.yaml": f"{SPOT}# {'x' * room}\n"})
    for dry_run in (True, False):
        with pytest.raises(ConfigError, match="20000 bytes"):
            _install(shelf, dry_run=dry_run)
    assert _files(shelf) == []


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("extends: binance_spot\nmarket_id: mine\n", "extends is not allowed"),
        ("market_id: mine\nkind: stock\nsettlement_days: 2\n", "kind spot"),
        (f"market_id: binance_spot\n{BODY}", "only the official profile equitysi/binance-spot"),
        (f"market_id: mine\n{BODY}".replace("5.0", "lots"), "does not load"),
        (f"market_id: mine\n{BODY}not_a_field: 1\n", "does not load"),
        ("market_id: [broken\n", "not valid YAML"),
    ],
)
def test_a_profile_that_breaks_a_rule_is_refused_and_writes_nothing(
    shelf: Shelf, text: str, problem: str
) -> None:
    shelf.release("profile", "simple-spot", "1.0.0", {"profile.yaml": text})
    with pytest.raises(ConfigError, match=problem):
        _install(shelf)
    assert _files(shelf) == []
    assert plugin_profiles.record_of(ITEM) is None


def test_a_folder_with_more_than_profile_yaml_is_refused(shelf: Shelf) -> None:
    shelf.release("profile", "simple-spot", "1.0.0", {"profile.yaml": SPOT, "run.py": "x = 1\n"})
    with pytest.raises(ConfigError, match=r"must hold profile\.yaml and nothing else"):
        _install(shelf)
    assert _files(shelf) == []


def test_a_user_file_of_the_same_market_id_is_never_written_over(shelf: Shelf) -> None:
    mine = f"market_id: my_spot\n{BODY}".replace("USDT", "EUR")
    (shelf.settings.profiles_dir / "my_spot.yaml").write_text(mine)
    shelf.release("profile", "simple-spot", "1.0.0", {"profile.yaml": SPOT})
    with pytest.raises(ConfigError, match="which vth did not install from equitysi/simple-spot"):
        _install(shelf)
    assert (shelf.settings.profiles_dir / "my_spot.yaml").read_text() == mine
    assert plugin_profiles.record_of(ITEM) is None


HOSE = "vn_stock_hose"
HOSE_ITEM = "equitysi/vn-stock-hose"


def _hose() -> str:
    """The HOSE profile as a catalog version holds it."""
    return _v1(moved_profiles.text(HOSE))


def _v1(setup: str) -> str:
    text = "".join(f"  {line}\n" if line else "\n" for line in setup.splitlines())
    return (
        f"schema: vth.profile.v1\nprofile:\n{text}description: A profile of the core.\n"
        'changelog:\n  "1.0.0": First release.\nassets: []\n'
    )


def _hash(shelf: Shelf, market_id: str) -> str:
    rows = {row["id"]: row for row in profiles.list_profiles(shelf.settings)}
    return str(rows[market_id]["profile_hash"])


def test_the_official_profile_takes_the_id_of_the_built_in_its_name_says(shelf: Shelf) -> None:
    before = _hash(shelf, "binance_spot")
    setup = (profiles.BUILTIN_DIR / "binance_spot.yaml").read_text()
    shelf.release("profile", "binance-spot", "1.0.0", {"profile.yaml": _v1(setup)})
    assert _install(shelf, "equitysi/binance-spot")["status"] == "changed"
    assert _files(shelf) == ["binance_spot.yaml"]
    won = profiles.profile_files(shelf.settings)["binance_spot"]
    assert won.path == shelf.settings.profiles_dir / "binance_spot.yaml" and won.overrides
    # the same content, so a saved run still matches its profile
    assert _hash(shelf, "binance_spot") == before
    assert _install(shelf, "equitysi/binance-spot")["status"] == "unchanged"
    plugin_install.remove(
        "equitysi/binance-spot", settings=shelf.settings, notice=_say, progress=_progress
    )
    assert profiles.profile_files(shelf.settings)["binance_spot"].builtin


def test_the_official_profile_brings_back_an_id_that_left_the_core(shelf: Shelf) -> None:
    shelf.release("profile", "vn-stock-hose", "1.0.0", {"profile.yaml": _hose()})
    assert _install(shelf, HOSE_ITEM)["status"] == "changed"
    assert _files(shelf) == [f"{HOSE}.yaml"]
    won = profiles.profile_files(shelf.settings)[HOSE]
    assert won.path == shelf.settings.profiles_dir / f"{HOSE}.yaml" and not won.builtin
    # the content the core had, so a saved run still matches its profile
    assert _hash(shelf, HOSE).startswith("b36cbcfa051f01df")
    assert _install(shelf, HOSE_ITEM)["status"] == "unchanged"
    plugin_install.remove(HOSE_ITEM, settings=shelf.settings, notice=_say, progress=_progress)
    assert _files(shelf) == []


@pytest.mark.parametrize(
    ("owner", "name"),
    [("kimnt93", "vn-stock-hose"), ("equitysi", "vn-stock-hnx"), ("equitysi", "hose")],
)
def test_any_other_profile_with_the_id_of_a_built_in_is_refused(
    shelf: Shelf, owner: str, name: str
) -> None:
    shelf.release("profile", name, "1.0.0", {"profile.yaml": _hose()}, owner=owner)
    with pytest.raises(ConfigError, match="belongs to the official profile equitysi/vn-stock-hose"):
        _install(shelf, f"{owner}/{name}")
    assert _files(shelf) == []


@pytest.mark.parametrize(
    "source", [{"kind": "folder"}, {"kind": "git", "url": "https://github.com/equitysi-x/p"}]
)
def test_the_official_name_from_another_place_takes_no_built_in_id(
    shelf: Shelf, source: dict[str, Any]
) -> None:
    with pytest.raises(ConfigError, match="belongs to the official profile equitysi/vn-stock-hose"):
        plugin_profiles.place_profile(
            HOSE_ITEM, "1.0.0", None, _hose(), src=False, source=source,
            settings=shelf.settings, dry_run=False, notice=_say,
        )  # fmt: skip
    assert _files(shelf) == []


@pytest.mark.parametrize("market_id", [HOSE, "my_own_market"], ids=["same-id", "other-id"])
def test_a_persons_own_file_of_a_built_in_id_is_never_written_over(
    shelf: Shelf, market_id: str
) -> None:
    """Also when the file only has the name of the id and holds another market."""
    own = f"# mine\nmarket_id: {market_id}\n{BODY}"
    target = shelf.settings.profiles_dir / f"{HOSE}.yaml"
    target.write_text(own)
    shelf.release("profile", "vn-stock-hose", "1.0.0", {"profile.yaml": _hose()})
    with pytest.raises(ConfigError, match="which vth did not install from equitysi/vn-stock-hose"):
        _install(shelf, HOSE_ITEM)
    assert target.read_text() == own
    assert plugin_profiles.record_of(HOSE_ITEM) is None


def test_a_built_in_profile_of_the_catalog_has_nothing_to_install(shelf: Shelf) -> None:
    shelf.raw.index = _index(
        [{"owner": "equitysi", "name": "vn", "title": "Vietnam", "kind": "profile",
          "latest": "1.0.0", "versions": [{"version": "1.0.0", "built_in": "vn"}]}]
    )  # fmt: skip
    with pytest.raises(ConfigError, match="is built in"):
        _install(shelf, "equitysi/vn")


# ---------------------------------------------------------------------- update, pin and remove


def test_update_pin_and_remove_change_only_the_installed_file(shelf: Shelf) -> None:
    shelf.release("profile", "simple-spot", "1.0.0", {"profile.yaml": SPOT})
    shelf.release(
        "profile", "simple-spot", "1.1.0", {"profile.yaml": SPOT + "maker_fee_bps: 1.0\n"}
    )
    _install(shelf, version="1.0.0")
    other = shelf.settings.profiles_dir / "other.yaml"
    other.write_text(f"market_id: other\n{BODY}")
    pinned = plugin_install.pin(
        ITEM, None, settings=shelf.settings, notice=_say, progress=_progress
    )
    assert (pinned["action"], pinned["status"]) == ("pin", "changed")
    with pytest.raises(ConfigError, match=r"is pinned at 1\.0\.0"):
        plugin_install.update(ITEM, None, settings=shelf.settings, notice=_say, progress=_progress)
    moved = plugin_install.update(
        "simple-spot", "1.1.0", settings=shelf.settings, notice=_say, progress=_progress
    )
    assert (moved["action"], moved["after"]["version"]) == ("update", "1.1.0")
    assert "maker_fee_bps" in (shelf.settings.profiles_dir / "my_spot.yaml").read_text()
    removed = plugin_install.remove(ITEM, settings=shelf.settings, notice=_say, progress=_progress)
    assert (removed["action"], removed["status"], removed["after"]) == ("remove", "changed", None)
    assert _files(shelf) == ["other.yaml"]
    assert plugin_profiles.record_of(ITEM) is None
    with pytest.raises(ConfigError, match="nothing installed is called"):
        plugin_install.remove(ITEM, settings=shelf.settings, notice=_say, progress=_progress)


def test_a_file_changed_after_the_install_is_neither_updated_nor_removed(shelf: Shelf) -> None:
    shelf.release("profile", "simple-spot", "1.0.0", {"profile.yaml": SPOT})
    shelf.release("profile", "simple-spot", "1.1.0", {"profile.yaml": SPOT})
    _install(shelf, version="1.0.0")
    target = shelf.settings.profiles_dir / "my_spot.yaml"
    target.write_text(SPOT + "maker_fee_bps: 9.0\n")
    with pytest.raises(ConfigError, match="was changed after vth installed it"):
        plugin_install.update(ITEM, None, settings=shelf.settings, notice=_say, progress=_progress)
    with pytest.raises(ConfigError, match="was changed after vth installed it"):
        plugin_install.remove(ITEM, settings=shelf.settings, notice=_say, progress=_progress)
    assert target.read_text() == SPOT + "maker_fee_bps: 9.0\n"


def test_a_broken_record_is_no_record(shelf: Shelf) -> None:
    folder = plugin_profiles.records_dir()
    folder.mkdir(parents=True)
    (folder / "my_spot.json").write_text(json.dumps({"schema": "other", "id": ITEM}))
    (folder / "x.json").write_text("{")
    assert plugin_profiles.record_of(ITEM) is None


# ---------------------------------------------------------------------- the commands


@pytest.fixture
def typed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runner, "_typed_local", lambda _names: True)


def test_the_commands_install_validate_list_and_remove_a_profile(shelf: Shelf, typed: None) -> None:
    shelf.release("profile", "simple-spot", "1.0.0", {"profile.yaml": SPOT})
    cli = CliRunner()
    done = cli.invoke(app, ["plugins", "install", ITEM, "--json"])
    assert done.exit_code == 0, done.output
    valid = cli.invoke(app, ["profiles", "validate", "my_spot"])
    assert valid.exit_code == 0, valid.output
    assert valid.output.startswith("Valid.")
    listed = cli.invoke(app, ["profiles", "list"])
    assert listed.exit_code == 0, listed.output
    line = next(row for row in listed.output.splitlines() if row.startswith("my_spot"))
    assert f"community:{ITEM}" in line
    rows = json.loads(cli.invoke(app, ["profiles", "list", "--json"]).stdout)["data"]["items"]
    mine = next(row for row in rows if row["id"] == "my_spot")
    assert (mine["tier"], mine["owner"], mine["plugin"]) == ("official", "equitysi", ITEM)
    builtin = next(row for row in rows if row["id"] == "binance_spot")
    assert (builtin["tier"], builtin["owner"], builtin["plugin"]) == ("official", None, None)
    assert cli.invoke(app, ["plugins", "remove", ITEM, "--json"]).exit_code == 0
    assert _files(shelf) == []


def test_a_profile_from_a_community_owner_is_community(shelf: Shelf) -> None:
    (shelf.settings.profiles_dir / "my_spot.yaml").write_text(SPOT)
    (shelf.settings.profiles_dir / "own_spot.yaml").write_text(SPOT.replace("my_spot", "own_spot"))
    folder = plugin_profiles.records_dir()
    folder.mkdir(parents=True)
    record = {
        "schema": plugin_profiles.RECORD_SCHEMA,
        "id": "kimnt93/my-spot",
        "market_id": "my_spot",
        "file": "my_spot.yaml",
    }
    (folder / "my_spot.json").write_text(json.dumps(record))
    rows = {row["id"]: row for row in profiles.list_profiles(shelf.settings)}
    assert (rows["my_spot"]["tier"], rows["my_spot"]["owner"], rows["my_spot"]["plugin"]) == (
        "community",
        "kimnt93",
        "kimnt93/my-spot",
    )
    assert (rows["own_spot"]["tier"], rows["own_spot"]["owner"]) == ("official", None)


def test_the_front_sends_a_js_item_and_a_package_to_their_own_installers(
    shelf: Shelf, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.services import plugin_packages
    from vector_trading.services.plugin_sources import install as js_install

    calls: list[tuple[str, str]] = []

    def js(plugin: str, version: str | None, **_kw: Any) -> dict[str, Any]:
        calls.append(("js", f"{plugin} {version}"))
        return {"action": "js-install", "name": plugin, "before": None,
                "after": {"version": version}, "status": "changed", "error": None,
                "manifest": None}  # fmt: skip

    def package(found: Any, chosen: Any, **_kw: Any) -> dict[str, Any]:
        calls.append(("package", f"{found.listing.id} {chosen.version}"))
        return {"status": "changed"}

    monkeypatch.setattr(js_install, "js_install_from_catalog", js)
    monkeypatch.setattr(plugin_packages, "install_package", package)
    shelf.release("js", "chart", "1.0.0", {"vth-plugin.json": "{}"})
    shelf.raw.index = shelf.raw.index.replace(
        '"plugins": [',
        '"plugins": [{"owner": "alice", "slug": "ppo", "name": "alice.ppo", '
        '"title": "PPO", "kind": "execution", "folder": "execution/alice.ppo", "latest": "1.0.0", '
        f'"versions": [{{"version": "1.0.0", "commit": "{"a" * 40}"}}]}}, ',
        1,
    )
    result = _install(shelf, "chart")
    assert (result["action"], result["name"], result["after"]) == (
        "install", "equitysi/chart", {"version": "1.0.0"},
    )  # fmt: skip
    assert list(result) == list(contracts.PLUGINS_CHANGE_FIELDS)
    _install(shelf, "alice/ppo")
    assert calls == [("js", "equitysi/chart 1.0.0"), ("package", "alice.ppo 1.0.0")]


# ------------------------------------------------------------------ profile.yaml version 2

#: The setup object of a VN30 futures profile (Spec 07 section 2.6): margin 5.88 %, a price
#: step of 0.1 point and whole-contract lots. No "overnight holding" field: it is not a field.
FUTURE_SETUP = """\
  market_id: vn30_futures
  kind: future
  description: VN30 index futures, VND per contract
  currency: VND
  timezone: Asia/Ho_Chi_Minh
  trading_sessions: ["09:00-11:30", "13:00-14:45"]
  weekmask: "1111100"
  trading_days_per_year: 250
  allow_short: true
  lot_size: 1
  tick_size: 0.1
  contract_multiplier: 100000
  initial_margin_pct: 0.0588
  maintenance_margin_pct: 0.047
  at_expiry: roll
  taker_fee_bps: 0.5
  maker_fee_bps: 0.5
"""
FUTURE = f"""\
schema: vth.profile.v1
profile:
{FUTURE_SETUP}description: |
  # VN30 futures

  Margin **5.88 %** of the contract value, one point is 100,000 VND.

  ![The two sessions](assets/sessions.png)
changelog:
  "1.0.0": First release.
assets:
  - file: assets/sessions.png
    alt: The morning and the afternoon session
"""
FUTURE_ITEM = "equitysi/vn30-futures"


def test_a_version_2_future_profile_installs_its_setup_object_only(shelf: Shelf) -> None:
    commit = shelf.release(
        "profile", "vn30-futures", "1.0.0",
        {"profile.yaml": FUTURE, "assets/sessions.png": "not read by the install"},
    )  # fmt: skip
    result = _install(shelf, FUTURE_ITEM)
    assert result["manifest"] == {
        "kind": "profile", "market_id": "vn30_futures", "file": "vn30_futures.yaml",
    }  # fmt: skip
    written = (shelf.settings.profiles_dir / "vn30_futures.yaml").read_text()
    assert written.startswith(f"# installed from {FUTURE_ITEM} 1.0.0 {commit}\n")
    assert "changelog" not in written and "assets/" not in written and "schema" not in written
    loaded = profiles.validate_yaml(written, shelf.settings)
    assert (loaded["valid"], loaded["kind"]) == (True, "future"), loaded["problems"]
    assert loaded["profile"]["initial_margin_pct"] == 0.0588
    assert loaded["profile"]["contract_multiplier"] == 100000
    assert _install(shelf, FUTURE_ITEM)["status"] == "unchanged"


@pytest.mark.parametrize(
    ("old", "new", "problem"),
    [
        ("  at_expiry: roll\n", "  at_expiry: roll\n  overnight_holding: hold\n", "does not load"),
        ("  at_expiry: roll\n", "", "does not load"),
        ("  initial_margin_pct: 0.0588\n", "  initial_margin_pct: 58.8\n", "does not load"),
        ("  kind: future\n", "  kind: option\n", "profile kind must be one of"),
        ("  kind: future\n", "  kind: future\n  extends: vn_futures_vn30\n", "extends"),
        ("schema: vth.profile.v1\n", "schema: vth.profile.v9\n", "schema must be"),
        ("changelog:\n", "overnight: hold\nchangelog:\n", "unknown key overnight"),
    ],
)
def test_a_version_2_profile_that_breaks_a_rule_is_refused(
    shelf: Shelf, old: str, new: str, problem: str
) -> None:
    assert old in FUTURE
    shelf.release("profile", "vn30-futures", "1.0.0", {"profile.yaml": FUTURE.replace(old, new, 1)})
    with pytest.raises(ConfigError, match=problem):
        _install(shelf, FUTURE_ITEM)
    assert _files(shelf) == []
    assert plugin_profiles.record_of(FUTURE_ITEM) is None


def test_a_version_2_folder_holds_profile_yaml_and_assets_only(shelf: Shelf) -> None:
    shelf.release("profile", "vn30-futures", "1.0.0", {"profile.yaml": FUTURE, "README.txt": "no"})
    with pytest.raises(ConfigError, match=r"must hold profile\.yaml and nothing else"):
        _install(shelf, FUTURE_ITEM)


# ------------------------------------------------------------- profile.yaml, read alone


def _png() -> bytes:
    from test_entry_template import png

    return png(640, 360)


def test_the_profile_file_has_a_markdown_description_a_change_log_and_assets() -> None:
    from vector_trading.extensions.profile_file import check_profile_version, parse_profile_file

    found = parse_profile_file(FUTURE)
    assert (found.market_id, found.kind) == ("vn30_futures", "future")
    assert found.description.startswith("# VN30 futures\n")
    assert found.changelog == {"1.0.0": "First release."}
    assert [(a.file, a.alt) for a in found.assets] == [
        ("assets/sessions.png", "The morning and the afternoon session"),
    ]
    assert "description: VN30 index futures" in found.setup and "changelog" not in found.setup
    files = {"assets/sessions.png": _png()}
    assert check_profile_version(FUTURE, "1.0.0", files).market_id == "vn30_futures"
    with pytest.raises(ConfigError, match=r"no note for 1\.1\.0"):
        check_profile_version(FUTURE, "1.1.0", files)
    with pytest.raises(ConfigError, match=r"named by profile\.yaml but is missing"):
        check_profile_version(FUTURE, "1.0.0", {})
    with pytest.raises(ConfigError, match=r"not named by profile\.yaml"):
        check_profile_version(FUTURE, "1.0.0", {**files, "assets/extra.png": _png()})


@pytest.mark.parametrize(
    ("old", "new", "problem"),
    [
        ("![The two sessions](assets/sessions.png)", "<img src=x>", "HTML"),
        ("![The two sessions](assets/sessions.png)", "![x](https://example.com/a.png)", "image"),
        ("![The two sessions](assets/sessions.png)", "![x](assets/other.png)", "image"),
        ("  - file: assets/sessions.png\n", "  - file: ../sessions.png\n", "assets/"),
        ('  "1.0.0": First release.\n', '  "one": First release.\n', "changelog"),
    ],
)
def test_a_description_shows_markdown_and_its_own_assets_only(
    old: str, new: str, problem: str
) -> None:
    from vector_trading.extensions.profile_file import parse_profile_file

    assert old in FUTURE
    with pytest.raises(ConfigError, match=problem):
        parse_profile_file(FUTURE.replace(old, new, 1))


def test_a_version_1_profile_is_still_the_simplest_spot_one() -> None:
    from vector_trading.extensions.profile_file import parse_profile_file

    found = parse_profile_file(SPOT)
    assert (found.market_id, found.kind, found.setup) == ("my_spot", "spot", SPOT)
    assert found.changelog is None and found.assets == ()
    with pytest.raises(ConfigError, match=r"names schema: vth\.profile\.v1"):
        parse_profile_file(SPOT.replace("kind: spot", "kind: future"))
