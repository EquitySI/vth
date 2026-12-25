"""``vth plugins js-install --dry-run`` and the ``installed`` and ``reviews`` of ``js-list``
(Spec 41 section 9.3, the data of the JS plugin screens).

A dry run clones and checks a plugin and installs nothing: it keeps the manifest, the resolved
commit and the counts of the install checks in one small file under the vth home, replaced by the
next dry run of the same name and dropped by a real install. The tests use real ``file://`` git
repositories and real local folders with a throwaway ``HOME``; nothing reaches the network.
"""

# ruff: noqa: F811

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest
from test_plugin_manager import _git, _head, _repo, git_home  # noqa: F401
from test_plugin_manager_js import (
    FILES,
    MANIFEST,
    NAME,
    _cli,
    _commit,
    _install,
    _installed_root,
    _local,
    commands,  # noqa: F401
    home,  # noqa: F401
    repo,  # noqa: F401
)

from vector_trading.errors import ConfigError
from vector_trading.services import plugin_js, plugin_js_store, plugin_js_versions
from vector_trading.services import plugin_manager as pm

STAMP = "2026-12-14T09:30:00Z"
SIZE = sum(len(text.encode()) for text in FILES.values())
CHECKS = {
    "files": len(FILES), "bytes": SIZE, "limit_bytes": 5 * 1024 * 1024, "types_allowed": True,
    "symlinks": 0, "submodules": 0,
}  # fmt: skip


