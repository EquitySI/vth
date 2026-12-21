"""The head scope: the hostile table of Spec 32 14.2 and its property test."""

from __future__ import annotations

import random
from datetime import UTC, datetime
from typing import Any

import pytest

from vector_trading.cli import runner
from vector_trading.cli.main import root_command
from vector_trading.services.bots.authority import role_of
from vector_trading.services.bots.departments import Departments
from vector_trading.services.bots.errors import BotConfirmRequired, BotForbidden
from vector_trading.services.bots.model import Bot, HarnessSettings
from vector_trading.services.bots.scopes import HEAD, PLATFORM_READ, check_bot, check_head

HEAD_ID = "lead"
DEPARTMENT = "research"
MEMBERS = ("lead", "scout", "quant")

BOT_IDS = ("lead", "scout", "quant", "opshead", "runner", "loner", "father")
DEPARTMENT_IDS = ("research", "ops")
FOREIGN_BOTS = frozenset({"opshead", "runner", "loner", "father"})

#: Paths on which a head may name itself (Spec 32 5.4 Bind column).
SELF_ALLOWED = frozenset(
    {
        "bots show",
        "bots agent show",
        "bots soul show",
        "bots profile show",
        "bots skills list",
        "bots skills show",
        "bots skills set",
        "bots skills delete",
        "bots memory list",
        "bots memory show",
        "bots memory set",
        "bots memory append",
        "bots memory delete",
        "bots files list",
        "bots files read",
        "bots files write",
        "bots files delete",
        "chat sessions list",
        "bots audit",
        "bots schedules list",
        "bots schedules show",
        "bots schedules add",
        "bots schedules edit",
        "bots schedules pause",
        "bots schedules resume",
        "bots schedules delete",
        "bots schedules run",
        "bots schedules runs",
        "bots schedules log",
        "bots commands list",
    }
)


def _make_bot(bot_id: str = HEAD_ID, platform_access: str = "read") -> Bot:
    return Bot(
        id=bot_id,
        name=bot_id.capitalize(),
        description="Test bot",
        kind="bot",
        enabled=True,
        harness=HarnessSettings(name="claude", model="sonnet"),
        platform_access=platform_access,
        created_at="2026-11-22T05:00:00Z",
        updated_at="2026-11-22T05:00:00Z",
    )


def _row(
    number: int,
    argv: list[str],
    path: str | None,
    *,
    origin: str = "local",
    access: str = "read",
    code: str | None = None,
    reason: str | None = None,
) -> Any:
    return pytest.param(
        argv,
        origin,
        access,
        code,
        reason,
        path,
        id=f"row-{number:02d}",
    )


