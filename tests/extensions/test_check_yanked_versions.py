"""An entry whose stated version is yanked is read by the secret scan alone
(``vector_trading/extensions/check.py``, ``check_syntax.py``, Spec 41 section 17.5).

``check_fixtures/JS-API/bad-yanked`` is a page of the version 1.0.0 whose code calls ``vth.usage``,
which its manifest does not grant; ``check_fixtures/JS-API/good-own-version`` calls ``vth.system``,
which its manifest grants.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from vector_trading.extensions import check
from vector_trading.extensions.check_syntax import yanked_folders
from vector_trading.extensions.rules import Finding, rule

YANKED = check.FIXTURES / "JS-API" / "bad-yanked"
OWN_VERSION = check.FIXTURES / "JS-API" / "good-own-version"
#: Where ``src/main.js`` of ``bad-yanked`` calls ``vth.usage``.
USAGE = Finding("src/main.js", 11, "JS-API", "calls vth.usage without the permission usage.read.")


def _built(fixture: Path, tmp_path: Path) -> Path:
    type_, entry, _ = check.materialize(fixture, tmp_path)
    assert type_ == "plugin"
    return entry


def _reader(tmp_path: Path) -> Path:
    """A community page of the version 1.0.0 that lists ``system.read`` in an iframe
    (HC-IFRAME-READ)."""
    entry = tmp_path / "page" / "kimnt93" / "demo"
    shutil.copytree(check.FIXTURES / "_base" / "plugin", entry)
    path = entry / "src" / "vth-plugin.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    document.update(permissions=["market.read", "system.read"], host_api=2)
    path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    return entry


def _catalog(root: Path, schema: str, owner: str, yanked: bool, version: str = "1.0.0") -> Path:
    """A catalog of version 1, 2 or 3 with a line that is not the entry's and one that may be."""
    key = "plugins" if schema.endswith("v1") else "entries"
    item: dict[str, object] = {"version": version, "yanked": yanked}
    line: dict[str, object] = {"name": "demo", "owner": owner, "versions": [item]}
    if key == "entries":
        line["kind"] = "page"
    other = {**line, "name": "other", "versions": [{"version": "1.0.0", "yanked": True}]}
    path = root / "index.json"
    path.write_text(json.dumps({"schema": schema, key: [other, line]}), encoding="utf-8")
    return path


def test_a_yanked_version_is_read_by_the_secret_scan_alone(tmp_path: Path) -> None:
    report = check.run("plugin", _built(YANKED, tmp_path), yanked={"1.0.0"})
    assert report.findings == (), report.text()
    assert report.exit_code == 0
    assert (report.skipped, report.all_yanked) == (("1.0.0",), True)
    assert report.text().startswith("skipped yanked versions (1): 1.0.0.\n")


def test_the_same_version_not_yanked_fails(tmp_path: Path) -> None:
    report = check.run("plugin", _built(YANKED, tmp_path))
    assert report.findings == (USAGE,), report.text()
    assert report.exit_code == 1
    assert (report.skipped, report.all_yanked) == ((), False)
    assert "yanked" not in report.text()


def test_a_file_may_use_an_api_its_manifest_grants(tmp_path: Path) -> None:
    entry = _built(OWN_VERSION, tmp_path)
    assert "vth.system" in (entry / "src" / "main.js").read_text(encoding="utf-8")
    report = check.run("plugin", entry)
    assert report.findings == (), report.text()


@pytest.mark.parametrize("schema", [f"vth.plugin.catalog.v{n}" for n in (1, 2, 3)])
def test_a_catalog_of_every_version_gives_the_yanked_mark(schema: str, tmp_path: Path) -> None:
    entry = _reader(tmp_path)
    passed = check.run("page", entry, catalog=_catalog(tmp_path, schema, "kimnt93", True))
    assert (passed.findings, passed.skipped) == ((), ("1.0.0",)), passed.text()
    for owner, yanked, version in (
        ("kimnt93", False, "1.0.0"),
        ("equitysi", True, "1.0.0"),
        ("kimnt93", True, "0.9.0"),  # another version of the entry is yanked
    ):
        catalog = _catalog(tmp_path, schema, owner, yanked, version)
        failed = check.run("page", entry, static=True, only="hardcode", catalog=catalog)
        assert failed.rules() == {"HC-IFRAME-READ"} and failed.skipped == ()


def test_the_secret_scan_still_reads_a_yanked_version(tmp_path: Path) -> None:
    entry = _built(YANKED, tmp_path)
    key = "".join(["AK", "IAZQ4X7VB2MK9PL3TR"])
    (entry / "src" / "keys.js").write_text(f'var ACCESS = "{key}";\n', encoding="utf-8")
    report = check.run("plugin", entry, yanked={"1.0.0"})
    assert {f.path for f in report.findings} == {"src/keys.js"}, report.text()
    assert {rule(f.rule).step for f in report.findings} == {"secret"}
    assert report.exit_code == 1


@pytest.mark.parametrize("version", ["9.9.9", "assets", "../1.0.0", "1.0"])
def test_a_yanked_version_the_entry_does_not_state_changes_nothing(
    version: str, tmp_path: Path
) -> None:
    report = check.run("plugin", _built(YANKED, tmp_path), yanked=[version])
    assert (report.findings, report.skipped) == ((USAGE,), ())


def test_the_stated_version_of_a_package_may_be_yanked_too(tmp_path: Path) -> None:
    type_, entry, _ = check.materialize(check.FIXTURES / "HC-PATH" / "bad", tmp_path)
    assert type_ in ("data", "execution", "broker")
    assert check.run(type_, entry, static=True).rules() == {"HC-PATH"}
    report = check.run(type_, entry, static=True, yanked=["1.0.0"])
    assert (report.findings, report.skipped) == ((), ("1.0.0",)), report.text()
    kind, name = check.KIND_OF_FORM[type_], "demo"  # type: ignore[index]
    line = {"kind": kind, "owner": "kimnt93", "name": name, "package": "kimnt93.demo"}
    line["versions"] = [{"version": "1.0.0", "yanked": True}]  # type: ignore[assignment]
    path = tmp_path / "index.json"
    path.write_text(json.dumps({"entries": [line]}), encoding="utf-8")
    assert yanked_folders(type_, entry, (), path) == ("1.0.0",)  # type: ignore[arg-type]


def test_the_command_takes_yanked_and_catalog(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = ["--type", "plugin", "--entry", str(YANKED)]
    assert check.main([*argv, "--yanked", "1.0.0"]) == 0
    assert "skipped yanked versions (1): 1.0.0." in capsys.readouterr().out
    assert check.main(argv) == 1
    assert USAGE.text() in capsys.readouterr().out
    entry = _reader(tmp_path)
    schema = "vth.plugin.catalog.v2"
    catalog = ["--type", "plugin", "--entry", str(entry), "--catalog"]
    assert check.main([*catalog, str(_catalog(tmp_path, schema, "kimnt93", True))]) == 0
    assert check.main([*catalog, str(_catalog(tmp_path, schema, "equitysi", True))]) == 1
    (tmp_path / "broken.json").write_text("{", encoding="utf-8")
    assert check.main([*catalog, str(tmp_path / "broken.json")]) == 2
    assert "is not a readable catalog" in capsys.readouterr().err
