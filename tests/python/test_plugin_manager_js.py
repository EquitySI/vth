"""JS plugins: ``vth plugins js-install``, ``js-remove`` and ``js-list`` (Spec 37 section 15,
Spec 41 sections 8 and 9.3 to 9.4).

A JS plugin is a folder of static files. The tests use real ``file://`` git repositories and real
local folders in ``tmp_path`` with a throwaway ``HOME`` (the files land under
``$HOME/.vector-trading/plugins-js``), and the real git of the machine. They check what is
refused (a link, a submodule, a file type that is not allowed, more than 5 MB, a manifest that is
missing or wrong, a name or folder that climbs out of the folder), that the manifest is shown
before anything is copied, that no process but git starts, and that the install is staged and
replaces the previous version. Nothing reaches the network or the real home.
"""

# ruff: noqa: F811

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tarfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from test_plugin_manager import _git, _head, _repo, git_home  # noqa: F401

from vector_trading.errors import ConfigError
from vector_trading.extensions import contracts
from vector_trading.services import plugin_js
from vector_trading.services import plugin_manager as pm
from vector_trading.services.bots._lock import FileLock

NAME = "fixture-chart"
MANIFEST = {
    "schema": "vth.plugin.v1", "name": NAME, "title": "Fixture chart", "version": "1.0.0",
    "entry": "index.html", "icon": "chart", "host_api": 1, "permissions": ["market.read"],
    "connect": ["wss://stream.fixture.test"], "sends": "The symbols you chart, to the stream.",
}  # fmt: skip
FILES = {
    "vth-plugin.json": json.dumps(MANIFEST),
    "index.html": '<script src="main.js"></script>\n',
    "main.js": "console.log('hello');\n",
    "style.css": "body { margin: 0; }\n",
    "assets/logo.svg": "<svg xmlns='http://www.w3.org/2000/svg'/>\n",
}


def _plugin(folder: str = NAME, **changes: Any) -> dict[str, str]:
    """The files of the fixture plugin under ``folder`` (a manifest field changes with
    ``changes``; a value of ``None`` removes it)."""
    manifest = {k: v for k, v in {**MANIFEST, **changes}.items() if v is not None}
    files = {**FILES, "vth-plugin.json": json.dumps(manifest)}
    return {f"{folder}/{name}": text for name, text in files.items()} | {"README.md": "plugins\n"}


def _commit(repo: Path, files: dict[str, str | bytes]) -> str:
    for name, data in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, bytes):
            (repo / name).write_bytes(data)
        else:
            (repo / name).write_text(data)
    _git(repo, "add", "-A")
    done = _git(repo, "commit", "-q", "-m", "change")
    assert done.returncode == 0, done.stderr
    return _head(repo)


@pytest.fixture
def home(git_home: Path) -> Path:
    assert Path.home() == git_home
    return git_home


@pytest.fixture
def repo(home: Path, tmp_path: Path) -> Path:
    return _repo(tmp_path / "plugins", _plugin())


def _installed_root() -> Path:
    return Path.home() / ".vector-trading" / "plugins-js"


def _open(repo: Path, folder: str = NAME, name: str = NAME) -> list[tuple[str, Any]]:
    """Read and extract a plugin of ``repo``'s head; returns the sorted files, with their text."""
    found: list[tuple[str, Any]] = []
    with plugin_js._open(
        name, url=repo.as_uri(), commit=_head(repo), path=None, folder=folder
    ) as plugin:
        dest = repo.parent / f"out-{len(list(repo.parent.glob('out-*')))}"
        dest.mkdir()
        plugin.extract(dest)
        found = [
            (str(p.relative_to(dest)), p.read_bytes())
            for p in sorted(dest.rglob("*"))
            if p.is_file()
        ]
    return found


def _refuse(repo: Path, match: str, folder: str = NAME, name: str = NAME) -> None:
    with pytest.raises(ConfigError, match=match):
        _open(repo, folder, name)


# ---------------------------------------------------------------------- a good plugin


def test_a_good_plugin_is_read_and_its_files_are_copied(repo: Path) -> None:
    found = _open(repo)
    assert [name for name, _ in found] == sorted(FILES)
    assert dict(found) == {name: text.encode() for name, text in FILES.items()}
    with plugin_js._open(
        NAME, url=repo.as_uri(), commit=_head(repo), path=None, folder=NAME
    ) as plugin:
        assert plugin.manifest.to_dict() == MANIFEST


@pytest.mark.parametrize(
    "extension", [".html", ".js", ".css", ".json", ".svg", ".png", ".woff2", ".txt"]
)
def test_every_allowed_extension_is_accepted(home: Path, tmp_path: Path, extension: str) -> None:
    repo = _repo(tmp_path / "p", _plugin())
    _commit(repo, {f"{NAME}/file{extension}": b"\x00\x01binary\xff"})
    assert dict(_open(repo))[f"file{extension}"] == b"\x00\x01binary\xff"


