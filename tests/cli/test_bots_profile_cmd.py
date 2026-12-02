"""``bots soul show|set|reset`` and ``bots profile show`` (Spec 39 section 5.1 and 5.2)."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from tests.cli.conftest import Out
from tests.cli.test_head_guard import _error, _run_pbt, _setup_org
from vector_trading.services.bots.defaults import CHIEF_SOUL_MD, DEFAULT_SOUL_MD

SOUL_KEYS = {"bot", "file", "text", "bytes", "sha256", "default"}
SKILL = "---\nname: weekly\ndescription: Writes the weekly note.\n---\n\n# weekly\n"


def _digest(text: str | bytes) -> str:
    raw = text.encode("utf-8") if isinstance(text, str) else text
    return hashlib.sha256(raw).hexdigest()


def _ok(out: Out) -> dict[str, Any]:
    assert out.code == 0, out.stderr + out.stdout
    envelope = out.json()
    assert envelope["ok"] is True
    return envelope["data"]


def _err(out: Out) -> dict[str, Any]:
    assert out.code == 1, out.stderr + out.stdout
    envelope = out.json()
    assert envelope["ok"] is False
    assert envelope["schema"] == "vt.error.v1"
    return envelope["error"]


@pytest.fixture
def b(pbt: Callable[..., Out]) -> Callable[..., Out]:
    """The test home with a bot ``b`` in it."""
    assert pbt("bots", "create", "bee", "--name", "Bee", "--json").code == 0
    return pbt


# ----- bots soul -----


def test_soul_set_reads_standard_input_and_show_returns_it(b: Callable[..., Out]) -> None:
    text = "# Soul\n\nDry and exact.\n"

    saved = _ok(b("bots", "soul", "set", "bee", "-", "--json", input=text))

    assert set(saved) == SOUL_KEYS
    assert saved == {
        "bot": "bee",
        "file": "SOUL.md",
        "text": text,
        "bytes": len(text),
        "sha256": _digest(text),
        "default": False,
    }
    shown = _ok(b("bots", "soul", "show", "bee", "--json"))
    assert shown == saved
    envelope = b("bots", "soul", "show", "bee", "--json").json()
    assert envelope["schema"] == "vt.bots.soul.v1"


def test_soul_show_of_a_new_bot_is_the_default_and_text_mode_prints_the_text(
    b: Callable[..., Out],
) -> None:
    shown = _ok(b("bots", "soul", "show", "bee", "--json"))
    assert (shown["text"], shown["default"]) == (DEFAULT_SOUL_MD, True)

    out = b("bots", "soul", "show", "bee")
    assert out.code == 0
    assert out.stdout.strip() == DEFAULT_SOUL_MD.strip()

    saved = b("bots", "soul", "set", "bee", "-", input="calm\n")
    assert saved.code == 0
    assert "Saved SOUL.md of bee (5 bytes)" in saved.stdout


def test_soul_reset_writes_the_default_and_the_chief_has_its_own(b: Callable[..., Out]) -> None:
    b("bots", "soul", "set", "bee", "-", "--json", input="other\n")

    reset = _ok(b("bots", "soul", "reset", "bee", "--json"))
    assert (reset["text"], reset["default"]) == (DEFAULT_SOUL_MD, True)

    b("bots", "soul", "set", "father", "-", "--json", input="other\n")
    chief = _ok(b("bots", "soul", "reset", "father", "--json"))
    assert chief["text"] == CHIEF_SOUL_MD
    assert chief["default"] is True


def test_a_stale_if_match_is_bot_conflict_and_a_current_one_writes(b: Callable[..., Out]) -> None:
    first = _ok(b("bots", "soul", "show", "bee", "--json"))["sha256"]
    _ok(b("bots", "soul", "set", "bee", "-", "--json", "--if-match", first, input="one\n"))

    stale = _err(b("bots", "soul", "set", "bee", "-", "--json", "--if-match", first, input="two\n"))

    assert stale["code"] == "BOT_CONFLICT"
    assert stale["details"]["current"] == _digest("one\n")
    assert _ok(b("bots", "soul", "show", "bee", "--json"))["text"] == "one\n"
    fresh = _ok(
        b(
            "bots",
            "soul",
            "set",
            "bee",
            "-",
            "--json",
            "--if-match",
            _digest("one\n"),
            input="two\n",
        )
    )
    assert fresh["text"] == "two\n"


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("x" * 16385, "size"),
        ("a\x00b\n", "content"),
    ],
    ids=["over-16384-bytes", "nul"],
)
def test_soul_set_refuses_what_is_too_big_or_has_a_nul(
    b: Callable[..., Out], text: str, reason: str
) -> None:
    before = _ok(b("bots", "soul", "show", "bee", "--json"))

    error = _err(b("bots", "soul", "set", "bee", "-", "--json", input=text))

    assert error["code"] == "BOT_INVALID"
    assert error["details"]["reason"] == reason
    assert _ok(b("bots", "soul", "show", "bee", "--json")) == before


def test_soul_set_accepts_exactly_16384_bytes(b: Callable[..., Out]) -> None:
    saved = _ok(b("bots", "soul", "set", "bee", "-", "--json", input="x" * 16384))
    assert saved["bytes"] == 16384


def test_soul_set_needs_the_dash_and_a_known_bot(b: Callable[..., Out]) -> None:
    refused = _err(b("bots", "soul", "set", "bee", "text", "--json", input="x\n"))
    assert refused["code"] == "BOT_INVALID"
    assert refused["details"]["reason"] == "stdin"

    for argv in (
        ("bots", "soul", "show", "nobody"),
        ("bots", "soul", "set", "nobody", "-"),
        ("bots", "soul", "reset", "nobody"),
    ):
        error = _err(b(*argv, "--json", input="x\n"))
        assert error["code"] == "BOT_NOT_FOUND", argv


def test_soul_set_of_text_that_is_not_utf_8_is_bot_invalid(home: Path) -> None:
    _run_pbt("bots", "create", "bee", "--name", "Bee", "--json", home=home)
    process = subprocess.run(
        [
            sys.executable,
            "-m",
            "vector_trading.cli.main",
            "bots",
            "soul",
            "set",
            "bee",
            "-",
            "--json",
        ],
        input=b"caf\xe9 \xff\n",
        capture_output=True,
        check=False,
        env={
            "PYTHONPATH": str(Path(__file__).resolve().parents[2]),
            "VT_HOME": str(home),
            "PATH": "/usr/bin:/bin",
            "LC_ALL": "C.UTF-8",
        },
    )
    error = json.loads(process.stdout)["error"]
    assert process.returncode == 1, process.stderr
    assert error["code"] == "BOT_INVALID"
    assert (home / "bots" / "bee" / "SOUL.md").read_text(encoding="utf-8") == DEFAULT_SOUL_MD


def test_a_linked_soul_is_refused_and_its_target_is_not_written(
    b: Callable[..., Out], home: Path, tmp_path: Path
) -> None:
    soul = home / "bots" / "bee" / "SOUL.md"
    outside = tmp_path / "outside.md"
    outside.write_text("secret\n", encoding="utf-8")
    soul.unlink()
    soul.symlink_to(outside)

    for argv, stdin in (
        (("bots", "soul", "show", "bee"), None),
        (("bots", "soul", "set", "bee", "-"), "x\n"),
        (("bots", "soul", "reset", "bee"), None),
        (("bots", "profile", "show", "bee"), None),
    ):
        error = _err(b(*argv, "--json", input=stdin))
        assert error["code"] == "BOT_FORBIDDEN", argv
    assert outside.read_text(encoding="utf-8") == "secret\n"


def test_soul_commands_write_an_audit_line_without_the_text(
    b: Callable[..., Out], home: Path
) -> None:
    b("bots", "soul", "set", "bee", "-", "--json", input="SECRET-SOUL\n")
    b("bots", "soul", "reset", "bee", "--json")

    log = (home / "bots" / "audit.log").read_text(encoding="utf-8")

    assert '"command":"soul.set"' in log
    assert '"command":"soul.reset"' in log
    assert "SECRET-SOUL" not in log


# ----- bots profile -----


def test_profile_show_returns_the_three_files_the_skills_and_the_template(
    b: Callable[..., Out], home: Path
) -> None:
    b("bots", "skills", "set", "bee", "weekly", "-", "--json", input=SKILL)
    b("bots", "memory", "append", "bee", "a fact", "--json")
    b("bots", "agent", "set", "bee", "-", "--json", input="# Rules\n")
    b("bots", "soul", "set", "bee", "-", "--json", input="Dry.\n")

    out = b("bots", "profile", "show", "bee", "--json")
    envelope = out.json()
    data = _ok(out)

    assert envelope["schema"] == "vt.bots.profile.v1"
    assert list(data) == ["bot", "template", "files", "skills"]
    assert data["bot"] == "bee"
    assert data["template"] is None
    assert list(data["files"]) == ["AGENTS.md", "SOUL.md", "MEMORY.md"]
    assert data["files"]["AGENTS.md"] == {
        "text": "# Rules\n",
        "bytes": 8,
        "sha256": _digest("# Rules\n"),
        "default": False,
    }
    assert data["files"]["SOUL.md"]["text"] == "Dry.\n"
    assert data["files"]["MEMORY.md"]["text"].startswith("# Memory\n- ")
    assert data["files"]["MEMORY.md"]["default"] is False
    own = [item for item in data["skills"] if item["source"] == "own"]
    assert own == [
        {
            "name": "weekly",
            "description": "Writes the weekly note.",
            "source": "own",
            "path": ".agents/skills/weekly/SKILL.md",
        }
    ]
    # the AGENTS.md entry is the user part, the text `bots agent show` returns
    shown = _ok(b("bots", "agent", "show", "bee", "--json"))
    assert data["files"]["AGENTS.md"]["sha256"] == shown["sha256"]
    # and the editor's digests are the ones the write commands compare
    assert (
        data["files"]["SOUL.md"]["sha256"]
        == _ok(b("bots", "soul", "show", "bee", "--json"))["sha256"]
    )

    (home / "bots" / "bee" / ".vt").mkdir(exist_ok=True)
    (home / "bots" / "bee" / ".vt" / "origin.json").write_text(
        '{"schema":"vt.bot_origin.v1","template":"quant-researcher","template_version":1}',
        encoding="utf-8",
    )
    assert _ok(b("bots", "profile", "show", "bee", "--json"))["template"] == "quant-researcher"


def test_profile_show_text_mode_and_errors(b: Callable[..., Out]) -> None:
    out = b("bots", "profile", "show", "bee")

    assert out.code == 0, out.stderr
    assert "AGENTS.md" in out.stdout
    assert "SOUL.md" in out.stdout
    assert "MEMORY.md" in out.stdout
    assert "schedules" in out.stdout
    assert not out.stdout.lstrip().startswith("{")

    error = _err(b("bots", "profile", "show", "nobody", "--json"))
    assert error["code"] == "BOT_NOT_FOUND"


def test_profile_show_of_the_chief_reads_its_own_defaults(b: Callable[..., Out]) -> None:
    data = _ok(b("bots", "profile", "show", "father", "--json"))

    assert data["files"]["SOUL.md"]["default"] is True
    assert data["files"]["SOUL.md"]["text"] == CHIEF_SOUL_MD
    assert [item["name"] for item in data["skills"]] == ["manage-bots", "platform", "schedules"]
    assert {item["source"] for item in data["skills"]} == {"builtin"}


# ----- who may run them -----


def _run(home: Path, *argv: str, bot: str | None, stdin: str | None = None) -> Any:
    return _run_pbt(*argv, "--json", home=home, bot_id=bot, stdin=stdin)


def test_a_head_may_set_a_members_soul_and_reset_it(tmp_path: Path) -> None:
    home, _store, _departments = _setup_org(tmp_path)

    saved = _run(home, "bots", "soul", "set", "scout", "-", bot="lead", stdin="Head wrote it.\n")
    assert saved.returncode == 0, saved.stdout + saved.stderr
    assert json.loads(saved.stdout)["data"]["text"] == "Head wrote it.\n"
    assert (home / "bots" / "scout" / "SOUL.md").read_text(encoding="utf-8") == "Head wrote it.\n"

    shown = _run(home, "bots", "soul", "show", "scout", bot="lead")
    assert json.loads(shown.stdout)["data"]["text"] == "Head wrote it.\n"
    profile = _run(home, "bots", "profile", "show", "scout", bot="lead")
    assert json.loads(profile.stdout)["data"]["files"]["SOUL.md"]["text"] == "Head wrote it.\n"
    own = _run(home, "bots", "soul", "show", "lead", bot="lead")
    assert own.returncode == 0, own.stdout + own.stderr

    reset = _run(home, "bots", "soul", "reset", "scout", bot="lead")
    assert reset.returncode == 0, reset.stdout + reset.stderr
    assert json.loads(reset.stdout)["data"]["default"] is True


@pytest.mark.parametrize(
    "argv",
    [
        ("bots", "soul", "set", "lead", "-"),
        ("bots", "soul", "set", "runner", "-"),
        ("bots", "soul", "set", "father", "-"),
        ("bots", "soul", "reset", "runner"),
        ("bots", "soul", "show", "runner"),
        ("bots", "profile", "show", "runner"),
        ("bots", "profile", "show", "father"),
        ("bots", "migrate"),
        ("bots", "migrate", "--dry-run"),
        ("bots", "migrate", "--rollback"),
    ],
)
def test_a_head_is_refused_outside_its_department_and_for_itself_and_migrate(
    tmp_path: Path, argv: tuple[str, ...]
) -> None:
    home, _store, _departments = _setup_org(tmp_path)
    before = (home / "bots" / "runner" / "SOUL.md").read_bytes()

    result = _run(home, *argv, bot="lead", stdin="x\n")

    assert _error(result)["code"] == "BOT_FORBIDDEN"
    assert (home / "bots" / "runner" / "SOUL.md").read_bytes() == before


def test_a_worker_may_only_show_its_own_soul_and_profile(tmp_path: Path) -> None:
    home, _store, _departments = _setup_org(tmp_path)

    for argv in (("bots", "soul", "show", "scout"), ("bots", "profile", "show", "scout")):
        result = _run(home, *argv, bot="scout")
        assert result.returncode == 0, result.stdout + result.stderr
        assert json.loads(result.stdout)["ok"] is True

    refused = (
        ("bots", "soul", "set", "scout", "-"),
        ("bots", "soul", "reset", "scout"),
        ("bots", "soul", "show", "quant"),
        ("bots", "profile", "show", "quant"),
        ("bots", "profile", "show", "lead"),
        ("bots", "migrate"),
        ("bots", "migrate", "--rollback"),
    )
    for argv in refused:
        result = _run(home, *argv, bot="scout", stdin="x\n")
        assert _error(result)["code"] == "BOT_FORBIDDEN", argv
    assert (home / "bots" / "scout" / "SOUL.md").read_text(encoding="utf-8") == DEFAULT_SOUL_MD


def test_a_worker_without_platform_access_may_still_show_its_own(tmp_path: Path) -> None:
    home, store, _departments = _setup_org(tmp_path)
    store.edit("scout", platform_access="none")

    for argv in (("bots", "soul", "show", "scout"), ("bots", "profile", "show", "scout")):
        result = _run(home, *argv, bot="scout")
        assert result.returncode == 0, result.stdout + result.stderr


def test_the_chief_may_set_any_soul_but_not_migrate(tmp_path: Path) -> None:
    home, _store, _departments = _setup_org(tmp_path)

    saved = _run(home, "bots", "soul", "set", "runner", "-", bot="father", stdin="Chief wrote.\n")
    assert saved.returncode == 0, saved.stdout + saved.stderr
    own = _run(home, "bots", "soul", "set", "father", "-", bot="father", stdin="Mine.\n")
    assert own.returncode == 0, own.stdout + own.stderr
    for argv in (("bots", "profile", "show", "runner"), ("bots", "soul", "reset", "runner")):
        result = _run(home, *argv, bot="father")
        assert result.returncode == 0, result.stdout + result.stderr

    for argv in (
        ("bots", "migrate"),
        ("bots", "migrate", "--dry-run"),
        ("bots", "migrate", "--rollback"),
    ):
        denied = _run(home, *argv, bot="father")
        assert _error(denied)["code"] == "BOT_FORBIDDEN", argv
    assert (home / "bots" / ".layout").read_bytes() == b"2\n"
