"""Tests for RemoteStore: pair codes, devices, hashing, and token storage (Spec 30 §8.1)."""

from __future__ import annotations

import concurrent.futures
import sqlite3
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from vector_trading.errors import ConfigError
from vector_trading.services.remote.store import (
    Device,
    PairCode,
    RemoteStore,
    idle_expires,
)


def test_remote_store_create_and_pending(tmp_path: Path) -> None:
    db_path = tmp_path / "remote" / "remote.sqlite3"
    fake_time = datetime(2026, 11, 22, 10, 0, 0, tzinfo=UTC)
    store = RemoteStore(db_path, clock=lambda: fake_time)

    assert store.pending_codes() == 0
    pcode = store.create_code(ttl_seconds=300, label="mobile-phone")
    assert isinstance(pcode, PairCode)
    assert pcode.id.startswith("pc_")
    assert len(pcode.id) == 13  # pc_ + 10 hex
    assert len(pcode.code) == 8
    assert pcode.created == "2026-11-22T10:00:00Z"
    assert pcode.expires == "2026-11-22T10:05:00Z"
    assert pcode.label == "mobile-phone"
    assert store.pending_codes() == 1


def test_remote_store_redeem_once_and_expiry(tmp_path: Path) -> None:
    db_path = tmp_path / "remote" / "remote.sqlite3"
    fake_time = datetime(2026, 11, 22, 10, 0, 0, tzinfo=UTC)
    store = RemoteStore(db_path, clock=lambda: fake_time)

    pcode = store.create_code(ttl_seconds=300, label="test-device")

    # Redeem once succeeds
    res = store.redeem(
        code=pcode.code,
        device_name="Alex's Phone",
        platform="ios",
        client="192.168.1.50",
    )
    assert res is not None
    dev, tok = res
    assert isinstance(dev, Device)
    assert dev.id.startswith("d_")
    assert len(dev.id) == 12  # d_ + 10 hex
    assert len(tok) == 43
    assert dev.name == "Alex's Phone"
    assert dev.platform == "ios"
    assert dev.scope == "mobile"
    assert dev.label == "test-device"
    assert dev.last_ip == "192.168.1.50"
    assert dev.revoked == 0
    assert store.pending_codes() == 0

    # Device found by token
    active = store.device_for_token(tok)
    assert active is not None
    assert active.id == dev.id

    # Second redemption of same code fails (single-use)
    res2 = store.redeem(
        code=pcode.code,
        device_name="Second Phone",
        platform="android",
        client="192.168.1.51",
    )
    assert res2 is None

    # Expired code cannot be redeemed
    pcode_exp = store.create_code(ttl_seconds=60)
    fake_time += timedelta(seconds=61)
    res_exp = store.redeem(
        code=pcode_exp.code,
        device_name="Late Phone",
        platform="ios",
        client="192.168.1.52",
    )
    assert res_exp is None


