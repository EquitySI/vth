"""The export key store: keys stored only as hashes, grants, usage rows, revoke (Spec 38 §2)."""

from __future__ import annotations

import hashlib
import os
import sqlite3
import stat
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from vector_trading.errors import ConfigError
from vector_trading.services.export_keys import (
    KEY_PREFIX,
    KEY_RE,
    TOPICS,
    ExportKey,
    KeyStore,
    KeyUse,
    export_dir,
    key_state,
)

NOW = datetime(2026, 11, 27, 12, 0, 0, tzinfo=UTC)
POSIX = os.name == "posix"


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("VT_HOME", str(tmp_path))
    return tmp_path


@pytest.fixture
def store(home: Path) -> KeyStore:
    return KeyStore(export_dir(home) / "keys.sqlite3")


def make(
    store: KeyStore,
    name: str = "dash",
    topics: list[str] | None = None,
    origins: list[str] | None = None,
    expires_at: datetime | None = None,
    now: datetime = NOW,
) -> tuple[ExportKey, str]:
    return store.create(name, topics, origins or [], expires_at, now)


# -- format and storage -------------------------------------------------------------------------


def test_constants_match_the_spec() -> None:
    assert KEY_PREFIX == "vtk_"
    assert KEY_RE.pattern == r"^vtk_[A-Za-z0-9_-]{43}$"
    assert TOPICS == ("orders", "accounts", "executions", "paper", "runs")


def test_create_returns_the_key_once_and_a_row_without_it(store: KeyStore) -> None:
    row, key = make(store)

    assert KEY_RE.fullmatch(key)
    assert len(key) == 47
    assert row.id.startswith("k_")
    assert len(row.id) == 12
    assert row.hint == key[-4:]
    assert row.name == "dash"
    assert row.topics == tuple(sorted(TOPICS))
    assert row.origins == ()
    assert row.created_at == "2026-11-27T12:00:00Z"
    assert row.expires_at is None
    assert row.revoked is False
    assert row.use_count == 0
    assert key not in repr(row)
    assert not hasattr(row, "key_hash")
    assert not hasattr(row, "key")


def test_only_the_sha256_hash_is_stored(store: KeyStore) -> None:
    _, key = make(store)
    digest = hashlib.sha256(key.encode("ascii")).hexdigest()

    with sqlite3.connect(store.path) as conn:
        hashes = [r[0] for r in conn.execute("SELECT key_hash FROM keys")]
    assert hashes == [digest]

    files = [p for p in store.path.parent.iterdir() if p.is_file()]
    assert files
    secret = key.encode("ascii")
    tail = key[len(KEY_PREFIX) :].encode("ascii")
    for path in files:
        data = path.read_bytes()
        assert secret not in data, path
        assert tail not in data, path


def test_two_keys_differ(store: KeyStore) -> None:
    a, key_a = make(store, "a")
    b, key_b = make(store, "b")
    assert key_a != key_b
    assert a.id != b.id


def test_modes_are_0700_and_0600(store: KeyStore, home: Path) -> None:
    make(store)
    if not POSIX:
        pytest.skip("modes are POSIX only")
    assert stat.S_IMODE((home / "export").stat().st_mode) == 0o700
    assert stat.S_IMODE(store.path.stat().st_mode) == 0o600
    for path in store.path.parent.iterdir():
        assert stat.S_IMODE(path.stat().st_mode) & 0o077 == 0, path


def test_export_dir_is_home_export(home: Path) -> None:
    path = export_dir(home)
    assert path == home.resolve() / "export"
    assert path.is_dir()


def test_reads_never_create_the_database(store: KeyStore) -> None:
    assert store.verify(KEY_PREFIX + "A" * 43, NOW) is None
    assert store.is_active("k_0000000000", NOW) is False
    assert store.list() == []
    assert store.uses("k_0000000000") == []
    assert store.allowed_origins(NOW) == frozenset()
    assert store.revoke_all(NOW) == 0
    store.touch("k_0000000000", "127.0.0.1", None, None, "/api/v1/export/events", NOW)
    with pytest.raises(ConfigError, match="not found"):
        store.revoke("dash", NOW)
    assert not store.path.exists()


