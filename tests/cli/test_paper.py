"""Paper trading (Spec 15): replay parity, restart, control, limits."""

import json
import os
import queue
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import closing, suppress
from pathlib import Path
from typing import Any

import pytest

from vector_trading import _core, ta
from vector_trading.cli.commands.paper import evidence_text
from vector_trading.errors import CancelledError, PaperError
from vector_trading.host import registry
from vector_trading.services import paper
from vector_trading.services.settings import load_settings

ALPHAS = Path(__file__).resolve().parents[2] / "alphas"
#: Enough bars for the check to measure the lookback of ``sample_momentum`` (64 bars), which a
#: paper start needs; on 240 bars no window it tests reproduces the whole history.
BARS = "300"


@pytest.fixture
def ready(pbt: Callable[..., Any], home: Path) -> Callable[..., Any]:
    shutil.copy(ALPHAS / "sample_momentum.py", home / "alphas" / "sample_momentum.py")
    assert pbt("data", "sample", "--bars", BARS).code == 0
    return pbt


START = ("paper", "start", "-a", "sample_momentum", "--feed", "dataset:sample_panel")
LIMIT = ("--max-order-value", "1000000", "--buffer-bars", "5000", "--quiet")


HEADER = "from vector_trading import DataFrame, Series, register_alpha, ta\n\n"
#: Alphas the pre-check of a paper start refuses, and one it lets start.
GATED = {
    "leaky": HEADER
    + (
        "def row_count(x: Series) -> Series:\n"
        "    return x * 0.0 + float(len(x))\n\n"
        "if 'ts_row_count' not in ta.CUSTOM:\n"
        "    ta.register_ta('ts_row_count')(row_count)\n\n"
        "@register_alpha(name='leaky')\n"
        "def leaky(df: DataFrame) -> Series:\n"
        "    return ta.ts_row_count(df['close'])\n"
    ),
    "obv_raw": HEADER
    + (
        "@register_alpha(name='obv_raw')\n"
        "def obv_raw(df: DataFrame) -> Series:\n"
        "    return ta.cs_rank(ta.ts_obv(df['close'], df['volume']))\n"
    ),
    "raising": HEADER
    + (
        "@register_alpha(name='raising')\n"
        "def raising(df: DataFrame) -> Series:\n"
        "    raise ValueError('raising fails on every bar')\n"
    ),
    # On 300 bars the check tests windows up to 256 bars, so 270 is a declared lookback it
    # cannot find too small.
    "obv_declared": HEADER
    + (
        "@register_alpha(name='obv_declared', lookback=270)\n"
        "def obv_declared(df: DataFrame) -> Series:\n"
        "    return ta.cs_rank(ta.ts_obv(df['close'], df['volume']))\n"
    ),
}


@pytest.fixture
def gated(ready: Callable[..., Any], home: Path) -> Iterator[Callable[..., Any]]:
    for name, source in GATED.items():
        (home / "alphas" / f"{name}.py").write_text(source)
    yield ready
    ta.clear_custom()
    registry.clear()


def start_of(alpha: str, dataset: str = "sample_panel") -> tuple[str, ...]:
    return ("paper", "start", "-a", alpha, "--feed", f"dataset:{dataset}")


def fills(db: Path) -> list[tuple[Any, ...]]:
    with sqlite3.connect(db) as conn:
        return conn.execute(
            "SELECT client_id, symbol, side, qty, price FROM fills ORDER BY fill_id"
        ).fetchall()


