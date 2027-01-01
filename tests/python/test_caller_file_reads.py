"""Who may make ``vth`` read a file by a path it names: the reads of issue 459.

``signal --holdings`` and ``--risk @FILE``, ``live run --risk @FILE``, ``connectors
--fields-file`` and ``submit --order``, the positional file of ``alphas save``, ``alphas lint``,
``strategies method-check`` and the ``editor`` commands, ``data validate`` and ``data
inspect``, and every paper ``--db`` read a path only on a person's own local call
(``common.local_file``): the command line of a process that leads the foreground of its
terminal, with no gateway call and no ``VT_BOT_ID``.
The gateway, the server and its stream jobs, bots and programs that start ``vth`` are refused
before the path is touched, with no file content, no copy left in the home, no order and no
change to the connector's state. ``-`` (stdin) keeps working for every caller.

The last test walks the command registry: a parameter that can name a file and that no row
here or in the earlier caller checks covers fails it.
"""

from __future__ import annotations

import builtins
import io
import json
import os
import re
import sqlite3
import subprocess
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import polars as pl
import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from typer.testing import CliRunner

from vector_trading.cli.main import app
from vector_trading.services.settings import Settings

pytestmark = pytest.mark.integration

DATASET = "cf_panel"
PROFILE = "cf_spot"
SYMBOLS = ("AAA", "BBB")
BARS = 40
MARKER = "cf-c4nary-6e1b"
REFUSED = "cannot name a file here"
TARGET = "fake:main"
CREDENTIALS = {"api_key": "key-0123456789", "api_secret": "secret-0123456789"}
ORDER = {
    "client_order_id": "cf1",
    "symbol": "BTCUSDT",
    "side": "BUY",
    "type": "MARKET",
    "qty": "0.01",
}

ALPHA = """
from vector_trading import register_alpha


@register_alpha(name="cf_hold")
def cf_hold(df, w: float = 0.3):
    return df["close"] * 0.0 + w
"""

METHOD = """
from vector_trading import register_method


@register_method(name="cf_equal", description="Equal weight")
def method(returns, previous):
    return {member: 1 / len(returns) for member in returns}
"""

PROFILE_YAML = f"""market_id: {PROFILE}
currency: USDT
timezone: UTC
trading_sessions: ["00:00-24:00"]
trading_days_per_year: 365
allow_short: false
max_leverage: 1.0
lot_size: 0.01
min_notional: 5.0
taker_fee_bps: 10.0
"""


def _panel_csv(first: str = SYMBOLS[0]) -> str:
    lines = ["datetime,symbol,open,high,low,close,volume"]
    for day in range(BARS):
        month, date = (1, day + 1) if day < 31 else (2, day - 30)
        stamp = f"2026-{month:02d}-{date:02d}T00:00:00Z"
        for i, symbol in enumerate((first, *SYMBOLS[1:])):
            price = 100.0 * (1.0 + 0.01 * (i + 1)) ** day
            lines.append(f"{stamp},{symbol},{price},{price * 1.01},{price * 0.99},{price},1e9")
    return "\n".join(lines) + "\n"


def _settings(home: Path) -> Settings:
    return Settings(
        home=home, data_dir=home / "data", alphas_dir=home / "alphas",
        profiles_dir=home / "profiles", db_path=home / "data" / "vt.sqlite", max_jobs=1,
        max_upload_mb=10,
    )  # fmt: skip


