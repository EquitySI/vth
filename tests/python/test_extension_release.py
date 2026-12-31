"""Where a release keeps its files (``extensions/release.py``, Spec 41 section 15.7), the version
each manifest states, and the rule that a commit is on a branch or a tag of its repository.

The commit rule is shown with real git on a local ``file://`` repository in a throwaway ``HOME``
that serves any commit it holds (``uploadpack.allowAnySHA1InWant``), as a public host may. No
network.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fake_vendor import HOST, serve
from test_exec_profile_file import FUTURES
from test_plugin_manager import _git, git_home  # noqa: F401
from test_plugin_versions_python import EXEC, _commit, _exec_files

from vector_trading.errors import ConfigError, DataError
from vector_trading.extensions import release
from vector_trading.extensions.contracts import parse_dataset
from vector_trading.extensions.profile_file import parse_profile_file
from vector_trading.services import plugin_js, plugin_manager
from vector_trading.services import plugin_sources as rules

PAGE = json.dumps(
    {"schema": "vth.plugin.v1", "name": "demo", "title": "Demo", "version": "1.0.1",
     "entry": "index.html", "host_api": 1, "sends": "nothing"}
)  # fmt: skip


PROFILE = """\
schema: vth.profile.v2
version: 1.0.1
profile:
  market_id: my_spot
  kind: spot
  currency: USDT
  timezone: UTC
  trading_sessions: ["00:00-24:00"]
  trading_days_per_year: 365
  allow_short: false
  lot_size: 0.00001
  taker_fee_bps: 5.0
