"""The JSON contract of the command line (Spec 13 sections 5, 8 and 9; Spec 20 I9).

Two checks:

- the ``data`` of each command whose schema id is in Spec 13 section 5 validates against its
  file in ``vector_trading/cli/schemas/``, on a temporary home with the sample panel;
- every registered command, run with ``--json`` from the offline argv table below, prints
  exactly one JSON document on stdout and no JSON on stderr.

Everything runs in process on a temporary home and a temporary ``HOME``. Socket connects and
binds and child processes are refused, so a command that tries the network, a server or another
program fails with an error envelope instead of reaching a venue, an account or an agent.
"""

import json
import os
import shutil
import socket
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fake_vendor import serve
from jsonschema import Draft202012Validator
from typer.testing import CliRunner

from vector_trading.cli.main import app, root_command
from vector_trading.cli.runner import REGISTRY, resolve
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.bots.paths import bots_root, lock_path

ROOT = Path(__file__).resolve().parents[2]
SCHEMAS = ROOT / "vector_trading" / "cli" / "schemas"
ALPHAS = ROOT / "alphas"
PROFILE_FILE = ROOT / "profiles" / "example_custom.yaml"
EXECUTION_PROFILE = (
    ROOT
    / "vector_trading/extensions/check_fixtures/_base/execution-profile/src"
    / "execution-profile.yaml"
)
ERROR_SCHEMA = "vt.error.v1"
RUN_ID = "<run>"
OPT_ID = "<opt>"
HOME_DIR = "<home>"

root_command()  # imports every command module, so REGISTRY is complete

CREDENTIALS = json.dumps({"api_key": "key-contract-0123", "api_secret": "contract-s3cr3t"})
ALPHA_SOURCE = (ALPHAS / "sample_momentum.py").read_text(encoding="utf-8")
EDITOR_CODE = "from vector_trading import ta\nta.ts_ema(\n"
WINDOW = "2026-01-05T09:00:00Z/2026-01-05T10:00:00Z"


class Blocked(OSError):
    """Raised by the offline guard for a socket or a child process."""


_REAL_POPEN = subprocess.Popen

#: The same refusals as :func:`guard`, run in the look-ahead check's evaluation process before
#: its own code (the bootstrap of ``check_process.child_command()``).
CHILD_GUARD = """\
import socket, subprocess
class Blocked(OSError):
    pass
def _no_network(*args, **kwargs):
    raise Blocked("the JSON contract test opens no network connection")
class _NoProcess:
    def __init__(self, *args, **kwargs):
        raise Blocked(f"the JSON contract test starts no process: {args[:1]}")
socket.create_connection = _no_network
socket.getaddrinfo = _no_network
for _name in ("connect", "connect_ex", "bind"):
    setattr(socket.socket, _name, _no_network)
subprocess.Popen = _NoProcess
"""


class _NoProcess:
    """Refuses every child process but the look-ahead check's evaluation process, which starts
    only with exactly ``check_process.child_command()`` and runs :data:`CHILD_GUARD` first."""

    def __new__(cls, *args: Any, **kwargs: Any) -> Any:
        from vector_trading.services import check_process

        argv = args[0] if args else kwargs.get("args")
        allowed = check_process.child_command()
        if type(argv) is list and argv == allowed and allowed[-2] == "-c":
            guarded = [*allowed[:-1], CHILD_GUARD + allowed[-1]]
            rest = {k: v for k, v in kwargs.items() if k != "args"}
            return _REAL_POPEN(guarded, *args[1:], **rest)
        raise Blocked(f"the JSON contract test starts no process: {args[:1]}")


def _no_network(*args: Any, **kwargs: Any) -> Any:
    raise Blocked("the JSON contract test opens no network connection")