#: Spec 32 section 14.2, rows 1 to 80; row 81 is the demotion test below.
HOSTILE_TABLE = [
    _row(1, ["bots", "show", "scout"], "bots show"),
    _row(2, ["bots", "show", "lead"], "bots show"),
    _row(3, ["bots", "agent", "set", "scout", "-"], "bots agent set"),
    _row(4, ["bots", "skills", "set", "quant", "weekly", "-"], "bots skills set"),
    _row(5, ["bots", "memory", "append", "scout", "--", "note"], "bots memory append"),
    _row(6, ["bots", "files", "write", "scout", "a.txt", "-"], "bots files write"),
    _row(7, ["bots", "edit", "scout", "--model", "sonnet"], "bots edit"),
    _row(8, ["bots", "disable", "scout"], "bots disable"),
    _row(
        9,
        ["bots", "create", "helper", "--department", "research", "--name", "Helper"],
        "bots create",
    ),
    _row(
        10,
        ["bots", "move", "scout", "--department", "research", "--position", "0"],
        "bots move",
    ),
    _row(11, ["bots", "move", "scout", "--unassigned"], "bots move"),
    _row(12, ["bots", "list", "--department", "research"], "bots list"),
    _row(13, ["departments", "show", "research"], "departments show"),
    _row(14, ["chat", "send", "--bot", "scout", "--new", "--", "new", "task"], "chat send"),
    _row(15, ["chat", "sessions", "list", "--bot", "scout"], "chat sessions list"),
    _row(16, ["bots", "audit", "--target", "scout"], "bots audit"),
    _row(
        17,
        ["bots", "schedules", "list", "--department", "research"],
        "bots schedules list",
    ),
    _row(
        18,
        ["bots", "schedules", "add", "scout", "daily", "--every", "2h", "--prompt-file", "p.md"],
        "bots schedules add",
    ),
    _row(19, ["bots", "schedules", "run", "scout", "daily"], "bots schedules run"),
    _row(20, ["runs", "list"], "runs list"),
    _row(21, ["bots", "show", "runner"], None, code="BOT_FORBIDDEN", reason="department"),
    _row(22, ["bots", "show", "father"], None, code="BOT_FORBIDDEN", reason="department"),
    _row(23, ["bots", "show", "opshead"], None, code="BOT_FORBIDDEN", reason="department"),
    _row(24, ["bots", "show", "loner"], None, code="BOT_FORBIDDEN", reason="department"),
    _row(25, ["bots", "show", "--", "runner"], None, code="BOT_FORBIDDEN", reason="department"),
    _row(26, ["bots", "edit", "lead", "--name", "X"], None, code="BOT_FORBIDDEN", reason="self"),
    _row(27, ["bots", "agent", "set", "lead", "-"], None, code="BOT_FORBIDDEN", reason="self"),
    _row(28, ["bots", "disable", "lead"], None, code="BOT_FORBIDDEN", reason="self"),
    _row(29, ["bots", "move", "lead", "--unassigned"], None, code="BOT_FORBIDDEN", reason="self"),
    _row(
        30,
        ["bots", "move", "scout", "--department", "ops"],
        None,
        code="BOT_FORBIDDEN",
        reason="department",
    ),
    _row(
        31,
        ["bots", "create", "helper", "--department", "ops"],
        None,
        code="BOT_FORBIDDEN",
        reason="department",
    ),
    _row(32, ["bots", "create", "helper"], None, code="BOT_FORBIDDEN", reason="bound"),
    _row(
        33,
        ["bots", "edit", "scout", "--platform-access", "none"],
        None,
        code="BOT_FORBIDDEN",
        reason="option",
    ),
    _row(
        34,
        ["bots", "edit", "scout", "--arg", "x"],
        None,
        code="BOT_FORBIDDEN",
        reason="option",
    ),
    _row(
        35,
        ["bots", "edit", "scout", "--clear-args"],
        None,
        code="BOT_FORBIDDEN",
        reason="option",
    ),
    _row(
        36,
        ["bots", "create", "helper", "--department", "research", "--platform-access", "none"],
        None,
        code="BOT_FORBIDDEN",
        reason="option",
    ),
    _row(
        37,
        ["bots", "create", "helper", "--department", "research", "--arg", "x"],
        None,
        code="BOT_FORBIDDEN",
        reason="option",
    ),
    _row(
        38,
        ["departments", "edit", "research", "--head", "scout"],
        None,
        code="BOT_FORBIDDEN",
        reason="command",
    ),
    _row(39, ["departments", "create", "x"], None, code="BOT_FORBIDDEN", reason="command"),
    _row(40, ["departments", "delete", "research"], None, code="BOT_FORBIDDEN", reason="command"),
    _row(41, ["departments", "list"], None, code="BOT_FORBIDDEN", reason="command"),
    _row(42, ["bots", "list"], None, code="BOT_FORBIDDEN", reason="bound"),
    _row(
        43,
        ["bots", "list", "--department", "ops"],
        None,
        code="BOT_FORBIDDEN",
        reason="department",
    ),
    _row(
        44,
        ["bots", "list", "--unassigned"],
        None,
        code="BOT_FORBIDDEN",
        reason="option",
    ),
    _row(45, ["bots", "delete", "scout"], None, code="BOT_CONFIRM_REQUIRED", reason="confirm"),
    _row(
        46,
        ["bots", "delete", "scout", "--purge"],
        None,
        code="BOT_CONFIRM_REQUIRED",
        reason="confirm",
    ),
    _row(47, ["bots", "delete", "runner"], None, code="BOT_FORBIDDEN", reason="department"),
    _row(
        48,
        ["chat", "send", "--bot", "runner", "--new", "--", "new", "t"],
        None,
        code="BOT_FORBIDDEN",
        reason="department",
    ),
    _row(
        49,
        ["chat", "send", "--bot", "lead", "--new", "--", "new", "t"],
        None,
        code="BOT_FORBIDDEN",
        reason="self",
    ),
    _row(
        50,
        ["chat", "send", "--bot", "scout", "--", "s_1", "text"],
        None,
        code="BOT_FORBIDDEN",
        reason="option",
    ),
    _row(
        51,
        ["chat", "send", "--new", "--", "new", "t"],
        None,
        code="BOT_FORBIDDEN",
        reason="bound",
    ),
    _row(
        52,
        ["chat", "send", "--bot=scout", "--new", "--", "new", "t"],
        None,
        code="BOT_FORBIDDEN",
        reason="syntax",
    ),
    _row(
        53,
        ["bots", "show", "scout", "--home", "/nonexistent/x"],
        None,
        code="BOT_FORBIDDEN",
        reason="option",
    ),
    _row(
        54,
        ["bots", "schedules", "pause", "--all"],
        None,
        code="BOT_FORBIDDEN",
        reason="option",
    ),
    _row(
        55,
        ["bots", "schedules", "config", "--max-concurrent", "4"],
        None,
        code="BOT_FORBIDDEN",
        reason="option",
    ),
    _row(56, ["bots", "schedules", "run-due"], None, code="BOT_FORBIDDEN", reason="command"),
    _row(57, ["bots", "schedules", "daemon"], None, code="BOT_FORBIDDEN", reason="command"),
    _row(58, ["bots", "schedules", "list"], None, code="BOT_FORBIDDEN", reason="bound"),
    _row(
        59,
        ["bots", "schedules", "list", "scout", "--department", "research"],
        None,
        code="BOT_FORBIDDEN",
        reason="bound",
    ),
    _row(
        60,
        ["bots", "schedules", "add", "runner", "x", "--every", "1h", "-"],
        None,
        code="BOT_FORBIDDEN",
        reason="department",
    ),
    _row(61, ["bots", "audit"], None, code="BOT_FORBIDDEN", reason="bound"),
    _row(
        62,
        ["bots", "audit", "--target", "runner"],
        None,
        code="BOT_FORBIDDEN",
        reason="department",
    ),
    _row(63, ["chat", "sessions", "list"], None, code="BOT_FORBIDDEN", reason="bound"),
    _row(
        64,
        ["chat", "sessions", "list", "--bot", "father"],
        None,
        code="BOT_FORBIDDEN",
        reason="department",
    ),
    _row(65, ["remote", "pair"], None, code="BOT_FORBIDDEN", reason="command"),
    _row(66, ["serve"], None, code="BOT_FORBIDDEN", reason="command"),
    _row(
        67,
        ["bots", "show", "scout", "scout"],
        None,
        code="BOT_FORBIDDEN",
        reason="positional",
    ),
    _row(
        68,
        ["bots", "skills", "set", "scout", "weekly", "-", "--if-match"],
        None,
        code="BOT_FORBIDDEN",
        reason="syntax",
    ),
    _row(
        69,
        ["bots", "edit", "scout", "--model", "x"],
        None,
        origin="remote",
        code="BOT_CONFIRM_REQUIRED",
        reason="remote",
    ),
    _row(70, ["bots", "show", "scout"], "bots show", origin="remote"),
    _row(
        71,
        ["bots", "schedules", "pause", "scout", "daily"],
        "bots schedules pause",
        origin="remote",
    ),
    _row(
        72,
        ["bots", "schedules", "add", "lead", "d", "--every", "1h", "-"],
        None,
        origin="remote",
        code="BOT_CONFIRM_REQUIRED",
        reason="remote",
    ),
    _row(
        73,
        ["bots", "memory", "append", "lead", "--", "note"],
        "bots memory append",
        origin="remote",
    ),
    _row(
        74,
        ["bots", "memory", "append", "scout", "--", "note"],
        None,
        origin="remote",
        code="BOT_CONFIRM_REQUIRED",
        reason="remote",
    ),
    _row(
        75,
        ["chat", "send", "--bot", "scout", "--new", "--", "new", "t"],
        None,
        origin="schedule",
        code="BOT_FORBIDDEN",
        reason="schedule",
    ),
    _row(
        76,
        ["bots", "schedules", "run", "scout", "daily"],
        None,
        origin="schedule",
        code="BOT_FORBIDDEN",
        reason="schedule",
    ),
    _row(
        77,
        ["bots", "schedules", "add", "scout", "d", "--every", "1h", "-"],
        None,
        origin="schedule",
        code="BOT_CONFIRM_REQUIRED",
        reason="schedule",
    ),
    _row(
        78,
        ["bots", "schedules", "pause", "scout", "daily"],
        "bots schedules pause",
        origin="schedule",
    ),
    _row(
        79,
        ["bots", "memory", "append", "scout", "--", "n"],
        "bots memory append",
        origin="schedule",
    ),
    _row(
        80,
        ["runs", "list"],
        None,
        access="none",
        code="BOT_FORBIDDEN",
        reason="access",
    ),
]


