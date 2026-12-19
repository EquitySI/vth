"""The Father opens or writes no file it names through any blocked option (Spec 31 section 5.3)."""

from __future__ import annotations

import hashlib
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from vector_trading.cli.main import root_command
from vector_trading.services import paper
from vector_trading.services.bots.errors import BotForbidden
from vector_trading.services.bots.scopes import (
    FATHER_ALLOWED,
    check_bot,
    check_father,
    check_head,
)
from vector_trading.services.remote.errors import CommandForbidden
from vector_trading.services.remote.scopes import MOBILE, parse
from vector_trading.services.settings import load_settings
from vector_trading.services.store import Store

REPO = Path(__file__).resolve().parents[2]
RUN_ID = "r_out"
MESSAGE = "'runs export' is not allowed for bot 'father' (option)"

#: Spellings the parser reads as the ``out`` parameter. ``OUT`` stands for the file path. On main
#: the string rule caught only the two ``--out`` forms.
ACCEPTED = {
    "--out PATH": ["--out", "OUT"],
    "--out=PATH": ["--out=OUT"],
    "-o PATH": ["-o", "OUT"],
    "-oPATH": ["-oOUT"],
    "-o=PATH": ["-o=OUT"],
    "-o before the run id": ["-o", "OUT", "@RUN"],
    "-o repeated": ["-o", "OUT.first", "-o", "OUT"],
    "--out then -o": ["--out", "OUT.first", "-o", "OUT"],
    "-o after --json": ["--json", "-o", "OUT"],
}

#: Spellings the parser refuses with a usage error: abbreviated long options do not resolve.
REJECTED = {
    "--ou PATH": ["--ou", "OUT"],
    "--o=PATH": ["--o=OUT"],
    "-O PATH": ["-O", "OUT"],
    "-qo PATH (no short option q)": ["-qo", "OUT"],
}

#: After ``--`` every element is positional: the parser refuses the extra arguments.
AFTER_DD = {
    "-- -o PATH": ["--", "-o", "OUT"],
    "-- --out PATH": ["--", "--out", "OUT"],
}


def _argv(spelling: list[str], out: str) -> list[str]:
    tail = [elem.replace("OUT", out) for elem in spelling]
    if "@RUN" in tail:
        tail.remove("@RUN")
        return ["runs", "export", *tail, RUN_ID, "--what", "result"]
    return ["runs", "export", RUN_ID, "--what", "result", *tail]


# -- unit: check_father ---------------------------------------------------------------------------


@pytest.mark.parametrize("spelling", list(ACCEPTED.values()), ids=list(ACCEPTED))
def test_father_is_refused_every_accepted_spelling_of_out(spelling: list[str]) -> None:
    with pytest.raises(BotForbidden) as exc:
        check_father(_argv(spelling, "x.json"), "local")

    assert str(exc.value) == MESSAGE
    assert exc.value.details == {
        "command": "runs export",
        "reason": "option",
        "bot": "father",
        "option": "--out",
    }


@pytest.mark.parametrize("spelling", list(REJECTED.values()), ids=list(REJECTED))
def test_father_is_refused_a_tail_the_parser_cannot_read(spelling: list[str]) -> None:
    with pytest.raises(BotForbidden) as exc:
        check_father(_argv(spelling, "x.json"), "local")

    assert str(exc.value) == MESSAGE
    assert "option" not in exc.value.details


@pytest.mark.parametrize("spelling", list(AFTER_DD.values()), ids=list(AFTER_DD))
def test_father_after_double_dash_sets_no_option(spelling: list[str]) -> None:
    assert check_father(_argv(spelling, "x.json"), "local") == "runs export"


@pytest.mark.parametrize(
    "argv",
    [
        ["runs", "export", RUN_ID],
        ["runs", "export", RUN_ID, "--what", "trades", "--format", "json"],
        ["runs", "export", RUN_ID, "--what", "-o"],
        ["runs", "export", RUN_ID, "--format=json", "--json"],
    ],
)
def test_father_may_export_to_stdout(argv: list[str]) -> None:
    assert check_father(argv, "local") == "runs export"


@pytest.mark.parametrize(
    "tail",
    [["--home", "h"], ["--home=h"]],
)
def test_father_is_refused_home_on_every_allowed_command(tail: list[str]) -> None:
    for path in sorted(FATHER_ALLOWED):
        with pytest.raises(BotForbidden) as exc:
            check_father([*path.split(), *tail], "local")
        assert exc.value.details["option"] == "--home", path