@pytest.fixture(scope="module")
def guard() -> Iterator[pytest.MonkeyPatch]:
    """No network, no child process, and a temporary HOME without VT_ variables."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(socket, "create_connection", _no_network)
        mp.setattr(socket, "getaddrinfo", _no_network)
        mp.setattr(socket.socket, "connect", _no_network)
        mp.setattr(socket.socket, "connect_ex", _no_network)
        mp.setattr(socket.socket, "bind", _no_network)
        mp.setattr(subprocess, "Popen", _NoProcess)
        mp.setenv("NO_COLOR", "1")
        yield mp


class Cli:
    """Runs ``vth`` in process on one home."""

    def __init__(self, home: Path) -> None:
        self.home = home
        self.runner = CliRunner()

    def __call__(self, *args: str, input: str | None = None) -> Any:
        argv = [*args, "--json", "--home", str(self.home)]
        return self.runner.invoke(app, argv, input=input)

    def data(self, *args: str, input: str | None = None) -> dict[str, Any]:
        result = self(*args, input=input)
        assert result.exit_code == 0, result.stdout + result.stderr
        envelope: dict[str, Any] = json.loads(result.stdout)
        return envelope


def _fake_clock(mp: pytest.MonkeyPatch) -> None:
    """The exec runtime on a fixed time without sleeping (as in tests/cli/test_exec.py)."""
    from datetime import UTC, datetime

    from vector_trading.cli.commands import exec as exec_cmd
    from vector_trading.services.execution import FakeClock

    fake = FakeClock(datetime(2026, 1, 5, 9, 0, tzinfo=UTC))
    mp.setattr(exec_cmd, "_clock", fake)
    mp.setattr(exec_cmd, "_sleep_until", fake.sleep_until)


@pytest.fixture(scope="module")
def sample(guard: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """A home with the sample panel, the sample alpha, two runs, a bot and a fake account."""
    base = tmp_path_factory.mktemp("contract")
    home = base / "home"
    (home / "alphas").mkdir(parents=True)
    for name in list(os.environ):
        if name.startswith("VT_"):
            guard.delenv(name)
    guard.setenv("HOME", str(base))
    guard.setenv("VT_HOME", str(home))
    _fake_clock(guard)
    shutil.copy(ALPHAS / "sample_momentum.py", home / "alphas" / "sample_momentum.py")
    cli = Cli(home)
    cli.data("data", "sample", "--bars", "1200")
    run_id = cli.data("backtest", "-a", "sample_momentum", "-d", "sample_panel")["data"]["run_id"]
    opt_id = cli.data(
        "optimize", "-a", "sample_momentum", "-d", "sample_panel", "-g", "lookback=10..20:10"
    )["data"]["run_id"]
    cli.data("bots", "create", "analyst")
    cli.data(
        "connectors", "add", "fake", "--account", "main", "--env", "sandbox",
        "--fields-file", "-", input=CREDENTIALS,
    )  # fmt: skip
    cli.data("connectors", "auth", "fake:main")
    cli.data(
        "connectors",
        "enable",
        "fake:main",
        "--max-order-value",
        "100000",
        "--caps-currency",
        "USDT",
    )
    return {"home": home, "run": run_id, "opt": opt_id}


def _argv(args: tuple[str, ...], sample: dict[str, Any], home: Path) -> list[str]:
    swap = {RUN_ID: sample["run"], OPT_ID: sample["opt"]}
    return [swap.get(a, a).replace(HOME_DIR, str(home)) for a in args]


def _schema(schema_id: str) -> dict[str, Any]:
    document: dict[str, Any] = json.loads((SCHEMAS / f"{schema_id}.json").read_text("utf-8"))
    return document


def _problems(schema_id: str, envelope: Any) -> list[str]:
    validator = Draft202012Validator(_schema(schema_id))
    return [
        f"{'/'.join(map(str, e.absolute_path))}: {e.message[:200]}"
        for e in validator.iter_errors(envelope)
    ]


# -- the schema files -----------------------------------------------------------------------------


def test_the_guard_starts_only_the_exact_look_ahead_child(guard: pytest.MonkeyPatch) -> None:
    import sys

    from vector_trading.services import check_process

    exact = check_process.child_command()
    for argv in (
        [*exact, "x"],
        exact[:-1],
        [*exact[:-1], exact[-1] + "\n"],
        tuple(exact),
        [sys.executable, "-c", "pass"],
        ["true"],
    ):
        with pytest.raises(Blocked, match="starts no process"):
            subprocess.Popen(argv, stdin=subprocess.DEVNULL)
    child = subprocess.Popen(exact, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    assert isinstance(child, _REAL_POPEN)
    child.wait(timeout=60)


NET_ALPHA = """\
import socket, subprocess
from vector_trading import DataFrame, Series, register_alpha

@register_alpha(name="reaches_out")
def reaches_out(df: DataFrame, how: str = "net") -> Series:
    if how == "net":
        socket.create_connection(("127.0.0.1", 9))
    else:
        subprocess.Popen(["true"])
    return df["close"] * 0.0
