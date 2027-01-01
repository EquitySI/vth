"""``bots shared-skills list|show|set|delete`` and the copy in a bot's turn (Spec 39 section 7)."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from tests.cli.conftest import Out
from tests.cli.test_chat_bots import _make_fake_claude
from tests.cli.test_harness_program_caller import seed_harness
from tests.cli.test_head_guard import _error, _run_pbt, _setup_org
from tests.python.fake_harness_plugin import made_harnesses
from vector_trading.cli.main import app
from vector_trading.server.app import create_app
from vector_trading.server.remote import RemoteConfig, RemoteState
from vector_trading.services.settings import load_settings

__all__ = ["made_harnesses"]
pytestmark = pytest.mark.usefixtures("made_harnesses")

ROOT = Path(__file__).resolve().parents[2]
COMMANDS = ("list", "show", "set", "delete")


@pytest.fixture
def pbt(home: Path) -> Callable[..., Out]:
    """``vth`` in process; ``--home`` goes before a ``--`` so the prompt text stays a positional."""
    runner = CliRunner()

    def run(*args: str, input: str | None = None) -> Out:
        argv = list(args)
        if "--" in argv:
            idx = argv.index("--")
            argv = [*argv[:idx], "--home", str(home), *argv[idx:]]
        else:
            argv = [*argv, "--home", str(home)]
        result = runner.invoke(app, argv, input=input)
        return Out(result.exit_code, result.stdout, result.stderr)

    return run


def _skill(name: str = "risk-rules", description: str = "Check the risk limits.") -> str:
    return f"---\nname: {name}\ndescription: {description}\n---\n\n# Rules\nKeep drawdown low.\n"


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


def _set(pbt: Callable[..., Out], name: str = "risk-rules", text: str | None = None) -> Out:
    return pbt("bots", "shared-skills", "set", name, "-", "--json", input=text or _skill(name))


# ----- the four commands -----


def test_set_then_list_show_delete(pbt: Callable[..., Out], home: Path) -> None:
    created = pbt("bots", "shared-skills", "set", "risk-rules", "-", "--json", input=_skill())

    data = _ok(created)
    assert created.json()["schema"] == "vt.bots.shared_skills.set.v1"
    assert data["created"] is True
    assert data["path"] == ".shared/skills/risk-rules/SKILL.md"
    assert (
        home / "bots" / ".shared" / "skills" / "risk-rules" / "SKILL.md"
    ).read_text() == _skill()

    listed = pbt("bots", "shared-skills", "list", "--json")
    assert listed.json()["schema"] == "vt.bots.shared_skills.list.v1"
    items = _ok(listed)["items"]
    assert [(i["name"], i["description"], i["source"], i["valid"]) for i in items] == [
        ("risk-rules", "Check the risk limits.", "shared", True)
    ]

    shown = pbt("bots", "shared-skills", "show", "risk-rules", "--json")
    assert shown.json()["schema"] == "vt.bots.shared_skills.show.v1"
    assert _ok(shown)["text"] == _skill()
    assert pbt("bots", "shared-skills", "show", "risk-rules").stdout == _skill()

    deleted = pbt("bots", "shared-skills", "delete", "risk-rules", "--json")
    assert deleted.json()["schema"] == "vt.bots.shared_skills.delete.v1"
    assert _ok(deleted) == {"name": "risk-rules", "deleted": True}
    assert _ok(pbt("bots", "shared-skills", "list", "--json"))["items"] == []


def test_the_text_forms(pbt: Callable[..., Out]) -> None:
    saved = pbt("bots", "shared-skills", "set", "risk-rules", "-", input=_skill())
    assert saved.code == 0
    assert "Saved shared skill risk-rules" in saved.stdout

    listed = pbt("bots", "shared-skills", "list")
    assert listed.stdout.splitlines()[0].split() == ["Name", "Description", "Bytes", "Valid"]
    assert "risk-rules" in listed.stdout

    deleted = pbt("bots", "shared-skills", "delete", "risk-rules")
    assert "Deleted shared skill risk-rules" in deleted.stdout


def test_a_stale_if_match_is_bot_conflict(pbt: Callable[..., Out]) -> None:
    first = _ok(_set(pbt))
    _ok(
        pbt(
            "bots",
            "shared-skills",
            "set",
            "risk-rules",
            "-",
            "--json",
            "--if-match",
            first["sha256"],
            input=_skill(description="Second."),
        )
    )

    stale = pbt(
        "bots", "shared-skills", "set", "risk-rules", "-", "--json",
        "--if-match", first["sha256"], input=_skill(description="Third."),
    )  # fmt: skip

    error = _err(stale)
    assert error["code"] == "BOT_CONFLICT"
    shown = _ok(pbt("bots", "shared-skills", "show", "risk-rules", "--json"))
    assert shown["description"] == "Second."
    assert error["details"]["current"] == shown["sha256"]


def test_errors_use_the_existing_codes(pbt: Callable[..., Out]) -> None:
    assert _err(pbt("bots", "shared-skills", "show", "nope", "--json"))["code"] == "BOT_INVALID"
    assert _err(pbt("bots", "shared-skills", "delete", "nope", "--json"))["code"] == "BOT_INVALID"
    assert _err(pbt("bots", "shared-skills", "show", "Bad_Name", "--json"))["code"] == "BOT_INVALID"
    mismatch = _err(_set(pbt, "risk-rules", _skill("other")))
    assert mismatch["code"] == "BOT_INVALID"
    big = _skill() + "x" * (64 * 1024)
    assert _err(_set(pbt, "risk-rules", big))["code"] == "BOT_INVALID"
    not_stdin = pbt("bots", "shared-skills", "set", "risk-rules", "text", "--json")
    assert _err(not_stdin)["code"] == "BOT_INVALID"
    assert _ok(pbt("bots", "shared-skills", "list", "--json"))["items"] == []


def test_the_fifty_first_shared_skill_is_bot_limit(pbt: Callable[..., Out]) -> None:
    for number in range(50):
        _ok(_set(pbt, f"skill-{number}"))

    error = _err(_set(pbt, "one-more"))

    assert error["code"] == "BOT_LIMIT"
    assert len(_ok(pbt("bots", "shared-skills", "list", "--json"))["items"]) == 50


def test_a_link_at_shared_is_bot_forbidden(
    pbt: Callable[..., Out], home: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    outside = tmp_path_factory.mktemp("outside")
    _ok(pbt("bots", "list", "--json"))
    (home / "bots" / ".shared").symlink_to(outside, target_is_directory=True)

    for argv in (("list",), ("show", "risk-rules"), ("delete", "risk-rules")):
        assert _err(pbt("bots", "shared-skills", *argv, "--json"))["code"] == "BOT_FORBIDDEN"
    assert _err(_set(pbt, "risk-rules"))["code"] == "BOT_FORBIDDEN"
    assert list(outside.iterdir()) == []


# ----- a bot's turn -----


@pytest.fixture
def fake(home: Path, pbt: Callable[..., Out]) -> Path:
    record = home / "claude_record.json"
    seed_harness(home, "claude", _make_fake_claude(home, record), model="haiku", enabled=True,
                 extra_args=[])  # fmt: skip
    _ok(
        pbt(
            "bots",
            "create",
            "desk",
            "--name",
            "Desk",
            "--harness",
            "claude",
            "--model",
            "haiku",
            "--json",
        )
    )
    return record


def _turn(pbt: Callable[..., Out], record: Path) -> str:
    out = pbt("chat", "send", "--json", "--new", "--bot", "desk", "--", "new", "hello")
    assert out.code == 0, out.stderr + out.stdout
    return str(json.loads(record.read_text(encoding="utf-8"))["claude_md_text"])


def test_a_shared_skill_reaches_the_bot_in_its_next_turn(
    pbt: Callable[..., Out], home: Path, fake: Path
) -> None:
    _ok(_set(pbt))

    seen = _turn(pbt, fake)

    copy = home / "bots" / "desk" / ".vt" / "skills" / "risk-rules" / "SKILL.md"
    assert copy.read_text(encoding="utf-8") == _skill()
    assert "- risk-rules: Check the risk limits. (.vt/skills/risk-rules/SKILL.md, shared)" in seen
    claude_md = (home / "bots" / "desk" / "CLAUDE.md").read_text(encoding="utf-8")
    assert "(.vt/skills/risk-rules/SKILL.md, shared)" in claude_md
    listed = _ok(pbt("bots", "skills", "list", "desk", "--json"))["items"]
    item = next(i for i in listed if i["name"] == "risk-rules")
    assert (item["source"], item["path"], item["builtin"]) == (
        "shared",
        ".vt/skills/risk-rules/SKILL.md",
        False,
    )


def test_a_change_and_a_delete_reach_the_next_turn(
    pbt: Callable[..., Out], home: Path, fake: Path
) -> None:
    _ok(_set(pbt))
    _turn(pbt, fake)
    copy = home / "bots" / "desk" / ".vt" / "skills" / "risk-rules"

    _ok(_set(pbt, "risk-rules", _skill(description="A new line.")))
    seen = _turn(pbt, fake)
    assert "- risk-rules: A new line. (" in seen
    assert "A new line." in (copy / "SKILL.md").read_text(encoding="utf-8")

    _ok(pbt("bots", "shared-skills", "delete", "risk-rules", "--json"))
    seen = _turn(pbt, fake)
    assert not copy.exists()
    assert "risk-rules" not in seen


def test_an_own_skill_with_the_same_name_hides_the_shared_one(
    pbt: Callable[..., Out], home: Path, fake: Path
) -> None:
    _ok(_set(pbt))
    _ok(
        pbt(
            "bots",
            "skills",
            "set",
            "desk",
            "risk-rules",
            "-",
            "--json",
            input=_skill(description="My own rules."),
        )
    )

    seen = _turn(pbt, fake)

    assert "- risk-rules: My own rules. (.agents/skills/risk-rules/SKILL.md)" in seen
    assert "risk-rules/SKILL.md, shared" not in seen
    assert not (home / "bots" / "desk" / ".vt" / "skills" / "risk-rules").exists()
    item = next(
        i
        for i in _ok(pbt("bots", "skills", "list", "desk", "--json"))["items"]
        if i["name"] == "risk-rules"
    )
    assert item["source"] == "own"

    _ok(pbt("bots", "skills", "delete", "desk", "risk-rules", "--json"))
    seen = _turn(pbt, fake)
    assert "(.vt/skills/risk-rules/SKILL.md, shared)" in seen
    assert (home / "bots" / "desk" / ".vt" / "skills" / "risk-rules" / "SKILL.md").is_file()


# ----- scopes -----


def test_a_head_and_a_worker_list_and_show_but_cannot_set_or_delete(tmp_path: Path) -> None:
    home, _store, _departments = _setup_org(tmp_path)
    _ok_run = _run_pbt(
        "bots", "shared-skills", "set", "risk-rules", "-", "--json",
        home=home, stdin=_skill(),
    )  # fmt: skip
    assert _ok_run.returncode == 0, _ok_run.stdout + _ok_run.stderr

    for bot_id in ("lead", "scout"):
        for argv in (("list",), ("show", "risk-rules")):
            result = _run_pbt("bots", "shared-skills", *argv, "--json", home=home, bot_id=bot_id)
            assert result.returncode == 0, (bot_id, argv, result.stdout + result.stderr)
        listed = _run_pbt("bots", "shared-skills", "list", "--json", home=home, bot_id=bot_id)
        assert [i["name"] for i in json.loads(listed.stdout)["data"]["items"]] == ["risk-rules"]
        setting = _run_pbt(
            "bots", "shared-skills", "set", "other", "-", "--json",
            home=home, bot_id=bot_id, stdin=_skill("other"),
        )  # fmt: skip
        assert _error(setting)["code"] == "BOT_FORBIDDEN"
        deleting = _run_pbt(
            "bots", "shared-skills", "delete", "risk-rules", "--json", home=home, bot_id=bot_id
        )
        assert _error(deleting)["code"] == "BOT_FORBIDDEN"
    assert (home / "bots" / ".shared" / "skills" / "risk-rules" / "SKILL.md").is_file()
    assert not (home / "bots" / ".shared" / "skills" / "other").exists()


def test_a_worker_without_platform_access_still_reads_the_shared_skills(tmp_path: Path) -> None:
    home, store, _departments = _setup_org(tmp_path)
    store.edit("scout", platform_access="none")
    _run_pbt(
        "bots", "shared-skills", "set", "risk-rules", "-", home=home, stdin=_skill(),
    )  # fmt: skip

    result = _run_pbt("bots", "shared-skills", "list", "--json", home=home, bot_id="scout")

    assert result.returncode == 0, result.stdout + result.stderr


def test_the_chief_reads_and_needs_a_confirm_to_set_or_delete(tmp_path: Path) -> None:
    home, _store, _departments = _setup_org(tmp_path)
    saved = _run_pbt(
        "bots", "shared-skills", "set", "kept", "-", "--json", home=home, stdin=_skill("kept")
    )
    assert saved.returncode == 0, saved.stdout + saved.stderr

    for argv in (("list",), ("show", "kept")):
        result = _run_pbt("bots", "shared-skills", *argv, "--json", home=home, bot_id="father")
        assert result.returncode == 0, result.stdout + result.stderr
    setting = _run_pbt(
        "bots", "shared-skills", "set", "risk-rules", "-", "--json",
        home=home, bot_id="father", stdin=_skill(),
    )  # fmt: skip
    deleting = _run_pbt(
        "bots", "shared-skills", "delete", "kept", "--json", home=home, bot_id="father"
    )

    for result, command in (
        (setting, "bots shared-skills set"),
        (deleting, "bots shared-skills delete"),
    ):
        error = _error(result)
        assert error["code"] == "BOT_CONFIRM_REQUIRED"
        assert error["details"] == {"command": command, "reason": "confirm"}
    assert not (home / "bots" / ".shared" / "skills" / "risk-rules").exists()
    assert (home / "bots" / ".shared" / "skills" / "kept" / "SKILL.md").is_file()


# ----- the gateway, the phone and the desktop -----


@pytest.fixture
def client(home: Path) -> Iterator[TestClient]:
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    with TestClient(create_app(settings, web_dist=home / "none")) as c:
        yield c


def test_the_local_gateway_runs_all_four(client: TestClient) -> None:
    saved = client.post(
        "/api/v1/cli",
        json={"argv": ["bots", "shared-skills", "set", "risk-rules", "-"], "stdin": _skill()},
    ).json()
    assert saved["ok"] is True
    listed = client.post("/api/v1/cli", json={"argv": ["bots", "shared-skills", "list"]}).json()
    assert [i["name"] for i in listed["data"]["items"]] == ["risk-rules"]
    shown = client.post(
        "/api/v1/cli", json={"argv": ["bots", "shared-skills", "show", "risk-rules"]}
    ).json()
    assert shown["data"]["text"] == _skill()
    deleted = client.post(
        "/api/v1/cli", json={"argv": ["bots", "shared-skills", "delete", "risk-rules"]}
    ).json()
    assert deleted["data"]["deleted"] is True


def test_a_phone_token_gets_403_for_every_shared_skills_command(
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

        for argv in (
            ["bots", "shared-skills", "list"],
            ["bots", "shared-skills", "show", "risk-rules"],
            ["bots", "shared-skills", "set", "risk-rules", "-"],
            ["bots", "shared-skills", "delete", "risk-rules"],
        ):
            res = client.post("/api/v1/cli", headers=headers, json={"argv": argv})
            assert res.status_code == 403, argv
            error = res.json()["error"]
            assert error["kind"] == "FORBIDDEN_COMMAND", argv
            assert error["details"]["reason"] == "command", argv

        listed = client.post("/api/v1/cli", headers=headers, json={"argv": ["bots", "list"]})
        assert listed.status_code == 200
    assert not (home / "bots" / ".shared" / "skills").exists()


def test_the_desktop_allow_list_has_the_four_commands() -> None:
    rows = json.loads((ROOT / "apps/desktop/src-tauri/allowlist.json").read_text())
    names = {row["name"] for row in rows}

    assert {f"bots shared-skills {name}" for name in COMMANDS} <= names
