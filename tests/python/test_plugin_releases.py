"""The releases of a repository address (``services/plugin_sources/releases.py``, Spec 37 section
4.1): what an answer of ``git ls-remote`` means, which commit an install and an update take, where
the plugin is in it and what it is called. Text in, a choice or a refusal out; the property tests of
the same rules are ``tests/logic/test_release_rules.py``."""

from __future__ import annotations

import subprocess
from typing import Any

import pytest

from vector_trading.errors import ConfigError, DataError
from vector_trading.services import plugin_manager as pm
from vector_trading.services.plugin_sources import releases
from vector_trading.services.plugin_sources.releases import Chosen, Releases

A, B, C, D = ("a" * 40, "b" * 40, "c" * 40, "d" * 40)
URL = "https://github.com/kimnt93/demo"
SHARED = "https://github.com/EquitySI/community"


def _answer(*lines: tuple[str, str]) -> str:
    return "".join(f"{commit}\t{ref}\n" for commit, ref in lines)


# ----------------------------------------------------------------------------- what is a release


def test_a_lightweight_and_an_annotated_tag() -> None:
    text = _answer(
        (C, "HEAD"),
        (A, "refs/tags/v1.0.0"),
        (D, "refs/tags/v1.0.1"),  # the tag object
        (B, "refs/tags/v1.0.1^{}"),  # the commit it stands for
    )
    assert releases.parse(text, "") == Releases(C, {"1.0.0": A, "1.0.1": B})
    turned = "\n".join(reversed(text.splitlines()))
    assert releases.parse(turned, "") == Releases(C, {"1.0.0": A, "1.0.1": B})


def test_a_yanked_tag_takes_its_release_back() -> None:
    text = _answer(
        (A, "refs/tags/v1.0.0"),
        (D, "refs/tags/yanked/v1.0.0"),
        (A, "refs/tags/yanked/v1.0.0^{}"),
        (B, "refs/tags/yanked/v2.0.0"),
    )
    found = releases.parse(text, "")
    assert (dict(found.tags), found.yanked) == ({"1.0.0": A}, {"1.0.0", "2.0.0"})
    assert found.versions() == ["1.0.0"] and found.versions(stable=True) == []


@pytest.mark.parametrize(
    "ref",
    [
        "refs/tags/1.0.1", "refs/tags/v1.0", "refs/tags/v1.0.1.2", "refs/tags/v1.0.1+build",
        "refs/tags/release-v1.0.1", "refs/tags/page/kimnt93/x/v1.0.1", "refs/heads/v1.0.1",
        "refs/remotes/origin/v1.0.1", "refs/remotes/origin/HEAD",
        "refs/remotes/o/refs/tags/v1.0.1", "refs/tags/v1.0.1-", "refs/tags/v99999999999.0.0",
    ],
)  # fmt: skip
def test_any_other_ref_is_no_release(ref: str) -> None:
    text = _answer((C, "HEAD"), (A, "refs/tags/v1.0.0"), (B, ref))
    assert releases.parse(text, "") == Releases(C, {"1.0.0": A})


def test_only_the_tags_of_the_folder_count() -> None:
    folder = "page/kimnt93/x"
    text = _answer(
        (A, "refs/tags/v3.0.0"),
        (B, "refs/tags/page/kimnt93/x/v1.0.0"),
        (C, "refs/tags/page/kimnt93/x2/v2.0.0"),
        (C, "refs/tags/other/page/kimnt93/x/v2.0.0"),
        (D, "refs/tags/yanked/page/kimnt93/x2/v1.0.0"),
    )
    assert releases.parse(text, folder) == Releases(None, {"1.0.0": B})
    assert releases.patterns(folder) == [
        "HEAD", "refs/tags/page/kimnt93/x/v*", "refs/tags/yanked/page/kimnt93/x/v*",
    ]  # fmt: skip
    assert releases.patterns("") == ["HEAD", "refs/tags/v*", "refs/tags/yanked/v*"]


def test_lines_that_are_no_refs_are_nothing() -> None:
    assert releases.parse("warning: hello\n\nabc\tHEAD\n", "") == Releases(None, {})


def _run_answers(monkeypatch: pytest.MonkeyPatch, code: int, out: str, err: str = "") -> list[Any]:
    calls: list[Any] = []

    def run(argv: list[str], *, timeout: float, **_kw: Any) -> subprocess.CompletedProcess[str]:
        calls.append((argv, timeout))
        return subprocess.CompletedProcess(argv, code, out, err)

    monkeypatch.setattr(pm, "_run", run)
    return calls


