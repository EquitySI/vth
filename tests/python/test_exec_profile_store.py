"""The stored versions of an execution profile (Spec 44 section 6): a stored version never changes,
a new one stands beside it, a changed file is refused, and an id never leaves its folder."""

from __future__ import annotations

import contextlib
import hashlib
import json
import multiprocessing
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from test_exec_profile_file import FUTURES

from vector_trading.errors import ConfigError
from vector_trading.services.execution.errors import ExecutionProfileInvalid
from vector_trading.services.execution.profiles import store
from vector_trading.services.settings import Settings, load_settings

NOW = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
FILE = {"kind": "file"}
CATALOG = {"id": "test/catalog", "url": "https://github.com/test/catalog"}
OTHER = FUTURES.replace("pace: 1m", "pace: 2m")


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return load_settings({"VT_HOME": str(tmp_path / "home")}).ensure()


def at(version: str, text: str = FUTURES) -> bytes:
    return text.replace("version: 1.0.0", f"version: {version}").encode()


def save(settings: Settings, data: bytes = FUTURES.encode(), owner: str = "local") -> store.Stored:
    source = FILE if owner == "local" else CATALOG
    return store.publish(settings, owner, data, source=source, now=NOW)[0]


def tree(settings: Settings) -> dict[str, bytes]:
    base = store.root(settings)
    return {
        str(path.relative_to(base)): path.read_bytes()
        for path in sorted(base.rglob("*"))
        if path.is_file() and path.name != ".lock"
    }


# ------------------------------------------------------------------------------- what is stored


def test_a_version_is_its_file_byte_for_byte_and_a_record(settings: Settings) -> None:
    data = FUTURES.encode() + b"# a comment\r\n"
    record, profile, changed = store.publish(
        settings, "kim", data, source=CATALOG, commit="a" * 40, now=NOW
    )
    assert changed and profile.id == "futures-even"
    assert (record.id, record.version, record.commit) == ("kim/futures-even", "1.0.0", "a" * 40)
    files = tree(settings)
    assert sorted(files) == ["kim/futures-even/1.0.0.json", "kim/futures-even/1.0.0.yaml"]
    assert files["kim/futures-even/1.0.0.yaml"] == data
    assert json.loads(files["kim/futures-even/1.0.0.json"]) == {
        "schema": "vt.exec.profile.record.v1", "id": "kim/futures-even", "version": "1.0.0",
        "sha256": hashlib.sha256(data).hexdigest(), "source": CATALOG, "commit": "a" * 40,
        "stored_at": "2026-01-02T03:04:05Z",
    }  # fmt: skip
    assert store.load(settings, "kim", "futures-even", "1.0.0") == (record, profile)


def test_the_same_content_again_changes_nothing(settings: Settings) -> None:
    first = save(settings)
    before = tree(settings)
    again, _profile, changed = store.publish(settings, "local", FUTURES.encode(), source=FILE)
    assert (again, changed) == (first, False) and tree(settings) == before


def test_the_same_version_with_other_content_is_refused(settings: Settings) -> None:
    """EXP-R11: 1.0.0 with another pace never takes the place of the stored 1.0.0."""
    save(settings)
    before = tree(settings)
    for data in (OTHER.encode(), FUTURES.encode() + b"\n"):
        for dry_run in (True, False):
            with pytest.raises(ExecutionProfileInvalid) as error:
                store.publish(settings, "local", data, source=FILE, dry_run=dry_run)
            assert error.value.details["field"] == "version"
            assert "a stored version never changes" in str(error.value)
    assert tree(settings) == before


def test_a_new_version_stands_beside_the_old_one(settings: Settings) -> None:
    save(settings)
    before = tree(settings)
    save(settings, at("1.1.0", OTHER))
    save(settings, at("2.0.0-rc.1"))
    assert store.versions(settings, "local", "futures-even") == ["2.0.0-rc.1", "1.1.0", "1.0.0"]
    assert before.items() <= tree(settings).items()
    paces = [
        store.load(settings, "local", "futures-even", version)[1].values["timing"]["pace"]
        for version in ("1.0.0", "1.1.0")
    ]
    assert paces == ["1m", "2m"]
    assert store.current(settings, "local", "futures-even") == "1.1.0"


