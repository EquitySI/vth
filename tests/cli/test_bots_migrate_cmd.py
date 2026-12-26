"""``bots migrate`` with ``--dry-run`` and ``--rollback`` (Spec 39 section 5.3 and 5.4)."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.cli.conftest import Out
from tests.cli.test_bots_layout_cmd import OLD_AGENT, _write_v1_home
from vector_trading.server.app import create_app
from vector_trading.server.remote import RemoteConfig, RemoteState
from vector_trading.services.bots import _lock, layout
from vector_trading.services.bots.defaults import DEFAULT_SOUL_MD, FATHER_AGENT_MD_V1
from vector_trading.services.settings import load_settings

STEPS = ["agent", "soul", "memory", "skills", "copies"]


def _tree_hash(root: Path) -> str:
    """One digest of every entry below ``root``: the type, the name and the bytes of each."""
    digest = hashlib.sha256()
    for current, directories, names in os.walk(root, followlinks=False):
        for name in sorted([*directories, *names]):
            path = Path(current) / name
            rel = path.relative_to(root).as_posix()
            if name == ".lock":
                continue
            if path.is_symlink():
                digest.update(f"{rel}\0link\0{os.readlink(path)}".encode())
            elif path.is_dir():
                digest.update(f"{rel}\0dir".encode())
            else:
                digest.update(f"{rel}\0file\0".encode() + path.read_bytes())
    return digest.hexdigest()


def _data(out: Out) -> dict[str, Any]:
    assert out.code == 0, out.stderr + out.stdout
    envelope = out.json()
    assert envelope["ok"] is True
    assert envelope["schema"] == "vt.bots.migrate.v1"
    return envelope["data"]


def _error(out: Out) -> dict[str, Any]:
    assert out.code == 1, out.stderr + out.stdout
    return out.json()["error"]


@pytest.fixture
def v1(home: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The bots root of the test home, in layout 1."""
    source = tmp_path_factory.mktemp("v1-source")
    _write_v1_home(source)
    shutil.copytree(source / "bots", home / "bots")
    return home / "bots"


def _steps(data: dict[str, Any], bot_id: str) -> dict[str, dict[str, str]]:
    bot = next(item for item in data["bots"] if item["id"] == bot_id)
    assert [step["step"] for step in bot["steps"]] == STEPS
    return {step["step"]: step for step in bot["steps"]}


# ----- the dry run, the run and the rollback -----


def test_dry_run_lists_the_steps_of_a_v1_home_and_changes_nothing(
    pbt: Callable[..., Out], v1: Path, home: Path
) -> None:
    before = _tree_hash(v1)

    out = pbt("bots", "migrate", "--dry-run", "--json")
    data = _data(out)

    assert _tree_hash(v1) == before
    assert not (v1 / ".layout").exists()
    assert not (v1 / "audit.log").exists()
    assert set(data) == {"from", "to", "dry_run", "bots", "conflicts"}
    assert (data["from"], data["to"], data["dry_run"]) == (1, 2, True)
    assert [bot["id"] for bot in data["bots"]] == ["father", "analyst"]
    analyst = _steps(data, "analyst")
    assert {name: step["status"] for name, step in analyst.items()} == {
        "agent": "done",
        "soul": "done",
        "memory": "done",
        "skills": "done",
        "copies": "skipped",
    }
    assert all(set(step) == {"step", "status", "detail"} for step in analyst.values())
    assert data["conflicts"] == 0