"""


@pytest.mark.parametrize(("how", "refusal"), [("net", "opens no network"), ("proc", "starts no")])
def test_the_look_ahead_child_runs_under_the_same_offline_guard(
    guard: pytest.MonkeyPatch, monkeypatch: pytest.MonkeyPatch, how: str, refusal: str
) -> None:
    from vector_trading import _core
    from vector_trading.errors import AlphaError
    from vector_trading.host import registry
    from vector_trading.services import check_process

    monkeypatch.setattr(registry, "_unsafe_granted", True)
    (spec,) = registry.load_source(NET_ALPHA, "reaches_out.py", unsafe_imports=True)
    close = [1.0, 2.0, 3.0]
    panel = _core._panel_from_columns(
        {"datetime": [i * 3_600_000_000_000 for i in range(3)], "symbol": ["A"] * 3,
         "open": close, "high": close, "low": close, "close": close, "volume": close},
    )  # fmt: skip
    try:
        with pytest.raises(AlphaError, match=f"Blocked: the JSON contract test {refusal}"):
            check_process.evaluate_in_child(check_process.build_request(spec), panel, {"how": how})
    finally:
        registry.clear()


def test_every_schema_file_is_a_2020_12_schema_named_after_its_id() -> None:
    files = sorted(SCHEMAS.glob("*.json"))
    assert files
    emitted = {spec.schema for spec in REGISTRY.values()}
    for path in files:
        document = json.loads(path.read_text("utf-8"))
        Draft202012Validator.check_schema(document)
        schema_id = path.name.removesuffix(".json")
        assert document["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        assert document["title"] == schema_id
        assert document["properties"]["schema"] == {"const": schema_id}
        assert schema_id == ERROR_SCHEMA or schema_id in emitted, f"{path.name}: no command"


# -- (a) the data of each Spec 13 section 5 command validates -------------------------------------

#: Schema id -> the command that emits it on the sample home (Spec 13 section 5).
SCHEMA_RUNS: dict[str, tuple[str, ...]] = {
    "vt.backtest.v1": (
        "backtest", "-a", "sample_momentum", "-d", "sample_panel",
        "--stop-loss", "0.02", "--max-drawdown", "0.1",
    ),
    "vt.compare.v1": ("compare", "-a", "sample_momentum", "-d", "sample_panel"),
    "vt.check.v1": ("check", "-a", "sample_momentum", "-d", "sample_panel"),
    "vt.optimize.v1": (
        "optimize", "-a", "sample_momentum", "-d", "sample_panel", "-g", "lookback=10..20:5",
    ),
    "vt.runs.list.v1": ("runs", "list"),
    "vt.runs.show.v1": ("runs", "show", RUN_ID),
    "vt.alphas.list.v1": ("alphas", "list"),
    "vt.alphas.show.v1": ("alphas", "show", "sample_momentum"),
    "vt.alphas.pool.v1": ("alphas", "pool", "sample_momentum"),
    "vt.alphas.evals.v1": ("alphas", "evals"),
    "vt.alphas.auto_eval.v1": ("alphas", "auto-eval"),
    "vt.profiles.list.v1": ("profiles", "list"),
    "vt.profiles.show.v1": ("profiles", "show", "binance_spot"),
    "vt.profiles.validate.v1": ("profiles", "validate", f"{HOME_DIR}/profiles/{PROFILE_FILE.name}"),
    "vt.data.bars.v1": ("data", "bars", "sample_panel", "--symbol", "BTCUSDT", "--max-points", "20"),
    "vt.data.inspect.v1": ("data", "inspect", f"{HOME_DIR}/data/sample_panel.parquet"),
    "vt.data.validate.v1": ("data", "validate", "sample_panel"),
    "vt.data.list.v1": ("data", "list"),
    "vt.data.show.v1": ("data", "show", "sample_panel"),
    "vt.data.follow.v1": ("data", "follow", "--list"),
    # a home whose lists are saved (_seed_market_lists), and DNSE's futures, which read no network
    "vt.data.markets.v1": ("data", "markets", "list"),
    "vt.data.markets.market.v1": ("data", "markets", "set", "dnse_futures", "VN30F1M,VN30F1Q"),
    "vt.data.markets.find.v1": ("data", "markets", "find", "dnse_futures", "1q"),
    "vt.data.preview.v1": ("data", "preview", "sample_panel", "--limit", "3", "--offset", "2"),
    "vt.data.anomalies.v1": (
        "data", "anomalies", "sample_panel", "--a", "BTCUSDT", "--b", "ETHUSDT",
    ),
    "vt.signal.v1": ("signal", "-a", "sample_momentum", "-d", "sample_panel"),
    "vt.paper.status.v1": ("paper", "status"),
    "vt.exec.run.v1": (
        "exec", "run", "--account", "fake:main", "--symbol", "BTCUSDT", "--side", "buy",
        "--qty", "0.301", "--algo", "market", "--window", WINDOW, "--interval", "30m",
    ),
    "vt.exec.profile.v1": ("exec", "profiles", "show", "futures-even"),
    "vt.exec.profiles.list.v1": ("exec", "profiles", "list"),
    "vt.live.drift.v1": ("live", "drift", "fake:main"),
    "vt.ta.list.v1": ("ta", "list"),
    "vt.metrics.list.v1": ("metrics", "list"),
    "vt.version.v1": ("version",),
    # The sample home's backtest and optimization raise one run alert each; the second
    # replaces the first (one unread alert per kind and alpha), so al_2 is the one there is.
    "vt.alerts.list.v1": ("alerts", "list"),
    "vt.alerts.read.v1": ("alerts", "read", "al_2"),
    "vt.activity.list.v1": ("activity", "list"),
    "vt.activity.read.v1": ("activity", "read", "al_2"),
    "vt.usage.summary.v1": ("usage", "summary", "--by", "harness"),
}  # fmt: skip

PAPER_START = (
    "paper", "start", "-a", "sample_momentum", "--feed", "dataset:sample_panel",
    "--from", "2024-02-18", "--max-order-value", "1000000", "--quiet",
)  # fmt: skip


def test_every_schema_file_but_the_error_has_a_command_run() -> None:
    files = {p.name.removesuffix(".json") for p in SCHEMAS.glob("*.json")}
    assert files - {ERROR_SCHEMA} == set(SCHEMA_RUNS)


def _typed_on_a_terminal(monkeypatch: pytest.MonkeyPatch, argv: list[str]) -> None:
    """Make ``argv`` this process's command line on a terminal it leads: the person's own call
    that alone may name a file (issue 459). No child process may start here."""
    from vector_trading.cli import runner

    monkeypatch.delenv("VT_BOT_ID", raising=False)
    monkeypatch.setattr(sys, "argv", ["vth", *argv])
    monkeypatch.setattr(runner, "_leads_terminal", lambda: True)


@pytest.fixture
def fresh(sample: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Cli]:
    """A copy of the sample home, so that no command sees another's changes."""
    from vector_trading.host import registry

    home = tmp_path / "home"
    shutil.copytree(sample["home"], home)
    monkeypatch.setenv("VT_HOME", str(home))
    yield Cli(home)
    registry.clear()  # an alpha a command registered must not reach a later test's home