def test_the_other_folders_and_the_root_are_not_read(home: Path, tmp_path: Path) -> None:
    files = {**_plugin(), "other/evil.py": "x\n", "other/vth-plugin.json": "{", "run.sh": "x\n"}
    repo = _repo(tmp_path / "p", files)
    assert [name for name, _ in _open(repo)] == sorted(FILES)


# ---------------------------------------------------------------------- hostile git sources


def test_a_symlink_is_refused(home: Path, tmp_path: Path) -> None:
    repo = _repo(tmp_path / "p", _plugin())
    os.symlink("/etc/passwd", repo / NAME / "assets" / "passwd.txt")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "link")
    _refuse(repo, "holds a symbolic link: assets/passwd.txt")


def test_a_symlinked_folder_is_refused(home: Path, tmp_path: Path) -> None:
    repo = _repo(tmp_path / "p", _plugin("real"))
    os.symlink("real", repo / NAME)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "link")
    _refuse(repo, f"has no folder {NAME}")


@pytest.mark.parametrize("path", ["vendor/sub", f"{NAME}/sub", "sub"])
def test_a_submodule_anywhere_is_refused(home: Path, tmp_path: Path, path: str) -> None:
    other = _repo(tmp_path / "other", {"payload.txt": "from another host\n"})
    repo = _repo(tmp_path / "p", _plugin())
    done = _git(
        repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", other.as_uri(), path
    )
    assert done.returncode == 0, done.stderr
    _git(repo, "commit", "-q", "-m", "submodule")
    _refuse(repo, "uses git submodules")


@pytest.mark.parametrize("where", ["", "other/", f"{NAME}/"])
def test_a_gitmodules_file_anywhere_is_refused(home: Path, tmp_path: Path, where: str) -> None:
    repo = _repo(tmp_path / "p", {**_plugin(), f"{where}.gitmodules": "[submodule]\n"})
    _refuse(repo, "uses git submodules")


@pytest.mark.parametrize("where", ["", "other/"])
def test_git_lfs_is_refused(home: Path, tmp_path: Path, where: str) -> None:
    repo = _repo(tmp_path / "p", {**_plugin(), f"{where}.gitattributes": "*.png filter=lfs\n"})
    _refuse(repo, "uses Git LFS")


@pytest.mark.parametrize(
    "name",
    ["run.py", "run.sh", "tool.exe", "page.html.php", "noextension", ".hidden", "map.js.map",
     "font.woff", "font.ttf", "UPPER.JS", "pic.PNG", "data.yaml", "a.wasm", "a.mjs", "a.ts"],
)  # fmt: skip
def test_a_file_type_that_is_not_allowed_is_refused(home: Path, tmp_path: Path, name: str) -> None:
    repo = _repo(tmp_path / "p", {**_plugin(), f"{NAME}/{name}": "x\n"})
    _refuse(repo, f"{name}, which is not an allowed file type")


@pytest.mark.parametrize(
    "name", ["a b.js", "é.js", "a\\b.js", "a;b.js", "a$(x).js", "x\ty.js", "a:b.js", "a'b.js"]
)
def test_a_file_name_outside_the_safe_characters_is_refused(
    home: Path, tmp_path: Path, name: str
) -> None:
    repo = _repo(tmp_path / "p", {**_plugin(), f"{NAME}/{name}": "x\n"})
    _refuse(repo, "holds a file that is not allowed")


def test_more_than_five_megabytes_is_refused_and_exactly_five_is_not(
    home: Path, tmp_path: Path
) -> None:
    limit = plugin_js.MAX_BYTES
    spare = limit - sum(len(text) for text in FILES.values())
    ok = _repo(tmp_path / "ok", _plugin())
    _commit(ok, {f"{NAME}/big.txt": b"x" * spare})
    assert len(dict(_open(ok))["big.txt"]) == spare
    over = _repo(tmp_path / "over", _plugin())
    _commit(over, {f"{NAME}/big.txt": b"x" * (spare + 1)})
    _refuse(over, r"holds \d+ files and 5\.\d MB; a plugin has at most 500 files and 5 MB")


def test_many_small_files_over_the_total_are_refused(home: Path, tmp_path: Path) -> None:
    repo = _repo(tmp_path / "p", _plugin())
    _commit(repo, {f"{NAME}/part{i}.txt": b"y" * 900_000 for i in range(6)})
    _refuse(repo, "a plugin has at most 500 files and 5 MB")


def test_more_than_five_hundred_files_are_refused(home: Path, tmp_path: Path) -> None:
    repo = _repo(tmp_path / "p", _plugin())
    _commit(repo, {f"{NAME}/n/f{i}.txt": "" for i in range(plugin_js.MAX_FILES)})
    _refuse(repo, "at most 500 files")


