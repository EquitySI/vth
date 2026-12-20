"""Encrypted account documents: FileStore, MemoryStore, redaction and env overrides."""

from __future__ import annotations

import base64
import json
import os
import stat
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from vector_trading.connectors import credentials as credentials_module
from vector_trading.connectors.account_files import account_file, account_stem, lock_file
from vector_trading.connectors.credentials import (
    DOCUMENT_VERSION,
    KEY_ENV,
    AccountDocument,
    FileStore,
    MemoryStore,
    PendingStep,
    caps_currency_code,
    env_field_overrides,
    fingerprint,
)
from vector_trading.connectors.errors import ConnectorConfigError
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import Environment

MARKER = "S3CR3T-MARKER-7f1d"
T0 = datetime(2026, 11, 24, 9, 0, tzinfo=UTC)


def _document(**changes: object) -> AccountDocument:
    base: dict[str, object] = {
        "connector": "fake",
        "account": "main",
        "environment": Environment.SANDBOX,
        "created_at": T0,
        "updated_at": T0,
        "fields": {"api_key": "public-key-abcd1234", "api_secret": f"secret-{MARKER}"},
        "session": {"token": f"tok-{MARKER}", "expires_at": "2026-11-25T09:00:00Z"},
        "pending": PendingStep("otp", T0, T0 + timedelta(minutes=5)),
        "authenticated_at": None,
        "live_enabled": False,
        "max_order_value": Decimal("1000"),
        "max_orders_per_day": 5,
        "max_notional_per_day": Decimal("5000.50"),
    }
    base.update(changes)
    return AccountDocument(**base)  # type: ignore[arg-type]


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


# ---------------------------------------------------------------------- the document


def test_document_round_trips_through_storage() -> None:
    document = _document()
    restored = AccountDocument.from_storage(json.loads(json.dumps(document.to_storage())))
    assert restored == document
    assert restored.to_storage()["version"] == DOCUMENT_VERSION
    assert restored.pending == PendingStep("otp", T0, T0 + timedelta(minutes=5))


def test_document_views_never_show_a_secret() -> None:
    document = _document()
    for text in (
        repr(document),
        json.dumps(document.to_dict()),
        json.dumps(document.redacted(FakeConnector.fields)),
        str(document.to_dict()),
    ):
        assert MARKER not in text
        assert "public-key-abcd1234" not in text


def test_redacted_shows_presence_and_a_fingerprint_for_public_fields_only() -> None:
    view = _document().redacted(FakeConnector.fields)
    rows = {row["name"]: row for row in view["fields"]}
    assert rows["api_key"] == {
        "name": "api_key",
        "present": True,
        "secret": False,
        "required": True,
        "fingerprint": "***1234",
        "source": "store",
    }
    assert rows["api_secret"]["present"] is True
    assert rows["api_secret"]["secret"] is True
    assert rows["api_secret"]["fingerprint"] is None
    assert view["session"] == {"present": True, "expires_at": "2026-11-25T09:00:00Z"}
    assert view["pending"] == {
        "step_id": "otp",
        "started_at": "2026-11-24T09:00:00Z",
        "expires_at": "2026-11-24T09:05:00Z",
    }
    assert view["max_order_value"] == "1000"


def test_redacted_without_specs_treats_every_field_as_secret() -> None:
    rows = _document().to_dict()["fields"]
    assert all(row["secret"] and row["fingerprint"] is None for row in rows)


def test_redacted_lists_missing_declared_fields_and_env_sources() -> None:
    document = _document(fields={})
    view = document.redacted(FakeConnector.fields, {"api_secret": f"env-{MARKER}"})
    rows = {row["name"]: row for row in view["fields"]}
    assert rows["api_key"]["present"] is False
    assert rows["api_key"]["source"] is None
    assert rows["api_secret"]["present"] is True
    assert rows["api_secret"]["source"] == "env"
    assert MARKER not in json.dumps(view)


def test_fingerprint_masks_short_values_completely() -> None:
    assert fingerprint("abc") == "***"
    assert fingerprint("1234567") == "***"
    assert fingerprint("12345678") == "***5678"


def test_document_refuses_float_limits() -> None:
    with pytest.raises(TypeError, match="never float"):
        _document(max_order_value=1000.0)


def test_unknown_document_version_is_refused() -> None:
    data = _document().to_storage()
    data["version"] = 99
    with pytest.raises(ConnectorConfigError) as caught:
        AccountDocument.from_storage(data)
    assert caught.value.details["field"] == "version"


# ---------------------------------------------------------------------- the caps currency


def test_a_version_2_document_round_trips_its_caps_currency() -> None:
    document = _document(caps_currency="USDT")
    data = json.loads(json.dumps(document.to_storage()))
    assert (data["version"], data["caps_currency"]) == (2, "USDT")
    restored = AccountDocument.from_storage(data)
    assert restored == document
    assert restored.redacted()["caps_currency"] == "USDT"


