"""Who may make ``vth`` read a file by a path it names (issues 456 and 458).

``--source FILE``, every ``@file`` of the two shared option readers (``--config``,
``--sectors``, ``--risk``, ``data query --filters``, ``data download --legs``, ``--selection``,
``alphas new --data``), the optimize experiment file with its ``source`` key and the file of
``data import FILE`` are read only on a person's own local call: the command line of a process
that leads the foreground of its terminal, with no gateway call and no ``VT_BOT_ID``. The
gateway (web, TUI), the server, bots and programs that start ``vth`` are refused before the
file is touched, with no file content, before the alpha runs and before a run or a dataset is
stored. Inline JSON and ``-`` (stdin) keep working for every caller. Since issue 459 the
``--risk @FILE`` of ``live run`` and ``signal`` follows the same rule (its other reads are in
``test_caller_file_reads.py``).
"""

from __future__ import annotations

import base64
import builtins
import io
import json
import os
import sqlite3
import subprocess
import sys
from collections.abc import Callable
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

DATASET = "fr_panel"
PROFILE = "fr_spot"
SYMBOLS = ("AAA", "BBB", "CCC")
BARS = 40
MARKER = "s3cret-fr-cell"
REFUSED = "cannot name a file here"
CONFIG = {"initial_cash": 10000.0, "fill_at": "NEXT_OPEN", "slippage_bps": 0.0, "check": False}

ALPHAS = """
from vector_trading import register_alpha


@register_alpha(name="fr_hold")
def fr_hold(df, w: float = 0.3):
    return df["close"] * 0.0 + w


@register_alpha(name="fr_boom")
def fr_boom(df, w: float = 0.3):
    raise RuntimeError("the alpha ran")
"""

# An alpha file given to --source. Run, it says so; read, its text holds MARKER.
SOURCE = f"""
# {MARKER}
from vector_trading import register_alpha


@register_alpha(name="fr_src")
def fr_src(df):
    raise RuntimeError("the alpha ran: {MARKER}")
"""

