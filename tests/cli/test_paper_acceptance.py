"""Paper trading acceptance items of Spec 15 section 12 (lines 283, 284, 289 and 292).

Every session runs on the replay of a sample dataset in a temporary home: no venue, no account
and no network.
"""

import json
import logging
import os
import shutil
import sqlite3
import subprocess
import sys
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from vector_trading import _core
from vector_trading.services import data, paper
from vector_trading.services.settings import Settings, load_settings

ALPHAS = Path(__file__).resolve().parents[2] / "alphas"
MARKER = "vt-marker-7f3c1e9a-not-a-real-secret"


# Runs argv[1:] as the command line of a new terminal: the child leads its session and the
# foreground process group of a new pseudo-terminal, as a shell with job control starts it, so
# it is a person's own local call (issues 456 and 458). Its standard output and error stay this
# process's pipes, apart from each other.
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


@pytest.fixture
def local(home: Path) -> Callable[..., Any]:
    """``pbt``, but typed by a person on a real terminal (the same ``Out`` result)."""
    vth = str(Path(sys.executable).parent / "vth")

    from tests.cli.conftest import Out

    def run(*args: str) -> Out:
        environ = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
        done = subprocess.run(
            [sys.executable, "-c", TERMINAL, vth, *args, "--home", str(home)],
            capture_output=True,
            text=True,
            env=environ,
            stdin=subprocess.DEVNULL,
            timeout=600,
        )
        return Out(done.returncode, done.stdout, done.stderr)

    return run


