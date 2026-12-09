"""Tests for bot ids, errors, atomic writes, lock, path confinement, and the schedules layout
(Spec 31 section 13.1, Spec 32 sections 7.1 and 13.4)."""

from __future__ import annotations

import multiprocessing
import os
import shutil
from datetime import UTC, datetime
from multiprocessing.synchronize import Event as MpEvent
from pathlib import Path

import pytest

from vector_trading.errors import ConfigError
from vector_trading.services.bots import (
    ID_RE,
    RESERVED,
    SKILL_RE,
    Area,
    BotBusy,
    BotConfirmRequired,
    BotConflict,
    BotError,
    BotExists,
    BotForbidden,
    BotInvalid,
    BotLimit,
    BotNotFound,
    DepartmentExists,
    DepartmentNotEmpty,
    DepartmentNotFound,
    atomic_write,
    bot_dir,
    bots_lock,
    bots_root,
    check_bot_id,
    check_department_id,
    check_skill_name,
    confine,
    default_name,
    list_bot_ids,
)
from vector_trading.services.bots.audit import AUDIT_KINDS, BotAudit
from vector_trading.services.bots.content import BotContent
from vector_trading.services.bots.ids import id_from_name
from vector_trading.services.bots.layout import TAIL_MARKER
from vector_trading.services.bots.paths import (
    SKILLS_PARTS,
    builtin_skills_dir,
    lock_path,
    own_skills_dir,
    runs_file,
    schedule_file,
    scheduler_file,
    schedules_root,
    settings_file,
)


def _make_bot(root: Path, bot_id: str = "analyst") -> Path:
    bdir = root / bot_id
    (bdir / ".agents" / "skills").mkdir(parents=True, exist_ok=True)
    (bdir / "memory").mkdir(parents=True, exist_ok=True)
    (bdir / "files").mkdir(parents=True, exist_ok=True)
    (bdir / "bot.json").write_text('{"schema": "vt.bot.v1"}\n', encoding="utf-8")
    (bdir / "AGENTS.md").write_text("# Analyst\n", encoding="utf-8")
    (bdir / "SOUL.md").write_text("# Soul\n", encoding="utf-8")
    (bdir / "MEMORY.md").write_text("# Memory\n", encoding="utf-8")
    return bdir


def test_error_classes_subclass_config_error_and_carry_details() -> None:
    classes = [
        (BotNotFound, "BOT_NOT_FOUND"),
        (BotExists, "BOT_EXISTS"),
        (BotInvalid, "BOT_INVALID"),
        (BotLimit, "BOT_LIMIT"),
        (BotForbidden, "BOT_FORBIDDEN"),
        (BotConfirmRequired, "BOT_CONFIRM_REQUIRED"),
        (BotConflict, "BOT_CONFLICT"),
        (BotBusy, "BOT_BUSY"),
        (DepartmentNotFound, "DEPARTMENT_NOT_FOUND"),
        (DepartmentExists, "DEPARTMENT_EXISTS"),
        (DepartmentNotEmpty, "DEPARTMENT_NOT_EMPTY"),
    ]
    for cls, expected_code in classes:
        assert issubclass(cls, ConfigError)
        assert issubclass(cls, BotError)
        err = cls("sample error", reason="sample", target="analyst")
        assert err.code == expected_code
        assert err.details == {"reason": "sample", "target": "analyst"}
        assert err.reason == "sample"

    busy = BotBusy()
    assert str(busy) == "another vth process is changing bots; try again"
    assert busy.details == {}


@pytest.mark.parametrize(
    "valid_id",
    [
        "ab",
        "a1",
        "risk-desk",
        "a" * 32,
        "alpha-1-beta-2",
    ],
)
def test_valid_bot_and_department_ids(valid_id: str) -> None:
    assert ID_RE.match(valid_id) is not None
    assert check_bot_id(valid_id, creating=True) == valid_id
    assert check_bot_id(valid_id, creating=False) == valid_id
    assert check_department_id(valid_id, creating=True) == valid_id
    assert check_department_id(valid_id, creating=False) == valid_id


