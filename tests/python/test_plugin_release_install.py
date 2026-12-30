"""Installs and updates from a version 3 catalog (Spec 41 sections 8.2, 15.7 and 16.3): every kind
is read at the commit of its release, from a version folder that is no longer at the head of the
repository or from ``src/``.

The repository is a real ``file://`` git repository in a throwaway ``HOME``: its first release has a
folder for each version, the next one has ``src/`` and no version folder, and an unrelated commit
follows. A fake raw host serves ``index.json`` and the files of a commit, and records every path.
git, the check child and the commands are real; pip is the fake of ``test_plugin_versions_python``
and the data vendor is recorded. No network.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import pytest
import test_plugin_versions_python as packages
from fastapi.testclient import TestClient
from test_plugin_datasets import Vendor, _recipe, vendor  # noqa: F401
from test_plugin_manager import _git, git_home  # noqa: F401
from test_plugin_profiles import SPOT
from test_plugin_sources import Clock
from test_plugin_ui_session import APPLY, BASE, PREPARE, UI, Page, make_page, pair, post, refused
from test_plugin_versions_python import EXEC, STAMP, _commit, _exec_files, world  # noqa: F401
from typer.testing import CliRunner

from vector_trading.cli import runner
from vector_trading.cli.main import app
from vector_trading.errors import ConfigError
from vector_trading.extensions import release
from vector_trading.services import js_plugins, plugin_datasets, plugin_profiles
from vector_trading.services import plugin_manager as pm
from vector_trading.services.plugin_sources import files
from vector_trading.services.plugin_sources.base import FileMissing
from vector_trading.services.plugin_sources.raw_http import Reply, raw_path
from vector_trading.services.plugin_sources.raw_source import RawSource
from vector_trading.services.settings import load_settings

PNG = b"\x89PNG\r\n\x1a\n" + b"png body " * 20
COVER = "page/equitysi/demo/assets/cover.png"


# --------------------------------------------------------------------------- the four shapes


def _page(version: str, folder: str) -> dict[str, str]:
    manifest = {
        "schema": "vth.plugin.v1", "name": "demo", "title": "Demo", "version": version,
        "entry": "index.html", "host_api": 1, "sends": "nothing",
    }  # fmt: skip
    return {
        f"{folder}/vth-plugin.json": json.dumps(manifest),
        f"{folder}/index.html": f"<p>{version}</p>\n",
    }


def _profile(version: str, folder: str) -> dict[str, str]:
    setup = SPOT.replace("taker_fee_bps: 5.0", f"taker_fee_bps: {version[-1]}.5")
    if release.in_src(folder):
        body = "".join(f"  {row}\n" for row in setup.splitlines())
        setup = f"schema: vth.profile.v2\nversion: {version}\nprofile:\n{body}"
    return {f"{folder}/profile.yaml": setup}


def _dataset(version: str, folder: str) -> dict[str, str]:
    stated = {"schema": "vth.dataset.v2", "version": version} if release.in_src(folder) else {}
    return {f"{folder}/dataset.json": _recipe(**stated)}


def _package(version: str, folder: str) -> dict[str, str]:
    return _exec_files(version, folder=folder)


@dataclass(frozen=True)
class Shape:
    """One item of the repository: its kind there, its layout, its id, the kind the change API
    names, its files, and the keys its catalog line adds."""

    kind: str
    layout: release.Shape
    name: str
    id: str
    change: str
    write: Callable[[str, str], dict[str, str]]
    line: dict[str, Any] = field(default_factory=dict)

    @property
    def prefix(self) -> str:
        return f"{self.kind}/equitysi/{self.name}"


SHAPES = {
    "page": Shape("page", "page", "demo", "equitysi/demo", "js", _page),
    "profile": Shape("profile", "profile", "simple-spot", "equitysi/simple-spot", "profile", _profile),
    "recipe": Shape("dataset", "recipe", "majors-1d", "equitysi/majors-1d", "dataset", _dataset),
    "package": Shape(
        "execution", "package", "exec", "equitysi.exec", "python", _package, {"package": EXEC}
    ),
}  # fmt: skip


# --------------------------------------------------------------------------- the repository


class Raw:
    """The raw host: ``index`` at ``main`` (which has no ``releases.json``), and any file of the
    repository at a commit."""

    def __init__(self, repo: Path) -> None:
        self.repo, self.index = repo, ""
        self.asked: list[tuple[str, str | None]] = []

    def get(self, path: str, *, etag: str | None, limit: int, timeout: float = 10.0) -> Reply:
        self.asked.append((path, etag))
        ref, _, file = path.removeprefix("/test/community/").partition("/")
        if (ref, file) == ("main", "releases.json"):
            return Reply(404, None, b"")
        if ref == "main":
            assert file == "index.json", path
            body = self.index.encode()
        else:
            shown = subprocess.run(
                [packages.GIT, "-C", str(self.repo), "show", f"{ref}:{file}"],
                capture_output=True, check=False, timeout=60,
            )  # fmt: skip
            if shown.returncode != 0:
                return Reply(404, None, b"")
            body = shown.stdout
        tag = f'"{hashlib.sha256(body).hexdigest()[:16]}"'
        return Reply(304, tag, b"") if etag == tag else Reply(200, tag, body)

    def files(self) -> list[str]:
        """The paths asked for that are not the catalog or the times of its releases."""
        catalog = ("/main/index.json", "/main/releases.json")
        return [path for path, _etag in self.asked if not path.endswith(catalog)]


@dataclass
class Community:
    repo: Path
    raw: Raw
    source: RawSource
    clock: Clock
    settings: Any
    site: packages.Pip
    git: list[list[str]]
    commits: dict[str, str] = field(default_factory=dict)
    revision: int = 0

    def commit(self, files: dict[str, str], message: str = "release") -> str:
        return _commit(self.repo, files, message)

    def publish(self, *rows: tuple[Shape, list[dict[str, Any]]], schema: str = "v3") -> None:
        """The next catalog, read at once: a line of each shape, whose last version that is not
        yanked is the latest."""
        self.revision += 1
        entries = [
            {
                "owner": "equitysi", "name": shape.name, "title": "An item", "kind": shape.kind,
                "latest": [v["version"] for v in versions if not v.get("yanked")][-1],
                "versions": versions, **shape.line,
            }
            for shape, versions in rows
        ]  # fmt: skip
        self.raw.index = json.dumps(
            {"schema": f"vth.plugin.catalog.{schema}", "revision": self.revision,
             "generated_at": STAMP, "entries": entries}
        )  # fmt: skip
        self.clock.after(700)

    def rows(self, shape: Shape, *versions: str, yanked: str = "") -> list[dict[str, Any]]:
        """The versions of the two releases: 1.0.0 has a version folder, 1.0.1 has ``src/``."""
        return [
            {"version": v, "commit": self.commits[v],
             **({"folder": f"{shape.prefix}/{v}"} if v == "1.0.0" else {}),
             **({"yanked": True} if v == yanked else {})}
            for v in versions
        ]  # fmt: skip

    def installed(self, shape: Shape) -> tuple[str, str] | None:
        """``(version, commit)`` of the item on this machine, after a look at its files."""
        if shape.kind == "page":
            root = js_plugins.plugin_folder(js_plugins.plugins_root(), shape.id)
            if not (root / "current.json").is_file():
                return None
            version = json.loads((root / "current.json").read_text())["version"]
            folder = js_plugins.version_folder(root, version)
            assert (folder / "index.html").read_text() == f"<p>{version}</p>\n"
            return version, json.loads((folder / "install.json").read_text())["commit"]
        if shape.kind == "execution":
            dist = self.site.installed(EXEC)
            state = pm._state(dist)
            return None if state is None else (state["version"], state["commit"])
        record: dict[str, Any] | None
        if shape.kind == "profile":
            record = plugin_profiles.record_of(shape.id)
            file = self.settings.profiles_dir / "my_spot.yaml"
            if record is not None:
                assert f"taker_fee_bps: {record['version'][-1]}.5" in file.read_text()
        else:
            record = plugin_datasets.record_of(shape.id)
            file = self.settings.data_dir / "majors-1d.parquet"
        assert file.is_file() is (record is not None)
        return None if record is None else (record["version"], record["commit"])


@pytest.fixture
def community(
    world: packages.World,  # noqa: F811
    vendor: Vendor,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Community:
    """Every shape released twice: 1.0.0 in a version folder at one commit, 1.0.1 in ``src/`` at a
    later one that has no version folder, and an unrelated commit after both."""
    repo = world.repo
    monkeypatch.setenv(js_plugins.PLUGINS_DIR_ENV, str(tmp_path / "js"))
    monkeypatch.setenv("VT_HOME", str(tmp_path / "vt"))
    monkeypatch.setattr(runner, "_typed_local", lambda _args: True)
    raw, clock = Raw(repo), Clock()
    monkeypatch.setattr(world.source, "_http", raw)
    monkeypatch.setattr(world.source, "_clock", clock)
    ran: list[list[str]] = []
    run = pm._run

    def recorded(argv: list[str], **kw: Any) -> Any:
        ran.append(argv)
        return run(argv, **kw)

    monkeypatch.setattr(pm, "_run", recorded)
    settings = load_settings({"VT_HOME": str(tmp_path / "vt")}).ensure()
    made = Community(repo, raw, world.source, clock, settings, world.pip, ran)
    former: dict[str, str] = {}
    for shape in SHAPES.values():
        former |= shape.write("1.0.0", f"{shape.prefix}/1.0.0")
    made.commits["1.0.0"] = made.commit(former)
    for shape in SHAPES.values():
        assert _git(repo, "rm", "-r", "-q", f"{shape.prefix}/1.0.0").returncode == 0
    (repo / COVER).parent.mkdir(parents=True, exist_ok=True)
    (repo / COVER).write_bytes(PNG)
    made.commits["1.0.1"] = made.commit(_sources("1.0.1"))
    made.commit({"README.md": "an unrelated change\n"}, "docs")
    return made


def _sources(version: str) -> dict[str, str]:
    """The files of every shape in ``src/`` (a package: beside it)."""
    files: dict[str, str] = {}
    for shape in SHAPES.values():
        files |= shape.write(version, release.payload_folder(shape.prefix, shape.layout, None))
    return files


def _vth(*args: str) -> tuple[int, dict[str, Any], str]:
    """``vth plugins <args> --json`` typed at a terminal: the exit code, the document and all that
    was written."""
    done = CliRunner().invoke(app, ["plugins", *args, "--json"])
    try:
        document = json.loads(done.stdout)
    except ValueError:
        document = {}
    return done.exit_code, document, done.output


@pytest.fixture(params=list(SHAPES))
def shape(request: pytest.FixtureRequest) -> Shape:
    return SHAPES[request.param]


# ------------------------------------------------------------------------ install and update


def test_a_release_installs_updates_stays_pinned_and_goes_back(
    community: Community, shape: Shape
) -> None:
    commits = community.commits
    head = _git(community.repo, "ls-tree", "-r", "--name-only", "HEAD").stdout
    assert f"{shape.prefix}/1.0.0" not in head, "the head has no version folder"
    community.publish((shape, community.rows(shape, "1.0.0")))
    code, _doc, said = _vth("install", shape.id)
    assert code == 0, said
    assert community.installed(shape) == ("1.0.0", commits["1.0.0"])

    community.publish((shape, community.rows(shape, "1.0.0", "1.0.1")))
    assert _vth("pin", shape.id)[0] == 0
    code, _doc, said = _vth("update", shape.id)
    assert code != 0 and "is pinned" in said
    assert community.installed(shape) == ("1.0.0", commits["1.0.0"]), "a pinned one stays"

    assert _vth("unpin", shape.id)[0] == 0
    code, _doc, said = _vth("update", shape.id)
    assert code == 0, said
    assert community.installed(shape) == ("1.0.1", commits["1.0.1"]), "read from src/"

    code, _doc, said = _vth("install", shape.id, "--version", "1.0.0")
    assert code == 0, said
    assert community.installed(shape) == ("1.0.0", commits["1.0.0"])
    asked = [argv for argv in community.git if "--exit-code" in argv]
    assert asked == [], "a release is never read at the head"


def test_a_yanked_release_installs_only_with_allow_yanked(
    community: Community, shape: Shape
) -> None:
    community.publish((shape, community.rows(shape, "1.0.0", "1.0.1", yanked="1.0.0")))
    code, _doc, said = _vth("install", shape.id, "--version", "1.0.0")
    assert code != 0 and "is yanked" in said
    assert community.installed(shape) is None
    code, _doc, said = _vth("install", shape.id, "--version", "1.0.0", "--allow-yanked")
    assert code == 0, said
    assert community.installed(shape) == ("1.0.0", community.commits["1.0.0"])


def test_a_release_that_states_another_version_changes_nothing(
    community: Community, shape: Shape
) -> None:
    community.publish((shape, community.rows(shape, "1.0.0")))
    assert _vth("install", shape.id)[0] == 0
    before = community.installed(shape)
    wrong = community.commit(_sources("1.0.3"))
    rows = [*community.rows(shape, "1.0.0"), {"version": "1.0.2", "commit": wrong}]
    community.publish((shape, rows))
    code, _doc, said = _vth("update", shape.id)
    assert code != 0
    expected = f"{shape.id} 1.0.2: the release at {wrong} states 1.0.3; nothing was changed"
    assert expected in " ".join(said.split()), said
    assert community.installed(shape) == before


def test_a_release_in_src_without_a_version_is_refused(community: Community) -> None:
    former = SHAPES["profile"].write("1.0.0", "x")["x/profile.yaml"]
    commit = community.commit({"profile/equitysi/simple-spot/src/profile.yaml": former})
    community.publish((SHAPES["profile"], [{"version": "1.0.2", "commit": commit}]))
    code, _doc, said = _vth("install", "equitysi/simple-spot")
    assert code != 0
    assert "src/profile.yaml must state its version: use schema vth.profile.v2" in " ".join(
        said.split()
    )
    assert community.installed(SHAPES["profile"]) is None


def test_a_version_from_an_older_catalog_is_found_again(community: Community, shape: Shape) -> None:
    """1.0.0 was installed through a version 2 catalog, whose plain files are read at the head."""
    back = shape.write("1.0.0", f"{shape.prefix}/1.0.0")
    head = community.commit(back, "a head that still has the folder")
    row = {"version": "1.0.0", "folder": f"{shape.prefix}/1.0.0"}
    package = shape.kind == "execution"
    community.publish((shape, [{**row, "commit": head} if package else row]), schema="v2")
    assert _vth("install", shape.id)[0] == 0
    assert community.installed(shape) == ("1.0.0", head)

    community.publish((shape, community.rows(shape, "1.0.0", "1.0.1")))
    code, _doc, said = _vth("install", shape.id, "--version", "1.0.0")
    assert code == 0, said
    found = community.installed(shape)
    assert found is not None and found[0] == "1.0.0"
    code, _doc, said = _vth("update", shape.id)
    assert code == 0, said
    assert community.installed(shape) == ("1.0.1", community.commits["1.0.1"])


# ------------------------------------------------------------------------ the reviewed change


@pytest.fixture
def page(community: Community) -> Iterator[Page]:
    made = make_page(community.settings, None, community.clock)
    with TestClient(made.app, base_url=BASE, client=("127.0.0.1", 50000)):
        yield made


def _review(ui: TestClient, shape: Shape, **more: Any) -> dict[str, Any]:
    answer = post(
        ui, PREPARE, {"kind": shape.change, "action": "install", "name": shape.id, **more}
    )
    assert answer.status_code == 200, answer.text
    document: dict[str, Any] = answer.json()
    return document


def test_a_reviewed_change_is_applied_after_an_unrelated_commit(
    community: Community, page: Page, shape: Shape
) -> None:
    other = next(s for s in SHAPES.values() if s is not shape)
    rows = community.rows(shape, "1.0.0", "1.0.1")
    community.publish((shape, rows))
    with page.client() as ui:
        pair(ui, page.terminal)
        reviewed = _review(ui, shape)
        assert reviewed["review"]["commit"] == community.commits["1.0.1"]
        assert community.installed(shape) is None, "prepare installs nothing"
        community.commit({"README.md": "another plugin moved on\n"}, "docs")
        community.publish((shape, rows), (other, community.rows(other, "1.0.0")))
        community.clock.after(-600)  # inside the life of the confirmation
        answer = post(ui, APPLY, {"confirm_id": reviewed["confirm_id"]})
        assert answer.status_code == 200, answer.text
        job = ui.get(f"/api/v1/plugins/changes/jobs/{answer.json()['job_id']}", headers=UI).json()
    assert (job["state"], job["error"]) == ("succeeded", None), job
    assert community.installed(shape) == ("1.0.1", community.commits["1.0.1"])
    assert [argv for argv in community.git if "--exit-code" in argv] == [], "no head is asked"


@pytest.mark.parametrize("moved", ["commit", "yanked", "former catalog"])
def test_a_reviewed_change_whose_line_moved_is_refused(
    community: Community, page: Page, shape: Shape, moved: str
) -> None:
    community.publish((shape, community.rows(shape, "1.0.0", "1.0.1")))
    with page.client() as ui:
        pair(ui, page.terminal)
        reviewed = _review(ui, shape, version="1.0.0")
        rows = community.rows(shape, "1.0.0", "1.0.1", yanked="1.0.0" if moved == "yanked" else "")
        if moved == "commit":
            rows[0]["commit"] = _git(community.repo, "rev-parse", "HEAD").stdout.strip()
        if moved == "former catalog":
            rows = [{"version": "1.0.0", "folder": f"{shape.prefix}/1.0.0"}]
            if shape.kind == "execution":
                rows[0]["commit"] = _git(community.repo, "rev-parse", "HEAD").stdout.strip()
        community.publish((shape, rows), schema="v2" if moved == "former catalog" else "v3")
        community.clock.after(-600)
        answer = post(ui, APPLY, {"confirm_id": reviewed["confirm_id"]})
        refused(answer, "yanked_not_allowed" if moved == "yanked" else "commit_moved")
    assert community.installed(shape) is None


# ------------------------------------------------------------------------ files at a commit


def test_a_listed_picture_is_asked_for_at_the_release_commit(community: Community) -> None:
    shape = SHAPES["page"]
    asset = {"path": COVER, "sha256": hashlib.sha256(PNG).hexdigest(), "bytes": len(PNG)}
    more = {
        "summary": "Candles.", "tags": ["chart"], "license": "MIT",
        "support_url": "https://example.com/support", "cover": asset,
    }  # fmt: skip
    with_cover = replace(shape, line=more)
    community.publish((with_cover, community.rows(shape, "1.0.0", "1.0.1")))
    catalog = community.source.catalog()
    data, media = files.read_asset(
        "github", catalog.revision, COVER, sources=[community.source]
    )  # fmt: skip
    assert (data, media) == (PNG, "image/png")
    assert community.raw.files() == [f"/test/community/{community.commits['1.0.1']}/{COVER}"]


def test_js_outdated_reads_the_manifest_of_latest_at_its_commit(community: Community) -> None:
    shape = SHAPES["page"]
    community.publish((shape, community.rows(shape, "1.0.0")))
    assert _vth("install", shape.id)[0] == 0
    community.publish((shape, community.rows(shape, "1.0.0", "1.0.1")))
    code, document, said = _vth("js-outdated")
    assert code == 0, said
    (row,) = document["data"]["items"]
    assert (row["latest"], row["adds_permission"], row["adds_host"]) == ("1.0.1", False, False)
    assert community.raw.files() == [
        f"/test/community/{community.commits['1.0.1']}/{shape.prefix}/src/vth-plugin.json"
    ]


def test_a_file_at_a_commit_is_asked_for_once(community: Community) -> None:
    source, raw, commits = community.source, community.raw, community.commits
    former, now = "page/equitysi/demo/1.0.0/index.html", "page/equitysi/demo/src/index.html"
    assert source.read_file(former, limit=100, commit=commits["1.0.0"]) == b"<p>1.0.0</p>\n"
    assert source.read_file(now, limit=100, commit=commits["1.0.1"]) == b"<p>1.0.1</p>\n"
    later = community.commit({now: "<p>later</p>\n"})
    assert source.read_file(now, limit=100, commit=later) == b"<p>later</p>\n"
    community.clock.after(10 * 86_400)
    asked = list(raw.asked)
    assert source.read_file(now, limit=100, commit=commits["1.0.1"]) == b"<p>1.0.1</p>\n"
    assert raw.asked == asked, "the copy of a commit is never asked for again"
    assert [etag for _path, etag in asked] == [None, None, None], "and never with an ETag"
    with pytest.raises(FileMissing):
        source.read_file(former, limit=100, commit=commits["1.0.1"])


@pytest.mark.parametrize("ref", ["master", "", "a" * 39, "A" * 40, "a" * 40 + "/..", "main/x"])
def test_only_the_default_branch_or_a_commit_is_a_path(ref: str) -> None:
    good = "a" * 40
    url = "https://github.com/test/community"
    assert raw_path(url, "index.json", good) == f"/test/community/{good}/index.json"
    with pytest.raises(ConfigError, match="is not a commit"):
        raw_path(url, "index.json", ref)


def test_a_release_on_no_branch_and_no_tag_does_not_install(
    community: Community, shape: Shape
) -> None:
    _git(community.repo, "config", "uploadpack.allowAnySHA1InWant", "true")
    loose = community.commit(_sources("1.0.2"))
    assert _git(community.repo, "reset", "-q", "--hard", "HEAD~1").returncode == 0
    community.publish((shape, [{"version": "1.0.2", "commit": loose}]))
    code, _doc, said = _vth("install", shape.id)
    assert code != 0
    assert f"has no commit {loose} on a branch or tag" in " ".join(said.split()), said
    assert community.installed(shape) is None
