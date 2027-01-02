"""Which execution profile counts, and the choice of an account (Spec 44 section 12)."""

from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from exec_algos import EvenSlices, EvenSteps, installed

from vector_trading.errors import ConfigError, StoreError
from vector_trading.services import plugin_needs
from vector_trading.services.execution import profile_choice as choice
from vector_trading.services.execution.errors import (
    ExecutionProfileAlgo,
    ExecutionProfileInvalid,
    ExecutionProfileMissing,
)
from vector_trading.services.execution.profiles import store
from vector_trading.services.plugin_sources.removal import uses_of_removal
from vector_trading.services.settings import Settings, load_settings

NOW = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)
ACCOUNT = "fake:main"
TEXT = """\
schema: vt.exec.profile.v1
id: try
version: 1.0.0
title: Try
summary: Two slices that cross.
algorithm: {name: even-steps, version: "1", options: {}}
timing:
  hours: always
  window: 10m
  pace: 1m
  latest_end: {after: 12m, before_close: none}
  pauses: none
  at_end: last-order
  last_order_before: 1m
price: {first: cross, rest_for: none, cross_when_behind: none}
size: {largest_slice: {share_of_order: 0.5, value: none}, volume_share: none}
data: {max_quote_age: 2s}
"""


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return load_settings({"VT_HOME": str(tmp_path / "home")})


@pytest.fixture(autouse=True)
def _algorithm() -> Iterator[None]:
    with installed(EvenSteps(), EvenSlices()):
        yield


def save(settings: Settings, *changes: tuple[str, str], owner: str = store.LOCAL) -> store.Stored:
    text = TEXT
    for old, new in changes:
        assert old in text
        text = text.replace(old, new)
    kind = "file" if owner == store.LOCAL else "git"
    return store.publish(settings, owner, text.encode(), source={"kind": kind})[0]


def version(number: str) -> tuple[str, str]:
    return "version: 1.0.0", f"version: {number}"


def chosen(settings: Settings, option: str | None = None) -> choice.Chosen:
    """The profile that an order follows with this option."""
    pick = choice.wanted(settings, ACCOUNT, option)
    assert pick is not None
    return choice.take(settings, pick)


def files(home: Path) -> dict[str, str]:
    return {
        str(path.relative_to(home)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(home.rglob("*"))
        if path.is_file() and not path.name.endswith(("-shm", "-wal"))
    }


# -- the order of the choices ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        (("P3", "P1", "P2"), ("P3", "order")),
        ((None, "P1", "P2"), ("P1", "strategy")),
        ((None, None, "P2"), ("P2", "account")),
        ((None, None, None), (None, None)),
        (("none", "P1", "P2"), ("none", "order")),
        ((None, "none", "P2"), ("none", "strategy")),
    ],
)
def test_the_narrowest_choice_wins_whole(
    given: tuple[str | None, str | None, str | None], expected: tuple[str | None, str | None]
) -> None:
    assert choice.narrowest(*given) == expected


def test_the_order_then_the_account_then_none(settings: Settings) -> None:
    save(settings)
    save(settings, ("id: try", "id: other"))
    assert choice.wanted(settings, ACCOUNT, None) is None
    choice.pick(settings, ACCOUNT, "local/try", NOW)
    of_account = choice.wanted(settings, ACCOUNT, None)
    assert of_account is not None and (of_account.id, of_account.origin) == ("local/try", "account")
    of_order = choice.wanted(settings, ACCOUNT, "other")
    assert of_order is not None and (of_order.id, of_order.origin) == ("local/other", "order")
    assert choice.wanted(settings, ACCOUNT, "none") is None
    assert choice.wanted(settings, "fake:second", None) is None


# -- a choice that cannot be used -----------------------------------------------------------------


def test_a_missing_profile_names_its_plugin_and_the_command(settings: Settings) -> None:
    for text, command in (
        ("ann/even@2.0.0", "vth plugins install ann/even --version 2.0.0"),
        ("ann/even", "vth plugins install ann/even"),
        ("even", "vth plugins install <owner>/even"),
        ("local/even", "vth exec profiles save FILE"),
    ):
        with pytest.raises(ExecutionProfileMissing, match="is not on this computer") as found:
            chosen(settings, text)
        assert str(found.value).endswith(command)
        assert (found.value.code, found.value.exit_code) == ("EXEC_PROFILE_MISSING", 1)


def test_a_version_that_is_not_here_is_missing_and_no_other_is_taken(settings: Settings) -> None:
    save(settings)
    with pytest.raises(ExecutionProfileMissing, match=r"local/try@1\.1\.0"):
        chosen(settings, "local/try@1.1.0")


def test_a_name_of_two_owners_is_asked_for_in_full(settings: Settings) -> None:
    save(settings)
    save(settings, owner="ann")
    with pytest.raises(ConfigError, match="more than one"):
        choice.wanted(settings, ACCOUNT, "try")


def test_a_file_that_was_changed_is_refused(settings: Settings) -> None:
    record = save(settings)
    choice.pick(settings, ACCOUNT, "local/try", NOW)
    record.path.write_text(TEXT.replace("pace: 1m", "pace: 2m"), encoding="utf-8")
    for option in ("local/try", None):
        with pytest.raises(ExecutionProfileInvalid, match="changed"):
            chosen(settings, option)