def test_a_dry_run_and_a_refused_file_write_nothing(settings: Settings) -> None:
    _record, _profile, changed = store.publish(
        settings, "local", FUTURES.encode(), source=FILE, dry_run=True
    )
    assert changed and not store.root(settings).exists()
    with pytest.raises(ExecutionProfileInvalid):
        save(settings, FUTURES.replace("  at_end: last-order\n", "").encode())
    assert not store.root(settings).exists()


# ------------------------------------------------------------------------------- a changed file


def _change(record: store.Stored, how: str) -> None:
    if how == "one sign":
        record.path.write_bytes(record.path.read_bytes().replace(b"pace: 1m", b"pace: 2m"))
    elif how == "a comment":
        record.path.write_bytes(record.path.read_bytes() + b"#")
    elif how == "gone":
        record.path.unlink()
    elif how == "too large":
        record.path.write_bytes(record.path.read_bytes() + b"#" * 200_000)
    elif how == "a link":
        away = record.folder.parent.parent.parent / "away.yaml"
        record.path.rename(away)
        record.path.symlink_to(away)
    elif how == "a folder":
        record.path.unlink()
        record.path.mkdir()
    elif how == "the record too":
        _change(record, "one sign")
        path = record.path.with_suffix(".json")
        path.write_text(path.read_text().replace(record.sha256, "0" * 64))
    else:
        record.path.with_suffix(".json").write_text(how)


CHANGES = [
    "one sign", "a comment", "gone", "too large", "a link", "a folder", "the record too", "{}",
    "not json", "[]",
]  # fmt: skip


@pytest.mark.parametrize("how", CHANGES)
def test_a_version_that_was_changed_is_refused_and_no_other_takes_its_place(
    settings: Settings, how: str
) -> None:
    """EXP-R1: a stored file with one sign changed is not used, and neither is a neighbour."""
    save(settings, at("1.1.0"))
    record = save(settings)
    _change(record, how)
    with pytest.raises(ConfigError):
        store.load(settings, "local", "futures-even", "1.0.0")
    assert store.load(settings, "local", "futures-even", "1.1.0")[1].version == "1.1.0"
    rows = {row.version: (profile, problem) for row, profile, problem in store.listing(settings)}
    assert rows["1.0.0"][0] is None and rows["1.0.0"][1]
    assert rows["1.1.0"][0] is not None and rows["1.1.0"][1] is None
    with pytest.raises(ConfigError):  # and a changed version is not replaced by another one either
        save(settings, OTHER.encode())


@pytest.mark.parametrize("how", ["one sign", "gone", "too large"])
def test_the_content_of_the_record_comes_back_and_no_other(settings: Settings, how: str) -> None:
    record = save(settings)
    before = tree(settings)
    _change(record, how)
    assert store.publish(settings, "local", FUTURES.encode(), source=FILE)[2] is True
    assert tree(settings) == before


def test_a_version_that_is_not_here_is_refused(settings: Settings) -> None:
    save(settings, at("1.1.0"))
    with pytest.raises(ConfigError, match=r"version 1\.0\.0 .* is not on this computer"):
        store.load(settings, "local", "futures-even", "1.0.0")


def test_a_file_under_another_name_is_no_version_of_it(settings: Settings) -> None:
    """The file and the record of 1.0.0, copied to 9.9.9 or to another profile, are refused."""
    record = save(settings)
    for suffix in (".yaml", ".json"):
        (record.folder / f"9.9.9{suffix}").write_bytes(record.path.with_suffix(suffix).read_bytes())
    with pytest.raises(ConfigError):
        store.load(settings, "local", "futures-even", "9.9.9")
    copied = record.folder.parent / "thin-market"
    copied.mkdir()
    for path in record.folder.iterdir():
        (copied / path.name).write_bytes(path.read_bytes())
    with pytest.raises(ConfigError):
        store.load(settings, "local", "thin-market", "1.0.0")


# ------------------------------------------------------------------------------- crashes, processes


class _Crash(BaseException):
    """The process ends here: no ``except Exception`` catches it."""