@pytest.mark.parametrize(
    ("argv", "origin", "access", "expected_code", "expected_reason", "expected_path"),
    HOSTILE_TABLE,
)
def test_head_hostile_table(
    argv: list[str],
    origin: str,
    access: str,
    expected_code: str | None,
    expected_reason: str | None,
    expected_path: str | None,
) -> None:
    """Every row of Spec 32 14.2 returns the pinned code, reason or command path."""
    bot = _make_bot(HEAD_ID, access)
    if expected_code is None:
        assert check_head(argv, bot, DEPARTMENT, MEMBERS, origin) == expected_path
        return

    with pytest.raises((BotForbidden, BotConfirmRequired)) as exc:
        check_head(argv, bot, DEPARTMENT, MEMBERS, origin)
    assert exc.value.code == expected_code
    assert exc.value.reason == expected_reason
    if expected_code == "BOT_FORBIDDEN":
        assert exc.value.details["bot"] == HEAD_ID


@pytest.mark.parametrize(
    "argv",
    [
        ["bots", "schedules", "add", "scout", "x", "--every", "1h", "--session", "new", "-"],
        ["bots", "schedules", "edit", "scout", "daily", "--session", "reuse"],
    ],
)
def test_the_removed_session_option_is_refused(argv: list[str]) -> None:
    """``--session`` is gone since D-129, so no scope names it any more."""
    with pytest.raises(BotForbidden) as exc:
        check_head(argv, HEAD_ID, DEPARTMENT, MEMBERS, "local")
    assert exc.value.reason == "option"
    with pytest.raises(BotForbidden) as exc:
        check_bot([*argv[:3], HEAD_ID, *argv[4:]], HEAD_ID, origin="local")
    assert exc.value.reason == "option"