# -- verify -------------------------------------------------------------------------------------


def test_verify_accepts_the_key(store: KeyStore) -> None:
    row, key = make(store)
    found = store.verify(key, NOW)
    assert found == row
    assert store.is_active(row.id, NOW) is True


def test_wrong_and_malformed_keys_verify_as_none(store: KeyStore) -> None:
    _, key = make(store)
    other = KEY_PREFIX + ("B" if key[-1] != "B" else "C") * 43
    near = key[:-1] + ("A" if key[-1] != "A" else "B")
    bad = [
        other,
        near,
        "",
        key[len(KEY_PREFIX) :],
        key + "\n",
        "\n" + key,
        key + " ",
        key[:-1],
        key + "A",
        "VTK_" + key[4:],
        key[:-1] + "é",
        key[:-1] + "=",
        hashlib.sha256(key.encode("ascii")).hexdigest(),
    ]
    for value in bad:
        assert store.verify(value, NOW) is None, repr(value)


def test_a_revoked_key_verifies_as_none(store: KeyStore) -> None:
    row, key = make(store)
    assert store.revoke(row.id, NOW) == 1
    assert store.verify(key, NOW) is None
    assert store.is_active(row.id, NOW) is False


def test_an_expired_key_verifies_as_none_with_an_injected_now(store: KeyStore) -> None:
    expires = NOW + timedelta(days=1)
    row, key = make(store, expires_at=expires)
    assert row.expires_at == "2026-11-28T12:00:00Z"

    just_before = expires - timedelta(seconds=1)
    assert store.verify(key, just_before) == row
    assert store.is_active(row.id, just_before) is True
    assert key_state(row, just_before) == "active"

    for later in (expires, expires + timedelta(days=30)):
        assert store.verify(key, later) is None
        assert store.is_active(row.id, later) is False
        assert key_state(row, later) == "expired"


def test_now_must_be_timezone_aware(store: KeyStore) -> None:
    with pytest.raises(ValueError, match="UTC"):
        make(store, now=datetime(2026, 11, 27, 12, 0))  # noqa: DTZ001 (the naive value is the test)


# -- grants -------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["a", "Dash board", "x.y_z-1", "A" * 64, "9"])
def test_good_names(store: KeyStore, name: str) -> None:
    assert make(store, name)[0].name == name


@pytest.mark.parametrize(
    "name",
    ["", " dash", "-dash", ".dash", "A" * 65, "da/sh", "dash\n", "dash\t", "đash", "da;sh"],
)
def test_bad_names_are_refused(store: KeyStore, name: str) -> None:
    with pytest.raises(ConfigError, match="name"):
        make(store, name)
    assert store.list() == []


def test_names_are_unique_among_keys_not_revoked(store: KeyStore) -> None:
    first, _ = make(store, "dash")
    with pytest.raises(ConfigError, match="already"):
        make(store, "dash")
    assert len(store.list()) == 1

    store.revoke(first.id, NOW)
    second, _ = make(store, "dash")
    assert second.id != first.id
    assert len(store.list()) == 2


def test_topics_are_deduplicated_and_sorted(store: KeyStore) -> None:
    row, _ = make(store, topics=["runs", "orders", "runs"])
    assert row.topics == ("orders", "runs")


@pytest.mark.parametrize("topics", [[], ["trades"], ["orders", "Orders"], ["orders", ""]])
def test_bad_topics_are_refused(store: KeyStore, topics: list[str]) -> None:
    with pytest.raises(ConfigError, match="topic"):
        make(store, topics=topics)
    assert store.list() == []