def test_a_version_stored_again_counts_only_with_the_same_content(settings: Settings) -> None:
    save(settings)
    choice.pick(settings, ACCOUNT, "local/try", NOW)
    store.discard(settings, "local", "try", "1.0.0")
    with pytest.raises(ExecutionProfileMissing):
        chosen(settings)
    save(settings, ("pace: 1m", "pace: 2m"))
    with pytest.raises(ExecutionProfileInvalid, match="other content"):
        chosen(settings)
    store.discard(settings, "local", "try", "1.0.0")
    save(settings)
    assert str(chosen(settings)) == "local/try@1.0.0"


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (("name: even-steps", "name: nobody"), "not built in or installed"),
        (('version: "1"', 'version: "2"'), "version 1.0.0 is installed"),
        (("name: even-steps", "name: even-slices"), "follows no execution profile"),
        (("name: even-steps", "name: market"), "follows no execution profile"),
        (("name: even-steps", "name: limit"), "follows no execution profile"),
        (("options: {}", "options: {speed: 2}"), "has no option 'speed'"),
    ],
)
def test_an_algorithm_that_cannot_follow_is_refused_at_the_choice(
    settings: Settings, change: tuple[str, str], said: str
) -> None:
    save(settings)
    choice.pick(settings, ACCOUNT, "local/try", NOW)
    save(settings, version("1.1.0"), change)
    with pytest.raises(ExecutionProfileAlgo, match=said):
        choice.pick(settings, ACCOUNT, "local/try@1.1.0", NOW)
    kept = choice.picked(settings, ACCOUNT)
    assert kept is not None and kept.version == "1.0.0", "the earlier choice stays"


# -- the choice of an account ---------------------------------------------------------------------


def test_an_account_keeps_the_version_and_the_hash_it_was_given(settings: Settings) -> None:
    record = save(settings)
    choice.pick(settings, ACCOUNT, "try", NOW)
    save(settings, version("1.1.0"))
    shown = choice.document(settings, ACCOUNT)
    assert shown == {
        "account": ACCOUNT, "id": "local/try", "version": "1.0.0", "sha256": record.sha256,
        "picked_at": "2026-01-05T09:00:00Z", "problem": None, "newer": "1.1.0",
    }  # fmt: skip
    choice.pick(settings, ACCOUNT, "local/try", NOW)
    assert choice.document(settings, ACCOUNT)["version"] == "1.1.0"
    choice.pick(settings, ACCOUNT, "none", NOW)
    assert choice.picked(settings, ACCOUNT) is None


def test_a_read_says_what_is_wrong_and_changes_nothing(settings: Settings) -> None:
    empty = dict.fromkeys(("id", "version", "sha256", "picked_at", "problem", "newer"))
    assert choice.document(settings, ACCOUNT) == {"account": ACCOUNT, **empty}
    assert not settings.db_path.exists(), "a read makes no store"
    save(settings)
    choice.pick(settings, ACCOUNT, "local/try", NOW)
    store.discard(settings, "local", "try", None)
    before = files(settings.home)
    shown = choice.document(settings, ACCOUNT)
    assert (shown["version"], shown["newer"]) == ("1.0.0", None)
    assert shown["problem"]["code"] == "EXEC_PROFILE_MISSING"
    assert choice.document(settings, "fake:second")["id"] is None
    assert files(settings.home) == before
    save(settings, ("name: even-steps", "name: nobody"))
    assert choice.document(settings, ACCOUNT)["problem"]["code"] == "EXEC_PROFILE_INVALID"


def test_an_older_store_holds_no_choice_and_a_broken_one_is_no_answer(settings: Settings) -> None:
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    sqlite3.connect(settings.db_path).close()
    assert choice.picked(settings, ACCOUNT) is None
    settings.db_path.write_bytes(b"no database, but long enough to be read as one" * 30)
    with pytest.raises(StoreError, match="cannot be read"):
        choice.picked(settings, ACCOUNT)


def test_an_account_with_a_choice_is_refused_by_a_live_session(settings: Settings) -> None:
    choice.refuse_an_account_with_one(settings, ACCOUNT)
    save(settings)
    choice.pick(settings, ACCOUNT, "local/try", NOW)
    with pytest.raises(ConfigError, match="vth exec profiles use fake:main none"):
        choice.refuse_an_account_with_one(settings, ACCOUNT)


# -- what uses a profile --------------------------------------------------------------------------


def test_an_account_is_named_as_a_use_and_as_a_need(settings: Settings) -> None:
    save(settings, owner="ann")
    choice.pick(settings, ACCOUNT, "ann/try", NOW)
    use = store.Use("account", ACCOUNT, "1.0.0")
    assert store.uses(settings, "ann", "try") == (use,)
    assert store.uses(settings, "ann", "try", "1.0.0") == (use,)
    assert store.uses(settings, "ann", "try", "1.1.0") == store.uses(settings, "ann", "no") == ()
    assert uses_of_removal(settings, "execution-profile", "ann/try") == [
        {"kind": "account", "name": f"{ACCOUNT} (uses 1.0.0)"}
    ]
    assert plugin_needs.needs(settings).needs == ()
    assert plugin_needs.uses(settings, {"execution": ["even-steps"]}) == (
        (("account", ACCOUNT),), (),
    )  # fmt: skip
    store.discard(settings, "ann", "try", None)
    (need,) = plugin_needs.needs(settings).needs
    assert (need.kind, need.id) == ("execution-profile", "ann/try")
    assert need.places == (f"account {ACCOUNT}",) and need.plugin is None
