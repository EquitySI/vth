"""Every evaluation of the look-ahead check runs in a fresh process (Spec 06 section 3.5), and an
in-process run the check vouches for gives the weights of a fresh process (section 3.6).

The four routes of #461 keep a value outside the alpha's own module: in another alpha module, in a
custom operator of another file, on an attribute of a shared operator, and in a module that
registered the alpha by a plain import. Each fails the check and the backtest pre-check; a correct
alpha passes. The rest checks the process itself: what it is given, what comes back, and that it
fails closed and leaves nothing running.
"""

from __future__ import annotations

import importlib
import json
import os
import re
import signal
import subprocess
import sys
import textwrap
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from typer.testing import CliRunner

from vector_trading import _core, ta
from vector_trading.cli.main import app
from vector_trading.errors import (
    AlphaError,
    AlphaOutputError,
    CancelledError,
    ConfigError,
    InternalError,
    LookaheadBiasError,
)
from vector_trading.host import lookahead_child, registry
from vector_trading.services import backtest as backtest_service
from vector_trading.services import check as check_service
from vector_trading.services import check_process
from vector_trading.services import data as data_service
from vector_trading.services import optimize as optimize_service
from vector_trading.services import parity as parity_service
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.store import Store

EXIT_CHECK = 3
HEADER = (
    "from vector_trading import DataFrame, Series, get_alpha, register_alpha, register_ta, ta\n\n"
)

# Route 1: the value is kept by another alpha's module, reached through get_alpha.
INNER = HEADER + (
    "ROWS: list[float] = []\n\n"
    "@register_alpha(name='inner_rows')\n"
    "def inner_rows(df: DataFrame) -> Series:\n"
    "    if not ROWS:\n"
    "        ROWS.append(float(len(df)))\n"
    "    return df['close'] * 0.0 + ROWS[0]\n"
)
VIA_OTHER = HEADER + (
    "@register_alpha(name='via_other')\n"
    "def via_other(df: DataFrame) -> Series:\n"
    "    return get_alpha('inner_rows').bind()(df)\n"
)
# Route 2: the value is kept by a custom operator defined in another file.
OPS = HEADER + (
    "SEEN: list[float] = []\n\n"
    "if 'ts_first_len' not in ta.CUSTOM:\n"
    "    @register_ta('ts_first_len')\n"
    "    def first_len(x: Series) -> Series:\n"
    "        if not SEEN:\n"
    "            SEEN.append(float(len(x)))\n"
    "        return x * 0.0 + SEEN[0]\n"
)
USES_OPS = HEADER + (
    "@register_alpha(name='uses_ops')\n"
    "def uses_ops(df: DataFrame) -> Series:\n"
    "    return ta.ts_first_len(df['close'])\n"
)
# Route 3: the value is kept as an attribute of a shared operator.
ATTRIBUTE = HEADER + (
    "@register_alpha(name='on_operator')\n"
    "def on_operator(df: DataFrame) -> Series:\n"
    "    if not hasattr(ta.ts_sma, 'kept_rows'):\n"
    "        ta.ts_sma.kept_rows = float(len(df))\n"
    "    return df['close'] * 0.0 + ta.ts_sma.kept_rows\n"
)
# Route 4: the value is kept by a module that registers the alpha when it is imported.
PLAIN = (
    "from vector_trading import register_alpha\n\n"
    "ROWS = []\n\n\n"
    "@register_alpha(name='plain_rows')\n"
    "def plain_rows(df):\n"
    "    if not ROWS:\n"
    "        ROWS.append(float(len(df)))\n"
    "    return df['close'] * 0.0 + ROWS[0]\n"
)
CORRECT = HEADER + (
    "@register_alpha(name='correct')\n"
    "def correct(df: DataFrame, span: int = 5) -> Series:\n"
    "    return (df['close'] > ta.ts_sma(df['close'], span)) * 1.0\n"
)
# Causal for its first LIMIT calls in a process, then reads the whole panel's length.
COUNTER = HEADER + (
    "@register_alpha(name='counter')\n"
    "def counter(df: DataFrame, span: int = 5) -> Series:\n"
    "    calls = getattr(ta.ts_ema, 'calls', 0) + 1\n"
    "    ta.ts_ema.calls = calls\n"
    "    if calls <= LIMIT:\n"
    "        return (df['close'] > ta.ts_sma(df['close'], span)) * 1.0\n"
    "    return df['close'] * 0.0 + float(len(df))\n"
)
ROUTES = ["via_other", "uses_ops", "on_operator", "plain_rows"]