def test_replay_fills_equal_the_backtest_fills(ready: Callable[..., Any], home: Path) -> None:
    out = ready(*START, *LIMIT, "--json")
    assert out.code == 0, out.stderr
    run = ready("backtest", "-a", "sample_momentum", "-d", "sample_panel", "--json").json()["data"]
    exported = ready("runs", "export", run["run_id"], "--what", "trades").stdout.splitlines()[1:]
    backtest = [tuple(line.split(",")[1:5]) for line in exported]
    paper_fills = [
        (s, side, repr(q), repr(p)) for _, s, side, q, p in fills(home / "data" / "paper.sqlite3")
    ]
    assert len(backtest) == len(paper_fills) > 10
    for (sym, side, qty, price), (psym, pside, pqty, pprice) in zip(
        backtest, paper_fills, strict=True
    ):
        assert (sym, side) == (psym, pside)
        assert float(qty) == pytest.approx(float(pqty), rel=1e-9)
        assert float(price) == pytest.approx(float(pprice), rel=1e-9)
    status = ready("paper", "status", "--json").json()["data"]
    assert status["equity"] == pytest.approx(
        run["metrics"]["total_return"] * 10_000 + 10_000, rel=1e-6
    )


def test_a_restart_gives_the_same_fills_and_no_duplicate_ids(home: Path) -> None:
    shutil.copy(ALPHAS / "sample_momentum.py", home / "alphas" / "sample_momentum.py")
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    from vector_trading.services import data

    data.generate_sample(settings, "sample_panel", 5, int(BARS), "60m", 7)

    def options(db: Path) -> paper.PaperOptions:
        return paper.PaperOptions(
            alpha="sample_momentum",
            dataset="sample_panel",
            max_order_value=1e9,
            buffer_bars=5000,
            db=db,
        )

    whole = home / "whole.sqlite3"
    paper.run_paper(
        settings, options(whole), paper.DatasetFeed(settings, "sample_panel"), _core.CancelToken()
    )

    halves = home / "halves.sqlite3"
    token = _core.CancelToken()
    seen = {"bars": 0}

    def stop_after_100(kind: str, payload: dict[str, Any]) -> None:
        if kind == "bar":
            seen["bars"] += 1
            if seen["bars"] == 100:
                token.cancel()

    with pytest.raises(CancelledError):
        paper.run_paper(
            settings,
            options(halves),
            paper.DatasetFeed(settings, "sample_panel"),
            token,
            stop_after_100,
        )
    second = paper.run_paper(
        settings, options(halves), paper.DatasetFeed(settings, "sample_panel"), _core.CancelToken()
    )
    assert second["restarted"] is True
    assert fills(halves) == fills(whole)
    ids = [f[0] for f in fills(halves)]
    assert len(ids) == len(set(ids))
    assert paper.status(halves)["equity"] == pytest.approx(paper.status(whole)["equity"], rel=1e-12)


def test_max_order_value_is_required(ready: Callable[..., Any]) -> None:
    out = ready(*START, "--json")
    assert out.code == 1 and "max-order-value" in out.json()["error"]["message"]


def test_a_stopped_state_ends_the_session_and_stop_file_works(
    ready: Callable[..., Any], home: Path
) -> None:
    assert ready(*START, *LIMIT).code == 0
    db = home / "data" / "paper.sqlite3"
    stopped = ready("paper", "stop", "--json").json()["data"]
    assert stopped["control_state"] == "stopped" and stopped["stop_file"] is True
    # A new process with the same state sees the stop request and trades no further bar.
    summary = ready(*START, *LIMIT, "--json").json()["data"]
    assert summary["bars_processed"] == 0 and summary["stopped"] is True
    ready("paper", "resume")
    assert not db.with_name("STOP").exists()
    assert "running" in ready("paper", "status").stdout