def _cli(home: Path, *argv: str, stdin: str | None = None) -> dict[str, Any]:
    result = CliRunner().invoke(app, [*argv, "--home", str(home), "--json"], input=stdin)
    out: dict[str, Any] = json.loads(result.stdout)
    return out


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home with a panel, an alpha, a profile and an enabled fake account ``fake:main``."""
    for name in list(os.environ):
        if name.startswith("VT_CONNECTORS") or name in ("VT_CANCEL_FILE", "VT_BOT_ID"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("VT_HOME", str(tmp_path))  # the fake keeps its book under $VT_HOME
    for name in ("data", "alphas", "profiles"):
        (tmp_path / name).mkdir()
    pl.read_csv(io.StringIO(_panel_csv())).with_columns(
        pl.col("datetime").str.to_datetime(time_zone="UTC")
    ).write_parquet(tmp_path / "data" / f"{DATASET}.parquet")
    (tmp_path / "alphas" / "cf_alphas.py").write_text(ALPHA)
    (tmp_path / "profiles" / f"{PROFILE}.yaml").write_text(PROFILE_YAML)
    added = _cli(tmp_path, "connectors", "add", "fake", "--account", "main", "--env", "sandbox",
                 "--fields-file", "-", stdin=json.dumps(CREDENTIALS))  # fmt: skip
    assert added["ok"] is True, added
    assert _cli(tmp_path, "connectors", "auth", TARGET)["ok"] is True
    enabled = _cli(tmp_path, "connectors", "enable", TARGET, "--max-order-value", "1000",
                   "--caps-currency", "USDT")  # fmt: skip
    assert enabled["ok"] is True, enabled
    return tmp_path


# ---- the reads ----------------------------------------------------------------------------------


def _sqlite_secret(path: Path) -> None:
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE events (seq INTEGER, payload TEXT)")
    conn.execute("INSERT INTO events VALUES (1, ?)", (MARKER,))
    conn.commit()
    conn.close()


@dataclass(frozen=True)
class Read:
    """One limited read: ``argv(word)`` puts the file word (``path`` or ``@path``) in place."""

    id: str
    command: str  # the registered command
    param: str  # the parameter that names the file
    name: str  # the file's name under outside/
    argv: Callable[[str], list[str]]
    secret: str = ""  # the file's text; it holds MARKER
    word: Callable[[Path], str] = str
    joined: Callable[[str], list[str]] | None = None  # the one-word --opt=VALUE form
    sqlite: bool = False


SIG = ["signal", "-a", "cf_hold", "-d", DATASET, "-p", PROFILE]
LIVE = ["live", "run", "--connector", TARGET, "-a", "cf_hold", "-d", DATASET, "-p", PROFILE,
        "--max-order-value", "10"]  # fmt: skip
ADD = ["connectors", "add", "fake", "--account", "cf", "--env", "sandbox"]
PAPER = ["paper", "start", "-a", "cf_hold", "-p", PROFILE, "--feed", f"dataset:{DATASET}",
         "--max-order-value", "1000"]  # fmt: skip
AT = "1"
JSON_SECRET = json.dumps({MARKER: 1})
YAML_SECRET = f"{MARKER}: 1\n"
FIELDS_SECRET = json.dumps({"api_key": MARKER, "api_secret": MARKER})
ORDER_SECRET = json.dumps({**ORDER, "symbol": MARKER, "client_order_id": MARKER})


def _at(path: Path) -> str:
    return f"@{path}"


def _editor(kind: str) -> Read:
    return Read(
        f"editor-{kind}", f"editor {kind}", "file", "e.py",
        lambda w: ["editor", kind, w, "--line", AT, "--column", AT],
        secret=f"x = '{MARKER}'\n",
    )  # fmt: skip


def _paper_db(command: str, *head: str) -> Read:
    return Read(
        f"paper-{command}-db", f"paper {command}", "db", "state.sqlite3",
        lambda w: [*head, "--db", w], sqlite=True,
        joined=lambda w: [*head, f"--db={w}"],
    )  # fmt: skip


READS = [
    Read("signal-holdings", "signal", "holdings", "held.csv",
         lambda w: [*SIG, "--holdings", w], secret=f"{MARKER},not-a-number\n",
         joined=lambda w: [*SIG, f"--holdings={w}"]),
    Read("signal-holdings-at", "signal", "holdings", "held.csv",
         lambda w: [*SIG, "--holdings", w], secret=f"{MARKER},not-a-number\n", word=_at),
    Read("signal-risk", "signal", "risk", "risk.json", lambda w: [*SIG, "--risk", w],
         secret=JSON_SECRET, word=_at, joined=lambda w: [*SIG, f"--risk={w}"]),
    Read("signal-risk-yaml", "signal", "risk", "risk.yaml", lambda w: [*SIG, "--risk", w],
         secret=YAML_SECRET, word=_at),
    Read("live-run-risk", "live run", "risk", "risk.json", lambda w: [*LIVE, "--risk", w],
         secret=JSON_SECRET, word=_at, joined=lambda w: [*LIVE, f"--risk={w}"]),
    Read("live-run-risk-yaml", "live run", "risk", "risk.yaml", lambda w: [*LIVE, "--risk", w],
         secret=YAML_SECRET, word=_at),
    Read("connectors-add-fields", "connectors add", "fields_file", "fields.json",
         lambda w: [*ADD, "--fields-file", w], secret=FIELDS_SECRET,
         joined=lambda w: [*ADD, f"--fields-file={w}"]),
    Read("connectors-auth-fields", "connectors auth", "fields_file", "fields.json",
         lambda w: ["connectors", "auth", TARGET, "--fields-file", w], secret=FIELDS_SECRET),
    Read("connectors-test-fields", "connectors test", "fields_file", "fields.json",
         lambda w: ["connectors", "test", "fake", "--fields-file", w], secret=FIELDS_SECRET,
         joined=lambda w: ["connectors", "test", "fake", f"--fields-file={w}"]),
    Read("connectors-submit-order", "connectors submit", "order", "order.json",
         lambda w: ["connectors", "submit", TARGET, "--order", w, "--live"],
         secret=ORDER_SECRET,
         joined=lambda w: ["connectors", "submit", TARGET, f"--order={w}", "--live"]),
    Read("alphas-save", "alphas save", "file", "copied.py",
         lambda w: ["alphas", "save", "cf_copied", w], secret=f"x = '{MARKER}'\n"),
    Read("alphas-lint", "alphas lint", "file", "lint.py", lambda w: ["alphas", "lint", w],
         secret=f"x = ('{MARKER}'\n"),
    Read("strategies-method-check", "strategies method-check", "file", "method.py",
         lambda w: ["strategies", "method-check", w], secret=f"x = ('{MARKER}'\n"),
    _editor("complete"),
    _editor("hover"),
    _editor("signature"),
    Read("data-validate", "data validate", "target", "panel.csv",
         lambda w: ["data", "validate", w], secret=_panel_csv(MARKER)),
    Read("data-inspect", "data inspect", "path", "panel.csv",
         lambda w: ["data", "inspect", w], secret=_panel_csv(MARKER)),
    Read("exec-profiles-check", "exec profiles check", "file", "profile.yaml",
         lambda w: ["exec", "profiles", "check", w], secret=YAML_SECRET),
    Read("strategies-fit-file", "strategies fit", "file", "fit.yaml",
         lambda w: ["strategies", "fit", "--file", w], secret=YAML_SECRET,
         joined=lambda w: ["strategies", "fit", f"--file={w}"]),
    Read("strategies-fit-request", "strategies fit", "request_json", "fit.json",
         lambda w: ["strategies", "fit", "--request-json", w], secret=JSON_SECRET, word=_at,
         joined=lambda w: ["strategies", "fit", f"--request-json={w}"]),
    _paper_db("table", "paper", "table", "events"),
    _paper_db("status", "paper", "status"),
    _paper_db("pause", "paper", "pause"),
    _paper_db("resume", "paper", "resume"),
    _paper_db("stop", "paper", "stop"),
    _paper_db("start", *PAPER),
]  # fmt: skip
IDS = [r.id for r in READS]
JOINED = [r for r in READS if r.joined is not None]


def _secret(home: Path, read: Read, name: str | None = None) -> Path:
    path = home / "outside" / (name or read.name)
    path.parent.mkdir(exist_ok=True)
    path.unlink(missing_ok=True)  # rows may share a file name
    if read.sqlite:
        _sqlite_secret(path)
    else:
        path.write_text(read.secret)
    path.chmod(0o600)
    return path


def _state(home: Path) -> dict[str, bytes]:
    """Every file of the home outside ``outside/`` that a refused call must leave as it was:
    the connector store, the fake's book and order log, alphas, data and paper state."""
    keep = ("connectors", "alphas", "data", "profiles")
    return {
        str(p.relative_to(home)): p.read_bytes()
        for top in keep
        for p in sorted((home / top).rglob("*"))
        if p.is_file() and not p.name.startswith(_BOOKKEEPING)
    }