def _store_execution_profile(home: Path) -> None:
    """The execution profile of the checker's example, as ``vth exec profiles save`` stores it."""
    from vector_trading.services.execution.profiles import store
    from vector_trading.services.settings import load_settings

    data = EXECUTION_PROFILE.read_bytes().replace(b"id: demo", b"id: futures-even")
    store.publish(load_settings({"VT_HOME": str(home)}), "local", data, source={"kind": "file"})


def _seed_market_lists(home: Path) -> None:
    """The symbol list file of every broker market, so that ``data markets list`` ranks none."""
    from vector_trading.services import markets

    folder = home / "data" / "markets"
    folder.mkdir(parents=True, exist_ok=True)
    for market in markets.MARKETS:
        entry = {
            "symbol": "AAA",
            "name": "AAA",
            "category": None,
            "rank": 1,
            "value_per_day": 12.5,
            "source_market": market.source_markets[0],
        }
        content = {
            "schema": "vt.data.market.v1",
            "id": market.id,
            "ranked": "2026-12-08T09:00:00Z",
            "default": ["AAA"],
            "symbols": [entry],
            "changed": None,
        }
        (folder / f"{market.id}.json").write_text(json.dumps(content))


@pytest.mark.parametrize("schema_id", sorted(SCHEMA_RUNS))
def test_the_output_validates_against_its_schema_file(
    schema_id: str, sample: dict[str, Any], fresh: Cli, monkeypatch: pytest.MonkeyPatch
) -> None:
    if schema_id == "vt.paper.status.v1":
        fresh.data(*PAPER_START)
    if schema_id.startswith("vt.data.markets."):
        serve(monkeypatch, "dnse")
        _seed_market_lists(fresh.home)
    if schema_id.startswith("vt.exec.profile"):
        _store_execution_profile(fresh.home)
    if schema_id == "vt.profiles.validate.v1":
        (fresh.home / "profiles").mkdir(exist_ok=True)
        shutil.copy(PROFILE_FILE, fresh.home / "profiles" / PROFILE_FILE.name)
    args = _argv(SCHEMA_RUNS[schema_id], sample, fresh.home)
    if schema_id == "vt.data.inspect.v1":
        _typed_on_a_terminal(monkeypatch, [*args, "--json", "--home", str(fresh.home)])
    envelope = fresh.data(*args)
    assert envelope["schema"] == schema_id
    spec = resolve(args)
    assert spec is not None and spec.schema == schema_id
    problems = _problems(schema_id, envelope)
    assert not problems, problems


#: The runs the sample home already holds: run again, they are reused.
REUSED_RUNS: dict[str, tuple[str, ...]] = {
    "vt.backtest.v1": ("backtest", "-a", "sample_momentum", "-d", "sample_panel"),
    "vt.optimize.v1": (
        "optimize", "-a", "sample_momentum", "-d", "sample_panel", "-g", "lookback=10..20:10",
    ),
}  # fmt: skip


@pytest.mark.parametrize("schema_id", sorted(REUSED_RUNS))
def test_a_reused_run_validates_and_says_so(
    schema_id: str, sample: dict[str, Any], fresh: Cli
) -> None:
    envelope = fresh.data(*REUSED_RUNS[schema_id])
    assert envelope["data"]["reused"] is True
    assert envelope["data"]["run_id"] in (sample["run"], sample["opt"])
    problems = _problems(schema_id, envelope)
    assert not problems, problems


def test_an_error_envelope_validates_against_the_error_schema(fresh: Cli) -> None:
    result = fresh("backtest", "-a", "nope", "-d", "sample_panel")
    assert result.exit_code == 1
    envelope = json.loads(result.stdout)
    assert envelope["schema"] == ERROR_SCHEMA
    assert not _problems(ERROR_SCHEMA, envelope)


# -- (b) every command prints exactly one JSON document -------------------------------------------

