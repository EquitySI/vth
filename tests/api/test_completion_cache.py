"""The editor completion survives a damaged file of its cache (CI-07, Spec 26 section 8.2)."""

from __future__ import annotations

import logging
import os
import pathlib
import shutil
import stat
from collections.abc import Callable, Iterator

import jedi
import parso.cache
import pytest

from vector_trading.services import completion
from vector_trading.services.settings import Settings, load_settings

SOURCE = "from vector_trading import DataFrame\n\ndef x(df: DataFrame):\n    c = df['close']\n    b = c.rolling(\n"
Damage = Callable[[pathlib.Path], None]


def _empty(file: pathlib.Path) -> None:
    file.write_bytes(b"")


def _cut(file: pathlib.Path) -> None:
    file.write_bytes(file.read_bytes()[: file.stat().st_size // 2])


@pytest.fixture(autouse=True)
def person(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[pathlib.Path]:
    """A home folder of the test's own, with a Jedi cache that belongs to other programs."""
    home = tmp_path / "person"
    theirs = home / ".cache" / "jedi" / "theirs.pkl"
    theirs.parent.mkdir(parents=True)
    theirs.write_bytes(b"not ours")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setattr(jedi.settings, "cache_directory", str(theirs.parent))
    _forget()
    yield home
    _forget()
    assert [p.name for p in theirs.parent.iterdir()] == ["theirs.pkl"]
    assert theirs.read_bytes() == b"not ours"


@pytest.fixture
def settings(tmp_path: pathlib.Path) -> Settings:
    return load_settings({"VT_HOME": str(tmp_path / "vth")})


def _forget() -> None:
    """What a new process knows: nothing in memory, so it reads the files."""
    parso.cache.parser_cache.clear()


def _folder(person: pathlib.Path) -> pathlib.Path:
    return person / ".vector-trading" / "cache" / "jedi"


def _files(person: pathlib.Path) -> list[pathlib.Path]:
    return sorted(_folder(person).rglob("*.pkl"))


def _labels(settings: Settings) -> list[str]:
    answer = completion.complete(settings, SOURCE, 5, len("    b = c.roll"))
    return [item["label"] for item in answer["items"]]


def test_the_cache_is_a_folder_of_vth_that_only_the_person_can_open(
    person: pathlib.Path, settings: Settings
) -> None:
    folder = _folder(person)
    folder.mkdir(parents=True)
    folder.chmod(0o755)
    assert "rolling" in _labels(settings)
    assert _files(person)
    if os.name == "posix":
        assert stat.S_IMODE(folder.stat().st_mode) == 0o700


@pytest.mark.parametrize("damage", [_empty, _cut])
def test_a_damaged_file_costs_one_more_try_and_does_not_stay(
    person: pathlib.Path, settings: Settings, damage: Damage, caplog: pytest.LogCaptureFixture
) -> None:
    whole = _labels(settings)
    assert "rolling" in whole
    for file in _files(person):
        damage(file)
    _forget()
    with caplog.at_level(logging.WARNING, logger="vector_trading.completion"):
        assert _labels(settings) == whole
        assert [r.levelname for r in caplog.records] == ["WARNING"]
        caplog.clear()
        # The next processes find no damaged file: one fills the cache again, one reads it.
        for _process in range(2):
            _forget()
            assert _labels(settings) == whole
        assert _files(person)
        assert caplog.records == []


def test_hover_signature_and_the_warm_up_recover_too(
    person: pathlib.Path, caplog: pytest.LogCaptureFixture
) -> None:
    def signature() -> object:
        return completion.signature(SOURCE, 5, len("    b = c.rolling("))["signatures"]

    def hover() -> object:
        return completion.hover(SOURCE, 5, len("    b = c.roll"))["contents"]

    for ask in (signature, hover):
        whole = ask()
        assert whole
        for file in _files(person):
            _empty(file)
        _forget()
        assert ask() == whole
        _forget()
        assert ask() == whole
    completion.warm_up()
    for file in _files(person):
        _empty(file)
    _forget()
    caplog.clear()
    completion.warm_up()
    assert [r.levelname for r in caplog.records] == ["WARNING"]


def test_a_second_failure_in_a_row_is_logged_and_gives_an_empty_answer(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    tries = []

    def broken(*_args: object, **_kwargs: object) -> None:
        tries.append(1)
        raise EOFError("Ran out of input")

    monkeypatch.setattr(parso.cache, "_load_from_file_system", broken)
    for ask, nothing in (
        (lambda: completion.complete(settings, SOURCE, 5, 14)["items"], []),
        (lambda: completion.hover(SOURCE, 5, 14)["contents"], ""),
        (lambda: completion.signature(SOURCE, 5, 18)["signatures"], []),
    ):
        tries.clear()
        caplog.clear()
        assert ask() == nothing
        assert len(tries) == 2
        assert [r.levelname for r in caplog.records] == ["WARNING", "ERROR"]


def test_an_error_that_is_not_of_the_cache_drops_nothing(
    person: pathlib.Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    _labels(settings)
    before = _files(person)
    calls = []

    def fails(*_args: object) -> None:
        calls.append(1)
        raise ValueError("a fault of the request")

    monkeypatch.setattr(completion, "_completion_items", fails)
    assert _labels(settings) == []
    assert len(calls) == 1
    assert _files(person) == before


def test_a_folder_that_another_process_drops_breaks_nothing(
    person: pathlib.Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    whole = _labels(settings)
    shutil.rmtree(_folder(person))
    _forget()
    assert _labels(settings) == whole

    # Dropped at the worst moment: between making the folder and writing a file into it.
    shutil.rmtree(_folder(person))
    _forget()
    real = parso.cache._get_hashed_path
    dropped = []

    def drop_first(*args: object, **kwargs: object) -> object:
        path = real(*args, **kwargs)
        if not dropped:
            shutil.rmtree(_folder(person))
            dropped.append(path)
        return path

    monkeypatch.setattr(parso.cache, "_get_hashed_path", drop_first)
    assert _labels(settings) == whole
    assert dropped


def test_without_a_cache_folder_the_completion_still_answers(
    person: pathlib.Path, settings: Settings
) -> None:
    (person / ".vector-trading").write_text("a file where the folder should be")
    assert "rolling" in _labels(settings)