def test_the_run_does_what_the_dry_run_listed_then_rollback_goes_back(
    pbt: Callable[..., Out], v1: Path, home: Path
) -> None:
    planned = _data(pbt("bots", "migrate", "--dry-run", "--json"))

    done = _data(pbt("bots", "migrate", "--json"))

    assert (done["from"], done["to"], done["dry_run"]) == (1, 2, False)
    assert done["bots"] == planned["bots"]
    assert done["conflicts"] == planned["conflicts"]
    assert (v1 / ".layout").read_bytes() == b"2\n"
    analyst = v1 / "analyst"
    assert (analyst / "AGENTS.md").read_text(encoding="utf-8") == OLD_AGENT
    assert (analyst / "SOUL.md").read_text(encoding="utf-8") == DEFAULT_SOUL_MD
    assert (analyst / "MEMORY.md").is_file()
    assert (analyst / ".agents" / "skills" / "alpha" / "SKILL.md").is_file()
    assert not (analyst / "AGENT.md").exists()
    lines = [json.loads(x) for x in (v1 / "audit.log").read_text(encoding="utf-8").splitlines()]
    assert [line["command"].split(" ")[0] for line in lines] == ["bot.migrate"] * 2
    assert {line["target"] for line in lines} == {"father", "analyst"}

    # a second run lists only skipped steps and changes nothing
    after = _tree_hash(v1)
    again = _data(pbt("bots", "migrate", "--json"))
    assert _tree_hash(v1) == after
    assert {step["status"] for bot in again["bots"] for step in bot["steps"]} == {"skipped"}

    before_rollback = _tree_hash(v1)
    preview = _data(pbt("bots", "migrate", "--rollback", "--dry-run", "--json"))
    assert _tree_hash(v1) == before_rollback
    assert (preview["from"], preview["to"], preview["dry_run"]) == (2, 1, True)

    back = _data(pbt("bots", "migrate", "--rollback", "--json"))

    assert (back["from"], back["to"], back["dry_run"]) == (2, 1, False)
    assert back["bots"] == preview["bots"]
    assert (v1 / ".layout").read_bytes() == b"1\n"
    assert (analyst / "AGENT.md").read_text(encoding="utf-8") == OLD_AGENT
    father = v1 / "father" / "AGENT.md"
    assert father.read_text(encoding="utf-8") == FATHER_AGENT_MD_V1
    assert (analyst / "memory" / "MEMORY.md").is_file()
    assert (analyst / "skills" / "weekly-report" / "SKILL.md").is_file()
    assert not (analyst / "AGENTS.md").exists()
    assert (analyst / ".vt" / "migrated-v2" / "AGENTS.md").is_file()

    # a second rollback does nothing; running vth again migrates again
    settled = _tree_hash(v1)
    nothing = _data(pbt("bots", "migrate", "--rollback", "--json"))
    assert (nothing["from"], nothing["to"], nothing["bots"]) == (1, 1, [])
    assert _tree_hash(v1) == settled
    assert pbt("bots", "list", "--json").code == 0
    assert (v1 / ".layout").read_bytes() == b"2\n"
    assert (analyst / "AGENTS.md").read_text(encoding="utf-8").startswith(OLD_AGENT)


def test_a_command_other_than_migrate_never_runs_in_the_dry_run(
    pbt: Callable[..., Out], v1: Path, home: Path
) -> None:
    """``bots migrate`` does not build the store, so the automatic migration cannot run first."""
    before = _tree_hash(v1)

    for argv in (("--dry-run",), ("--rollback", "--dry-run")):
        assert pbt("bots", "migrate", *argv, "--json").code == 0
        assert _tree_hash(v1) == before


def test_dry_run_in_text_mode_is_a_table_of_steps(pbt: Callable[..., Out], v1: Path) -> None:
    out = pbt("bots", "migrate", "--dry-run")

    assert out.code == 0, out.stderr
    assert not out.stdout.lstrip().startswith("{")
    assert "dry_run" in out.stdout
    for word in ("Bot", "Step", "Status", "Detail", "analyst", "memory", "skills", "done"):
        assert word in out.stdout


def test_a_conflict_is_listed_and_counted_but_is_not_a_failure(
    pbt: Callable[..., Out], v1: Path
) -> None:
    (v1 / "analyst" / "AGENTS.md").write_text("# by hand\n", encoding="utf-8")

    planned = _data(pbt("bots", "migrate", "--dry-run", "--json"))
    done = _data(pbt("bots", "migrate", "--json"))

    assert planned["conflicts"] == done["conflicts"] == 1
    assert _steps(done, "analyst")["agent"]["status"] == "conflict"
    assert (v1 / ".layout").read_bytes() == b"2\n"