def test_the_address_is_asked_once(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _run_answers(monkeypatch, 0, _answer((A, "HEAD")))
    assert releases.read(URL, "") == Releases(A, {})
    asked = ["git", "ls-remote", "--exit-code", URL, "HEAD", "refs/tags/v*", "refs/tags/yanked/v*"]
    assert calls == [(asked, 30.0)]


def test_an_answer_that_is_too_long_or_a_redirect_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(releases, "ANSWER_LIMIT", 100)
    _run_answers(monkeypatch, 0, _answer(*[(A, "refs/tags/v1.0.0")] * 3))
    with pytest.raises(DataError, match="names more tags than vth reads; nothing was changed"):
        releases.read(URL, "")
    _run_answers(monkeypatch, 128, "", "fatal: The requested URL returned error: 301\n")
    with pytest.raises(DataError, match="does not follow redirects"):
        releases.read(URL, "")


@pytest.mark.parametrize("folder", ["x", "page/kimnt93/x", "a/b/c/1.0.0", "Tools/my_page", "v1"])
def test_a_folder_has_one_to_four_plain_parts(folder: str) -> None:
    assert releases.check_folder(folder) == folder


@pytest.mark.parametrize(
    "folder",
    ["", ".", "..", "a/..", "a//b", "/a", "a/", "a/b/c/d/e", ".github", "-x", "a b", "a\\b", "a\n",
     "é", "yanked", "yanked/x", "a/*", "a" * 101],
)  # fmt: skip
def test_any_other_folder_is_refused(folder: str) -> None:
    with pytest.raises(ConfigError, match="--folder must be a folder of the repository"):
        releases.check_folder(folder)


# --------------------------------------------------------------------------- which commit: install

FOUND = Releases(D, {"1.0.0": A, "1.0.1": B, "2.0.0-rc.1": C})


def test_an_install_takes_the_highest_release() -> None:
    assert releases.choose(FOUND, URL) == Chosen(B, "1.0.1", "release")
    assert releases.choose(FOUND, URL, version="latest") == Chosen(B, "1.0.1", "release")
    many = Releases(D, {"1.0.9": A, "1.0.10": B})
    assert releases.choose(many, URL).version == "1.0.10"


def test_a_prerelease_is_only_taken_by_name() -> None:
    assert releases.choose(FOUND, URL, version="2.0.0-rc.1") == Chosen(C, "2.0.0-rc.1", "release")
    only = Releases(D, {"2.0.0-rc.1": C})
    assert releases.choose(only, URL) == Chosen(D, None, "head")


def test_a_version_that_is_not_there_names_the_five_newest() -> None:
    many = Releases(D, {f"1.0.{n}": A for n in range(8)})
    with pytest.raises(ConfigError) as error:
        releases.choose(many, URL, version="3.0.0")
    assert str(error.value) == (
        f"{URL} has no release 3.0.0 (a tag such as v1.0.0); the newest are 1.0.7, 1.0.6, 1.0.5, "
        "1.0.4, 1.0.3"
    )
    with pytest.raises(ConfigError, match="it has no release"):
        releases.choose(Releases(D, {}), URL, version="3.0.0")


def test_a_yanked_release_needs_the_version_and_the_word() -> None:
    found = Releases(D, FOUND.tags, frozenset({"1.0.1"}))
    assert releases.choose(found, URL) == Chosen(A, "1.0.0", "release")
    assert releases.choose(found, URL, allow_yanked=True) == Chosen(A, "1.0.0", "release")
    with pytest.raises(ConfigError, match=r"1.0.1 of .* is yanked; .* --allow-yanked"):
        releases.choose(found, URL, version="1.0.1")
    named = releases.choose(found, URL, version="1.0.1", allow_yanked=True)
    assert named == Chosen(B, "1.0.1", "release")


def test_the_head_or_a_commit_is_no_way_around_a_yank() -> None:
    found = Releases(B, {"1.0.1": B}, frozenset({"1.0.1"}))
    for commit in (None, B):
        with pytest.raises(ConfigError, match=f"the commit {B} is the release 1.0.1, which is"):
            releases.choose(found, URL, commit=commit, allow_yanked=True)


def test_a_commit_and_the_head_of_an_address_without_a_release() -> None:
    assert releases.choose(FOUND, URL, commit=D) == Chosen(D, None, "commit")
    assert releases.choose(FOUND, URL, commit=A) == Chosen(A, "1.0.0", "commit")
    assert releases.choose(Releases(D, {}), URL) == Chosen(D, None, "head")
    with pytest.raises(DataError, match="named no default branch head"):
        releases.choose(Releases(None, {}), URL)
    with pytest.raises(ConfigError, match="give --version or --commit, not both"):
        releases.choose(FOUND, URL, commit=A, version="1.0.0")


# ---------------------------------------------------------------------------- which commit: update


def test_an_update_goes_to_the_highest_release_above() -> None:
    assert releases.choose_update(FOUND, URL, installed="1.0.0", at=A) == Chosen(
        B, "1.0.1", "release"
    )
    assert releases.choose_update(FOUND, URL, installed="1.0.1", at=B) is None
    # installed from a commit between two releases, or as pip writes a prerelease
    assert releases.choose_update(FOUND, URL, installed="1.0.2", at=D) is None
    for installed in ("1.0.0rc1", "1.0.1rc1", "0+unknown"):
        chosen = releases.choose_update(FOUND, URL, installed=installed, at=D)
        assert chosen == Chosen(B, "1.0.1", "release"), installed


def test_an_update_by_version_may_go_back() -> None:
    back = releases.choose_update(FOUND, URL, installed="1.0.1", at=B, version="1.0.0")
    assert back == Chosen(A, "1.0.0", "release")


def test_a_moved_release_is_refused() -> None:
    text = (
        f"v1.0.1 of {URL} was moved; remove the plugin and install it again if you trust the change"
    )
    for version in (None, "1.0.1"):
        with pytest.raises(ConfigError) as error:
            releases.choose_update(FOUND, URL, installed="1.0.1", at=D, version=version)
        assert str(error.value) == text
    # a higher release is no moved one: the old commit is left behind
    chosen = releases.choose_update(FOUND, URL, installed="1.0.0", at=D)
    assert chosen == Chosen(B, "1.0.1", "release")


def test_an_address_without_a_release_is_followed_at_its_head() -> None:
    chosen = releases.choose_update(Releases(D, {}), URL, installed="1.0.0", at=A)
    assert chosen == Chosen(D, None, "head")


def test_an_update_never_goes_down_when_the_installed_version_is_yanked() -> None:
    found = Releases(D, FOUND.tags, frozenset({"1.0.1"}))
    assert releases.choose_update(found, URL, installed="1.0.1", at=B) is None


# ----------------------------------------------------------------------------- where the plugin is


@pytest.mark.parametrize(
    ("held", "expected"),
    [
        (["src/vth-plugin.json", "src/index.html", "README.md"], ("page", "src")),
        (["src/profile.yaml"], ("profile", "src")),
        (["src/dataset.json"], ("recipe", "src")),
        (["pyproject.toml", "src/x/__init__.py"], ("package", "")),
        (["1.0.0/vth-plugin.json"], ("page", "1.0.0")),
        (["1.0.0/profile.yaml", "1.0.1/profile.yaml"], ("profile", "1.0.0")),
        (["1.0.0/pyproject.toml"], ("package", "1.0.0")),
        # the new layout wins over a version folder that is still there
        (["src/dataset.json", "1.0.0/dataset.json"], ("recipe", "src")),
    ],
)
def test_the_manifest_says_the_kind(held: list[str], expected: tuple[str, str]) -> None:
    assert releases.locate(held, where="x", version="1.0.0") == expected


def test_a_page_may_be_the_folder_itself() -> None:
    held = ["vth-plugin.json", "index.html"]
    assert releases.locate(held, where="x", version=None, own_folder=True) == ("page", "")
    with pytest.raises(ConfigError, match=r"no plugin in x: looked for src/vth-plugin.json"):
        releases.locate(held, where="x", version=None)
    with pytest.raises(ConfigError, match="no plugin in x"):
        releases.locate(["profile.yaml"], where="x", version=None, own_folder=True)
    local = releases.locate(
        ["profile.yaml"], where="x", version=None, own_folder=True, any_kind=True
    )
    assert local == ("profile", "")


def test_no_plugin_and_two_plugins_are_refused() -> None:
    with pytest.raises(ConfigError) as error:
        releases.locate(["README.md", "1.0.1/profile.yaml"], where="x", version="1.0.0", hint="; h")
    assert str(error.value) == (
        "no plugin in x: looked for src/vth-plugin.json, src/profile.yaml, src/dataset.json, "
        "src/execution-profile.yaml, pyproject.toml, and the same files in 1.0.0/; h"
    )
    with pytest.raises(ConfigError) as error:
        releases.locate(["src/profile.yaml", "pyproject.toml"], where="x", version=None)
    assert str(error.value) == "x holds more than one plugin: src/profile.yaml, pyproject.toml"


# ------------------------------------------------------------------------------- whose plugin it is


def _copy(url: str, folder: str = "", typed: str | None = None, stated: str | None = None) -> Any:
    return releases.identify(url, folder, typed, stated, package=False)


def _package(url: str, stated: str, folder: str = "", typed: str | None = None) -> Any:
    return releases.identify(url, folder, typed, stated, package=True)


def test_a_github_address_says_whose_it_is() -> None:
    assert _copy(URL, stated="demo") == ("kimnt93/demo", None)
    assert _copy("https://github.com/KimNT93/Majors-1d.git") == ("kimnt93/majors-1d", None)
    assert _copy(URL, "tools/my-page") == ("kimnt93/my-page", None)
    assert _package(URL, "kimnt93.ppo") == ("kimnt93.ppo", None)
    assert _copy("https://github.com/equitysi/demo", stated="demo") == ("equitysi/demo", None)


def test_another_host_needs_a_name_and_says_that_nothing_shows_the_owner() -> None:
    url = "https://git.example.test/kimnt93/demo"
    for found in (lambda: _copy(url, stated="demo"), lambda: _package(url, "kimnt93.demo")):
        with pytest.raises(ConfigError, match="give the name of the plugin too, in full"):
            found()
    plugin_id, said = _copy(url, typed="kimnt93/demo", stated="demo")
    assert plugin_id == "kimnt93/demo"
    assert said == "kimnt93/demo: nothing at this address shows that it is a plugin of kimnt93"
    assert _package(url, "kimnt93.demo", typed="kimnt93/demo")[0] == "kimnt93.demo"


def test_a_name_that_is_not_the_one_of_the_manifest_is_refused() -> None:
    with pytest.raises(ConfigError, match="is called demo, not kimnt93/other"):
        _copy(URL, typed="kimnt93/other", stated="demo")
    with pytest.raises(ConfigError, match=r"is called kimnt93.demo, not kimnt93/other"):
        _package(URL, "kimnt93.demo", typed="kimnt93/other")
    with pytest.raises(ConfigError, match="give the full id <owner>/<name>"):
        _copy(URL, typed="demo", stated="demo")
    with pytest.raises(ConfigError, match="which is not a name of kimnt93"):
        _package(URL, "someone.demo")


def test_the_exact_name_of_a_package_is_a_name() -> None:
    assert _package(URL, "vth-data-bybit", typed="vth-data-bybit") == ("vth-data-bybit", None)
    assert _package(URL, "my-feed") == ("my-feed", None)
    with pytest.raises(ConfigError, match="is a name of EquitySI; this address is not theirs"):
        _package(URL, "vth-data-bybit")


def test_a_name_of_equitysi_needs_an_address_of_equitysi() -> None:
    for url in (URL, "https://github.com/equitysi-x/demo", "https://git.example.test/EquitySI/demo",
                "https://github.com.example.test/EquitySI/demo"):  # fmt: skip
        with pytest.raises(ConfigError) as error:
            _copy(url, typed="equitysi/demo", stated="demo")
        assert str(error.value) == "equitysi/demo is a name of EquitySI; this address is not theirs"
        with pytest.raises(ConfigError, match="this address is not theirs"):
            _package(url, "equitysi.demo", typed="equitysi/demo")


def test_a_folder_of_a_shared_repository_says_the_owner() -> None:
    folder = "page/kimnt93/x"
    assert _copy(SHARED, folder, stated="x") == ("kimnt93/x", None)
    assert _copy(SHARED, folder, "kimnt93/x", "x") == ("kimnt93/x", None)
    with pytest.raises(ConfigError) as error:
        _copy(SHARED, folder, "equitysi/x", "x")
    assert str(error.value) == "page/kimnt93/x is a plugin of kimnt93, not equitysi/x"
    assert _copy(SHARED, "page/equitysi/x", stated="x") == ("equitysi/x", None)
    # a shared repository of somebody else has no plugin of EquitySI either
    with pytest.raises(ConfigError, match="this address is not theirs"):
        _copy("https://github.com/someone/all", "page/equitysi/x", stated="x")


def test_a_package_folder_of_a_stranger_never_holds_a_package_of_equitysi() -> None:
    folder = "dataset/kimnt93/bybit"
    for typed in (None, "vth-data-bybit"):
        with pytest.raises(ConfigError, match="holds the package vth-data-bybit, not kimnt93"):
            _package(SHARED, "vth-data-bybit", folder, typed)
    assert _package(SHARED, "vth-data-bybit", "dataset/equitysi/bybit") == ("vth-data-bybit", None)
    assert _package(SHARED, "kimnt93.ppo", "execution/kimnt93.ppo") == ("kimnt93.ppo", None)


def test_a_folder_of_equitysi_that_names_no_owner_gives_no_name_of_equitysi() -> None:
    with pytest.raises(ConfigError, match="the folder page/kimnt93 is not theirs"):
        _copy(SHARED, "page/kimnt93", stated="x")
