"""``latest`` of a catalog line whose every version is yanked (Spec 41 section 15.2)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from vector_trading.errors import ConfigError
from vector_trading.extensions.catalog import CATALOG_SCHEMA, Catalog, parse_catalog
from vector_trading.services import plugin_packages

NAME = "yahoo-chart"
C1, C2 = "1" * 40, "2" * 40


def manifest(version: str) -> str:
    return json.dumps(
        {
            "schema": "vth.plugin.v1",
            "name": NAME,
            "title": NAME,
            "version": version,
            "entry": "index.html",
            "host_api": 1,
            "sends": "Nothing.",
        }
    )


def js_row(latest: str, versions: dict[str, bool]) -> dict[str, Any]:
    """A JS line; ``versions`` maps each version to its ``yanked`` flag."""
    return {
        "name": NAME,
        "title": "Yahoo chart",
        "latest": latest,
        "versions": [
            {"version": v, "folder": f"plugins/{NAME}/{v}", "yanked": yanked}
            for v, yanked in versions.items()
        ],
    }


def py_row(latest: str, versions: dict[str, tuple[str, bool]]) -> dict[str, Any]:
    """A package line; ``versions`` maps each version to its commit and ``yanked`` flag."""
    return {
        "name": "vector-trading-exec",
        "title": "Exec algorithms",
        "kind": "execution",
        "folder": "execution/exec",
        "latest": latest,
        "versions": [
            {"version": v, "commit": commit, "yanked": yanked}
            for v, (commit, yanked) in versions.items()
        ],
    }


def parse(*rows: dict[str, Any]) -> Catalog:
    document = {"schema": CATALOG_SCHEMA, "plugins": list(rows)}
    folders = {
        item["folder"]: manifest(item["version"])
        for row in rows
        for item in row["versions"]
        if "folder" in item
    }
    return parse_catalog(
        json.dumps(document), source_id="github", revision="a" * 40, manifest_of=folders.get
    )


def refused(row: dict[str, Any], match: str) -> None:
    with pytest.raises(ConfigError, match=rf"catalog: plugin \S+: .*{match}"):
        parse(row)


def row_versions(row: dict[str, Any]) -> dict[str, bool]:
    return {item["version"]: item["yanked"] for item in row["versions"]}


# ------------------------------------------------------------ every version is yanked: accepted


def test_a_line_whose_only_version_is_yanked_parses_and_keeps_latest_on_it() -> None:
    entry = parse(js_row("1.0.0", {"1.0.0": True})).plugins[0]
    assert entry.latest == "1.0.0"
    assert [(v.version, v.yanked) for v in entry.versions] == [("1.0.0", True)]
    assert entry.resolve(None).version == "1.0.0"


def test_a_line_whose_every_version_is_yanked_keeps_latest_on_the_highest() -> None:
    entry = parse(js_row("1.10.0", {"1.10.0": True, "1.9.0": True})).plugins[0]
    assert entry.latest == "1.10.0"
    assert [v.version for v in entry.versions] == ["1.9.0", "1.10.0"]


def test_when_every_version_is_yanked_a_prerelease_on_top_is_latest() -> None:
    entry = parse(js_row("2.0.0-rc.1", {"1.0.0": True, "2.0.0-rc.1": True})).plugins[0]
    assert entry.latest == "2.0.0-rc.1"


def test_a_package_line_whose_only_version_is_yanked_parses() -> None:
    entry = parse(py_row("0.1.0", {"0.1.0": (C1, True)})).plugins[0]
    assert (entry.latest, entry.version("0.1.0").yanked) == ("0.1.0", True)


def test_when_every_version_is_yanked_latest_must_still_be_the_highest() -> None:
    row = js_row("1.0.0", {"1.0.0": True, "1.1.0": True})
    refused(
        row, r"latest is 1\.0\.0, but every version is yanked, and the highest version is 1\.1\.0"
    )
    package = py_row("0.1.0", {"0.1.0": (C1, True), "0.2.0": (C2, True)})
    refused(package, r"latest is 0\.1\.0, but every version is yanked, and the highest version is")
    refused(js_row("3.0.0", {"1.0.0": True}), r"latest 3\.0\.0 is not one of its versions")


def test_a_yanked_latest_still_installs_only_when_chosen_on_purpose() -> None:
    entry = parse(js_row("1.0.0", {"1.0.0": True})).plugins[0]
    with pytest.raises(ConfigError, match=r"1\.0\.0 is yanked"):
        plugin_packages.choose(entry, None, False)
    with pytest.raises(ConfigError, match=r"1\.0\.0 is yanked"):
        plugin_packages.choose(entry, "latest", False)
    assert plugin_packages.choose(entry, "1.0.0", True).version == "1.0.0"


# ------------------------------------------------ a version that is not yanked: the rule stays


def test_a_yanked_latest_next_to_a_version_that_is_not_yanked_is_refused() -> None:
    refused(js_row("1.1.0", {"1.0.0": False, "1.1.0": True}), r"latest 1\.1\.0 is yanked")
    package = py_row("0.2.0", {"0.1.0": (C1, False), "0.2.0": (C2, True)})
    refused(package, r"latest 0\.2\.0 is yanked")


def test_a_yanked_latest_next_to_a_prerelease_that_is_not_yanked_is_refused() -> None:
    row = js_row("1.0.0", {"1.0.0": True, "1.1.0-rc.1": False})
    refused(row, r"latest 1\.0\.0 is yanked")
    refused(js_row("1.1.0-rc.1", row_versions(row)), "no version is a release that is not yanked")


def test_latest_is_the_highest_release_that_is_not_yanked() -> None:
    versions = {"1.0.0": False, "1.1.0": False, "1.2.0": True}
    assert parse(js_row("1.1.0", versions)).plugins[0].latest == "1.1.0"
    refused(js_row("1.0.0", versions), r"the highest release that is not yanked is 1\.1\.0")


# ---------------------------------------------------------- the parser on a fixture index file

_RUN = """
import sys
from pathlib import Path
from vector_trading.errors import ConfigError
from vector_trading.extensions.catalog import parse_catalog