#: The server opens its store, and the job registry records every gateway stream (Spec 28 3.1).
_BOOKKEEPING = ("vt.sqlite", "jobs.sqlite3")


def _copies(home: Path) -> list[str]:
    """Files under the home, outside ``outside/``, that hold MARKER."""
    found = []
    for p in home.rglob("*"):
        inside = p.is_file() and "outside" not in p.relative_to(home).parts
        if inside and MARKER.encode() in p.read_bytes():
            found.append(str(p.relative_to(home)))
    return found


def _refused(out: Any) -> None:
    assert out["ok"] is False, out
    assert out["error"]["code"] == "CONFIG_ERROR", out["error"]
    assert REFUSED in out["error"]["message"], out["error"]
    assert MARKER not in json.dumps(out)
    assert "outside" not in out["error"]["message"]  # the path is not repeated


# ---- in-process callers --------------------------------------------------------------------------


@pytest.fixture
def typed(monkeypatch: pytest.MonkeyPatch) -> Callable[[list[str]], None]:
    """Make ``argv`` this process's command line on a terminal it leads (a local call)."""
    from vector_trading.cli import runner

    def establish(argv: list[str]) -> None:
        monkeypatch.delenv("VT_BOT_ID", raising=False)
        monkeypatch.setattr(sys, "argv", ["vth", *argv])
        monkeypatch.setattr(runner, "_leads_terminal", lambda: True)

    return establish