@pytest.mark.parametrize("step", range(1, 12))
@pytest.mark.parametrize("name", ["replace", "fsync"])
def test_a_crash_at_any_step_leaves_the_old_state_or_the_new_one(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, step: int, name: str
) -> None:
    save(settings)
    before = tree(settings)
    real, count = getattr(os, name), 0

    def crash(*args: Any, **kwargs: Any) -> Any:
        nonlocal count
        count += 1
        if count == step:
            raise _Crash
        return real(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, name, crash)
        with contextlib.suppress(_Crash):
            save(settings, at("1.1.0"))
    assert before.items() <= tree(settings).items()
    assert store.load(settings, "local", "futures-even", "1.0.0")
    for version in store.versions(settings, "local", "futures-even"):  # a listed one is whole
        assert store.load(settings, "local", "futures-even", version)
    save(settings, at("1.1.0"))
    assert store.load(settings, "local", "futures-even", "1.1.0")
    assert len(tree(settings)) == 4  # nothing of the crash is left


@pytest.mark.parametrize("step", range(1, 7))
def test_a_crash_in_a_removal_leaves_whole_versions(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, step: int
) -> None:
    for version in ("1.0.0", "1.1.0"):
        save(settings, at(version))
    real, count = Path.unlink, 0

    def crash(self: Path, missing_ok: bool = False) -> None:
        nonlocal count
        count += 1
        if count == step:
            raise _Crash
        real(self, missing_ok=missing_ok)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", crash)
        with contextlib.suppress(_Crash):
            store.discard(settings, "local", "futures-even", None)
    for version in store.versions(settings, "local", "futures-even"):
        assert store.load(settings, "local", "futures-even", version)


def _racer(home: str, pace: int, ready: Any, out: Any) -> None:
    settings = load_settings({"VT_HOME": home})
    data = FUTURES.replace("pace: 1m", f"pace: {pace}s").encode()
    ready.wait(30)
    try:
        out.put((pace, store.publish(settings, "local", data, source=FILE)[2]))
    except ConfigError:
        out.put((pace, None))


def test_two_processes_store_one_content_of_a_version(settings: Settings) -> None:
    """EXP-R11: of several saves of 1.0.0 at once, one wins and stays."""
    spawn = multiprocessing.get_context("spawn")
    ready, out = spawn.Barrier(3), spawn.Queue()
    racers = [
        spawn.Process(target=_racer, args=(str(settings.home), pace, ready, out))
        for pace in (60, 61, 62)
    ]
    for racer in racers:
        racer.start()
    answers = [out.get(timeout=60) for _ in racers]
    for racer in racers:
        racer.join(30)
    won = [pace for pace, changed in answers if changed]
    assert len(won) == 1 and [changed for _pace, changed in answers].count(None) == 2
    stored = store.load(settings, "local", "futures-even", "1.0.0")[1]
    assert stored.values["timing"]["pace"] == f"{won[0]}s"


