"""The fixtures of the checker (``vector_trading/extensions/check_fixtures/``, Spec 41 section 17.5)
and of the logic check (``vector_trading/extensions/logic/fixtures/``, Spec 43 section 5.5) ship in
the wheel: every file of both folders matches a maturin ``include`` glob of ``pyproject.toml``."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
FOLDER = "vector_trading/extensions/check_fixtures"
LOGIC_FOLDER = "vector_trading/extensions/logic/fixtures"


def _regex(glob: str) -> re.Pattern[str]:
    out = []
    i = 0
    while i < len(glob):
        if glob.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif glob[i] == "*":
            out.append("[^/]*")
            i += 1
        else:
            out.append(re.escape(glob[i]))
            i += 1
    return re.compile("".join(out))


def _files(folder: str = FOLDER) -> list[str]:
    root = REPO / folder
    return sorted(
        p.relative_to(REPO).as_posix()
        for p in root.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts
    )


def _unmatched(files: list[str]) -> list[str]:
    """The files that no ``include`` glob of the wheel matches."""
    config = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    globs = [_regex(g) for g in config["tool"]["maturin"]["include"]]
    return [f for f in files if not any(g.fullmatch(f) for g in globs)]


def test_every_fixture_file_matches_a_wheel_include_glob() -> None:
    files = _files()
    assert len(files) > 100
    shipped = {f.split("/")[3] for f in files}
    assert shipped >= {"_base", "SEC-PATTERN", "MAN-ADJUSTED", "CON-STREAM", "HC-IFRAME-READ"}
    assert shipped >= {"ENT-VERSION-FOLDER", "ENT-RELEASED"}
    assert not _unmatched(files)


def test_every_fixture_of_the_logic_check_matches_a_wheel_include_glob() -> None:
    files = _files(LOGIC_FOLDER)
    packages = {f.split("/")[5] for f in files if f.endswith("/pyproject.toml")}
    assert packages >= {"good", "not-pure", "off-step", "short-plan", "wait-past"}
    assert not _unmatched(files)


def test_the_glob_reaches_a_nested_file_and_stays_in_the_folder() -> None:
    glob = _regex(f"{FOLDER}/**/*")
    assert glob.fullmatch(f"{FOLDER}/_base/data/src/vth/community_kimnt93/demo/__init__.py")
    assert glob.fullmatch(f"{FOLDER}/SEC-URL/bad/fixture.json")
    assert not glob.fullmatch("vector_trading/extensions/check.py")


def test_the_stream_and_iframe_fixtures_ship() -> None:
    glob = _regex(f"{FOLDER}/**/*")
    for path in (
        f"{FOLDER}/CON-STREAM/good-polled/fixture.json",
        f"{FOLDER}/HC-IFRAME-READ/bad-broker/src/vth-plugin.json",
    ):
        assert (REPO / path).is_file(), path
        assert glob.fullmatch(path), path
