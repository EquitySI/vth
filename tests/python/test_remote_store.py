"""Tests for RemoteStore: pair codes, devices, hashing, and token storage."""

import hashlib
import secrets
from pathlib import Path

from vector_trading.services.remote.store import RemoteStore


def test_remote_store_initialization(tmp_path: Path) -> None:
    db_path = tmp_path / "remote" / "remote.sqlite3"
    store = RemoteStore(db_path)
    assert db_path.is_file()
    devices = store.list_devices()
    assert devices == []


def test_pair_code_creation_and_atomic_consumption(tmp_path: Path) -> None:
    db_path = tmp_path / "remote" / "remote.sqlite3"
    store = RemoteStore(db_path)

    code = "ABCDEFGH"
    row = store.create_pair_code(code, ttl_seconds=300, label="test-pair")
    assert row.id.startswith("pc_")
    assert row.code_hash == hashlib.sha256(code.encode("utf-8")).hexdigest()
    assert row.used == 0
    assert row.label == "test-pair"

    # First consumption succeeds
    consumed = store.consume_pair_code(code)
    assert consumed is not None
    assert consumed.id == row.id
    assert consumed.used == 1

    # Second consumption of the same code fails (atomic single-use)
    second = store.consume_pair_code(code)
    assert second is None


def test_pair_code_expiry(tmp_path: Path) -> None:
    db_path = tmp_path / "remote" / "remote.sqlite3"
    store = RemoteStore(db_path)

    # Negative ttl means already expired
    code = "EXPIRED1"
    store.create_pair_code(code, ttl_seconds=-10)

    # Cannot consume expired code
    consumed = store.consume_pair_code(code)
    assert consumed is None


def test_device_creation_and_token_never_stored_in_clear(tmp_path: Path) -> None:
    db_path = tmp_path / "remote" / "remote.sqlite3"
    store = RemoteStore(db_path)

    auth_val = secrets.token_urlsafe(32)
    dev = store.create_device(
        name="Kim's iPhone",
        platform="ios",
        scope="mobile",
        token=auth_val,
        client_ip="192.168.1.42",
    )
    assert dev.id.startswith("d_")
    assert dev.name == "Kim's iPhone"
    assert dev.platform == "ios"
    assert dev.scope == "mobile"
    assert dev.last_ip == "192.168.1.42"
    assert dev.revoked == 0

    expected_hash = hashlib.sha256(auth_val.encode("utf-8")).hexdigest()
    assert dev.token_hash == expected_hash

    # Lookup by token succeeds
    found = store.get_device_by_token(auth_val)
    assert found is not None
    assert found.id == dev.id

    # Wrong token fails
    assert store.get_device_by_token("wrong-token-value") is None

    # Verify that raw token NEVER appears in the database file
    db_bytes = db_path.read_bytes()
    assert auth_val.encode("utf-8") not in db_bytes


def test_device_revocation_takes_effect_at_once(tmp_path: Path) -> None:
    db_path = tmp_path / "remote" / "remote.sqlite3"
    store = RemoteStore(db_path)

    auth_val = secrets.token_urlsafe(32)
    dev = store.create_device(
        name="Android Pixel",
        platform="android",
        scope="mobile",
        token=auth_val,
    )

    # Active device found
    assert store.get_device_by_token(auth_val) is not None

    # Revoke device
    revoked = store.revoke_device(dev.id)
    assert revoked is True

    # Immediately, token lookup returns None
    assert store.get_device_by_token(auth_val) is None

    # Device record reflects revoked state
    record = store.get_device(dev.id)
    assert record is not None
    assert record.revoked == 1


def test_touch_device_updates_last_seen_and_ip(tmp_path: Path) -> None:
    db_path = tmp_path / "remote" / "remote.sqlite3"
    store = RemoteStore(db_path)

    auth_val = secrets.token_urlsafe(32)
    dev = store.create_device(
        name="iPad",
        platform="ios",
        scope="mobile",
        token=auth_val,
        client_ip="10.0.0.1",
    )

    initial_seen = dev.last_seen
    store.touch_device(dev.id, "10.0.0.2")

    updated = store.get_device(dev.id)
    assert updated is not None
    assert updated.last_ip == "10.0.0.2"
    assert updated.last_seen >= initial_seen


def test_revoke_all_devices(tmp_path: Path) -> None:
    db_path = tmp_path / "remote" / "remote.sqlite3"
    store = RemoteStore(db_path)

    store.create_device("Dev 1", "ios", "mobile", "key-one-1234")
    store.create_device("Dev 2", "android", "mobile", "key-two-5678")

    assert len(store.list_devices()) == 2
    count = store.revoke_all_devices()
    assert count == 2

    assert store.get_device_by_token("key-one-1234") is None
    assert store.get_device_by_token("key-two-5678") is None