def test_origins_are_normalised_deduplicated_and_sorted(store: KeyStore) -> None:
    row, _ = make(
        store,
        origins=[
            "https://b.example",
            "HTTP://App.Example:80",
            "http://app.example",
            "http://[::1]:5173",
        ],
    )
    assert row.origins == ("http://[::1]:5173", "http://app.example", "https://b.example")


@pytest.mark.parametrize(
    "origin",
    [
        "*",
        "https://*.example.com",
        "https://app.example/",
        "https://app.example/path",
        "https://app.example?x=1",
        "null",
        "NULL",
        "https://äpp.example",
        "https://app.example\u00a0",
        " https://app.example",
        "ftp://app.example",
        "app.example",
        "https://user@app.example",
        "https://a.example,https://b.example",
        "",
    ],
)
def test_bad_origins_are_refused(store: KeyStore, origin: str) -> None:
    with pytest.raises(ConfigError, match="origin"):
        make(store, origins=[origin])
    assert store.list() == []


def test_expiry_is_one_to_3650_days(store: KeyStore) -> None:
    make(store, "one", expires_at=NOW + timedelta(days=1))
    make(store, "max", expires_at=NOW + timedelta(days=3650))
    for i, bad in enumerate((NOW, NOW - timedelta(days=1), NOW + timedelta(days=3651))):
        with pytest.raises(ConfigError, match="expir"):
            make(store, f"bad{i}", expires_at=bad)
    assert len(store.list()) == 2


# -- revoke -------------------------------------------------------------------------------------


def test_revoke_by_id_and_by_name(store: KeyStore) -> None:
    a, _ = make(store, "a")
    b, _ = make(store, "b")
    later = NOW + timedelta(minutes=5)

    assert store.revoke(a.id, later) == 1
    assert store.revoke("b", later) == 1
    rows = {r.id: r for r in store.list()}
    assert rows[a.id].revoked is True
    assert rows[a.id].revoked_at == "2026-11-27T12:05:00Z"
    assert rows[b.id].revoked is True
    assert key_state(rows[a.id], later) == "revoked"


def test_revoke_again_by_id_counts_zero_and_by_name_is_not_found(store: KeyStore) -> None:
    a, _ = make(store, "a")
    store.revoke(a.id, NOW)
    assert store.revoke(a.id, NOW) == 0
    with pytest.raises(ConfigError, match="not found"):
        store.revoke("a", NOW)


def test_revoke_of_an_unknown_key_raises_the_remote_not_found_error(store: KeyStore) -> None:
    make(store, "a")
    with pytest.raises(ConfigError, match="'nope' not found"):
        store.revoke("nope", NOW)


def test_an_id_wins_over_a_name(store: KeyStore) -> None:
    a, _ = make(store, "a")
    b, _ = make(store, a.id)
    assert store.revoke(a.id, NOW) == 1
    rows = {r.id: r for r in store.list()}
    assert rows[a.id].revoked is True
    assert rows[b.id].revoked is False


def test_revoke_all_revokes_every_active_key(store: KeyStore) -> None:
    a, key_a = make(store, "a")
    b, _ = make(store, "b", expires_at=NOW + timedelta(days=1))
    c, _ = make(store, "c")
    store.revoke(c.id, NOW)
    later = NOW + timedelta(days=2)

    assert store.revoke_all(later) == 1
    assert store.verify(key_a, NOW) is None
    rows = {r.id: r for r in store.list()}
    assert key_state(rows[a.id], later) == "revoked"
    assert key_state(rows[b.id], later) == "expired"
    assert rows[c.id].revoked_at == "2026-11-27T12:00:00Z"
    assert store.revoke_all(later) == 0


# -- list, uses and origins ---------------------------------------------------------------------


def test_list_is_newest_first(store: KeyStore) -> None:
    make(store, "old", now=NOW)
    make(store, "new", now=NOW + timedelta(seconds=1))
    make(store, "newer", now=NOW + timedelta(seconds=1))
    assert [r.name for r in store.list()] == ["newer", "new", "old"]