@pytest.mark.parametrize(
    "invalid_id",
    [
        "",
        "a",
        "A",
        "1a",
        "a-",
        "a--b",
        "a_b",
        "a b",
        " a",
        "ab ",
        "ạ",
        "a" * 33,
        "Analyst",
        "-ab",
        "ab\n",
    ],
)
def test_invalid_bot_and_department_ids(invalid_id: str) -> None:
    assert ID_RE.match(invalid_id) is None
    for creating in (False, True):
        with pytest.raises(BotInvalid) as exc_bot:
            check_bot_id(invalid_id, creating=creating)
        assert exc_bot.value.details["reason"] == "id"

        with pytest.raises(BotInvalid) as exc_dept:
            check_department_id(invalid_id, creating=creating)
        assert exc_dept.value.details["reason"] == "id"


@pytest.mark.parametrize("reserved_id", sorted(RESERVED))
def test_reserved_ids_refused_on_create(reserved_id: str) -> None:
    with pytest.raises(BotInvalid) as exc_bot:
        check_bot_id(reserved_id, creating=True)
    assert exc_bot.value.details["reason"] == "reserved"

    with pytest.raises(BotInvalid) as exc_dept:
        check_department_id(reserved_id, creating=True)
    assert exc_dept.value.details["reason"] == "reserved"


def test_father_accepted_for_bot_when_not_creating() -> None:
    assert check_bot_id("father", creating=False) == "father"
    with pytest.raises(BotInvalid) as exc_dept:
        check_department_id("father", creating=False)
    assert exc_dept.value.details["reason"] == "reserved"


def test_skill_names_and_default_name() -> None:
    assert check_skill_name("weekly-report") == "weekly-report"
    assert check_skill_name("a" * 64) == "a" * 64
    assert SKILL_RE.match("a" * 64) is not None
    assert SKILL_RE.match("a" * 65) is None

    for bad_skill in ("", "a", "A", "1a", "a-", "a--b", "a_b", "a" * 65):
        with pytest.raises(BotInvalid) as exc:
            check_skill_name(bad_skill)
        assert exc.value.details["reason"] == "name"

    assert default_name("risk-desk") == "Risk desk"
    assert default_name("analyst") == "Analyst"


def test_bots_root_bot_dir_and_list_bot_ids(tmp_path: Path) -> None:
    root = bots_root(tmp_path)
    assert root == tmp_path / "bots"
    assert list_bot_ids(root) == []

    assert bot_dir(root, "father") == root / "father"
    assert bot_dir(root, "analyst") == root / "analyst"

    _make_bot(root, "scout")
    _make_bot(root, "analyst")
    _make_bot(root, "father")
    # Hidden directories and directories without bot.json are skipped.
    _make_bot(root, ".trash")
    (root / "incomplete").mkdir(parents=True)

    assert list_bot_ids(root) == ["father", "analyst", "scout"]


def test_confine_valid_paths_and_not_found(tmp_path: Path) -> None:
    root = bots_root(tmp_path)
    bdir = _make_bot(root, "analyst")

    with pytest.raises(BotNotFound):
        confine(root, "missing", Area.AGENT, "", for_write=False)

    assert confine(root, "analyst", Area.AGENT, "", for_write=False) == bdir / "AGENTS.md"
    assert confine(root, "analyst", Area.SOUL, "", for_write=False) == bdir / "SOUL.md"
    assert (
        confine(root, "analyst", Area.SKILLS, "weekly-report", for_write=True)
        == bdir / ".agents" / "skills" / "weekly-report" / "SKILL.md"
    )
    assert confine(root, "analyst", Area.MEMORY, "MEMORY.md", for_write=False) == bdir / "MEMORY.md"
    assert (
        confine(root, "analyst", Area.MEMORY, "notes-2026_11.md", for_write=True)
        == bdir / "memory" / "notes-2026_11.md"
    )
    assert (
        confine(root, "analyst", Area.FILES, "reports/2026/weekly report.md", for_write=True)
        == bdir / "files" / "reports" / "2026" / "weekly report.md"
    )