def _params_of(path: str) -> dict[str, Any]:
    node = root_command()
    for word in path.split():
        node = node.commands[word]
    return {param.name: param for param in node.params}


@pytest.mark.parametrize(("path", "name"), [("runs export", "out")])
def test_father_is_refused_every_alias_the_command_declares(path: str, name: str) -> None:
    param = _params_of(path)[name]

    assert getattr(param, "envvar", None) is None
    for opt in [*param.opts, *param.secondary_opts]:
        forms = [[opt, "x"], [f"{opt}=x"]] if opt.startswith("--") else [[opt, "x"], [f"{opt}x"]]
        for form in forms:
            with pytest.raises(BotForbidden) as exc:
                check_father([*path.split(), RUN_ID, *form], "local")
            assert exc.value.details["option"] == "--out", form


@pytest.mark.parametrize("spelling", list(ACCEPTED.values()), ids=list(ACCEPTED))
def test_bot_and_head_scopes_refuse_runs_export(spelling: list[str]) -> None:
    argv = _argv(spelling, "x.json")
    bot = {"id": "scout", "platform_access": "read"}
    head = {"id": "lead", "platform_access": "read"}

    with pytest.raises(BotForbidden):
        check_bot(argv, bot)
    with pytest.raises(BotForbidden):
        check_head(argv, head, "research", ["scout"])


# -- functional: the real vth command ------------------------------------------------------------