#: Command -> (arguments after the command words, stdin). Every row runs offline: it either
#: works on the sample home or fails with an error envelope before any network or process.
COMMANDS: dict[str, tuple[tuple[str, ...], str | None]] = {
    "version": ((), None),
    "alerts list": ((), None),
    "alerts read": (("al_2",), None),
    "activity list": ((), None),
    "activity read": (("al_2",), None),
    "usage summary": (("--by", "day"), None),
    "doctor": ((), None),
    "config show": ((), None),
    "update check": (("--force",), None),
    "update install": (("--force",), None),
    "backtest": (("-a", "sample_momentum", "-d", "sample_panel", "--interval", "60m"), None),
    "compare": (("-a", "sample_momentum", "-d", "sample_panel"), None),
    "check": (("-a", "sample_momentum", "-d", "sample_panel"), None),
    "optimize": (("-a", "sample_momentum", "-d", "sample_panel", "-g", "lookback=10..20:10"), None),
    "alphas list": ((), None),
    "alphas evals": ((), None),
    "alphas auto-eval": ((), None),
    "alphas eval-run": (("0" * 32,), None),
    "alphas eval-step": ((), None),
    "alphas show": (("sample_momentum",), None),
    "alphas source": (("sample_momentum",), None),
    "alphas versions": (("sample_momentum",), None),
    "strategies fit": (("--request-json", "{}"), None),
    "strategies holdout": (("0123456789abcdef",), None),
    "strategies save": (("0123456789abcdef", "--name", "core"), None),
    "strategies list": ((), None),
    "strategies show": (("nope",), None),
    "strategies diff": (("nope@1", "nope@2"), None),
    "strategies reproduce": (("nope@1",), None),
    "strategies history": (("fake:main",), None),
    "strategies assign": (("fake:main", "nope@1"), None),
    "strategies unassign": (("fake:main",), None),
    "strategies method-check": (("-",), "def method(returns, previous):\n    return {}\n"),
    "strategies methods": ((), None),
    "strategies method-templates": ((), None),
    "strategies returns": (("--target", "BTCUSDT", "--candidates", "sample_momentum"), None),
    "alphas new": (("demo", "--template", "momentum"), None),
    "alphas save": (("sample_momentum", "-"), ALPHA_SOURCE + "\n# edit\n"),
    "alphas delete": (("sample_momentum",), None),
    "alphas lint": (("-",), ALPHA_SOURCE),
    "alphas validate": (("sample_momentum",), None),
    "alphas library": ((), None),
    "alphas pool": (("sample_momentum",), None),
    "alphas setup": (("sample_momentum", "-d", "sample_panel"), None),
    "alphas duplicate": (("sample_momentum", "--to", "sample_copy"), None),
    "alphas archive": (("nope",), None),
    "alphas unarchive": (("nope",), None),
    "alphas suggest-name": ((), None),
    "editor complete": (("-", "--line", "2", "--column", "3"), "from vector_trading import ta\nta.\n"),
    "editor hover": (("-", "--line", "2", "--column", "5"), EDITOR_CODE),
    "editor signature": (("-", "--line", "2", "--column", "11"), EDITOR_CODE),
    "profiles list": ((), None),
    "profiles show": (("binance_spot",), None),
    "profiles validate": ((str(PROFILE_FILE),), None),
    "profiles calendar": (("binance_spot", "--from", "2026-03-01", "--to", "2026-03-07"), None),
    "profiles init": (("-o", f"{HOME_DIR}/profiles/contract.yaml", "--extends", "binance_spot"), None),
    "metrics list": ((), None),
    "ta list": (("-q", "rsi"), None),
    "series-api": ((), None),
    "runs list": ((), None),
    "runs show": ((RUN_ID,), None),
    "runs export": ((RUN_ID, "--what", "trades"), None),
    "runs delete": ((RUN_ID,), None),
    "runs compare": ((RUN_ID, OPT_ID), None),
    "runs series": ((RUN_ID, "--what", "equity", "--max-points", "50"), None),
    "runs steps": ((OPT_ID,), None),
    "research summary": (("--since", "2026-01-01", "--until", "2026-12-31"), None),
    "sources list": ((), None),
    "sources groups": (("binance", "--market", "spot-usdt"), None),
    "sources symbols": (("binance", "--market", "spot-usdt"), None),
    "data cache status": ((), None),
    "data cache set": (("--budget-mb", "100"), None),
    "data cache clear": ((), None),
    "data list": ((), None),
    "data show": (("sample_panel",), None),
    "data preview": (("sample_panel", "--limit", "2", "--offset", "1"), None),
    "data query": (("sample_panel", "--columns", "symbol,close", "--limit", "2"), None),
    "data bars": (("sample_panel", "--symbol", "BTCUSDT", "--max-points", "20"), None),
    "data stats": (("sample_panel",), None),
    "data markets list": ((), None),
    "data markets set": (("dnse_futures", "VN30F1M"), None),
    "data markets reset": (("dnse_futures",), None),
    "data markets find": (("dnse_futures", "1q"), None),
    "data sql": (("sample_panel", "SELECT count(*) AS n FROM data"), None),
    "data export": (("sample_panel", "--stdout", "--base64"), None),
    "data anomalies": (("sample_panel", "--a", "BTCUSDT", "--b", "ETHUSDT"), None),
    "data values": (("sample_panel", "symbol"), None),
    "data merge": (("sample_panel", "sample_panel", "--save-as", "both"), None),
    "data delete": (("sample_panel",), None),
    "data sample": (("other", "--bars", "50"), None),
    "data import": (("-", "--id", "bad", "--filename", "x.txt"), "a"),
    "data validate": (("sample_panel",), None),
    "data inspect": ((f"{HOME_DIR}/data/sample_panel.parquet",), None),
    "data download": (("--id", "dl", "--source", "binance", "--symbols", "BTCUSDT"), None),
    "data refresh": (("sample_panel",), None),
    "data live": (("sample_panel", "--max-polls", "1"), None),
    "data quotes": (("sample_panel",), None),
    "data follow": (("--list",), None),
    "data unfollow": (("sample_panel",), None),
    "ohlcv catalog": ((), None),
    "ohlcv query": (("--limit", "2"), None),
    "ohlcv bars": (("nope", "1h"), None),
    "ohlcv panel": (("--limit", "2"), None),
    "ohlcv delete": (("--symbols", "NOPE"), None),
    "ohlcv sync": ((), None),
    "serve": (("--host", "auto"), None),
    # The guard refuses the bind of ui and the program of tui; both end as an error envelope.
    # A real bind failure inside uvicorn is a CONFIG_ERROR envelope
    # (tests/cli/test_json_contract_gaps.py).
    "ui": (("--port", "8000", "--no-open"), None),
    "tui": (("--binary", "/nonexistent/vth-tui"), None),
    # Without --stdio the worker refuses before it takes a pipe: one error envelope. The loop
    # itself runs in a real subprocess (tests/cli/test_worker.py).
    "worker": ((), None),
    "paper start": (("-a", "nope", "--feed", "dataset:sample_panel"), None),
    "paper status": ((), None),
    "paper pause": ((), None),
    "paper resume": ((), None),
    "paper stop": ((), None),
    "paper table": (("fills",), None),
    "signal": (("-a", "sample_momentum", "-d", "sample_panel"), None),
    "chat harnesses list": ((), None),
    "chat harnesses": ((), None),
    "chat harnesses set": (("nope",), None),
    "chat models": (("nope",), None),
    "chat reasoning": (("nope",), None),
    "chat sessions list": ((), None),
    "chat sessions show": (("nope",), None),
    "chat sessions new": (("--harness", "nope"), None),
    "chat sessions rename": (("nope", "title"), None),
    "chat sessions delete": (("nope",), None),
    "chat sessions home": (("--bot", "nope"), None),
    "chat sessions renew": (("--bot", "nope"), None),
    "chat sessions harness": (("nope", "--harness", "claude"), None),
    "chat search": (("momentum",), None),
    "chat send": (("nope", "hello"), None),
    "chat files add": (("nope", "-", "--name", "a.txt"), "hello"),
    "chat pictures": (("nope",), None),
    "remote pair": (("--ttl", "60"), None),
    "remote devices": ((), None),
    "remote revoke": (("nope",), None),
    "remote status": ((), None),
    "remote rename": (("nope", "--name", "Laptop"), None),
    "jobs list": ((), None),
    "jobs places": (("setup", "--alpha", "sample_momentum", "--dataset", "sample_panel"), None),
    "jobs show": (("jb_000000000000",), None),
    "jobs cancel": (("jb_000000000000",), None),
    "jobs retry": (("jb_000000000000",), None),
    "jobs import": (("jb_000000000000",), None),
    "nodes pair-code": ((), None),
    "nodes add": (("ftp://worker", "--code", "ABCD-EFGH"), None),
    "nodes list": ((), None),
    "nodes status": (("n_0000000000000000",), None),
    "nodes revoke": (("n_0000000000000000",), None),
    "nodes ready": ((), None),
    "nodes rename": (("n_0000000000000000", "--name", "box"), None),
    "nodes self": ((), None),
    "nodes reset-id": ((), None),
    "bots list": ((), None),
    "bots show": (("analyst",), None),
    "bots create": (("helper",), None),
    "bots edit": (("analyst", "--description", "edited"), None),
    "bots enable": (("analyst",), None),
    "bots disable": (("analyst",), None),
    "bots delete": (("analyst",), None),
    "bots move": (("analyst", "--unassigned"), None),
    "bots agent show": (("analyst",), None),
    "bots agent set": (("analyst", "-"), "# Analyst\n"),
    "bots agent reset": (("analyst",), None),
    "bots soul show": (("analyst",), None),
    "bots soul set": (("analyst", "-"), "# Soul\n"),
    "bots soul reset": (("analyst",), None),
    "bots profile show": (("analyst",), None),
    "bots templates list": ((), None),
    "bots templates show": (("backtester",), None),
    "bots migrate": (("--dry-run",), None),
    "bots shared-skills list": ((), None),
    "bots shared-skills show": (("nope",), None),
    "bots shared-skills set": (("notes", "-"), "---\nname: notes\ndescription: Notes.\n---\n"),
    "bots shared-skills delete": (("nope",), None),
    "bots shared-skills request": (("analyst", "nope"), None),
    "bots shared-skills pending": ((), None),
    "bots shared-skills approve": (("sr_000000000000",), None),
    "bots shared-skills deny": (("sr_000000000000",), None),
    "bots needs": (("analyst",), None),
    "bots avatar": (("analyst",), None),
    "bots skills list": (("analyst",), None),
    "bots skills show": (("analyst", "nope"), None),
    "bots skills set": (("analyst", "notes", "-"), "# Notes\n"),
    "bots skills delete": (("analyst", "nope"), None),
    "bots skills enable": (("analyst", "nope"), None),
    "bots skills disable": (("analyst", "nope"), None),
    "bots memory list": (("analyst",), None),
    "bots memory show": (("analyst",), None),
    "bots memory set": (("analyst", "notes.md", "-"), "a note\n"),
    "bots memory append": (("analyst", "a note"), None),
    "bots memory delete": (("analyst", "nope.md"), None),
    "bots files list": (("analyst",), None),
    "bots files read": (("analyst", "nope.txt"), None),
    "bots files write": (("analyst", "a.txt", "-"), "text\n"),
    "bots files delete": (("analyst", "nope.txt"), None),
    "bots audit": ((), None),
    "bots schedules list": ((), None),
    "bots schedules show": (("analyst", "nope"), None),
    "bots schedules add": (("analyst", "daily", "-", "--every", "1d", "--paused"), "hi\n"),
    "bots schedules edit": (("analyst", "nope", "--name", "x"), None),
    "bots schedules pause": (("analyst", "nope"), None),
    "bots schedules resume": (("analyst", "nope"), None),
    "bots schedules delete": (("analyst", "nope"), None),
    "bots schedules preview": (("--every", "1h", "--count", "2"), None),
    "bots schedules status": ((), None),
    "bots schedules config": ((), None),
    "bots schedules run": (("analyst", "nope"), None),
    "bots schedules runs": (("analyst",), None),
    "bots schedules board": ((), None),
    "bots schedules run-due": (("--now", "2026-01-05T09:00:00Z"), None),
    "bots schedules daemon": ((), None),
    "bots schedules log": (("analyst", "nope.20260105T090000Z"), None),
    "bots commands add": (("analyst", "login", "--program", "/bin/true"), None),
    "bots commands list": (("analyst",), None),
    "bots commands remove": (("analyst", "nope"), None),
    "bots secrets set": (("analyst", "API_KEY"), "fake-value\n"),
    "bots secrets list": (("analyst",), None),
    "bots secrets delete": (("analyst", "NOPE"), None),
    "departments list": ((), None),
    "departments show": (("nope",), None),
    "departments create": (("research",), None),
    "departments edit": (("nope", "--name", "x"), None),
    "departments delete": (("nope",), None),
    "connectors list": ((), None),
    "connectors show": (("fake",), None),
    "connectors add": (
        ("fake", "--account", "second", "--env", "sandbox", "--fields-file", "-"),
        CREDENTIALS,
    ),
    "connectors accounts": ((), None),
    "connectors auth": (("fake:main",), None),
    "connectors enable": (
        ("fake:main", "--max-order-value", "1000", "--caps-currency", "USDT"),
        None,
    ),
    "connectors disable": (("fake:main",), None),
    "connectors halt": (("fake:main", "--reason", "contract test"), None),
    "connectors resume": (("fake:main",), None),
    "connectors remove": (("fake:main", "--yes"), None),
    "connectors doctor": (("fake:main",), None),
    "connectors account": (("fake:main",), None),
    "connectors instruments": (("fake:main",), None),
    "connectors submit": (
        ("fake:main", "--order", "-"),
        '{"symbol": "BTCUSDT", "side": "BUY", "type": "MARKET", "qty": "0.001"}',
    ),
    "connectors cancel": (("fake:main", "--client-order-id", "nope"), None),
    "connectors orders": (("fake:main",), None),
    "connectors fills": (("fake:main",), None),
    "connectors log": (("fake:main",), None),
    "connectors watch": (("fake:nobody",), None),  # a watch of fake:main would not end
    "connectors venues": ((), None),
    "connectors positions": (("--by", "symbol"), None),
    "connectors test": (("fake", "--fields-file", "-"), CREDENTIALS),
    "live run": (("--connector", "fake:main", "-a", "sample_momentum", "-d", "sample_panel"), None),
    "live drift": (("fake:main",), None),
    "live slot": (("fake:main", "--choices", "strategy"), None),
    "live start": (("fake:main", "--max-order-value", "1000"), None),
    "live status": (("fake:main",), None),
    "live stop": (("fake:main",), None),
    "exec run": (
        ("--account", "fake:main", "--symbol", "BTCUSDT", "--side", "buy", "--qty", "0.301",
         "--algo", "market", "--window", WINDOW, "--interval", "30m"),
        None,
    ),
    "exec profiles list": ((), None),
    "exec profiles show": (("nope",), None),
    "exec profiles check": (("-",), EXECUTION_PROFILE.read_text(encoding="utf-8")),
    "exec profiles save": (("-",), "schema: nope"),
    "exec profiles use": (("fake:main",), None),
    "exec profiles remove": (("nope",), None),
    "export keys create": (("contract",), None),
    "export keys list": ((), None),
    "export keys show": (("nope",), None),
    "export keys revoke": (("nope",), None),
    "export act grant": (
        ("nope", "fake:main", "--symbol", "BTCUSDT=1", "--max-order-value", "1",
         "--max-orders-per-day", "1", "--max-notional-per-day", "1"),
        None,
    ),
    "export act list": ((), None),
    "export act revoke": (("--all",), None),
    "export actions list": ((), None),
    "export actions show": (("p000000000000",), None),
    "export actions deny": (("p000000000000",), None),
    "export actions log": ((), None),
    "export actions confirm": (("p000000000000",), None),
    "plugins list": ((), None),
    "plugins install": (("vector-trading-exec", "--path", "nope"), None),
    "plugins update": (("vector-trading-exec",), None),
    "plugins remove": (("vector-trading-exec",), None),
    "plugins pin": (("vector-trading-exec",), None),
    "plugins unpin": (("vector-trading-exec",), None),
    "plugins migrate": ((), None),
    "plugins js-list": ((), None),
    "plugins js-install": (("nope", "--path", "nope"), None),
    "plugins js-remove": (("nope",), None),
    "plugins js-update": (("nope",), None),
    "plugins js-use": (("nope", "1.0.0"), None),
    "plugins js-pin": (("nope",), None),
    "plugins js-unpin": (("nope",), None),
    "plugins js-prune": (("nope",), None),
    "plugins js-versions": (("nope",), None),
    "plugins js-outdated": ((), None),
    "plugins source list": ((), None),
    "plugins asset": (("default", "0" * 40, "nope.png"), None),
    "plugins catalog": (("--kind", "nope"), None),
    "plugins entry": (("nope/nope",), None),
    "plugins js-datasets": (("nope/nope",), None),
    "plugins js-file": (("nope/nope", "folder", "index.html"), None),
    "plugins js-history": (("nope/nope", "--dataset", "sample_panel"), None),
    "plugins offers": ((), None),
    "examples generate": ((), None),
    "examples status": ((), None),
    "examples list": ((), None),
    "examples setup": ((), None),
    "examples undo": ((), None),
}  # fmt: skip