@pytest.fixture(autouse=True)
def clock(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    stamps = [STAMP]
    monkeypatch.setattr(plugin_js, "_now", lambda: stamps[0])
    monkeypatch.setattr(plugin_js_store, "_now", lambda: stamps[0])
    return stamps


def _reviews() -> list[dict[str, Any]]:
    reviews: list[dict[str, Any]] = plugin_js.js_list()["reviews"]
    return reviews


def _review_files() -> list[str]:
    root = _installed_root() / ".reviews"
    return sorted(p.name for p in root.iterdir()) if root.is_dir() else []


# ------------------------------------------------------------- the dry run keeps a review


def test_a_dry_run_installs_nothing_and_keeps_the_manifest_the_commit_and_the_counts(
    repo: Path, commands: Any, home: Path
) -> None:
    head = _head(repo)
    result, _ = commands(dry_run=True)
    assert result["status"] == "dry_run"
    assert not (_installed_root() / NAME).exists()
    assert plugin_js.js_list()["items"] == []
    assert plugin_js.js_list()["installed"] == []
    assert _review_files() == [f"equitysi.{NAME}.json"]
    assert _reviews() == [
        {
            "plugin_id": f"equitysi/{NAME}",
            "manifest": MANIFEST,
            "source": {"kind": "git", "url": repo.as_uri(), "folder": NAME},
            "commit": head,
            "staged_at": STAMP,
            "checks": CHECKS,
            "problems": [],
            "installed_version": None,
        }
    ]
    # the file is small and holds no cloned file
    kept = (_installed_root() / ".reviews" / f"equitysi.{NAME}.json").read_bytes()
    assert len(kept) < 5000
    assert "console.log" not in kept.decode()


def test_the_view_has_the_shape_of_the_screens_and_the_install_checks_are_in_the_installed_plugin(
    repo: Path, commands: Any, home: Path
) -> None:
    head = _head(repo)
    commands()
    view = plugin_js.js_list()
    assert list(view) == ["changes", "cli", "items", "installed", "reviews"]
    assert view["reviews"] == []
    (plugin,) = view["installed"]
    assert list(plugin) == [
        "plugin_id", "manifest", "source", "commit", "installed_at", "checks", "status", "error",
        "current", "pinned", "versions",
    ]  # fmt: skip
    assert plugin == {
        "plugin_id": f"equitysi/{NAME}",
        "manifest": MANIFEST,
        "source": {"kind": "git", "url": repo.as_uri(), "folder": NAME},
        "commit": head,
        "installed_at": STAMP,
        "checks": CHECKS,
        "status": "ok",
        "error": None,
        "current": head,
        "pinned": False,
        "versions": [{"version": head, "commit": head, "installed_at": STAMP}],
    }


def test_an_installed_folder_has_a_path_source_and_no_commit(tmp_path: Path, home: Path) -> None:
    folder = _local(tmp_path)
    _install(path=str(folder))
    (plugin,) = plugin_js.js_list()["installed"]
    assert plugin["source"] == {"kind": "path", "path": str(folder)}
    assert plugin["commit"] is None
    assert plugin["checks"] == CHECKS


def test_the_next_dry_run_of_the_same_name_replaces_the_review(
    repo: Path, commands: Any, home: Path, clock: list[str]
) -> None:
    first = _head(repo)
    commands(dry_run=True)
    second = _commit(repo, {f"{NAME}/main.js": "console.log('two');\n"})
    clock[0] = "2026-12-14T10:00:00Z"
    commands(dry_run=True)
    (review,) = _reviews()
    assert (review["commit"], review["staged_at"]) == (second, clock[0])
    assert first != second
    assert _review_files() == [f"equitysi.{NAME}.json"]


def test_a_commit_that_is_given_is_the_commit_that_is_kept(
    repo: Path, commands: Any, home: Path
) -> None:
    first = _head(repo)
    _commit(repo, {f"{NAME}/main.js": "console.log('two');\n"})
    commands(dry_run=True, commit=first)
    assert _reviews()[0]["commit"] == first


def test_a_real_install_drops_the_review_and_a_later_review_shows_the_installed_version(
    repo: Path, commands: Any, home: Path
) -> None:
    commands(dry_run=True)
    assert len(_reviews()) == 1
    commands()
    assert _reviews() == []
    assert _review_files() == []
    _commit(repo, {f"{NAME}/vth-plugin.json": json.dumps({**MANIFEST, "version": "1.1.0"})})
    commands(dry_run=True)
    (review,) = _reviews()
    assert (review["manifest"]["version"], review["installed_version"]) == ("1.1.0", "1.0.0")


def test_the_reviews_are_listed_newest_first(
    repo: Path, tmp_path: Path, home: Path, commands: Any, clock: list[str]
) -> None:
    other = {**MANIFEST, "name": "other-chart"}
    folder = _local(tmp_path, {**FILES, "vth-plugin.json": json.dumps(other)})
    commands(dry_run=True)
    clock[0] = "2026-12-14T10:00:00Z"
    _install(name="other-chart", path=str(folder), dry_run=True)
    assert [r["manifest"]["name"] for r in _reviews()] == ["other-chart", NAME]
    (path_review, _) = _reviews()
    assert path_review["commit"] == ""
    assert path_review["source"] == {"kind": "path", "path": str(folder)}


def test_a_dry_run_of_a_folder_installs_nothing_either(tmp_path: Path, home: Path) -> None:
    result, _ = _install(path=str(_local(tmp_path)), dry_run=True)
    assert result["status"] == "dry_run"
    assert not (_installed_root() / NAME).exists()
    assert len(_reviews()) == 1


# ------------------------------------------------------------- hostile folders


def _problem_names(review: dict[str, Any]) -> list[str]:
    return [problem.partition(": ")[0] for problem in review["problems"]]


def test_a_symlink_in_a_folder_fails_the_dry_run_and_shows_in_the_counts(
    tmp_path: Path, home: Path
) -> None:
    folder = _local(tmp_path)
    (folder / "link.txt").symlink_to("/etc/passwd")
    with pytest.raises(ConfigError, match=r"the dry run failed: symlinks: .*symbolic link"):
        _install(path=str(folder), dry_run=True)
    (review,) = _reviews()
    assert review["checks"]["symlinks"] == 1
    assert _problem_names(review) == ["symlinks"]
    assert not (_installed_root() / NAME).exists()


def test_a_symlink_in_a_git_folder_fails_the_dry_run_and_shows_in_the_counts(
    repo: Path, commands: Any, home: Path
) -> None:
    (repo / NAME / "link.txt").symlink_to("main.js")
    _git(repo, "add", "-A")
    assert _git(repo, "commit", "-q", "-m", "link").returncode == 0
    with pytest.raises(ConfigError, match="the dry run failed: symlinks: "):
        commands(dry_run=True)
    (review,) = _reviews()
    assert (review["checks"]["symlinks"], review["checks"]["files"]) == (1, len(FILES) + 1)
    assert review["commit"] == _head(repo)


def test_a_file_type_that_is_not_allowed_fails_the_dry_run_and_shows_in_the_counts(
    repo: Path, commands: Any, home: Path
) -> None:
    _commit(repo, {f"{NAME}/run.py": "print('x')\n"})
    with pytest.raises(ConfigError, match=r"the dry run failed: types: .*run\.py"):
        commands(dry_run=True)
    (review,) = _reviews()
    assert review["checks"]["types_allowed"] is False
    assert _problem_names(review) == ["types"]


def test_a_folder_over_five_megabytes_fails_the_dry_run_and_shows_in_the_counts(
    repo: Path, commands: Any, home: Path
) -> None:
    _commit(repo, {f"{NAME}/big.txt": "x" * (5 * 1024 * 1024 + 1)})
    with pytest.raises(ConfigError, match="the dry run failed: size: "):
        commands(dry_run=True)
    (review,) = _reviews()
    assert review["checks"]["bytes"] > review["checks"]["limit_bytes"] == 5 * 1024 * 1024
    assert _problem_names(review) == ["size"]


def test_a_submodule_fails_the_dry_run_before_anything_is_kept(
    repo: Path, commands: Any, home: Path, tmp_path: Path
) -> None:
    inner = _repo(tmp_path / "inner", {"a.txt": "x\n"})
    done = _git(repo, "-c", "protocol.file.allow=always", "submodule", "add", inner.as_uri(), "mod")
    assert done.returncode == 0, done.stderr
    assert _git(repo, "commit", "-q", "-m", "submodule").returncode == 0
    with pytest.raises(ConfigError, match="submodule"):
        commands(dry_run=True)
    assert _reviews() == []
    assert _review_files() == []


def test_a_missing_entry_file_is_kept_as_a_problem(tmp_path: Path, home: Path) -> None:
    files = {k: v for k, v in FILES.items() if k != "index.html"}
    with pytest.raises(
        ConfigError, match=r"the dry run failed: entry: .*no entry file index\.html"
    ):
        _install(path=str(_local(tmp_path, files)), dry_run=True)
    (review,) = _reviews()
    assert _problem_names(review) == ["entry"]


def test_an_invalid_or_missing_manifest_fails_the_dry_run_and_keeps_nothing(
    tmp_path: Path, home: Path
) -> None:
    files = {**FILES, "vth-plugin.json": json.dumps({**MANIFEST, "host_api": 4})}
    with pytest.raises(ConfigError, match=r"no valid vth-plugin\.json"):
        _install(path=str(_local(tmp_path, files)), dry_run=True)
    assert _reviews() == []
    assert not _installed_root().exists()


def test_a_real_install_still_refuses_at_the_first_failed_check(tmp_path: Path, home: Path) -> None:
    folder = _local(tmp_path)
    (folder / "link.txt").symlink_to("main.js")
    (folder / "run.py").write_text("x\n")
    with pytest.raises(ConfigError, match="symbolic link"):
        _install(path=str(folder))
    assert not (_installed_root() / NAME).exists()
    assert _review_files() == []


# ------------------------------------------------------------- the kept file is not trusted


def _keep(name: str, text: str) -> Path:
    root = _installed_root() / ".reviews"
    root.mkdir(parents=True, exist_ok=True)
    (root / f"{name}.json").write_text(text)
    return root / f"{name}.json"


def test_a_review_file_that_is_not_a_valid_review_is_left_out(
    repo: Path, commands: Any, home: Path, tmp_path: Path
) -> None:
    commands(dry_run=True)
    good = json.loads((_installed_root() / ".reviews" / f"equitysi.{NAME}.json").read_text())
    for bad in (
        "not json", "[1]", "{}", json.dumps({**good, "manifest": {**MANIFEST, "host_api": 4}}),
        json.dumps({**good, "commit": "../../x"}), json.dumps({**good, "problems": 3}),
        json.dumps({**good, "staged_at": 5}),
        json.dumps({**good, "manifest": {**MANIFEST, "name": "other-chart"}}),
    ):  # fmt: skip
        _keep(f"equitysi.{NAME}", bad)
        assert _reviews() == [], bad
    _keep("Not A Name", json.dumps(good))
    _keep("equitysi.other-chart", json.dumps(good))  # the manifest names another plugin
    _keep(NAME, json.dumps(good))  # a file written before the owners
    (_installed_root() / ".reviews" / f"equitysi.{NAME}.json").unlink()
    assert _reviews() == []
    target = tmp_path / "elsewhere.json"
    target.write_text(json.dumps(good))
    (_installed_root() / ".reviews" / f"equitysi.{NAME}.json").symlink_to(target)
    assert _reviews() == []


def test_a_review_with_a_password_in_its_url_never_shows_it(
    repo: Path, commands: Any, home: Path
) -> None:
    commands(dry_run=True)
    path = _installed_root() / ".reviews" / f"equitysi.{NAME}.json"
    stored = json.loads(path.read_text())
    stored["source"]["url"] = "https://u:p@git.example.test/o/r"
    path.write_text(json.dumps(stored))
    assert "u:p" not in json.dumps(plugin_js.js_list())
    assert _reviews()[0]["source"]["url"] == "https://git.example.test/o/r"


def test_the_reviews_folder_is_not_a_plugin_and_removing_a_plugin_keeps_other_reviews(
    repo: Path, commands: Any, home: Path, tmp_path: Path
) -> None:
    commands(dry_run=True)
    assert plugin_js.js_list()["items"] == []
    assert plugin_js.js_remove(NAME, notice=print, progress=lambda *a, **k: None)["status"] == (
        "unchanged"
    )
    assert len(_reviews()) == 1


# ------------------------------------------------------------- the command line


def test_a_person_sees_the_dry_run_and_its_review_on_the_command_line(
    repo: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(plugin_js_versions, "_check_url", lambda url: url)
    monkeypatch.setattr(pm, "_install_mode", lambda: "pip_wheel")
    args = [
        "plugins",
        "js-install",
        f"equitysi/{NAME}",
        "--url",
        repo.as_uri(),
        "--folder",
        NAME,
        "--dry-run",
    ]
    done = _cli(args, monkeypatch)
    assert done.exit_code == 0, done.stdout
    assert json.loads(done.stdout)["data"]["status"] == "dry_run"
    listed = json.loads(_cli(["plugins", "js-list"], monkeypatch).stdout)
    assert listed["schema"] == "vt.plugins.js.list.v1"
    (review,) = listed["data"]["reviews"]
    assert (review["commit"], review["checks"]["files"]) == (_head(repo), len(FILES))
    assert listed["data"]["installed"] == []


def test_a_failed_dry_run_exits_non_zero_and_names_the_check(
    tmp_path: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = _local(tmp_path)
    (folder / "run.py").write_text("x\n")
    done = _cli(
        ["plugins", "js-install", f"equitysi/{NAME}", "--path", str(folder), "--dry-run"],
        monkeypatch,
    )
    assert done.exit_code == 1
    assert "the dry run failed: types: " in json.loads(done.stdout)["error"]["message"]


def test_the_text_of_js_list_shows_a_dry_run(
    repo: Path, commands: Any, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from typer.testing import CliRunner

    from vector_trading.cli import runner
    from vector_trading.cli.main import app

    commands(dry_run=True)
    monkeypatch.setattr(runner, "_leads_terminal", lambda: True)
    monkeypatch.setattr(sys, "argv", ["vth", "plugins", "js-list"])
    done = CliRunner().invoke(app, ["plugins", "js-list", "--home", str(Path.home() / "d")])
    assert done.exit_code == 0, done.stdout
    assert "Dry run of" in done.stdout
    assert _head(repo)[:12] in done.stdout


@pytest.mark.parametrize("bot", [False, True])
def test_a_dry_run_keeps_the_terminal_only_guard(
    bot: bool, home: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from typer.testing import CliRunner

    from vector_trading.cli import runner
    from vector_trading.cli.main import app

    def refuse(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("a refused dry run reached the service")

    monkeypatch.setattr(plugin_js, "js_install", refuse)
    monkeypatch.setattr(pm, "_run", refuse)
    argv = ["plugins", "js-install", f"equitysi/{NAME}", "--path", str(tmp_path), "--dry-run"]
    monkeypatch.setattr(runner, "_leads_terminal", lambda: bot)  # a bot at a terminal
    monkeypatch.setattr(sys, "argv", ["vth", *argv] if bot else ["vth"])
    if bot:
        monkeypatch.setenv("VT_BOT_ID", "worker-1")
    else:
        monkeypatch.delenv("VT_BOT_ID", raising=False)
    done = CliRunner().invoke(app, [*argv, "--json", "--home", str(tmp_path / "d")])
    assert done.exit_code == 1
    assert "runs only when a person types it on their own terminal" in done.stdout
    assert _reviews() == []
