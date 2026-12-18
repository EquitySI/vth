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

import pytest
from test_plugin_manager import _git, git_home  # noqa: F401
from test_plugin_versions_python import REPO, FakeRaw, _commit, _index
from typer.testing import CliRunner

from vector_trading.cli import runner
from vector_trading.cli.main import app
from vector_trading.errors import ConfigError
from vector_trading.extensions import contracts
from vector_trading.services import plugin_install, plugin_profiles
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


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("extends: binance_spot\nmarket_id: mine\n", "extends is not allowed"),
        ("market_id: mine\nkind: stock\nsettlement_days: 2\n", "kind spot"),
        (f"market_id: binance_spot\n{BODY}", "the id of a built-in profile"),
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
    from vector_trading.services import profiles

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