#: Commands that run until a signal: they run while another scheduler holds the lock, so they
#: refuse at once (as in tests/cli/test_schedule_runs_cmd.py) instead of looping.
LOCK_HELD = {"bots schedules daemon"}


def test_the_table_has_every_registered_command() -> None:
    missing = sorted(set(REGISTRY) - set(COMMANDS))
    unknown = sorted(set(COMMANDS) - set(REGISTRY))
    assert not missing, f"add these commands to COMMANDS: {missing}"
    assert not unknown, f"these rows name no registered command: {unknown}"


def _json_lines(text: str) -> list[str]:
    found = []
    for line in text.splitlines():
        try:
            json.loads(line)
        except ValueError:
            continue
        found.append(line)
    return found


@pytest.mark.parametrize("name", sorted(COMMANDS))
def test_json_prints_exactly_one_document_and_no_json_on_stderr(
    name: str, sample: dict[str, Any], fresh: Cli
) -> None:
    args, stdin = COMMANDS[name]
    argv = [*name.split(), *_argv(args, sample, fresh.home)]
    path = lock_path(bots_root(fresh.home), "scheduler")
    lock = FileLock(path)
    held = name in LOCK_HELD
    if held:
        path.parent.mkdir(parents=True, exist_ok=True)
        assert lock.try_acquire()
    try:
        result = fresh(*argv, input=stdin)
    finally:
        if held:
            lock.release()
    stdout, stderr = result.stdout, result.stderr
    assert stdout.strip(), f"{name}: nothing on stdout (exit {result.exit_code}): {stderr}"
    try:
        document = json.loads(stdout)
    except ValueError as exc:
        pytest.fail(f"{name}: stdout is not one JSON document ({exc}): {stdout[:300]}")
    assert stdout.count("\n") == 1 and stdout.endswith("\n"), f"{name}: {stdout[:300]}"
    assert not _json_lines(stderr), f"{name}: JSON on stderr: {_json_lines(stderr)}"
    assert isinstance(document, dict) and isinstance(document.get("ok"), bool), stdout[:300]
    if document["ok"]:
        schema_id = REGISTRY[name].schema
        assert document["schema"] == schema_id
        assert result.exit_code in (0, 1, 3), f"{name}: exit {result.exit_code}"
    else:
        schema_id = ERROR_SCHEMA
        assert document["schema"] == ERROR_SCHEMA
        assert result.exit_code != 0
    if (SCHEMAS / f"{schema_id}.json").exists():
        problems = _problems(schema_id, document)
        assert not problems, f"{name}: {problems}"