def test_a_stop_that_cannot_write_the_row_exits_0_and_says_so(
    ready: Callable[..., Any], home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert ready(*START, *LIMIT).code == 0
    monkeypatch.setattr(paper, "STOP_SECONDS", 0.1)
    shape = set(ready("paper", "stop", "--json").json()["data"])
    db = home / "data" / "paper.sqlite3"
    with sqlite3.connect(db, isolation_level=None) as other:
        other.execute("BEGIN IMMEDIATE")
        document = ready("paper", "stop", "--json")
        text = ready("paper", "stop")
        other.execute("ROLLBACK")
    assert (document.code, text.code) == (0, 0)
    (warning,) = document.json()["warnings"]
    assert "The control row was not written" in warning and "STOP file" in warning
    assert set(document.json()["data"]) == shape
    assert "Stop requested." in text.stdout and "Warning: The control row" in text.stdout


def test_a_new_session_after_a_stop_trades_and_archives_both_files(
    ready: Callable[..., Any], home: Path
) -> None:
    first = ready(*START, *LIMIT, "--json").json()["data"]
    assert ready("paper", "stop").code == 0
    second = ready(*START, *LIMIT, "--new-session", "--json").json()["data"]
    assert second["bars_processed"] == first["bars_processed"] > 0
    assert second["stopped"] is False and second["session"] != first["session"]
    kept = sorted(p.suffix for p in (home / "data").glob("paper.*") if p.suffix != ".sqlite3")
    assert kept == [".STOP", ".old"]
    assert "running" in ready("paper", "status").stdout


class Follower:
    """A real ``paper start`` process on a followed dataset that gets no bar. It would look for one
    after an hour, so whatever it does before that it does in the wait."""

    def __init__(self, home: Path, *more: str) -> None:
        feed = (*START[:-1], "dataset:sample_panel:follow", "--poll", "3600")
        command = (sys.executable, "-m", "vector_trading.cli.main", *feed, *LIMIT, *more)
        self.process = subprocess.Popen(
            (*command, "--ndjson"), env={**os.environ, "VT_HOME": str(home)},
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
        )  # fmt: skip
        self.lines: queue.Queue[dict[str, Any]] = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        assert self.process.stdout is not None
        for line in self.process.stdout:
            self.lines.put(json.loads(line))

    def until(self, event: str) -> dict[str, Any]:
        while True:
            line = self.lines.get(timeout=60)
            if line["event"] == event:
                return line


def session_id(db: Path) -> str | None:
    """The session of ``db`` once its history is stored; it only reads, also while one starts."""
    with suppress(sqlite3.Error), closing(sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True)) as c:
        found = c.execute("SELECT id FROM sessions WHERE EXISTS (SELECT 1 FROM bars)").fetchone()
        return found and found[0]
    return None


def test_a_waiting_session_hears_pause_resume_stop_and_frees_its_files(
    ready: Callable[..., Any], home: Path
) -> None:
    db = home / "data" / "paper.sqlite3"
    running: list[Follower] = []

    def start(*more: str) -> Follower:
        """A session that has stored its history, so it waits for a bar."""
        old = session_id(db)
        running.append(Follower(home, *more))
        deadline = time.monotonic() + 60
        while session_id(db) in (None, old):
            assert running[-1].process.poll() is None and time.monotonic() < deadline
            time.sleep(0.05)
        return running[-1]

    def control(command: str, *more: str) -> dict[str, Any]:
        out = ready("paper", command, *more, "--json")
        assert out.code == 0, out.stdout
        assert not out.json().get("warnings")
        return out.json()["data"]

    try:
        first = start()
        assert control("pause")["control_state"] == "paused"
        assert first.until("notice")["message"].startswith("paused")
        assert control("resume")["control_state"] == "running"
        assert first.until("notice")["message"].startswith("running")
        control("stop")
        assert first.process.wait(30) == 0
        assert not list(db.parent.glob("*-wal"))
        second = start("--new-session")  # its files are free
        control("stop", "--flatten")  # it holds nothing, so there is nothing to wait for
        assert second.process.wait(30) == 0
        assert control("status")["counts"]["fills"] == 0
    finally:
        for one in running:
            one.process.kill()
            one.process.wait()


def test_a_flatten_that_needs_the_next_bars_says_so(ready: Callable[..., Any]) -> None:
    assert ready(*START, *LIMIT).code == 0
    held = ready("paper", "status", "--json").json()["data"]["positions"]
    out = ready("paper", "stop", "--flatten")
    assert held and out.code == 0
    assert "Warning: The positions close at the open of the next bars" in out.stdout
    assert "Warning" not in ready("paper", "stop").stdout


