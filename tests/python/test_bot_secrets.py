"""The encrypted secrets of a bot (Spec 32 section 7.9).

A round trip, the file holds no plaintext, the key is private and outside every bot directory, a
file copied to another bot or name does not decrypt, the name and value rules, a missing secret,
deletion, the audit lines without values, and the worker check of :func:`any_bot_secrets`.
Every value here is a fake.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import stat
from datetime import UTC, datetime
from pathlib import Path

import pytest

from vector_trading.services.bots.errors import BotNotFound, CommandInvalid, SecretMissing
from vector_trading.services.bots.paths import bots_root, secret_file, secrets_key_file
from vector_trading.services.bots.secrets import KEY_ENV, BotSecrets, any_bot_secrets

NOW = datetime(2026, 11, 22, 5, 0, tzinfo=UTC)
FAKE = "fake-secret-value-0123456789"


def clock() -> datetime:
    return NOW


def make_bot(root: Path, bot_id: str) -> None:
    directory = root / bot_id
    directory.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema": "vt.bot.v1",
        "id": bot_id,
        "name": bot_id.capitalize(),
        "description": "",
        "kind": "bot",
        "enabled": True,
        "harness": {"name": None, "model": None, "reasoning": None, "extra_args": []},
        "platform_access": "read",
        "created_at": "2026-11-22T05:00:00Z",
        "updated_at": "2026-11-22T05:00:00Z",
    }
    (directory / "bot.json").write_text(json.dumps(payload), encoding="utf-8")


@pytest.fixture
def home(tmp_path: Path) -> Path:
    for bot_id in ("ops", "scout"):
        make_bot(bots_root(tmp_path), bot_id)
    return tmp_path


def test_a_secret_round_trips_and_its_file_holds_no_plaintext(home: Path) -> None:
    store = BotSecrets(home, clock)
    store.set("ops", "FAKE_TOKEN", FAKE)
    assert store.get("ops", "FAKE_TOKEN") == FAKE
    assert BotSecrets(home, clock).get("ops", "FAKE_TOKEN") == FAKE
    assert store.names("ops") == ["FAKE_TOKEN"]
    assert store.has("ops", "FAKE_TOKEN") and not store.has("ops", "OTHER")
    path = secret_file(bots_root(home), "ops", "FAKE_TOKEN")
    assert path == home / "bots" / "ops" / ".secrets" / "FAKE_TOKEN.enc"
    assert FAKE.encode() not in path.read_bytes()
    assert "FAKE_TOKEN" not in repr(store) and FAKE not in repr(store)


@pytest.mark.skipif(os.name != "posix", reason="POSIX modes")
def test_the_key_and_files_are_private_and_the_key_is_outside_the_bot(home: Path) -> None:
    BotSecrets(home, clock).set("ops", "FAKE_TOKEN", FAKE)
    key = secrets_key_file(bots_root(home))
    assert key == home / "bots" / ".schedules" / "secrets.key"
    assert stat.S_IMODE(key.stat().st_mode) == 0o600
    assert len(base64.b64decode(key.read_text(encoding="ascii").strip())) == 32
    folder = home / "bots" / "ops" / ".secrets"
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert stat.S_IMODE((folder / "FAKE_TOKEN.enc").stat().st_mode) == 0o600
    assert [p.name for p in folder.iterdir()] == ["FAKE_TOKEN.enc"]


def test_a_file_moved_to_another_bot_or_name_does_not_decrypt(home: Path) -> None:
    store = BotSecrets(home, clock)
    store.set("ops", "FAKE_TOKEN", FAKE)
    source = secret_file(bots_root(home), "ops", "FAKE_TOKEN")
    other = secret_file(bots_root(home), "scout", "FAKE_TOKEN")
    other.parent.mkdir()
    shutil.copyfile(source, other)
    renamed = secret_file(bots_root(home), "ops", "OTHER_NAME")
    shutil.copyfile(source, renamed)
    for bot_id, name in (("scout", "FAKE_TOKEN"), ("ops", "OTHER_NAME")):
        with pytest.raises(SecretMissing) as caught:
            store.get(bot_id, name)
        assert caught.value.reason == "key"


def test_a_changed_key_or_a_lost_key_is_reported(home: Path) -> None:
    BotSecrets(home, clock).set("ops", "FAKE_TOKEN", FAKE)
    other_key = base64.b64encode(b"\x01" * 32).decode()
    with pytest.raises(SecretMissing):
        BotSecrets(home, clock, env={KEY_ENV: other_key}).get("ops", "FAKE_TOKEN")
    secrets_key_file(bots_root(home)).unlink()
    with pytest.raises(SecretMissing) as caught:
        BotSecrets(home, clock).get("ops", "FAKE_TOKEN")
    assert caught.value.reason == "key"
    with pytest.raises(CommandInvalid):
        BotSecrets(home, clock, env={KEY_ENV: "short"}).set("ops", "FAKE_TOKEN", FAKE)


def test_a_missing_secret_is_secret_missing(home: Path) -> None:
    with pytest.raises(SecretMissing) as caught:
        BotSecrets(home, clock).get("ops", "FAKE_TOKEN")
    assert caught.value.code == "SECRET_MISSING"
    assert caught.value.details["name"] == "FAKE_TOKEN"


@pytest.mark.parametrize("name", ["lower", "1ABC", "A-B", "", "A" * 65, "A B"])
def test_a_bad_name_is_refused(home: Path, name: str) -> None:
    with pytest.raises(CommandInvalid):
        BotSecrets(home, clock).set("ops", name, FAKE)


@pytest.mark.parametrize("value", ["", "a\nb", "a\x00b", "x" * (16 * 1024 + 1)])
def test_a_bad_value_is_refused(home: Path, value: str) -> None:
    with pytest.raises(CommandInvalid) as caught:
        BotSecrets(home, clock).set("ops", "FAKE_TOKEN", value)
    assert value == "" or value not in str(caught.value)


def test_an_unknown_bot_is_refused(home: Path) -> None:
    with pytest.raises(BotNotFound):
        BotSecrets(home, clock).set("ghost", "FAKE_TOKEN", FAKE)


def test_delete_and_the_audit_lines_hold_no_value(home: Path) -> None:
    store = BotSecrets(home, clock)
    store.set("ops", "FAKE_TOKEN", FAKE)
    assert store.delete("ops", "FAKE_TOKEN") is True
    assert store.delete("ops", "FAKE_TOKEN") is False
    assert store.names("ops") == []
    commands = [entry["command"] for entry in store.audit.read()]
    assert commands == ["bots secrets delete", "bots secrets set"]
    for path in (home / "bots").rglob("*"):
        if path.is_file():
            assert FAKE.encode() not in path.read_bytes(), path


def test_any_bot_secrets_sees_a_secret_a_trashed_one_and_the_key(home: Path) -> None:
    assert any_bot_secrets(home) is False
    BotSecrets(home, clock).set("ops", "FAKE_TOKEN", FAKE)
    assert any_bot_secrets(home) is True
    secrets_key_file(bots_root(home)).unlink()
    assert any_bot_secrets(home) is True
    trash = home / "bots" / ".trash" / "ops-20261122T050000Z"
    trash.parent.mkdir()
    (home / "bots" / "ops").rename(trash)
    assert any_bot_secrets(home) is True
    shutil.rmtree(trash)
    assert any_bot_secrets(home) is False