GOOD_SOURCE = """
from vector_trading import register_alpha


@register_alpha(name="fr_src")
def fr_src(df, w: float = 0.2):
    return df["close"] * 0.0 + w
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


def _panel_csv() -> str:
    lines = ["datetime,symbol,open,high,low,close,volume"]
    for day in range(BARS):
        month, date = (1, day + 1) if day < 31 else (2, day - 30)
        stamp = f"2026-{month:02d}-{date:02d}T00:00:00Z"
        for i, symbol in enumerate(SYMBOLS):
            price = 100.0 * (1.0 + 0.01 * (i + 1)) ** day
            lines.append(f"{stamp},{symbol},{price},{price * 1.01},{price * 0.99},{price},1e9")
    return "\n".join(lines) + "\n"


@pytest.fixture
def home(tmp_path: Path) -> Path:
    for name in ("data", "alphas", "profiles"):
        (tmp_path / name).mkdir()
    panel = pl.read_csv(io.StringIO(_panel_csv())).with_columns(
        pl.col("datetime").str.to_datetime(time_zone="UTC")
    )
    panel.write_parquet(tmp_path / "data" / f"{DATASET}.parquet")
    (tmp_path / "alphas" / "fr_alphas.py").write_text(ALPHAS)
    (tmp_path / "profiles" / f"{PROFILE}.yaml").write_text(PROFILE_YAML)
    return tmp_path


def _settings(home: Path) -> Settings:
    return Settings(
        home=home, data_dir=home / "data", alphas_dir=home / "alphas",
        profiles_dir=home / "profiles", db_path=home / "data" / "vt.sqlite", max_jobs=1,
        max_upload_mb=10,
    )  # fmt: skip


def _runs(home: Path) -> int:
    path = home / "data" / "vt.sqlite"
    if not path.exists():
        return 0
    conn = sqlite3.connect(path)
    try:
        return int(conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0])
    except sqlite3.OperationalError:
        return 0
    finally:
        conn.close()


def _stored_config(home: Path) -> dict[str, Any]:
    conn = sqlite3.connect(home / "data" / "vt.sqlite")
    try:
        row = conn.execute("SELECT config_json FROM runs ORDER BY rowid DESC LIMIT 1").fetchone()
    finally:
        conn.close()
    loaded: dict[str, Any] = json.loads(row[0])
    return loaded


RUN = ("-a", "fr_hold", "-d", DATASET, "-p", PROFILE)
BOOM = ("-a", "fr_boom", "-d", DATASET, "-p", PROFILE)
INLINE = ("--config", json.dumps(CONFIG))
SRC = ("-a", "fr_src", "-d", DATASET)
PAPER = ("paper", "start", "-a", "fr_boom", "-p", PROFILE, "--feed", f"dataset:{DATASET}",
         "--max-order-value", "1000")  # fmt: skip


@dataclass(frozen=True)
class Case:
    """One limited read: ``argv(word)`` puts the file word (``@path`` or ``path``) in place."""

    id: str
    name: str
    secret: str  # the file's text when a refused caller names it; it holds MARKER
    argv: Callable[[str], list[str]]
    word: Callable[[Path], str] = lambda p: f"@{p}"
    joined: Callable[[str], list[str]] | None = None  # the one-word --opt=VALUE form


def _yaml_secret() -> str:
    return f"{MARKER}: 1\n"


def _json_secret() -> str:
    return json.dumps({MARKER: 1})


def _panel_secret() -> str:
    """A valid panel whose one symbol is MARKER: imported, every answer about it shows MARKER."""
    return _panel_csv().replace(SYMBOLS[0], MARKER)


def _opt_experiment(word: str) -> list[str]:
    return ["optimize", "--config", word]


CASES = [
    Case(
        "backtest-source",
        "src.py",
        SOURCE,
        lambda w: ["backtest", *SRC, "-p", PROFILE, *INLINE, "--source", w],
        word=str,
        joined=lambda w: ["backtest", *SRC, f"--source={w}"],
    ),
    Case(
        "check-source",
        "src.py",
        SOURCE,
        lambda w: ["check", *SRC, "-s", w],
        word=str,
        joined=lambda w: ["check", *SRC, f"-s{w}"],
    ),
    Case(
        "backtest-config",
        "cfg.json",
        _json_secret(),
        lambda w: ["backtest", *BOOM, "--config", w],
        joined=lambda w: ["backtest", *BOOM, f"--config={w}"],
    ),
    Case(
        "compare-config-yaml",
        "cfg.yaml",
        _yaml_secret(),
        lambda w: ["compare", *BOOM, "--benchmark", "none", "--config", w],
    ),
    Case(
        "backtest-sectors",
        "sectors.json",
        _json_secret(),
        lambda w: ["backtest", *BOOM, *INLINE, "--sectors", w],
        joined=lambda w: ["backtest", *BOOM, *INLINE, f"--sectors={w}"],
    ),
    Case(
        "compare-risk",
        "risk.json",
        _json_secret(),
        lambda w: ["compare", *BOOM, *INLINE, "--benchmark", "none", "--risk", w],
    ),
    Case(
        "optimize-risk-yaml",
        "risk.yaml",
        _yaml_secret(),
        lambda w: ["optimize", *BOOM, *INLINE, "-g", "w=[0.3]", "--risk", w],
        joined=lambda w: ["optimize", *BOOM, *INLINE, "-g", "w=[0.3]", f"--risk={w}"],
    ),
    Case(
        "optimize-sectors",
        "sectors.yaml",
        _yaml_secret(),
        lambda w: ["optimize", *BOOM, *INLINE, "-g", "w=[0.3]", "--sectors", w],
    ),
    Case(
        "paper-start-config",
        "cfg.json",
        _json_secret(),
        lambda w: [*PAPER, "--config", w],
    ),
    Case(
        "paper-start-sectors",
        "sectors.json",
        _json_secret(),
        lambda w: [*PAPER, "--sectors", w],
    ),
    Case(
        "paper-start-risk",
        "risk.yaml",
        _yaml_secret(),
        lambda w: [*PAPER, "--risk", w],
    ),
    Case("optimize-experiment", "exp.yaml", _yaml_secret(), _opt_experiment, word=str),
    Case(
        "data-query-filters",
        "filters.json",
        _json_secret(),
        lambda w: ["data", "query", DATASET, "--filters", w],
        joined=lambda w: ["data", "query", DATASET, f"--filters={w}"],
    ),
    Case(
        "data-download-legs",
        "legs.json",
        json.dumps([{MARKER: 1}]),
        lambda w: ["data", "download", "--id", "fr_dl", "--legs", w],
    ),
    Case(
        "data-import",
        "panel.csv",
        _panel_secret(),
        lambda w: ["data", "import", w, "--id", "fr_leak"],
        word=str,
    ),
    Case(
        "ohlcv-query-selection",
        "sel.yaml",
        _yaml_secret(),
        lambda w: ["ohlcv", "query", "--selection", w],
    ),
    Case(
        "alphas-new-data",
        "recipe.json",
        _json_secret(),
        lambda w: ["alphas", "new", "fr_new", "--show", "--data", w],
    ),
]


def _secret_file(home: Path, case: Case) -> Path:
    path = home / "outside" / case.name
    path.parent.mkdir(exist_ok=True)
    path.write_text(case.secret)
    return path


def _refused(out: Any) -> None:
    assert out["ok"] is False, out
    assert out["error"]["code"] == "CONFIG_ERROR", out["error"]
    assert REFUSED in out["error"]["message"], out["error"]
    assert MARKER not in json.dumps(out)


# ---- in-process callers: the gateway, a bot, a value the person did not type ----------------


@pytest.fixture
def typed(monkeypatch: pytest.MonkeyPatch) -> Callable[[list[str]], None]:
    """Make ``argv`` this process's command line on a terminal it leads (a local call).

    The gateway and bot conditions stay real. The real terminal case is ``_local`` below.
    """
    from vector_trading.cli import runner

    def establish(argv: list[str]) -> None:
        monkeypatch.delenv("VT_BOT_ID", raising=False)
        monkeypatch.setattr(sys, "argv", ["vth", *argv])
        monkeypatch.setattr(runner, "_leads_terminal", lambda: True)

    return establish


@pytest.fixture
def touched(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every stat of a path under ``outside/``, and every open of one that is not the test
    writing its own file, while the test runs."""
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
    return seen


