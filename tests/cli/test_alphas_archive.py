"""``alphas duplicate NAME --to NEW``, ``alphas archive NAME`` and ``alphas unarchive NAME``.

Archive moves the alpha's file to ``alphas/.archive/`` (the alpha leaves every list, its runs
and kept sources stay); unarchive moves it back. Every test works on alpha files in a temporary
home; nothing is downloaded.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from vector_trading.cli.main import app
from vector_trading.host import registry

KEYWORD = '''"""Momentum."""

from vector_trading import DataFrame, Series, register_alpha


@register_alpha(name="arc_mom", description="Buys strength")
def arc_mom(df: DataFrame, window: int = 10) -> Series:
    """Buys strength. arc_mom stays in this text."""
    return df["close"] * 0.0
'''

POSITIONAL = """from vector_trading import DataFrame, Series, register_alpha


@register_alpha("arc_pos", "By position")
def signal(df: DataFrame) -> Series:
    return df["close"] * 0.0
"""

BARE = """from vector_trading import DataFrame, Series, register_alpha


@register_alpha()
def arc_bare(df: DataFrame) -> Series:
    return df["close"] * 0.0
"""

TWO = """from vector_trading import DataFrame, Series, register_alpha


@register_alpha(name="arc_one")
def arc_one(df: DataFrame) -> Series:
    return df["close"] * 0.0


@register_alpha(name="arc_two")
def arc_two(df: DataFrame) -> Series:
    return df["close"] * 1.0