def test_a_missing_folder_or_a_folder_that_is_a_file_is_refused(home: Path, tmp_path: Path) -> None:
    repo = _repo(tmp_path / "p", {**_plugin(), "afile": "x\n"})
    _refuse(repo, "has no folder absent", folder="absent", name="absent")
    _refuse(repo, "has no folder afile", folder="afile", name="afile")


@pytest.mark.parametrize(
    ("text", "match"),
    [
        (None, "has no vth-plugin.json"),
        ("", "is not valid JSON"),
        ("[", "is not valid JSON"),
        ("[]", "must be a JSON object"),
        ('{"schema": "vth.plugin.v1"}', "missing"),
    ],
)
def test_a_missing_or_broken_manifest_is_refused(
    home: Path, tmp_path: Path, text: str | None, match: str
) -> None:
    files = _plugin()
    if text is None:
        del files[f"{NAME}/vth-plugin.json"]
    else:
        files[f"{NAME}/vth-plugin.json"] = text
    repo = _repo(tmp_path / "p", files)
    _refuse(repo, match)


@pytest.mark.parametrize(
    "entry",
    ["../index.html", "/etc/index.html", "a/../index.html", "a//index.html", "./index.html",
     "index.js", "index.htm", "sub/..", "C:\\x.html", "index.html\n", "~/index.html"],
)  # fmt: skip
def test_an_entry_that_climbs_or_is_not_html_is_refused(
    home: Path, tmp_path: Path, entry: str
) -> None:
    repo = _repo(tmp_path / "p", _plugin(entry=entry))
    _refuse(repo, "has no valid vth-plugin.json: .*entry must be a relative path")


def test_an_entry_that_is_not_among_the_files_is_refused(home: Path, tmp_path: Path) -> None:
    repo = _repo(tmp_path / "p", _plugin(entry="missing.html"))
    _refuse(repo, "has no entry file missing.html")


@pytest.mark.parametrize("name", ["../evil", "a/b", "A", "-x", "x y", "", "x" * 49, "..", "a\\b"])
def test_a_manifest_name_that_climbs_is_refused(home: Path, tmp_path: Path, name: str) -> None:
    repo = _repo(tmp_path / "p", _plugin(name=name))
    _refuse(repo, "has no valid vth-plugin.json: .*name must be")


def test_the_manifest_name_must_be_the_folder_and_the_typed_name(
    home: Path, tmp_path: Path
) -> None:
    repo = _repo(tmp_path / "p", {**_plugin(), **_plugin("other-folder")})
    _refuse(
        repo,
        "is in the folder other-folder, but its manifest names the plugin fixture-chart",
        "other-folder",
        NAME,
    )
    _refuse(repo, "holds the plugin 'fixture-chart', not typed-name", NAME, "typed-name")


@pytest.mark.parametrize(
    ("changes", "match"),
    [
        ({"host_api": 4}, "host_api must be 1, 2 or 3"),
        ({"connect": ["https://*.fixture.test"]}, "connect holds"),
        ({"connect": ["http://fixture.test"]}, "connect holds"),
        ({"connect": ["wss://fixture.test/path"]}, "connect holds"),
        ({"permissions": ["fs.read"]}, "permissions must be"),
        ({"schema": "vth.plugin.v2"}, "schema must be"),
        ({"sends": None}, "missing sends"),
        ({"version": "one"}, "version must look like"),
        ({"extra": 1}, "unknown key extra"),
    ],
)
def test_an_invalid_manifest_field_is_refused(
    home: Path, tmp_path: Path, changes: dict[str, Any], match: str
) -> None:
    repo = _repo(tmp_path / "p", _plugin(**changes))
    _refuse(repo, f"has no valid vth-plugin.json: .*{match}")


# ---------------------------------------------------------------------- a hostile archive