def test_a_different_alpha_needs_a_new_session(ready: Callable[..., Any], home: Path) -> None:
    assert ready(*START, *LIMIT).code == 0
    other = ("paper", "start", "-a", "sample_momentum", "--feed", "dataset:sample_panel")
    ready("alphas", "new", "second", "--template", "momentum")
    out = ready(*other[:3], "second", *other[4:], *LIMIT, "--json")
    assert out.code == 1 and "new-session" in out.json()["error"]["message"]
    renewed = ready(*other[:3], "second", *other[4:], *LIMIT, "--new-session", "--json")
    assert renewed.code == 0, renewed.stdout
    with pytest.raises(PaperError):
        paper.status(home / "missing.sqlite3")


def test_order_limits_reduce_big_orders(ready: Callable[..., Any], home: Path) -> None:
    out = ready(*START, "--max-order-value", "500", "--buffer-bars", "5000", "--quiet", "--json")
    assert out.code == 0, out.stderr
    with sqlite3.connect(home / "data" / "paper.sqlite3") as conn:
        values = [q * p for q, p in conn.execute("SELECT qty, price FROM fills").fetchall()]
        codes = {r[0] for r in conn.execute("SELECT code FROM events").fetchall()}
    assert values and max(values) <= 500 * 1.001
    assert "ORDER_REDUCED" in codes


def test_signal_prints_targets_and_orders(ready: Callable[..., Any]) -> None:
    data = ready("signal", "-a", "sample_momentum", "-d", "sample_panel", "--json").json()["data"]
    assert data["targets"] and data["alpha"] == "sample_momentum"
    assert "Orders" in ready("signal", "-a", "sample_momentum", "-d", "sample_panel").stdout


def test_a_stale_bar_is_filled_and_marked_but_decides_nothing(home: Path) -> None:
    from datetime import UTC, datetime

    shutil.copy(ALPHAS / "sample_momentum.py", home / "alphas" / "sample_momentum.py")
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    from vector_trading.services import data

    data.generate_sample(settings, "sample_panel", 3, 120, "60m", 7)
    db = home / "stale.sqlite3"
    opts = paper.PaperOptions(
        alpha="sample_momentum",
        dataset="sample_panel",
        max_order_value=1e9,
        db=db,
        realtime=True,
        buffer_bars=5000,
    )
    paper.run_paper(
        settings,
        opts,
        paper.DatasetFeed(settings, "sample_panel"),
        _core.CancelToken(),
        clock=lambda: datetime(2035, 1, 1, tzinfo=UTC),  # years after the bars: every bar is stale
    )
    with sqlite3.connect(db) as conn:
        decided = conn.execute("SELECT COUNT(*) FROM equity WHERE decided = 1").fetchone()[0]
        stale = conn.execute("SELECT COUNT(*) FROM events WHERE code = 'STALE_BAR'").fetchone()[0]
        fills_n = conn.execute("SELECT COUNT(*) FROM fills").fetchone()[0]
    assert decided == 0 and stale > 50 and fills_n == 0


def test_the_live_feed_downloads_history_and_stops(home: Path) -> None:
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    spec = paper.parse_live_feed("synthetic:random-walk:ALPHA,BRAVO:1d")
    assert spec["dataset_id"] == "paper_synthetic_random-walk"
    messages: list[str] = []
    stop = paper.start_live_feed(settings, spec, None, messages.append, poll=1.0, history_days=40)
    try:
        info = __import__("vector_trading.services.data", fromlist=["x"]).dataset_info(
            settings, spec["dataset_id"]
        )
        assert info["rows"] > 20 and info["symbols"] == ["ALPHA", "BRAVO"]
    finally:
        stop()
    with pytest.raises(Exception, match="live:SOURCE:MARKET"):
        paper.parse_live_feed("synthetic")


def test_an_alpha_session_names_no_strategy(ready: Callable[..., Any]) -> None:
    assert ready(*START, *LIMIT).code == 0
    status = ready("paper", "status", "--json").json()["data"]

    assert status["session"]["strategy"] is None
    assert status["members"] == [] and status["residual"] is None
    text = ready("paper", "status").stdout
    assert "sample_momentum" in text and "netting" not in text
    both = ready(*START, *LIMIT, "--strategy", "blend@1", "--new-session", "--json")
    assert both.code == 1 and "--strategy cannot be used with --alpha" in both.stdout