@pytest.fixture(scope="module")
def home(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A temporary VT_HOME and HOME with the Father and one stored run."""
    root = tmp_path_factory.mktemp("bsc01")
    (root / "home").mkdir()
    done = _vth(root, ["bots", "list"], bot=None, cwd=root)
    assert done.returncode == 0, done.stderr
    store = Store(load_settings({"VT_HOME": str(root / "vt")}).ensure().db_path)
    try:
        store.create_run(RUN_ID, "backtest", {"alpha": "a"}, alpha="a", dataset="d", profile="p")
    finally:
        store.close()
    return root


# Runs argv[1:] as the command line of a new terminal: the child leads its session and the
# foreground process group of a new pseudo-terminal, as a shell with job control starts it, so
# it is a person's own local call, the only caller that may name a file (issue 459).
TERMINAL = """\
import os, pty, sys
out, err = os.dup(1), os.dup(2)
pid, fd = pty.fork()
if pid == 0:
    os.dup2(out, 1)
    os.dup2(err, 2)
    os.execv(sys.argv[1], sys.argv[1:])
os.close(out)
os.close(err)
while True:
    try:
        if not os.read(fd, 65536):
            break
    except OSError:
        break
sys.exit(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]))
"""


def _vth(
    root: Path, argv: list[str], *, bot: str | None, cwd: Path, typed: bool = False
) -> subprocess.CompletedProcess[str]:
    """``vth <argv>`` as a program starts it, or typed on a terminal with ``typed``."""
    env = {key: value for key, value in os.environ.items() if not key.startswith("VT_")}
    env["HOME"] = str(root / "home")
    env["VT_HOME"] = str(root / "vt")
    env["PYTHONPATH"] = str(REPO)
    if bot is not None:
        env["VT_BOT_ID"] = bot
    return subprocess.run(
        [
            *((sys.executable, "-c", TERMINAL) if typed else ()),
            sys.executable,
            "-m",
            "vector_trading.cli.main",
            *argv,
        ],
        env=env,
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )


def _files(*dirs: Path) -> list[Path]:
    return sorted(path for d in dirs for path in d.rglob("*"))


@pytest.fixture
def work(home: Path, tmp_path: Path) -> tuple[Path, Path]:
    """An empty working directory and an empty output directory for one call."""
    cwd = tmp_path / "cwd"
    out = tmp_path / "out"
    cwd.mkdir()
    out.mkdir()
    return cwd, out


def test_the_user_writes_the_file_with_minus_o(home: Path, work: tuple[Path, Path]) -> None:
    cwd, out = work

    done = _vth(home, _argv(["-o", "OUT"], str(out / "a.json")), bot=None, cwd=cwd, typed=True)

    assert done.returncode == 0, done.stdout + done.stderr
    assert _files(out) == [out / "a.json"]


@pytest.mark.parametrize("spelling", list(ACCEPTED.values()), ids=list(ACCEPTED))
@pytest.mark.parametrize("where", ["absolute", "relative"])
def test_the_father_writes_no_file_with_any_accepted_spelling(
    home: Path, work: tuple[Path, Path], spelling: list[str], where: str
) -> None:
    cwd, out = work
    target = str(out / "a.json") if where == "absolute" else "a.json"

    done = _vth(home, _argv(spelling, target), bot="father", cwd=cwd)

    output = done.stdout + done.stderr
    assert done.returncode == 1, output
    assert "BOT_FORBIDDEN" in output
    assert MESSAGE in output
    assert _files(cwd, out) == []


@pytest.mark.parametrize(
    "spelling",
    [*REJECTED.values(), *AFTER_DD.values()],
    ids=[*REJECTED, *AFTER_DD],
)
def test_the_father_writes_no_file_with_a_rejected_spelling(
    home: Path, work: tuple[Path, Path], spelling: list[str]
) -> None:
    cwd, out = work

    done = _vth(home, _argv(spelling, "a.json"), bot="father", cwd=cwd)

    assert done.returncode != 0
    assert _files(cwd, out) == []


# -- paper --db (BSC-02) --------------------------------------------------------------------------

#: The paper commands on ``FATHER_ALLOWED`` and the arguments each needs to run.
PAPER: dict[str, list[str]] = {
    "paper status": [],
    "paper pause": [],
    "paper resume": [],
    "paper stop": [],
    "paper table": ["equity"],
}

#: Spellings the parser reads as the ``db`` parameter. ``DB`` stands for the database path.
DB_ACCEPTED = {
    "--db PATH": ["--db", "DB"],
    "--db=PATH": ["--db=DB"],
    "--db after --json": ["--json", "--db", "DB"],
    "--db repeated": ["--db", "DB.first", "--db", "DB"],
    "--db first": ["@FIRST", "--db", "DB"],
}

#: Spellings the parser refuses: abbreviated long options and a missing value.
DB_REJECTED = {
    "--d PATH": ["--d", "DB"],
    "--d=PATH": ["--d=DB"],
    "--db without a value": ["--db"],
}

#: After ``--`` the option is a positional: no ``db`` is set and the command refuses the extras.
DB_AFTER_DD = ["--", "--db", "DB"]

ORIGINS = ["local", "remote", "schedule"]


def _paper_argv(path: str, spelling: list[str], db: str) -> list[str]:
    tail = [elem.replace("DB", db) for elem in spelling]
    if "@FIRST" in tail:
        tail.remove("@FIRST")
        return [*path.split(), *tail, *PAPER[path]]
    return [*path.split(), *PAPER[path], *tail]


def _paper_message(path: str) -> str:
    return f"'{path}' is not allowed for bot 'father' (option)"


@pytest.mark.parametrize("origin", ORIGINS)
@pytest.mark.parametrize("spelling", list(DB_ACCEPTED.values()), ids=list(DB_ACCEPTED))
@pytest.mark.parametrize("path", list(PAPER))
def test_father_is_refused_every_accepted_spelling_of_db(
    path: str, spelling: list[str], origin: str
) -> None:
    with pytest.raises(BotForbidden) as exc:
        check_father(_paper_argv(path, spelling, "x.sqlite3"), origin)

    assert str(exc.value) == _paper_message(path)
    assert exc.value.details == {
        "command": path,
        "reason": "option",
        "bot": "father",
        "option": "--db",
    }


@pytest.mark.parametrize("spelling", list(DB_REJECTED.values()), ids=list(DB_REJECTED))
@pytest.mark.parametrize("path", list(PAPER))
def test_father_is_refused_a_paper_tail_the_parser_cannot_read(
    path: str, spelling: list[str]
) -> None:
    with pytest.raises(BotForbidden) as exc:
        check_father(_paper_argv(path, spelling, "x.sqlite3"), "local")

    assert str(exc.value) == _paper_message(path)
    assert exc.value.details.get("option") in (None, "--db")


@pytest.mark.parametrize("path", list(PAPER))
def test_father_after_double_dash_sets_no_db(path: str) -> None:
    assert check_father(_paper_argv(path, DB_AFTER_DD, "x.sqlite3"), "local") == path


@pytest.mark.parametrize("path", list(PAPER))
def test_father_is_refused_every_alias_of_db(path: str) -> None:
    param = _params_of(path)["db"]

    assert getattr(param, "envvar", None) is None
    for opt in [*param.opts, *param.secondary_opts]:
        forms = [[opt, "x"], [f"{opt}=x"]] if opt.startswith("--") else [[opt, "x"], [f"{opt}x"]]
        for form in forms:
            with pytest.raises(BotForbidden) as exc:
                check_father([*path.split(), *PAPER[path], *form], "local")
            assert exc.value.details["option"] == "--db", form


@pytest.mark.parametrize(
    "argv",
    [
        ["paper", "status"],
        ["paper", "status", "--json"],
        ["paper", "pause"],
        ["paper", "resume", "--clear-breaker"],
        ["paper", "stop", "--flatten"],
        ["paper", "table", "fills", "--limit", "5"],
        ["paper", "table", "--", "--db"],
    ],
)
def test_father_may_run_paper_without_db(argv: list[str]) -> None:
    assert check_father(argv, "local") == " ".join(argv[:2])


@pytest.mark.parametrize("spelling", list(DB_ACCEPTED.values()), ids=list(DB_ACCEPTED))
@pytest.mark.parametrize("path", list(PAPER))
def test_worker_head_and_phone_scopes_refuse_paper_db(path: str, spelling: list[str]) -> None:
    argv = _paper_argv(path, spelling, "x.sqlite3")
    bot = {"id": "scout", "platform_access": "read"}
    head = {"id": "lead", "platform_access": "read"}

    with pytest.raises(BotForbidden):
        check_bot(argv, bot)
    with pytest.raises(BotForbidden):
        check_head(argv, head, "research", ["scout"])
    with pytest.raises(CommandForbidden):
        parse(argv, MOBILE)


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _foreign_db(path: Path) -> None:
    """A database that is not a paper state file: one table, one row."""
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE keep (v TEXT)")
        conn.execute("INSERT INTO keep VALUES ('x')")
    conn.close()


@pytest.fixture(scope="module")
def paper_home(home: Path) -> Path:
    """The temporary home with a paper state file at its default place."""
    settings = load_settings({"VT_HOME": str(home / "vt")}).ensure()
    with paper.connect(paper.default_db(settings)):
        pass
    return home


@pytest.mark.parametrize("spelling", [["--db", "DB"], ["--db=DB"]], ids=["--db PATH", "--db=PATH"])
@pytest.mark.parametrize("path", list(PAPER))
def test_the_father_neither_changes_nor_creates_the_chosen_db(
    paper_home: Path, work: tuple[Path, Path], path: str, spelling: list[str]
) -> None:
    cwd, out = work
    chosen = out / "foreign.sqlite3"
    _foreign_db(chosen)
    before = _digest(chosen)
    missing = out / "new" / "made.sqlite3"

    for target in (chosen, missing):
        done = _vth(paper_home, _paper_argv(path, spelling, str(target)), bot="father", cwd=cwd)
        output = done.stdout + done.stderr
        assert done.returncode == 1, output
        assert "BOT_FORBIDDEN" in output
        assert _paper_message(path) in output

    assert _digest(chosen) == before
    assert _files(cwd, out) == [chosen]


@pytest.mark.parametrize(
    "spelling",
    [*DB_REJECTED.values(), DB_AFTER_DD],
    ids=[*DB_REJECTED, "-- --db PATH"],
)
@pytest.mark.parametrize("path", list(PAPER))
def test_the_father_changes_no_db_with_a_rejected_spelling(
    paper_home: Path, work: tuple[Path, Path], path: str, spelling: list[str]
) -> None:
    cwd, out = work
    chosen = out / "foreign.sqlite3"
    _foreign_db(chosen)
    before = _digest(chosen)

    done = _vth(paper_home, _paper_argv(path, spelling, str(chosen)), bot="father", cwd=cwd)

    assert done.returncode != 0, done.stdout + done.stderr
    assert _digest(chosen) == before
    assert _files(cwd, out) == [chosen]


@pytest.mark.parametrize("path", list(PAPER))
def test_the_father_runs_paper_on_the_default_db(
    paper_home: Path, work: tuple[Path, Path], path: str
) -> None:
    cwd, out = work

    done = _vth(paper_home, [*path.split(), *PAPER[path]], bot="father", cwd=cwd)

    assert done.returncode == 0, done.stdout + done.stderr
    assert _files(cwd, out) == []


def test_the_user_still_chooses_the_db(paper_home: Path, work: tuple[Path, Path]) -> None:
    cwd, out = work
    chosen = out / "paper.sqlite3"
    with paper.connect(chosen):
        pass

    done = _vth(paper_home, ["paper", "status", "--db", str(chosen)], bot=None, cwd=cwd, typed=True)

    assert done.returncode == 0, done.stdout + done.stderr