def test_a_version_1_document_reads_with_no_caps_currency_and_saves_as_version_2() -> None:
    data = _document().to_storage()
    data["version"] = 1
    del data["caps_currency"]
    restored = AccountDocument.from_storage(data)
    assert restored.caps_currency is None
    assert restored.redacted()["caps_currency"] is None
    assert restored.to_storage()["version"] == 2
    # A version 1 document knows no caps currency: a key there is not trusted.
    data["caps_currency"] = "USDT"
    assert AccountDocument.from_storage(data).caps_currency is None


@pytest.mark.parametrize("version", [0, 3, 99, "2", 2.0, 1.0, True, None])
def test_a_version_other_than_1_or_2_is_refused(version: object) -> None:
    data = _document(caps_currency="USDT").to_storage()
    data["version"] = version
    with pytest.raises(ConnectorConfigError) as caught:
        AccountDocument.from_storage(data)
    assert caught.value.details["field"] == "version"


def test_a_document_without_a_version_is_refused() -> None:
    data = _document().to_storage()
    del data["version"]
    with pytest.raises(ConnectorConfigError) as caught:
        AccountDocument.from_storage(data)
    assert caught.value.details["field"] == "version"


@pytest.mark.parametrize(
    "stored", ["usdt", "", "US DT", "U", "ABCDEFGHIJK", 5, ["USDT"], "USD\u0422"]
)
def test_a_damaged_stored_caps_currency_is_refused(stored: object) -> None:
    data = _document().to_storage()
    data["caps_currency"] = stored
    with pytest.raises(ConnectorConfigError) as caught:
        AccountDocument.from_storage(data)
    assert caught.value.details["field"] == "caps_currency"


@pytest.mark.parametrize(
    ("given", "stored"),
    [
        ("USDT", "USDT"),
        ("usdt", "USDT"),
        ("Vnd", "VND"),
        ("USDC", "USDC"),
        ("USD", "USD"),
        ("1INCH", "1INCH"),
        ("ABCDEFGHIJ", "ABCDEFGHIJ"),
        ("BT", "BT"),
    ],
)
def test_a_caps_currency_is_stored_upper_case(given: str, stored: str) -> None:
    assert caps_currency_code(given) == stored


@pytest.mark.parametrize(
    "given",
    [
        "",
        " ",
        "U",
        "ABCDEFGHIJK",
        " USDT",
        "USDT ",
        "USDT\n",
        "US-DT",
        "US.DT",
        "USD$",
        "USD\u0422",  # Cyrillic Te
        "\uff35\uff33\uff24\uff34",  # full-width
        "usd\u0131",  # dotless i upper-cases to an ASCII I
        "\u017fol",  # long s upper-cases to an ASCII S
        "\u01c51",
        None,
        5,
        b"USDT",
    ],
)
def test_a_bad_caps_currency_is_refused_never_cleaned(given: object) -> None:
    with pytest.raises(ConnectorConfigError) as caught:
        caps_currency_code(given)
    assert caught.value.details["field"] == "caps_currency"


def test_a_document_refuses_a_lower_case_or_bad_caps_currency() -> None:
    for value in ("usdt", "USD\u0422", ""):
        with pytest.raises(ConnectorConfigError):
            _document(caps_currency=value)


def test_live_session_rules() -> None:
    now = T0 + timedelta(hours=1)
    assert not _document().has_live_session(now)  # a step is pending
    live = _document(pending=None, authenticated_at=T0)
    assert live.has_live_session(now)
    assert not live.has_live_session(T0 + timedelta(days=2))  # session expired
    assert _document(pending=None, authenticated_at=T0, session={}).has_live_session(now)
    assert not _document(pending=None, authenticated_at=None).has_live_session(now)


# ---------------------------------------------------------------------- env overrides


def test_env_field_overrides_pick_declared_fields_of_one_connector() -> None:
    env = {
        "VT_CONNECTORS_FAKE_OTP_API_KEY": "k-otp",
        "VT_CONNECTORS_FAKE_OTP_API_SECRET": "",
        "VT_CONNECTORS_FAKE_API_KEY": "k-fake",
        "VT_CONNECTORS_FAKE_OTP_OTHER": "ignored",
        "VT_CONNECTORS": "pkg:Cls",
    }
    assert env_field_overrides(env, "fake-otp", ["api_key", "api_secret"]) == {"api_key": "k-otp"}
    assert env_field_overrides(env, "fake", ["api_key", "api_secret"]) == {"api_key": "k-fake"}
    assert env_field_overrides({}, "fake", ["api_key"]) == {}


# ---------------------------------------------------------------------- MemoryStore


