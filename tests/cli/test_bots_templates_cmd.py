"""``bots templates list|show`` and ``bots create --template`` (Spec 39 section 6)."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.cli.conftest import Out
from tests.cli.test_head_guard import _error, _run_pbt, _setup_org
from tests.python.fake_harness_plugin import made_harnesses
from vector_trading.server.app import create_app
from vector_trading.server.remote import RemoteConfig, RemoteState
from vector_trading.services.bots import store as store_module
from vector_trading.services.settings import load_settings

__all__ = ["made_harnesses"]
pytestmark = pytest.mark.usefixtures("made_harnesses")

IDS = [
    "backtester",
    "cio",
    "compliance",
    "data-engineer",
    "data-steward",
    "execution-trader",
    "operations",
    "paper-trader",
    "performance-analyst",
    "portfolio-manager",
    "quant-researcher",
    "research-analyst",
    "risk-manager",
    "risk-officer",
]
UNAVAILABLE = ["compliance", "execution-trader"]
HIREABLE = [tid for tid in IDS if tid not in UNAVAILABLE]
ITEM_KEYS = {
    "id", "version", "name", "description", "skills", "role", "department", "harness", "model",
    "head", "reach", "avatar", "available", "reason",
}  # fmt: skip
ROOT = Path(__file__).resolve().parents[2]
TEMPLATES = ROOT / "vector_trading" / "services" / "bots" / "templates"


def _ok(out: Out) -> dict[str, Any]:
    assert out.code == 0, out.stderr + out.stdout
    envelope = out.json()
    assert envelope["ok"] is True
    return envelope["data"]


def _err(out: Out) -> dict[str, Any]:
    assert out.code == 1, out.stderr + out.stdout
    envelope = out.json()
    assert envelope["ok"] is False
    return envelope["error"]


def _bot_dirs(home: Path) -> list[str]:
    root = home / "bots"
    return sorted(p.name for p in root.iterdir()) if root.exists() else []


# ----- bots templates -----


def test_templates_list_returns_every_template(pbt: Callable[..., Out]) -> None:
    out = pbt("bots", "templates", "list", "--json")

    data = _ok(out)
    assert out.json()["schema"] == "vt.bots.templates.v1"
    assert [item["id"] for item in data["items"]] == IDS
    assert data["total"] == len(IDS)
    for item in data["items"]:
        assert set(item) == ITEM_KEYS
        assert item["available"] is (item["id"] not in UNAVAILABLE)
    quant = next(item for item in data["items"] if item["id"] == "quant-researcher")
    assert quant == {
        "id": "quant-researcher",
        "version": 1,
        "name": "Quant Researcher",
        "description": "Finds, writes and tunes alphas; explains runs.",
        "skills": ["alpha-ideas", "explain-run"],
        "role": "Quant Researcher",
        "department": "research",
        "harness": "codex",
        "model": "GPT Codex",
        "head": False,
        "reach": ["data", "runs", "backtests", "alphas"],
        "avatar": {"style": 6, "tint": 3},
        "available": True,
        "reason": None,
    }
    trader = next(item for item in data["items"] if item["id"] == "execution-trader")
    assert trader["reason"] == (
        "An agent cannot place or change an order: money paths stay with you."
    )


def test_templates_list_text_is_a_table(pbt: Callable[..., Out]) -> None:
    out = pbt("bots", "templates", "list")

    assert out.code == 0
    assert out.stdout.splitlines()[0].split()[:3] == ["ID", "Name", "Version"]
    assert "quant-researcher" in out.stdout
    assert "alpha-ideas, explain-run" in out.stdout


def test_templates_show_adds_the_three_texts(pbt: Callable[..., Out]) -> None:
    out = pbt("bots", "templates", "show", "quant-researcher", "--json")

    data = _ok(out)
    folder = TEMPLATES / "quant-researcher"
    assert out.json()["schema"] == "vt.bots.templates.show.v1"
    assert data["id"] == "quant-researcher"
    assert data["skills"] == ["alpha-ideas", "explain-run"]
    assert data["agents_md"] == (folder / "AGENTS.md").read_text(encoding="utf-8")
    assert data["soul_md"] == (folder / "SOUL.md").read_text(encoding="utf-8")
    assert data["memory_md"] == "# Memory\n"


def test_templates_show_text_prints_the_files(pbt: Callable[..., Out]) -> None:
    out = pbt("bots", "templates", "show", "paper-trader")

    assert out.code == 0
    assert "--- AGENTS.md ---" in out.stdout
    assert "vth paper status" in out.stdout


def test_an_unknown_template_is_bot_not_found_and_a_bad_id_is_bot_invalid(
    pbt: Callable[..., Out],
) -> None:
    unknown = _err(pbt("bots", "templates", "show", "no-such-template", "--json"))
    assert unknown["code"] == "BOT_NOT_FOUND"
    assert unknown["details"]["template"] == "no-such-template"
    assert _err(pbt("bots", "templates", "show", "..", "--json"))["code"] == "BOT_INVALID"


def test_the_template_commands_read_and_write_nothing_in_the_home(
    home: Path, pbt: Callable[..., Out]
) -> None:
    _ok(pbt("bots", "templates", "list", "--json"))
    _ok(pbt("bots", "templates", "show", "backtester", "--json"))

    assert _bot_dirs(home) == []


# ----- bots create --template -----


def test_create_from_a_template_returns_template_and_writes_the_profile(
    pbt: Callable[..., Out],
) -> None:
    out = pbt("bots", "create", "qr", "--template", "quant-researcher", "--json")

    data = _ok(out)
    assert out.json()["schema"] == "vt.bots.create.v1"
    assert data["id"] == "qr"
    assert data["template"] == "quant-researcher"
    assert data["name"] == "Quant Researcher"
    assert data["description"] == "Finds, writes and tunes alphas; explains runs."
    assert data["platform_access"] == "read"
    assert data["stats"]["skills"] == 2

    shown = _ok(pbt("bots", "templates", "show", "quant-researcher", "--json"))
    profile = _ok(pbt("bots", "profile", "show", "qr", "--json"))
    assert profile["template"] == "quant-researcher"
    assert profile["files"]["AGENTS.md"]["text"] == shown["agents_md"]
    assert profile["files"]["SOUL.md"]["text"] == shown["soul_md"]
    assert profile["files"]["SOUL.md"]["default"] is False
    skills = {skill["name"]: skill for skill in profile["skills"] if skill["source"] == "own"}
    assert sorted(skills) == ["alpha-ideas", "explain-run"]
    assert all(skill["path"].startswith(".agents/skills/") for skill in skills.values())
    assert all(skill["description"] for skill in skills.values())
    assert _ok(pbt("bots", "show", "qr", "--json"))["template"] == "quant-researcher"


@pytest.mark.parametrize("tid", HIREABLE)
def test_every_template_makes_a_bot(pbt: Callable[..., Out], home: Path, tid: str) -> None:
    data = _ok(pbt("bots", "create", "made", "--template", tid, "--json"))

    folder = home / "bots" / "made"
    assert data["template"] == tid
    assert (folder / "AGENTS.md").read_bytes() == (TEMPLATES / tid / "AGENTS.md").read_bytes()
    origin = json.loads((folder / ".vt" / "origin.json").read_text(encoding="utf-8"))
    assert origin == {"schema": "vt.bot_origin.v1", "template": tid, "template_version": 1}


def test_options_win_over_the_manifest_defaults(pbt: Callable[..., Out]) -> None:
    data = _ok(
        pbt(
            "bots",
            "create",
            "desk",
            "--template",
            "risk-officer",
            "--name",
            "Desk",
            "--description",
            "Watches the desk.",
            "--harness",
            "codex",
            "--model",
            "gpt-5",
            "--reasoning",
            "high",
            "--json",
        )
    )

    assert data["name"] == "Desk"
    assert data["description"] == "Watches the desk."
    assert data["harness"]["name"] == "codex"
    assert data["harness"]["model"] == "gpt-5"
    assert data["harness"]["reasoning"] == "high"
    assert data["template"] == "risk-officer"


def test_create_with_an_unknown_template_is_bot_not_found_and_leaves_nothing(
    home: Path, pbt: Callable[..., Out]
) -> None:
    error = _err(pbt("bots", "create", "qr", "--template", "no-such-template", "--json"))

    assert error["code"] == "BOT_NOT_FOUND"
    assert all("qr" not in name for name in _bot_dirs(home))


def test_create_with_a_bad_template_id_or_bot_id_is_bot_invalid(pbt: Callable[..., Out]) -> None:
    assert (
        _err(pbt("bots", "create", "qr", "--template", "../x", "--json"))["code"] == "BOT_INVALID"
    )
    assert (
        _err(pbt("bots", "create", "Bad_Id", "--template", "backtester", "--json"))["code"]
        == "BOT_INVALID"
    )


def test_create_over_an_existing_bot_is_bot_exists_and_keeps_it(pbt: Callable[..., Out]) -> None:
    _ok(pbt("bots", "create", "qr", "--template", "quant-researcher", "--json"))
    _ok(pbt("bots", "skills", "delete", "qr", "alpha-ideas", "--json"))

    error = _err(pbt("bots", "create", "qr", "--template", "backtester", "--json"))

    assert error["code"] == "BOT_EXISTS"
    shown = _ok(pbt("bots", "show", "qr", "--json"))
    assert shown["template"] == "quant-researcher"
    assert shown["stats"]["skills"] == 1


def test_create_past_the_bot_limit_is_bot_limit(
    home: Path, pbt: Callable[..., Out], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(store_module, "MAX_BOTS_BESIDES_FATHER", 1)
    _ok(pbt("bots", "create", "first", "--template", "backtester", "--json"))

    error = _err(pbt("bots", "create", "second", "--template", "backtester", "--json"))

    assert error["code"] == "BOT_LIMIT"
    assert all("second" not in name for name in _bot_dirs(home))


def test_a_create_without_a_template_is_as_before(pbt: Callable[..., Out]) -> None:
    data = _ok(pbt("bots", "create", "plain", "--json"))

    assert data["template"] is None
    assert data["name"] == "Plain"
    assert data["stats"]["skills"] == 0


def test_the_skills_of_a_created_bot_are_its_own_skills(pbt: Callable[..., Out]) -> None:
    _ok(pbt("bots", "create", "dsteward", "--template", "data-steward", "--json"))

    skills = _ok(pbt("bots", "skills", "list", "dsteward", "--json"))["items"]

    assert sorted(s["name"] for s in skills if not s["builtin"]) == [
        "dataset-check",
        "download-data",
    ]
    own = _ok(pbt("bots", "skills", "show", "dsteward", "dataset-check", "--json"))
    assert "vth data anomalies" in own["text"]


# ----- scopes -----


def test_the_chief_may_create_with_a_template_and_read_templates(tmp_path: Path) -> None:
    home, _store, _departments = _setup_org(tmp_path)

    listed = _run_pbt("bots", "templates", "list", "--json", home=home, bot_id="father")
    shown = _run_pbt(
        "bots", "templates", "show", "backtester", "--json", home=home, bot_id="father"
    )
    made = _run_pbt(
        "bots", "create", "fresh", "--template", "backtester", "--json", home=home, bot_id="father"
    )

    for result in (listed, shown, made):
        assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(made.stdout)["data"]["template"] == "backtester"
    assert (home / "bots" / "fresh" / ".vt" / "origin.json").is_file()


def test_the_chief_keeps_its_forbidden_create_options_with_a_template(tmp_path: Path) -> None:
    home, _store, _departments = _setup_org(tmp_path)

    for option in (("--arg", "--x"), ("--platform-access", "none")):
        result = _run_pbt(
            "bots", "create", "fresh", "--template", "backtester", *option, "--json",
            home=home, bot_id="father",
        )  # fmt: skip
        assert _error(result)["code"] == "BOT_FORBIDDEN", option
    assert not (home / "bots" / "fresh").exists()


def test_a_head_creates_with_a_template_in_its_own_department_only(tmp_path: Path) -> None:
    home, _store, _departments = _setup_org(tmp_path)

    own = _run_pbt(
        "bots", "create", "scout-two", "--template", "data-steward", "--department", "research",
        "--json", home=home, bot_id="lead",
    )  # fmt: skip
    other = _run_pbt(
        "bots", "create", "scout-three", "--template", "data-steward", "--department", "ops",
        "--json", home=home, bot_id="lead",
    )  # fmt: skip

    assert own.returncode == 0, own.stdout + own.stderr
    assert json.loads(own.stdout)["data"]["template"] == "data-steward"
    assert _error(other)["code"] == "BOT_FORBIDDEN"
    assert not (home / "bots" / "scout-three").exists()
    for argv in (("bots", "templates", "list"), ("bots", "templates", "show", "backtester")):
        result = _run_pbt(*argv, "--json", home=home, bot_id="lead")
        assert result.returncode == 0, result.stdout + result.stderr


def test_a_worker_reads_templates_even_without_platform_access_but_cannot_create(
    tmp_path: Path,
) -> None:
    home, store, _departments = _setup_org(tmp_path)
    store.edit("scout", platform_access="none")

    for argv in (("bots", "templates", "list"), ("bots", "templates", "show", "risk-officer")):
        result = _run_pbt(*argv, "--json", home=home, bot_id="scout")
        assert result.returncode == 0, result.stdout + result.stderr
    refused = _run_pbt(
        "bots", "create", "fresh", "--template", "backtester", "--json", home=home, bot_id="scout"
    )
    assert _error(refused)["code"] == "BOT_FORBIDDEN"
    assert not (home / "bots" / "fresh").exists()


# ----- the gateway, the phone and the desktop -----


@pytest.fixture
def client(home: Path) -> Iterator[TestClient]:
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    with TestClient(create_app(settings, web_dist=home / "none")) as c:
        yield c


def test_the_local_gateway_lists_shows_and_creates_from_a_template(client: TestClient) -> None:
    listed = client.post("/api/v1/cli", json={"argv": ["bots", "templates", "list"]}).json()
    assert [item["id"] for item in listed["data"]["items"]] == IDS

    shown = client.post(
        "/api/v1/cli", json={"argv": ["bots", "templates", "show", "quant-researcher"]}
    ).json()
    assert shown["data"]["skills"] == ["alpha-ideas", "explain-run"]

    made = client.post(
        "/api/v1/cli",
        json={"argv": ["bots", "create", "qr-web", "--template", "quant-researcher"]},
    ).json()
    assert made["ok"] is True
    assert made["data"]["template"] == "quant-researcher"


def test_a_phone_token_lists_templates_and_never_names_an_id_or_reads_one(
    home: Path, pbt: Callable[..., Out]
) -> None:
    pbt("bots", "list", "--json")
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    remote_app = create_app(settings, remote=RemoteConfig(name="pc", host="127.0.0.1", port=8765))
    with TestClient(remote_app) as client:
        state: RemoteState = remote_app.state.remote
        code = state.store.create_code(ttl_seconds=300)
        paired = client.post(
            "/api/v1/remote/pair",
            json={"code": code.code, "device_name": "Phone", "platform": "ios"},
        )
        assert paired.status_code == 200
        headers = {"Authorization": f"Bearer {paired.json()['token']}"}

        for argv, reason in (
            (["bots", "create", "qr"], "positional"),
            (["bots", "create", "qr", "--template", "quant-researcher"], "positional"),
            (["bots", "templates", "show", "quant-researcher"], "command"),
        ):
            res = client.post("/api/v1/cli", headers=headers, json={"argv": argv})
            assert res.status_code == 403, argv
            error = res.json()["error"]
            assert error["kind"] == "FORBIDDEN_COMMAND", argv
            assert error["details"]["reason"] == reason, argv

        templates = {"argv": ["bots", "templates", "list"]}
        assert client.post("/api/v1/cli", headers=headers, json=templates).json()["ok"] is True
        # the phone still reads what it read before
        listed = client.post("/api/v1/cli", headers=headers, json={"argv": ["bots", "list"]})
        assert listed.status_code == 200
    assert not (home / "bots" / "qr").exists()


def test_the_desktop_allow_list_has_the_template_commands() -> None:
    rows = json.loads((ROOT / "apps/desktop/src-tauri/allowlist.json").read_text())
    names = {row["name"] for row in rows}

    assert {"bots templates list", "bots templates show", "bots create"} <= names


# ----- roles that cannot be hired and the mark of a hired role (UX11-13) -----


@pytest.mark.parametrize("tid", UNAVAILABLE)
def test_a_role_that_is_not_available_is_refused_and_leaves_nothing(
    pbt: Callable[..., Out], home: Path, tid: str
) -> None:
    before = _bot_dirs(home)

    error = _err(pbt("bots", "create", "x", "--template", tid, "--json"))

    assert error["code"] == "BOT_INVALID"
    assert error["details"]["reason"] == "unavailable"
    assert _bot_dirs(home) == before


def test_a_hired_role_starts_with_the_mark_of_its_template(pbt: Callable[..., Out]) -> None:
    _ok(pbt("bots", "create", "boss", "--template", "cio", "--json"))

    mark = _ok(pbt("bots", "avatar", "boss", "--json"))

    assert (mark["style"], mark["tint"], mark["picture"]) == (2, 0, None)


def test_templates_show_and_the_table_carry_the_role_fields(pbt: Callable[..., Out]) -> None:
    shown = pbt("bots", "templates", "show", "compliance")
    assert shown.code == 0
    assert "available" in shown.stdout and "no restricted lists" in shown.stdout
    header = pbt("bots", "templates", "list").stdout.splitlines()[0]
    assert "Department" in header and "Available" in header