def _csv_of(parquet: Path, mixed: bool) -> str:
    """The panel as CSV text with ISO times; ``mixed`` writes each bar's time in another form."""
    import polars as pl

    frame = pl.read_parquet(parquet)
    forms = ("%Y-%m-%dT%H:%M:%SZ",) if not mixed else (
        "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S+00:00",
    )  # fmt: skip
    times = [
        when.strftime("%Y-%m-%d")
        if mixed and when.hour == 0
        else when.strftime(forms[i % 3 if mixed else 0])
        for i, when in enumerate(frame["datetime"].to_list())
    ]
    return frame.with_columns(pl.Series("datetime", times)).write_csv()


@pytest.mark.parametrize("mixed", [False, True], ids=["iso", "mixed"])
def test_a_csv_import_then_paper_start_trades_its_bars(
    ready: Callable[..., Any], home: Path, mixed: bool
) -> None:
    text = _csv_of(home / "data" / "sample_panel.parquet", mixed)
    imported = ready(
        "data", "import", "-", "--id", "csv_panel", "--filename", "panel.csv", "--json", input=text
    )
    assert imported.code == 0, imported.stderr
    feed = ("paper", "start", "-a", "sample_momentum", "--feed", "dataset:csv_panel")
    out = ready(*feed, *LIMIT, "--json")
    assert out.code == 0, out.stderr
    run = ready("backtest", "-a", "sample_momentum", "-d", "sample_panel", "--json").json()["data"]
    exported = ready("runs", "export", run["run_id"], "--what", "trades").stdout.splitlines()[1:]
    backtest = [tuple(line.split(",")[1:3]) for line in exported]
    paper_fills = [(s, side) for _, s, side, _, _ in fills(home / "data" / "paper.sqlite3")]
    assert len(paper_fills) > 10
    assert paper_fills == backtest


# -- the pre-check of a paper start (Spec 15 section 9, Spec 06 section 4.2) ----------------------


def test_paper_start_refuses_an_alpha_that_uses_future_data(
    gated: Callable[..., Any], home: Path
) -> None:
    out = gated(*start_of("leaky"), *LIMIT, "--json")

    assert out.code == 3, out.stdout
    error = out.json()["error"]
    assert error["code"] == "LOOKAHEAD" and "future data" in error["message"]
    assert not (home / "data" / "paper.sqlite3").exists()


def test_paper_start_refuses_an_alpha_that_raises_on_every_bar(
    gated: Callable[..., Any], home: Path
) -> None:
    out = gated(*start_of("raising"), *LIMIT, "--json")

    assert out.code == 1, out.stdout
    error = out.json()["error"]
    assert error["code"] == "ALPHA_ERROR" and "raising fails on every bar" in error["message"]
    assert not (home / "data" / "paper.sqlite3").exists()


def test_paper_start_needs_a_declared_lookback_for_an_unbounded_alpha(
    gated: Callable[..., Any], home: Path
) -> None:
    out = gated(*start_of("obv_raw"), *LIMIT, "--json")

    assert out.code == 1, out.stdout
    error = out.json()["error"]
    assert error["code"] == "CONFIG_ERROR"
    assert "Unbounded lookback" in error["message"] and "lookback=" in error["message"]
    assert not (home / "data" / "paper.sqlite3").exists()
    declared = gated(*start_of("obv_declared"), *LIMIT, "--json")
    assert declared.code == 0, declared.stdout
    assert declared.json()["data"]["bars_processed"] > 0