def test_concurrent_redeem_two_threads_one_wins(tmp_path: Path) -> None:
    db_path = tmp_path / "remote" / "remote.sqlite3"
    store = RemoteStore(db_path)
    pcode = store.create_code(ttl_seconds=300)

    def try_redeem(name: str) -> tuple[Device, str] | None:
        return store.redeem(
            code=pcode.code,
            device_name=name,
            platform="ios",
            client="127.0.0.1",
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
        f1 = executor.submit(try_redeem, "Phone 1")
        f2 = executor.submit(try_redeem, "Phone 2")
        r1 = f1.result()
        r2 = f2.result()

    # Exactly one succeeded and one failed
    successes = [r for r in (r1, r2) if r is not None]
    assert len(successes) == 1
    failures = [r for r in (r1, r2) if r is None]
    assert len(failures) == 1


def test_hashes_only_in_sqlite_file(tmp_path: Path) -> None:
    """Read the SQLite file bytes and assert neither code nor token occurs (Spec 30 §8.1)."""
    db_path = tmp_path / "remote" / "remote.sqlite3"
    store = RemoteStore(db_path)

    pcode = store.create_code(ttl_seconds=300)
    res = store.redeem(
        code=pcode.code,
        device_name="Audit Device",
        platform="android",
        client="10.0.0.1",
    )
    assert res is not None
    _, tok = res

    # Force SQLite to checkpoint WAL into the main database file
    with store._lock, store._connect() as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")

    # Read both db file and wal file if any
    raw_bytes = db_path.read_bytes()
    wal_path = Path(str(db_path) + "-wal")
    if wal_path.is_file():
        raw_bytes += wal_path.read_bytes()

    assert pcode.code.encode("ascii") not in raw_bytes
    assert tok.encode("ascii") not in raw_bytes


def test_touch_sixty_second_rule(tmp_path: Path) -> None:
    """Touch updates last_seen only after 60s or if client IP changes (Spec 30 §3.9, §8.1)."""
    db_path = tmp_path / "remote" / "remote.sqlite3"
    curr_time = datetime(2026, 11, 22, 10, 0, 0, tzinfo=UTC)
    store = RemoteStore(db_path, clock=lambda: curr_time)

    pcode = store.create_code(ttl_seconds=300)
    res = store.redeem(
        code=pcode.code,
        device_name="Test Device",
        platform="ios",
        client="192.168.1.10",
    )
    assert res is not None
    dev, tok = res
    t0 = dev.last_seen

    # 1. Calling touch after 30s with same IP: no update
    curr_time += timedelta(seconds=30)
    store.touch(dev.id, "192.168.1.10")
    d1 = store.device_for_token(tok)
    assert d1 is not None
    assert d1.last_seen == t0
    assert d1.last_ip == "192.168.1.10"

    # 2. Calling touch with different IP: updates immediately
    store.touch(dev.id, "192.168.1.20")
    d2 = store.device_for_token(tok)
    assert d2 is not None
    assert d2.last_seen == "2026-11-22T10:00:30Z"
    assert d2.last_ip == "192.168.1.20"

    # 3. Calling touch after >= 60s with same IP: updates last_seen
    curr_time += timedelta(seconds=65)
    store.touch(dev.id, "192.168.1.20")
    d3 = store.device_for_token(tok)
    assert d3 is not None
    assert d3.last_seen == "2026-11-22T10:01:35Z"


def test_revoke_and_revoke_all(tmp_path: Path) -> None:
    db_path = tmp_path / "remote" / "remote.sqlite3"
    current_time = datetime(2026, 11, 22, 10, 0, 0, tzinfo=UTC)
    store = RemoteStore(db_path, clock=lambda: current_time)

    pc1 = store.create_code()
    res1 = store.redeem(pc1.code, "Dev1", "ios", "1.1.1.1")
    assert res1 is not None
    d1, tok1 = res1

    current_time += timedelta(seconds=1)
    pc2 = store.create_code()
    res2 = store.redeem(pc2.code, "Dev2", "android", "2.2.2.2")
    assert res2 is not None
    d2, tok2 = res2

    # Revoking unknown raises ConfigError
    with pytest.raises(ConfigError):
        store.revoke("d_unknown")

    # Revoke d1
    revoked1 = store.revoke(d1.id)
    assert revoked1.revoked == 1
    assert revoked1.revoked_at is not None
    assert store.device_for_token(tok1) is None
    assert store.device_for_token(tok2) is not None

    # Revoking already revoked returns device without error
    revoked_again = store.revoke(d1.id)
    assert revoked_again.revoked == 1

    # Revoke all
    revoked_all = store.revoke_all()
    assert len(revoked_all) == 1  # Only d2 was active
    assert revoked_all[0].id == d2.id
    assert store.device_for_token(tok2) is None

    # devices() lists newest first
    all_devs = store.devices()
    assert len(all_devs) == 2
    assert all_devs[0].id == d2.id
    assert all_devs[1].id == d1.id


START = datetime(2026, 11, 22, 10, 0, 0, tzinfo=UTC)


def _store(tmp_path: Path, now: list[datetime]) -> RemoteStore:
    return RemoteStore(tmp_path / "remote" / "remote.sqlite3", clock=lambda: now[0])


def test_a_new_code_ends_the_earlier_unused_codes(tmp_path: Path) -> None:
    store = _store(tmp_path, [START])

    first = store.create_code(ttl_seconds=300)
    assert first.replaced == 0
    second = store.create_code(ttl_seconds=300)
    assert second.replaced == 1
    assert store.pending_codes() == 1

    assert store.redeem(first.code, "Old", "ios", "10.0.0.1") is None
    assert store.redeem(second.code, "New", "ios", "10.0.0.1") is not None


def test_a_used_or_expired_code_is_not_counted_as_replaced(tmp_path: Path) -> None:
    now = [START]
    store = _store(tmp_path, now)

    used = store.create_code(ttl_seconds=300)
    assert store.redeem(used.code, "Phone", "ios", "10.0.0.1") is not None
    store.create_code(ttl_seconds=60)
    now[0] += timedelta(seconds=61)

    assert store.create_code(ttl_seconds=300).replaced == 0


def test_a_failed_create_keeps_the_earlier_code(tmp_path: Path) -> None:
    store = _store(tmp_path, [START])
    first = store.create_code(ttl_seconds=300, new_code=lambda: "ABCDEFGH")

    with pytest.raises(sqlite3.IntegrityError):
        store.create_code(ttl_seconds=300, new_code=lambda: "ABCDEFGH")

    assert store.redeem(first.code, "Phone", "ios", "10.0.0.1") is not None


@pytest.mark.parametrize("ttl", [60, 900])
def test_code_ttl_limits_are_accepted(tmp_path: Path, ttl: int) -> None:
    store = _store(tmp_path, [START])

    code = store.create_code(ttl_seconds=ttl)

    assert code.expires == (START + timedelta(seconds=ttl)).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.mark.parametrize("ttl", [59, 901, 3600])
def test_code_ttl_outside_the_range_is_refused(tmp_path: Path, ttl: int) -> None:
    store = _store(tmp_path, [START])

    with pytest.raises(ConfigError, match="between 60 and 900"):
        store.create_code(ttl_seconds=ttl)

    assert store.pending_codes() == 0


def test_a_device_idle_for_90_days_is_revoked(tmp_path: Path) -> None:
    now = [START]
    store = _store(tmp_path, now)
    code = store.create_code(ttl_seconds=300)
    paired = store.redeem(code.code, "Phone", "ios", "10.0.0.1")
    assert paired is not None
    device, token = paired
    assert idle_expires(device) == "2027-02-20T10:00:00Z"

    now[0] = START + timedelta(days=90, seconds=-1)
    assert store.revoke_idle(device) is False
    assert store.device_for_token(token) is not None

    now[0] = START + timedelta(days=90)
    assert store.revoke_idle(device) is True
    assert store.device_for_token(token) is None
    revoked = store.devices()[0]
    assert revoked.revoked == 1
    assert revoked.revoked_at == "2027-02-20T10:00:00Z"
    assert idle_expires(revoked) is None
    # A request that read the device before the revoke is refused too, and nothing is rewritten.
    now[0] += timedelta(seconds=5)
    assert store.revoke_idle(device) is True
    assert store.devices()[0].revoked_at == "2027-02-20T10:00:00Z"


def test_a_device_seen_since_it_was_read_is_not_revoked(tmp_path: Path) -> None:
    now = [START]
    store = _store(tmp_path, now)
    code = store.create_code(ttl_seconds=300)
    paired = store.redeem(code.code, "Phone", "ios", "10.0.0.1")
    assert paired is not None
    stale, token = paired

    now[0] = START + timedelta(days=90)
    store.touch(stale.id, "10.0.0.1")

    assert store.revoke_idle(stale) is False
    assert store.device_for_token(token) is not None


# -- version 2: distributed mode (Spec 28 section 3.2, DIST-02) ------------------------------------


V1_SCHEMA = """
CREATE TABLE pair_codes (
    id TEXT PRIMARY KEY, code_hash TEXT NOT NULL UNIQUE, label TEXT, created TEXT NOT NULL,
    expires TEXT NOT NULL, used INTEGER NOT NULL DEFAULT 0 CHECK (used IN (0, 1)), used_at TEXT,
    device_id TEXT
);
CREATE TABLE devices (
    id TEXT PRIMARY KEY, name TEXT NOT NULL,
    platform TEXT NOT NULL CHECK (platform IN ('ios', 'android')),
    scope TEXT NOT NULL CHECK (scope IN ('mobile')), label TEXT,
    token_hash TEXT NOT NULL UNIQUE, created TEXT NOT NULL, last_seen TEXT NOT NULL,
    last_ip TEXT NOT NULL, revoked INTEGER NOT NULL DEFAULT 0 CHECK (revoked IN (0, 1)),
    revoked_at TEXT
);
INSERT INTO devices VALUES ('d_0123456789', 'Phone', 'ios', 'mobile', NULL, 'h', '2026-11-22T10:00:00Z',
    '2026-11-22T10:00:00Z', '100.1.1.1', 0, NULL);
INSERT INTO pair_codes VALUES ('pc_0123456789', 'c', NULL, '2026-11-22T10:00:00Z',
    '2099-01-01T00:00:00Z', 0, NULL, NULL);
PRAGMA user_version = 1;
"""


def test_a_version_1_store_is_migrated_and_keeps_its_devices(tmp_path: Path) -> None:
    db_path = tmp_path / "remote" / "remote.sqlite3"
    db_path.parent.mkdir()
    with sqlite3.connect(db_path) as conn:
        conn.executescript(V1_SCHEMA)
    store = RemoteStore(db_path)
    devices = store.devices()
    assert [(d.id, d.platform, d.scope, d.node_id) for d in devices] == [
        ("d_0123456789", "ios", "mobile", None)
    ]
    with sqlite3.connect(db_path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 3
        assert conn.execute("SELECT scope FROM pair_codes").fetchall() == [("mobile",)]
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"devices", "pair_codes", "nodes"} <= tables
    RemoteStore(db_path)  # opening again changes nothing
    assert len(store.devices()) == 1


def test_a_fresh_store_opened_by_four_threads_at_once_is_created_once(tmp_path: Path) -> None:
    # A page reads several commands at once on a fresh home: each first open runs the schema
    # steps, and a late one must not set the version back and run the migration twice.
    for attempt in range(5):
        db_path = tmp_path / f"home{attempt}" / "remote.sqlite3"
        start = threading.Barrier(4)

        def open_store(path: Path = db_path, barrier: threading.Barrier = start) -> None:
            barrier.wait()
            RemoteStore(path)

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
            opened = [executor.submit(open_store) for _ in range(4)]
            for one in opened:
                one.result()
        store = RemoteStore(db_path)
        assert store.devices() == []
        with sqlite3.connect(db_path) as conn:
            assert conn.execute("PRAGMA user_version").fetchone()[0] == 3


def test_a_store_opens_behind_a_writer_that_needs_longer_than_five_seconds(tmp_path: Path) -> None:
    # On a busy disk the first open keeps the lock while its commit is written.
    db_path = tmp_path / "home" / "remote.sqlite3"
    RemoteStore(db_path)
    with sqlite3.connect(db_path, isolation_level=None) as writer:
        writer.execute("BEGIN IMMEDIATE")
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
            opened = [executor.submit(RemoteStore, db_path) for _ in range(3)]
            time.sleep(5.5)
            writer.execute("ROLLBACK")
            assert [one.result().devices() for one in opened] == [[], [], []]
    writer.close()


def test_a_code_redeems_only_for_the_platforms_of_its_scope(tmp_path: Path) -> None:
    store = RemoteStore(tmp_path / "remote" / "remote.sqlite3")
    worker_code = store.create_code(ttl_seconds=300, scope="worker")
    assert store.redeem(worker_code.code, "Phone", "ios", "100.1.1.1") is None
    found = store.redeem(
        worker_code.code, "main", "worker", "100.1.1.2", node_id="n_0123456789abcdef"
    )
    assert found is not None
    device, _ = found
    assert (device.platform, device.scope, device.node_id) == (
        "worker",
        "worker",
        "n_0123456789abcdef",
    )
    phone_code = store.create_code(ttl_seconds=300)
    assert store.redeem(phone_code.code, "main", "worker", "100.1.1.2") is None
    assert store.redeem(phone_code.code, "Phone", "nokia", "100.1.1.2") is None
    laptop_code = store.create_code(ttl_seconds=300, scope="operator")
    laptop = store.redeem(laptop_code.code, "Laptop", "laptop", "100.1.1.3")
    assert laptop is not None and laptop[0].scope == "operator"
    with pytest.raises(ConfigError, match="unknown scope"):
        store.create_code(ttl_seconds=300, scope="admin")


# -- version 3: names, last ready report, refused devices (UX11-01) --------------------------------

V2_SCHEMA = V1_SCHEMA.replace("PRAGMA user_version = 1;", "")


def _a_version_2_store(db_path: Path) -> None:
    from vector_trading.services.remote.store import MIGRATION_2

    db_path.parent.mkdir(parents=True)
    with sqlite3.connect(db_path) as conn:
        conn.executescript(V2_SCHEMA)
        conn.executescript(MIGRATION_2)
        conn.execute(
            "INSERT INTO nodes (id, name, url, public_key, device_id, version, protocol, added) "
            "VALUES ('n_0123456789abcdef', 'box', 'http://127.0.0.1:8765', 'k', 'd_1', '1.0', 1, "
            "'2026-12-01T00:00:00Z')"
        )
        conn.execute("PRAGMA user_version = 2")


def test_a_version_2_store_opened_by_four_threads_is_migrated_once(tmp_path: Path) -> None:
    from vector_trading.services.remote.nodes import NodeStore

    for attempt in range(5):
        db_path = tmp_path / f"home{attempt}" / "remote.sqlite3"
        _a_version_2_store(db_path)
        start = threading.Barrier(4)

        def open_store(path: Path = db_path, barrier: threading.Barrier = start) -> None:
            barrier.wait()
            RemoteStore(path)

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
            for one in [executor.submit(open_store) for _ in range(4)]:
                one.result()  # a second run of the migration raises "duplicate column"
        store = RemoteStore(db_path)
        with sqlite3.connect(db_path) as conn:
            assert conn.execute("PRAGMA user_version").fetchone()[0] == 3
            columns = {r[1] for r in conn.execute("PRAGMA table_info(nodes)")}
            device_columns = {r[1] for r in conn.execute("PRAGMA table_info(devices)")}
        assert {"last_ready", "last_ready_at"} <= columns
        assert "refused_at" in device_columns
        kept = NodeStore(store).get("n_0123456789abcdef")
        assert kept is not None
        assert (kept["name"], kept["last_ready"], kept["last_ready_at"]) == ("box", None, None)
        assert [d.id for d in store.devices()] == ["d_0123456789"]


def test_a_device_is_renamed_and_a_bad_name_refused(tmp_path: Path) -> None:
    from vector_trading.services.remote import store_v3

    store = RemoteStore(tmp_path / "remote" / "remote.sqlite3")
    code = store.create_code(ttl_seconds=300, scope="operator")
    found = store.redeem(code.code, "Laptop", "laptop", "100.1.1.3")
    assert found is not None
    device, _ = found
    renamed = store_v3.rename_device(store, device.id, "  Kim's laptop  ")
    assert renamed == {"id": device.id, "name": "Kim's laptop", "was": "Laptop"}
    assert store.devices()[0].name == "Kim's laptop"
    for bad in ("", " ", "x" * 65, "a\x07b"):
        with pytest.raises(ConfigError, match="1 to 64 characters"):
            store_v3.rename_device(store, device.id, bad)
    with pytest.raises(ConfigError, match="not found"):
        store_v3.rename_device(store, "d_nope", "x")


def test_a_revoked_token_marks_its_device_refused(tmp_path: Path) -> None:
    from vector_trading.services.remote import store_v3

    now = [datetime(2026, 12, 19, 8, 0, 0, tzinfo=UTC)]
    store = RemoteStore(tmp_path / "remote" / "remote.sqlite3", clock=lambda: now[0])
    code = store.create_code(ttl_seconds=300)
    found = store.redeem(code.code, "Phone", "ios", "100.1.1.1")
    assert found is not None
    device, token = found
    assert store_v3.refuse_revoked(store, token) is None  # active: not refused
    store.revoke(device.id)
    now[0] += timedelta(minutes=3)
    refused = store_v3.refuse_revoked(store, token)
    assert refused == {
        "id": device.id,
        "revoked_at": "2026-12-19T08:00:00Z",
        "refused_at": "2026-12-19T08:03:00Z",
    }
    assert store_v3.refused_times(store) == {device.id: "2026-12-19T08:03:00Z"}
    assert store_v3.refuse_revoked(store, "x" * 43) is None


def test_codes_made_too_often_wait_for_the_window(tmp_path: Path) -> None:
    from vector_trading.services.remote import store_v3

    now = [datetime(2026, 12, 19, 8, 0, 0, tzinfo=UTC)]
    store = RemoteStore(tmp_path / "remote" / "remote.sqlite3", clock=lambda: now[0])
    for step in range(store_v3.CODE_LIMIT):
        assert store_v3.code_retry_after(store) == 0
        store.create_code(ttl_seconds=300)
        now[0] += timedelta(seconds=10 if step == 0 else 1)
    # five codes at 0 s, 10 s, 11 s, 12 s, 13 s; now is 14 s: the first leaves the window at 60 s
    assert store_v3.code_retry_after(store) == 46
    store.create_code(ttl_seconds=300, scope="worker")  # a worker's code is not counted
    now[0] += timedelta(seconds=46)
    assert store_v3.code_retry_after(store) == 0


def test_a_code_that_did_not_redeem_says_why(tmp_path: Path) -> None:
    from vector_trading.services.remote import store_v3

    now = [datetime(2026, 12, 19, 8, 0, 0, tzinfo=UTC)]
    store = RemoteStore(tmp_path / "remote" / "remote.sqlite3", clock=lambda: now[0])
    used = store.create_code(ttl_seconds=60, scope="worker")
    assert store_v3.code_seconds_left(store, used.code, "worker") == 60
    assert store.redeem(used.code, "main", "worker", "100.1.1.2") is not None
    assert store_v3.code_answer(store, used.code, "worker") == "used"
    assert store_v3.code_seconds_left(store, used.code, "worker") is None
    old = store.create_code(ttl_seconds=60, scope="worker")
    assert store_v3.code_answer(store, old.code, "ios") == "wrong"  # another scope says no more
    now[0] += timedelta(seconds=61)
    assert store_v3.code_answer(store, old.code, "worker") == "expired"
    assert store_v3.code_answer(store, "ABCD-EFGH", "worker") == "wrong"
    assert store_v3.code_answer(store, "??", "worker") == "wrong"
    assert store_v3.code_answer(store, None, "worker") == "wrong"
