"""An entry whose one version is yanked passes the entry checks, and the summary says that only the
secret scan read it (``vector_trading/extensions/check.py``, ``check_syntax.py``, Spec 41
section 17.5).

``check_fixtures/JS-API/bad-only-yanked`` is a page of the version 1.0.0 that calls
``vth.usage`` its manifest does not grant.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from vector_trading.extensions import check, check_repo
from vector_trading.extensions.rules import Finding

ONLY_YANKED = check.FIXTURES / "JS-API" / "bad-only-yanked"
USAGE = Finding("src/main.js", 11, "JS-API", "calls vth.usage without the permission usage.read.")
NO_MANIFEST = Finding("src/vth-plugin.json", 0, "MAN-PARSE", "is missing or not UTF-8 text.")
NOTE = "the version of the entry is yanked: only the secret scan read it.\n"


def _built(tmp_path: Path) -> Path:
    type_, entry, _ = check.materialize(ONLY_YANKED, tmp_path)
    assert type_ == "plugin"
    return entry


def _catalog(root: Path, yanked: bool) -> Path:
    version = {"version": "1.0.0", "folder": "page/equitysi/demo/1.0.0", "yanked": yanked}
    line = {"name": "demo", "title": "Demo chart", "latest": "1.0.0", "versions": [version]}
    path = root / "index.json"
    path.write_text(json.dumps({"plugins": [line]}), encoding="utf-8")
    return path


def test_an_entry_whose_only_version_is_yanked_passes(tmp_path: Path) -> None:
    report = check.run("plugin", _built(tmp_path), yanked=["1.0.0"])
    assert report.findings == (), report.text()
    assert report.exit_code == 0
    assert (report.skipped, report.all_yanked) == (("1.0.0",), True)
    assert report.text() == f"skipped yanked versions (1): 1.0.0.\n{NOTE}0 failed, 0 warnings.\n"


def test_the_same_entry_without_the_yanked_mark_fails_as_today(tmp_path: Path) -> None:
    report = check.run("plugin", _built(tmp_path))
    assert report.findings == (USAGE,), report.text()
    assert report.exit_code == 1
    assert (report.skipped, report.all_yanked) == ((), False)
    assert "yanked" not in report.text()


def test_the_catalog_gives_the_mark_of_every_version(tmp_path: Path) -> None:
    entry = _built(tmp_path)
    passed = check.run("plugin", entry, catalog=_catalog(tmp_path, yanked=True))
    assert (passed.findings, passed.all_yanked) == ((), True), passed.text()
    failed = check.run("plugin", entry, catalog=_catalog(tmp_path, yanked=False))
    assert (failed.findings, failed.all_yanked) == ((USAGE,), False), failed.text()


def test_an_entry_with_no_code_and_no_mark_still_fails(tmp_path: Path) -> None:
    entry = _built(tmp_path)
    shutil.rmtree(entry / "src")
    report = check.run("plugin", entry)
    assert report.findings == (NO_MANIFEST,), report.text()
    assert report.exit_code == 1
    assert not report.all_yanked and "yanked" not in report.text()


def test_a_later_version_is_checked_in_full(tmp_path: Path) -> None:
    entry = _built(tmp_path)
    path = entry / "src" / "vth-plugin.json"
    path.write_text(path.read_text().replace('"version": "1.0.0"', '"version": "1.0.1"'))
    changelog = entry / "CHANGELOG.md"
    changelog.write_text("# Changelog\n\n## 1.0.1\n\nNext.\n\n## 1.0.0\n\nFirst.\n")
    report = check.run("plugin", entry, yanked=["1.0.0"])
    assert report.findings == (USAGE,), report.text()
    assert report.exit_code == 1
    assert (report.skipped, report.all_yanked) == ((), False)
    assert NOTE not in report.text()


def test_the_secret_scan_still_fails_an_entry_whose_every_version_is_yanked(
    tmp_path: Path,
) -> None:
    entry = _built(tmp_path)
    key = "".join(["AK", "IAZQ4X7VB2MK9PL3TR"])
    (entry / "src" / "keys.js").write_text(f'var ACCESS = "{key}";\n', encoding="utf-8")
    report = check.run("plugin", entry, yanked=["1.0.0"])
    assert {f.path for f in report.findings} == {"src/keys.js"}, report.text()
    assert report.exit_code == 1
    assert report.all_yanked


@pytest.mark.parametrize("type_", list(check_repo.FIXTURE_ENTRY))
def test_each_kind_with_its_version_yanked_passes(type_: str, tmp_path: Path) -> None:
    entry = tmp_path / check_repo.FIXTURE_ENTRY[type_]
    shutil.copytree(check.FIXTURES / "_base" / type_, entry)
    for static in (False, True):
        report = check.run(type_, entry, static=static, yanked=["1.0.0"])
        assert report.findings == (), report.text()
        assert report.all_yanked and report.text().endswith(f"{NOTE}0 failed, 0 warnings.\n")


def test_the_command_passes_an_entry_whose_only_version_is_yanked(
    capsys: pytest.CaptureFixture[str],
) -> None:
    argv = ["--type", "plugin", "--entry", str(ONLY_YANKED)]
    assert check.main([*argv, "--yanked", "1.0.0"]) == 0
    assert capsys.readouterr().out.endswith(NOTE + "0 failed, 0 warnings.\n")
    assert check.main([*argv, "--static", "--yanked", "1.0.0"]) == 0
    assert NOTE in capsys.readouterr().out
    assert check.main(argv) == 1
    out = capsys.readouterr().out
    assert USAGE.text() in out and "yanked" not in out