"""

NAMES = (
    "arc_mom",
    "arc_copy",
    "arc_pos",
    "arc_pos2",
    "arc_bare",
    "arc_bare2",
    "arc_one",
    "arc_two",
)


@pytest.fixture(autouse=True)
def own_names() -> Iterator[None]:
    saved = {n: registry.ALPHAS.pop(n) for n in NAMES if n in registry.ALPHAS}
    yield
    for name in NAMES:
        registry.ALPHAS.pop(name, None)
    registry.ALPHAS.update(saved)


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in list(os.environ):
        if name.startswith("VT_"):
            monkeypatch.delenv(name)
    home = tmp_path / "vt"
    (home / "alphas").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("VT_HOME", str(home))
    for name, text in (("arc_mom", KEYWORD), ("arc_pos", POSITIONAL), ("arc_bare", BARE)):
        (home / "alphas" / f"{name}.py").write_text(text, encoding="utf-8")
    (home / "alphas" / "pair.py").write_text(TWO, encoding="utf-8")
    return home


@pytest.fixture
def vth(home: Path) -> Callable[..., Any]:
    runner = CliRunner()

    def run(*args: str) -> Any:
        return runner.invoke(app, ["alphas", *args, "--home", str(home)])

    return run


def _data(result: Any) -> dict[str, Any]:
    assert result.exit_code == 0, result.stdout + result.stderr
    data: dict[str, Any] = json.loads(result.stdout)["data"]
    return data


def _error(result: Any) -> dict[str, Any]:
    assert result.exit_code != 0, result.stdout
    error: dict[str, Any] = json.loads(result.stdout)["error"]
    return error


def _names(vth: Callable[..., Any]) -> set[str]:
    return {row["name"] for row in _data(vth("list", "--json"))["items"]}


# ---- duplicate ----------------------------------------------------------------------------------


def test_duplicate_copies_the_file_under_the_new_name(home: Path, vth: Callable[..., Any]) -> None:
    made = _data(vth("duplicate", "arc_mom", "--to", "arc_copy", "--json"))
    assert made["name"] == "arc_copy" and made["duplicate_of"] == "arc_mom"
    assert made["file"] == "arc_copy.py" and made["import_error"] is None
    copy = (home / "alphas" / "arc_copy.py").read_text(encoding="utf-8")
    assert copy == KEYWORD.replace('name="arc_mom"', 'name="arc_copy"').replace(
        "def arc_mom(", "def arc_copy("
    )
    assert {"arc_mom", "arc_copy"} <= _names(vth)
    shown = _data(vth("show", "arc_copy", "--json"))
    assert shown["description"] == "Buys strength"


@pytest.mark.parametrize(
    ("name", "new", "before", "after"),
    [
        ("arc_pos", "arc_pos2", '@register_alpha("arc_pos",', '@register_alpha("arc_pos2",'),
        ("arc_bare", "arc_bare2", "def arc_bare(", "def arc_bare2("),
    ],
)
def test_duplicate_renames_a_positional_or_a_function_name(
    home: Path, vth: Callable[..., Any], name: str, new: str, before: str, after: str
) -> None:
    _data(vth("duplicate", name, "--to", new, "--json"))
    source = (home / "alphas" / f"{name}.py").read_text(encoding="utf-8")
    assert (home / "alphas" / f"{new}.py").read_text(encoding="utf-8") == source.replace(
        before, after
    )
    assert new in _names(vth)


@pytest.mark.parametrize(
    ("args", "code", "text"),
    [
        (("duplicate", "arc_mom", "--to", "arc_pos"), "CONFIG_ERROR", "already"),
        (("duplicate", "arc_mom", "--to", "Bad-Name"), "CONFIG_ERROR", "invalid"),
        (("duplicate", "arc_one", "--to", "arc_copy"), "CONFIG_ERROR", "arc_two"),
        (("duplicate", "nope", "--to", "arc_copy"), "ALPHA_NOT_FOUND", "nope"),
    ],
)
def test_duplicate_refusals_write_nothing(
    home: Path, vth: Callable[..., Any], args: tuple[str, ...], code: str, text: str
) -> None:
    before = sorted(p.name for p in (home / "alphas").iterdir())
    error = _error(vth(*args, "--json"))
    assert error["code"] == code and text in error["message"]
    assert sorted(p.name for p in (home / "alphas").iterdir()) == before


# ---- archive and unarchive ----------------------------------------------------------------------


def test_archive_moves_the_file_and_unarchive_brings_it_back(
    home: Path, vth: Callable[..., Any]
) -> None:
    _data(vth("source", "arc_mom", "--json"))  # read once: its source is kept
    archived = _data(vth("archive", "arc_mom", "--json"))
    assert archived == {"name": "arc_mom", "archived": True, "file": ".archive/arc_mom.py"}
    assert not (home / "alphas" / "arc_mom.py").exists()
    assert (home / "alphas" / ".archive" / "arc_mom.py").read_text(encoding="utf-8") == KEYWORD
    assert "arc_mom" not in _names(vth)
    assert "arc_mom" not in {r["name"] for r in _data(vth("library", "--json"))["items"]}
    assert _error(vth("setup", "arc_mom", "--json"))["code"] == "ALPHA_NOT_FOUND"
    assert _error(vth("archive", "arc_mom", "--json"))["code"] == "ALPHA_NOT_FOUND"
    assert _data(vth("versions", "arc_mom", "--json"))["items"]
    back = _data(vth("unarchive", "arc_mom", "--json"))
    assert back == {"name": "arc_mom", "archived": False, "file": "arc_mom.py"}
    assert (home / "alphas" / "arc_mom.py").read_text(encoding="utf-8") == KEYWORD
    assert not (home / "alphas" / ".archive" / "arc_mom.py").exists()
    assert "arc_mom" in _names(vth)


def test_archive_refusals(home: Path, vth: Callable[..., Any]) -> None:
    error = _error(vth("archive", "arc_one", "--json"))
    assert error["code"] == "CONFIG_ERROR" and "arc_two" in error["message"]
    assert (home / "alphas" / "pair.py").exists()
    (home / "alphas" / ".archive").mkdir()
    (home / "alphas" / ".archive" / "arc_mom.py").write_text("# older\n", encoding="utf-8")
    error = _error(vth("archive", "arc_mom", "--json"))
    assert error["code"] == "CONFIG_ERROR" and "already" in error["message"]
    assert (home / "alphas" / "arc_mom.py").exists()


def test_unarchive_refusals(home: Path, vth: Callable[..., Any]) -> None:
    assert _error(vth("unarchive", "arc_mom", "--json"))["code"] == "ALPHA_NOT_FOUND"
    _data(vth("archive", "arc_mom", "--json"))
    (home / "alphas" / "arc_mom.py").write_text(KEYWORD, encoding="utf-8")
    error = _error(vth("unarchive", "arc_mom", "--json"))
    assert error["code"] == "CONFIG_ERROR" and "already" in error["message"]
    assert (home / "alphas" / ".archive" / "arc_mom.py").exists()


@pytest.mark.parametrize("name", ["../etc", "arc_mom/../x", ".archive"])
def test_a_name_that_is_not_an_alpha_name_is_refused(vth: Callable[..., Any], name: str) -> None:
    for command in ("archive", "unarchive"):
        assert _error(vth(command, name, "--json"))["code"] == "CONFIG_ERROR"