@pytest.mark.parametrize(
    ("rel", "expected_cls", "expected_reason"),
    [
        ("../a", BotForbidden, "path"),
        ("a/../../b", BotForbidden, "path"),
        ("/etc/passwd", BotForbidden, "path"),
        (r"C:\x", BotForbidden, "path"),
        (r"a\..\b", BotForbidden, "path"),
        ("a/./b", BotForbidden, "path"),
        ("a//b", BotForbidden, "path"),
        ("", BotForbidden, "path"),
        (".", BotForbidden, "path"),
        ("..", BotForbidden, "path"),
        (".hidden", BotInvalid, "name"),
        ("a/.x", BotInvalid, "name"),
        ("a/\x00", BotForbidden, "path"),
        ("a" * 1025, BotForbidden, "path"),
        ("a/b/c/d/e/f/g/h/i", BotInvalid, "name"),
        ("files/../bot.json", BotForbidden, "path"),
    ],
)
def test_confine_hostile_table(
    tmp_path: Path,
    rel: str,
    expected_cls: type[BotError],
    expected_reason: str,
) -> None:
    root = bots_root(tmp_path)
    _make_bot(root, "analyst")

    for for_write in (False, True):
        with pytest.raises(expected_cls) as exc:
            confine(root, "analyst", Area.FILES, rel, for_write=for_write)
        assert exc.value.details["reason"] == expected_reason


def test_confine_area_specific_rejections(tmp_path: Path) -> None:
    root = bots_root(tmp_path)
    _make_bot(root, "analyst")

    with pytest.raises(BotForbidden) as exc_agent:
        confine(root, "analyst", Area.AGENT, "AGENTS.md", for_write=False)
    assert exc_agent.value.details["reason"] == "path"

    with pytest.raises(BotForbidden) as exc_soul:
        confine(root, "analyst", Area.SOUL, "SOUL.md", for_write=False)
    assert exc_soul.value.details["reason"] == "path"

    with pytest.raises(BotInvalid) as exc_skill:
        confine(root, "analyst", Area.SKILLS, "Bad_Skill", for_write=True)
    assert exc_skill.value.details["reason"] == "name"

    with pytest.raises(BotInvalid) as exc_mem_sub:
        confine(root, "analyst", Area.MEMORY, "sub/note.md", for_write=True)
    assert exc_mem_sub.value.details["reason"] == "name"

    with pytest.raises(BotInvalid) as exc_mem_ext:
        confine(root, "analyst", Area.MEMORY, "note.txt", for_write=True)
    assert exc_mem_ext.value.details["reason"] == "name"