@pytest.fixture
def touched(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every stat or open of a path under ``outside/`` while the test runs (the test's own
    writes excluded)."""
    seen: list[str] = []
    writes = os.O_WRONLY | os.O_RDWR | os.O_CREAT

    def written(args: tuple[Any, ...], kwargs: dict[str, Any]) -> bool:
        mode = args[0] if args else kwargs.get("mode", kwargs.get("flags", "r"))
        if isinstance(mode, int):
            return bool(mode & writes)
        return any(c in str(mode) for c in "wax+")

    def watch(real: Callable[..., Any], opens: bool) -> Callable[..., Any]:
        def call(path: Any, *args: Any, **kwargs: Any) -> Any:
            ours = isinstance(path, str | os.PathLike) and "outside" in os.fspath(path)
            if ours and not (opens and written(args, kwargs)):
                seen.append(str(os.fspath(path)))
            return real(path, *args, **kwargs)

        return call

    for module, name, opens in ((os, "stat", False), (os, "lstat", False), (os, "open", True),
                                (io, "open", True), (builtins, "open", True)):  # fmt: skip
        monkeypatch.setattr(module, name, watch(getattr(module, name), opens))
    real_connect = sqlite3.connect

    def connect(path: Any, *args: Any, **kwargs: Any) -> Any:
        if isinstance(path, str | os.PathLike) and "outside" in os.fspath(path):
            seen.append(str(os.fspath(path)))
        return real_connect(path, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", connect)
    return seen


def _gateway(home: Path, argv: list[str], stdin: str = "") -> dict[str, Any]:
    from vector_trading.cli import runner
    from vector_trading.cli.main import root_command

    shared = runner.Shared(_settings(home).ensure())
    return runner.run_in_process(root_command(), [*argv, "--json"], shared=shared, stdin=stdin)


def _no_read(out: dict[str, Any], command: str) -> None:
    """A refusal by this check, or the gateway refusing the whole command (``gateway=False``)."""
    if out.get("error", {}).get("code") == "USAGE":
        assert out["error"]["message"] == f"'{command}' is not available through the gateway."
        return
    _refused(out)


@pytest.mark.parametrize("read", READS, ids=IDS)
def test_the_gateway_is_refused_before_the_file_is_touched(
    home: Path, read: Read, typed: Callable[[list[str]], None], touched: list[str]
) -> None:
    path = _secret(home, read)
    before = _state(home)
    argv = read.argv(read.word(path))
    missing = read.argv(read.word(path.with_name("missing-" + read.name)))
    typed([*argv, "--json"])  # the same argv typed on this terminal: the gateway call still wins
    touched.clear()
    first = _gateway(home, argv)
    typed([*missing, "--json"])
    second = _gateway(home, missing)
    _no_read(first, read.command)
    assert second == first  # the same answer whether the file exists or not
    assert touched == []
    assert _state(home) == before
    assert _copies(home) == []


@pytest.mark.parametrize("read", READS, ids=IDS)
def test_a_bot_is_refused_before_the_file_is_touched(
    home: Path,
    read: Read,
    typed: Callable[[list[str]], None],
    touched: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = _secret(home, read)
    before = _state(home)
    argv = read.argv(read.word(path))
    typed([*argv, "--home", str(home), "--json"])
    touched.clear()
    monkeypatch.setenv("VT_BOT_ID", "father")
    out = _cli(home, *argv)
    if out["error"]["code"] not in ("BOT_FORBIDDEN", "BOT_CONFIRM_REQUIRED"):  # guard first
        _refused(out)
    assert MARKER not in json.dumps(out)
    assert touched == []
    assert _state(home) == before


@pytest.mark.parametrize("read", READS, ids=IDS)
def test_the_value_read_must_be_the_value_typed(
    home: Path, read: Read, typed: Callable[[list[str]], None], touched: list[str]
) -> None:
    path = _secret(home, read)
    typed([*read.argv(read.word(path.with_name("other-" + read.name))), "--json"])
    touched.clear()
    _refused(_cli(home, *read.argv(read.word(path))))
    assert touched == []


@pytest.mark.parametrize("read", JOINED, ids=[r.id for r in JOINED])
def test_the_one_word_form_is_refused(
    home: Path, read: Read, typed: Callable[[list[str]], None], touched: list[str]
) -> None:
    assert read.joined is not None
    argv = read.joined(read.word(_secret(home, read)))
    typed([*argv, "--home", str(home), "--json"])
    touched.clear()
    _refused(_cli(home, *argv))
    assert touched == []


SPELLINGS: dict[str, Callable[[Path, Path], str]] = {
    "relative": lambda home, p: os.path.relpath(p, home / "data"),
    "dot-dot": lambda home, p: str(home / "data" / ".." / "outside" / p.name),
    "tilde": lambda home, p: f"~/outside/{p.name}",
    "symlink": lambda home, p: str(home / "outside" / ("link-" + p.name)),
    "fifo": lambda home, p: str(home / "outside" / ("fifo-" + p.name)),
    "proc": lambda home, p: "/proc/self/environ",
}
SPELLED = [
    r
    for r in READS
    if r.id
    in (
        "signal-holdings",
        "connectors-submit-order",
        "alphas-lint",
        "paper-table-db",
        "connectors-add-fields",
    )
]


@pytest.mark.parametrize("spelling", SPELLINGS, ids=list(SPELLINGS))
@pytest.mark.parametrize("read", SPELLED, ids=[r.id for r in SPELLED])
def test_every_spelling_of_a_path_is_refused_unopened(
    home: Path, read: Read, spelling: str, touched: list[str]
) -> None:
    path = _secret(home, read)
    (home / "outside" / ("link-" + read.name)).symlink_to(path)
    os.mkfifo(home / "outside" / ("fifo-" + read.name))  # opening it would hang the test
    word = SPELLINGS[spelling](home, path)
    touched.clear()
    out = _gateway(home, read.argv(word))
    _refused(out)
    assert "HOME=" not in json.dumps(out) and "PATH=" not in json.dumps(out)
    assert touched == []


def test_the_server_routes_are_refused(
    home: Path, monkeypatch: pytest.MonkeyPatch, touched: list[str]
) -> None:
    from fastapi.testclient import TestClient

    from vector_trading.server.app import create_app
    from vector_trading.services import completion

    monkeypatch.setattr(completion, "warm_up", lambda: None)
    monkeypatch.delenv("VT_SCHEDULER", raising=False)
    calls = [(read, [*read.argv(read.word(_secret(home, read))), "--json"]) for read in READS]
    before = _state(home)
    headers = {"Sec-Fetch-Site": "same-origin", "Host": "localhost:8000"}
    touched.clear()
    with TestClient(create_app(_settings(home).ensure(), scheduler=False)) as client:
        for read, argv in calls:
            answer = client.post("/api/v1/cli", json={"argv": argv}, headers=headers)
            assert MARKER not in answer.text, read.id
            _no_read(answer.json(), read.command)
            job = client.post("/api/v1/cli/stream", json={"argv": argv}, headers=headers)
            assert MARKER not in job.text, read.id
            _no_read(json.loads(job.text.strip().splitlines()[-1]), read.command)
    assert touched == []
    assert _state(home) == before
    assert _copies(home) == []


def test_standard_input_works_for_the_gateway(home: Path) -> None:
    held = _gateway(home, [*SIG, "--holdings", "-"], stdin="AAA,2\n")
    assert held["ok"] is True, held
    assert _gateway(home, [*SIG, "--risk", json.dumps({"max_asset_weight": 0.1})])["ok"] is True
    added = _gateway(home, [*ADD, "--fields-file", "-"], stdin=json.dumps(CREDENTIALS))
    assert added["ok"] is True, added
    dry = _gateway(home, ["connectors", "submit", TARGET, "--order", "-"],
                   stdin=json.dumps(ORDER))  # fmt: skip
    assert dry["ok"] is True and dry["data"]["dry_run"] is True, dry
    saved = _gateway(home, ["alphas", "save", "cf_piped", "-"], stdin=ALPHA)
    assert saved["ok"] is True, saved
    assert _gateway(home, ["alphas", "lint", "-"], stdin="x = 1\n")["ok"] is True
    hover = _gateway(home, ["editor", "hover", "-", "--line", "1", "--column", "1"],
                     stdin="x = 1\n")  # fmt: skip
    assert hover["ok"] is True, hover


# ---- real processes: a person's terminal, a script, a program that starts vth, a bot -------------

# Runs argv[1:] as the command line of a new terminal: the child leads its session and the
# foreground process group of a new pseudo-terminal, as a shell with job control starts it.
TERMINAL = """\
import os, pty, signal, sys
out, err = os.dup(1), os.dup(2)
pid, fd = pty.fork()
if pid == 0:
    os.dup2(out, 1)
    os.dup2(err, 2)
    os.execv(sys.argv[1], sys.argv[1:])
os.close(out)
os.close(err)
signal.signal(signal.SIGTERM, lambda *_: os.kill(pid, signal.SIGTERM))
while True:
    try:
        if not os.read(fd, 65536):
            break
    except OSError:
        break
sys.exit(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]))
"""

# A program that starts vth as its child, as the terminal UI and the desktop app do.
CHILD = "import subprocess, sys; sys.exit(subprocess.run(sys.argv[1:]).returncode)"

VTH = str(Path(sys.executable).parent / "vth")


def _env(home: Path, **extra: str) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("VT_") and k not in {"HOME", "XDG_CONFIG_HOME"}
    }
    return {**env, "VT_HOME": str(home), "HOME": str(home), **extra}


def _local(
    home: Path, *args: str, via: tuple[str, ...] = (), **extra: str
) -> subprocess.CompletedProcess[str]:
    """``vth <args> --json --quiet`` typed on a terminal (``via`` starts it as a child)."""
    command = [sys.executable, "-c", TERMINAL, *via, VTH, *args, "--json", "--quiet"]
    return subprocess.run(
        command, capture_output=True, text=True, env=_env(home, **extra), cwd=home,
        stdin=subprocess.DEVNULL, timeout=300,
    )  # fmt: skip


def _script(home: Path, *args: str, **extra: str) -> subprocess.CompletedProcess[str]:
    """``vth <args> --json`` started by a script in a new session: no terminal at all."""
    return subprocess.run(
        [VTH, *args, "--json", "--quiet"], capture_output=True, text=True,
        env=_env(home, **extra), cwd=home, stdin=subprocess.DEVNULL, start_new_session=True,
        timeout=300,
    )  # fmt: skip


def _envelope(result: subprocess.CompletedProcess[str]) -> Any:
    lines = [line.strip() for line in result.stdout.splitlines()]
    return json.loads([line for line in lines if line.startswith('{"ok"')][-1])


@pytest.mark.parametrize("read", READS, ids=IDS)
def test_scripts_programs_and_bots_on_a_terminal_are_refused(home: Path, read: Read) -> None:
    argv = read.argv(read.word(_secret(home, read)))
    assert _script(home, "bots", "list").returncode == 0  # creates the Father bot
    before = _state(home)
    for result in (
        _script(home, *argv),
        _local(home, *argv, via=(sys.executable, "-c", CHILD)),
    ):
        assert result.returncode == 1, result.stdout + result.stderr
        _refused(_envelope(result))
        assert MARKER not in result.stderr
    bot = _local(home, *argv, VT_BOT_ID="father")
    assert bot.returncode == 1, bot.stdout + bot.stderr
    if _envelope(bot)["error"]["code"] not in ("BOT_FORBIDDEN", "BOT_CONFIRM_REQUIRED"):
        _refused(_envelope(bot))
    assert MARKER not in bot.stdout + bot.stderr
    assert _state(home) == before
    assert _copies(home) == []


def _write(home: Path, name: str, text: str) -> Path:
    path = home / "outside" / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(text)
    path.chmod(0o600)
    return path


def test_a_person_may_name_holdings_and_risk_files_for_signal(home: Path) -> None:
    held = _write(home, "held.csv", "symbol,qty\nAAA,3\n")
    risk = _write(home, "risk.yaml", "max_asset_weight: 0.1\n")
    for words in (("--holdings", str(held)), ("--holdings", f"@{held}")):
        result = _local(home, *SIG, *words, "--risk", f"@{risk}")
        assert result.returncode == 0, result.stdout + result.stderr
        data = _envelope(result)["data"]
        assert all(t["target_weight"] <= 0.1 + 1e-9 for t in data["targets"])
        held_aaa = [i for i in data["intents"] if i["symbol"] == "AAA"]
        piped = _gateway(home, [*SIG, "--holdings", "-", "--risk", '{"max_asset_weight": 0.1}'],
                         stdin="AAA,3\n")  # fmt: skip
        assert held_aaa == [i for i in piped["data"]["intents"] if i["symbol"] == "AAA"]


def test_a_person_may_name_a_risk_file_for_live_run(home: Path) -> None:
    bad = _write(home, "bad.json", "{not json")
    result = _local(home, *LIVE, "--risk", f"@{bad}")
    assert result.returncode == 1, result.stdout + result.stderr
    assert "--risk is not valid JSON" in _envelope(result)["error"]["message"]  # it was read


def test_a_person_may_name_fields_and_order_files(home: Path) -> None:
    fields = _write(home, "fields.json", json.dumps(CREDENTIALS))
    added = _local(home, *ADD, "--fields-file", str(fields))
    assert added.returncode == 0, added.stdout + added.stderr
    authed = _local(home, "connectors", "auth", "fake:cf", "--fields-file", str(fields))
    assert authed.returncode == 0, authed.stdout + authed.stderr
    fields.chmod(0o644)
    shared = _local(home, "connectors", "auth", "fake:cf", "--fields-file", str(fields))
    assert "chmod 600" in _envelope(shared)["error"]["message"]  # the mode check is kept
    order = _write(home, "order.json", json.dumps(ORDER))
    sent = _local(home, "connectors", "submit", TARGET, "--order", str(order), "--live")
    assert sent.returncode == 0, sent.stdout + sent.stderr
    assert _envelope(sent)["data"]["ack"]["client_order_id"] == ORDER["client_order_id"]
    book = (home / "connectors" / "fake-main.fake.json").read_text()
    assert ORDER["client_order_id"] in book


def test_a_person_may_name_alpha_and_editor_files(home: Path) -> None:
    source = _write(home, "mine.py", ALPHA.replace("cf_hold", "cf_mine"))
    saved = _local(home, "alphas", "save", "cf_mine", str(source))
    assert saved.returncode == 0, saved.stdout + saved.stderr
    assert (home / "alphas" / "cf_mine.py").read_text() == source.read_text()
    linted = _local(home, "alphas", "lint", str(source))
    assert linted.returncode == 0, linted.stdout + linted.stderr
    code = _write(home, "e.py", "value = 1\nvalue\n")
    hover = _local(home, "editor", "hover", str(code), "--line", "2", "--column", "2")
    assert hover.returncode == 0, hover.stdout + hover.stderr
    for kind in ("complete", "signature"):
        done = _local(home, "editor", kind, str(code), "--line", "2", "--column", "2")
        assert done.returncode == 0, (kind, done.stdout + done.stderr)
    method = _write(home, "method.py", METHOD)
    checked = _local(home, "strategies", "method-check", str(method))
    assert checked.returncode == 0, checked.stdout + checked.stderr
    assert _envelope(checked)["data"]["ran"] is False


def test_a_person_may_validate_and_inspect_a_data_file(home: Path) -> None:
    panel = _write(home, "panel.csv", _panel_csv(MARKER))
    checked = _local(home, "data", "validate", str(panel))
    assert checked.returncode == 0, checked.stdout + checked.stderr
    inspected = _local(home, "data", "inspect", str(panel))
    assert inspected.returncode == 0, inspected.stdout + inspected.stderr
    assert _envelope(inspected)["data"]["rows"] == BARS * len(SYMBOLS)


def test_other_callers_still_validate_a_dataset_by_id(home: Path) -> None:
    result = _script(home, "data", "validate", DATASET)
    assert result.returncode == 0, result.stdout + result.stderr
    assert _envelope(result)["data"]["valid"] is True
    named = _script(home, "data", "validate", "no_such_set")
    assert _envelope(named)["error"]["code"] == "DATA_ERROR"


def test_a_person_may_name_a_paper_state_file(home: Path) -> None:
    db = home / "outside" / "mine.sqlite3"
    db.parent.mkdir(exist_ok=True)
    started = _local(home, *PAPER, "--db", str(db))
    assert started.returncode == 0, started.stdout + started.stderr
    status = _local(home, "paper", "status", "--db", str(db))
    assert status.returncode == 0, status.stdout + status.stderr
    table = _local(home, "paper", "table", "events", "--db", str(db))
    assert table.returncode == 0, table.stdout + table.stderr
    for command in ("pause", "resume", "stop"):
        done = _local(home, "paper", command, "--db", str(db))
        assert done.returncode == 0, (command, done.stdout + done.stderr)


# ---- money path: a refused read sends no order and changes no state ------------------------------


def test_a_refused_order_file_sends_nothing(home: Path) -> None:
    order = _write(home, "order.json", json.dumps(ORDER))
    argv = ["connectors", "submit", TARGET, "--order", str(order), "--live"]
    before = _state(home)
    for result in (_script(home, *argv), _local(home, *argv, via=(sys.executable, "-c", CHILD))):
        assert result.returncode == 1, result.stdout + result.stderr
        _refused(_envelope(result))
    _refused(_gateway(home, argv))
    assert _state(home) == before  # no order in the fake's book, no audit row
    assert not (home / "connectors" / "fake-main.orders.jsonl").exists()


def test_a_refused_live_risk_file_sends_nothing(home: Path) -> None:
    risk = _write(home, "risk.json", json.dumps({"max_asset_weight": 0.1}))
    argv = [*LIVE, "--risk", f"@{risk}", "--live"]
    before = _state(home)
    for result in (_script(home, *argv), _local(home, *argv, via=(sys.executable, "-c", CHILD))):
        assert result.returncode == 1, result.stdout + result.stderr
        _refused(_envelope(result))
    assert _state(home) == before
    assert not (home / "connectors" / "fake-main.orders.jsonl").exists()


SERVICE_READS = [r for r in READS if r.command in ("live run", "connectors auth",
                                                  "connectors submit")]  # fmt: skip


@pytest.mark.parametrize("read", SERVICE_READS, ids=[r.id for r in SERVICE_READS])
def test_a_refused_read_builds_no_connector_service(
    home: Path, read: Read, typed: Callable[[list[str]], None], monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.cli.commands import connectors

    built: list[str] = []

    def service(*args: Any, **kwargs: Any) -> Any:
        built.append(read.id)
        raise AssertionError("the connector service was built")

    monkeypatch.setattr(connectors, "_service", service)
    path = _secret(home, read)
    typed([*read.argv(read.word(path.with_name("other-" + read.name))), "--json"])
    _refused(_cli(home, *read.argv(read.word(path))))
    assert built == []


# ---- every parameter that can name a file is covered ---------------------------------------------

#: Parameters that can name a file, limited by earlier caller checks or not a host file. Each
#: entry is (command, parameter): the reason.
COVERED_ELSEWHERE: dict[tuple[str, str], str] = {
    **{(c, "source"): "--source FILE: common.local_file (issue 456)"
       for c in ("backtest", "check", "compare", "optimize")},
    **{(c, p): "@FILE: common._option_file (issue 456)"
       for c in ("backtest", "compare", "optimize", "paper start")
       for p in ("config", "risk", "sectors")},
    **{(c, "instruments"): "--instruments PATH: common.local_instruments (issue 355)"
       for c in ("backtest", "compare", "optimize")},
    **{(c, "profile"): "a profile path: services.profiles.profile_path (issue 433)"
       for c in ("backtest", "compare", "optimize", "paper start", "live run", "signal",
                 "data validate")},
    ("backtest", "book"): "--book FILE: common.local_file_text (NEXT-24; tests/python/test_book_cmd.py)",
    ("backtest", "book_json"): "@FILE: common._option_file (NEXT-24; tests/python/test_book_cmd.py)",
    ("optimize", "experiment"): "stdin only",
    **{(c, "fields_env_file"): "--fields-env-file PATH: common.local_file (FINAL-12; "
       "tests/cli/test_connectors_env_file.py)"
       for c in ("connectors add", "connectors auth", "connectors test")},
    ("worker", "stdio"): "a switch for its own stdin and stdout; opens no file; gateway=False (NEXT-26)",
    ("alphas new", "data"): "@FILE: common._option_file (issue 456)",
    ("alphas setup", "profile"): "a listed profile id only; any other value is a refused check (UX-08g)",
    ("alphas setup", "leg_profile"): "LEG=ID, a listed profile id only; any other is a refused check (UX11-04)",
    ("alphas save", "data"): "@FILE: common._option_file (NEXT-27; tests/python/test_alpha_universe.py)",
    ("data query", "filters"): "@FILE: common._option_file (issue 456)",
    ("data download", "legs"): "@FILE: common._option_file (issue 456)",
    ("data download", "source"): "a source id, not a file",
    ("ohlcv panel", "selection"): "@FILE: common._option_file (issue 456)",
    ("ohlcv query", "selection"): "@FILE: common._option_file (issue 456)",
    ("ohlcv delete", "selection"): "@FILE: common._option_file (issue 456)",
    **{(c, "instruments"): "a comma-separated symbol list"
       for c in ("ohlcv panel", "ohlcv query", "ohlcv delete")},
    ("data import", "source"): "PATH: common.local_file (issue 458)",
    ("data import", "filename"): "names the stdin upload; no file is read",
    ("live drift", "db"): "--db PATH: common.local_file",
    ("profiles show", "profile_id"): "services.profiles.profile_path (issue 455)",
    ("profiles validate", "file"): "services.profiles.profile_path (issue 455)",
    ("profiles init", "output"): "writes a file; gateway=False",
    ("profiles init", "extends"): "a profile id",
    ("exec profiles save", "file"): "runner._typed_local; gateway=False",
    ("exec profiles show", "name"): "an id of a stored execution profile; store.split checks it",
    ("exec profiles remove", "name"): "an id of a stored execution profile; gateway=False",
    ("exec profiles use", "profile"): "an id of a stored execution profile; store.split checks it",
    ("plugins install", "path"): "runner._typed_local; gateway=False",
    ("plugins install", "folder"): "a folder name inside a git repository; gateway=False",
    ("plugins install", "name"): "a plugin id, not a file; gateway=False",
    ("plugins js-install", "path"): "runner._typed_local; gateway=False",
    ("plugins js-install", "folder"): "a folder name inside a git repository; gateway=False",
    ("plugins catalog", "kind"): "a catalog kind (js, python, connector, profile, dataset, all)",
    ("plugins asset", "source"): "a shipped catalog source name; files.read_asset reads its cache",
    ("plugins asset", "path"): "a picture the catalog lists at that revision; files.read_asset",
    ("plugins js-file", "folder"): "a version folder name (js_plugins.VERSION_DIR) of the plugin",
    ("plugins js-file", "path"): "a file of the plugin's folder; js_plugins.read_file refuses ..",
    ("runs export", "out"): "writes a file",
    ("runs list", "query"): "text searched in the run rows; not a file (UX11-05)",
    ("chat files add", "source"): "'-' only: the file comes from stdin; any other value is refused (UX11-38)",
    ("chat files add", "name"): "a plain name inside the session folder: services.chat.files (UX11-38)",
    ("chat files add", "encoded"): "a switch: stdin holds base64 (UX11-38)",
    ("chat send", "files"): "names of files already in the session folder: services.chat.files (UX11-38)",
    ("chat harnesses set", "path"): "a program to run later, not a file read",
    **{("bots commands add", p): "runner._typed_local: only a person's own terminal; the gateway,"
       " bots and the phone are refused (FINAL-03; tests/cli/test_bot_commands_cmd.py)"
       for p in ("program", "cwd", "files")},
    ("bots commands add", "replace"): "a flag",
    ("chat harnesses set", "harness_home"): "a folder searched for a program, not a file read",
    ("tui", "binary"): "a program to run; gateway=False",
    ("sources groups", "source"): "a source id",
    ("sources symbols", "source"): "a source id",
    ("connectors add", "field"): "name=value text",
    ("connectors auth", "field"): "name=value text",
    ("connectors test", "field"): "name=value text",
    ("paper start", "new_session"): "a flag",
    ("chat send", "target"): "a session id or prompt text",
    **{(c, "if_match"): "an etag"
       for c in ("alphas save", "bots agent set", "bots files write", "bots memory set",
                 "bots shared-skills set", "bots skills set", "bots soul set")},
    **{(c, "source"): "'-' only: standard input"
       for c in ("bots agent set", "bots files write", "bots memory set",
                 "bots shared-skills set", "bots skills set", "bots soul set")},
    **{(c, p): "below the bot directory: services.bots.paths.confine (Spec 31 section 4.4)"
       for c, p in (("bots files delete", "path"), ("bots files list", "path"),
                    ("bots files read", "path"), ("bots files write", "path"),
                    ("bots memory append", "file"), ("bots memory delete", "file"),
                    ("bots memory set", "file"), ("bots memory show", "file"),
                    ("bots schedules add", "prompt_file"),
                    ("bots schedules edit", "prompt_file"))},
    ("bots files read", "base64"): "a flag",
    ("data export", "to"): "a folder to write, only on a person's terminal (tests/python/test_dataset_export.py)",
    ("data export", "stdout"): "a flag",
    ("data export", "force"): "a flag",
    ("bots files delete", "recursive"): "a flag",
    ("bots delete", "purge"): "a flag",
    ("bots audit", "target"): "a bot or department id",
    ("connectors halt", "reason"): "text",
    ("exec run", "fallback"): "an algorithm name",
    ("exec run", "algo"): "an algorithm name",
    ("exec run", "window"): "a time such as 30m",
    ("exec run", "execution_profile"): "an id of a stored execution profile; store.split checks it",
    ("strategies returns", "target"): "a symbol, e.g. BTCUSDT; not a file",
    **{(c, p): "a strategy version reference, NAME@V"
       for c, p in (("backtest", "strategy"), ("paper start", "strategy"),
                    ("strategies diff", "a"), ("strategies diff", "b"),
                    ("strategies fit", "from_version"), ("strategies reproduce", "ref"),
                    ("live run", "strategy"), ("strategies assign", "version"))},
}  # fmt: skip

#: A parameter whose name or help says it may name a file.
FILE_NAMES = {"file", "path", "db", "out", "output", "source", "fields_file", "order", "holdings",
              "prompt_file", "binary", "target", "config", "risk", "sectors", "selection",
              "legs", "filters", "data", "instruments", "experiment"}  # fmt: skip
FILE_HELP = re.compile(r"file|path|@|stdin|folder|directory|executable", re.IGNORECASE)
NOT_FILES = {"target"}  # account and session targets, checked by help below


def _parameters() -> Iterator[tuple[str, str, str]]:
    from vector_trading.cli.main import root_command

    def walk(command: Any, prefix: list[str]) -> Iterator[tuple[str, Any]]:
        if hasattr(command, "commands"):
            for name, sub in sorted(command.commands.items()):
                yield from walk(sub, [*prefix, name])
        else:
            yield " ".join(prefix), command

    for name, command in walk(root_command(), []):
        for param in command.params:
            if param.name in ("home", "json_out", "ndjson_out", "quiet"):
                continue
            yield name, str(param.name), str(getattr(param, "help", "") or "")


def test_every_parameter_that_can_name_a_file_is_covered() -> None:
    here = {(read.command, read.param) for read in READS}
    found = set()
    for command, param, help_text in _parameters():
        if param in NOT_FILES and "<connector>" in help_text:
            continue
        if param in FILE_NAMES or FILE_HELP.search(help_text):
            found.add((command, param))
    uncovered = sorted(found - here - set(COVERED_ELSEWHERE))
    assert not uncovered, (
        f"{uncovered} can name a file: add a row to READS (limited by common.local_file) or a "
        "reason to COVERED_ELSEWHERE"
    )
    stale = sorted((here | set(COVERED_ELSEWHERE)) - found)
    assert not stale, f"{stale} no longer exist; remove them"