def _evil_archive(
    monkeypatch: pytest.MonkeyPatch, members: list[tarfile.TarInfo | tuple[str, bytes]]
) -> None:
    """Make ``git archive`` write a tar of ``members`` instead (a hostile git or a git filter)."""
    original = plugin_js._run

    def fake(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        if "archive" not in argv:
            return original(argv, **kwargs)
        with tarfile.open(argv[argv.index("-o") + 1], "w") as tar:
            for member in members:
                if isinstance(member, tuple):
                    info = tarfile.TarInfo(member[0])
                    info.size = len(member[1])
                    tar.addfile(info, io.BytesIO(member[1]))
                else:
                    tar.addfile(member)
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(plugin_js, "_run", fake)


def _special(name: str, kind: bytes, link: str = "") -> tarfile.TarInfo:
    info = tarfile.TarInfo(name)
    info.type = kind
    info.linkname = link
    return info


@pytest.mark.parametrize(
    "evil",
    [
        [("../escape.txt", b"x")],
        [("/escape-probe.txt", b"x")],
        [("assets/../../escape.txt", b"x")],
        [("index.html", b"ok"), ("index.html", b"twice")],
        [("unlisted.js", b"x")],
        [_special("main.js", tarfile.SYMTYPE, "/etc/passwd")],
        [_special("main.js", tarfile.LNKTYPE, "index.html")],
        [_special("main.js", tarfile.FIFOTYPE)],
        [_special("main.js", tarfile.CHRTYPE)],
    ],
)
def test_a_hostile_archive_writes_nothing_outside_and_nothing_unlisted(
    repo: Path, monkeypatch: pytest.MonkeyPatch, evil: list[Any]
) -> None:
    _evil_archive(monkeypatch, evil)
    with pytest.raises(ConfigError, match=r"gave an unexpected file|gave other files"):
        _open(repo)
    assert not (repo.parent / "escape.txt").exists()
    assert not Path("/escape-probe.txt").exists()


def test_an_archive_that_lacks_a_listed_file_is_refused(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _evil_archive(monkeypatch, [("index.html", b"x")])
    with pytest.raises(ConfigError, match="gave other files than it lists"):
        _open(repo)


# ---------------------------------------------------------------------- local folders


def _local(tmp_path: Path, files: dict[str, str] | None = None) -> Path:
    folder = tmp_path / "local"
    for name, text in (files or FILES).items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text)
    return folder


def _open_local(folder: Path, name: str = NAME) -> dict[str, bytes]:
    with plugin_js._open(name, url=None, commit=None, path=folder, folder=None) as plugin:
        dest = folder.parent / "dest"
        dest.mkdir()
        plugin.extract(dest)
        return {str(p.relative_to(dest)): p.read_bytes() for p in dest.rglob("*") if p.is_file()}


def test_a_local_folder_is_read_and_copied(tmp_path: Path) -> None:
    got = _open_local(_local(tmp_path))
    assert got == {name: text.encode() for name, text in FILES.items()}


def test_a_symlink_in_a_local_folder_is_refused(tmp_path: Path) -> None:
    folder = _local(tmp_path)
    os.symlink("/etc/passwd", folder / "passwd.txt")
    with pytest.raises(ConfigError, match=r"holds a symbolic link: passwd.txt"):
        _open_local(folder)


def test_a_symlinked_subfolder_in_a_local_folder_is_refused(tmp_path: Path) -> None:
    folder = _local(tmp_path)
    (tmp_path / "outside").mkdir()
    (tmp_path / "outside" / "x.txt").write_text("secret\n")
    os.symlink(tmp_path / "outside", folder / "assets2")
    with pytest.raises(ConfigError, match="holds a symbolic link: assets2"):
        _open_local(folder)


def test_a_special_file_in_a_local_folder_is_refused(tmp_path: Path) -> None:
    folder = _local(tmp_path)
    os.mkfifo(folder / "pipe.txt")
    with pytest.raises(ConfigError, match=r"holds a file that is not allowed: pipe.txt"):
        _open_local(folder)


def test_a_local_folder_with_a_bad_type_size_or_manifest_is_refused(tmp_path: Path) -> None:
    folder = _local(tmp_path)
    (folder / "run.py").write_text("x\n")
    with pytest.raises(ConfigError, match=r"run.py, which is not an allowed file type"):
        _open_local(folder)
    (folder / "run.py").unlink()
    (folder / "big.txt").write_bytes(b"x" * (plugin_js.MAX_BYTES + 1))
    with pytest.raises(ConfigError, match="a plugin has at most 500 files and 5 MB"):
        _open_local(folder)
    (folder / "big.txt").unlink()
    (folder / "vth-plugin.json").unlink()
    with pytest.raises(ConfigError, match=r"has no vth-plugin.json"):
        _open_local(folder)


def test_a_git_folder_given_as_a_local_folder_is_refused(tmp_path: Path) -> None:
    folder = _local(tmp_path)
    (folder / ".git").mkdir()
    (folder / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    with pytest.raises(ConfigError, match="not an allowed file type"):
        _open_local(folder)


def test_a_file_swapped_for_a_link_after_the_check_is_refused(tmp_path: Path) -> None:
    folder = _local(tmp_path)
    files = plugin_js._scan(folder)
    (folder / "main.js").unlink()
    os.symlink("/etc/passwd", folder / "main.js")
    dest = tmp_path / "dest"
    dest.mkdir()
    with pytest.raises(ConfigError, match="changed during the install"):
        plugin_js._copy(folder, dest, files)
    assert not (dest / "main.js").is_symlink()


def test_a_scan_stops_early_in_a_huge_folder(tmp_path: Path) -> None:
    folder = _local(tmp_path)
    for i in range(plugin_js.MAX_FILES + 20):
        (folder / f"f{i}.txt").write_text("")
    assert len(plugin_js._scan(folder)) <= plugin_js.MAX_FILES + 1


# ---------------------------------------------------------------------- the commands


def _install(**kwargs: Any) -> tuple[dict[str, Any], list[str]]:
    lines: list[str] = []
    options: dict[str, Any] = {
        "url": None, "commit": None, "path": None, "folder": None, "dry_run": False,
    }  # fmt: skip
    result = plugin_js.js_install(
        kwargs.pop("name", NAME), **{**options, **kwargs},
        notice=lines.append, progress=lambda *a, **k: None,
    )  # fmt: skip
    return result, lines


@pytest.fixture
def commands(repo: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Any]:
    """``file://`` URLs pass the https-only rule of the typed URL for these tests only; the git
    settings still apply and ``GIT_PROTOCOL`` is ``"file"``."""
    monkeypatch.setattr(plugin_js, "_check_url", lambda url: url)
    monkeypatch.setattr(pm, "_install_mode", lambda: "pip_wheel")
    return lambda **kw: _install(url=repo.as_uri(), folder=NAME, **kw)


def test_install_from_a_url_copies_the_files_and_lists_the_plugin(
    repo: Path, commands: Callable[..., Any], home: Path
) -> None:
    head = _head(repo)
    result, lines = commands()
    assert list(result) == ["action", "name", "before", "after", "status", "error", "manifest"]
    assert result == {
        "action": "js-install", "name": NAME, "before": None,
        "after": {"version": "1.0.0", "commit": head}, "status": "changed", "error": None,
        "manifest": MANIFEST,
    }  # fmt: skip
    target = _installed_root() / NAME / head
    assert sorted(str(p.relative_to(target)) for p in target.rglob("*") if p.is_file()) == sorted(
        FILES
    )
    assert sorted(p.name for p in (_installed_root() / NAME).iterdir()) == sorted(
        [head, "install.json"]
    )
    listed = plugin_js.js_list()
    assert list(listed) == ["changes", "cli", "items", "installed", "reviews"]
    (item,) = listed["items"]
    assert list(item) == list(contracts.JS_LIST_ITEM_FIELDS)
    assert item == {
        "name": NAME, "title": "Fixture chart", "version": "1.0.0", "commit": head,
        "source": {"kind": "git", "url": repo.as_uri(), "commit": head, "folder": NAME},
        "entry": "index.html", "icon": "chart", "host_api": 1, "permissions": ["market.read"],
        "connect": ["wss://stream.fixture.test"], "sends": "The symbols you chart, to the stream.",
        "status": "ok", "error": None, "display_name": f"equitysi/{NAME}", "tier": "community",
    }  # fmt: skip
    assert lines[0] == f"{NAME}: {repo.as_uri()} at {head}"


def test_the_manifest_is_shown_before_anything_is_copied(
    repo: Path, commands: Callable[..., Any], home: Path
) -> None:
    seen: list[bool] = []
    lines: list[str] = []

    def notice(line: str) -> None:
        lines.append(line)
        seen.append(_installed_root().exists())

    plugin_js.js_install(
        NAME, url=repo.as_uri(), commit=None, path=None, folder=NAME, dry_run=False,
        notice=notice, progress=lambda *a, **k: None,
    )  # fmt: skip
    assert seen and not any(seen)  # no file and no folder existed at any notice
    shown = "\n".join(lines)
    for needle in ("Fixture chart", "1.0.0", "market.read", "wss://stream.fixture.test",
                   "The symbols you chart, to the stream.", "browser sandbox"):  # fmt: skip
        assert needle in shown
    assert _installed_root().exists()


def test_a_moving_ref_is_pinned_to_a_commit(
    repo: Path, commands: Callable[..., Any], home: Path
) -> None:
    first = _head(repo)
    second = _commit(repo, {f"{NAME}/main.js": "console.log('two');\n"})
    result, _ = commands(commit=first)
    assert result["after"]["commit"] == first
    assert (_installed_root() / NAME / first / "main.js").read_text() == FILES["main.js"]
    result, _ = commands()  # no --commit: the head, resolved to its hash before it is shown
    assert result["after"]["commit"] == second
    assert [p.name for p in (_installed_root() / NAME).iterdir() if p.is_dir()] == [second]


def test_the_same_commit_is_unchanged_and_a_new_one_replaces_the_old(
    repo: Path, commands: Callable[..., Any], home: Path
) -> None:
    first = _head(repo)
    commands()
    again, lines = commands()
    assert (again["status"], again["before"], again["after"]) == (
        "unchanged", {"version": "1.0.0", "commit": first}, {"version": "1.0.0", "commit": first},
    )  # fmt: skip
    assert lines == []  # no clone, nothing shown
    changed = _plugin(version="1.1.0")
    second = _commit(repo, changed)
    result, _ = commands()
    assert result["status"] == "changed"
    assert result["before"] == {"version": "1.0.0", "commit": first}
    assert result["after"] == {"version": "1.1.0", "commit": second}
    assert sorted(p.name for p in (_installed_root() / NAME).iterdir()) == sorted(
        [second, "install.json"]
    )
    assert plugin_js.js_list()["items"][0]["version"] == "1.1.0"


def test_dry_run_shows_the_manifest_and_copies_nothing(
    repo: Path, commands: Callable[..., Any], home: Path
) -> None:
    head = _head(repo)
    result, lines = commands(dry_run=True)
    assert (result["status"], result["after"], result["manifest"]) == (
        "dry_run", {"version": "1.0.0", "commit": head}, MANIFEST,
    )  # fmt: skip
    assert any("Fixture chart" in line for line in lines)
    assert not (_installed_root() / NAME).exists()  # only the kept review is written
    assert sorted(p.name for p in _installed_root().iterdir()) == [".reviews"]
    assert not (home / ".vector-trading" / "plugins").exists()  # no lock taken


def test_a_failed_install_leaves_the_previous_version_and_no_stage(
    repo: Path, commands: Callable[..., Any], home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = _head(repo)
    commands()
    _commit(repo, {f"{NAME}/main.js": "console.log('two');\n"})

    def broken(dest: Path) -> None:
        (dest / "half.txt").write_text("partial")
        raise ConfigError("boom")

    original = plugin_js._unpack
    monkeypatch.setattr(plugin_js, "_unpack", lambda *a, **k: broken(a[3]))
    with pytest.raises(ConfigError, match="boom"):
        commands()
    monkeypatch.setattr(plugin_js, "_unpack", original)
    assert sorted(p.name for p in (_installed_root() / NAME).iterdir()) == sorted(
        [first, "install.json"]
    )
    assert plugin_js.js_list()["items"][0]["commit"] == first


def test_only_git_runs_and_it_gets_the_git_settings_and_no_secret(
    repo: Path, commands: Callable[..., Any], home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VT_CONNECTORS_KEY", "secret-value-123")
    seen: list[tuple[list[str], dict[str, str]]] = []
    original = subprocess.run

    def spy(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        seen.append((list(argv), dict(kwargs["env"])))
        return original(argv, **kwargs)  # type: ignore[no-any-return]

    monkeypatch.setattr(subprocess, "run", spy)
    commands()
    assert seen
    assert {Path(argv[0]).name for argv, _ in seen} == {"git"}
    assert sys.executable not in {argv[0] for argv, _ in seen}
    for argv, env in seen:
        assert not any(key.startswith("VT_") for key in env), argv
        assert env["GIT_TERMINAL_PROMPT"] == "0"
        assert env["GIT_CONFIG_KEY_0"] == "protocol.allow"
        assert env["GIT_CONFIG_VALUE_0"] == "never"
        assert "pip" not in argv
        assert "secret-value-123" not in " ".join(argv)


def test_install_from_a_local_folder_is_staged_in_folder(tmp_path: Path, home: Path) -> None:
    folder = _local(tmp_path)
    result, lines = _install(path=str(folder))
    assert result["status"] == "changed"
    assert result["after"] == {"version": "1.0.0", "commit": None}
    assert lines[0] == f"{NAME}: folder {folder}"
    assert (_installed_root() / NAME / "folder" / "index.html").is_file()
    (item,) = plugin_js.js_list()["items"]
    assert (item["commit"], item["source"]) == (None, {"kind": "folder", "path": str(folder)})
    (folder / "main.js").write_text("console.log('edited');\n")
    again, _ = _install(path=str(folder))  # a folder is always copied again
    assert again["status"] == "changed"
    assert (
        _installed_root() / NAME / "folder" / "main.js"
    ).read_text() == "console.log('edited');\n"
    assert sorted(p.name for p in (_installed_root() / NAME).iterdir()) == [
        "folder",
        "install.json",
    ]


def test_remove_deletes_the_plugin_and_is_unchanged_when_it_is_not_installed(
    tmp_path: Path, home: Path
) -> None:
    _install(path=str(_local(tmp_path)))
    lines: list[str] = []
    result = plugin_js.js_remove(NAME, notice=lines.append, progress=lambda *a, **k: None)
    assert list(result) == ["action", "name", "before", "after", "status", "error", "manifest"]
    assert (result["action"], result["status"], result["after"]) == ("js-remove", "changed", None)
    assert result["before"] == {"version": "1.0.0", "commit": None}
    assert result["manifest"] == MANIFEST
    assert lines == [f"{NAME}: removed"]
    assert not (_installed_root() / NAME).exists()
    assert plugin_js.js_list()["items"] == []
    again = plugin_js.js_remove(NAME, notice=lines.append, progress=lambda *a, **k: None)
    assert (again["status"], again["before"], again["manifest"]) == ("unchanged", None, None)


@pytest.mark.parametrize(
    "name", ["../x", "a/b", "A", "-x", "", "x y", "..", ".", "x" * 49, "a\\b", "x;y", "~", "/etc"]
)
def test_a_name_that_climbs_out_of_the_plugins_folder_is_refused_everywhere(
    tmp_path: Path, home: Path, name: str
) -> None:
    keep = tmp_path / "keep"
    keep.mkdir()
    with pytest.raises(ConfigError, match="is not a plugin name"):
        _install(name=name, path=str(_local(tmp_path)))
    with pytest.raises(ConfigError, match="is not a plugin name"):
        plugin_js.js_remove(name, notice=print, progress=lambda *a, **k: None)
    assert keep.exists()
    assert not _installed_root().exists()


@pytest.mark.parametrize("folder", ["../x", "a/b", "x/../y", "A", "/abs", "-x", "x y", "..", ""])
def test_a_folder_that_climbs_is_refused(
    repo: Path, commands: Callable[..., Any], home: Path, folder: str
) -> None:
    with pytest.raises(ConfigError, match="is not a plugin name"):
        _install(url=repo.as_uri(), folder=folder)
    assert not _installed_root().exists()


def test_the_source_options_are_checked(tmp_path: Path, home: Path) -> None:
    folder = str(_local(tmp_path))
    for kwargs, match in (
        ({}, "give exactly one of --url and --path"),
        ({"url": "https://git.example.test/o/r", "path": folder}, "give exactly one"),
        ({"path": folder, "folder": "x"}, "--folder and --commit work only with a git URL"),
        ({"path": folder, "commit": "a" * 40}, "--folder and --commit work only with a git URL"),
        ({"url": "https://git.example.test/o/r"}, "--folder is required with --url"),
        ({"url": "http://git.example.test/o/r", "folder": "x"}, "--url must look like"),
        ({"url": "https://git.example.test/o/r", "folder": "x", "commit": "main"}, "--commit must"),
        ({"path": str(tmp_path / "nowhere")}, "is not a folder"),
    ):
        with pytest.raises(ConfigError, match=match):
            _install(**kwargs)


def test_a_held_lock_refuses_install_and_remove_but_not_dry_run_or_list(
    tmp_path: Path, home: Path
) -> None:
    folder = _local(tmp_path)
    from vector_trading.services import plugin_manager

    held = FileLock(plugin_manager._lock_path())
    assert held.try_acquire()
    try:
        with pytest.raises(ConfigError, match="another plugin change is running"):
            _install(path=str(folder))
        with pytest.raises(ConfigError, match="another plugin change is running"):
            plugin_js.js_remove(NAME, notice=print, progress=lambda *a, **k: None)
        assert _install(path=str(folder), dry_run=True)[0]["status"] == "dry_run"
        assert plugin_js.js_list()["items"] == []
    finally:
        held.release()
    assert _install(path=str(folder))[0]["status"] == "changed"


def test_the_lock_is_released_after_an_error(tmp_path: Path, home: Path) -> None:
    folder = _local(tmp_path)
    (folder / "run.py").write_text("x\n")
    with pytest.raises(ConfigError):
        _install(path=str(folder))
    (folder / "run.py").unlink()
    assert _install(path=str(folder))[0]["status"] == "changed"


# ---------------------------------------------------------------------- list


def test_list_with_nothing_installed_is_empty_and_runs_no_process(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("js-list started a process")

    monkeypatch.setattr(pm, "_run", refuse)
    monkeypatch.setattr(subprocess, "run", refuse)
    data = plugin_js.js_list()
    assert data["items"] == []
    assert data["changes"] in ("terminal", "by_hand", "none")


def test_list_marks_a_plugin_whose_files_are_gone_or_changed_as_broken(
    tmp_path: Path, home: Path
) -> None:
    _install(path=str(_local(tmp_path)))
    base = _installed_root() / NAME / "folder"
    (base / "index.html").unlink()
    (item,) = plugin_js.js_list()["items"]
    assert item["status"] == "broken"
    assert "the entry file index.html is missing" in item["error"]
    assert item["name"] == NAME
    assert list(item) == list(contracts.JS_LIST_ITEM_FIELDS)
    (base / "index.html").write_text("x")
    (base / "vth-plugin.json").write_text(json.dumps({**MANIFEST, "host_api": 4}))
    (item,) = plugin_js.js_list()["items"]
    assert (item["status"], "host_api must be 1, 2 or 3" in item["error"]) == ("broken", True)
    (base / "vth-plugin.json").write_text("not json")
    assert plugin_js.js_list()["items"][0]["status"] == "broken"


def test_list_never_follows_a_record_that_points_outside(tmp_path: Path, home: Path) -> None:
    """The host finds the files by the folder of the plugin only; the record is a note about the
    source, so a record that points elsewhere changes nothing but the source it shows."""
    _install(path=str(_local(tmp_path)))
    secret = tmp_path / "secret"
    secret.mkdir()
    (secret / "vth-plugin.json").write_text(json.dumps({**MANIFEST, "title": "Secret"}))
    record = _installed_root() / NAME / "install.json"
    for bad in ("../../../secret", "/", "..", "x/y", ""):
        record.write_text(json.dumps({"dir": bad, "source": {"kind": "folder", "path": "/x"}}))
        (item,) = plugin_js.js_list()["items"]
        assert (item["status"], item["title"], item["source"]) == ("ok", "Fixture chart", None), bad
    record.write_text("[1, 2]")
    assert plugin_js.js_list()["items"][0]["source"] is None
    record.unlink()
    (item,) = plugin_js.js_list()["items"]
    assert (item["status"], item["source"]) == ("ok", None)  # a folder put there by hand
    (plugin,) = plugin_js.js_list()["installed"]
    assert plugin["source"] == {"kind": "path", "path": ""}
    assert plugin["installed_at"] == "1970-01-01T00:00:00Z"
    # and removing a plugin in that state still only removes its own folder
    plugin_js.js_remove(NAME, notice=print, progress=lambda *a, **k: None)
    assert secret.exists()
    assert not (_installed_root() / NAME).exists()


def test_list_ignores_folders_that_are_not_plugin_names(tmp_path: Path, home: Path) -> None:
    _install(path=str(_local(tmp_path)))
    (_installed_root() / ".stage-leftover").mkdir()
    (_installed_root() / "Not A Name").mkdir()
    (_installed_root() / "file.txt").write_text("x")
    assert [item["name"] for item in plugin_js.js_list()["items"]] == [NAME]


def test_the_url_of_a_recorded_source_never_shows_a_password(tmp_path: Path, home: Path) -> None:
    _install(path=str(_local(tmp_path)))
    record = _installed_root() / NAME / "install.json"
    record.write_text(json.dumps({
        "dir": "folder", "source": {"kind": "git", "url": "https://u:p@git.example.test/o/r", "folder": NAME},
    }))  # fmt: skip
    (item,) = plugin_js.js_list()["items"]
    assert item["source"]["url"] == "https://git.example.test/o/r"
    assert "u:p" not in json.dumps(item)


# ---------------------------------------------------------------------- the CLI


def _cli(args: list[str], monkeypatch: pytest.MonkeyPatch) -> Any:
    from typer.testing import CliRunner

    from vector_trading.cli import runner
    from vector_trading.cli.main import app

    monkeypatch.delenv("VT_BOT_ID", raising=False)
    monkeypatch.setattr(runner, "_leads_terminal", lambda: True)
    monkeypatch.setattr(sys, "argv", ["vth", *args])
    return CliRunner().invoke(app, [*args, "--json", "--home", str(Path.home() / "vth-data")])


def test_a_person_installs_lists_and_removes_a_js_plugin_on_the_command_line(
    tmp_path: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pm, "_install_mode", lambda: "pip_wheel")
    folder = _local(tmp_path)
    done = _cli(["plugins", "js-install", f"equitysi/{NAME}", "--path", str(folder)], monkeypatch)
    assert done.exit_code == 0, done.stdout
    envelope = json.loads(done.stdout)
    assert envelope["schema"] == "vt.plugins.js.change.v1"
    assert envelope["data"]["status"] == "changed"
    done = _cli(["plugins", "js-list"], monkeypatch)
    assert done.exit_code == 0, done.stdout
    envelope = json.loads(done.stdout)
    assert envelope["schema"] == "vt.plugins.js.list.v1"
    assert [item["name"] for item in envelope["data"]["items"]] == [NAME]
    done = _cli(
        ["plugins", "js-install", f"equitysi/{NAME}", "--path", str(folder), "--dry-run"],
        monkeypatch,
    )
    assert json.loads(done.stdout)["data"]["status"] == "dry_run"
    done = _cli(["plugins", "js-remove", NAME], monkeypatch)
    assert json.loads(done.stdout)["data"]["status"] == "changed"
    assert json.loads(_cli(["plugins", "js-list"], monkeypatch).stdout)["data"]["items"] == []


def test_a_refusal_exits_one_with_its_message(
    tmp_path: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = _local(tmp_path)
    (folder / "run.py").write_text("x\n")
    done = _cli(["plugins", "js-install", f"equitysi/{NAME}", "--path", str(folder)], monkeypatch)
    assert done.exit_code == 1
    assert (
        "run.py, which is not an allowed file type" in json.loads(done.stdout)["error"]["message"]
    )
