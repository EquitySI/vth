"""Install, update and roll back a plugin of any kind from an address or a local folder (Spec 37
section 4.1): ``vth plugins install [NAME] --url URL`` and ``--path DIR``, and ``update`` after them.

Every address is a real git repository on this disk: the one process seam sends an address such as
``https://github.com/kimnt93/demo`` to its ``file://`` repository in a throwaway ``HOME`` and says
which addresses git was asked for. git, the check child and the commands are real; pip is faked at
the same seam and builds from the files it is given, as ``test_plugin_versions_python`` does, and
the data vendor is recorded. No network.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import subprocess
import tarfile
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field
from importlib import metadata
from pathlib import Path
from typing import Any

import pytest
from test_plugin_datasets import Vendor, vendor  # noqa: F401
from test_plugin_manager import CONNECTOR, GIT, _git, git_home  # noqa: F401
from test_plugin_manager_folder import PYPROJECT, SOURCE
from test_plugin_release_install import _dataset, _page, _profile, _vth
from test_plugin_versions_python import Pip, _commit, _exec_files

from vector_trading.cli import runner
from vector_trading.extensions import release
from vector_trading.services import js_plugins, plugin_datasets, plugin_profiles
from vector_trading.services import plugin_manager as pm
from vector_trading.services.plugin_sources import registry
from vector_trading.services.settings import Settings, load_settings

ME = "https://github.com/kimnt93"
SHARED = "https://github.com/EquitySI/community"
Files = dict[str, str]


# --------------------------------------------------------------------------- the plugins


def _at_root(files: Files) -> Files:
    return {name.lstrip("/"): text for name, text in files.items()}


def _execution(version: str, folder: str, name: str = "kimnt93.halves") -> Files:
    owner, slug = name.split(".")
    files = _exec_files(
        version, name=name, folder=folder, module=f"vth.community_{owner}.{slug}",
        algo=f"{owner}-{slug}",
    )  # fmt: skip
    return _at_root(files)


def _feed(version: str, folder: str) -> Files:
    module = "vth.community_kimnt93.feed"
    pyproject = PYPROJECT.format(version=version, packages=json.dumps([module]))
    pyproject = pyproject.replace("vth-data-fixture", "kimnt93.feed")
    pyproject = pyproject.replace("vth_data_fixture:", f"{module}:")
    code = f"{folder}/src/vth/community_kimnt93/feed/__init__.py"
    source = SOURCE.format(source_id="kimnt93-feed")
    return _at_root({f"{folder}/pyproject.toml": pyproject, code: source})


def _venue(version: str, folder: str) -> Files:
    pyproject = PYPROJECT.format(version=version, packages='["vth.community_kimnt93.venue"]')
    pyproject = pyproject.replace("vth-data-fixture", "kimnt93.venue")
    pyproject = pyproject.replace("vector_trading.sources", "vector_trading.connectors")
    pyproject = pyproject.replace(
        'fixture = "vth_data_fixture:FixtureSource"',
        'pkgfixture = "vth.community_kimnt93.venue:PkgFixtureLive"',
    ).replace('kind = "source"', 'kind = "connector"')
    code = f"{folder}/src/vth/community_kimnt93/venue/__init__.py"
    return _at_root({f"{folder}/pyproject.toml": pyproject, code: CONNECTOR.format(extra="")})


@dataclass(frozen=True)
class Plugin:
    """One plugin: its shape, the name of its own repository, the name the commands say, how a
    person reads its kind, and its files of a version in a folder."""

    shape: release.Shape
    repo: str
    id: str
    kind: str
    write: Callable[[str, str], Files]

    @property
    def url(self) -> str:
        return f"{ME}/{self.repo}"

    @property
    def typed(self) -> str:
        return f"kimnt93/{self.repo}"

    def source(self, version: str) -> Files:
        """The files of ``version`` as they are kept today: in ``src/``, a package beside it."""
        return self.write(version, "" if self.shape == "package" else "src")


PLUGINS = {
    "page": Plugin("page", "demo", "kimnt93/demo", "page", _page),
    "profile": Plugin("profile", "simple-spot", "kimnt93/simple-spot", "profile", _profile),
    "recipe": Plugin("recipe", "majors-1d", "kimnt93/majors-1d", "dataset", _dataset),
    "feed": Plugin("package", "feed", "kimnt93.feed", "dataset", _feed),
    "execution": Plugin("package", "halves", "kimnt93.halves", "execution", _execution),
    "connector": Plugin("package", "venue", "kimnt93.venue", "connector", _venue),
}
PAGE, PROFILE, RECIPE = PLUGINS["page"], PLUGINS["profile"], PLUGINS["recipe"]
FEED, EXECUTION = PLUGINS["feed"], PLUGINS["execution"]
EVERY = pytest.mark.parametrize("plugin", PLUGINS.values(), ids=PLUGINS)
THREE = pytest.mark.parametrize("plugin", [PAGE, PROFILE, EXECUTION], ids=lambda p: p.shape)


# --------------------------------------------------------------------------- the machine


@dataclass
class Builder(Pip):
    """The fake pip for an address (a folder of it or its root) and for a local folder."""

    repos: dict[str, Path] = field(default_factory=dict)

    def build(self, requirement: str, into: Path) -> None:
        source = self.tmp / f"built-from-{len(self.calls)}"
        direct: dict[str, Any]
        if " @ git+" in requirement:
            url, _, rest = requirement.partition(" @ git+")[2].rpartition("@")
            commit, _, folder = rest.partition("#subdirectory=")
            assert commit.endswith("^0") and rest != f"{commit}#subdirectory=", requirement
            commit = commit.removesuffix("^0")
            tar = subprocess.run(
                [GIT, "-C", str(self.repos[url]), "archive", commit],
                capture_output=True, check=True, timeout=60,
            )  # fmt: skip
            with tarfile.open(fileobj=io.BytesIO(tar.stdout)) as archived:
                archived.extractall(source, filter="data")
            source = source / folder
            pinned = {"vcs": "git", "commit_id": commit, "requested_revision": f"{commit}^0"}
            direct = {
                "url": url,
                "vcs_info": pinned,
                **({"subdirectory": folder} if folder else {}),
            }
        else:
            source = Path(requirement)
            assert source.is_absolute(), requirement
            direct = {"url": source.as_uri(), "dir_info": {}}
        project = tomllib.loads((source / "pyproject.toml").read_text())["project"]
        shutil.copytree(source / "src", into, dirs_exist_ok=True)
        info = into / f"{project['name'].replace('.', '_')}-{project['version']}.dist-info"
        info.mkdir()
        (info / "METADATA").write_text(
            f"Metadata-Version: 2.1\nName: {project['name']}\nVersion: {project['version']}\n"
        )
        code = sorted(p.relative_to(source / "src") for p in (source / "src").rglob("*.py"))
        (info / "RECORD").write_text("".join(f"{path.as_posix()},,\n" for path in code))
        groups = project["entry-points"].items()
        lines = [f"[{g}]\n" + "".join(f"{k} = {v}\n" for k, v in e.items()) for g, e in groups]
        (info / "entry_points.txt").write_text("\n".join(lines))
        (info / "direct_url.json").write_text(json.dumps(direct))


@dataclass
class Machine:
    """One machine and the addresses it can reach."""

    tmp: Path
    settings: Settings
    pip: Builder
    asked: list[str] = field(default_factory=list)

    def repository(self, url: str) -> Path:
        """A new repository at ``url``."""
        path = self.tmp / f"host-{len(self.pip.repos)}"
        path.mkdir()
        assert _git(path, "init", "-q").returncode == 0
        self.pip.repos[url] = path
        return path

    def released(self, plugin: Plugin, prefix: str = "", url: str | None = None) -> dict[str, str]:
        """``plugin`` in a repository of its own, or in the folder ``prefix`` (``page/…/``) of the
        one at ``url``: ``v1.0.0`` has a version folder, ``v1.0.1`` (an annotated tag) ``src/``,
        ``v1.0.2`` is yanked, and an unrelated commit follows. The commit of each version."""
        repo = self.pip.repos.get(url or plugin.url) or self.repository(url or plugin.url)
        inside = {prefix + name: text for name, text in plugin.write("1.0.0", "1.0.0").items()}
        commits = {"1.0.0": _commit(repo, inside)}
        assert _git(repo, "tag", f"{prefix}v1.0.0").returncode == 0
        shutil.rmtree(repo / f"{prefix}1.0.0")
        for version in ("1.0.1", "1.0.2"):
            files = {prefix + name: text for name, text in plugin.source(version).items()}
            commits[version] = _commit(repo, files)
            assert _git(repo, "tag", "-a", "-m", "release", f"{prefix}v{version}").returncode == 0
        assert _git(repo, "tag", f"yanked/{prefix}v1.0.2").returncode == 0
        commits["head"] = _commit(repo, {"README.md": f"after {prefix or 'all'}\n"}, "docs")
        return commits

    def tree(self) -> dict[str, str]:
        """Every file that an install could write, by its digest. The lock is no state, and the
        review of a page that a dry run keeps installs nothing."""
        found = {}
        for top in ("vt", "js", "site", "githome"):
            for path in sorted((self.tmp / top).rglob("*")):
                if (
                    path.is_file()
                    and not path.name.endswith(".lock")
                    and path.parent.name != ".reviews"
                ):
                    name = path.relative_to(self.tmp).as_posix()
                    found[name] = hashlib.sha256(path.read_bytes()).hexdigest()
        return found

    def holds(self, plugin: Plugin) -> tuple[str, str | None] | None:
        """``(version, commit)`` of what is installed, after a look at its files."""
        if plugin.shape == "page":
            root = js_plugins.plugin_folder(js_plugins.plugins_root(), plugin.id)
            if not (root / "current.json").is_file():
                return None
            version = json.loads((root / "current.json").read_text())["version"]
            folder = js_plugins.version_folder(root, version)
            assert (folder / "index.html").read_text() == f"<p>{version}</p>\n"
            return version, json.loads((folder / "install.json").read_text())["commit"]
        if plugin.shape == "package":
            state = pm._state(self.pip.installed(plugin.id))
            return None if state is None else (state["version"], state["commit"])
        record: dict[str, Any] | None
        if plugin.shape == "profile":
            record = plugin_profiles.record_of(plugin.id)
            file = self.settings.profiles_dir / "my_spot.yaml"
            if record is not None:
                assert f"taker_fee_bps: {record['version'][-1]}.5" in file.read_text()
        else:
            record = plugin_datasets.record_of(plugin.id)
            file = self.settings.data_dir / f"{plugin.repo}.parquet"
        assert file.is_file() is (record is not None)
        return None if record is None else (record["version"], record["commit"])


@pytest.fixture
def machine(
    git_home: Path,  # noqa: F811
    vendor: Vendor,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Machine:
    monkeypatch.setenv(js_plugins.PLUGINS_DIR_ENV, str(tmp_path / "js"))
    monkeypatch.setenv("VT_HOME", str(tmp_path / "vt"))
    monkeypatch.setattr(runner, "_typed_local", lambda _args: True)
    monkeypatch.setattr(registry, "sources", lambda: ())  # no catalog: its hosts are never asked
    site = tmp_path / "site"
    site.mkdir()
    pip = Builder(tmp_path, site, tmp_path)
    settings = load_settings({"VT_HOME": str(tmp_path / "vt")}).ensure()
    made = Machine(tmp_path, settings, pip)
    real = pm._run

    def run(
        argv: list[str], *, timeout: float, cwd: Path | None = None,
        extra_env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:  # fmt: skip
        if argv[0] == "git":
            urls = [word for word in argv if word.startswith("https://")]
            made.asked += urls
            if argv[1:3] == ["ls-remote", "--get-url"]:  # no rewrite in the settings of git
                return subprocess.CompletedProcess(argv, 0, f"{urls[0]}\n", "")
            local = [pip.repos[w].as_uri() if w in pip.repos else w for w in argv]
            return real(local, timeout=timeout, cwd=cwd, extra_env=extra_env)
        if argv[1] == "-P":  # the real check child, which sees the fake site
            env = dict(extra_env or {})
            inherited = env.get("PYTHONPATH") or os.environ.get("PYTHONPATH")
            env["PYTHONPATH"] = os.pathsep.join(filter(None, [inherited, str(site)]))
            return real(argv, timeout=timeout, cwd=cwd, extra_env=env)
        return pip(argv, extra_env)

    monkeypatch.setattr(pm, "_run", run)
    monkeypatch.setattr(pm, "_install_mode", lambda: "pip_wheel")
    monkeypatch.setattr(pm, "_distribution", pip.installed)
    monkeypatch.setattr(
        pm, "_distributions", lambda: list(metadata.distributions(path=[str(site)]))
    )
    return made


def _ok(*args: str) -> tuple[dict[str, Any], str]:
    code, doc, written = _vth(*args)
    assert code == 0, written
    return doc["data"], written


def _refused(machine: Machine, *args: str) -> str:
    """The command is refused, and no file changed; what it said."""
    before = machine.tree()
    code, _doc, written = _vth(*args)
    assert code == 1, written
    assert machine.tree() == before
    return " ".join(written.split())


def _source_of(plugin: Plugin) -> dict[str, Any]:
    """The source that ``vth plugins list`` shows for ``plugin`` (``js-list`` for a page)."""
    if plugin.shape == "page":
        rows = [(item["plugin_id"], item) for item in _ok("js-list")[0]["installed"]]
    else:
        rows = [(item["name"], item) for item in _ok("list")[0]["items"]]
    items = [item for name, item in rows if name == plugin.id]
    assert len(items) == 1, items
    return dict(items[0]["source"])


def _pinned(plugin: Plugin, version: str) -> str:
    return f"is pinned {'to' if plugin.shape == 'page' else 'at'} {version}"


# --------------------------------------------------------------------------- from an address


@EVERY
def test_a_plugin_that_is_the_repository_goes_up_and_back(plugin: Plugin, machine: Machine) -> None:
    commits = machine.released(plugin)

    def now(version: str) -> tuple[str, str]:
        return version, commits[version]

    # the release with the old layout, by its version
    done, said = _ok("install", "--url", plugin.url, "--version", "1.0.0")
    assert (done["action"], done["name"], done["status"]) == ("install", plugin.id, "changed")
    assert done["after"] == {"version": "1.0.0", "commit": commits["1.0.0"]}
    assert machine.holds(plugin) == now("1.0.0")
    for line in (f"kind: {plugin.kind}", "version: 1.0.0", f"commit: {commits['1.0.0']}"):
        assert line in said, said
    # an update goes to the highest release that is not yanked, and then stays there
    done, _said = _ok("update", plugin.id)
    assert (done["status"], done["after"]["version"]) == ("changed", "1.0.1")
    assert machine.holds(plugin) == now("1.0.1")
    done, said = _ok("update", plugin.id)
    assert (done["status"], machine.holds(plugin)) == ("unchanged", now("1.0.1"))
    assert "has no release above 1.0.1" in said
    # the yanked one is only taken with the word
    assert "is yanked" in _refused(machine, "update", plugin.id, "--version", "1.0.2")
    assert "is yanked" in _refused(machine, "install", "--url", plugin.url, "--version", "1.0.2")
    # a pinned one moves only by --version, which may go back
    _ok("pin", plugin.id)
    assert _pinned(plugin, "1.0.1") in _refused(machine, "update", plugin.id)
    done, _said = _ok("update", plugin.id, "--version", "1.0.0")
    assert (done["status"], machine.holds(plugin)) == ("changed", now("1.0.0"))
    assert _pinned(plugin, "1.0.0") in _refused(machine, "update", plugin.id)
    # with the word it installs, and the next update says what it is
    _ok("update", plugin.id, "--version", "1.0.2", "--allow-yanked")
    assert machine.holds(plugin) == now("1.0.2")
    _ok("unpin", plugin.id)
    done, said = _ok("update", plugin.id)
    assert done["status"] == "unchanged" and "1.0.2 is yanked" in said
    # the record names the address; only that address was ever asked
    machine.asked.clear()
    assert _source_of(plugin)["kind"] == "git" and _source_of(plugin)["url"] == plugin.url
    assert machine.asked == []
    _ok("update", plugin.id)
    assert set(machine.asked) == {plugin.url}


@EVERY
def test_without_a_version_the_highest_release_is_taken(plugin: Plugin, machine: Machine) -> None:
    commits = machine.released(plugin)
    done, said = _ok("install", plugin.typed, "--url", plugin.url)
    assert done["after"] == {"version": "1.0.1", "commit": commits["1.0.1"]}
    assert "yanked" not in said and "has no release" not in said
    assert set(machine.asked) == {plugin.url}


@EVERY
def test_a_dry_run_says_what_it_is_and_installs_nothing(plugin: Plugin, machine: Machine) -> None:
    commits = machine.released(plugin)
    before = machine.tree()
    done, said = _ok("install", "--url", plugin.url, "--dry-run")
    assert done["status"] == "dry_run" and machine.tree() == before
    for line in (f"kind: {plugin.kind}", "version: 1.0.1", f"commit: {commits['1.0.1']}"):
        assert line in said, said
    assert plugin.id in said or plugin.typed in said
    hosts = "connect: " if plugin.shape == "page" else "hosts: "  # the word of its manifest
    for label in (hosts, "sends: ", "credentials: "):
        assert label in said, said


@THREE
def test_an_address_without_a_release_is_read_at_its_head(plugin: Plugin, machine: Machine) -> None:
    repo = machine.repository(plugin.url)
    first = _commit(repo, plugin.source("1.0.0"))
    done, said = _ok("install", "--url", plugin.url)
    assert done["after"] == {"version": "1.0.0", "commit": first}
    assert (
        f"{plugin.url} has no release (a tag such as v1.0.0): the newest commit is installed and "
        "cannot be rolled back by version"
    ) in said
    # once it has a higher release, an update moves to it
    second = _commit(repo, plugin.source("1.0.1"))
    assert _git(repo, "tag", "v1.0.1").returncode == 0
    _commit(repo, plugin.source("1.0.3"))
    done, said = _ok("update", plugin.id)
    assert done["after"] == {"version": "1.0.1", "commit": second}
    assert "has no release" not in said


@THREE
def test_a_commit_is_installed_and_then_followed(plugin: Plugin, machine: Machine) -> None:
    commits = machine.released(plugin)
    done, _said = _ok("install", "--url", plugin.url, "--commit", commits["1.0.0"])
    assert done["after"] == {"version": "1.0.0", "commit": commits["1.0.0"]}
    assert _ok("update", plugin.id)[0]["after"]["version"] == "1.0.1"
    back = _ok("update", plugin.id, "--commit", commits["1.0.0"])[0]
    assert back["after"] == {"version": "1.0.0", "commit": commits["1.0.0"]}
    # a commit that no branch and no tag holds is nobody's release
    repo = machine.pip.repos[plugin.url]
    assert _git(repo, "checkout", "-q", "--detach").returncode == 0
    lost = _commit(repo, {"README.md": "on no branch\n"})
    assert _git(repo, "checkout", "-q", "main").returncode == 0
    said = _refused(machine, "install", "--url", plugin.url, "--commit", lost)
    assert "branch" in said and "tag" in said


@THREE
def test_a_release_that_was_moved_is_refused(plugin: Plugin, machine: Machine) -> None:
    machine.released(plugin)
    _ok("install", "--url", plugin.url)
    repo = machine.pip.repos[plugin.url]
    _commit(repo, {**plugin.source("1.0.1"), "NOTES.md": "another commit of the same version\n"})
    assert _git(repo, "tag", "-f", "v1.0.1", "HEAD").returncode == 0
    text = (
        f"v1.0.1 of {plugin.url} was moved; remove the plugin and install it again if you trust "
        "the change"
    )
    for args in (
        ("update", plugin.id),
        ("update", plugin.id, "--version", "1.0.1"),
        ("install", "--url", plugin.url),
        ("install", "--url", plugin.url, "--version", "1.0.1"),
    ):
        assert text in _refused(machine, *args), args


# --------------------------------------------------------------------------- what is refused


@THREE
def test_a_tag_whose_manifest_states_another_version_is_refused(
    plugin: Plugin, machine: Machine
) -> None:
    repo = machine.repository(plugin.url)
    _commit(repo, plugin.source("1.0.1"))
    assert _git(repo, "tag", "v1.0.2").returncode == 0
    for more in ((), ("--version", "1.0.2"), ("--dry-run",)):
        said = _refused(machine, "install", "--url", plugin.url, *more)
        assert "1.0.2" in said and "1.0.1" in said, said


def test_two_plugins_in_one_place_are_refused_by_their_names(machine: Machine) -> None:
    repo = machine.repository(PAGE.url)
    _commit(repo, {**PAGE.source("1.0.0"), **PROFILE.source("1.0.0")})
    said = _refused(machine, "install", "--url", PAGE.url)
    assert "holds more than one plugin: src/vth-plugin.json, src/profile.yaml" in said
    said = _refused(machine, "install", PAGE.typed, "--path", str(repo))
    assert "holds more than one plugin: src/vth-plugin.json, src/profile.yaml" in said


def test_an_address_without_a_plugin_says_what_was_looked_for(machine: Machine) -> None:
    commit = _commit(machine.repository(PAGE.url), {"README.md": "nothing here\n"})
    said = _refused(machine, "install", "--url", PAGE.url)
    assert f"no plugin in the root of {PAGE.url} at {commit}: looked for" in said
    assert "name its folder with --folder" in said


@EVERY
def test_a_name_of_equitysi_is_refused_from_any_other_address(
    plugin: Plugin, machine: Machine
) -> None:
    machine.released(plugin)
    name = f"equitysi/{plugin.repo}"
    said = _refused(machine, "install", name, "--url", plugin.url)
    assert f"{name} is a name of EquitySI; this address is not theirs" in said


def test_a_package_that_calls_itself_equitysi_is_refused(machine: Machine) -> None:
    url = f"{ME}/exec"
    _commit(machine.repository(url), _execution("1.0.0", "", "equitysi.halves"))
    for name in ((), ("equitysi/halves",), ("kimnt93/halves",)):
        said = _refused(machine, "install", *name, "--url", url)
        assert "this address is not theirs" in said or "not kimnt93/halves" in said, said


def test_a_folder_of_a_shared_repository_belongs_to_the_owner_it_names(machine: Machine) -> None:
    prefix = "page/kimnt93/demo"
    commits = machine.released(PAGE, f"{prefix}/", SHARED)
    machine.released(PROFILE, "profile/kimnt93/simple-spot/", SHARED)
    shared = ("--url", SHARED, "--folder", prefix)
    said = _refused(machine, "install", "equitysi/demo", *shared)
    assert f"{prefix} is a plugin of kimnt93, not equitysi/demo" in said
    done, _said = _ok("install", *shared)
    assert (done["name"], done["after"]["version"]) == ("kimnt93/demo", "1.0.1")
    assert machine.holds(PAGE) == ("1.0.1", commits["1.0.1"])
    assert _source_of(PAGE)["folder"] == prefix
    # the tags of its own folder are its releases, also for an update
    assert _ok("update", "kimnt93/demo", "--version", "1.0.0")[0]["after"]["version"] == "1.0.0"
    assert _ok("update", "kimnt93/demo")[0]["after"]["version"] == "1.0.1"
    # a folder of another kind, or none at all, is no plugin of that name
    assert "no plugin in page/kimnt93" in _refused(
        machine, "install", "--url", SHARED, "--folder", "page/kimnt93"
    )
    assert "no plugin in the root" in _refused(machine, "install", "--url", SHARED)


def test_equitysi_installs_its_own_folder(machine: Machine) -> None:
    prefix = "profile/equitysi/simple-spot"
    machine.released(PROFILE, f"{prefix}/", SHARED)
    done, _said = _ok("install", "--url", SHARED, "--folder", prefix)
    assert (done["name"], done["after"]["version"]) == ("equitysi/simple-spot", "1.0.1")


def test_another_host_needs_the_name_and_says_what_it_cannot_show(machine: Machine) -> None:
    url = "https://git.example.test/kimnt93/demo"
    machine.released(PAGE, url=url)
    assert "give the name of the plugin too" in _refused(machine, "install", "--url", url)
    done, said = _ok("install", "kimnt93/demo", "--url", url)
    assert done["name"] == "kimnt93/demo"
    assert "nothing at this address shows that it is a plugin of kimnt93" in said
    assert set(machine.asked) == {url}


def test_a_name_that_is_not_the_one_of_the_plugin_is_refused(machine: Machine) -> None:
    for plugin in (PAGE, EXECUTION):
        machine.released(plugin)
        said = _refused(machine, "install", "kimnt93/other", "--url", plugin.url)
        assert "not kimnt93/other" in said


@THREE
@pytest.mark.parametrize("bad", ["link", "submodule", "lfs"])
def test_the_checks_of_the_files_hold_at_the_root_of_a_repository(
    plugin: Plugin, bad: str, machine: Machine
) -> None:
    repo = machine.repository(plugin.url)
    files = plugin.source("1.0.0")
    beside = {"page": "src/index.html", "profile": "src/profile.yaml"}.get(
        plugin.shape, "src/vth/community_kimnt93/halves/__init__.py"
    )
    if bad == "submodule":
        files[".gitmodules"] = '[submodule "x"]\n\tpath = x\n\turl = https://other.example.test/x\n'
    if bad == "lfs":
        files[".gitattributes"] = "src/** filter=lfs diff=lfs merge=lfs -text\n"
    _commit(repo, files)
    if bad == "link":
        (repo / beside).unlink()
        (repo / beside).symlink_to("/etc/hostname")
        assert _git(repo, "add", "-A").returncode == 0
        assert _git(repo, "commit", "-q", "-m", "a link").returncode == 0
    said = _refused(machine, "install", "--url", plugin.url)
    assert {"link": "link", "submodule": "submodule", "lfs": "LFS"}[bad] in said, said
    assert set(machine.asked) == {plugin.url}


def test_a_package_that_brings_its_own_build_is_refused(machine: Machine) -> None:
    files = EXECUTION.source("1.0.0")
    files["setup.py"] = "raise SystemExit('this ran')\n"
    _commit(machine.repository(EXECUTION.url), files)
    assert "setup.py" in _refused(machine, "install", "--url", EXECUTION.url)
    assert machine.pip.calls == []


@pytest.mark.parametrize(
    ("args", "text"),
    [
        (("--url", PAGE.url, "--path", "/x"), "exactly one of --url and --path"),
        (("--path", "/x", "--version", "1.0.0"), "a folder holds one version"),
        (("--path", "/x", "--folder", "a"), "work only with a git URL"),
        (("--url", PAGE.url, "--version", "1.0.0", "--commit", "a" * 40), "not both"),
        (("--url", PAGE.url, "--folder", "../x"), "--folder must be a folder of the repository"),
        (("--url", "http://github.com/kimnt93/demo"), "https"),
        (("--url", "ssh://git@github.com/kimnt93/demo"), "https"),
        (("--url", "file:///x/y"), "https"),
        (("demo", "--url", PAGE.url), "is called demo, not demo"),
        ((), "give the name of a plugin, --url, --path, --starter or --missing"),
    ],
)
def test_a_command_that_makes_no_sense_is_refused(
    args: tuple[str, ...], text: str, machine: Machine
) -> None:
    machine.released(PAGE)
    said = _refused(machine, "install", *args)
    assert text in said or "full id <owner>/<name>" in said, said


# --------------------------------------------------------------------------- from a local folder


def _write(folder: Path, files: Files) -> Path:
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text)
    return folder


@EVERY
def test_a_local_folder_goes_up_and_back(plugin: Plugin, machine: Machine, tmp_path: Path) -> None:
    work = _write(tmp_path / "work", plugin.write("1.0.0", "1.0.0"))
    old = work / "1.0.0"
    done, said = _ok("install", plugin.typed, "--path", str(old))
    assert (done["name"], done["after"]["version"]) == (plugin.id, "1.0.0")
    assert f"kind: {plugin.kind}" in said
    assert machine.holds(plugin) == ("1.0.0", None)
    word = "path" if plugin.shape == "page" else "folder"  # as js-list has always said it
    source = _source_of(plugin)
    assert (source["kind"], source["path"]) == (word, str(old))
    assert _ok("update", plugin.id)[0]["after"]["version"] == "1.0.0"
    # the same plugin as it is kept today, and the folder read again
    _write(work, plugin.source("1.0.1"))
    assert _ok("install", plugin.typed, "--path", str(work))[0]["after"]["version"] == "1.0.1"
    _write(work, plugin.source("1.0.2"))
    assert _ok("update", plugin.id)[0]["after"]["version"] == "1.0.2"
    assert machine.holds(plugin) == ("1.0.2", None)
    # pinned: only by --version, and then the folder must hold that version
    _ok("pin", plugin.id)
    _write(work, plugin.source("1.0.1"))
    assert _pinned(plugin, "1.0.2") in _refused(machine, "update", plugin.id)
    assert "holds 1.0.1, not 1.0.0" in _refused(machine, "update", plugin.id, "--version", "1.0.0")
    assert _ok("update", plugin.id, "--version", "1.0.1")[0]["after"]["version"] == "1.0.1"
    assert _ok("install", plugin.typed, "--path", str(old))[0]["after"]["version"] == "1.0.0"
    assert machine.holds(plugin) == ("1.0.0", None)
    assert machine.asked == []


def test_a_folder_of_a_package_says_its_name_and_any_other_needs_one(
    machine: Machine, tmp_path: Path
) -> None:
    feed = _write(tmp_path / "feed", FEED.source("1.0.0"))
    assert _ok("install", "--path", str(feed))[0]["name"] == "kimnt93.feed"
    for plugin in (PAGE, PROFILE, RECIPE):
        folder = _write(tmp_path / plugin.repo, plugin.source("1.0.0"))
        for name in ((), (plugin.repo,)):
            said = _refused(machine, "install", *name, "--path", str(folder))
            assert "give the full id <owner>/<name>" in said, said


@THREE
def test_a_link_in_a_local_folder_is_refused(
    plugin: Plugin, machine: Machine, tmp_path: Path
) -> None:
    work = _write(tmp_path / "work", plugin.source("1.0.0"))
    manifest = work / release.manifest_path(
        plugin.shape, "" if plugin.shape == "package" else "src"
    )
    manifest.rename(tmp_path / "elsewhere")
    manifest.symlink_to(tmp_path / "elsewhere")
    assert "link" in _refused(machine, "install", plugin.typed, "--path", str(work))


# --------------------------------------------------------------------------- one source, one plugin


def test_the_same_id_from_another_address_is_a_new_install(machine: Machine) -> None:
    other = "https://git.example.test/kimnt93/simple-spot"
    machine.released(PROFILE)
    commits = machine.released(PROFILE, url=other)
    _ok("install", "--url", PROFILE.url)
    done, _said = _ok("install", PROFILE.typed, "--url", other)
    assert done["status"] == "changed" and _source_of(PROFILE)["url"] == other
    assert machine.holds(PROFILE) == ("1.0.1", commits["1.0.1"])


def test_the_page_commands_read_an_address_the_same_way(machine: Machine) -> None:
    commits = machine.released(PAGE)
    machine.released(PROFILE)
    assert _ok("js-install", PAGE.typed, "--url", PAGE.url)[0]["after"]["version"] == "1.0.1"
    assert _ok("js-update", PAGE.typed, "--to", "1.0.0")[0]["after"]["version"] == "1.0.0"
    assert machine.holds(PAGE) == ("1.0.0", commits["1.0.0"])
    said = _refused(machine, "js-install", PROFILE.typed, "--url", PROFILE.url)
    assert "holds a profile, not a page: use vth plugins install" in said