def _gateway(home: Path, argv: list[str]) -> dict[str, Any]:
    from vector_trading.cli import runner
    from vector_trading.cli.main import root_command

    shared = runner.Shared(_settings(home).ensure())
    return runner.run_in_process(root_command(), argv, shared=shared, stdin="")


def _invoke(home: Path, argv: list[str]) -> dict[str, Any]:
    result = CliRunner().invoke(app, [*argv, "--home", str(home), "--json"])
    out: dict[str, Any] = json.loads(result.stdout)
    return out


@pytest.mark.parametrize("case", CASES, ids=[c.id for c in CASES])
def test_the_gateway_is_refused_without_touching_the_file(
    home: Path, case: Case, typed: Callable[[list[str]], None], touched: list[str]
) -> None:
    path = _secret_file(home, case)
    argv = [*case.argv(case.word(path)), "--json"]
    missing = [*case.argv(case.word(path.with_name("missing-" + case.name))), "--json"]
    typed(argv)  # the same argv typed on this terminal: the gateway call still wins
    first = _gateway(home, argv)
    typed(missing)
    second = _gateway(home, missing)
    _refused(first)
    assert second == first  # the same answer whether the file exists or not
    assert touched == []
    assert _runs(home) == 0


@pytest.mark.parametrize("case", CASES, ids=[c.id for c in CASES])
def test_a_bot_is_refused_without_touching_the_file(
    home: Path,
    case: Case,
    typed: Callable[[list[str]], None],
    touched: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = _secret_file(home, case)
    argv = [*case.argv(case.word(path)), "--home", str(home), "--json"]
    typed(argv)
    monkeypatch.setenv("VT_BOT_ID", "father")
    _refused(_invoke(home, case.argv(case.word(path))))
    assert touched == []
    assert _runs(home) == 0


@pytest.mark.parametrize("case", CASES, ids=[c.id for c in CASES])
def test_the_value_read_must_be_the_value_typed(
    home: Path, case: Case, typed: Callable[[list[str]], None], touched: list[str]
) -> None:
    path = _secret_file(home, case)
    typed([*case.argv(case.word(path.with_name("other-" + case.name))), "--json"])
    _refused(_invoke(home, case.argv(case.word(path))))
    assert touched == []


JOINED = [c for c in CASES if c.joined is not None]


@pytest.mark.parametrize("case", JOINED, ids=[c.id for c in JOINED])
def test_the_one_word_form_is_refused(
    home: Path, case: Case, typed: Callable[[list[str]], None], touched: list[str]
) -> None:
    assert case.joined is not None
    path = _secret_file(home, case)
    argv = case.joined(case.word(path))
    typed([*argv, "--home", str(home), "--json"])
    _refused(_invoke(home, argv))
    assert touched == []


def test_the_last_repeated_value_is_the_one_checked(
    home: Path, typed: Callable[[list[str]], None], touched: list[str]
) -> None:
    secret = _secret_file(home, CASES[2])
    typed_only = home / "typed.json"
    typed_only.write_text(json.dumps(CONFIG))
    argv = ["backtest", *BOOM, "--config", f"@{typed_only}", "--config", f"@{secret}"]
    typed(["backtest", *BOOM, "--config", f"@{typed_only}", "--home", str(home), "--json"])
    _refused(_invoke(home, argv))
    assert touched == []


def test_an_experiment_source_key_needs_the_experiment_file_typed(
    home: Path, typed: Callable[[list[str]], None], touched: list[str]
) -> None:
    source = home / "outside" / "src.py"
    source.parent.mkdir()
    source.write_text(SOURCE)
    exp = home / "exp.yaml"
    exp.write_text(f"alpha: fr_src\ndata: {DATASET}\nsource: {source}\ngrid: {{}}\n")
    typed(["optimize", "--config", "other.yaml", "--source", str(source)])
    _refused(_invoke(home, ["optimize", "--config", str(exp)]))  # the key's file, not --config
    assert touched == []
    assert _runs(home) == 0


def test_the_server_gateway_route_is_refused(
    home: Path, monkeypatch: pytest.MonkeyPatch, touched: list[str]
) -> None:
    from fastapi.testclient import TestClient

    from vector_trading.server.app import create_app
    from vector_trading.services import completion

    monkeypatch.setattr(completion, "warm_up", lambda: None)
    monkeypatch.delenv("VT_SCHEDULER", raising=False)
    monkeypatch.delenv("VT_BOT_ID", raising=False)
    headers = {"Sec-Fetch-Site": "same-origin", "Host": "localhost:8000"}
    with TestClient(create_app(_settings(home).ensure(), scheduler=False)) as client:
        calls = [
            (case, [*case.argv(case.word(_secret_file(home, case))), "--json"]) for case in CASES
        ]
        touched.clear()  # the test's own writes above
        for case, argv in calls:
            answer = client.post("/api/v1/cli", json={"argv": argv}, headers=headers)
            assert MARKER not in answer.text, case.id
            _refused(answer.json())
    assert touched == []
    assert _runs(home) == 0


def test_inline_json_and_stdin_work_for_the_gateway(home: Path) -> None:
    sectors = json.dumps({"AAA": "a", "BBB": "b", "CCC": "c"})
    risk = json.dumps({"max_asset_weight": 0.5})
    argv = ["backtest", *RUN, *INLINE, "--sectors", sectors, "--risk", risk, "--json"]
    out = _gateway(home, argv)
    assert out["ok"] is True, out
    from vector_trading.cli import runner
    from vector_trading.cli.main import root_command

    shared = runner.Shared(_settings(home).ensure())
    by_stdin = runner.run_in_process(
        root_command(),
        ["backtest", "-a", "fr_src", "-d", DATASET, "-p", PROFILE, *INLINE, "-s", "-", "--json"],
        shared=shared,
        stdin=GOOD_SOURCE,
    )
    assert by_stdin["ok"] is True, by_stdin
    by_stdin = runner.run_in_process(
        root_command(), ["backtest", *RUN, "--config", "-", "--json"], shared=shared,
        stdin=json.dumps(CONFIG),
    )  # fmt: skip
    assert by_stdin["ok"] is True, by_stdin
    query = _gateway(
        home, ["data", "query", DATASET, "--filters", '[{"column":"symbol","op":"in",'
               '"value":["AAA"]}]', "--json"],
    )  # fmt: skip
    assert query["ok"] is True and query["data"]["total"] == BARS, query


# ---- data import FILE (issue 458): a refused import stores nothing, stdin keeps working ------

IMPORT = next(c for c in CASES if c.id == "data-import")


def _datasets(home: Path) -> list[str]:
    return sorted(p.name for p in (home / "data").iterdir() if p.suffix in (".csv", ".parquet"))


def _parquet_base64() -> str:
    buffer = io.BytesIO()
    pl.read_csv(io.StringIO(_panel_csv())).with_columns(
        pl.col("datetime").str.to_datetime(time_zone="UTC")
    ).write_parquet(buffer)
    return base64.b64encode(buffer.getvalue()).decode()


def _import_stdin(home: Path, word: str, dataset: str, *options: str, stdin: str) -> Any:
    from vector_trading.cli import runner
    from vector_trading.cli.main import root_command

    shared = runner.Shared(_settings(home).ensure())
    argv = ["data", "import", word, "--id", dataset, *options, "--json"]
    return runner.run_in_process(root_command(), argv, shared=shared, stdin=stdin)


def test_a_refused_import_stores_no_dataset(
    home: Path, monkeypatch: pytest.MonkeyPatch, touched: list[str]
) -> None:
    from fastapi.testclient import TestClient

    from vector_trading.server.app import create_app
    from vector_trading.services import completion

    path = _secret_file(home, IMPORT)
    argv = IMPORT.argv(str(path))
    before = _datasets(home)
    monkeypatch.setattr(completion, "warm_up", lambda: None)
    monkeypatch.delenv("VT_SCHEDULER", raising=False)
    monkeypatch.delenv("VT_BOT_ID", raising=False)
    headers = {"Sec-Fetch-Site": "same-origin", "Host": "localhost:8000"}
    touched.clear()
    _refused(_gateway(home, [*argv, "--json"]))
    with TestClient(create_app(_settings(home).ensure(), scheduler=False)) as client:
        answer = client.post("/api/v1/cli", json={"argv": [*argv, "--json"]}, headers=headers)
        assert MARKER not in answer.text
        _refused(answer.json())
        job = client.post("/api/v1/cli/stream", json={"argv": [*argv, "--json"]}, headers=headers)
        assert MARKER not in job.text
        _refused(json.loads(job.text.strip().splitlines()[-1]))
    monkeypatch.setenv("VT_BOT_ID", "father")
    _refused(_invoke(home, argv))
    assert touched == []
    assert _datasets(home) == before


@pytest.mark.parametrize("word", ["./-", "/dev/stdin", "/proc/self/fd/0"])
def test_a_standard_input_look_alike_is_a_path(home: Path, word: str) -> None:
    before = _datasets(home)
    out = _import_stdin(home, word, "fr_leak", "--filename", "p.csv", stdin=_panel_secret())
    _refused(out)
    assert _datasets(home) == before


def test_an_import_on_standard_input_works_for_the_gateway(home: Path) -> None:
    text = _import_stdin(home, "-", "fr_csv", "--filename", "p.csv", stdin=_panel_csv())
    assert text["ok"] is True, text
    assert text["data"]["rows"] == BARS * len(SYMBOLS)
    packed = _import_stdin(
        home, "-", "fr_pq", "--filename", "p.parquet", "--base64", stdin=_parquet_base64()
    )
    assert packed["ok"] is True, packed
    assert packed["data"]["rows"] == BARS * len(SYMBOLS)
    assert {"fr_csv.csv", "fr_pq.parquet"} <= set(_datasets(home))


# ---- real processes: a person's terminal, a script, a program that starts vth, a bot ----------

# Runs argv[1:] as the command line of a new terminal: the child leads its session and the
# foreground process group of a new pseudo-terminal, as a shell with job control starts it.
# Its standard output and error stay this process's pipes, so they read as with no terminal.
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


@pytest.mark.parametrize("case", CASES, ids=[c.id for c in CASES])
def test_scripts_programs_and_bots_on_a_terminal_are_refused(home: Path, case: Case) -> None:
    path = _secret_file(home, case)
    argv = case.argv(case.word(path))
    assert _script(home, "bots", "list").returncode == 0  # creates the Father bot
    for result in (
        _script(home, *argv),
        _local(home, *argv, via=(sys.executable, "-c", CHILD)),
    ):
        assert result.returncode == 1, result.stdout + result.stderr
        _refused(_envelope(result))
        assert MARKER not in result.stderr
    bot = _local(home, *argv, VT_BOT_ID="father")
    assert bot.returncode == 1, bot.stdout + bot.stderr
    if _envelope(bot)["error"]["code"] != "BOT_CONFIRM_REQUIRED":  # the bot guard asks first
        _refused(_envelope(bot))
    assert MARKER not in bot.stdout + bot.stderr
    assert _runs(home) == 0


def _write(home: Path, name: str, text: str) -> Path:
    path = home / "outside" / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(text)
    return path


def test_a_person_may_run_an_alpha_file(home: Path) -> None:
    source = _write(home, "good.py", GOOD_SOURCE)
    run = ("-a", "fr_src", "-d", DATASET, "-p", PROFILE, *INLINE)
    result = _local(home, "backtest", *run, "--source", str(source))
    assert result.returncode == 0, result.stdout + result.stderr
    assert _runs(home) == 1
    checked = _local(home, "check", "-a", "fr_src", "-d", DATASET, "-s", str(source))
    assert checked.returncode == 0, checked.stdout + checked.stderr
    assert _envelope(checked)["data"]["ok"] is True


def test_a_person_may_name_config_sectors_and_risk_files(home: Path) -> None:
    config = _write(home, "cfg.json", json.dumps({**CONFIG, "initial_cash": 12345.0}))
    sectors = _write(home, "sectors.json", json.dumps({"AAA": "x", "BBB": "x", "CCC": "y"}))
    risk = _write(home, "risk.yaml", "max_asset_weight: 0.25\n")
    files = ("--config", f"@{config}", "--sectors", f"@{sectors}", "--risk", f"@{risk}")
    result = _local(home, "backtest", *RUN, *files)
    assert result.returncode == 0, result.stdout + result.stderr
    stored = _stored_config(home)
    assert stored["config"]["initial_cash"] == 12345.0
    assert stored["sectors"] == {"AAA": "x", "BBB": "x", "CCC": "y"}
    assert stored["risk"]["max_asset_weight"] == 0.25
    yaml_config = _write(home, "cfg.yaml", "initial_cash: 23456\ncheck: false\n")
    for command, extra in (("compare", ["--benchmark", "none"]), ("optimize", ["-g", "w=[0.3]"])):
        result = _local(home, command, *RUN, *extra, "--config", f"@{yaml_config}",
                        "--sectors", f"@{sectors}", "--risk", f"@{risk}")  # fmt: skip
        assert result.returncode == 0, (command, result.stdout + result.stderr)
    paper = _local(home, "paper", "start", "-a", "fr_hold", "-p", PROFILE, "--feed",
                   f"dataset:{DATASET}", "--max-order-value", "1000", *files)  # fmt: skip
    assert paper.returncode == 0, paper.stdout + paper.stderr


def test_a_person_may_run_an_experiment_file_and_its_source_key(home: Path) -> None:
    source = _write(home, "good.py", GOOD_SOURCE)
    exp = _write(
        home, "exp.yaml",
        f"alpha: fr_src\nsource: {source}\ndata: {DATASET}\nprofile: {PROFILE}\n"
        "grid:\n  w: [0.2]\nmin_trades: 0\nbacktest:\n  check: false\n",
    )  # fmt: skip
    result = _local(home, "optimize", "--config", str(exp))
    assert result.returncode == 0, result.stdout + result.stderr
    assert _envelope(result)["data"]["failed"] == []


def test_a_person_may_name_data_and_alpha_files(home: Path) -> None:
    rows = [{"column": "symbol", "op": "in", "value": ["AAA"]}]
    filters = _write(home, "f.json", json.dumps(rows))
    query = _local(home, "data", "query", DATASET, "--filters", f"@{filters}")
    assert query.returncode == 0, query.stdout + query.stderr
    assert _envelope(query)["data"]["total"] == BARS
    recipe = _write(home, "recipe.json", json.dumps({"instruments": ["ZZFROMFILE"]}))
    new = _local(home, "alphas", "new", "fr_new", "--show", "--data", f"@{recipe}")
    assert new.returncode == 0, new.stdout + new.stderr
    assert "ZZFROMFILE" in _envelope(new)["data"]["source"]
    # Offline, the farthest a download goes: the legs file is read and checked, nothing is sent.
    legs = _write(home, "legs.json", json.dumps([{"zz_from_file": 1}]))
    download = _local(home, "data", "download", "--id", "fr_dl", "--legs", f"@{legs}")
    assert download.returncode == 1
    assert "zz_from_file" in _envelope(download)["error"]["message"]
    selection = _write(home, "sel.yaml", "interval: zz9\n")
    picked = _local(home, "ohlcv", "query", "--selection", f"@{selection}")
    assert picked.returncode == 1
    assert "'zz9'" in _envelope(picked)["error"]["message"]


def test_a_person_may_import_a_data_file(home: Path) -> None:
    panel = _write(home, "panel.csv", _panel_secret())
    result = _local(home, "data", "import", str(panel), "--id", "fr_mine")
    assert result.returncode == 0, result.stdout + result.stderr
    assert MARKER in _envelope(result)["data"]["symbols"]
    assert (home / "data" / "fr_mine.csv").read_text() == _panel_secret()
    packed = home / "outside" / "panel.parquet"
    packed.write_bytes(base64.b64decode(_parquet_base64()))
    result = _local(home, "data", "import", str(packed), "--id", "fr_mine_pq")
    assert result.returncode == 0, result.stdout + result.stderr
    assert (home / "data" / "fr_mine_pq.parquet").exists()


def test_a_script_imports_on_standard_input_but_not_by_path(home: Path) -> None:
    path = _secret_file(home, IMPORT)
    before = _datasets(home)
    for result in (
        _script(home, *IMPORT.argv(str(path))),
        _local(home, *IMPORT.argv(str(path)), via=(sys.executable, "-c", CHILD)),
    ):
        assert result.returncode == 1, result.stdout + result.stderr
        _refused(_envelope(result))
        assert MARKER not in result.stderr
    assert _datasets(home) == before
    for options, stdin in (
        (("--filename", "p.csv"), _panel_csv()),
        (("--filename", "p.parquet", "--base64"), _parquet_base64()),
    ):
        done = subprocess.run(
            [VTH, "data", "import", "-", "--id", "fr_piped", *options, "--json", "--quiet"],
            input=stdin, capture_output=True, text=True, env=_env(home), cwd=home,
            start_new_session=True, timeout=300,
        )  # fmt: skip
        assert done.returncode == 0, done.stdout + done.stderr
        assert _envelope(done)["data"]["rows"] == BARS * len(SYMBOLS)


# ---- live and signal read their risk file only for a person (money path, issue 459) -----------


def _signal_capped(out: dict[str, Any]) -> None:
    assert out["ok"] is True, out
    targets = out["data"]["targets"]
    assert targets and all(t["target_weight"] <= 0.1 + 1e-9 for t in targets)
    assert any(t["raw_weight"] > 0.1 for t in targets)


def test_signal_reads_its_risk_file_only_for_a_person(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    risk = _write(home, "risk.json", json.dumps({"max_asset_weight": 0.1}))
    argv = ["signal", "-a", "fr_hold", "-d", DATASET, "-p", PROFILE, "--risk", f"@{risk}"]
    assert _script(home, "bots", "list").returncode == 0  # creates the Father bot
    person = _local(home, *argv)
    assert person.returncode == 0, person.stdout + person.stderr
    _signal_capped(_envelope(person))
    for result in (
        _script(home, *argv),
        _local(home, *argv, via=(sys.executable, "-c", CHILD)),
        _local(home, *argv, VT_BOT_ID="father"),
    ):
        assert result.returncode == 1, result.stdout + result.stderr
        _refused(_envelope(result))
    _refused(_gateway(home, [*argv, "--json"]))
    monkeypatch.setenv("VT_BOT_ID", "father")
    _refused(_invoke(home, argv))


def test_live_run_reads_its_risk_file_only_for_a_person(home: Path) -> None:
    bad = _write(home, "bad.json", "{not json")
    good = _write(home, "risk.json", json.dumps({"max_asset_weight": 0.1}))
    argv = ["live", "run", "--connector", "nosuch:acct", "-a", "fr_hold", "-d", DATASET,
            "--max-order-value", "10"]  # fmt: skip
    unread = _local(home, *argv, "--risk", f"@{bad}")
    assert unread.returncode == 1, unread.stdout + unread.stderr
    assert "--risk is not valid JSON" in _envelope(unread)["error"]["message"]
    # The file is read; the run then stops offline at the unknown connector.
    read = _local(home, *argv, "--risk", f"@{good}")
    assert _envelope(read)["error"]["code"] == "CONNECTOR_NOT_FOUND", read.stdout
    for word in (f"@{bad}", f"@{good}"):
        for result in (
            _script(home, *argv, "--risk", word),
            _local(home, *argv, "--risk", word, via=(sys.executable, "-c", CHILD)),
        ):
            assert result.returncode == 1, result.stdout + result.stderr
            _refused(_envelope(result))  # the same answer: the file was not opened
    gateway = _gateway(home, [*argv, "--risk", f"@{good}", "--json"])
    assert gateway["error"]["message"] == "'live run' is not available through the gateway."