def test_allowed_origins_leaves_out_revoked_and_expired_keys(store: KeyStore) -> None:
    make(store, "a", origins=["https://a.example", "https://shared.example"])
    b, _ = make(store, "b", origins=["https://b.example"])
    make(store, "c", origins=["https://c.example"], expires_at=NOW + timedelta(days=1))
    make(store, "d", origins=["https://shared.example"])
    store.revoke(b.id, NOW)

    assert store.allowed_origins(NOW) == frozenset(
        {"https://a.example", "https://c.example", "https://shared.example"}
    )
    later = NOW + timedelta(days=1)
    assert store.allowed_origins(later) == frozenset(
        {"https://a.example", "https://shared.example"}
    )


# -- touch --------------------------------------------------------------------------------------


def test_touch_records_the_last_use_and_a_client_row(store: KeyStore) -> None:
    row, key = make(store)
    store.touch(row.id, "10.0.0.2", "https://a.example", "curl/8", "/api/v1/export/events", NOW)

    after = store.list()[0]
    assert after.use_count == 1
    assert after.last_used_at == "2026-11-27T12:00:00Z"
    assert after.last_ip == "10.0.0.2"
    assert after.last_origin == "https://a.example"
    assert after.last_user_agent == "curl/8"
    assert after.last_route == "/api/v1/export/events"
    assert store.uses(row.id) == [
        KeyUse(
            key_id=row.id,
            ip="10.0.0.2",
            origin="https://a.example",
            user_agent="curl/8",
            route="/api/v1/export/events",
            first_seen="2026-11-27T12:00:00Z",
            last_seen="2026-11-27T12:00:00Z",
            count=1,
        )
    ]
    assert store.verify(key, NOW) == after


def test_touch_writes_a_tuple_at_most_once_per_60_s(store: KeyStore) -> None:
    row, _ = make(store)
    args = (row.id, "10.0.0.2", None, None, "/api/v1/export/mcp")
    store.touch(*args, NOW)
    store.touch(*args, NOW + timedelta(seconds=59))
    assert store.list()[0].use_count == 1
    assert store.uses(row.id)[0].count == 1

    store.touch(*args, NOW + timedelta(seconds=60))
    after = store.list()[0]
    assert after.use_count == 2
    assert after.last_used_at == "2026-11-27T12:01:00Z"
    use = store.uses(row.id)[0]
    assert use.count == 2
    assert use.first_seen == "2026-11-27T12:00:00Z"
    assert use.last_seen == "2026-11-27T12:01:00Z"


def test_touch_stores_empty_strings_and_cuts_the_user_agent(store: KeyStore) -> None:
    row, _ = make(store)
    store.touch(row.id, "10.0.0.2", None, None, "/api/v1/export/mcp", NOW)
    store.touch(row.id, "10.0.0.2", None, "u" * 500, "/api/v1/export/mcp", NOW)
    uses = store.uses(row.id)
    assert {(u.origin, u.user_agent) for u in uses} == {("", ""), ("", "u" * 200)}
    assert store.list()[0].last_user_agent == "u" * 200


def test_touch_keeps_at_most_50_client_rows(store: KeyStore) -> None:
    row, _ = make(store)
    other, _ = make(store, "other")
    store.touch(other.id, "10.9.9.9", None, None, "/r", NOW)
    for i in range(55):
        store.touch(row.id, f"10.0.0.{i}", None, None, "/r", NOW + timedelta(seconds=i))

    uses = store.uses(row.id)
    assert len(uses) == 50
    assert [u.ip for u in uses] == [f"10.0.0.{i}" for i in range(54, 4, -1)]
    assert store.list()[1].use_count == 55
    assert len(store.uses(other.id)) == 1


def test_touch_of_an_unknown_key_writes_nothing(store: KeyStore) -> None:
    make(store)
    store.touch("k_ffffffffff", "10.0.0.2", None, None, "/r", NOW)
    with sqlite3.connect(store.path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM key_uses").fetchone() == (0,)