@pytest.fixture(autouse=True)
def _clean() -> Iterator[None]:
    yield
    for name in ("kept_rows", "calls"):
        vars(ta.ts_sma).pop(name, None)
        vars(ta.ts_ema).pop(name, None)
    ta.clear_custom()
    registry.clear()


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    alphas = tmp_path / "alphas"
    alphas.mkdir()
    sources = {
        "inner_rows": INNER, "via_other": VIA_OTHER, "ops": OPS, "uses_ops": USES_OPS,
        "on_operator": ATTRIBUTE, "correct": CORRECT,
    }  # fmt: skip
    for name, source in sources.items():
        (alphas / f"{name}.py").write_text(source)
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    data_service.generate_sample(settings, symbols=2, bars_per_symbol=300)
    monkeypatch.setenv("VT_HOME", str(tmp_path))
    for key in ("VT_DATA_DIR", "VT_ALPHAS_DIR", "VT_PROFILES_DIR", "VT_DB_PATH"):
        monkeypatch.delenv(key, raising=False)
    return settings


@pytest.fixture
def plain(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """A module on ``sys.path`` that registers ``plain_rows`` when it is imported."""
    folder = tmp_path / "plain_modules"
    folder.mkdir()
    name = f"plain_rows_{uuid.uuid4().hex[:8]}"
    (folder / f"{name}.py").write_text(PLAIN)
    monkeypatch.syspath_prepend(str(folder))
    importlib.import_module(name)
    yield name
    sys.modules.pop(name, None)


def _request(alpha: str, **extra: Any) -> dict[str, Any]:
    return {"alpha": alpha, "dataset": "sample_panel", **extra}


def _discovered(settings: Settings) -> None:
    errors = registry.discover_alphas(settings.alphas_dir)
    assert not errors, errors


def _vth(settings: Settings, *argv: str) -> Any:
    return CliRunner().invoke(app, [*argv, "--home", str(settings.home), "--json"])


def _last_json(text: str) -> dict[str, Any]:
    out: dict[str, Any] = json.loads(text.strip().splitlines()[-1])
    return out


# ---- the four routes, through vth check and the backtest pre-check --------------------------


@pytest.mark.parametrize("alpha", ROUTES)
def test_the_check_command_fails_an_alpha_keeping_state_outside_its_module(
    settings: Settings, plain: str, alpha: str
) -> None:
    _discovered(settings)

    out = _vth(settings, "check", "-a", alpha, "-d", "sample_panel", "--no-lookback")

    assert out.exit_code == EXIT_CHECK, out.stdout
    data = _last_json(out.stdout)["data"]
    assert data["prefix_status"] == "FAIL"


@pytest.mark.parametrize("alpha", ROUTES)
def test_the_check_service_fails_an_alpha_keeping_state_outside_its_module(
    settings: Settings, plain: str, alpha: str
) -> None:
    _discovered(settings)

    report = check_service.run_check(settings, _request(alpha, check={"lookback": False}))

    assert report.prefix_status == "FAIL", report.message


@pytest.mark.parametrize("alpha", ROUTES)
def test_the_backtest_pre_check_refuses_an_alpha_keeping_state_outside_its_module(
    settings: Settings, plain: str, alpha: str
) -> None:
    _discovered(settings)
    store = Store(settings.db_path)

    with pytest.raises(LookaheadBiasError, match="Look-ahead pre-check: FAIL"):
        backtest_service.run_backtest(settings, store, _request(alpha))

    (row,) = store.list_runs()[1]
    assert row["state"] == "failed"


@pytest.mark.parametrize("alpha", ROUTES)
def test_the_backtest_command_exits_3_on_an_alpha_keeping_state_outside_its_module(
    settings: Settings, plain: str, alpha: str
) -> None:
    _discovered(settings)

    out = _vth(settings, "backtest", "-a", alpha, "-d", "sample_panel")

    assert out.exit_code == EXIT_CHECK, out.stdout
    assert _last_json(out.stdout)["error"]["code"] == "LOOKAHEAD"


def test_a_correct_alpha_passes_the_check_and_the_backtest(settings: Settings, plain: str) -> None:
    _discovered(settings)

    check = _vth(settings, "check", "-a", "correct", "-d", "sample_panel")
    backtest = _vth(settings, "backtest", "-a", "correct", "-d", "sample_panel")

    assert check.exit_code == 0, check.stdout
    assert _last_json(check.stdout)["data"]["prefix_status"] == "PASS"
    assert backtest.exit_code == 0, backtest.stdout


def test_a_correct_plain_import_alpha_passes(tmp_path: Path, settings: Settings) -> None:
    folder = tmp_path / "plain_ok"
    folder.mkdir()
    name = f"plain_ok_{uuid.uuid4().hex[:8]}"
    (folder / f"{name}.py").write_text(
        "from vector_trading import register_alpha, ta\n\n"
        "@register_alpha(name='plain_ok')\n"
        "def plain_ok(df, span: int = 5):\n"
        "    return (df['close'] > ta.ts_sma(df['close'], span)) * 1.0\n"
    )
    sys.path.insert(0, str(folder))
    try:
        importlib.import_module(name)
        report = check_service.run_check(settings, _request("plain_ok"))
        result = backtest_service.run_backtest(
            settings, Store(settings.db_path), _request("plain_ok")
        )
    finally:
        sys.path.remove(str(folder))
        sys.modules.pop(name, None)

    assert report.prefix_status == "PASS", report.message
    assert result["run_id"]


# ---- what a fresh process is and what it gets -----------------------------------------------


def test_every_evaluation_starts_its_own_process(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[int] = []
    real = check_process._start

    def counted(command: list[str]) -> Any:
        child = real(command)
        started.append(child.pid)
        return child

    monkeypatch.setattr(check_process, "_start", counted)
    report = check_service.run_check(settings, _request("correct", check={"lookback": False}))

    assert report.prefix_status == "PASS"
    assert len(started) == 1 + report.prefix_bars_tested
    assert len(set(started)) == len(started)


def test_a_truncated_evaluation_gets_only_the_rows_up_to_its_bar(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent: list[tuple[int, int]] = []
    real = check_process.evaluate_in_child

    def spy(request: Any, panel: Any, given: Any, cancel: Any = None, timeout: Any = None) -> Any:
        header, body = check_process.encode_panel(panel)
        copy = lookahead_child.build_panel(header, body)
        sent.append((header["rows"], max(ns for ns in _core._datetime_ns(copy) if ns is not None)))
        return real(request, panel, given, cancel, timeout)

    monkeypatch.setattr(check_process, "evaluate_in_child", spy)
    monkeypatch.setattr(check_process, "PARALLEL", 1)
    report = check_service.run_check(settings, _request("correct", check={"lookback": False}))

    panel = data_service.load_panel(settings, "sample_panel", None, None, None)
    times = sorted(set(_core._datetime_ns(panel)))
    tested = check_service.sample_indices(len(times), 30)
    assert report.prefix_bars_tested == len(tested)
    full, *prefixes = sent
    assert full == (len(panel), times[-1])
    assert [ns for _, ns in prefixes] == [times[i] for i in tested]
    assert all(rows < len(panel) for rows, _ in prefixes)


def test_the_child_panel_is_the_parent_panel() -> None:
    hour = 3_600_000_000_000
    first = -(2**63)
    close = [100.0 + i for i in range(6)]
    panel = _core._panel_from_columns(
        {
            "datetime": [first + (i // 2) * hour + (i % 2) for i in range(6)],
            "symbol": ["A", "B"] * 3,
            "open": close, "high": close, "low": close, "close": close, "volume": close,
            "extra": [1.0, float("nan"), None, -0.0, float("inf"), 2.5],
        },
        interval="1h",
    )  # fmt: skip

    header, body = check_process.encode_panel(panel)
    copy = lookahead_child.build_panel(header, body)

    assert copy.columns == panel.columns
    assert copy.dtypes == panel.dtypes
    assert copy.interval == panel.interval
    assert _core._datetime_ns(copy) == _core._datetime_ns(panel)
    for name in panel.columns:
        if name == "datetime":
            continue
        assert repr(copy[name].to_list()) == repr(panel[name].to_list()), name


def test_datetime_ns_reads_every_row_to_the_nanosecond() -> None:
    close = [1.0, 2.0, 3.0]
    ns = [-(2**63), 5, 2**63 - 1]
    panel = _core._panel_from_columns(
        {"datetime": ns, "symbol": ["A"] * 3, "open": close, "high": close, "low": close,
         "close": close, "volume": close},
    )  # fmt: skip

    assert _core._datetime_ns(panel) == ns


def test_a_boolean_panel_column_is_copied_exactly() -> None:
    close = [1.0, 2.0]
    panel = _core._panel_from_columns(
        {"datetime": [0, 3_600_000_000_000], "symbol": ["A", "A"], "open": close,
         "high": close, "low": close, "close": close, "volume": close},
    )  # fmt: skip
    panel["flag"] = panel["close"] > 1.5

    header, body = check_process.encode_panel(panel)
    copy = lookahead_child.build_panel(header, body)

    assert copy.dtypes["flag"] == "Boolean"
    assert copy["flag"].to_list() == [False, True]


@pytest.mark.parametrize("value", [True, 3, 2.5, "a", float("nan"), -0.0, float("inf")], ids=repr)
def test_a_parameter_that_survives_json_is_passed(value: Any) -> None:
    out = check_process.params_for_child(registry.AlphaSpec("x", "", print, []), {"p": value})

    assert type(out["p"]) is type(value)


class _Text(str):
    pass


@pytest.mark.parametrize("value", [_Text("a"), (1, 2), None, [1], {"a": 1}], ids=repr)
def test_a_parameter_that_json_would_change_is_refused(value: Any) -> None:
    with pytest.raises(ConfigError, match="parameter 'p'"):
        check_process.params_for_child(registry.AlphaSpec("x", "", print, []), {"p": value})


def test_the_child_environment_keeps_the_home_and_the_bot_and_drops_the_secrets() -> None:
    env = {
        "PATH": "/bin", "HOME": "/home/u", "LC_ALL": "C", "VT_HOME": "/h", "VT_BOT_ID": "b-1",
        "VT_BOT_ORIGIN": "chat", "VT_BOT_DIR": "/b", "VT_CONNECTORS": "m:C",
        "VT_CONNECTORS_KEY": "secret", "VT_CONNECTORS_FAKE_MAIN_API_KEY": "secret",
        "VT_E2E_PAIR_CODE": "secret", "VT_SOME_TOKEN": "secret",
        "AWS_SECRET_ACCESS_KEY": "secret", "PYTHONPATH": "/p", "OPENAI_API_KEY": "secret",
    }  # fmt: skip

    out = check_process.child_env(env)

    assert out == {
        "PATH": "/bin", "HOME": "/home/u", "LC_ALL": "C", "VT_HOME": "/h", "VT_BOT_ID": "b-1",
        "VT_BOT_ORIGIN": "chat", "VT_BOT_DIR": "/b",
    }  # fmt: skip


def test_every_vt_variable_the_app_reads_is_kept_or_dropped_on_purpose() -> None:
    """A new ``VT_`` variable in the package fails this test until it is sorted: kept in
    ``APP_ENV`` (no secret) or listed here as dropped."""
    dropped = {
        "VT_ALLOWED_HOSTS", "VT_ALLOWED_ORIGINS", "VT_BOT_", "VT_CANCEL_FILE", "VT_CONNECTORS",
        "VT_CONNECTORS_", "VT_CONNECTORS_KEY", "VT_HOST", "VT_MAX_JOBS", "VT_MAX_UPLOAD_MB", "VT_REMOTE",
        "VT_PLUGINS_JS_DIR", "VT_PORT", "VT_REMOTE_HOST", "VT_REMOTE_NAME", "VT_REMOTE_PORT", "VT_SCHEDULER",
        "VT_EXAMPLES_RUN",  # read by the process that ends a run, never by the check's child
        "VT_NODE",  # set by `serve --node` for its own app, never needed by the check's child
        "VT_NODE_COMMANDS",  # set by `serve --node --accept-commands` for its own app only
        "VT_DATA_CACHE_MB", "VT_SQL_MEMORY_MB", "VT_SQL_TIMEOUT_S",  # the child is given its panel
        "VT_CHAT_PICTURES_DIR",  # set for a chat harness, never read by the app (UX11-38)
        "VT_CHAT_SESSION",  # the chat an agent's command came from, read by the guard only
        "VT_PROVIDER_API_KEY",  # set for a chat harness's custom provider only (FINAL-18)
        "VT_BOT_SECRETS_KEY", "VT_RUN_ID", "VT_SECRET_OUT",  # bot secrets and command runs only
        "VT_DEMO_ONLY",  # read by the connector service; the check's child opens no connector
        "VT_LIVE_PROCESS",  # set for the process of a live session, in the packaged app only
    }  # fmt: skip
    package = Path(check_process.__file__).resolve().parents[1]
    found: set[str] = set()
    for path in package.rglob("*.py"):
        found |= set(re.findall(r"VT_[A-Z0-9_]+", path.read_text(encoding="utf-8")))
    found -= {"VT_CONNECTORS_FAKE_OTP_API_KEY"}  # a connector field, under VT_CONNECTORS_
    assert found == check_process.APP_ENV | dropped


UNSAFE_ENV = (
    "import os\n"
    "from vector_trading import register_alpha\n\n"
    "@register_alpha(name='env_probe')\n"
    "def env_probe(df):\n"
    "    bot = 1.0 if os.environ.get('VT_BOT_ID') == 'b-1' else 0.0\n"
    "    home = 10.0 if os.environ.get('VT_HOME') == HOME else 0.0\n"
    "    key = 100.0 if 'VT_CONNECTORS_KEY' in os.environ else 0.0\n"
    "    return df['close'] * 0.0 + bot + home + key\n"
)


def test_a_child_runs_with_the_bot_id_and_home_and_without_the_connector_key(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(registry, "_unsafe_granted", True)
    monkeypatch.setenv("VT_BOT_ID", "b-1")
    monkeypatch.setenv("VT_CONNECTORS_KEY", "not-a-real-key")
    source = UNSAFE_ENV.replace("HOME else", f"{str(settings.home)!r} else")
    (spec,) = registry.load_source(source, "env_probe.py", unsafe_imports=True)
    panel = data_service.load_panel(settings, "sample_panel", None, None, None)

    weights, _ = parity_service.fresh_weights(spec, panel, {})

    assert set(weights) == {11.0}  # the bot id and the home, no connector key


# ---- what comes back --------------------------------------------------------------------------


def _result(value: Any) -> bytes:
    return json.dumps(value).encode("utf-8")


def test_a_valid_result_is_read() -> None:
    out = check_process.parse_result(
        _result({"dtype": "Float64", "weights": [1.0, None], "seconds": 0.1}), 2
    )
    nan = check_process.parse_result(b'{"dtype":"Float64","weights":[NaN,Infinity],"seconds":0}', 2)

    assert out == ("Float64", [1.0, None], 0.1)
    assert nan[1][1] == float("inf")


@pytest.mark.parametrize(
    "raw",
    [
        b"", b"not json", b"[]", b'{"dtype":"Float64","weights":[1.0],"seconds":0}{}',
        b'{"dtype":"Float64","weights":[1.0],"seconds":0,"x":1}',
        b'{"dtype":"Float64","weights":[1.0],"seconds":-1}',
        b'{"dtype":"Float64","weights":[1.0],"seconds":NaN}', b"[" * 100_000,
    ],
    ids=["empty", "text", "list", "two objects", "extra key", "negative seconds", "nan seconds",
         "deep"],
)  # fmt: skip
def test_output_that_is_not_one_valid_result_is_an_alpha_error(raw: bytes) -> None:
    with pytest.raises(AlphaError, match="no valid result"):
        check_process.parse_result(raw, 1)


@pytest.mark.parametrize(
    "value",
    [
        {"dtype": "Float64", "weights": [1.0, 2.0], "seconds": 0},
        {"dtype": "Float64", "weights": [1], "seconds": 0},
        {"dtype": "Float64", "weights": [True], "seconds": 0},
        {"dtype": "Int64", "weights": [True], "seconds": 0},
        {"dtype": "Int64", "weights": [1.5], "seconds": 0},
        {"dtype": "Boolean", "weights": [1.0], "seconds": 0},
        {"dtype": "Float64", "weights": ["1"], "seconds": 0},
    ],
    ids=["length", "int as float", "bool as float", "bool as int", "float as int", "dtype", "text"],
)
def test_weights_of_the_wrong_length_or_type_are_refused(value: dict[str, Any]) -> None:
    with pytest.raises(AlphaOutputError):
        check_process.parse_result(_result(value), 1)


def test_an_error_names_only_an_allowed_class() -> None:
    allowed = {"error": {"type": "ConfigError", "message": "m", "traceback": "t"}}
    caught_types = []
    for name in ("SystemExit", "CancelledError", "StoreError", "VectorTradingError"):
        other = {"error": {"type": name, "message": "m", "traceback": "t"}}
        with pytest.raises(AlphaError) as unknown:
            check_process.parse_result(_result(other), 1)
        caught_types.append(type(unknown.value))

    with pytest.raises(ConfigError, match="m") as caught:
        check_process.parse_result(_result(allowed), 1)

    assert caught.value.details == {"traceback": "t"}
    assert caught_types == [AlphaError] * 4  # a child cannot raise a cancel or a store error


# ---- failing closed ---------------------------------------------------------------------------


def _fake_child(monkeypatch: pytest.MonkeyPatch, code: str) -> None:
    monkeypatch.setattr(check_process, "child_command", lambda: [sys.executable, "-c", code])


FAKE_CHILDREN = {
    "non-zero exit": ("import sys; sys.exit(3)", "exit code 3"),
    "killed": ("import os, signal; os.kill(os.getpid(), signal.SIGKILL)", "signal 9"),
    "no output": ("pass", "no valid result"),
    "malformed": ("import sys; sys.stdout.write('{\"dtype\": ')", "no valid result"),
    "extra output": (
        "import sys, json; sys.stdin.buffer.readline();"
        "sys.stdout.write(json.dumps({'error': {'type': 'AlphaError', 'message': 'x'}}) * 2)",
        "no valid result",
    ),
    "too big": ("import sys; sys.stdout.write('x' * (3 << 20))", "more output"),
}


@pytest.mark.parametrize("case", list(FAKE_CHILDREN))
def test_a_failing_child_never_gives_a_report(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    code, message = FAKE_CHILDREN[case]
    _fake_child(monkeypatch, code)

    with pytest.raises(AlphaError, match=message):
        check_service.run_check(settings, _request("correct", check={"lookback": False}))


def test_a_child_that_cannot_start_is_an_internal_error(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(check_process, "child_command", lambda: [str(tmp_path / "no-python")])

    with pytest.raises(InternalError, match="could not start"):
        check_service.run_check(settings, _request("correct", check={"lookback": False}))


def test_a_failing_child_fails_the_backtest_and_stores_no_result(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(settings.db_path)
    _fake_child(monkeypatch, "import sys; sys.exit(3)")

    with pytest.raises(AlphaError, match="exit code 3"):
        backtest_service.run_backtest(settings, store, _request("correct"), reuse=True)

    (row,) = store.list_runs()[1]
    assert row["state"] == "failed"


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:  # a zombie is not running
        state = Path(f"/proc/{pid}/stat").read_text().split(")")[-1].split()[0]
    except OSError:
        return True
    return state != "Z"


def _children(parent: int) -> list[int]:
    """The running evaluation processes started by ``parent`` (Linux)."""
    found = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            ppid = int((entry / "stat").read_text().split(")")[-1].split()[1])
            command = (entry / "cmdline").read_bytes()
        except (OSError, ValueError, IndexError):
            continue
        if ppid == parent and b"lookahead_child" in command and _alive(int(entry.name)):
            found.append(int(entry.name))
    return found


class _Seen:
    """Records every evaluation process of ``parent`` while the block runs."""

    def __init__(self, parent: int) -> None:
        import threading

        self.parent = parent
        self.pids: set[int] = set()
        self.done = threading.Event()
        self.thread = threading.Thread(target=self._watch, daemon=True)

    def _watch(self) -> None:
        while not self.done.is_set():
            self.pids.update(_children(self.parent))
            self.done.wait(0.05)

    def __enter__(self) -> _Seen:
        self.thread.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.done.set()
        self.thread.join()

    def alive(self) -> list[int]:
        return [pid for pid in sorted(self.pids) if _alive(pid)]


SLOW = HEADER + (
    "@register_alpha(name='slow')\n"
    "def slow(df: DataFrame) -> Series:\n"
    "    total = 0\n"
    "    for i in range(10 ** 10):\n"
    "        total += i\n"
    "    return df['close'] * 0.0\n"
)


@pytest.mark.skipif(not Path("/proc/self/environ").exists(), reason="reads /proc (Linux)")
def test_a_timeout_kills_the_child(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(check_process, "EVAL_TIMEOUT", 1.0)
    request = {"alpha": None, "source": SLOW, "dataset": "sample_panel"}
    began = time.monotonic()

    with _Seen(os.getpid()) as seen, pytest.raises(AlphaError, match="more than 1 s"):
        check_service.run_check(settings, {**request, "check": {"lookback": False}})

    assert time.monotonic() - began < 30
    assert seen.pids, "no evaluation process was seen"
    assert seen.alive() == []


@pytest.mark.skipif(not Path("/proc/self/environ").exists(), reason="reads /proc (Linux)")
def test_cancelling_kills_the_children(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    import threading

    token = _core.CancelToken()
    request = {"alpha": None, "source": SLOW, "dataset": "sample_panel", "check": {}}
    threading.Timer(1.0, token.cancel).start()

    with _Seen(os.getpid()) as seen, pytest.raises(CancelledError):
        check_service.run_check(settings, request, token)

    assert seen.pids, "no evaluation process was seen"
    assert seen.alive() == []


PARENT = textwrap.dedent(
    """
    import sys
    from vector_trading.services import check as check_service
    from vector_trading.services.settings import load_settings

    settings = load_settings({"VT_HOME": sys.argv[1]})
    request = {"alpha": None, "source": open(sys.argv[2]).read(), "dataset": "sample_panel"}
    check_service.run_check(settings, request)
    """
)


@pytest.mark.skipif(not Path("/proc/self/environ").exists(), reason="reads /proc (Linux)")
def test_a_parent_killed_with_sigkill_leaves_no_child(settings: Settings, tmp_path: Path) -> None:
    source = tmp_path / "slow_source.py"
    source.write_text(SLOW)
    parent = subprocess.Popen([sys.executable, "-c", PARENT, str(settings.home), str(source)])
    try:
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline and not _children(parent.pid):
            time.sleep(0.1)
        children = _children(parent.pid)
        assert children, "no evaluation process started"
        parent.send_signal(signal.SIGKILL)
        parent.wait()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and [p for p in children if _alive(p)]:
            time.sleep(0.1)
        assert [p for p in children if _alive(p)] == []
    finally:
        if parent.poll() is None:
            parent.kill()
            parent.wait()


def test_a_print_in_the_alpha_does_not_reach_the_result(settings: Settings) -> None:
    source = HEADER + (
        "@register_alpha(name='talks')\n"
        "def talks(df: DataFrame) -> Series:\n"
        '    print(\'{"dtype": "Float64", "weights": [], "seconds": 0}\', flush=True)\n'
        "    return (df['close'] > ta.ts_sma(df['close'], 5)) * 1.0\n"
    )
    request = {"alpha": None, "source": source, "dataset": "sample_panel"}

    report = check_service.run_check(settings, {**request, "check": {"lookback": False}})

    assert report.prefix_status == "PASS", report.message


def test_an_alpha_error_in_the_child_is_the_error_of_today(settings: Settings) -> None:
    source = HEADER + (
        "@register_alpha(name='raises')\n"
        "def raises(df: DataFrame) -> Series:\n"
        "    raise ValueError('boom')\n"
    )
    request = {"alpha": None, "source": source, "dataset": "sample_panel"}

    with pytest.raises(AlphaError, match="alpha 'raises' raised ValueError: boom") as caught:
        check_service.run_check(settings, {**request, "check": {"lookback": False}})

    assert "ValueError: boom" in caught.value.details["traceback"]


# ---- alphas a fresh process cannot load -----------------------------------------------------


def test_an_alpha_defined_in_a_function_is_refused_with_how_to_fix_it(
    settings: Settings,
) -> None:
    @registry.register_alpha("local_alpha")
    def local_alpha(df: Any) -> Any:
        return df["close"] * 0.0

    with pytest.raises(ConfigError, match="Define it in a file of the alphas directory"):
        check_service.run_check(settings, _request("local_alpha"))


def test_a_plain_import_module_changed_on_disk_is_refused(settings: Settings, plain: str) -> None:
    path = Path(sys.modules[plain].__file__ or "")
    path.write_text(PLAIN.replace("ROWS[0]", "ROWS[0] + 0.0"))

    with pytest.raises(ConfigError, match="changed since it was imported"):
        check_service.run_check(settings, _request("plain_rows"))


def test_the_parent_refuses_a_plain_module_whose_file_no_longer_holds_its_code(
    settings: Settings, plain: str
) -> None:
    path = Path(sys.modules[plain].__file__ or "")
    path.write_text(PLAIN.replace("ROWS[0]", "ROWS[0] + 0.0"))

    with pytest.raises(ConfigError, match=r"its module file .* changed since it was imported"):
        check_process.build_request(registry.get_alpha("plain_rows"))


def test_the_child_refuses_a_function_whose_code_is_not_the_parents(
    settings: Settings, plain: str
) -> None:
    request = check_process.build_request(registry.get_alpha("plain_rows"))
    for entry in request.header["alphas"]:
        entry["hash"] = "0" * 64
    panel = data_service.load_panel(settings, "sample_panel", None, None, None)

    with pytest.raises(ConfigError, match="not the function the parent process registered"):
        check_process.evaluate_in_child(request, panel, {})


# ---- parity: an in-process run gives the weights of a fresh process --------------------------


def _counter(settings: Settings, limit: int) -> None:
    (settings.alphas_dir / "counter.py").write_text(COUNTER.replace("LIMIT", str(limit)))
    _discovered(settings)


def test_the_counter_alpha_passes_the_check_in_fresh_processes(settings: Settings) -> None:
    _counter(settings, 1)

    report = check_service.run_check(settings, _request("counter", check={"lookback": False}))

    assert report.prefix_status == "PASS"  # each fresh process makes the first call


@pytest.mark.parametrize("limit", [1, 40])
def test_a_backtest_whose_own_evaluation_reads_ahead_is_refused(
    settings: Settings, limit: int
) -> None:
    _counter(settings, limit)
    store = Store(settings.db_path)
    ta.ts_ema.calls = limit  # this process made LIMIT calls already (a long-running server)

    with pytest.raises(LookaheadBiasError, match="other weights in this run than in a fresh"):
        backtest_service.run_backtest(settings, store, _request("counter"), reuse=True)

    runs = store.list_runs()[1]
    assert [r["state"] for r in runs] == ["failed"]
    with pytest.raises(LookaheadBiasError):  # nothing is reused: it runs, and fails, again
        backtest_service.run_backtest(settings, store, _request("counter"), reuse=True)


def test_a_backtest_whose_own_evaluation_is_causal_runs(settings: Settings) -> None:
    _counter(settings, 1)

    out = backtest_service.run_backtest(settings, Store(settings.db_path), _request("counter"))

    assert out["run_id"]


def _optimize(settings: Settings, alpha: str, **extra: Any) -> dict[str, Any]:
    request = {
        "alpha": alpha, "dataset": "sample_panel", "grid": {"span": [3, 5, 8]},
        "min_trades": 0, **extra,
    }  # fmt: skip
    return optimize_service.run_optimization(settings, Store(settings.db_path), request)


WALK = {"walk_forward": {"mode": "rolling", "window_bars": 100, "step_bars": 50}}


@pytest.mark.parametrize("extra", [{}, WALK], ids=["optimize", "walk-forward"])
def test_an_optimization_whose_later_trial_reads_ahead_fails(
    settings: Settings, extra: dict[str, Any]
) -> None:
    _counter(settings, 2)  # the first trials are causal, a later one reads ahead
    store = Store(settings.db_path)

    with pytest.raises(LookaheadBiasError, match="other weights in this run than in a fresh"):
        optimize_service.run_optimization(
            settings, store,
            {"alpha": "counter", "dataset": "sample_panel", "grid": {"span": [3, 5, 8]},
             "min_trades": 0, **extra},
        )  # fmt: skip

    assert [r["state"] for r in store.list_runs()[1]] == ["failed"]


def test_a_walk_forward_test_fold_that_reads_ahead_fails(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    folds = 0
    real = optimize_service._sweep

    def counted(*args: Any) -> None:
        nonlocal folds
        real(*args)
        folds += 1

    monkeypatch.setattr(optimize_service, "_sweep", counted)
    # every train trial is causal; the first test-fold evaluation is the first call past it
    sample = data_service.load_panel(settings, "sample_panel", None, None, None)
    bars = len(set(sample["datetime"].to_list()))
    trials = 3 * len(optimize_service.walk_forward_folds(bars, "rolling", 100, 50, 0))
    _counter(settings, trials)

    with pytest.raises(LookaheadBiasError, match="other weights in this run than in a fresh"):
        _optimize(settings, "counter", objective="total_return", **WALK)

    assert folds == trials // 3  # every train sweep ran and passed


@pytest.mark.parametrize("extra", [{}, WALK], ids=["optimize", "walk-forward"])
def test_a_correct_alpha_optimizes(settings: Settings, extra: dict[str, Any]) -> None:
    _discovered(settings)

    out = _optimize(settings, "correct", objective="total_return", **extra)

    assert out["run_id"]
    if extra:  # the test folds evaluated a choice
        folds = out["summary"]["walk_forward"]["folds"]
        assert all(fold["params"] is not None for fold in folds)


def test_without_the_check_there_is_no_comparison(settings: Settings) -> None:
    _counter(settings, 1)
    ta.ts_ema.calls = 1

    out = backtest_service.run_backtest(
        settings, Store(settings.db_path), _request("counter", config={"check": False})
    )

    assert out["run_id"]


@pytest.mark.parametrize(
    ("here", "there", "same"),
    [
        ([1.0, None], [1.0, None], True),
        ([1.0, None], [1.0, 0.0], False),
        ([float("nan")], [float("nan")], True),
        ([float("nan")], [0.0], False),
        ([1.0], [1.0 + 1e-12], True),
        ([1.0], [1.001], False),
    ],
)
def test_parity_compares_row_by_row_with_the_check_tolerance(
    here: list[Any], there: list[Any], same: bool
) -> None:
    rows = len(here)
    close = [1.0] * rows
    panel = _core._panel_from_columns(
        {"datetime": [i * 3_600_000_000_000 for i in range(rows)], "symbol": ["A"] * rows,
         "open": close, "high": close, "low": close, "close": close, "volume": close,
         "w": here},
    )  # fmt: skip

    if same:
        parity_service.same_as_fresh(panel, panel["w"], there, "Float64")
    else:
        with pytest.raises(LookaheadBiasError):
            parity_service.same_as_fresh(panel, panel["w"], there, "Float64")
