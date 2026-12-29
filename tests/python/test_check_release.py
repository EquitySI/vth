"""The release rules of the community checker (``vector_trading/extensions/check_release.py`` and
``release.payload``, Spec 41 section 17.8): a version is a release and no folder, and a released
version never changes. Every repository here is a local git folder; nothing reaches a network.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fake_vendor import serve

from vector_trading.errors import ConfigError
from vector_trading.extensions import check, check_release, check_repo, release

FIXTURES = check.FIXTURES
PAGE = "page/kimnt93/demo"
KINDS = {
    "plugin": PAGE,
    "profile": "profile/kimnt93/demo",
    "dataset": "dataset/kimnt93/demo",
    "execution": "execution/kimnt93/demo",
}
CODE = "src/vth/community_kimnt93/demo/__init__.py"
OLD_PROFILE = b"market_id: demo_spot\ncurrency: USD\ntick_size: 0.01\n"
OLD_RECIPE = b'{"schema": "vth.dataset.v1", "requests": [{"a": 1}], "hosts": ["h"], "sends": "s"}'


@pytest.fixture(autouse=True)
def _vendor(monkeypatch: pytest.MonkeyPatch) -> None:
    """The source plugin of the recipes in ``check_fixtures`` is installed."""
    serve(monkeypatch)


def _git(root: Path, *args: str) -> str:
    done = check_repo.git(root, "-c", "user.name=t", "-c", "user.email=t@vth.invalid", *args)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def _commit(root: Path, message: str = "change") -> str:
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", message)
    return _git(root, "rev-parse", "HEAD")


def _repository(tmp_path: Path, form: str = "plugin", place: str | None = None) -> Path:
    """A repository with the base entry of ``form`` in its one commit; returns the entry."""
    root = tmp_path / "clone"
    entry = root / (KINDS[form] if place is None else place)
    shutil.copytree(FIXTURES / "_base" / form, entry, dirs_exist_ok=True)
    _git(root, "init", "-q")
    _commit(root, "first")
    return entry


def _root(tmp_path: Path) -> Path:
    return tmp_path / "clone"


def _edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")


def _released(report: check.Report) -> list[str]:
    return [f.message for f in report.findings if f.rule == "ENT-RELEASED"]


# ----------------------------------------------------------------------------- the payload


@pytest.mark.parametrize(
    ("shape", "folder", "src"),
    [
        (
            "page",
            {"vth-plugin.json": b"{}", "main.js": b"a", "tests/x.js": b"t", "img/a.png": b"p"},
            {"src/vth-plugin.json": b"{}", "src/main.js": b"a", "src/img/a.png": b"p"},
        ),
        (
            "profile",
            {"profile.yaml": OLD_PROFILE},
            {
                "src/profile.yaml": b"schema: vth.profile.v2\nversion: 1.0.0\nprofile:\n"
                b"  tick_size: 0.01\n  currency: USD\n  market_id: demo_spot\n"
            },
        ),
        (
            "profile",
            {
                "profile.yaml": b"schema: vth.profile.v1\nprofile: {market_id: demo, kind: spot}\n"
                b"description: d\nchangelog: {'1.0.0': n}\n"
            },
            {
                "src/profile.yaml": b"schema: vth.profile.v2\nversion: 1.0.0\n"
                b"profile: {kind: spot, market_id: demo}\n"
            },
        ),
        (
            "recipe",
            {"dataset.json": OLD_RECIPE},
            {
                "src/dataset.json": b'{"schema": "vth.dataset.v2", "version": "1.0.0", '
                b'"sends": "s", "hosts": ["h"],\n "requests": [{"a": 1}]}'
            },
        ),
        (
            "package",
            {"pyproject.toml": b'[project]\nname = "a"\n', "src/a.py": b"1\n", "README.md": b"x"},
            {
                "pyproject.toml": b'[tool.ruff]\nline-length = 9\n[project]\nname="a"\n',
                "src/a.py": b"1\n",
                "tests/test_a.py": b"",
            },
        ),
    ],
)
def test_the_payload_of_a_version_folder_and_of_src_are_the_same(
    shape: release.Shape, folder: dict[str, bytes], src: dict[str, bytes]
) -> None:
    more = {"README.md": b"r", "assets/cover.png": b"c", "docs/a.md": b"d", **src}
    old, new = release.payload(shape, folder), release.payload(shape, more)
    assert old == new
    assert release.payload_digest(old) == release.payload_digest(new)
    assert release.MANIFEST_OF[shape] in new and "README.md" not in new


def test_what_python_writes_is_no_part_of_a_payload() -> None:
    files = {"pyproject.toml": b"[project]\n", "src/a.py": b"1\n"}
    built = {"src/__pycache__/a.pyc": b"x", "src/a.egg-info/PKG-INFO": b"y"}
    assert release.payload("package", {**files, **built}) == release.payload("package", files)


def test_the_digest_covers_names_and_contents_apart() -> None:
    digests = {
        release.payload_digest(files)
        for files in ({"a": b"bc"}, {"ab": b"c"}, {"a": b"b", "c": b""}, {"a": b"bd"}, {})
    }
    assert len(digests) == 5
    assert release.payload_digest({"a": b"1", "b": b"2"}) == release.payload_digest(
        {"b": b"2", "a": b"1"}
    )


@pytest.mark.parametrize(
    ("shape", "files", "message"),
    [
        ("page", {"src/main.js": b"a"}, "src/vth-plugin.json is missing"),
        ("package", {"src/a.py": b""}, "pyproject.toml is missing"),
        ("package", {"pyproject.toml": b"["}, "cannot be read"),
        ("profile", {"src/profile.yaml": b"- 1\n"}, "cannot be read"),
        ("recipe", {"src/dataset.json": b"\xff"}, "cannot be read"),
    ],
)
def test_a_payload_without_a_readable_manifest_is_refused(
    shape: release.Shape, files: dict[str, bytes], message: str
) -> None:
    with pytest.raises(ConfigError, match=message):
        release.payload(shape, files)


def test_a_yaml_that_repeats_one_list_a_million_times_is_refused_at_once() -> None:
    lines = ["a0: &a0 [1, 1, 1, 1, 1, 1, 1, 1, 1, 1]"]
    lines += [f"a{n}: &a{n} [{', '.join([f'*a{n - 1}'] * 10)}]" for n in range(1, 12)]
    text = "\n".join(["schema: vth.profile.v2", "profile:", *(f"  {line}" for line in lines)])
    with pytest.raises(ConfigError, match="more than 200000 values"):
        release.payload("profile", {"src/profile.yaml": text.encode()})


# -------------------------------------------------------------------- a released version


@pytest.mark.parametrize(
    ("form", "file", "old", "new", "named"),
    [
        ("plugin", "src/main.js", '"use strict";', '"use strict";;', "src/main.js differs"),
        ("execution", "pyproject.toml", "[project]\n", '[project]\ndependencies = ["x"]\n',
         "pyproject.toml differs"),
        ("execution", CODE, '"""A demo', '"""Another demo', f"{CODE} differs"),
        ("profile", "src/profile.yaml", "taker_fee_bps: 10.0", "taker_fee_bps: 9.0",
         "src/profile.yaml differs"),
        ("dataset", "src/dataset.json", "2024-01-01", "2024-01-02", "src/dataset.json differs"),
    ],
)  # fmt: skip
def test_a_changed_payload_of_a_released_version_is_refused(
    form: str, file: str, old: str, new: str, named: str, tmp_path: Path
) -> None:
    entry = _repository(tmp_path, form)
    _git(_root(tmp_path), "tag", f"{KINDS[form]}/v1.0.0")
    commit = _git(_root(tmp_path), "rev-parse", "HEAD")
    same = check.run(form, entry, static=True)
    assert same.findings == () and same.not_compared is None, same.text()
    _edit(entry / file, old, new)
    report = check.run(form, entry, static=True)
    manifest = "pyproject.toml" if form == "execution" else file
    manifest = "src/vth-plugin.json" if form == "plugin" else manifest
    assert _released(report) == [
        f"1.0.0 is released at {commit[:12]} and {named} from it. A released version never "
        f"changes: give the next version in {manifest}."
    ], report.text()
    assert report.rules() == {"ENT-RELEASED"} and report.exit_code == 1


@pytest.mark.parametrize("form", list(KINDS))
def test_text_pictures_tests_and_docs_change_without_a_new_version(
    form: str, tmp_path: Path
) -> None:
    entry = _repository(tmp_path, form)
    _git(_root(tmp_path), "tag", f"{KINDS[form]}/v1.0.0")
    (entry / "DESCRIPTION.txt").write_text("The same thing in other words.\n")
    shutil.copyfile(entry / "assets" / "shot-1.png", entry / "assets" / "shot-2.png")
    for name in ("tests/new.md", "docs/more.md", "README.txt"):
        (entry / name).parent.mkdir(exist_ok=True)
        (entry / name).write_text("New.\n")
    if form == "execution":
        with (entry / "pyproject.toml").open("a") as handle:
            handle.write("\n[tool.ruff]\nline-length = 100\n")
    report = check.run(form, entry, static=True)
    assert report.findings == () and report.not_compared is None, report.text()


def test_the_name_of_the_schema_and_the_layout_of_the_file_are_no_change(tmp_path: Path) -> None:
    """Unchanged code moved from the version folder of an old release to ``src/``."""
    olds = {
        "profile": ("profile.yaml", "vth.profile.v2"),
        "dataset": ("dataset.json", "vth.dataset.v2"),
        "plugin": ("vth-plugin.json", "vth.plugin.v1"),
    }
    for form, (name, schema) in olds.items():
        entry = _repository(tmp_path / form, form)
        root = _root(tmp_path / form)
        src, old = entry / "src", entry / "1.0.0"
        shutil.copytree(src, old)
        text = (src / name).read_text()
        assert schema in text
        if form == "profile":
            text = "\n".join(line.removeprefix("  ") for line in text.splitlines()[3:]) + "\n"
        elif form == "dataset":
            document = json.loads(text)
            del document["version"]
            text = json.dumps({**document, "schema": "vth.dataset.v1"})
        else:
            (old / "tests").mkdir()
            (old / "tests" / "main.test.js").write_text('"use strict";\n')
        (old / name).write_text(text)
        shutil.rmtree(src)
        released = _commit(root, "the old layout")
        _git(root, "tag", f"{KINDS[form]}/v1.0.0")
        shutil.rmtree(old)
        shutil.copytree(FIXTURES / "_base" / form / "src", src)
        report = check.run(form, entry, static=True)
        assert report.findings == () and report.not_compared is None, report.text()
        _edit(src / name, "demo", "demo2") if form == "plugin" else (src / name).write_text(
            (src / name).read_text().replace("5.0", "6.0").replace("BTCUSDT", "ETHUSDT")
        )
        assert _released(check.run(form, entry, static=True)), (form, released)


def test_at_most_five_changed_files_are_named_new_and_removed_ones_too(tmp_path: Path) -> None:
    entry = _repository(tmp_path)
    _git(_root(tmp_path), "tag", f"{PAGE}/v1.0.0")
    (entry / "src" / "style.css").unlink()
    for name in "abcdef":
        (entry / "src" / f"{name}.txt").write_text("x\n")
    (message,) = _released(check.run("page", entry, static=True))
    assert "src/a.txt, src/b.txt, src/c.txt, src/d.txt, src/e.txt differ from it" in message
    assert "f.txt" not in message and "style.css" not in message


def test_the_next_version_is_compared_with_nothing_and_the_report_says_so(tmp_path: Path) -> None:
    entry = _repository(tmp_path)
    _git(_root(tmp_path), "tag", f"{PAGE}/v1.0.0")
    _edit(entry / "src" / "vth-plugin.json", '"1.0.0"', '"1.0.1"')
    _edit(entry / "CHANGELOG.md", "## 1.0.0", "## 1.0.1\n\nNext.\n\n## 1.0.0")
    _edit(entry / "src" / "main.js", '"use strict";', '"use strict";;')
    report = check.run("page", entry, static=True)
    assert report.findings == (), report.text()
    assert report.text() == (
        "not compared with a release: 1.0.1 is not released, there is no tag "
        f"{PAGE}/v1.0.1.\n0 failed, 0 warnings.\n"
    )


def test_a_step_that_is_not_asked_for_reads_no_release(tmp_path: Path) -> None:
    entry = _repository(tmp_path)
    _git(_root(tmp_path), "tag", f"{PAGE}/v1.0.0")
    _edit(entry / "src" / "main.js", '"use strict";', '"use strict";;')
    report = check.run("page", entry, static=True, only="syntax")
    assert report.text() == "0 failed, 0 warnings.\n"
    assert check.run("page", entry, static=True, only="entry").rules() == {"ENT-RELEASED"}


# ------------------------------------------------------- where the released files come from


@pytest.mark.parametrize("annotated", [False, True])
def test_a_tag_of_either_kind_names_the_release(annotated: bool, tmp_path: Path) -> None:
    entry = _repository(tmp_path)
    more = ["-a", "-m", "release"] if annotated else []
    _git(_root(tmp_path), "tag", *more, f"{PAGE}/v1.0.0")
    commit = _git(_root(tmp_path), "rev-parse", "HEAD")
    _edit(entry / "src" / "main.js", '"use strict";', '"use strict";;')
    _commit(_root(tmp_path))
    (message,) = _released(check.run("page", entry, static=True))
    assert message.startswith(f"1.0.0 is released at {commit[:12]} ")


def _catalog(tmp_path: Path, version: dict[str, object], **line: object) -> Path:
    entry = {"kind": "page", "owner": "kimnt93", "name": "demo", "versions": [version], **line}
    path = tmp_path / "index.json"
    other = {**entry, "name": "other", "versions": [{"version": "1.0.0", "commit": "f" * 40}]}
    schema = "vth.plugin.catalog.v3"
    path.write_text(json.dumps({"schema": schema, "entries": [other, entry]}))
    return path


def test_the_line_of_the_catalog_comes_before_the_tag(tmp_path: Path) -> None:
    entry = _repository(tmp_path)
    root = _root(tmp_path)
    listed = _git(root, "rev-parse", "HEAD")
    _edit(entry / "src" / "main.js", '"use strict";', '"use strict";;')
    _commit(root)
    _git(root, "tag", f"{PAGE}/v1.0.0")
    assert check.run("page", entry, static=True).findings == ()
    catalog = _catalog(tmp_path, {"version": "1.0.0", "commit": listed})
    (message,) = _released(check.run("page", entry, static=True, catalog=catalog))
    assert message.startswith(f"1.0.0 is released at {listed[:12]} ")
    unlisted = _catalog(tmp_path, {"version": "0.9.0", "commit": listed})
    assert check.run("page", entry, static=True, catalog=unlisted).findings == ()


def test_the_folder_of_the_catalog_line_is_the_version_folder(tmp_path: Path) -> None:
    entry = _repository(tmp_path)
    root = _root(tmp_path)
    (entry / "src").rename(entry / "1.0.0")
    listed = _commit(root, "old layout")
    (entry / "1.0.0").rename(entry / "src")
    line = {"version": "1.0.0", "commit": listed, "folder": f"{PAGE}/1.0.0"}
    report = check.run("page", entry, static=True, catalog=_catalog(tmp_path, line))
    assert report.findings == () and report.not_compared is None, report.text()
    line["folder"] = f"{PAGE}/1.0.9"
    with pytest.raises(ConfigError, match=r"has no src/vth-plugin\.json in"):
        check.run("page", entry, static=True, catalog=_catalog(tmp_path, line))


def test_a_package_of_a_version_1_catalog_is_read_in_its_folder(tmp_path: Path) -> None:
    entry = _repository(tmp_path, "execution", "execution/kimnt93.demo")
    commit = _git(_root(tmp_path), "rev-parse", "HEAD")
    line = {
        "kind": "execution", "name": "kimnt93.demo", "owner": "kimnt93",
        "folder": "execution/kimnt93.demo", "versions": [{"version": "1.0.0", "commit": commit}],
    }  # fmt: skip
    catalog = tmp_path / "index.json"
    catalog.write_text(json.dumps({"schema": "vth.plugin.catalog.v1", "plugins": [line]}))
    moved = _root(tmp_path) / "execution" / "kimnt93" / "demo"
    shutil.copytree(entry, moved)
    for folder in (entry, moved):
        report = check.run("execution", folder, static=True, catalog=catalog)
        assert report.findings == () and report.not_compared is None, report.text()
    _edit(moved / CODE, '"""A demo', '"""Another demo')
    assert _released(check.run("execution", moved, static=True, catalog=catalog))


def test_a_repository_of_one_plugin_has_the_entry_at_its_root(tmp_path: Path) -> None:
    entry = _repository(tmp_path, place="")
    root = _root(tmp_path)
    assert entry == root
    _git(root, "tag", "v1.0.0")
    copy = tmp_path / "scratch" / PAGE
    shutil.copytree(entry, copy, ignore=shutil.ignore_patterns(".git"))
    alone = check.run("page", copy, static=True)
    assert alone.not_compared == "the entry is in no git clone"
    same = check.run("page", copy, static=True, repository=root, place="")
    assert same.findings == () and same.not_compared is None, same.text()
    _edit(copy / "src" / "main.js", '"use strict";', '"use strict";;')
    assert _released(check.run("page", copy, static=True, repository=root, place=""))
    with pytest.raises(ConfigError, match="needs --place"):
        check.run("page", copy, static=True, repository=root)


def test_the_folder_of_the_entry_in_a_named_clone(tmp_path: Path) -> None:
    entry = _repository(tmp_path)
    root = _root(tmp_path)
    _git(root, "tag", f"{PAGE}/v1.0.0")
    copy = tmp_path / "scratch" / PAGE
    shutil.copytree(entry, copy)
    _edit(copy / "src" / "main.js", '"use strict";', '"use strict";;')
    assert _released(check.run("page", copy, static=True, repository=root, place=PAGE))
    assert check.run("page", entry, static=True, repository=root).not_compared is None
    for place in ("../x", "/etc", "a\\b"):
        with pytest.raises(ConfigError, match="not a folder inside"):
            check.run("page", copy, static=True, repository=root, place=place)
    for folder in (copy, root / "page", tmp_path / "none"):
        with pytest.raises(ConfigError, match=r"--repository .* is not"):
            check.run("page", copy, static=True, repository=folder, place=PAGE)


# ------------------------------------------------------------------- no git and a cut history


def test_without_git_there_is_nothing_to_compare_with(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    entry = _repository(tmp_path)
    copy = tmp_path / "scratch" / PAGE
    shutil.copytree(entry, copy)
    assert check.run("page", copy, static=True).not_compared == "the entry is in no git clone"
    which = shutil.which
    monkeypatch.setattr(shutil, "which", lambda name: None if name == "git" else which(name))
    report = check.run("page", entry, static=True)
    assert report.not_compared == "git is not installed" and report.exit_code == 0
    with pytest.raises(ConfigError, match="git is not installed"):
        check.run("page", copy, static=True, repository=_root(tmp_path), place=PAGE)


def _shallow(tmp_path: Path) -> Path:
    """A clone of depth 1, made after a second commit, without the tags."""
    root = _root(tmp_path)
    (root / "README.md").write_text("Later.\n")
    _commit(root)
    shallow = tmp_path / "shallow"
    git = shutil.which("git")
    assert git is not None
    subprocess.run(
        [git, "clone", "-q", "--depth", "1", "--no-tags", root.as_uri(), str(shallow)], check=True
    )
    return shallow / PAGE


def test_a_shallow_clone_without_the_tag_or_the_commit_is_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _repository(tmp_path)
    listed = _git(_root(tmp_path), "rev-parse", "HEAD")
    _git(_root(tmp_path), "tag", f"{PAGE}/v1.0.0")
    entry = _shallow(tmp_path)
    argv = ["--type", "page", "--entry", str(entry), "--static"]
    assert check.main(argv) == 2
    assert "fetch the full history and the tags" in capsys.readouterr().err
    catalog = _catalog(tmp_path, {"version": "1.0.0", "commit": listed})
    assert check.main([*argv, "--catalog", str(catalog)]) == 2
    assert f"{listed[:12]} is not in shallow: fetch the full history" in capsys.readouterr().err


def test_a_commit_the_whole_clone_does_not_have_is_an_error_too(tmp_path: Path) -> None:
    entry = _repository(tmp_path)
    for commit in ("a" * 40, "abc", 7):
        catalog = _catalog(tmp_path, {"version": "1.0.0", "commit": commit})
        with pytest.raises(ConfigError, match="commit"):
            check.run("page", entry, static=True, catalog=catalog)


def test_a_tag_without_the_entry_is_an_error(tmp_path: Path) -> None:
    entry = _repository(tmp_path)
    (entry / "src").rename(entry / "code")
    _commit(_root(tmp_path))
    _git(_root(tmp_path), "tag", f"{PAGE}/v1.0.0")
    (entry / "code").rename(entry / "src")
    with pytest.raises(ConfigError, match=f"no src/vth-plugin.json in {PAGE} or {PAGE}/1.0.0"):
        check.run("page", entry, static=True)


def test_git_refusing_to_read_the_clone_is_an_error(tmp_path: Path) -> None:
    entry = _repository(tmp_path)
    (_root(tmp_path) / ".git" / "config").write_text("[core\n")
    with pytest.raises(ConfigError, match="git cannot read the clone"):
        check.run("page", entry, static=True)


# --------------------------------------------------------------------------- version folders


@pytest.mark.parametrize(
    "name", ["1.0.1", "v1.0.1", "1.0.1-rc.1", "1.0.1+build", "10.20.30", "v0.0.0-a+b"]
)
def test_a_folder_named_like_a_version_is_refused_once(name: str, tmp_path: Path) -> None:
    entry = tmp_path / PAGE
    shutil.copytree(FIXTURES / "_base" / "plugin", entry)
    for folder in (name, f"docs/{name}/1.0.2"):
        (entry / folder).mkdir(parents=True)
        (entry / folder / "a.md").write_text("a\n")
        (entry / folder / "b.md").write_text("b\n")
    report = check.run("page", entry, static=True)
    message = (
        "/ is named like a version. A version is a release, not a folder: put the code in src/ "
        "and write the version in src/vth-plugin.json."
    )
    assert [(f.path, f.rule, f.message) for f in report.findings] == [
        (folder, "ENT-VERSION-FOLDER", f"{folder}{message}")
        for folder in sorted((name, f"docs/{name}"))
    ]


@pytest.mark.parametrize("form", ["execution", "profile", "dataset"])
def test_the_message_names_the_manifest_of_the_kind(form: str, tmp_path: Path) -> None:
    entry = tmp_path / KINDS[form]
    shutil.copytree(FIXTURES / "_base" / form, entry)
    (entry / "1.0.0").mkdir()
    (entry / "1.0.0" / "a.md").write_text("a\n")
    report = check.run(form, entry, static=True)
    manifest = release.MANIFEST_OF[check_release.shape_of_form(form)]  # type: ignore[arg-type]
    (finding,) = report.findings
    assert finding.rule == "ENT-VERSION-FOLDER"
    assert finding.message.endswith(f"write the version in {manifest}.")


@pytest.mark.parametrize("name", ["1.0", "v1", "1.0.0.1", "a1.0.0", "1.0.0rc1", "release-1.0.0"])
def test_another_name_and_a_file_named_like_a_version_pass(name: str, tmp_path: Path) -> None:
    entry = tmp_path / PAGE
    shutil.copytree(FIXTURES / "_base" / "plugin", entry)
    (entry / "docs" / name).mkdir(parents=True)
    (entry / "docs" / name / "a.md").write_text("a\n")
    (entry / "docs" / "1.0.1").write_text("a file\n")
    assert check.run("page", entry, static=True).findings == ()


# ----------------------------------------------------------------------------- the command


@pytest.mark.parametrize(
    ("rule_id", "said"),
    [("ENT-VERSION-FOLDER", "src/"), ("ENT-RELEASED", "src/main.js")],
)
def test_the_command_on_the_fixtures(
    rule_id: str, said: str, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = ["--type", "page", "--static", "--entry"]
    assert check.main([*argv, str(FIXTURES / rule_id / "bad")]) == 1
    (line, summary) = capsys.readouterr().out.splitlines()[:: 1 if rule_id == "ENT-RELEASED" else 2]
    assert line.startswith(f"{rule_id} ") and said in line
    assert summary == "1 failed, 0 warnings."
    assert check.main([*argv, str(FIXTURES / rule_id / "good")]) == 0


def test_the_command_takes_a_repository_and_a_place(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    entry = _repository(tmp_path, place="")
    _git(_root(tmp_path), "tag", "v1.0.0")
    copy = tmp_path / "scratch" / PAGE
    shutil.copytree(entry, copy, ignore=shutil.ignore_patterns(".git"))
    argv = ["--type", "page", "--entry", str(copy), "--static"]
    argv += ["--repository", str(_root(tmp_path)), "--place", ""]
    assert check.main(argv) == 0
    assert capsys.readouterr().out == "0 failed, 0 warnings.\n"
    _edit(copy / "src" / "main.js", '"use strict";', '"use strict";;')
    assert check.main(argv) == 1
    assert "ENT-RELEASED src/vth-plugin.json 1.0.0 is released at" in capsys.readouterr().out