def test_confine_symlink_cases(tmp_path: Path) -> None:
    root = bots_root(tmp_path)
    bdir = _make_bot(root, "analyst")

    # 1. files/link -> /etc
    os.symlink("/etc", bdir / "files" / "link")
    for for_write in (False, True):
        with pytest.raises(BotForbidden) as exc:
            confine(root, "analyst", Area.FILES, "link", for_write=for_write)
        assert exc.value.details["reason"] == "symlink"
        with pytest.raises(BotForbidden) as exc_nested:
            confine(root, "analyst", Area.FILES, "link/passwd", for_write=for_write)
        assert exc_nested.value.details["reason"] == "symlink"

    # 2. files/dir -> ../memory (inside the bot but a link)
    os.symlink("../memory", bdir / "files" / "dir")
    for for_write in (False, True):
        with pytest.raises(BotForbidden) as exc:
            confine(root, "analyst", Area.FILES, "dir/MEMORY.md", for_write=for_write)
        assert exc.value.details["reason"] == "symlink"

    # 3. MEMORY.md a link (read and write refused)
    mem_index = bdir / "MEMORY.md"
    mem_index.unlink()
    outside = tmp_path / "outside.md"
    outside.write_text("secret\n", encoding="utf-8")
    os.symlink(outside, mem_index)
    for for_write in (False, True):
        with pytest.raises(BotForbidden) as exc:
            confine(root, "analyst", Area.MEMORY, "MEMORY.md", for_write=for_write)
        assert exc.value.details["reason"] == "symlink"

    # 4. the bot directory itself a link
    other_bot = _make_bot(tmp_path / "external", "linked")
    os.symlink(other_bot, root / "linked")
    for for_write in (False, True):
        with pytest.raises(BotForbidden) as exc:
            confine(root, "linked", Area.FILES, "report.txt", for_write=for_write)
        assert exc.value.details["reason"] == "symlink"

    # 5. root itself being a link IS allowed (Spec 31 section 4.4 step 5).
    linked_root = tmp_path / "linked-bots-root"
    os.symlink(root, linked_root)
    assert (
        confine(linked_root, "analyst", Area.AGENT, "", for_write=False)
        == linked_root / "analyst" / "AGENTS.md"
    )


def test_confine_refuses_a_link_at_agents_or_skills_and_profile_files(tmp_path: Path) -> None:
    root = bots_root(tmp_path)
    bdir = _make_bot(root, "analyst")
    outside = tmp_path / "outside"
    (outside / "skills" / "weekly-report").mkdir(parents=True)
    (outside / "skills" / "weekly-report" / "SKILL.md").write_text("x\n", encoding="utf-8")

    # `.agents` is a link to a directory outside the bot.
    shutil.rmtree(bdir / ".agents")
    os.symlink(outside, bdir / ".agents")
    for for_write in (False, True):
        with pytest.raises(BotForbidden) as exc:
            confine(root, "analyst", Area.SKILLS, "weekly-report", for_write=for_write)
        assert exc.value.details["reason"] == "symlink"

    # `.agents/skills` is a link, `.agents` itself a real directory.
    os.unlink(bdir / ".agents")
    (bdir / ".agents").mkdir()
    os.symlink(outside / "skills", bdir / ".agents" / "skills")
    with pytest.raises(BotForbidden) as exc_skills:
        confine(root, "analyst", Area.SKILLS, "weekly-report", for_write=False)
    assert exc_skills.value.details["reason"] == "symlink"

    # AGENTS.md and SOUL.md as links are refused for reads and writes.
    for area, name in ((Area.AGENT, "AGENTS.md"), (Area.SOUL, "SOUL.md")):
        (bdir / name).unlink()
        os.symlink(outside / "skills" / "weekly-report" / "SKILL.md", bdir / name)
        for for_write in (False, True):
            with pytest.raises(BotForbidden) as exc_file:
                confine(root, "analyst", area, "", for_write=for_write)
            assert exc_file.value.details["reason"] == "symlink"


def test_the_tail_marker_line_is_refused_in_the_user_part_and_the_file_is_untouched(
    tmp_path: Path,
) -> None:
    from vector_trading.services.bots.store import BotStore

    store = BotStore(tmp_path, lambda: datetime(2026, 11, 22, tzinfo=UTC))
    store.ensure_father()
    store.create("analyst")
    content = BotContent(store)
    agents = tmp_path / "bots" / "analyst" / "AGENTS.md"
    before = agents.read_bytes()
    for text in (TAIL_MARKER, f"x\n{TAIL_MARKER}\ny\n", f"x\r\n{TAIL_MARKER}\r\n"):
        with pytest.raises(BotInvalid) as exc:
            content.agent_set("analyst", text)
        assert exc.value.details["reason"] == "marker"
    assert agents.read_bytes() == before
    assert SKILLS_PARTS == (".agents", "skills")
    assert own_skills_dir(bots_root(tmp_path), "analyst") == (
        tmp_path / "bots" / "analyst" / ".agents" / "skills"
    )


