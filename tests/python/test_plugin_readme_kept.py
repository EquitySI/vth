"""The README of an installed plugin is kept with it and shown offline (Spec 41 section 8.2.1).

Every kind is installed the ways a person installs it, from the catalog, an address and a local
folder, on the machines of ``test_plugin_release_install`` and ``test_plugin_address``: real git on
local repositories, a fake raw host that records what it is asked, a fake pip. No network.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from test_plugin_address import EVERY, Machine, Plugin, _ok, _write, machine  # noqa: F401
from test_plugin_datasets import vendor  # noqa: F401
from test_plugin_exec_profiles import SHAPE as EVEN
from test_plugin_manager import _git, git_home  # noqa: F401
from test_plugin_readme import _readme, jpeg, png
from test_plugin_release_install import (
    SHAPES,
    Community,
    Shape,
    _review,
    _vth,
    community,  # noqa: F401
    page,  # noqa: F401
    shape,  # noqa: F401
)
from test_plugin_ui_session import APPLY, UI, Page, pair, post
from test_plugin_versions_python import world  # noqa: F401

from vector_trading.errors import DataError
from vector_trading.extensions import release
from vector_trading.server.routes import plugins_catalog
from vector_trading.services import js_plugins
from vector_trading.services.plugin_sources import files
from vector_trading.services.plugin_sources.raw_source import content_id

SHOT, LONG = png(), png(5000, 10)
KINDS = {"page": "page", "profile": "profile", "recipe": "dataset"}


def _about(version: str, body: str = "![a](assets/a.png)") -> bytes:
    return _readme(f"About {version}.\n\n{body}\n", f'  "{version}": Note {version}.\n').encode()


def _put(repo: Path, prefix: str, files_: dict[str, bytes]) -> str:
    """Commit ``files_`` under ``prefix`` of ``repo``; the commit."""
    for name, data in files_.items():
        path = repo / prefix / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    assert _git(repo, "add", "-A").returncode == 0
    assert _git(repo, "commit", "-q", "-m", "about").returncode == 0
    return _git(repo, "rev-parse", "HEAD").stdout.strip()


def _copies(kind: str, plugin_id: str) -> dict[str, dict[str, Any]]:
    """The kept versions of a plugin: the relative name of each file, and what ``kept.json`` says."""
    owner, name = plugin_id.replace(".", "/", 1).split("/")
    root = Path.home() / ".vector-trading" / "plugins" / "readme" / kind / owner / name
    found = {}
    for folder in sorted(root.glob("*")):
        names = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())
        found[folder.name] = {"files": names, **json.loads((folder / "kept.json").read_text())}
    return found


def _kept(kind: str, plugin_id: str, version: str, name: str) -> Path:
    owner, slug = plugin_id.replace(".", "/", 1).split("/")
    root = Path.home() / ".vector-trading" / "plugins" / "readme"
    return root / kind / owner / slug / version / name


#: The manifest that is kept with a plugin, by the shape of its folder; a profile needs nothing.
MANIFEST = {"page": ["src/vth-plugin.json"], "recipe": ["src/dataset.json"], "profile": []}


def _files(layout: str, *pictures: str) -> list[str]:
    """What the folder of a kept version of a plugin with ``layout`` holds."""
    return sorted(["README.md", "kept.json", *pictures, *MANIFEST.get(layout, ["pyproject.toml"])])


def _all(layout: str) -> list[str]:
    return _files(layout, "assets/a.png")


# ------------------------------------------------------------------------------- the catalog


@pytest.fixture
def released(community: Community, shape: Shape) -> Community:  # noqa: F811
    """The shape released twice more, each time with a README that names one picture."""
    for version in ("1.1.0", "1.1.1"):
        src = release.payload_folder(shape.prefix, shape.layout, None)
        community.commit(shape.write(version, src))
        about = {"README.md": _about(version), "assets/a.png": SHOT}
        community.commits[version] = _put(community.repo, shape.prefix, about)
    community.publish((shape, _rows(community, "1.1.0")))
    return community


def _rows(community: Community, *versions: str) -> list[dict[str, Any]]:  # noqa: F811
    return [{"version": v, "commit": community.commits[v]} for v in versions]


def _dark(community: Community) -> None:  # noqa: F811
    """No host answers from now on, and the local copy of the catalog is gone."""
    community.raw.asked.clear()

    def get(path: str, **_kw: Any) -> Any:
        community.raw.asked.append((path, None))
        raise DataError("cannot read raw.githubusercontent.com: OSError")

    community.raw.get = get  # type: ignore[method-assign]
    shutil.rmtree(community.source._root)


def test_an_install_and_an_update_keep_the_readme_of_their_release(
    released: Community,
    shape: Shape,  # noqa: F811
) -> None:
    assert _vth("install", shape.id)[0] == 0
    commit = released.commits["1.1.0"]
    assert _copies(shape.kind, shape.id) == {
        "1.1.0": {"files": _all(shape.layout), "commit": commit}
    }
    assert _kept(shape.kind, shape.id, "1.1.0", "README.md").read_bytes() == _about("1.1.0")
    assert _kept(shape.kind, shape.id, "1.1.0", "assets/a.png").read_bytes() == SHOT

    released.publish((shape, _rows(released, "1.1.0", "1.1.1")))
    assert _vth("update", shape.id)[0] == 0
    now = _copies(shape.kind, shape.id)
    assert now["1.1.1"] == {"files": _all(shape.layout), "commit": released.commits["1.1.1"]}
    # only a page keeps its former version, so only its former README stays
    assert list(now) == (["1.1.0", "1.1.1"] if shape.kind == "page" else ["1.1.1"])
    assert released.raw.files() == [], "the files come from the clone of the install"


def test_the_installed_version_is_shown_without_a_request(
    released: Community,
    shape: Shape,  # noqa: F811
) -> None:
    assert _vth("install", shape.id)[0] == 0
    commit = released.commits["1.1.0"]
    for dark in (False, True):  # with the copy of the catalog, however old; then without one
        released.clock.after(100_000)
        released.raw.asked.clear()
        if dark:
            _dark(released)
        code, doc, said = _vth("entry", shape.id)
        assert code == 0, said
        entry = doc["data"]
        url = f"/api/v1/plugins/assets/installed/{commit}/{shape.prefix}/assets/a.png"
        assert entry["readme"] == {
            "state": "ready", "from": "installed", "version": "1.1.0", "commit": commit,
            "cut": False, "pictures": [{"file": "assets/a.png", "url": url}],
        }  # fmt: skip
        assert (entry["version"], entry["commit"]) == ("1.1.0", commit)
        assert entry["description"] == "About 1.1.0.\n\n![a](assets/a.png)\n"
        assert entry["changelog"] == "## 1.1.0\nNote 1.1.0.\n"
        assert (entry["kind"], entry["display_name"]) == (
            {"page": "js", "execution": "execution"}.get(shape.kind, shape.kind), shape.name,
        )  # fmt: skip
        code, doc, said = _vth("asset", "installed", commit, f"{shape.prefix}/assets/a.png")
        assert code == 0, said
        assert (doc["data"]["media"], doc["data"]["size"]) == ("image/png", len(SHOT))
        assert released.raw.asked == []


def test_a_version_that_cannot_be_read_gives_the_copy_of_the_installed_one(
    released: Community,
    shape: Shape,  # noqa: F811
) -> None:
    assert _vth("install", shape.id)[0] == 0
    released.publish((shape, _rows(released, "1.1.0", "1.1.1")))
    released.source.catalog()  # the page of the catalog was looked at
    entry = _vth("entry", shape.id)[1]["data"]
    assert (entry["readme"]["from"], entry["readme"]["version"]) == ("release", "1.1.1")
    shutil.rmtree(released.source._root / released.source.id)  # its files, not the catalog
    released.raw.get = lambda *_a, **_k: (_ for _ in ()).throw(DataError("down"))  # type: ignore
    entry = _vth("entry", shape.id)[1]["data"]
    assert (entry["version"], entry["commit"]) == ("1.1.1", released.commits["1.1.1"])
    about = entry["readme"]
    assert (about["state"], about["from"], about["version"]) == ("ready", "installed", "1.1.0")
    assert entry["description"].startswith("About 1.1.0.")


def test_a_plugin_without_a_copy_reads_its_release(
    released: Community,
    shape: Shape,  # noqa: F811
) -> None:
    assert _vth("install", shape.id)[0] == 0
    shutil.rmtree(Path.home() / ".vector-trading" / "plugins" / "readme")
    about = _vth("entry", shape.id)[1]["data"]["readme"]
    assert (about["from"], about["version"]) == ("release", "1.1.0")


def test_a_dry_run_reads_no_readme(released: Community, shape: Shape) -> None:  # noqa: F811
    assert _vth("install", shape.id, "--dry-run")[0] == 0
    assert _copies(shape.kind, shape.id) == {}
    assert [argv for argv in released.git if "unpack-file" in argv] == []


def test_a_removal_drops_every_copy(released: Community, shape: Shape) -> None:  # noqa: F811
    assert _vth("install", shape.id)[0] == 0
    released.publish((shape, _rows(released, "1.1.0", "1.1.1")))
    assert _vth("update", shape.id)[0] == 0
    assert _copies(shape.kind, shape.id)
    assert _vth("remove", shape.id)[0] == 0
    assert _copies(shape.kind, shape.id) == {}
    assert not (Path.home() / ".vector-trading/plugins/readme" / shape.prefix).exists()


def test_a_change_by_click_keeps_the_readme(
    released: Community,
    page: Page,  # noqa: F811
    shape: Shape,  # noqa: F811
) -> None:
    with page.client() as ui:
        pair(ui, page.terminal)
        confirm = _review(ui, shape)["confirm_id"]
        assert _copies(shape.kind, shape.id) == {}, "a review keeps nothing"
        answer = post(ui, APPLY, {"confirm_id": confirm})
        assert answer.status_code == 200, answer.text
        job = ui.get(f"/api/v1/plugins/changes/jobs/{answer.json()['job_id']}", headers=UI).json()
    assert job["state"] == "succeeded", job
    assert list(_copies(shape.kind, shape.id)) == ["1.1.0"]


BROKEN = {
    "a readme that is no text": ({"README.md": b"\xff\xfe\x00"}, None),
    "a readme over the limit": ({"README.md": b"a" * 128_001}, None),
    "a readme with a control character": ({"README.md": b"a\x07b"}, None),
    "a picture that is a page": ({"assets/b.png": b"<html>"}, ["assets/a.png"]),
    "a picture of another type": ({"assets/b.png": jpeg()}, ["assets/a.png"]),
    "a picture that is too wide": ({"assets/b.png": LONG}, ["assets/a.png"]),
    "a picture over the limit": ({"assets/b.png": png(more=400_000)}, ["assets/a.png"]),
    "a picture that is not there": ({}, ["assets/a.png"]),
}


@pytest.mark.parametrize("case", BROKEN)
def test_what_breaks_a_rule_is_left_out_with_one_notice(
    released: Community,
    shape: Shape,  # noqa: F811
    case: str,
) -> None:
    broken, pictures = BROKEN[case]
    about = {"README.md": _about("1.1.1", "![a](assets/a.png) ![b](assets/b.png)"), **broken}
    src = release.payload_folder(shape.prefix, shape.layout, None)
    released.commit(shape.write("1.1.2", src))
    commit = _put(released.repo, shape.prefix, about)
    released.publish((shape, [{"version": "1.1.2", "commit": commit}]))
    code, _doc, said = _vth("install", shape.id)
    assert code == 0, said
    assert said.count("the README of") == 1, said
    kept = _copies(shape.kind, shape.id)
    if pictures is None:
        assert kept == {}
    else:
        assert kept["1.1.2"]["files"] == _files(shape.layout, *pictures)


@pytest.mark.parametrize("shape", ["page", "profile", "recipe"], indirect=True)
def test_a_link_is_not_followed(released: Community, shape: Shape) -> None:  # noqa: F811
    entry = released.repo / shape.prefix
    (entry / "README.md").unlink()
    (entry / "README.md").symlink_to("/etc/hostname")
    commit = _put(released.repo, shape.prefix, {})
    released.publish((shape, [{"version": "1.1.1", "commit": commit}]))
    code, _doc, said = _vth("install", shape.id)
    assert code == 0, said
    assert _copies(shape.kind, shape.id) == {}


def test_a_failure_to_write_the_copy_does_not_fail_the_install(
    released: Community,
    shape: Shape,  # noqa: F811
) -> None:
    root = Path.home() / ".vector-trading" / "plugins"
    root.mkdir(parents=True, exist_ok=True)
    (root / "readme").write_text("a file where the folder should be")
    code, _doc, said = _vth("install", shape.id)
    assert code == 0, said
    assert released.installed(shape) is not None
    assert _vth("remove", shape.id)[0] == 0


# ---------------------------------------------------------------------------- the pages alone


@pytest.fixture
def demo(community: Community) -> Community:  # noqa: F811
    shape = SHAPES["page"]  # noqa: F811
    for version in ("1.1.0", "1.1.1", "1.1.2"):
        community.commit(shape.write(version, f"{shape.prefix}/src"))
        about = {"README.md": _about(version), "assets/a.png": SHOT}
        community.commits[version] = _put(community.repo, shape.prefix, about)
    community.publish((shape, _rows(community, "1.1.0", "1.1.1", "1.1.2")))
    return community


def test_the_page_commands_keep_and_prune_the_copies(demo: Community) -> None:
    shape = SHAPES["page"]  # noqa: F811
    assert _vth("js-install", shape.id, "--version", "1.1.0")[0] == 0
    assert _vth("js-update", shape.id, "--to", "1.1.1")[0] == 0
    assert _vth("js-update", "--all")[0] == 0
    assert list(_copies("page", shape.id)) == ["1.1.0", "1.1.1", "1.1.2"]
    assert _vth("js-prune", shape.id)[0] == 0
    left = [v["version"] for v in js_plugins.installed_versions(_folder(shape.id))]
    assert sorted(_copies("page", shape.id)) == sorted(left)
    assert len(left) == 2
    assert _vth("js-remove", shape.id)[0] == 0
    assert _copies("page", shape.id) == {}


def test_every_installed_version_of_a_page_shows_its_own_copy(demo: Community) -> None:
    shape = SHAPES["page"]  # noqa: F811
    for version in ("1.1.0", "1.1.2"):
        assert _vth("install", shape.id, "--version", version)[0] == 0
    _dark(demo)
    for version in ("1.1.0", "1.1.2"):
        entry = _vth("entry", shape.id, "--version", version)[1]["data"]
        assert (entry["readme"]["version"], entry["title"]) == (version, "Demo")
    entry = _vth("entry", shape.id)[1]["data"]
    assert entry["readme"]["version"] == "1.1.2", "without a version: the current one"
    entry = _vth("entry", shape.id, "--version", "1.1.1")[1]["data"]
    assert entry["readme"]["version"] == "1.1.2", "one that cannot be read: the newest copy"
    assert _vth("js-use", shape.id, "1.1.0")[0] == 0
    assert _vth("entry", shape.id)[1]["data"]["readme"]["version"] == "1.1.0"


def _folder(plugin_id: str) -> Path:
    return js_plugins.plugin_folder(js_plugins.plugins_root(), plugin_id)


def test_the_copy_is_outside_the_folder_of_the_page(demo: Community) -> None:
    """The content id of a version is that of its own files, with and without a kept README."""
    shape = SHAPES["page"]  # noqa: F811
    assert _vth("install", shape.id)[0] == 0
    folder = js_plugins.version_folder(_folder(shape.id), "1.1.2")
    record = json.loads((folder / "install.json").read_text())
    (folder / "install.json").unlink()
    assert content_id(folder) == record["source"]["content"]
    assert sorted(p.name for p in folder.iterdir()) == ["index.html", "vth-plugin.json"]
    assert list(_copies("page", shape.id)) == ["1.1.2"]


# ------------------------------------------------------------------------- the asset route


def test_the_route_serves_a_kept_picture_and_nothing_else(demo: Community) -> None:
    shape = SHAPES["page"]  # noqa: F811
    assert _vth("install", shape.id)[0] == 0
    _dark(demo)
    app = FastAPI()
    v1 = APIRouter(prefix="/api/v1")
    v1.include_router(plugins_catalog.router)
    app.include_router(v1)
    client, commit = TestClient(app), demo.commits["1.1.2"]
    base = "/api/v1/plugins/assets/installed"
    answer = client.get(f"{base}/{commit}/{shape.prefix}/assets/a.png")
    assert (answer.status_code, answer.content) == (200, SHOT)
    assert answer.headers["cache-control"] == "immutable"
    assert answer.headers["content-type"] == "image/png"
    unnamed = _kept("page", shape.id, "1.1.2", "assets/unnamed.png")
    unnamed.write_bytes(SHOT)
    for revision, path in (
        ("0" * 40, f"{shape.prefix}/assets/a.png"),
        (commit, f"{shape.prefix}/assets/unnamed.png"),
        (commit, f"{shape.prefix}/README.md"),
        (commit, f"{shape.prefix}/kept.json"),
        (commit, "page/equitysi/other/assets/a.png"),
        (commit, f"{shape.prefix}/assets/../kept.json"),
        ("latest", f"{shape.prefix}/assets/a.png"),
    ):
        assert client.get(f"{base}/{revision}/{path}").status_code == 404, path
        with pytest.raises(files.NotListed):
            files.read_asset("installed", revision, path)
    kept = _kept("page", shape.id, "1.1.2", "assets/a.png")
    kept.write_bytes(b"<html>")
    assert client.get(f"{base}/{commit}/{shape.prefix}/assets/a.png").status_code == 422
    kept.unlink()
    kept.symlink_to(unnamed)
    assert client.get(f"{base}/{commit}/{shape.prefix}/assets/a.png").status_code == 404


# ------------------------------------------------------------- an address and a local folder


def _kind(plugin: Plugin) -> str:
    return {"feed": "dataset", "halves": "execution", "venue": "connector"}.get(
        plugin.repo, KINDS.get(plugin.shape, "")
    )


@EVERY
@pytest.mark.parametrize("nested", [False, True])
def test_an_address_gives_the_readme_of_its_release(
    plugin: Plugin,
    nested: bool,
    machine: Machine,  # noqa: F811
) -> None:
    repo = machine.repository(plugin.url)
    prefix = f"{plugin.repo}/" if nested else ""
    commits = {}
    for version in ("1.1.0", "1.1.1"):
        source = {prefix + name: text.encode() for name, text in plugin.source(version).items()}
        about = {f"{prefix}README.md": _about(version), f"{prefix}assets/a.png": SHOT}
        commits[version] = _put(repo, "", {**source, **about})
        assert _git(repo, "tag", f"{prefix}v{version}").returncode == 0
    more = ["--folder", prefix.rstrip("/")] if prefix else []
    _ok("install", plugin.typed, "--url", plugin.url, "--version", "1.1.0", *more)
    kind = _kind(plugin)
    assert _copies(kind, plugin.id) == {
        "1.1.0": {"files": _all(plugin.shape), "commit": commits["1.1.0"]}
    }
    _ok("update", plugin.id)
    assert _copies(kind, plugin.id)["1.1.1"] == {
        "files": _all(plugin.shape),
        "commit": commits["1.1.1"],
    }
    entry = _ok("entry", plugin.id)[0]  # no catalog holds it
    assert (entry["readme"]["from"], entry["readme"]["version"]) == ("installed", "1.1.1")
    assert entry["display_name"] == plugin.typed
    _ok("remove", plugin.id)
    assert _copies(kind, plugin.id) == {}


@EVERY
def test_a_local_folder_gives_a_token_in_place_of_a_commit(
    plugin: Plugin,
    machine: Machine,  # noqa: F811
    tmp_path: Path,
) -> None:
    work = _write(tmp_path / "work", plugin.source("1.1.0"))
    (work / "assets").mkdir(exist_ok=True)
    (work / "assets" / "a.png").write_bytes(SHOT)
    (work / "README.md").write_bytes(_about("1.1.0"))
    _ok("install", plugin.typed, "--path", str(work))
    kind = _kind(plugin)
    first = _copies(kind, plugin.id)["1.1.0"]
    assert first["files"] == _all(plugin.shape)
    assert len(first["token"]) == 40 and int(first["token"], 16)
    entry = _ok("entry", plugin.id)[0]
    assert (entry["commit"], entry["readme"]["commit"]) == (None, None)
    url = entry["readme"]["pictures"][0]["url"]
    assert url.startswith(f"/api/v1/plugins/assets/installed/{first['token']}/{kind}/kimnt93/")
    path = url.partition(f"{first['token']}/")[2]
    assert _ok("asset", "installed", first["token"], path)[0]["size"] == len(SHOT)
    # the same version with another README is another token: a picture's address never changes
    (work / "README.md").write_bytes(_about("1.1.0", "Again ![a](assets/a.png)"))
    _write(work, plugin.source("1.1.1"))
    _ok("update", plugin.id)
    assert _copies(kind, plugin.id)["1.1.1"]["token"] != first["token"]
    # a folder whose README is gone leaves no old copy of that version behind
    (work / "README.md").unlink()
    _write(work, plugin.source("1.1.2"))
    _ok("update", plugin.id)
    assert "1.1.2" not in _copies(kind, plugin.id)


def test_a_link_in_a_local_folder_is_not_followed(
    machine: Machine,  # noqa: F811
    tmp_path: Path,
) -> None:
    from test_plugin_address import PROFILE

    work = _write(tmp_path / "work", PROFILE.source("1.1.0"))
    outside = _write(tmp_path / "outside", {"note.md": "private"})
    (work / "README.md").symlink_to(outside / "note.md")
    _ok("install", PROFILE.typed, "--path", str(work))
    assert _copies("profile", PROFILE.id) == {}
    (work / "README.md").unlink()
    (work / "README.md").write_bytes(_about("1.1.1"))
    (outside / "a.png").write_bytes(SHOT)
    (work / "assets").symlink_to(outside)
    _write(work, PROFILE.source("1.1.1"))
    _ok("update", PROFILE.id)
    assert _copies("profile", PROFILE.id)["1.1.1"]["files"] == ["README.md", "kept.json"]


# ------------------------------------------------------------------- an execution profile


@pytest.fixture
def even(community: Community) -> Community:  # noqa: F811
    """1.1.0 and 1.1.1 of an execution profile, each with its README and its own pace."""
    for version in ("1.1.0", "1.1.1"):
        files_ = {k: v.encode() for k, v in EVEN.write(version, "src").items()}
        about = {"README.md": _about(version), "assets/a.png": SHOT}
        community.commits[version] = _put(community.repo, EVEN.prefix, files_ | about)
    community.publish((EVEN, _rows(community, "1.1.0", "1.1.1")), schema="v4")
    return community


def _pace(*args: str) -> tuple[str | None, str, str | None]:
    """The asked version, the one whose README is shown, and the pace the page says."""
    code, doc, said = _vth("entry", EVEN.id, *args)
    assert code == 0, said
    entry = doc["data"]
    found = entry["execution_profile"]
    pace = None if found is None else found["file"]["timing"]["pace"]
    return entry["version"], entry["readme"]["version"], pace


def test_each_stored_version_keeps_its_readme(even: Community) -> None:
    for version in ("1.1.0", "1.1.1"):
        assert _vth("install", EVEN.id, "--version", version)[0] == 0
    kept = _copies("execution-profile", EVEN.id)
    assert {version: row["commit"] for version, row in kept.items()} == {
        version: even.commits[version] for version in ("1.1.0", "1.1.1")
    }
    # the file is no part of the copy: it is read from where it is stored
    assert all(row["files"] == ["README.md", "assets/a.png", "kept.json"] for row in kept.values())
    assert _vth("remove", EVEN.id)[0] == 0
    assert _copies("execution-profile", EVEN.id) == {}


def test_an_installed_execution_profile_is_shown_without_a_request(even: Community) -> None:
    for version in ("1.1.0", "1.1.1"):
        assert _vth("install", EVEN.id, "--version", version)[0] == 0
    for dark in (False, True):
        even.clock.after(100_000)
        even.raw.asked.clear()
        if dark:
            _dark(even)
        assert _pace("--version", "1.1.0") == ("1.1.0", "1.1.0", "60s")
        assert _pace("--version", "1.1.1") == ("1.1.1", "1.1.1", "61s")
        assert even.raw.asked == []


def test_the_rules_beside_the_readme_of_another_version_stay_those_that_were_asked(
    even: Community,
) -> None:
    """No network and only 1.1.0 installed: its README is shown for 1.1.1, never its rules."""
    assert _vth("install", EVEN.id, "--version", "1.1.0")[0] == 0
    even.source.catalog()

    def down(*_args: Any, **_kw: Any) -> Any:
        raise DataError("down")

    even.raw.get = down  # type: ignore[method-assign]
    assert _pace("--version", "1.1.1") == ("1.1.1", "1.1.0", None)
    assert _pace() == ("1.1.1", "1.1.0", None)
    _dark(even)  # and without the copy of the catalog
    assert _pace("--version", "1.1.1")[1:] == ("1.1.0", None)
    assert _pace("--version", "1.1.0") == ("1.1.0", "1.1.0", "60s")