#: An alpha that prints while it runs (BACK-39): what it prints goes to stderr.
LOUD = "loud: evaluating the alpha"
LOUD_SOURCE = f'''from vector_trading import DataFrame, Series, register_alpha


@register_alpha("loud_momentum", description="Prints while it runs")
def loud_momentum(df: DataFrame, lookback: int = 20) -> Series:
    print("{LOUD}")
    return (df["close"].pct_change(lookback) > 0.0) * 1.0
'''
LOUD_RUNS: dict[str, tuple[str, ...]] = {
    "backtest": ("-a", "loud_momentum", "-d", "sample_panel"),
    "check": ("-a", "loud_momentum", "-d", "sample_panel"),
    "compare": ("-a", "loud_momentum", "-d", "sample_panel"),
    "optimize": ("-a", "loud_momentum", "-d", "sample_panel", "-g", "lookback=10..30:5", "-j", "2"),
    "signal": ("-a", "loud_momentum", "-d", "sample_panel"),
}


@pytest.mark.parametrize("name", sorted(LOUD_RUNS))
def test_an_alpha_that_prints_leaves_one_json_document(name: str, fresh: Cli) -> None:
    (fresh.home / "alphas" / "loud_momentum.py").write_text(LOUD_SOURCE, encoding="utf-8")
    result = fresh(*name.split(), *LOUD_RUNS[name])
    assert result.stdout.count("\n") == 1, f"{name}: {result.stdout[:300]}"
    document = json.loads(result.stdout)
    assert document["ok"] is True, result.stdout[:300] + result.stderr[-300:]
    assert document["schema"] == REGISTRY[name].schema
    assert LOUD not in result.stdout


def test_ndjson_of_a_threaded_sweep_stays_json_when_the_alpha_prints(fresh: Cli) -> None:
    (fresh.home / "alphas" / "loud_momentum.py").write_text(LOUD_SOURCE, encoding="utf-8")
    argv = ["optimize", *LOUD_RUNS["optimize"], "--ndjson", "--home", str(fresh.home)]
    result = fresh.runner.invoke(app, argv)
    assert result.exit_code == 0, result.stdout[-300:] + result.stderr[-300:]
    events = [json.loads(line) for line in result.stdout.splitlines()]
    assert events[-1]["event"] == "result"
    assert LOUD in result.stderr