def test_a_rollback_conflict_leaves_the_bot_and_the_others_go_back(
    pbt: Callable[..., Out], v1: Path
) -> None:
    (v1 / "analyst" / "AGENT.md").write_bytes(b"x" * 65536)
    _data(pbt("bots", "migrate", "--json"))
    (v1 / "analyst" / "SOUL.md").write_text("# Soul\n\nMore.\n", encoding="utf-8")
    left = {p.relative_to(v1).as_posix() for p in (v1 / "analyst").rglob("*")}

    data = _data(pbt("bots", "migrate", "--rollback", "--json"))

    assert data["conflicts"] == 1
    analyst = _steps(data, "analyst")
    assert analyst["agent"]["status"] == "conflict"
    assert {step["status"] for name, step in analyst.items() if name != "agent"} == {"skipped"}
    assert {p.relative_to(v1).as_posix() for p in (v1 / "analyst").rglob("*")} == left
    assert (v1 / "father" / "AGENT.md").is_file()
    assert (v1 / ".layout").read_bytes() == b"1\n"


def test_a_failing_bot_is_a_warning_and_exit_code_1_and_layout_stays(
    pbt: Callable[..., Out], v1: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = layout._STEPS["memory"]

    def failing(ctx: Any) -> Any:
        if ctx.bot_id == "analyst":
            raise OSError("disk full")
        return real(ctx)

    monkeypatch.setitem(layout._STEPS, "memory", failing)

    out = pbt("bots", "migrate", "--json")

    assert out.code == 1, out.stderr
    envelope = out.json()
    assert envelope["ok"] is True
    assert envelope["warnings"] == ["bot 'analyst' failed: disk full"]
    assert envelope["data"]["to"] == 1
    assert [bot["id"] for bot in envelope["data"]["bots"]] == ["father"]
    assert not (v1 / ".layout").exists()
    assert (v1 / "father" / "AGENTS.md").is_file()

    monkeypatch.setitem(layout._STEPS, "memory", real)
    assert _data(pbt("bots", "migrate", "--json"))["to"] == 2
    assert (v1 / ".layout").read_bytes() == b"2\n"


def test_migrate_does_not_need_a_father_and_an_empty_home_is_an_empty_report(
    pbt: Callable[..., Out], home: Path
) -> None:
    data = _data(pbt("bots", "migrate", "--dry-run", "--json"))
    assert (data["from"], data["to"], data["bots"]) == (1, 1, [])
    assert not (home / "bots").exists()
    again = _data(pbt("bots", "migrate", "--rollback", "--json"))
    assert again["bots"] == []


# ----- the lock -----


def test_bot_busy_when_the_lock_is_held_by_another_process(
    pbt: Callable[..., Out], v1: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    held = threading.Event()
    release = threading.Event()

    def hold() -> None:
        with _lock.bots_lock(v1):
            held.set()
            release.wait(10)

    monkeypatch.setattr(layout, "bots_lock", lambda root: _lock.bots_lock(root, timeout=0.2))
    thread = threading.Thread(target=hold)
    thread.start()
    try:
        assert held.wait(5)
        before = _tree_hash(v1)
        for argv in (
            ("bots", "migrate", "--json"),
            ("bots", "migrate", "--dry-run", "--json"),
            ("bots", "migrate", "--rollback", "--json"),
        ):
            error = _error(pbt(*argv))
            assert error["code"] == "BOT_BUSY", argv
        assert _tree_hash(v1) == before
    finally:
        release.set()
        thread.join(5)

    assert _data(pbt("bots", "migrate", "--json"))["to"] == 2


# ----- the gateway, the phone and the desktop -----


@pytest.fixture
def client(home: Path) -> Iterator[TestClient]:
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    with TestClient(create_app(settings, web_dist=home / "none")) as c:
        yield c


def test_the_gateway_refuses_bots_migrate_and_does_not_list_it(
    client: TestClient, v1: Path, home: Path
) -> None:
    before = _tree_hash(v1)

    for argv in (
        ["bots", "migrate"],
        ["bots", "migrate", "--dry-run"],
        ["bots", "migrate", "--rollback"],
        ["bots", "migrate", "--rollback", "--dry-run"],
    ):
        out = client.post("/api/v1/cli", json={"argv": argv}).json()
        assert out["ok"] is False, argv
        assert out["error"]["code"] == "USAGE", argv
        assert "not available through the gateway" in out["error"]["message"]
        stream = client.post("/api/v1/cli/stream", json={"argv": argv})
        events = [json.loads(line) for line in stream.text.splitlines() if line]
        assert events[-1]["ok"] is False, argv
        assert events[-1]["error"]["code"] == "USAGE", argv

    assert _tree_hash(v1) == before
    names = {row["name"] for row in client.get("/api/v1/cli/commands").json()}
    assert "bots migrate" not in names
    assert {"bots soul show", "bots soul set", "bots soul reset", "bots profile show"} <= names


def test_the_desktop_allow_list_has_the_profile_commands_and_not_migrate() -> None:
    root = Path(__file__).resolve().parents[2]
    rows = json.loads((root / "apps/desktop/src-tauri/allowlist.json").read_text())
    names = {row["name"] for row in rows}

    assert {"bots soul show", "bots soul set", "bots soul reset", "bots profile show"} <= names
    assert "bots migrate" not in names


def test_a_phone_token_reads_a_soul_and_is_refused_for_migrate_reset_and_profile(
    home: Path, v1: Path, pbt: Callable[..., Out]
) -> None:
    pbt("bots", "list", "--json")
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    remote_app = create_app(settings, remote=RemoteConfig(name="pc", host="127.0.0.1", port=8765))
    before = _tree_hash(v1)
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
            ["bots", "migrate"],
            ["bots", "migrate", "--dry-run"],
            ["bots", "migrate", "--rollback"],
            ["bots", "soul", "reset", "analyst"],
            ["bots", "profile", "show", "analyst"],
        ):
            res = client.post("/api/v1/cli", headers=headers, json={"argv": argv})
            assert res.status_code == 403, argv
            error = res.json()["error"]
            assert error["kind"] == "FORBIDDEN_COMMAND", argv
            assert error["details"]["reason"] == "command", argv

        # it reads a soul, and a write that brings no text is refused (Spec 30 section 3.9)
        show = {"argv": ["bots", "soul", "show", "analyst"]}
        assert client.post("/api/v1/cli", headers=headers, json=show).status_code == 200
        write = {"argv": ["bots", "soul", "set", "analyst", "-"]}
        res = client.post("/api/v1/cli", headers=headers, json=write)
        assert (res.status_code, res.json()["error"]["details"]["reason"]) == (403, "stdin")

        # the phone still reads what it read before
        listed = client.post(
            "/api/v1/cli", headers=headers, json={"argv": ["bots", "show", "analyst"]}
        )
        assert listed.status_code == 200
    assert _tree_hash(v1) == before


def test_a_local_gateway_runs_the_soul_and_profile_commands(client: TestClient, v1: Path) -> None:
    client.post("/api/v1/cli", json={"argv": ["bots", "list"]})

    saved = client.post(
        "/api/v1/cli", json={"argv": ["bots", "soul", "set", "analyst", "-"], "stdin": "Dry.\n"}
    ).json()
    assert saved["ok"] is True
    assert saved["schema"] == "vt.bots.soul.v1"
    profile = client.post(
        "/api/v1/cli", json={"argv": ["bots", "profile", "show", "analyst"]}
    ).json()
    assert profile["ok"] is True
    assert profile["data"]["files"]["SOUL.md"]["text"] == "Dry.\n"
