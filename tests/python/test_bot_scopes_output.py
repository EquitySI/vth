"""The Father writes no file through any spelling of a blocked option (Spec 31 section 5.3)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from vector_trading.cli.main import root_command
from vector_trading.services.bots.errors import BotForbidden
from vector_trading.services.bots.scopes import (
    FATHER_ALLOWED,
    check_bot,
    check_father,
    check_head,
)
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


def _vth(
    root: Path, argv: list[str], *, bot: str | None, cwd: Path
) -> subprocess.CompletedProcess[str]:
    env = {key: value for key, value in os.environ.items() if not key.startswith("VT_")}
    env["HOME"] = str(root / "home")
    env["VT_HOME"] = str(root / "vt")
    env["PYTHONPATH"] = str(REPO)
    if bot is not None:
        env["VT_BOT_ID"] = bot
    return subprocess.run(
        [sys.executable, "-m", "vector_trading.cli.main", *argv],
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

    done = _vth(home, _argv(["-o", "OUT"], str(out / "a.json")), bot=None, cwd=cwd)

    assert done.returncode == 0, done.stderr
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