def test_confine_refuses_a_hard_link_on_read_for_the_root_index(tmp_path: Path) -> None:
    root = bots_root(tmp_path)
    bdir = _make_bot(root, "analyst")
    os.link(bdir / "MEMORY.md", tmp_path / "second-name.md")
    with pytest.raises(BotForbidden) as exc:
        confine(root, "analyst", Area.MEMORY, "MEMORY.md", for_write=False)
    assert exc.value.details["reason"] == "hardlink"
    assert confine(root, "analyst", Area.MEMORY, "MEMORY.md", for_write=True) == bdir / "MEMORY.md"


@pytest.mark.skipif(
    os.name == "posix",
    reason="Windows directory junctions are not supported on POSIX",
)
def test_confine_junction_refused_on_windows(tmp_path: Path) -> None:
    import _winapi

    root = bots_root(tmp_path)
    bdir = _make_bot(root, "analyst")
    target_dir = tmp_path / "junction_target"
    target_dir.mkdir()
    junction_path = bdir / "files" / "junc"
    create_junction = getattr(_winapi, "CreateJunction")  # noqa: B009
    create_junction(str(target_dir), str(junction_path))
    with pytest.raises(BotForbidden) as exc:
        confine(root, "analyst", Area.FILES, "junc/file.txt", for_write=False)
    assert exc.value.details["reason"] == "symlink"