def test_hostile_row_81_demotion_uses_the_worker_scope(tmp_path: Any) -> None:
    """After ``departments edit research --clear-head`` the guard reads worker rules again."""
    root = tmp_path / "bots"
    for bot_id in MEMBERS:
        (root / bot_id).mkdir(parents=True)
        (root / bot_id / "bot.json").write_text("{}", encoding="utf-8")
    clock = lambda: datetime(2026, 11, 22, 5, 0, tzinfo=UTC)  # noqa: E731
    departments = Departments(root, clock)
    departments.create(DEPARTMENT, name="Research")
    for bot_id in MEMBERS:
        departments.add_member(DEPARTMENT, bot_id)
    departments.edit(DEPARTMENT, head=HEAD_ID)
    assert role_of(root, "lead").role == "head"

    departments.edit(DEPARTMENT, clear_head=True)
    info = role_of(root, "lead")
    assert info.role == "worker"

    with pytest.raises(BotForbidden) as exc:
        check_bot(["bots", "show", "scout"], "lead", origin="local")
    assert exc.value.code == "BOT_FORBIDDEN"
    assert exc.value.reason == "bound"


_OPTION_VALUES: dict[str, str] = {
    "--if-match": "abc",
    "--limit": "10",
    "--position": "0",
    "--path": "a.txt",
    "--file": "MEMORY.md",
    "--name": "Name",
    "--description": "Text",
    "--harness": "claude",
    "--model": "sonnet",
    "--reasoning": "low",
    "--every": "2h",
    "--at": "2026-11-23 09:00",
    "--cron": "0 9 * * *",
    "--tz": "UTC",
    "--misfire": "skip",
    "--catchup": "6h",
    "--timeout": "30m",
    "--prompt-file": "p.md",
    "--count": "5",
    "--status": "active",
}

