"""``bots skills enable|disable`` and the switch fields of ``bots skills list`` (UX11-12)."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from tests.cli.conftest import Out
from tests.cli.test_head_guard import _error, _run_pbt, _setup_org
from vector_trading.server.app import create_app
from vector_trading.services.bots.instructions import materialize
from vector_trading.services.settings import load_settings


def _ok(out: Out) -> dict[str, Any]:
    assert out.code == 0, out.stderr + out.stdout
    envelope = out.json()
    assert envelope["ok"] is True
    return envelope["data"]


def _err(out: Out) -> dict[str, Any]:
    assert out.code == 1, out.stderr + out.stdout
    return out.json()["error"]


def _skill(name: str) -> str:
    return f"---\nname: {name}\ndescription: Notes of {name}.\n---\n\n# Notes\n"


def _items(pbt: Callable[..., Out]) -> dict[str, dict[str, Any]]:
    data = _ok(pbt("bots", "skills", "list", "analyst", "--json"))
    return {item["name"]: item for item in data["items"]}


def test_disable_and_enable_switch_a_builtin_and_an_own_skill(
    pbt: Callable[..., Out], home: Path
) -> None:
    _ok(pbt("bots", "create", "analyst", "--json"))
    _ok(pbt("bots", "skills", "set", "analyst", "notes", "-", "--json", input=_skill("notes")))

    before = _items(pbt)
    assert {name: item["enabled"] for name, item in before.items()} == {
        "notes": True,
        "schedules": True,
    }
    assert before["notes"]["new"] is True
    assert before["schedules"]["new"] is False
    assert before["notes"]["blocked_reason"] is None

    off = _ok(pbt("bots", "skills", "disable", "analyst", "schedules", "--json"))
    again = _ok(pbt("bots", "skills", "disable", "analyst", "schedules", "--json"))
    _ok(pbt("bots", "skills", "disable", "analyst", "notes", "--json"))

    assert off == {"bot_id": "analyst", "name": "schedules", "enabled": False, "changed": True}
    assert again["changed"] is False
    assert {name: item["enabled"] for name, item in _items(pbt).items()} == {
        "notes": False,
        "schedules": False,
    }
    materialize(home / "bots", "analyst", "CLAUDE.md")
    assert list((home / "bots" / "analyst" / ".vt" / "skills").iterdir()) == []

    on = _ok(pbt("bots", "skills", "enable", "analyst", "schedules", "--json"))
    assert on["enabled"] is True and on["changed"] is True
    assert _items(pbt)["schedules"]["enabled"] is True
    materialize(home / "bots", "analyst", "CLAUDE.md")
    assert [p.name for p in (home / "bots" / "analyst" / ".vt" / "skills").iterdir()] == [
        "schedules"
    ]

    audit = _ok(pbt("bots", "audit", "--json"))["items"]
    commands = [entry["command"] for entry in audit]
    assert commands.count("bots skills disable") == 2
    assert commands.count("bots skills enable") == 1


def test_the_text_list_shows_the_switch_and_errors_are_envelopes(pbt: Callable[..., Out]) -> None:
    _ok(pbt("bots", "create", "analyst", "--json"))
    _ok(pbt("bots", "skills", "disable", "analyst", "schedules", "--json"))

    text = pbt("bots", "skills", "list", "analyst")
    assert text.code == 0
    header = text.stdout.splitlines()[0]
    assert "On" in header and "New" in header

    assert _err(pbt("bots", "skills", "disable", "analyst", "nope", "--json"))["code"] == (
        "BOT_INVALID"
    )
    assert _err(pbt("bots", "skills", "enable", "nobody", "schedules", "--json"))["code"] == (
        "BOT_NOT_FOUND"
    )
    assert _err(pbt("bots", "skills", "disable", "analyst", "Bad/Name", "--json"))["code"] == (
        "BOT_INVALID"
    )


def test_a_worker_bot_cannot_switch_its_own_skills(tmp_path: Path) -> None:
    home, _store, _departments = _setup_org(tmp_path)

    refused = _error(
        _run_pbt(
            "bots", "skills", "disable", "scout", "schedules", "--json", home=home, bot_id="scout"
        )
    )

    assert refused["code"] == "BOT_FORBIDDEN"
    assert not (home / "bots" / "scout" / ".vt" / "skill-switch.json").exists()


def test_the_switch_goes_through_the_gateway(home: Path) -> None:
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    with TestClient(create_app(settings, web_dist=home / "none")) as client:

        def call(*argv: str) -> dict[str, Any]:
            response = client.post("/api/v1/cli", json={"argv": list(argv)})
            assert response.status_code == 200, response.text
            return dict(json.loads(response.text))

        assert call("bots", "create", "analyst")["ok"] is True
        answer = call("bots", "skills", "disable", "analyst", "schedules")
        assert answer["ok"] is True
        assert answer["data"]["enabled"] is False
        listed = call("bots", "skills", "list", "analyst")["data"]["items"]
        assert [(item["name"], item["enabled"]) for item in listed] == [("schedules", False)]