@pytest.fixture(autouse=True)
def temporary_home(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("VT_HOME", str(home))
    for name in ("VT_DATA_DIR", "VT_ALPHAS_DIR", "VT_PROFILES_DIR", "VT_CONNECTORS"):
        monkeypatch.delenv(name, raising=False)


def settings_with_sample(home: Path, symbols: int, bars: int) -> Settings:
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    data.generate_sample(settings, "sample_panel", symbols, bars, "60m", 7)
    return settings


def write_alpha(home: Path, name: str, body: str) -> None:
    source = (
        "from vector_trading import DataFrame, Series, register_alpha\n\n\n"
        f'@register_alpha(name="{name}", lookback=1)\n'
        f"def {name}(df: DataFrame) -> Series:\n{body}"
    )
    (home / "alphas" / f"{name}.py").write_text(source)


def rows(db: Path, sql: str) -> list[tuple[Any, ...]]:
    with sqlite3.connect(db) as conn:
        return conn.execute(sql).fetchall()


# -- line 283: the buffer rejects duplicate and out-of-order batches and keeps its capacity ---


class ScriptedFeed(paper.DatasetFeed):
    """Replays the batches of a dataset in a fixed order, repeats and earlier bars included."""

    def __init__(self, settings: Settings, order: list[int]) -> None:
        super().__init__(settings, "sample_panel")
        self.all = self._batches()
        self.order = order

    def history(self) -> list[paper.Batch]:
        return []

    def batches(self, cancel: Any) -> Iterator[paper.Batch]:
        for index in self.order:
            cancel.check()
            yield self.all[index]


def test_the_buffer_skips_repeated_and_earlier_batches_and_keeps_its_capacity(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = settings_with_sample(home, 3, 40)
    # The probe reads how many rows it was given, which the prefix test of a paper start
    # refuses as future data; this test is about the buffer, so that check is left out.
    monkeypatch.setattr(paper.paper_gate, "ready", lambda *args: 2)
    # The probe's raw weight is the number of panel rows the alpha saw, over 1000.
    write_alpha(home, "acceptance_buffer_probe", "    return df['close'] * 0.0 + len(df) / 1000\n")
    # Bar 3 comes only after bar 5 (out of order); 5, 0 and 2 come twice (repeats). Bar 0 is
    # the warm-up bar: stored, never decided.
    order = [0, 1, 2, 4, 5, 3, 5, 0, 6, 7, 2, 8, 9]
    feed = ScriptedFeed(settings, order)
    db = home / "buffer.sqlite3"
    opts = paper.PaperOptions(
        alpha="acceptance_buffer_probe",
        dataset="sample_panel",
        max_order_value=1e9,
        buffer_bars=4,
        min_bars=2,
        db=db,
    )

    summary = paper.run_paper(settings, opts, feed, _core.CancelToken())

    times = [paper._iso(feed.all[i].time) for i in (0, 1, 2, 4, 5, 6, 7, 8, 9)]
    decided = times[1:]
    assert summary["bars_processed"] == 8
    assert rows(db, "SELECT datetime FROM equity ORDER BY datetime") == [(t,) for t in decided]
    assert rows(db, "SELECT DISTINCT datetime FROM bars ORDER BY datetime") == [(t,) for t in times]
    assert rows(db, "SELECT COUNT(*) FROM bars") == [(27,)]
    seen = rows(db, "SELECT datetime, MIN(raw_weight), MAX(raw_weight) FROM decisions GROUP BY 1")
    # 3 symbols times the buffered bars: 2 and 3 bars while it fills, then the cap of 4.
    expected = [(decided[0], 0.006, 0.006), (decided[1], 0.009, 0.009)]
    expected += [(t, 0.012, 0.012) for t in decided[2:]]
    assert seen == expected


# -- line 284: `signal` for the last bar equals the backtest's decision for that bar ---------


def test_signal_for_the_last_bar_equals_the_backtest_decision(
    pbt: Callable[..., Any], local: Callable[..., Any], home: Path
) -> None:
    shutil.copy(ALPHAS / "sample_momentum.py", home / "alphas" / "sample_momentum.py")
    assert pbt("data", "sample", "--bars", "240").code == 0
    # The backtest decides a bar only when a later bar exists to fill it, so the signal reads
    # the same panel without its newest bar: its last bar is one the backtest decided.
    full = pl.read_parquet(home / "data" / "sample_panel.parquet")
    head = home / "sample_head.parquet"
    full.filter(pl.col("datetime") < full["datetime"].max()).write_parquet(head)
    assert local("data", "import", str(head), "--id", "sample_head").code == 0
    signal = pbt("signal", "-a", "sample_momentum", "-d", "sample_head", "--json")
    assert signal.code == 0, signal.stderr
    decision = signal.json()["data"]
    run = pbt("backtest", "-a", "sample_momentum", "-d", "sample_panel", "--json")
    assert run.code == 0, run.stderr
    run_id = run.json()["data"]["run_id"]
    export = pbt("runs", "export", run_id, "--what", "positions", "--format", "json", "--json")
    assert export.code == 0, export.stderr
    table = json.loads(export.json()["data"]["content"])

    last = datetime.strptime(decision["datetime"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    keys = ("symbol", "raw_weight", "target_weight", "price", "rule")
    backtest = [
        {k: table[k][i] for k in keys}
        for i, when in enumerate(table["datetime"])
        if datetime.fromisoformat(when).astimezone(UTC) == last
    ]
    targets = [{k: t[k] for k in keys} for t in decision["targets"]]
    assert len(targets) == 5
    assert any(t["target_weight"] != 0 for t in targets)
    assert sorted(targets, key=lambda t: t["symbol"]) == sorted(backtest, key=lambda t: t["symbol"])


# -- line 289: three alpha errors in a row pause the session ---------------------------------


def test_three_alpha_errors_in_a_row_pause_the_session(home: Path) -> None:
    settings = settings_with_sample(home, 3, 40)
    times = [paper._iso(b.time) for b in paper.DatasetFeed(settings, "sample_panel")._batches()]
    # Bars 3 and 4 fail, bar 5 succeeds and resets the count, bars 6, 7 and 8 fail: paused.
    failing = [times[i] for i in (3, 4, 6, 7, 8)]
    write_alpha(
        home,
        "acceptance_flaky",
        f"    failing = {failing!r}\n"
        "    if df.end.strftime('%Y-%m-%dT%H:%M:%SZ') in failing:\n"
        "        raise RuntimeError('alpha failed on purpose')\n"
        "    return df['close'] * 0.0 + 0.1\n",
    )
    db = home / "errors.sqlite3"
    opts = paper.PaperOptions(
        alpha="acceptance_flaky",
        dataset="sample_panel",
        max_order_value=1e9,
        buffer_bars=5000,
        min_bars=2,
        db=db,
    )
    emitted: list[tuple[str, dict[str, Any]]] = []

    summary = paper.run_paper(
        settings,
        opts,
        paper.DatasetFeed(settings, "sample_panel"),
        _core.CancelToken(),
        lambda kind, payload: emitted.append((kind, payload)),
    )

    assert summary["bars_processed"] == 3
    assert paper.status(db)["control_state"] == "paused"
    assert rows(db, "SELECT state, updated_by FROM control") == [("paused", "engine")]
    assert rows(db, "SELECT datetime FROM equity ORDER BY datetime") == [
        (times[1],),
        (times[2],),
        (times[5],),
    ]
    codes = rows(db, "SELECT code, details FROM events WHERE code IN ('ALPHA_ERROR', 'PAUSED')")
    error = "alpha 'acceptance_flaky' raised RuntimeError: alpha failed on purpose"
    assert [(c, json.loads(d)) for c, d in codes] == [
        *[("ALPHA_ERROR", {"error": error, "datetime": t}) for t in failing],
        ("PAUSED", {"reason": "3 alpha errors in a row"}),
    ]
    errors = [p["datetime"] for kind, p in emitted if kind == "error"]
    assert errors == failing
    assert [kind for kind, _ in emitted].count("bar") == 3


# -- line 292: no secret-like value reaches the state file or the logs -----------------------


def test_no_secret_like_value_reaches_the_state_file_or_the_logs(
    pbt: Callable[..., Any],
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    for name in (
        "VT_CONNECTORS_BINANCE_API_KEY",
        "VT_CONNECTORS_BINANCE_API_SECRET",
        "BINANCE_API_KEY",
        "BINANCE_API_SECRET",
        "VT_API_TOKEN",
    ):
        monkeypatch.setenv(name, f"{name.lower()}-{MARKER}")
    shutil.copy(ALPHAS / "sample_momentum.py", home / "alphas" / "sample_momentum.py")
    assert pbt("data", "sample", "--bars", "300").code == 0
    caplog.set_level(logging.DEBUG)
    start = ("paper", "start", "-a", "sample_momentum", "--feed", "dataset:sample_panel")
    limits = ("--max-order-value", "1000000", "--buffer-bars", "5000")

    outputs = [
        pbt(*start, *limits, "--json"),
        pbt("paper", "status", "--json"),
        pbt("paper", "table", "events", "--limit", "5000", "--json"),
        pbt("paper", "stop", "--flatten"),
        pbt(*start, *limits),
        pbt("paper", "status"),
    ]

    assert [out.code for out in outputs] == [0] * len(outputs)
    db = home / "data" / "paper.sqlite3"
    assert rows(db, "SELECT COUNT(*) > 10 FROM fills") == [(1,)]
    for out in outputs:
        assert MARKER not in out.stdout
        assert MARKER not in out.stderr
    assert MARKER not in caplog.text
    written = [p for p in (home / "data").rglob("*") if p.is_file()]
    assert db in written
    for path in written:
        assert MARKER.encode() not in path.read_bytes(), path
