"""``vth export keys``: create, list, show and revoke through the command line and the gateway
(Spec 38 §2.5)."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.cli.conftest import Out
from vector_trading.cli import runner
from vector_trading.cli.main import root_command
from vector_trading.server.app import create_app
from vector_trading.services.bots.errors import BotForbidden
from vector_trading.services.bots.scopes import BOT, FATHER_DENY, HEAD, check_father
from vector_trading.services.export_keys import KEY_RE, KeyStore, export_dir
from vector_trading.services.remote import scopes
from vector_trading.services.remote.errors import CommandForbidden
from vector_trading.services.settings import load_settings

PATHS = ("export keys create", "export keys list", "export keys show", "export keys revoke")
KEY_IN_TEXT = re.compile(r"vtk_[A-Za-z0-9_-]{43}")
HEX64 = re.compile(r"[0-9a-f]{64}")


@pytest.fixture(autouse=True)
def vt_home(home: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("VT_HOME", str(home))
    return home


def ok(out: Out) -> dict[str, Any]:
    assert out.code == 0, f"code {out.code}\nstdout: {out.stdout}\nstderr: {out.stderr}"
    envelope = out.json()
    assert envelope["ok"] is True
    return envelope


def create(pbt: Callable[..., Out], name: str, *extra: str) -> dict[str, Any]:
    envelope = ok(pbt("export", "keys", "create", name, *extra, "--json"))
    assert envelope["schema"] == "vt.export.key.v1"
    data: dict[str, Any] = envelope["data"]
    return data


def assert_no_secret(text: str, *keys: str) -> None:
    assert not KEY_IN_TEXT.search(text), text
    assert not HEX64.search(text), text
    for key in keys:
        assert key not in text
        assert key[4:] not in text
        assert hashlib.sha256(key.encode("ascii")).hexdigest() not in text


# -- create -------------------------------------------------------------------------------------


def test_create_json_shows_the_key_once_with_its_urls(pbt: Callable[..., Out], home: Path) -> None:
    data = create(
        pbt,
        "dash",
        "--topic",
        "runs",
        "--topic",
        "orders",
        "--origin",
        "https://dash.example",
        "--expires-days",
        "30",
        "--base-url",
        "http://127.0.0.1:8123",
    )
    key = data["key"]
    assert KEY_RE.fullmatch(key)
    assert set(data) == {
        "id",
        "name",
        "key",
        "hint",
        "topics",
        "origins",
        "created_at",
        "expires_at",
        "urls",
        "curl",
        "mcp_config",
    }
    assert data["name"] == "dash"
    assert data["hint"] == key[-4:]
    assert data["topics"] == ["orders", "runs"]
    assert data["origins"] == ["https://dash.example"]
    assert data["created_at"].endswith("Z")
    assert data["expires_at"].endswith("Z")
    base = "http://127.0.0.1:8123/api/v1/export"
    assert data["urls"] == {
        "events": f"{base}/events",
        "events_with_key": f"{base}/events?key={key}",
        "mcp": f"{base}/mcp",
    }
    assert data["curl"] == f'curl -N -H "Authorization: Bearer {key}" {base}/events'
    assert data["mcp_config"] == {
        "url": f"{base}/mcp",
        "headers": {"Authorization": f"Bearer {key}"},
    }

    store = KeyStore(export_dir(home) / "keys.sqlite3")
    assert store.path.read_bytes().find(key.encode("ascii")) == -1
    assert [row.id for row in store.list()] == [data["id"]]


def test_create_defaults(pbt: Callable[..., Out]) -> None:
    data = create(pbt, "all")
    assert data["topics"] == ["accounts", "executions", "orders", "paper", "runs"]
    assert data["origins"] == []
    assert data["expires_at"] is None
    assert data["urls"]["events"] == "http://127.0.0.1:8000/api/v1/export/events"


def test_create_text_puts_the_key_in_a_block_then_the_urls(pbt: Callable[..., Out]) -> None:
    out = pbt("export", "keys", "create", "dash")
    assert out.code == 0, out.stderr
    keys = KEY_IN_TEXT.findall(out.stdout)
    assert keys
    key = keys[0]
    lines = out.stdout.splitlines()
    assert f"    {key}" in lines
    notice = lines.index("Shown once. The app keeps only its hash.")
    assert lines.index(f"    {key}") < notice
    assert notice < next(i for i, line in enumerate(lines) if "/api/v1/export/events" in line)
    assert "/api/v1/export/mcp" in out.stdout
    assert out.stderr == ""


@pytest.mark.parametrize(
    "args",
    [
        ["--topic", "trades"],
        ["--expires-days", "0"],
        ["--expires-days", "3651"],
    ],
)
def test_create_usage_errors(pbt: Callable[..., Out], home: Path, args: list[str]) -> None:
    out = pbt("export", "keys", "create", "dash", *args, "--json")
    assert out.code == 2
    assert not (home / "export" / "keys.sqlite3").exists()


@pytest.mark.parametrize(
    "args",
    [
        ["--origin", "*"],
        ["--origin", "null"],
        ["--origin", "https://a.example/path"],
        ["--origin", "https://äpp.example"],
        ["--base-url", "http://127.0.0.1:8000/x"],
        ["--base-url", "null"],
    ],
)
def test_create_refuses_bad_origins(pbt: Callable[..., Out], args: list[str]) -> None:
    out = pbt("export", "keys", "create", "dash", *args, "--json")
    assert out.code == 1
    envelope = out.json()
    assert envelope["ok"] is False
    assert envelope["error"]["code"] == "CONFIG_ERROR"
    assert not KEY_IN_TEXT.search(out.stdout + out.stderr)


def test_create_refuses_a_duplicate_name(pbt: Callable[..., Out]) -> None:
    create(pbt, "dash")
    out = pbt("export", "keys", "create", "dash", "--json")
    assert out.code == 1
    assert out.json()["error"]["code"] == "CONFIG_ERROR"
    assert not KEY_IN_TEXT.search(out.stdout + out.stderr)


# -- list and show ------------------------------------------------------------------------------


def test_list_json_and_text_never_show_a_key_or_hash(pbt: Callable[..., Out]) -> None:
    a = create(pbt, "a", "--origin", "https://a.example")
    b = create(pbt, "b", "--expires-days", "1")
    ok(pbt("export", "keys", "revoke", "a", "--json"))

    out = pbt("export", "keys", "list", "--json")
    envelope = ok(out)
    assert envelope["schema"] == "vt.export.keys.v1"
    rows = envelope["data"]["keys"]
    assert [r["id"] for r in rows] == [b["id"], a["id"]]
    assert set(rows[0]) == {
        "id",
        "name",
        "hint",
        "topics",
        "origins",
        "created_at",
        "expires_at",
        "state",
        "last_used_at",
        "last_ip",
        "last_origin",
        "last_user_agent",
        "use_count",
    }
    assert [r["state"] for r in rows] == ["active", "revoked"]
    assert rows[1]["origins"] == ["https://a.example"]
    assert rows[0]["use_count"] == 0
    assert_no_secret(out.stdout, a["key"], b["key"])

    text = pbt("export", "keys", "list")
    assert text.code == 0
    assert a["id"] in text.stdout and b["id"] in text.stdout
    assert "revoked" in text.stdout and "active" in text.stdout
    assert_no_secret(text.stdout + text.stderr, a["key"], b["key"])


def test_list_text_when_empty_hints_at_vth(pbt: Callable[..., Out]) -> None:
    out = pbt("export", "keys", "list")
    assert out.code == 0
    assert "vth export keys create" in out.stdout
    assert "pbt" not in out.stdout


def test_show_by_id_and_name_with_uses(pbt: Callable[..., Out], home: Path) -> None:
    a = create(pbt, "a")
    store = KeyStore(export_dir(home) / "keys.sqlite3")
    store.touch(a["id"], "10.0.0.7", "", "curl/8", "/api/v1/export/events", datetime.now(UTC))

    for ref in (a["id"], "a"):
        out = pbt("export", "keys", "show", ref, "--json")
        envelope = ok(out)
        assert envelope["schema"] == "vt.export.key.v1"
        data = envelope["data"]
        assert data["id"] == a["id"]
        assert data["state"] == "active"
        assert data["use_count"] == 1
        assert "key" not in data
        assert [u["ip"] for u in data["uses"]] == ["10.0.0.7"]
        assert set(data["uses"][0]) == {
            "ip",
            "origin",
            "user_agent",
            "route",
            "first_seen",
            "last_seen",
            "count",
        }
        assert_no_secret(out.stdout, a["key"])

    text = pbt("export", "keys", "show", "a")
    assert text.code == 0
    assert "10.0.0.7" in text.stdout and "curl/8" in text.stdout
    assert_no_secret(text.stdout, a["key"])


def test_text_output_escapes_control_characters_from_clients(
    pbt: Callable[..., Out], home: Path
) -> None:
    a = create(pbt, "a")
    store = KeyStore(export_dir(home) / "keys.sqlite3")
    hostile = "curl/8\x1b[2J\x9b31m\x07"
    store.touch(a["id"], "10.0.0.7", "", hostile, "/api/v1/export/events", datetime.now(UTC))

    for args in (("show", "a"), ("list",)):
        out = pbt("export", "keys", *args)
        assert out.code == 0
        assert not any(ch in out.stdout for ch in "\x1b\x9b\x07"), args
        assert "curl/8?[2J?31m?" in out.stdout or args == ("list",)

    data = ok(pbt("export", "keys", "show", "a", "--json"))["data"]
    assert data["uses"][0]["user_agent"] == hostile


def test_show_an_unknown_key(pbt: Callable[..., Out]) -> None:
    out = pbt("export", "keys", "show", "nope", "--json")
    assert out.code == 1
    assert out.json()["error"]["code"] == "CONFIG_ERROR"


# -- revoke -------------------------------------------------------------------------------------


def test_revoke_by_id_by_name_and_all(pbt: Callable[..., Out]) -> None:
    a = create(pbt, "a")
    b = create(pbt, "b")
    c = create(pbt, "c")
    d = create(pbt, "d")

    by_id = ok(pbt("export", "keys", "revoke", a["id"], "--json"))
    assert by_id["schema"] == "vt.export.revoke.v1"
    assert by_id["data"] == {"revoked": 1, "ids": [a["id"]]}

    by_name = ok(pbt("export", "keys", "revoke", "b", "--json"))
    assert by_name["data"] == {"revoked": 1, "ids": [b["id"]]}

    again = ok(pbt("export", "keys", "revoke", a["id"], "--json"))
    assert again["data"] == {"revoked": 0, "ids": []}

    every = ok(pbt("export", "keys", "revoke", "--all", "--json"))
    assert every["data"]["revoked"] == 2
    assert sorted(every["data"]["ids"]) == sorted([c["id"], d["id"]])

    states = {
        r["id"]: r["state"] for r in ok(pbt("export", "keys", "list", "--json"))["data"]["keys"]
    }
    assert set(states.values()) == {"revoked"}


def test_revoke_text(pbt: Callable[..., Out]) -> None:
    create(pbt, "a")
    out = pbt("export", "keys", "revoke", "a")
    assert out.code == 0
    assert out.stdout.strip() == "revoked 1 key(s); their live streams end within 2 s"


def test_revoke_needs_exactly_one_of_a_key_or_all(pbt: Callable[..., Out]) -> None:
    create(pbt, "a")
    assert pbt("export", "keys", "revoke").code == 2
    assert pbt("export", "keys", "revoke", "a", "--all").code == 2
    states = [r["state"] for r in ok(pbt("export", "keys", "list", "--json"))["data"]["keys"]]
    assert states == ["active"]


def test_revoke_of_an_unknown_key_is_not_found(pbt: Callable[..., Out]) -> None:
    out = pbt("export", "keys", "revoke", "nope", "--json")
    assert out.code == 1
    error = out.json()["error"]
    assert error["code"] == "CONFIG_ERROR"
    assert "not found" in error["message"]


# -- registration and scopes --------------------------------------------------------------------


def test_the_commands_are_registered_for_the_gateway_without_streams() -> None:
    root_command()
    schemas = {
        "export keys create": "vt.export.key.v1",
        "export keys list": "vt.export.keys.v1",
        "export keys show": "vt.export.key.v1",
        "export keys revoke": "vt.export.revoke.v1",
    }
    for path, schema in schemas.items():
        spec = runner.REGISTRY[path]
        assert spec.schema == schema
        assert spec.gateway is True
        assert spec.stream is False


@pytest.mark.parametrize("path", PATHS)
def test_the_phone_scope_refuses_every_export_path(path: str) -> None:
    assert path in scopes.REFUSED
    assert path not in scopes.MOBILE
    with pytest.raises(CommandForbidden):
        scopes.check(path.split())


def test_the_phone_scope_refuses_export_keys_list() -> None:
    with pytest.raises(CommandForbidden):
        scopes.check(["export", "keys", "list"])


@pytest.mark.parametrize("path", PATHS)
def test_bots_are_denied_every_export_path(path: str) -> None:
    assert path in FATHER_DENY
    assert path not in BOT
    assert path not in HEAD
    with pytest.raises(BotForbidden) as exc:
        check_father([*path.split(), "dash"], "local")
    assert exc.value.details["command"] == path


# -- the gateway (the web UI's POST /api/v1/cli) ------------------------------------------------


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = load_settings({"VT_HOME": str(tmp_path)})
    with TestClient(create_app(settings, web_dist=tmp_path / "none")) as c:
        yield c


def test_the_gateway_creates_lists_and_revokes(client: TestClient, tmp_path: Path) -> None:
    made = client.post("/api/v1/cli", json={"argv": ["export", "keys", "create", "web"]}).json()
    assert made["ok"] is True, made
    key = made["data"]["key"]
    assert KEY_IN_TEXT.fullmatch(key)
    assert (tmp_path / "export" / "keys.sqlite3").is_file()

    listed = client.post("/api/v1/cli", json={"argv": ["export", "keys", "list"]})
    assert listed.json()["data"]["keys"][0]["name"] == "web"
    assert_no_secret(listed.text, key)

    shown = client.post("/api/v1/cli", json={"argv": ["export", "keys", "show", "web"]})
    assert shown.json()["ok"] is True
    assert_no_secret(shown.text, key)

    usage = client.post("/api/v1/cli", json={"argv": ["export", "keys", "revoke"]}).json()
    assert usage["ok"] is False
    assert usage["error"]["code"] == "USAGE"

    gone = client.post("/api/v1/cli", json={"argv": ["export", "keys", "revoke", "--all"]})
    assert gone.json()["data"]["revoked"] == 1