def test_confine_isjunction_hook(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = bots_root(tmp_path)
    bdir = _make_bot(root, "analyst")
    junc = bdir / "files" / "junc"
    junc.mkdir()
    monkeypatch.setattr(
        os.path,
        "isjunction",
        lambda p: Path(p) == junc,
        raising=False,
    )
    with pytest.raises(BotForbidden) as exc:
        confine(root, "analyst", Area.FILES, "junc/file.txt", for_write=False)
    assert exc.value.details["reason"] == "symlink"


def test_confine_hardlink_refused_on_read_allowed_on_write(tmp_path: Path) -> None:
    root = bots_root(tmp_path)
    bdir = _make_bot(root, "analyst")

    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    hardlinked = bdir / "files" / "hard.txt"
    os.link(outside, hardlinked)

    with pytest.raises(BotForbidden) as exc:
        confine(root, "analyst", Area.FILES, "hard.txt", for_write=False)
    assert exc.value.details["reason"] == "hardlink"

    # Writes go through atomic_write (new inode replaces the target), so for_write=True is allowed.
    assert confine(root, "analyst", Area.FILES, "hard.txt", for_write=True) == hardlinked


def test_confine_property_2000_random_strings(tmp_path: Path) -> None:
    root = bots_root(tmp_path)
    bdir = _make_bot(root, "analyst")
    alphabet = "./\\:~abcdefghijklmnopqrstuvwxyz\x00"
    state = 20261122

    def _next_int(bound: int) -> int:
        nonlocal state
        state = (state * 6364136223846793005 + 1442695040888963407) & ((1 << 64) - 1)
        return (state >> 32) % bound

    area_bases = {
        Area.AGENT: (bdir / "AGENTS.md").resolve(strict=False),
        Area.SOUL: (bdir / "SOUL.md").resolve(strict=False),
        Area.SKILLS: (bdir / ".agents" / "skills").resolve(strict=False),
        Area.MEMORY: (bdir / "memory").resolve(strict=False),
        Area.FILES: (bdir / "files").resolve(strict=False),
    }
    areas = (Area.FILES, Area.MEMORY, Area.SKILLS, Area.AGENT, Area.SOUL)

    for i in range(2000):
        length = _next_int(25)
        candidate = "".join(alphabet[_next_int(len(alphabet))] for _ in range(length))
        area = areas[i % len(areas)]
        target: Path | None = None
        reason: str | None = None
        try:
            target = confine(root, "analyst", area, candidate, for_write=True)
        except (BotForbidden, BotInvalid) as exc:
            reason = exc.details.get("reason")

        if target is None:
            assert reason in ("path", "name", "symlink", "escape", "hardlink")
            continue

        resolved = target.resolve(strict=False)
        area_base = area_bases[area]
        if area in (Area.AGENT, Area.SOUL):
            assert resolved == area_base
        else:
            assert area_base in resolved.parents


def test_schedule_path_helpers(tmp_path: Path) -> None:
    root = bots_root(tmp_path)
    schedules = root / ".schedules"

    assert schedules_root(root) == schedules
    assert schedule_file(root, "analyst") == schedules / "bots" / "analyst.json"
    assert runs_file(root, "analyst") == schedules / "runs" / "analyst.jsonl"
    assert settings_file(root) == schedules / "settings.json"
    assert scheduler_file(root) == schedules / "scheduler.json"
    assert lock_path(root, "scheduler") == schedules / "locks" / "scheduler.lock"
    assert lock_path(root, "run-analyst") == schedules / "locks" / "run-analyst.lock"
    for slot in range(4):
        assert lock_path(root, f"slot-{slot}") == schedules / "locks" / f"slot-{slot}.lock"
    assert builtin_skills_dir(root, "analyst") == root / "analyst" / ".vt" / "skills"

    assert not schedules.exists(), "the path helpers must not create anything"
    assert not (root / "analyst").exists()


def test_schedule_path_helpers_apply_the_id_rule(tmp_path: Path) -> None:
    root = bots_root(tmp_path)

    for bad in ("a", "A", "../x", "a--b", "a_b"):
        for helper in (schedule_file, runs_file, builtin_skills_dir):
            with pytest.raises(BotInvalid) as exc:
                helper(root, bad)
            assert exc.value.details["reason"] == "id"

    # Newly reserved ids stay reachable for existing bots.
    assert schedule_file(root, "schedules") == root / ".schedules" / "bots" / "schedules.json"
    assert lock_path(root, "run-schedules") == root / ".schedules" / "locks" / "run-schedules.lock"
    assert schedule_file(root, "analyst") == root / ".schedules" / "bots" / "analyst.json"
    assert runs_file(root, "analyst") == root / ".schedules" / "runs" / "analyst.jsonl"
    assert builtin_skills_dir(root, "analyst") == root / "analyst" / ".vt" / "skills"


@pytest.mark.parametrize(
    "name",
    ["", "scheduler.lock", "slot-4", "slot-", "../scheduler", "locks"],
)
def test_invalid_lock_names(tmp_path: Path, name: str) -> None:
    with pytest.raises(ValueError, match="invalid lock name"):
        lock_path(bots_root(tmp_path), name)


def test_a_run_lock_name_carries_a_valid_bot_id(tmp_path: Path) -> None:
    root = bots_root(tmp_path)
    for name in ("run-", "run-Analyst", "run-a--b"):
        with pytest.raises(BotInvalid) as exc:
            lock_path(root, name)
        assert exc.value.details["reason"] == "id"
    assert lock_path(root, "run-father") == root / ".schedules" / "locks" / "run-father.lock"


def test_the_audit_log_writes_the_run_kind(tmp_path: Path) -> None:
    assert frozenset({"mutation", "command", "refused", "run"}) == AUDIT_KINDS
    root = bots_root(tmp_path)
    audit = BotAudit(root, lambda: datetime(2026, 11, 22, 5, 0, tzinfo=UTC))

    audit.write(
        kind="run",
        actor="scheduler",
        origin="schedule",
        command="bots schedules run",
        target="analyst",
        ok=False,
        code="SCHEDULE_SKIPPED",
        duration_ms=1200,
    )

    assert audit.read(limit=5) == [
        {
            "ts": "2026-11-22T05:00:00.000Z",
            "kind": "run",
            "actor": "scheduler",
            "origin": "schedule",
            "command": "bots schedules run",
            "target": "analyst",
            "ok": False,
            "code": "SCHEDULE_SKIPPED",
            "exit": None,
            "duration_ms": 1200,
        }
    ]


def test_atomic_write_leaves_no_temp_file_on_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = tmp_path / "bot.json"
    atomic_write(target, b'{"ok": true}\n')
    assert target.read_bytes() == b'{"ok": true}\n'
    if os.name == "posix":
        assert (target.stat().st_mode & 0o777) == 0o600

    def _boom(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
        raise OSError("simulated replace failure")

    monkeypatch.setattr(os, "replace", _boom)
    with pytest.raises(OSError, match="simulated replace failure"):
        atomic_write(target, b'{"ok": false}\n')

    # Original file is intact and no dot-temporary files remain.
    assert target.read_bytes() == b'{"ok": true}\n'
    leftovers = [p.name for p in tmp_path.iterdir() if p.name != "bot.json"]
    assert leftovers == []


#: The longest a spawned Python process may take to start, import and take the lock. It is a
#: limit, not a delay: the test goes on the moment the process holds the lock. A few seconds on an
#: idle machine, more than 5 s when every core is busy.
SPAWN_WAIT = 60.0


def _hold_lock_worker(root_str: str, ready: MpEvent, release: MpEvent) -> None:
    with bots_lock(Path(root_str), timeout=5.0):
        ready.set()
        release.wait(timeout=SPAWN_WAIT)


def test_bots_lock_times_out_with_bot_busy_across_processes(tmp_path: Path) -> None:
    root = bots_root(tmp_path)
    ctx = multiprocessing.get_context("spawn")
    ready = ctx.Event()
    release = ctx.Event()
    proc = ctx.Process(target=_hold_lock_worker, args=(str(root), ready, release))
    proc.start()
    try:
        assert ready.wait(timeout=SPAWN_WAIT), "worker process did not acquire lock in time"
        with pytest.raises(BotBusy) as exc, bots_lock(root, timeout=0.15):
            pass
        assert exc.value.code == "BOT_BUSY"
        assert str(exc.value) == "another vth process is changing bots; try again"
    finally:
        release.set()
        proc.join(timeout=SPAWN_WAIT)
        if proc.is_alive():
            proc.terminate()
            proc.join(timeout=2.0)

    # Once released by the child process, the lock can be acquired normally.
    with bots_lock(root, timeout=1.0):
        assert (root / ".lock").is_file()


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Analyst", "analyst"),
        ("  Risk desk  ", "risk-desk"),
        ("Báo cáo sáng", "bao-cao-sang"),
        ("Đầu tư", "dau-tu"),
        ("2026 plan", "bot-2026-plan"),
        ("!!", "bot"),
        ("", "bot"),
        ("a", "bot"),
        ("7", "bot-7"),
        ("A -- B__c", "a-b-c"),
        ("x" * 40, "x" * 28),
        ("x" * 27 + " y", "x" * 27),
    ],
)
def test_id_from_name(name: str, expected: str) -> None:
    made = id_from_name(name, set())
    assert made == expected
    assert ID_RE.match(made)


@pytest.mark.parametrize(
    ("name", "taken", "expected"),
    [
        ("Analyst", {"analyst"}, "analyst-2"),
        ("Analyst", {"analyst", "analyst-2", "analyst-3"}, "analyst-4"),
        ("Father", RESERVED, "father-2"),
        ("!!", {"bot"}, "bot-2"),
        ("x" * 40, {"x" * 28}, "x" * 28 + "-2"),
    ],
)
def test_id_from_name_skips_a_taken_id(name: str, taken: set[str], expected: str) -> None:
    made = id_from_name(name, taken)
    assert made == expected
    assert ID_RE.match(made)
