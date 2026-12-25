"""JS plugin version store (Spec 41 section 8.2): ``<name>/<version>/`` with ``current.json``,
``js-install`` over versions, ``js-update``, ``js-use``, ``js-pin``, ``js-unpin`` and ``js-prune``,
the legacy flat layout, and the ``stage`` seam of the installer.

Installs read local folders (``--path``) and, for the update from a repository, the real ``git`` of
the machine on a ``file://`` repository in a throwaway ``HOME``.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

import pytest
from test_plugin_manager import _git, _head, _repo, git_home  # noqa: F401

from vector_trading.errors import ConfigError
from vector_trading.services import (
    js_plugins,
    plugin_js_store,
    plugin_js_update,
    plugin_js_versions,
)

NAME = "demo"
#: The full id: an install from an address or a folder takes no bare name.
ID = f"equitysi/{NAME}"
#: The same page from an address that is not EquitySI's, which gives no ``equitysi`` name.
MINE = f"kimnt93/{NAME}"
KEEP = "The symbols you chart, to the stream."


def _write(
    folder: Path,
    version: str,
    *,
    permissions: tuple[str, ...] = (),
    connect: tuple[str, ...] = (),
    name: str = NAME,
    extra: dict[str, str] | None = None,
) -> Path:
    """The files of a plugin at ``version`` in ``folder`` (replacing what was there)."""
    folder.mkdir(parents=True, exist_ok=True)
    manifest = {
        "schema": "vth.plugin.v1", "name": name, "title": "Demo", "version": version,
        "entry": "index.html", "icon": "chart", "host_api": 1,
        "permissions": list(permissions), "connect": list(connect), "sends": KEEP,
    }  # fmt: skip
    (folder / "vth-plugin.json").write_text(json.dumps(manifest))
    (folder / "index.html").write_text(f"<p>{version}</p>\n")
    for rel, text in (extra or {}).items():
        (folder / rel).write_text(text)
    return folder


def _dir(root: Path, name: str = NAME) -> Path:
    """The folder of a plugin of the store; the one join of the tests."""
    return js_plugins.plugin_folder(root, name)


def _ver(root: Path, version: str, name: str = NAME) -> Path:
    return js_plugins.version_folder(_dir(root, name), version)


def _flat(root: Path) -> Path:
    """The folder of the layout before the owner folders, which only a legacy test makes."""
    return root / NAME


def _notice(_message: str) -> None:
    return None


def _progress(*_args: Any, **_kwargs: Any) -> None:
    return None


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    where = tmp_path / "home"
    where.mkdir()
    monkeypatch.setenv("HOME", str(where))
    monkeypatch.delenv("VT_BOT_ID", raising=False)
    store = tmp_path / "plugins-js"
    store.mkdir()
    monkeypatch.setenv(js_plugins.PLUGINS_DIR_ENV, str(store))
    return where


@pytest.fixture
def git(git_home: Path, monkeypatch: pytest.MonkeyPatch) -> Path:  # noqa: F811
    """A throwaway ``HOME`` and git configuration that reads ``file://`` repositories, with the
    plugin store in a folder of its own."""
    monkeypatch.setenv(js_plugins.PLUGINS_DIR_ENV, str(git_home.parent / "plugins-js"))
    (git_home.parent / "plugins-js").mkdir(exist_ok=True)
    # ``file://`` repositories pass the https-only rule of a typed URL for these tests only
    monkeypatch.setattr(plugin_js_versions, "_check_url", lambda url: url)
    monkeypatch.setattr(plugin_js_update, "_check_url", lambda url: url)
    return git_home


@pytest.fixture
def root(home: Path) -> Path:
    return js_plugins.plugins_root()


def _install(path: Path, name: str = ID, **extra: Any) -> dict[str, Any]:
    return plugin_js_versions.js_install(
        name, url=None, commit=None, path=str(path), folder=None, dry_run=False,
        notice=_notice, progress=_progress, **extra,
    )  # fmt: skip


def _update(name: str | None = NAME, **kwargs: Any) -> dict[str, Any]:
    return plugin_js_update.js_update(
        name, to=kwargs.pop("to", None), accept_changes=kwargs.pop("accept_changes", False),
        notice=_notice, progress=_progress,
    )  # fmt: skip


def _current(root: Path, name: str = NAME) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((_dir(root, name) / "current.json").read_text())
    return data


def _versions(root: Path, name: str = NAME) -> list[str]:
    return sorted(p.name for p in _dir(root, name).iterdir() if p.is_dir() and p.name[0].isdigit())


def _row(name: str = NAME) -> dict[str, Any]:
    (row,) = [p for p in plugin_js_store.js_list()["installed"] if p["manifest"]["name"] == name]
    return row


def _legacy(root: Path, tmp_path: Path, directory: str = "folder", version: str = "1.0.0") -> Path:
    """A plugin as the install of before the version store left it: ``<name>/<dir>/`` and
    ``<name>/install.json``."""
    _write(_flat(root) / directory, version, permissions=("market.read",))
    record = {
        "name": NAME, "source": {"kind": "folder", "path": str(tmp_path / "src")},
        "checks": {"files": 2, "bytes": 10, "limit_bytes": 5242880, "types_allowed": True,
                   "symlinks": 0, "submodules": 0},
        "installed_at": "2026-01-02T03:04:05Z", "dir": directory,
    }  # fmt: skip
    (_flat(root) / "install.json").write_text(json.dumps(record))
    return _flat(root) / directory


# ---------------------------------------------------------------------- the version store


def test_an_install_lands_in_its_version_folder_and_current_json_names_it(
    root: Path, tmp_path: Path
) -> None:
    done = _install(_write(tmp_path / "src", "1.0.0"))
    assert done["status"] == "changed"
    assert done["after"] == {"version": "1.0.0", "commit": None}
    assert (_ver(root, "1.0.0") / "index.html").read_text() == "<p>1.0.0</p>\n"
    current = _current(root)
    assert (current["version"], current["pinned"]) == ("1.0.0", False)
    record = json.loads((_ver(root, "1.0.0") / "install.json").read_text())
    assert record["source"] == {"kind": "folder", "path": str(tmp_path / "src")}
    assert record["commit"] is None
    assert not [p for p in (_dir(root)).iterdir() if p.name.startswith(".")]
    assert js_plugins.find(root, NAME).version_dir == "1.0.0"


def test_a_second_version_becomes_current_and_the_first_stays(root: Path, tmp_path: Path) -> None:
    _install(_write(tmp_path / "a", "1.0.0"))
    done = _install(_write(tmp_path / "b", "1.1.0"))
    assert done["before"]["version"] == "1.0.0"
    assert done["after"]["version"] == "1.1.0"
    assert _versions(root) == ["1.0.0", "1.1.0"]
    assert _current(root)["version"] == "1.1.0"
    row = _row()
    assert row["current"] == "1.1.0"
    assert row["pinned"] is False
    assert [v["version"] for v in row["versions"]] == ["1.1.0", "1.0.0"]
    assert set(row["versions"][0]) == {"version", "commit", "installed_at"}


def test_the_items_of_js_list_keep_their_fields(root: Path, tmp_path: Path) -> None:
    from vector_trading.extensions import contracts

    _install(_write(tmp_path / "a", "1.0.0"))
    (item,) = plugin_js_store.js_list()["items"]
    assert list(item) == list(contracts.JS_LIST_ITEM_FIELDS)
    assert (item["version"], item["status"], item["commit"]) == ("1.0.0", "ok", None)
    assert item["source"] == {"kind": "folder", "path": str(tmp_path / "a")}


def test_a_path_install_of_the_same_version_replaces_its_files(root: Path, tmp_path: Path) -> None:
    src = _write(tmp_path / "a", "1.0.0")
    _install(src)
    (src / "index.html").write_text("<p>edited</p>\n")
    done = _install(src)
    assert done["status"] == "changed"
    assert (_ver(root, "1.0.0") / "index.html").read_text() == "<p>edited</p>\n"
    assert _versions(root) == ["1.0.0"]


def test_a_version_number_is_not_reused_for_another_commit(git: Path, tmp_path: Path) -> None:
    root = js_plugins.plugins_root()
    repo = _repo(tmp_path / "repo", {f"{NAME}/{n}": t for n, t in _files("1.0.0").items()})
    first = _head(repo)
    git = repo.as_uri()
    plugin_js_versions.js_install(
        MINE, url=git, commit=first, path=None, folder=NAME, dry_run=False,
        notice=_notice, progress=_progress,
    )  # fmt: skip
    (repo / NAME / "index.html").write_text("<p>changed</p>\n")
    _git(repo, "commit", "-qam", "same version, other file")
    second = _head(repo)
    with pytest.raises(ConfigError, match="bump the version"):
        plugin_js_versions.js_install(
            MINE, url=git, commit=second, path=None, folder=NAME, dry_run=False,
            notice=_notice, progress=_progress,
        )  # fmt: skip
    assert (_ver(root, "1.0.0", MINE) / "index.html").read_text() == "<p>1.0.0</p>\n"
    assert json.loads((_ver(root, "1.0.0", MINE) / "install.json").read_text())["commit"] == first
    assert not [p for p in (_dir(root, MINE)).iterdir() if p.name.startswith(".")]


def test_a_path_install_does_not_replace_a_version_that_came_from_a_commit(
    git: Path, tmp_path: Path
) -> None:
    repo = _repo(tmp_path / "repo", {f"{NAME}/{n}": t for n, t in _files("1.0.0").items()})
    plugin_js_versions.js_install(
        MINE, url=repo.as_uri(), commit=_head(repo), path=None, folder=NAME, dry_run=False,
        notice=_notice, progress=_progress,
    )  # fmt: skip
    with pytest.raises(ConfigError, match="bump the version"):
        _install(_write(tmp_path / "mine", "1.0.0"), MINE)


def test_the_same_commit_again_is_unchanged(git: Path, tmp_path: Path) -> None:
    root = js_plugins.plugins_root()
    repo = _repo(tmp_path / "repo", {f"{NAME}/{n}": t for n, t in _files("1.0.0").items()})
    args: dict[str, Any] = {
        "url": repo.as_uri(), "commit": _head(repo), "path": None, "folder": NAME,
        "dry_run": False, "notice": _notice, "progress": _progress,
    }  # fmt: skip
    assert plugin_js_versions.js_install(MINE, **args)["status"] == "changed"
    done = plugin_js_versions.js_install(MINE, **args)
    assert done["status"] == "unchanged"
    assert _versions(root, MINE) == ["1.0.0"]


def test_a_version_with_build_metadata_or_a_reserved_file_is_refused(
    root: Path, tmp_path: Path
) -> None:
    with pytest.raises(ConfigError, match="version"):
        _install(_write(tmp_path / "a", "1.0.0+build5"))
    with pytest.raises(ConfigError, match=r"install\.json"):
        _install(_write(tmp_path / "b", "1.0.0", extra={"install.json": "{}"}))
    assert not (_dir(root)).exists()


def test_a_failed_install_leaves_no_folder_and_no_stage(root: Path, tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        _install(_write(tmp_path / "a", "1.0.0", extra={"run.py": "x"}))
    assert not (_dir(root)).exists()
    _install(_write(tmp_path / "ok", "1.0.0"))
    with pytest.raises(ConfigError):
        _install(_write(tmp_path / "b", "1.1.0", extra={"run.py": "x"}))
    assert sorted(p.name for p in (_dir(root)).iterdir()) == ["1.0.0", "current.json"]


# ---------------------------------------------------------------------- the legacy layout


def test_a_legacy_install_is_still_listed_and_served(root: Path, tmp_path: Path) -> None:
    _legacy(root, tmp_path, "a" * 40)
    row = _row()
    assert (row["status"], row["commit"], row["current"], row["pinned"]) == (
        "ok", "a" * 40, "a" * 40, False,
    )  # fmt: skip
    assert row["source"] == {"kind": "path", "path": str(tmp_path / "src")}
    assert row["installed_at"] == "2026-01-02T03:04:05Z"
    assert js_plugins.find(root, NAME).version_dir == "a" * 40
    assert not (_flat(root) / "current.json").exists()


def test_the_first_install_over_a_legacy_one_adopts_it_as_a_version(
    root: Path, tmp_path: Path
) -> None:
    _legacy(root, tmp_path, "folder")
    _install(_write(tmp_path / "new", "1.1.0"))
    assert _versions(root) == ["1.0.0", "1.1.0"]
    assert not (_dir(root) / "folder").exists()
    assert not (_dir(root) / "install.json").exists()
    assert _current(root)["version"] == "1.1.0"
    old = json.loads((_ver(root, "1.0.0") / "install.json").read_text())
    assert old["installed_at"] == "2026-01-02T03:04:05Z"
    plugin_js_versions.js_use(NAME, "1.0.0", notice=_notice, progress=_progress)
    assert js_plugins.find(root, NAME).manifest.version == "1.0.0"


@pytest.mark.parametrize("change", ["use", "pin", "update"])
def test_use_pin_and_update_write_current_json_for_a_legacy_install(
    root: Path, tmp_path: Path, change: str
) -> None:
    src = _write(tmp_path / "src", "1.0.0", permissions=("market.read",))
    _legacy(root, tmp_path, "folder")
    if change == "use":
        plugin_js_versions.js_use(NAME, "1.0.0", notice=_notice, progress=_progress)
    elif change == "pin":
        plugin_js_versions.js_pin(NAME, None, notice=_notice, progress=_progress)
    else:
        _write(src, "1.0.1", permissions=("market.read",))
        _update()
    assert _current(root)["version"] == ("1.0.1" if change == "update" else "1.0.0")
    assert _row()["status"] == "ok"


def test_a_legacy_install_with_an_unusable_manifest_stays_where_it_is(
    root: Path, tmp_path: Path
) -> None:
    folder = _legacy(root, tmp_path, "folder")
    (folder / "vth-plugin.json").write_text("{")
    _install(_write(tmp_path / "new", "1.1.0"))
    assert _current(root)["version"] == "1.1.0"
    assert _versions(root) == ["1.1.0"]
    assert _row()["status"] == "ok"


def test_the_commit_and_folder_segments_of_a_url_still_reach_the_current_version(
    root: Path, tmp_path: Path
) -> None:
    _install(_write(tmp_path / "a", "1.0.0"))
    assert js_plugins.find(root, NAME, "folder").version_dir == "1.0.0"
    assert js_plugins.find(root, NAME, "1.0.0").version_dir == "1.0.0"
    with pytest.raises(js_plugins.NotFound):
        js_plugins.find(root, NAME, "9.9.9")
    with pytest.raises(js_plugins.NotFound):
        js_plugins.find(root, NAME, "b" * 40)


def test_install_json_in_a_version_folder_is_never_served(root: Path, tmp_path: Path) -> None:
    _install(_write(tmp_path / "a", "1.0.0"))
    plugin = js_plugins.find(root, NAME)
    with pytest.raises(js_plugins.NotFound):
        js_plugins.read_file(plugin, "install.json")
    assert js_plugins.read_file(plugin, "index.html")[1].startswith("text/html")


# ---------------------------------------------------------------------- owners and the flat layout


def test_two_owners_of_one_name_have_their_own_folders(root: Path, tmp_path: Path) -> None:
    _install(_write(tmp_path / "a", "1.0.0"))
    other = _write(tmp_path / "b", "2.0.0")
    done = plugin_js_versions.js_install(
        "kimnt93/demo", url=None, commit=None, path=str(other), folder=None, dry_run=False,
        notice=_notice, progress=_progress,
    )  # fmt: skip
    assert done["name"] == "kimnt93/demo"
    assert (root / "equitysi" / "demo" / "1.0.0").is_dir()
    assert (root / "kimnt93" / "demo" / "2.0.0").is_dir()
    assert [p["plugin_id"] for p in plugin_js_store.js_list()["installed"]] == [
        "equitysi/demo", "kimnt93/demo",
    ]  # fmt: skip
    assert js_plugins.find(root, "demo").manifest.version == "1.0.0"
    assert js_plugins.find(root, "equitysi/demo").manifest.version == "1.0.0"
    assert js_plugins.find(root, "kimnt93/demo").manifest.version == "2.0.0"
    stored = json.loads((_ver(root, "2.0.0", "kimnt93/demo") / "install.json").read_text())
    assert stored["owner"] == "kimnt93"


def test_each_owner_keeps_its_own_versions_and_pin(root: Path, tmp_path: Path) -> None:
    mine = _write(tmp_path / "a", "1.0.0")
    theirs = _write(tmp_path / "b", "1.0.0")
    _install(mine)
    plugin_js_versions.js_install(
        "kimnt93/demo", url=None, commit=None, path=str(theirs), folder=None, dry_run=False,
        notice=_notice, progress=_progress,
    )  # fmt: skip
    plugin_js_versions.js_pin("kimnt93/demo", None, notice=_notice, progress=_progress)
    assert _current(root, "kimnt93/demo")["pinned"] is True
    assert _current(root)["pinned"] is False
    _write(mine, "1.1.0")
    _write(theirs, "1.1.0")
    done = plugin_js_update.js_update(
        None, to=None, accept_changes=False, notice=_notice, progress=_progress
    )
    assert [(d["name"], d["status"]) for d in done["items"]] == [("equitysi/demo", "changed")]
    assert _current(root, "kimnt93/demo")["version"] == "1.0.0"


@pytest.mark.parametrize(
    "bad", ["../x", "a/b/c", "Owner/x", "/x", "x/", "o/X", "o wner/x", "x/..", "", "a" * 40 + "/x"]
)
def test_a_plugin_id_must_be_owner_and_name(root: Path, tmp_path: Path, bad: str) -> None:
    src = _write(tmp_path / "a", "1.0.0")
    with pytest.raises(ConfigError, match="plugin id"):
        plugin_js_versions.js_install(
            bad, url=None, commit=None, path=str(src), folder=None, dry_run=False,
            notice=_notice, progress=_progress,
        )  # fmt: skip
    with pytest.raises(ConfigError, match="plugin id"):
        plugin_js_versions.js_use(bad, "1.0.0", notice=_notice, progress=_progress)
    assert list(root.iterdir()) == []


def test_the_manifest_name_must_be_the_name_of_the_id(root: Path, tmp_path: Path) -> None:
    src = _write(tmp_path / "a", "1.0.0")
    with pytest.raises(ConfigError, match="demo"):
        plugin_js_versions.js_install(
            "kimnt93/other", url=None, commit=None, path=str(src), folder=None, dry_run=False,
            notice=_notice, progress=_progress,
        )  # fmt: skip
    assert not (root / "kimnt93").exists()


def test_a_flat_install_of_versions_is_read_before_and_moved_to_equitysi_after_js_use(
    root: Path,
) -> None:
    """The layout before the owner folders: ``plugins-js/<name>/<version>/``."""
    for version in ("1.0.0", "1.1.0"):
        _write(_flat(root) / version, version)
    assert js_plugins.plugin_layouts(root) == [("equitysi/demo", _flat(root))]
    assert js_plugins.find(root, "demo", "1.0.0").manifest.version == "1.0.0"
    assert js_plugins.find(root, "equitysi/demo", "1.1.0").manifest.version == "1.1.0"
    assert _row()["plugin_id"] == "equitysi/demo"
    assert _flat(root).is_dir()
    done = plugin_js_versions.js_use("demo", "1.0.0", notice=_notice, progress=_progress)
    assert done["status"] == "changed"
    assert not _flat(root).exists()
    assert sorted(p.name for p in (root / "equitysi" / "demo").iterdir()) == [
        "1.0.0", "1.1.0", "current.json",
    ]  # fmt: skip
    assert js_plugins.find(root, "demo").manifest.version == "1.0.0"
    assert [p["plugin_id"] for p in plugin_js_store.js_list()["installed"]] == ["equitysi/demo"]


@pytest.mark.parametrize("change", ["pin", "install", "update"])
def test_every_first_change_moves_a_flat_install_under_equitysi(
    root: Path, tmp_path: Path, change: str
) -> None:
    src = _write(tmp_path / "src", "1.0.0")
    _legacy(root, tmp_path, "folder")
    if change == "pin":
        plugin_js_versions.js_pin("demo", None, notice=_notice, progress=_progress)
    elif change == "install":
        _install(src)
    else:
        _write(src, "1.0.1", permissions=("market.read",))
        _update()
    assert not _flat(root).exists()
    assert (root / "equitysi" / "demo" / "current.json").is_file()
    assert _row()["status"] == "ok"


def test_a_flat_plugin_named_like_an_owner_is_moved_first_and_blocks_others_until_then(
    root: Path, tmp_path: Path
) -> None:
    """A plugin of the old layout that is called ``equitysi`` is an old plugin, not the owner
    folder; one called ``vth`` is an old plugin, not the folder of the former owner."""
    for name in ("equitysi", "vth"):
        _write(root / name / "folder", "1.0.0", name=name)
        (root / name / "install.json").write_text(
            json.dumps({"name": name, "source": {"kind": "folder", "path": "/x"}, "dir": "folder"})
        )
    assert js_plugins.plugin_layouts(root) == [
        ("equitysi/equitysi", root / "equitysi"), ("equitysi/vth", root / "vth"),
    ]  # fmt: skip
    _write(_flat(root) / "folder", "1.0.0")
    with pytest.raises(ConfigError, match="owner folder"):
        plugin_js_versions.js_pin("demo", None, notice=_notice, progress=_progress)
    assert _flat(root).is_dir()
    plugin_js_versions.js_pin("equitysi", None, notice=_notice, progress=_progress)
    assert (root / "equitysi" / "equitysi" / "current.json").is_file()
    plugin_js_versions.js_pin("demo", None, notice=_notice, progress=_progress)
    assert (root / "equitysi" / "demo" / "current.json").is_file()
    plugin_js_versions.js_pin("vth/vth", None, notice=_notice, progress=_progress)
    assert (root / "equitysi" / "vth" / "current.json").is_file()
    assert not (root / "vth").exists()


def _former(root: Path, *versions: str) -> Path:
    """A plugin of the store written before the official owner was ``equitysi``:
    ``plugins-js/vth/demo/<version>/`` with ``current.json`` naming the last one."""
    folder = root / "vth" / NAME
    for version in versions:
        _write(folder / version, version)
    (folder / "current.json").write_text(
        json.dumps(
            {"version": versions[-1], "pinned": False, "installed_at": "2026-01-01T00:00:00Z"}
        )
    )
    return folder


def test_the_folder_of_the_former_owner_vth_is_read_as_equitysi_and_moved_by_js_use(
    root: Path,
) -> None:
    former = _former(root, "1.0.0", "1.1.0")
    assert js_plugins.plugin_layouts(root) == [("equitysi/demo", former)]
    assert js_plugins.plugin_folder(root, "demo") == former
    assert js_plugins.plugin_folder(root, "vth/demo") == former
    assert js_plugins.canonical_id("vth/demo") == "equitysi/demo"
    assert js_plugins.find(root, "demo").manifest.version == "1.1.0"
    assert js_plugins.find(root, "equitysi/demo", "1.0.0").manifest.version == "1.0.0"
    assert [p["plugin_id"] for p in plugin_js_store.js_list()["installed"]] == ["equitysi/demo"]
    done = plugin_js_versions.js_use("vth/demo", "1.0.0", notice=_notice, progress=_progress)
    assert (done["name"], done["status"]) == ("equitysi/demo", "changed")
    assert not former.exists()
    assert sorted(p.name for p in (root / "equitysi" / NAME).iterdir()) == [
        "1.0.0", "1.1.0", "current.json",
    ]  # fmt: skip
    assert js_plugins.plugin_layouts(root) == [("equitysi/demo", root / "equitysi" / NAME)]
    assert js_plugins.find(root, "demo").manifest.version == "1.0.0"


@pytest.mark.parametrize("change", ["pin", "install", "remove"])
def test_every_first_change_moves_the_former_owner_folder_under_equitysi(
    root: Path, tmp_path: Path, change: str
) -> None:
    _former(root, "1.0.0")
    if change == "pin":
        plugin_js_versions.js_pin("demo", None, notice=_notice, progress=_progress)
    elif change == "install":
        _install(_write(tmp_path / "src", "1.2.0"))
    else:
        plugin_js_versions.js_remove("demo", notice=_notice, progress=_progress)
        assert not (root / "vth" / NAME).exists()
        assert plugin_js_store.js_list()["installed"] == []
        return
    assert not (root / "vth" / NAME).exists()
    assert (root / "equitysi" / NAME / "current.json").is_file()
    assert _row()["status"] == "ok"


def test_an_equitysi_folder_wins_over_the_former_owner_folder(root: Path, tmp_path: Path) -> None:
    _former(root, "1.0.0")
    (root / "equitysi").mkdir()
    _write(root / "equitysi" / NAME / "2.0.0", "2.0.0")
    assert js_plugins.plugin_layouts(root) == [("equitysi/demo", root / "equitysi" / NAME)]
    assert js_plugins.find(root, "vth/demo").manifest.version == "2.0.0"


def test_the_store_joins_an_owner_a_name_and_a_version_in_one_place(root: Path) -> None:
    assert js_plugins.plugin_folder(root, "demo") == root / "equitysi" / "demo"
    assert js_plugins.plugin_folder(root, "a/demo") == root / "a" / "demo"
    folder = js_plugins.plugin_folder(root, "a/demo")
    assert js_plugins.version_folder(folder, "1.0.0") == folder / "1.0.0"
    assert js_plugins.canonical_id("demo") == "equitysi/demo"
    assert js_plugins.split_id("a/demo") == ("a", "demo")


# ---------------------------------------------------------------------- use, pin, unpin


def test_use_switches_the_current_version_and_nothing_else(root: Path, tmp_path: Path) -> None:
    _install(_write(tmp_path / "a", "1.0.0"))
    _install(_write(tmp_path / "b", "1.1.0"))
    done = plugin_js_versions.js_use(NAME, "1.0.0", notice=_notice, progress=_progress)
    assert (done["status"], done["before"]["version"], done["after"]["version"]) == (
        "changed", "1.1.0", "1.0.0",
    )  # fmt: skip
    assert done["action"] == "js-use"
    assert _versions(root) == ["1.0.0", "1.1.0"]
    assert js_plugins.find(root, NAME).manifest.version == "1.0.0"
    again = plugin_js_versions.js_use(NAME, "1.0.0", notice=_notice, progress=_progress)
    assert again["status"] == "unchanged"


@pytest.mark.parametrize("version", ["9.9.9", "../1.0.0", "1.0", "latest", "", "1.0.0/../x"])
def test_use_refuses_a_version_that_is_not_installed(
    root: Path, tmp_path: Path, version: str
) -> None:
    _install(_write(tmp_path / "a", "1.0.0"))
    with pytest.raises(ConfigError):
        plugin_js_versions.js_use(NAME, version, notice=_notice, progress=_progress)
    assert _current(root)["version"] == "1.0.0"


def test_use_refuses_a_plugin_that_is_not_installed_and_a_broken_version(
    root: Path, tmp_path: Path
) -> None:
    with pytest.raises(ConfigError, match="not installed"):
        plugin_js_versions.js_use(NAME, "1.0.0", notice=_notice, progress=_progress)
    _install(_write(tmp_path / "a", "1.0.0"))
    _install(_write(tmp_path / "b", "1.1.0"))
    (_ver(root, "1.0.0") / "vth-plugin.json").write_text("{")
    with pytest.raises(ConfigError, match=r"1\.0\.0"):
        plugin_js_versions.js_use(NAME, "1.0.0", notice=_notice, progress=_progress)
    assert _current(root)["version"] == "1.1.0"


def test_pin_records_the_pin_and_unpin_removes_it(root: Path, tmp_path: Path) -> None:
    _install(_write(tmp_path / "a", "1.0.0"))
    _install(_write(tmp_path / "b", "1.1.0"))
    plugin_js_versions.js_use(NAME, "1.0.0", notice=_notice, progress=_progress)
    done = plugin_js_versions.js_pin(NAME, None, notice=_notice, progress=_progress)
    assert (done["status"], done["action"], done["after"]["version"]) == (
        "changed", "js-pin", "1.0.0",
    )  # fmt: skip
    assert _current(root)["pinned"] is True
    assert (_row()["current"], _row()["pinned"]) == ("1.0.0", True)
    assert plugin_js_versions.js_pin(NAME, None, notice=_notice, progress=_progress)["status"] == (
        "unchanged"
    )
    done = plugin_js_versions.js_unpin(NAME, notice=_notice, progress=_progress)
    assert (done["status"], done["action"]) == ("changed", "js-unpin")
    assert _current(root)["pinned"] is False
    assert plugin_js_versions.js_unpin(NAME, notice=_notice, progress=_progress)["status"] == (
        "unchanged"
    )


def test_pin_with_a_version_uses_it_and_pins_it(root: Path, tmp_path: Path) -> None:
    _install(_write(tmp_path / "a", "1.0.0"))
    _install(_write(tmp_path / "b", "1.1.0"))
    done = plugin_js_versions.js_pin(NAME, "1.0.0", notice=_notice, progress=_progress)
    assert (done["before"]["version"], done["after"]["version"]) == ("1.1.0", "1.0.0")
    assert _current(root) == {**_current(root), "version": "1.0.0", "pinned": True}
    with pytest.raises(ConfigError):
        plugin_js_versions.js_pin(NAME, "7.7.7", notice=_notice, progress=_progress)


def test_a_pin_survives_use_and_install(root: Path, tmp_path: Path) -> None:
    _install(_write(tmp_path / "a", "1.0.0"))
    plugin_js_versions.js_pin(NAME, None, notice=_notice, progress=_progress)
    _install(_write(tmp_path / "b", "1.1.0"))
    assert _current(root) == {**_current(root), "version": "1.1.0", "pinned": True}


# ---------------------------------------------------------------------- update


def test_an_update_re_reads_the_source_and_keeps_the_old_version(
    root: Path, tmp_path: Path
) -> None:
    src = _write(tmp_path / "src", "1.0.0", connect=("wss://a.test",))
    _install(src)
    _write(src, "1.1.0", connect=("wss://a.test",))
    done = _update()
    assert (done["status"], done["action"]) == ("changed", "js-update")
    assert (done["before"]["version"], done["after"]["version"]) == ("1.0.0", "1.1.0")
    assert done["diff"]["permissions"] == {"added": [], "removed": []}
    assert _versions(root) == ["1.0.0", "1.1.0"]
    assert _current(root)["version"] == "1.1.0"
    assert _update()["status"] == "unchanged"


def test_an_update_that_adds_a_permission_needs_accept_and_changes_nothing(
    root: Path, tmp_path: Path
) -> None:
    src = _write(tmp_path / "src", "1.0.0")
    _install(src)
    _write(src, "1.1.0", permissions=("market.read",))
    done = _update()
    assert done["status"] == "needs_accept"
    assert done["after"]["version"] == "1.1.0"
    assert done["diff"]["permissions"] == {"added": ["market.read"], "removed": []}
    assert _current(root)["version"] == "1.0.0"
    assert _versions(root) == ["1.0.0"]
    assert not [p for p in (_dir(root)).iterdir() if p.name.startswith(".")]
    done = _update(accept_changes=True)
    assert done["status"] == "changed"
    assert _current(root)["version"] == "1.1.0"


def test_an_update_that_adds_a_connect_origin_needs_accept(root: Path, tmp_path: Path) -> None:
    src = _write(tmp_path / "src", "1.0.0", connect=("wss://a.test",))
    _install(src)
    _write(src, "1.1.0", connect=("wss://a.test", "wss://b.test"))
    done = _update()
    assert done["status"] == "needs_accept"
    assert done["diff"]["connect"] == {"added": ["wss://b.test"], "removed": []}


def test_an_update_that_removes_or_only_changes_text_needs_no_accept(
    root: Path, tmp_path: Path
) -> None:
    src = _write(tmp_path / "src", "1.0.0", permissions=("market.read",), connect=("wss://a.test",))
    _install(src)
    _write(src, "1.1.0")
    done = _update()
    assert done["status"] == "changed"
    assert done["diff"]["permissions"]["removed"] == ["market.read"]
    assert done["diff"]["connect"]["removed"] == ["wss://a.test"]


def test_updating_a_pinned_plugin_is_refused_unless_to_is_given(root: Path, tmp_path: Path) -> None:
    src = _write(tmp_path / "src", "1.0.0")
    _install(src)
    plugin_js_versions.js_pin(NAME, None, notice=_notice, progress=_progress)
    _write(src, "1.1.0")
    with pytest.raises(ConfigError, match="pinned"):
        _update()
    assert _current(root)["version"] == "1.0.0"
    done = _update(to="1.1.0")
    assert done["status"] == "changed"
    assert _current(root) == {**_current(root), "version": "1.1.0", "pinned": True}


def test_to_must_be_what_the_source_holds(root: Path, tmp_path: Path) -> None:
    src = _write(tmp_path / "src", "1.0.0")
    _install(src)
    _write(src, "1.1.0")
    with pytest.raises(ConfigError, match=r"1\.2\.0"):
        _update(to="1.2.0")
    with pytest.raises(ConfigError):
        _update(to="not-a-version")
    assert _current(root)["version"] == "1.0.0"


def test_an_update_to_an_older_version_is_refused_unless_it_is_named(
    root: Path, tmp_path: Path
) -> None:
    src = _write(tmp_path / "src", "1.1.0")
    _install(src)
    _write(src, "1.0.0")
    with pytest.raises(ConfigError, match="older"):
        _update()
    assert _update(to="1.0.0")["status"] == "changed"


def test_an_update_to_a_version_that_is_installed_but_not_current_switches(
    root: Path, tmp_path: Path
) -> None:
    src = _write(tmp_path / "src", "1.0.0")
    _install(src)
    _write(src, "1.1.0")
    _update()
    plugin_js_versions.js_use(NAME, "1.0.0", notice=_notice, progress=_progress)
    done = _update()
    assert done["status"] == "changed"
    assert _current(root)["version"] == "1.1.0"


def test_update_of_a_plugin_that_is_not_installed_or_of_an_unknown_source_is_refused(
    root: Path, tmp_path: Path
) -> None:
    with pytest.raises(ConfigError, match="not installed"):
        _update()
    _install(_write(tmp_path / "a", "1.0.0"))
    record = _ver(root, "1.0.0") / "install.json"
    stored = json.loads(record.read_text())
    stored["source"] = {"kind": "mystery", "id": "github", "url": "https://x.test/o/r"}
    record.write_text(json.dumps(stored))
    with pytest.raises(ConfigError, match="mystery source"):
        _update()


def test_update_from_a_git_source_follows_its_head(git: Path, tmp_path: Path) -> None:
    root = js_plugins.plugins_root()
    repo = _repo(tmp_path / "repo", {f"{NAME}/{n}": t for n, t in _files("1.0.0").items()})
    plugin_js_versions.js_install(
        MINE, url=repo.as_uri(), commit=None, path=None, folder=NAME, dry_run=False,
        notice=_notice, progress=_progress,
    )  # fmt: skip
    assert _update(MINE)["status"] == "unchanged"
    for rel, text in _files("1.2.0").items():
        (repo / NAME / rel).write_text(text)
    _git(repo, "commit", "-qam", "1.2.0")
    done = _update(MINE)
    assert (done["status"], done["after"]["version"], done["after"]["commit"]) == (
        "changed", "1.2.0", _head(repo),
    )  # fmt: skip
    assert _versions(root, MINE) == ["1.0.0", "1.2.0"]


def test_update_all_skips_pinned_plugins_and_reports_each(root: Path, tmp_path: Path) -> None:
    one = _write(tmp_path / "one", "1.0.0", name="one")
    two = _write(tmp_path / "two", "1.0.0", name="two")
    _install(one, "equitysi/one")
    _install(two, "equitysi/two")
    plugin_js_versions.js_pin("two", None, notice=_notice, progress=_progress)
    _write(one, "1.1.0", name="one")
    _write(two, "1.1.0", name="two")
    seen: list[dict[str, Any]] = []
    done = plugin_js_update.js_update(
        None, to=None, accept_changes=False, notice=_notice, progress=_progress, emit=seen.append
    )
    assert [(d["name"], d["status"]) for d in done["items"]] == [("equitysi/one", "changed")]
    assert seen == done["items"]
    assert _current(root, "one")["version"] == "1.1.0"
    assert _current(root, "two")["version"] == "1.0.0"


def test_update_all_needs_accept_per_plugin_and_goes_on(root: Path, tmp_path: Path) -> None:
    one = _write(tmp_path / "one", "1.0.0", name="one")
    two = _write(tmp_path / "two", "1.0.0", name="two")
    _install(one, "equitysi/one")
    _install(two, "equitysi/two")
    _write(one, "1.1.0", name="one", permissions=("market.read",))
    _write(two, "1.1.0", name="two")
    done = plugin_js_update.js_update(
        None, to=None, accept_changes=False, notice=_notice, progress=_progress
    )
    assert [(d["name"], d["status"]) for d in done["items"]] == [
        ("equitysi/one", "needs_accept"), ("equitysi/two", "changed"),
    ]  # fmt: skip
    assert _current(root, "one")["version"] == "1.0.0"


def test_update_all_reports_a_failing_plugin_and_goes_on(root: Path, tmp_path: Path) -> None:
    one = _write(tmp_path / "one", "1.0.0", name="one")
    two = _write(tmp_path / "two", "1.0.0", name="two")
    _install(one, "equitysi/one")
    _install(two, "equitysi/two")
    for child in one.iterdir():
        child.unlink()
    one.rmdir()
    _write(two, "1.1.0", name="two")
    done = plugin_js_update.js_update(
        None, to=None, accept_changes=False, notice=_notice, progress=_progress
    )
    by_name = {d["name"]: d for d in done["items"]}
    assert by_name["equitysi/one"]["error"] and by_name["equitysi/one"]["status"] == "unchanged"
    assert by_name["equitysi/two"]["status"] == "changed"


def test_update_needs_a_name_or_all_not_both(root: Path) -> None:
    with pytest.raises(ConfigError):
        plugin_js_update.js_update(
            None, to="1.0.0", accept_changes=False, notice=_notice, progress=_progress
        )


# ---------------------------------------------------------------------- prune


def test_prune_keeps_the_current_and_the_previous_version(root: Path, tmp_path: Path) -> None:
    src = _write(tmp_path / "src", "1.0.0")
    for version in ("1.0.0", "1.1.0", "1.2.0", "1.3.0"):
        _write(src, version)
        _install(src)
        _stamp(root, version, f"2026-01-0{int(version[2]) + 1}T00:00:00Z")
    plugin_js_versions.js_use(NAME, "1.1.0", notice=_notice, progress=_progress)
    done = plugin_js_versions.js_prune(NAME, notice=_notice, progress=_progress)
    assert (done["action"], done["status"]) == ("js-prune", "changed")
    assert sorted(done["pruned"]) == ["1.0.0", "1.2.0"]
    assert _versions(root) == ["1.1.0", "1.3.0"]
    assert _current(root)["version"] == "1.1.0"
    again = plugin_js_versions.js_prune(NAME, notice=_notice, progress=_progress)
    assert (again["status"], again["pruned"]) == ("unchanged", [])


def _stamp(root: Path, version: str, stamp: str) -> None:
    record = _ver(root, version) / "install.json"
    stored = json.loads(record.read_text())
    stored["installed_at"] = stamp
    record.write_text(json.dumps(stored))


def test_prune_removes_leftovers_of_the_legacy_layout_and_stages(
    root: Path, tmp_path: Path
) -> None:
    _legacy(root, tmp_path, "a" * 40)
    _install(_write(tmp_path / "new", "1.1.0"))
    (_dir(root) / ".stage-x").mkdir()
    (_dir(root) / ".old-y").mkdir()
    (_dir(root) / "folder").mkdir()
    plugin_js_versions.js_prune(NAME, notice=_notice, progress=_progress)
    assert sorted(p.name for p in (_dir(root)).iterdir()) == ["1.0.0", "1.1.0", "current.json"]


def test_prune_of_a_plugin_that_is_not_installed_is_refused(root: Path) -> None:
    with pytest.raises(ConfigError, match="not installed"):
        plugin_js_versions.js_prune(NAME, notice=_notice, progress=_progress)


# ---------------------------------------------------------------------- remove still works


def test_remove_deletes_every_version(root: Path, tmp_path: Path) -> None:
    _install(_write(tmp_path / "a", "1.0.0"))
    _install(_write(tmp_path / "b", "1.1.0"))
    done = plugin_js_versions.js_remove(NAME, notice=_notice, progress=_progress)
    assert done["status"] == "changed"
    assert done["before"] == {"version": "1.1.0", "commit": None}
    assert not (_dir(root)).exists()


# ---------------------------------------------------------------------- the stage seam


def test_the_stage_seam_takes_a_folder_of_plain_files_and_places_a_version(
    root: Path, tmp_path: Path
) -> None:
    """The seam a catalog source calls: its ``Staged.path`` goes in with the record of the source,
    the checked version folder comes out, and ``place`` makes it current."""
    files = _write(tmp_path / "staged", "2.0.0", connect=("wss://a.test",))
    record = {
        "kind": "catalog",
        "id": "github",
        "url": "https://x.test/o/r",
        "index_commit": "c" * 40,
    }
    with plugin_js_versions.stage(NAME, path=files, commit="d" * 40, source=record) as staged:
        assert staged.manifest.version == "2.0.0"
        assert staged.directory.parent == root
        assert (staged.directory / "index.html").is_file()
        assert staged.commit == "d" * 40
        assert staged.checks["files"] == 2
        assert not _ver(root, "2.0.0").exists()
        done = plugin_js_versions.place(staged, action="js-install", notice=_notice)
    assert done["status"] == "changed"
    assert done["after"] == {"version": "2.0.0", "commit": "d" * 40}
    stored = json.loads((_ver(root, "2.0.0") / "install.json").read_text())
    assert stored["source"] == record
    assert stored["commit"] == "d" * 40
    assert _current(root)["version"] == "2.0.0"
    assert not (tmp_path / "staged" / "install.json").exists()
    assert not [p for p in (_dir(root)).iterdir() if p.name.startswith(".")]
    assert _row()["source"] == {"kind": "catalog", "id": "github", "url": "https://x.test/o/r",
                                "index_commit": "c" * 40}  # fmt: skip


def test_the_stage_seam_checks_what_it_is_given(root: Path, tmp_path: Path) -> None:
    files = _write(tmp_path / "staged", "2.0.0", extra={"run.py": "x"})
    with (
        pytest.raises(ConfigError, match=r"run\.py"),
        plugin_js_versions.stage(NAME, path=files, commit=None, source=None),
    ):
        raise AssertionError("not reached")
    assert not (_dir(root)).exists()


def test_a_staged_folder_that_is_not_placed_is_removed(root: Path, tmp_path: Path) -> None:
    files = _write(tmp_path / "staged", "2.0.0")
    with plugin_js_versions.stage(NAME, path=files, commit=None, source=None):
        pass
    assert not (_dir(root)).exists()


# ---------------------------------------------------------------------- the command line


def _cli(args: list[str], monkeypatch: pytest.MonkeyPatch, *, typed: bool = True) -> Any:
    from typer.testing import CliRunner

    from vector_trading.cli import runner
    from vector_trading.cli.main import app

    monkeypatch.setattr(runner, "_leads_terminal", lambda: typed)
    monkeypatch.setattr(sys, "argv", ["vth", *args])
    return CliRunner().invoke(app, [*args, "--json", "--home", str(Path.home() / "vth-data")])


def _data(done: Any) -> dict[str, Any]:
    envelope = json.loads(done.stdout)
    assert envelope["ok"] is True, envelope
    assert envelope["schema"] == "vt.plugins.js.change.v1"
    data: dict[str, Any] = envelope["data"]
    return data


def test_the_commands_run_end_to_end(
    root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = _write(tmp_path / "src", "1.0.0")
    assert (
        _data(_cli(["plugins", "js-install", ID, "--path", str(src)], monkeypatch))["after"][
            "version"
        ]
        == "1.0.0"
    )
    _write(src, "1.1.0")
    _cli(["plugins", "js-install", ID, "--path", str(src)], monkeypatch)
    assert _data(_cli(["plugins", "js-use", NAME, "1.0.0"], monkeypatch))["after"]["version"] == (
        "1.0.0"
    )
    assert _data(_cli(["plugins", "js-pin", NAME], monkeypatch))["status"] == "changed"
    listed = json.loads(_cli(["plugins", "js-list"], monkeypatch).stdout)["data"]
    (installed,) = listed["installed"]
    assert (installed["current"], installed["pinned"]) == ("1.0.0", True)
    assert [v["version"] for v in installed["versions"]] == ["1.1.0", "1.0.0"]

    refused = _cli(["plugins", "js-update", NAME], monkeypatch)
    assert refused.exit_code == 1
    assert "pinned" in json.loads(refused.stdout)["error"]["message"]

    assert _data(_cli(["plugins", "js-unpin", NAME], monkeypatch))["status"] == "changed"
    _write(src, "1.2.0", permissions=("market.read",))
    held = _cli(["plugins", "js-update", NAME], monkeypatch)
    assert held.exit_code == 2
    assert _data(held)["status"] == "needs_accept"
    assert _current(root)["version"] == "1.0.0"
    done = _cli(["plugins", "js-update", NAME, "--accept-changes"], monkeypatch)
    assert done.exit_code == 0
    assert _current(root)["version"] == "1.2.0"
    pruned = _data(_cli(["plugins", "js-prune", NAME], monkeypatch))
    assert pruned["pruned"] == ["1.0.0"]


@pytest.mark.parametrize("command", ["update", "js-update"])
def test_the_pinned_message_names_an_option_of_the_command_that_was_typed(
    root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    """Each command line in the text is one that vth takes, and one is of the typed command."""
    src = _write(tmp_path / "src", "1.0.0")
    _install(src)
    plugin_js_versions.js_pin(NAME, None, notice=_notice, progress=_progress)
    _write(src, "1.1.0")
    refused = _cli(["plugins", command, ID], monkeypatch)
    message = json.loads(refused.stdout)["error"]["message"]
    assert refused.exit_code == 1 and "is pinned to 1.0.0" in message
    lines = dict(re.findall(r"vth plugins (\S+) (\S+(?: --\S+ <version>)?)", message))
    assert set(lines) == {"update", "js-update", "unpin"}
    assert _current(root)["version"] == "1.0.0"
    args = lines[command].replace("<version>", "1.1.0").split()
    done = _cli(["plugins", command, *args], monkeypatch)
    assert done.exit_code == 0, done.output
    assert (_current(root)["version"], _current(root)["pinned"]) == ("1.1.0", True)
    assert _cli(["plugins", "unpin", *lines["unpin"].split()], monkeypatch).exit_code == 0
    assert _current(root)["pinned"] is False


def test_update_all_on_the_command_line_lists_each_plugin(
    root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = _write(tmp_path / "src", "1.0.0")
    _install(src)
    _write(src, "1.1.0", permissions=("market.read",))
    done = _cli(["plugins", "js-update", "--all"], monkeypatch)
    assert done.exit_code == 2
    (item,) = _data(done)["items"]
    assert (item["name"], item["status"]) == (f"equitysi/{NAME}", "needs_accept")
    done = _cli(["plugins", "js-update", "--all", "--accept-changes"], monkeypatch)
    assert done.exit_code == 0
    assert _data(done)["items"][0]["status"] == "changed"


@pytest.mark.parametrize(
    "args",
    [
        ["js-update", NAME],
        ["js-update", "--all"],
        ["js-use", NAME, "1.0.0"],
        ["js-pin", NAME],
        ["js-unpin", NAME],
        ["js-prune", NAME],
    ],
)
def test_the_changes_are_terminal_only(
    root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, args: list[str]
) -> None:
    _install(_write(tmp_path / "src", "1.0.0"))
    before = sorted(p.name for p in (_dir(root)).iterdir())
    done = _cli(["plugins", *args], monkeypatch, typed=False)
    assert done.exit_code == 1
    assert "own terminal" in json.loads(done.stdout)["error"]["message"]
    assert sorted(p.name for p in (_dir(root)).iterdir()) == before
    monkeypatch.setenv("VT_BOT_ID", "bot")
    done = _cli(["plugins", *args], monkeypatch)
    assert done.exit_code == 1
    assert "own terminal" in json.loads(done.stdout)["error"]["message"]


def test_a_text_change_prints_the_diff_of_an_update(
    root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from typer.testing import CliRunner

    from vector_trading.cli import runner
    from vector_trading.cli.main import app

    src = _write(tmp_path / "src", "1.0.0")
    _install(src)
    _write(src, "1.1.0", permissions=("market.read",), connect=("wss://b.test",))
    monkeypatch.setattr(runner, "_leads_terminal", lambda: True)
    monkeypatch.setattr(sys, "argv", ["vth", "plugins", "js-update", NAME])
    done = CliRunner().invoke(app, ["plugins", "js-update", NAME, "--home", str(Path.home() / "v")])
    assert done.exit_code == 2
    assert "permissions" in done.output
    assert "+ market.read" in done.output
    assert "+ wss://b.test" in done.output
    assert "needs_accept" in done.output
    assert "--accept-changes" in done.output


def _files(version: str) -> dict[str, str]:
    manifest = {
        "schema": "vth.plugin.v1", "name": NAME, "title": "Demo", "version": version,
        "entry": "index.html", "icon": "chart", "host_api": 1,
        "permissions": [], "connect": [], "sends": KEEP,
    }  # fmt: skip
    return {"vth-plugin.json": json.dumps(manifest), "index.html": f"<p>{version}</p>\n"}


def test_the_commands_take_an_owner_and_a_name_and_remove_leaves_no_owner_folder(
    root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = _write(tmp_path / "src", "1.0.0")
    _cli(["plugins", "js-install", "kimnt93/demo", "--path", str(src)], monkeypatch)
    _write(src, "1.1.0")
    _cli(["plugins", "js-install", "kimnt93/demo", "--path", str(src)], monkeypatch)
    assert _data(_cli(["plugins", "js-use", "kimnt93/demo", "1.0.0"], monkeypatch))["name"] == (
        "kimnt93/demo"
    )
    assert _data(_cli(["plugins", "js-pin", "kimnt93/demo"], monkeypatch))["status"] == "changed"
    listed = json.loads(_cli(["plugins", "js-list"], monkeypatch).stdout)["data"]
    (installed,) = listed["installed"]
    assert (installed["plugin_id"], installed["current"], installed["pinned"]) == (
        "kimnt93/demo", "1.0.0", True,
    )  # fmt: skip
    # one installed plugin has the bare name, so it means that one, whoever its owner is
    assert _data(_cli(["plugins", "js-use", NAME, "1.0.0"], monkeypatch))["name"] == "kimnt93/demo"
    removed = _data(_cli(["plugins", "js-remove", "kimnt93/demo"], monkeypatch))
    assert (removed["status"], removed["before"]["version"]) == ("changed", "1.0.0")
    assert not (root / "kimnt93").exists()
    assert _data(_cli(["plugins", "js-remove", "kimnt93/demo"], monkeypatch))["status"] == (
        "unchanged"
    )


def test_an_owner_folder_that_is_a_symbolic_link_is_not_written_through(
    root: Path, tmp_path: Path
) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (root / "equitysi").symlink_to(elsewhere)
    with pytest.raises(ConfigError, match="symbolic link"):
        _install(_write(tmp_path / "a", "1.0.0"))
    assert list(elsewhere.iterdir()) == []