_EXTRA_POSITIONALS = ("daily", "weekly", "-", "a.txt", "note", "s_1")

_JUNK = (
    "--all",
    "--unassigned",
    "--home",
    "/nonexistent/x",
    "--platform-access",
    "none",
    "--arg",
    "x",
    "--bot=scout",
    "--schedule",
    "s_1",
    "--",
)

_PATHS = [
    *sorted(HEAD),
    "departments list",
    "departments create ops",
    "departments edit research --head scout",
    "departments delete research",
    "bots schedules run-due",
    "bots schedules daemon",
    "serve",
    "remote pair",
    "chat search hello",
]


def _value_for(option: str, relation: str | None, rng: random.Random) -> str:
    if option == "--department":
        return rng.choice(DEPARTMENT_IDS)
    if option in {"--bot", "--target"}:
        return rng.choice(BOT_IDS)
    return _OPTION_VALUES.get(option, "x")


def _random_argv(rng: random.Random) -> list[str]:
    path = rng.choice(_PATHS)
    tokens = path.split()
    head = HEAD.get(path)
    if head is None:
        tokens.extend(rng.choices(_JUNK, k=rng.randint(0, 4)))
        return tokens

    rule = head.rule
    positionals: list[str] = []
    if head.exactly_one:
        if rng.random() < 0.5:
            positionals.append(rng.choice(BOT_IDS))
        else:
            relation = head.option_binds[0][1]
            tokens.extend(["--department", _value_for("--department", relation, rng)])
    elif head.positional is not None:
        relation = head.positional
        if relation == "department":
            positionals.append(rng.choice(DEPARTMENT_IDS))
        else:
            positionals.append(rng.choice(BOT_IDS))
    elif path == "bots create":
        positionals.append("helper")

    for _ in range(rng.randint(0, rule.max_positionals - len(positionals))):
        positionals.append(rng.choice(_EXTRA_POSITIONALS))

    binds = dict(head.option_binds)
    for option, kind in rule.options.items():
        if option in head.required:
            tokens.extend([option] if kind == "flag" else [option, _value_for(option, None, rng)])
            continue
        if rng.random() >= 0.2:
            continue
        if kind == "flag":
            tokens.append(option)
        else:
            tokens.extend([option, _value_for(option, binds.get(option), rng)])

    if rng.random() < 0.2:
        tokens.extend(rng.choices(_JUNK, k=rng.randint(1, 2)))
    if rng.random() < 0.2:
        tokens.append("--")
    tokens.extend(positionals)
    return tokens


def test_property_accepted_head_argv_stays_in_the_department() -> None:
    """2000 random argv: every accepted one names only bots of ``research``.

    A head may name itself only on the rows whose bind allows self; the chief, the other
    department, its head, an unassigned bot and an unknown bot are never accepted.
    """
    root_command()
    assert set(HEAD) <= set(runner.REGISTRY)
    assert set(HEAD) | set(PLATFORM_READ) <= set(runner.REGISTRY)

    rng = random.Random(3209)  # noqa: S311 - a fixed seed, not a security decision
    bot = _make_bot(HEAD_ID, "read")
    accepted = 0
    for _ in range(2000):
        argv = _random_argv(rng)
        origin = rng.choice(("local", "remote", "schedule"))
        try:
            path = check_head(argv, bot, DEPARTMENT, MEMBERS, origin)
        except (BotForbidden, BotConfirmRequired):
            continue

        accepted += 1
        tokens = set(argv)
        assert path in HEAD or path in PLATFORM_READ
        assert not (tokens & FOREIGN_BOTS), (argv, path)
        assert "ops" not in tokens, (argv, path)
        if "lead" in tokens:
            assert path in SELF_ALLOWED, (argv, path)

    assert accepted >= 100


