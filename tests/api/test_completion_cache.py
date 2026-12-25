"""The editor completion survives a damaged file of its cache (CI-07, Spec 26 section 8.2)."""

from __future__ import annotations

import contextlib
import logging
import os
import pathlib
import shutil
import stat
import threading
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


def _wait_for_warm_ups() -> None:
    """An app of an earlier test leaves its warm-up running, or on its way to the lock."""
    for thread in threading.enumerate():
        if thread.name.endswith(f"({completion.warm_up.__name__})"):
            thread.join(60)
            assert not thread.is_alive()


@contextlib.contextmanager
def _home_of_a_person(home: pathlib.Path) -> Iterator[pathlib.Path]:
    """Live in ``home``, with a Jedi cache that belongs to other programs and stays untouched."""
    theirs = home / ".cache" / "jedi" / "theirs.pkl"
    theirs.parent.mkdir(parents=True)
    theirs.write_bytes(b"not ours")
    _wait_for_warm_ups()
    with pytest.MonkeyPatch.context() as patch:
        # The settings of Jedi are of the whole process: they change only between two requests.
        with completion._JEDI_LOCK:
            patch.setenv("HOME", str(home))
            patch.setenv("USERPROFILE", str(home))
            patch.setattr(jedi.settings, "cache_directory", str(theirs.parent))
            _forget()
        yield home
        with completion._JEDI_LOCK:
            _forget()
            patch.undo()
    assert [p.name for p in theirs.parent.iterdir()] == ["theirs.pkl"]
    assert theirs.read_bytes() == b"not ours"


@pytest.fixture(autouse=True)
def person(tmp_path: pathlib.Path) -> Iterator[pathlib.Path]:
    """A home folder of the test's own."""
    with _home_of_a_person(tmp_path / "person") as home:
        yield home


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


@pytest.mark.parametrize("place", ["_prepare", "_completion_items"])
def test_the_home_of_a_test_waits_for_the_warm_up_of_a_test_before_it(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, place: str
) -> None:
    """Every app starts a warm-up in a thread, and nothing ends it when the test of the app ends:
    it can still be on its way to the lock, or in the middle of its request."""
    inside, go_on = threading.Event(), threading.Event()
    real = getattr(completion, place)

    def held(*args: object) -> object:
        inside.set()
        assert go_on.wait(30)
        return real(*args)

    monkeypatch.setattr(completion, place, held)
    warm_up = threading.Thread(target=completion.warm_up, daemon=True)
    warm_up.start()
    assert inside.wait(30)
    threading.Timer(0.5, go_on.set).start()
    with _home_of_a_person(tmp_path / "next"):
        still_running = warm_up.is_alive()
        go_on.set()
        warm_up.join(30)
    assert not still_running