def test_memory_store_round_trip_delete_and_list() -> None:
    store = MemoryStore()
    assert store.load("fake", "main") is None
    first = _document()
    second = _document(connector="fake-otp", account="alt")
    store.save(second)
    store.save(first)
    assert store.load("fake", "main") == first
    assert [item.key for item in store.list()] == ["fake:main", "fake-otp:alt"]
    assert store.delete("fake", "main") is True
    assert store.delete("fake", "main") is False
    assert MARKER not in repr(store)


# ---------------------------------------------------------------------- FileStore


def test_file_store_encrypts_with_0600_files_and_no_plaintext(tmp_path: Path) -> None:
    root = tmp_path / "connectors"
    store = FileStore(root)
    document = _document()
    store.save(document)

    path = store.path("fake", "main")
    assert path.name == "fake-main.enc"
    assert _mode(path) == 0o600
    assert _mode(store.key_path) == 0o600
    assert _mode(root) == 0o700
    blob = path.read_bytes()
    assert MARKER.encode() not in blob
    assert b"public-key-abcd1234" not in blob
    assert b"api_secret" not in blob
    assert MARKER not in repr(store)

    reopened = FileStore(root)
    assert reopened.load("fake", "main") == document
    assert [item.key for item in reopened.list()] == ["fake:main"]
    assert not [p for p in root.iterdir() if p.name.startswith(".")]


def test_file_store_uses_the_env_key_and_writes_no_key_file(tmp_path: Path) -> None:
    key = base64.b64encode(bytes(range(32))).decode()
    store = FileStore(tmp_path, env={KEY_ENV: key})
    store.save(_document())
    assert not store.key_path.exists()
    assert FileStore(tmp_path, env={KEY_ENV: key}).load("fake", "main") == _document()
    with pytest.raises(ConnectorConfigError) as caught:
        FileStore(tmp_path).load("fake", "main")
    assert caught.value.details["field"] == "key"


def test_file_store_refuses_a_bad_env_key_without_echoing_it(tmp_path: Path) -> None:
    bad = base64.b64encode(MARKER.encode()).decode()
    with pytest.raises(ConnectorConfigError) as caught:
        FileStore(tmp_path, env={KEY_ENV: bad}).save(_document())
    assert caught.value.details == {"field": "key"}
    assert bad not in str(caught.value)
    assert not list(tmp_path.glob("*.enc"))


def test_wrong_key_and_tampering_are_refused(tmp_path: Path) -> None:
    store = FileStore(tmp_path)
    store.save(_document())
    other = base64.b64encode(b"\x01" * 32).decode()
    with pytest.raises(ConnectorConfigError, match="cannot be decrypted"):
        FileStore(tmp_path, env={KEY_ENV: other}).load("fake", "main")

    path = store.path("fake", "main")
    blob = bytearray(path.read_bytes())
    blob[-1] ^= 0x01
    path.write_bytes(bytes(blob))
    with pytest.raises(ConnectorConfigError, match="cannot be decrypted"):
        FileStore(tmp_path).load("fake", "main")


