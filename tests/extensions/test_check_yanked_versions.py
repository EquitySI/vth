"""The entry checks judge each version folder by its own manifest and skip a yanked version
(``vector_trading/extensions/check.py``, ``check_syntax.py``, Spec 41 section 17.5).

``check_fixtures/JS-API/bad-yanked`` is an entry with 1.0.0, whose code calls ``vth.usage`` its
manifest does not grant, and 1.0.1, whose manifest is smaller and whose code is clean;
``check_fixtures/JS-API/good-own-version`` calls ``vth.system`` in 1.0.0, which only the manifest
of 1.0.0 grants.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from vector_trading.errors import ConfigError
from vector_trading.extensions import check
from vector_trading.extensions.rules import Finding, rule

YANKED = check.FIXTURES / "JS-API" / "bad-yanked"
OWN_VERSION = check.FIXTURES / "JS-API" / "good-own-version"
#: Where ``1.0.0/main.js`` of ``bad-yanked`` calls ``vth.usage``.
USAGE = Finding("1.0.0/main.js", 11, "JS-API", "calls vth.usage without the permission usage.read.")


def _built(fixture: Path, tmp_path: Path) -> Path:
    type_, entry, _ = check.materialize(fixture, tmp_path)
    assert type_ == "plugin"
    return entry


def _manifest(entry: Path, version: str, permissions: list[str]) -> None:
    path = entry / version / "vth-plugin.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    document.update(version=version, permissions=permissions, host_api=2)
    path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")


def _two_versions(tmp_path: Path) -> Path:
    """A community entry whose 1.0.0 lists ``system.read`` in an iframe plugin (HC-IFRAME-READ)
    and whose 1.0.1 has the smaller manifest of the base entry."""
    entry = tmp_path / "plugins" / "kimnt93" / "demo"
    shutil.copytree(check.FIXTURES / "_base" / "plugin", entry)
    shutil.copytree(entry / "1.0.0", entry / "1.0.1")
    _manifest(entry, "1.0.0", ["market.read", "system.read"])
    _manifest(entry, "1.0.1", ["market.read"])
    changelog = entry / "CHANGELOG.md"
    changelog.write_text("# Changelog\n\n## 1.0.1\n\nSmaller.\n\n## 1.0.0\n\nFirst.\n")
    return entry


def _catalog(root: Path, owner: str, yanked: bool) -> Path:
    line = {
        "name": "demo",
        "owner": owner,
        "title": "Demo chart",
        "latest": "1.0.1",
        "versions": [
            {"version": "1.0.0", "folder": f"plugins/{owner}/demo/1.0.0", "yanked": yanked},
            {"version": "1.0.1", "folder": f"plugins/{owner}/demo/1.0.1", "yanked": False},
        ],
    }
    other = dict(line, name="other", versions=[dict(line["versions"][1], yanked=True)])
    path = root / "index.json"
    document = {"schema": "vth.plugin.catalog.v1", "plugins": [other, line]}
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def test_a_yanked_version_is_skipped_and_the_entry_passes(tmp_path: Path) -> None:
    report = check.run("plugin", _built(YANKED, tmp_path), yanked={"1.0.0"})
    assert report.findings == (), report.text()
    assert report.exit_code == 0
    assert report.skipped == ("1.0.0",)
    assert report.text() == "skipped yanked versions (1): 1.0.0.\n0 failed, 0 warnings.\n"


def test_the_same_version_not_yanked_fails_where_it_does_today(tmp_path: Path) -> None:
    report = check.run("plugin", _built(YANKED, tmp_path))
    assert report.findings == (USAGE,), report.text()
    assert report.exit_code == 1
    assert report.skipped == ()
    assert "skipped" not in report.text()


def test_a_file_may_use_an_api_only_its_own_version_grants(tmp_path: Path) -> None:
    entry = _built(OWN_VERSION, tmp_path)
    assert "vth.system" in (entry / "1.0.0" / "main.js").read_text(encoding="utf-8")
    report = check.run("plugin", entry)
    assert report.findings == (), report.text()
    (entry / "1.0.1" / "main.js").write_text('"use strict";\nvth.system.sample({});\n')
    later = check.run("plugin", entry, only="syntax")
    assert later.findings == (
        Finding(
            "1.0.1/main.js", 2, "JS-API", "calls vth.system without the permission system.read."
        ),
    ), later.text()


def test_an_iframe_rule_on_a_yanked_version_is_skipped(tmp_path: Path) -> None:
    entry = _two_versions(tmp_path)
    found = check.run("plugin", entry)
    assert found.findings == (
        Finding("1.0.0/vth-plugin.json", 0, "HC-IFRAME-READ",
                "lists system.read in an iframe plugin of kimnt93: an iframe plugin holds it "
                "only when its owner is the official one; make the plugin a worker (runtime "
                "worker, host API 4) or remove it."),
    ), found.text()  # fmt: skip
    skipped = check.run("plugin", entry, yanked=["1.0.0"])
    assert skipped.findings == (), skipped.text()
    assert skipped.skipped == ("1.0.0",)


def test_the_catalog_gives_the_yanked_mark(tmp_path: Path) -> None:
    entry = _two_versions(tmp_path)
    passed = check.run("plugin", entry, catalog=_catalog(tmp_path, "kimnt93", yanked=True))
    assert (passed.findings, passed.skipped) == ((), ("1.0.0",)), passed.text()
    failed = check.run("plugin", entry, catalog=_catalog(tmp_path, "kimnt93", yanked=False))
    assert failed.rules() == {"HC-IFRAME-READ"} and failed.skipped == ()
    another = check.run("plugin", entry, catalog=_catalog(tmp_path, "equitysi", yanked=True))
    assert another.rules() == {"HC-IFRAME-READ"} and another.skipped == ()


def test_the_secret_scan_still_reads_a_yanked_version(tmp_path: Path) -> None:
    entry = _built(YANKED, tmp_path)
    key = "".join(["AK", "IAZQ4X7VB2MK9PL3TR"])
    (entry / "1.0.0" / "keys.js").write_text(f'var ACCESS = "{key}";\n', encoding="utf-8")
    report = check.run("plugin", entry, yanked={"1.0.0"})
    assert {f.path for f in report.findings} == {"1.0.0/keys.js"}, report.text()
    assert {rule(f.rule).step for f in report.findings} == {"secret"}
    assert report.exit_code == 1


@pytest.mark.parametrize("version", ["9.9.9", "assets", "../1.0.0", "1.0"])
def test_a_yanked_version_must_be_a_version_folder(version: str, tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not a version folder"):
        check.run("plugin", _built(YANKED, tmp_path), yanked=[version])


def test_a_package_entry_has_no_yanked_folder(tmp_path: Path) -> None:
    type_, entry, _ = check.materialize(check.FIXTURES / "HC-PATH" / "good", tmp_path)
    assert type_ in ("data", "execution", "broker")
    (entry / "1.0.0").mkdir()
    with pytest.raises(ConfigError, match="no version folder"):
        check.run(type_, entry, yanked=["1.0.0"])


def test_the_command_takes_yanked_and_catalog(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = ["--type", "plugin", "--entry", str(YANKED)]
    assert check.main([*argv, "--yanked", "1.0.0"]) == 0
    assert "skipped yanked versions (1): 1.0.0." in capsys.readouterr().out
    assert check.main(argv) == 1
    assert USAGE.text() in capsys.readouterr().out
    entry = _two_versions(tmp_path)
    catalog = ["--type", "plugin", "--entry", str(entry), "--catalog"]
    assert check.main([*catalog, str(_catalog(tmp_path, "kimnt93", yanked=True))]) == 0
    assert check.main([*catalog, str(_catalog(tmp_path, "kimnt93", yanked=False))]) == 1
    (tmp_path / "broken.json").write_text("{", encoding="utf-8")
    assert check.main([*catalog, str(tmp_path / "broken.json")]) == 2
    assert check.main([*argv, "--yanked", "2.0.0"]) == 2
    assert "not a version folder" in capsys.readouterr().err