def test_paper_start_needs_the_lookback_in_the_history_and_the_buffer(
    gated: Callable[..., Any], home: Path
) -> None:
    small = ("--max-order-value", "1000000", "--buffer-bars", "100", "--quiet", "--json")
    buffer = gated(*start_of("obv_declared"), *small)
    assert buffer.code == 1, buffer.stdout
    assert "obv_declared needs 272 bars: raise --buffer-bars" in buffer.json()["error"]["message"]

    assert gated("data", "sample", "short", "--bars", "120").code == 0
    history = gated(*start_of("obv_declared", "short"), *LIMIT, "--json")
    assert history.code == 1, history.stdout
    message = history.json()["error"]["message"]
    assert "obv_declared needs 272 bars of history and 'short' has 120" in message
    assert not (home / "data" / "paper.sqlite3").exists()


# -- what a paper start of a strategy version shows first (Spec 40 section 10.3) -----------------


def test_a_version_start_prints_its_three_blocks_and_every_warning() -> None:
    block = {"total_return": 0.12, "sharpe_ratio": 1.1, "max_drawdown": -0.08}
    shown = {
        "strategy": {"name": "blend", "version": 3},
        "reproducible": "reproduced on engine 1.0.0 by run r_1, 2026-12-01T00:00:00Z",
        "metrics": {
            "out_of_sample": block,
            "in_sample": {**block, "sharpe_ratio": 2.0},
            "equal_weight": {**block, "sharpe_ratio": 0.9},
        },
        "warnings": [
            {"severity": "warning", "code": "oos_below_half", "message": "half of in-sample"},
            {"severity": "note", "code": "short_oos", "message": "a short period"},
        ],
    }

    text = evidence_text(shown)

    assert "blend@3" in text and "reproduced on engine 1.0.0" in text
    for name in ("out of sample", "in sample", "equal weight"):
        assert name in text
    assert "Sharpe 2.00" in text and "Sharpe 0.90" in text
    assert "oos_below_half: half of in-sample" in text and "short_oos: a short period" in text
    assert "Warnings: none" in evidence_text({**shown, "warnings": []})


# -- --db names a paper state file or a new one --------------------------------------------------


@pytest.fixture
def typed(ready: Callable[..., Any], monkeypatch: pytest.MonkeyPatch) -> Callable[..., Any]:
    """``ready``, with every ``--db`` taken as typed by a person on their own terminal."""
    from vector_trading.cli import runner

    monkeypatch.setattr(runner, "_typed_local", lambda _values: True)
    return ready


def test_db_with_a_file_that_is_not_paper_state_gives_a_user_error(
    typed: Callable[..., Any], home: Path
) -> None:
    notes = home / "notes.txt"
    notes.write_text("my notes, not a database\n" * 40)
    other = home / "other.sqlite3"
    with sqlite3.connect(other) as conn:
        conn.execute("CREATE TABLE sessions (id TEXT PRIMARY KEY, token TEXT)")
        conn.execute("INSERT INTO sessions VALUES ('s1', 'kept')")
    store = home / "data" / "vt.sqlite"
    assert typed("runs", "list").code == 0 and store.exists()  # the home's own database
    commands = [
        ("paper", "status"),
        ("paper", "pause"),
        ("paper", "stop"),
        ("paper", "table", "fills"),
        (*START, *LIMIT),
        (*START, *LIMIT, "--new-session"),
    ]
    for path in (notes, other, store):
        before = path.read_bytes()
        for command in commands:
            out = typed(*command, "--db", str(path), "--json")
            assert out.code == 1, (command, path, out.stdout)
            error = out.json()["error"]
            assert error["code"] == "PAPER_ERROR", (command, path, error)
            assert f"{path} is not a paper state file" in error["message"]
        assert path.read_bytes() == before
        assert not path.with_name("STOP").exists()
    assert sorted(p.name for p in home.iterdir() if p.name.endswith(".old")) == []


def test_db_with_a_new_or_a_paper_state_file_still_works(
    typed: Callable[..., Any], home: Path
) -> None:
    db = home / "mine" / "paper.sqlite3"
    assert typed(*START, *LIMIT, "--db", str(db)).code == 0
    assert typed("paper", "status", "--db", str(db), "--json").json()["data"]["counts"]["fills"]
    empty = home / "empty.sqlite3"
    empty.touch()
    assert typed("paper", "status", "--db", str(empty), "--json").code == 0