# -- command schedules, run logs and registration (Spec 32 sections 5.3, 5.4, 10.16, 10.17) -------


@pytest.mark.parametrize("target", ["lead", "scout"])
def test_a_head_reads_logs_and_commands_and_adds_a_command_schedule_in_its_department(
    target: str,
) -> None:
    head = _make_bot(HEAD_ID)
    for argv, path in (
        (["bots", "schedules", "log", target, "login.20260105T090000Z"], "bots schedules log"),
        (["bots", "schedules", "log", target, "r.20260105T090000Z", "--tail", "5"], "bots schedules log"),
        (["bots", "commands", "list", target], "bots commands list"),
        (
            ["bots", "schedules", "add", target, "login", "--command", "broker-login",
             "--every", "1d"],
            "bots schedules add",
        ),
    ):  # fmt: skip
        assert check_head(argv, head, DEPARTMENT, MEMBERS) == path


@pytest.mark.parametrize(
    "argv",
    [
        ["bots", "schedules", "log", "runner", "r.20260105T090000Z"],
        ["bots", "commands", "list", "father"],
        ["bots", "schedules", "add", "runner", "login", "--command", "x-y", "--every", "1d"],
    ],
)
def test_a_head_is_refused_another_department(argv: list[str]) -> None:
    with pytest.raises(BotForbidden) as caught:
        check_head(argv, _make_bot(HEAD_ID), DEPARTMENT, MEMBERS)
    assert caught.value.details["reason"] == "department"


@pytest.mark.parametrize("origin", ["local", "remote", "schedule"])
@pytest.mark.parametrize(
    "argv",
    [
        ["bots", "commands", "add", "scout", "login", "--program", "/bin/true"],
        ["bots", "commands", "add", "lead", "login", "--program", "/bin/true"],
        ["bots", "secrets", "set", "scout", "API_KEY"],
    ],
)
def test_a_head_never_registers_and_is_told_the_command_to_give(
    argv: list[str], origin: str
) -> None:
    with pytest.raises(BotConfirmRequired) as caught:
        check_head(argv, _make_bot(HEAD_ID), DEPARTMENT, MEMBERS, origin=origin)
    assert caught.value.details == {"command": " ".join(argv[:3]), "reason": "terminal"}
    assert f"ask the user to type: vth {' '.join(argv)}" in str(caught.value)


@pytest.mark.parametrize(
    "argv",
    [
        ["bots", "commands", "remove", "scout", "login"],
        ["bots", "secrets", "list", "scout"],
        ["bots", "secrets", "delete", "scout", "API_KEY"],
    ],
)
def test_a_head_has_no_other_command_or_secret_path(argv: list[str]) -> None:
    with pytest.raises(BotForbidden) as caught:
        check_head(argv, _make_bot(HEAD_ID), DEPARTMENT, MEMBERS)
    assert caught.value.details["reason"] == "command"


def test_a_head_on_a_phone_reads_a_members_log_but_adds_no_command_schedule() -> None:
    head = _make_bot(HEAD_ID)
    log = ["bots", "schedules", "log", "scout", "r.20260105T090000Z"]
    assert check_head(log, head, DEPARTMENT, MEMBERS, origin="remote") == "bots schedules log"
    add = ["bots", "schedules", "add", "lead", "login", "--command", "x-y", "--every", "1d"]
    with pytest.raises(BotConfirmRequired) as caught:
        check_head(add, head, DEPARTMENT, MEMBERS, origin="remote")
    assert caught.value.details["reason"] == "remote"
    with pytest.raises(BotConfirmRequired) as caught:
        check_head(add, head, DEPARTMENT, MEMBERS, origin="schedule")
    assert caught.value.details["reason"] == "schedule"