root = Path(sys.argv[1])


def manifest_of(folder):
    path = root / folder / "vth-plugin.json"
    return path.read_text(encoding="utf-8") if path.is_file() else None


try:
    catalog = parse_catalog(
        (root / "index.json").read_text(encoding="utf-8"),
        source_id="github",
        revision="a" * 40,
        manifest_of=manifest_of,
    )
except ConfigError as exc:
    sys.stderr.write(f"{exc}\\n")
    sys.exit(1)
for entry in catalog.plugins:
    sys.stdout.write(f"{entry.name} {entry.latest}\\n")
"""


def run_on_fixture(tmp_path: Path, row: dict[str, Any]) -> subprocess.CompletedProcess[str]:
    (tmp_path / "index.json").write_text(
        json.dumps({"schema": CATALOG_SCHEMA, "plugins": [row]}), encoding="utf-8"
    )
    for item in row["versions"]:
        folder = tmp_path / item["folder"]
        folder.mkdir(parents=True)
        (folder / "vth-plugin.json").write_text(manifest(item["version"]), encoding="utf-8")
    return subprocess.run(
        [sys.executable, "-I", "-c", _RUN, str(tmp_path)],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )


def test_the_parser_exits_0_on_a_fixture_index_whose_only_version_is_yanked(
    tmp_path: Path,
) -> None:
    done = run_on_fixture(tmp_path, js_row("1.0.0", {"1.0.0": True}))
    assert (done.returncode, done.stdout, done.stderr) == (0, f"{NAME} 1.0.0\n", "")


def test_the_parser_fails_on_a_fixture_index_with_a_yanked_latest_next_to_a_release(
    tmp_path: Path,
) -> None:
    done = run_on_fixture(tmp_path, js_row("1.1.0", {"1.0.0": False, "1.1.0": True}))
    assert (done.returncode, done.stdout) == (1, "")
    assert "latest 1.1.0 is yanked; a yanked version is never latest." in done.stderr