def test_a_failed_write_leaves_the_old_file_intact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = FileStore(tmp_path)
    old = _document()
    store.save(old)
    before = store.path("fake", "main").read_bytes()

    def broken_replace(src: object, dst: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", broken_replace)
    with pytest.raises(OSError, match="disk full"):
        store.save(_document(live_enabled=True))
    monkeypatch.undo()

    assert store.path("fake", "main").read_bytes() == before
    assert FileStore(tmp_path).load("fake", "main") == old
    assert not [p for p in tmp_path.iterdir() if p.name.startswith(".fake")]


def test_accounts_that_once_shared_a_file_name_each_get_their_own_file(tmp_path: Path) -> None:
    store = FileStore(tmp_path)
    first = _document(connector="fake-otp", account="main")
    second = _document(connector="fake", account="otp-main")
    store.save(first)
    store.save(second)
    assert store.path("fake", "otp-main") != store.path("fake-otp", "main")
    assert store.load("fake-otp", "main") == first
    assert store.load("fake", "otp-main") == second
    assert sorted(path.name for path in tmp_path.glob("*.enc")) == [
        "fake%2Dotp-main.enc",
        "fake-otp%2Dmain.enc",
    ]


def test_a_plain_account_keeps_its_file_name(tmp_path: Path) -> None:
    assert FileStore(tmp_path).path("fake", "main") == tmp_path / "fake-main.enc"
    assert account_stem("fake", "paper_1") == "fake-paper_1"


#: Pairs that a name built by joining the ids with ``-`` (or by dropping or replacing the
#: characters a file name cannot hold) would merge.
TRICKY_PAIRS = [
    ("fake", "main"),
    ("fake", "Main"),
    ("fake", "MAIN"),
    ("Fake", "main"),
    ("fake-otp", "main"),
    ("fake", "otp-main"),
    ("fake-otp-main", "x"),
    ("fake", "otp-main-x"),
    ("fake", "a.b"),
    ("fake", "a_b"),
    ("fake", "a-b"),
    ("fake", "a%2Db"),
    ("fake", "a%2db"),
    ("fake", "a b"),
    ("fake", "a/b"),
    ("fake", "a\\b"),
    ("fake", "a:b"),
    ("fake:a", "b"),
    ("fake", ".."),
    ("fake", "."),
    ("fake", "../outside"),
    ("..", ".."),
    ("fake", "/etc/passwd"),
    ("fake", "a\x00b"),
    ("fake", ""),
    ("", "fake"),
    ("", ""),
    ("-", ""),
    ("", "-"),
    ("fake", "caf\u00e9"),
    ("fake", "cafe\u0301"),
    ("fake", "\u00c9t\u00e9"),
    ("fake", "\u00e9t\u00e9"),
    ("fake", "\U0001f600"),
    ("fake", "\udc80"),
    ("fake", "a" * 300),
    ("fake", "a" * 299 + "b"),
    ("fake", "b" + "a" * 299),
    ("fake", "a" * 2000),
    ("fake-" + "a" * 150, "x"),
    ("fake", "a" * 150 + "-x"),
]


def test_the_account_file_stem_is_one_to_one_over_tricky_pairs() -> None:
    stems = [account_stem(connector, account) for connector, account in TRICKY_PAIRS]
    assert len(set(stems)) == len(TRICKY_PAIRS)
    # A case-insensitive file system still keeps every pair apart.
    assert len({stem.casefold() for stem in stems}) == len(TRICKY_PAIRS)


def test_an_account_file_never_leaves_its_directory(tmp_path: Path) -> None:
    root = tmp_path / "connectors"
    for connector, account in TRICKY_PAIRS:
        for suffix in (".enc", ".halt", ".sends.jsonl", ".fills.state.json"):
            path = account_file(root, connector, account, suffix)
            assert path.parent == root, (connector, account)
            assert not path.name.startswith(".")
            assert not set(path.name) & {"/", "\\", "\x00", ":"}
            assert path.name.index(".") == len(account_stem(connector, account))
            # Room for the dot-prefixed temporary name of an atomic write.
            assert len(path.name.encode()) <= 200
        lock = lock_file(root, connector, account)
        assert lock.parent == root / "locks"
        assert os.path.normpath(lock) == str(lock)


def test_file_store_delete(tmp_path: Path) -> None:
    store = FileStore(tmp_path)
    store.save(_document())
    assert store.delete("fake", "main") is True
    assert store.delete("fake", "main") is False
    assert store.list() == []


def test_key_file_is_created_once(tmp_path: Path) -> None:
    calls: list[int] = []

    def counted(size: int) -> bytes:
        calls.append(size)
        return os.urandom(size)

    store = FileStore(tmp_path, random_bytes=counted)
    store.save(_document())
    store.save(_document(account="alt"))
    assert calls.count(32) == 1
    assert calls.count(12) == 2
    key_text = store.key_path.read_text(encoding="ascii")
    assert len(base64.b64decode(key_text)) == 32


def test_a_key_created_by_another_process_wins(tmp_path: Path) -> None:
    first = FileStore(tmp_path)
    second = FileStore(tmp_path)
    second._read_key(create=False)  # nothing yet
    first.save(_document())
    # 'second' had no key cached; it must read the one 'first' created, not make its own.
    second.save(_document(account="alt"))
    assert FileStore(tmp_path).load("fake", "main") is not None
    assert FileStore(tmp_path).load("fake", "alt") is not None


def test_module_reads_no_process_environment() -> None:
    source = Path(credentials_module.__file__).read_text(encoding="utf-8")
    assert "os.environ" not in source
    assert "getenv" not in source


def test_file_store_refuses_unsafe_names(tmp_path: Path) -> None:
    store = FileStore(tmp_path)
    with pytest.raises(ConnectorConfigError):
        store.load("fake", "../outside")
    with pytest.raises(ConnectorConfigError):
        store.save(_document(account="a/b"))


def test_a_key_linked_first_by_another_process_wins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    winner = base64.b64encode(b"\x07" * 32) + b"\n"
    real_link = os.link

    def racing_link(src: object, dst: object) -> None:
        # Another process creates the key between our temporary write and our link.
        Path(str(dst)).write_bytes(winner)
        real_link(src, dst)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "link", racing_link)
    store = FileStore(tmp_path)
    store.save(_document())
    monkeypatch.undo()

    assert store.key_path.read_bytes() == winner
    assert not [p for p in tmp_path.iterdir() if p.name.startswith(".key")]
    env_key = winner.decode().strip()
    assert FileStore(tmp_path, env={KEY_ENV: env_key}).load("fake", "main") == _document()