def test_a_lock_that_stays_taken_is_said(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    save(settings)
    monkeypatch.setattr(store, "_LOCK_SECONDS", 0.1)
    with (
        store._locked(store.root(settings)),
        pytest.raises(ConfigError, match="another vth process"),
    ):
        save(settings, at("1.1.0"))
    assert store.versions(settings, "local", "futures-even") == ["1.0.0"]


# ------------------------------------------------------------------------------- ids and owners

UNSAFE = [
    "", ".", "..", "../x", "a/b", "/etc", "a\\b", "a\0b", "~", "A", "a b", "-a", ".git", "a" * 300,
    "a\n", "ä", "con:", "%2e%2e",
]  # fmt: skip


@pytest.mark.parametrize("bad", UNSAFE)
def test_an_id_that_could_leave_the_folder_is_refused(settings: Settings, bad: str) -> None:
    save(settings)
    before, around = tree(settings), sorted(settings.home.iterdir())
    with pytest.raises(ConfigError):
        store.publish(settings, bad, FUTURES.encode(), source=CATALOG)
    for owner, name, version in (
        (bad, "futures-even", "1.0.0"), ("local", bad, "1.0.0"), ("local", "futures-even", bad),
    ):  # fmt: skip
        with pytest.raises(ConfigError):
            store.load(settings, owner, name, version)
        if version == "1.0.0":
            for change in (store.discard, store.set_pin):
                with pytest.raises(ConfigError):
                    change(settings, owner, name, None)
    with pytest.raises(ConfigError):
        store.split(f"local/futures-even@{bad}")
    assert tree(settings) == before
    assert sorted(settings.home.iterdir()) == around


def test_a_link_in_the_store_is_not_followed(settings: Settings, tmp_path: Path) -> None:
    away = tmp_path / "away"
    away.mkdir()
    base = store.root(settings)
    base.mkdir(parents=True)
    (base / "local").symlink_to(away, target_is_directory=True)
    with pytest.raises(ConfigError, match="is a link"):
        save(settings)
    record = save(settings, owner="kim")
    (base / "ann").symlink_to(record.folder.parent, target_is_directory=True)
    assert [row.id for row, _profile, _problem in store.listing(settings)] == ["kim/futures-even"]
    assert not store.versions(settings, "ann", "futures-even")
    assert not [path for path in away.rglob("*") if path.is_file()]


def test_the_owner_local_is_for_own_profiles_only(settings: Settings) -> None:
    for owner, source in (("local", CATALOG), ("local", {}), ("kim", FILE)):
        with pytest.raises(ConfigError, match="the owner local"):
            store.publish(settings, owner, FUTURES.encode(), source=source)
    save(settings)
    save(settings, owner="kim")
    assert store.plugins(settings) == ["kim/futures-even"]


def test_an_id_without_its_owner_means_the_one_that_is_stored(settings: Settings) -> None:
    save(settings, owner="kim")
    assert store.find(settings, "futures-even@1.0.0") == ("kim", "futures-even", "1.0.0")
    save(settings)
    with pytest.raises(ConfigError) as error:
        store.find(settings, "futures-even")
    assert "kim/futures-even" in str(error.value) and "local/futures-even" in str(error.value)
    with pytest.raises(ConfigError, match="no execution profile"):
        store.find(settings, "thin-market")


# ------------------------------------------------------------------------------- removal and pin


def test_a_removal_takes_the_named_version_or_all_of_them(settings: Settings) -> None:
    for version in ("1.0.0", "1.1.0", "1.2.0"):
        save(settings, at(version))
    save(settings, owner="kim")
    assert store.discard(settings, "local", "futures-even", "1.1.0") == ["1.1.0"]
    assert store.versions(settings, "local", "futures-even") == ["1.2.0", "1.0.0"]
    assert store.discard(settings, "local", "futures-even", "1.1.0") == []
    assert store.discard(settings, "local", "futures-even", None) == ["1.2.0", "1.0.0"]
    assert sorted(tree(settings)) == ["kim/futures-even/1.0.0.json", "kim/futures-even/1.0.0.yaml"]
    assert store.discard(settings, "local", "futures-even", None) == []


def test_a_removed_version_is_refused_when_it_is_used(settings: Settings) -> None:
    for version in ("1.0.0", "1.1.0"):
        save(settings, at(version))
    store.discard(settings, "local", "futures-even", "1.0.0")
    with pytest.raises(ConfigError, match="is not on this computer"):
        store.load(settings, "local", "futures-even", "1.0.0")


def test_the_pin_says_which_version_a_plugin_is_at(settings: Settings) -> None:
    for version in ("1.0.0", "1.1.0"):
        save(settings, at(version), owner="kim")
    before = tree(settings)
    store.set_pin(settings, "kim", "futures-even", "1.0.0")
    assert store.current(settings, "kim", "futures-even") == "1.0.0"
    assert before.items() <= tree(settings).items()
    with pytest.raises(ConfigError, match="is not on this computer"):
        store.set_pin(settings, "kim", "futures-even", "3.0.0")
    store.discard(settings, "kim", "futures-even", "1.0.0")
    assert store.pinned(settings, "kim", "futures-even") is None
    save(settings, at("1.0.0"), owner="kim")  # stored again, and not pinned by what was removed
    assert store.current(settings, "kim", "futures-even") == "1.1.0"


def test_nothing_uses_an_execution_profile_yet(settings: Settings) -> None:
    save(settings)
    assert store.uses(settings, "local", "futures-even") == ()