"""
RECIPE = {
    "schema": "vth.dataset.v2",
    "version": "1.0.1",
    "requests": [
        {
            "source": "binance",
            "market": "spot-usdt",
            "interval": "1d",
            "start": "2024-01-01",
            "symbols": ["AAAUSDT"],
        }
    ],
    "hosts": [f"https://{HOST}"],
    "sends": "the symbols and the interval",
}


# --------------------------------------------------------------------------- where the files are


@pytest.fixture(autouse=True)
def _source(monkeypatch: pytest.MonkeyPatch) -> None:
    """The source plugin of ``RECIPE`` is installed."""
    serve(monkeypatch, "binance")


@pytest.mark.parametrize(
    ("kind", "shape", "manifest"),
    [
        ("js", "page", "src/vth-plugin.json"),
        ("profile", "profile", "src/profile.yaml"),
        ("execution-profile", "execution-profile", "src/execution-profile.yaml"),
        ("dataset", "recipe", "src/dataset.json"),
        ("source", "package", "pyproject.toml"),
        ("execution", "package", "pyproject.toml"),
        ("connector", "package", "pyproject.toml"),
    ],
)
def test_each_kind_has_one_shape_and_one_manifest(kind: str, shape: str, manifest: str) -> None:
    assert release.shape_of(kind) == shape
    assert release.MANIFEST_OF[release.shape_of(kind)] == manifest


@pytest.mark.parametrize("kind", ["page", "bot-template", "", "JS"])
def test_a_text_that_is_no_catalog_kind_has_no_shape(kind: str) -> None:
    with pytest.raises(ConfigError, match="kind must be one of"):
        release.shape_of(kind)


@pytest.mark.parametrize(
    ("prefix", "shape", "version_folder", "folder", "manifest"),
    [
        ("page/a1/x", "page", "page/a1/x/1.0.0", "page/a1/x/1.0.0", "page/a1/x/1.0.0/vth-plugin.json"),
        ("page/a1/x", "page", None, "page/a1/x/src", "page/a1/x/src/vth-plugin.json"),
        ("", "page", None, "src", "src/vth-plugin.json"),
        ("profile/a1/x", "profile", None, "profile/a1/x/src", "profile/a1/x/src/profile.yaml"),
        ("execution-profile/a1/x", "execution-profile", None, "execution-profile/a1/x/src",
         "execution-profile/a1/x/src/execution-profile.yaml"),
        ("dataset/a1/x", "recipe", None, "dataset/a1/x/src", "dataset/a1/x/src/dataset.json"),
        ("dataset/a1/x", "package", None, "dataset/a1/x", "dataset/a1/x/pyproject.toml"),
        ("dataset/a1/x", "package", "dataset/a1/x/1.0.0", "dataset/a1/x/1.0.0",
         "dataset/a1/x/1.0.0/pyproject.toml"),
        ("", "package", None, "", "pyproject.toml"),
    ],
)  # fmt: skip
def test_the_folder_an_install_reads(
    prefix: str, shape: release.Shape, version_folder: str | None, folder: str, manifest: str
) -> None:
    assert release.payload_folder(prefix, shape, version_folder) == folder
    assert release.manifest_path(shape, folder) == manifest
    assert release.in_src(folder) is (version_folder is None and shape != "package")


def test_the_tag_of_a_release() -> None:
    assert release.release_tag("1.0.1", "page/equitysi/demo") == "page/equitysi/demo/v1.0.1"
    assert release.release_tag("1.0.1") == "v1.0.1"


# ------------------------------------------------------------------ the version a manifest states


@pytest.mark.parametrize(
    ("shape", "text"),
    [
        ("page", PAGE),
        ("profile", PROFILE),
        ("execution-profile", FUTURES.replace("version: 1.0.0", "version: 1.0.1")),
        ("recipe", json.dumps(RECIPE)),
        ("package", '[project]\nname = "x"\nversion = "1.0.1"\n'),
    ],
)
def test_the_manifest_of_each_shape_states_its_version(shape: release.Shape, text: str) -> None:
    assert release.stated_version(shape, text) == "1.0.1"


@pytest.mark.parametrize(
    ("shape", "text"),
    [
        ("page", "{"),
        ("page", "[]"),
        ("page", '{"version": 1}'),
        ("page", "[" * 200_000),
        ("profile", "a: ["),
        ("profile", "schema: vth.profile.v1"),
        ("profile", "version: 1.0"),
        ("execution-profile", "a: ["),
        ("execution-profile", FUTURES.replace("version: 1.0.0\n", "")),
        ("execution-profile", FUTURES.replace("version: 1.0.0", "version: 1.0")),
        ("recipe", '{"schema": "vth.dataset.v1"}'),
        ("package", "= x"),
        ("package", "project = 3"),
        ("package", '[project]\nname = "x"\ndynamic = ["version"]\n'),
        ("package", 'version = "1.0.1"'),
    ],
)
def test_a_manifest_without_a_readable_version_states_none(shape: release.Shape, text: str) -> None:
    assert release.stated_version(shape, text) is None


@pytest.mark.parametrize(
    ("stated", "shown"), [("1.0.2", "1.0.2"), (None, "no version"), ("1\n\x1b[2J", "1  [2J")]
)
def test_the_refusal_of_a_release_that_states_another_version(
    stated: str | None, shown: str
) -> None:
    found = release.other_version("equitysi/demo", "1.0.1", "a" * 40, stated)
    assert str(found) == (
        f"equitysi/demo 1.0.1: the release at {'a' * 40} states {shown}; nothing was changed"
    )


# ------------------------------------------- src/ of a profile and a recipe states its version


def test_a_profile_in_src_states_its_version() -> None:
    assert parse_profile_file(PROFILE, src=True).version == "1.0.1"
    former = "\n".join(row[2:] for row in PROFILE.splitlines()[3:])
    assert parse_profile_file(former).version is None


def test_a_recipe_in_src_states_its_version() -> None:
    assert parse_dataset(json.dumps(RECIPE), src=True).version == "1.0.1"
    former = {**RECIPE, "schema": "vth.dataset.v1"}
    del former["version"]
    assert parse_dataset(json.dumps(former)).version is None


@pytest.mark.parametrize("text", ["schema: vth.profile.v1\nprofile: {}\n", "id: demo\n"])
def test_a_former_profile_is_refused_in_src(text: str) -> None:
    with pytest.raises(ConfigError) as refused:
        parse_profile_file(text, src=True)
    assert "src/profile.yaml must state its version: use schema vth.profile.v2" in str(
        refused.value
    )


def test_a_former_recipe_is_refused_in_src() -> None:
    with pytest.raises(ConfigError) as refused:
        parse_dataset(json.dumps({**RECIPE, "schema": "vth.dataset.v1"}), src=True)
    assert "src/dataset.json must state its version: use schema vth.dataset.v2" in str(
        refused.value
    )


def test_the_new_schemas_are_refused_in_a_version_folder() -> None:
    with pytest.raises(ConfigError):
        parse_profile_file(PROFILE)
    with pytest.raises(ConfigError):
        parse_dataset(json.dumps(RECIPE))


@pytest.mark.parametrize("version", ["1.0", "v1.0.1", "", "\u0661.0.0"])
def test_src_needs_a_version_of_three_numbers(version: str) -> None:
    with pytest.raises(ConfigError, match="version"):
        parse_profile_file(PROFILE.replace("version: 1.0.1", f'version: "{version}"'), src=True)
    with pytest.raises(ConfigError, match="version"):
        parse_dataset(json.dumps({**RECIPE, "version": version}), src=True)


def test_src_has_exactly_the_keys_of_the_new_schemas() -> None:
    with pytest.raises(ConfigError, match="extra"):
        parse_profile_file(PROFILE + "extra: 1\n", src=True)
    with pytest.raises(ConfigError, match="must have exactly"):
        parse_dataset(json.dumps({**RECIPE, "extra": 1}), src=True)
    with pytest.raises(ConfigError, match="version"):
        parse_profile_file(PROFILE.replace("version: 1.0.1\n", ""), src=True)
    without = {k: v for k, v in RECIPE.items() if k != "version"}
    with pytest.raises(ConfigError, match="version"):
        parse_dataset(json.dumps(without), src=True)


# ------------------------------------------------- a commit is on a branch or a tag (real git)


@pytest.fixture
def serving(git_home: Path, tmp_path: Path) -> Path:  # noqa: F811
    """A repository whose host serves every commit it holds, also one on no branch and no tag."""
    repo = tmp_path / "community"
    repo.mkdir()
    assert _git(repo, "init", "-q").returncode == 0
    _git(repo, "config", "uploadpack.allowFilter", "true")
    _git(repo, "config", "uploadpack.allowAnySHA1InWant", "true")
    _commit(repo, {"README.md": "community\n"})
    return repo


def _loose(repo: Path) -> str:
    """A commit with a page and a package that no branch and no tag holds."""
    files = {
        "demo/vth-plugin.json": PAGE,
        "demo/index.html": "<html></html>",
        **_exec_files("1.0.1", folder="execution/equitysi/exec"),
    }
    commit = _commit(repo, files, "never on main")
    assert _git(repo, "reset", "-q", "--hard", "HEAD~1").returncode == 0
    assert _git(repo, "cat-file", "-e", commit).returncode == 0, "the repository still holds it"
    return commit


def _read_page(repo: Path, commit: str) -> str:
    where = {"url": repo.as_uri(), "commit": commit, "path": None, "folder": "demo"}
    with plugin_js._open("demo", **where) as it:
        return it.manifest.version


def _read_package(repo: Path, commit: str) -> str | None:
    return rules._inspect(
        plugin_manager.find(EXEC), url=repo.as_uri(), commit=commit, path=None,
        folder="execution/equitysi/exec",
    ).version  # fmt: skip


@pytest.mark.parametrize("read", [_read_page, _read_package], ids=["page", "package"])
def test_a_served_commit_on_no_branch_and_no_tag_is_refused(serving: Path, read) -> None:  # type: ignore[no-untyped-def]
    commit = _loose(serving)
    with pytest.raises(DataError) as refused:
        read(serving, commit)
    assert str(refused.value) == f"{serving.as_uri()} has no commit {commit} on a branch or tag"


@pytest.mark.parametrize("read", [_read_page, _read_package], ids=["page", "package"])
@pytest.mark.parametrize("ref", ["branch", "tag", "annotated tag", "below a branch"])
def test_the_same_commit_is_read_once_a_branch_or_a_tag_holds_it(  # type: ignore[no-untyped-def]
    serving: Path, read, ref: str
) -> None:
    commit = _loose(serving)
    made = {
        "branch": ["branch", "release", commit],
        "tag": ["tag", "v1.0.1", commit],
        "annotated tag": ["tag", "-a", "-m", "release", "v1.0.1", commit],
        "below a branch": ["merge", "-q", "--ff-only", commit],
    }[ref]
    assert _git(serving, *made).returncode == 0
    if ref == "below a branch":
        _commit(serving, {"README.md": "later\n"})
    assert read(serving, commit) == "1.0.1"
