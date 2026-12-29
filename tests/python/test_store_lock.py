"""Writes of the store and of dataset files across processes (Spec 27 section 11.5): every writer
takes the lock, a wait over the timeout fails by name, a dead holder frees it, and two processes
never lose each other's bars. Temporary homes only."""

from __future__ import annotations

import json
import os
import re
import signal
import sqlite3
import subprocess
import sys
import textwrap
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import polars as pl
import pytest
from fake_vendor import serve

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading import _core, api
from vector_trading.errors import ConfigError, DataError, StoreError
from vector_trading.services import data, data_migrate, dataset_meta, downloads, store_recover
from vector_trading.services.bots._lock import is_locked
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.sources import Http
from vector_trading.services.store import Store

pytestmark = pytest.mark.integration

START = datetime(2026, 3, 2, 3, 0, tzinfo=UTC)
BUSY = "is being written by another vth process. Try again when it ends."


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return load_settings({"VT_HOME": str(tmp_path)}).ensure()


def spawn(code: str, *args: object) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, "-c", textwrap.dedent(code), *map(str, args)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


HOLD = """
    import sys
    from vector_trading import _core
    with _core.FileLock(sys.argv[1]):
        print("held", flush=True)
        sys.stdin.readline()
"""


@contextmanager
def held_elsewhere(lock: Path) -> Iterator[subprocess.Popen[str]]:
    """Another process holds ``lock`` inside the block."""
    child = spawn(HOLD, lock)
    try:
        assert child.stdout is not None
        assert child.stdout.readline() == "held\n"
        yield child
    finally:
        child.kill()
        child.communicate(timeout=30)


def bars(symbol: str, first: int, count: int) -> pl.DataFrame:
    times = [START + timedelta(minutes=first + i) for i in range(count)]
    price = [10.0] * count
    return pl.DataFrame(
        {
            "datetime": times,
            "symbol": [symbol] * count,
            "open": price,
            "high": price,
            "low": price,
            "close": price,
            "volume": price,
        }
    ).with_columns(pl.col("datetime").cast(pl.Datetime("ns", "UTC")))


def sample(settings: Settings, dataset_id: str = "panel") -> Path:
    data.generate_sample(settings, dataset_id, symbols=2, bars_per_symbol=30)
    return settings.data_dir / f"{dataset_id}.parquet"


# ---- the one-time migration ---------------------------------------------------------------------

DAY = datetime(2024, 3, 4, tzinfo=UTC)
OLD_END, NEW_END = timedelta(hours=8), timedelta(hours=7, minutes=45)


def daily(symbol: str, *days: int) -> pl.DataFrame:
    """Daily bars as an earlier version ended them, at 08:00 UTC."""
    n = len(days)
    frame = bars(symbol, 0, n)
    times = [DAY + timedelta(days=d) + OLD_END for d in days]
    return frame.with_columns(pl.Series("datetime", times, dtype=pl.Datetime("ns", "UTC")))


def stored(frame: pl.DataFrame) -> pl.DataFrame:
    """``frame`` as rows of a daily file of the store."""
    return frame.with_columns(
        pl.lit("dnse").alias("source"),
        pl.lit("hose").alias("market"),
        pl.col("symbol").alias("instrument"),
        pl.lit(1.0).alias("scale"),
    ).select(
        "datetime", "source", "market", "symbol", "instrument",
        "open", "high", "low", "close", "volume", "scale",
    )  # fmt: skip


def old_home(settings: Settings) -> tuple[Path, Path, Path]:
    """A home to migrate: a Vietnamese daily dataset, a second one and a daily store file."""
    for name in ("hose", "other"):
        daily("FPT", 0).write_parquet(settings.data_dir / f"{name}.parquet")
        sidecar = {
            "id": name, "source": "dnse", "market": "hose", "interval": "1d",
            "symbols": ["FPT"], "scale": None, "request": {}, "skipped": [], "live": False,
        }  # fmt: skip
        (settings.data_dir / f"{name}.meta.json").write_text(json.dumps(sidecar))
    folder = settings.data_dir / "store" / "1d"
    folder.mkdir(parents=True)
    stored(daily("FPT", 0)).write_parquet(folder / "2024.parquet")
    data_migrate._DONE.discard(settings.data_dir)
    return settings.data_dir / "hose.parquet", settings.data_dir / "other.parquet", folder


def ends(path: Path) -> list[timedelta]:
    """The time of day of every bar of a file."""
    times = pl.read_parquet(path)["datetime"]
    return [t - t.replace(hour=0, minute=0) for t in times]


def marked(settings: Settings) -> bool:
    return (settings.data_dir / data_migrate.MARKER).is_file()


def migrate_again(settings: Settings) -> None:
    """The migration as the next start of vth runs it."""
    data_migrate._DONE.discard(settings.data_dir)
    data_migrate.ensure(settings)


def test_the_store_takes_the_lock_the_migration_names(settings: Settings) -> None:
    store = _core.Store(str(settings.data_dir / "store"))
    store.ingest(daily("FPT", 0).to_dict(as_series=False), "dnse", "hose", "1d")
    assert (settings.data_dir / "store" / ".lock" / "1d-2024.lock").is_file()


@pytest.mark.parametrize("busy", ["dataset", "store"])
def test_a_migration_that_cannot_lock_a_file_leaves_it_and_runs_again(
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    busy: str,
) -> None:
    hose, other, folder = old_home(settings)
    year = folder / "2024.parquet"
    monkeypatch.setattr(data, "LOCK_WAIT_S", 0.3)
    if busy == "dataset":
        lock = settings.data_dir / ".lock" / "hose.lock"
        kept, done = [hose, hose.with_suffix(".meta.json")], [other, year]
    else:
        lock = folder.parent / ".lock" / "1d-2024.lock"
        kept, done = [year], [hose, other]
    before = [path.read_bytes() for path in kept]

    with held_elsewhere(lock):
        data_migrate.ensure(settings)

    assert [path.read_bytes() for path in kept] == before
    assert BUSY in caplog.text
    assert not marked(settings)
    assert [ends(path) for path in done] == [[NEW_END]] * 2  # the rest was migrated
    assert not list(settings.data_dir.rglob("*.tmp"))

    migrate_again(settings)
    assert [ends(path) for path in (hose, other, year)] == [[NEW_END]] * 3
    assert marked(settings)


# The child takes a lock, says so, then replaces the file before it lets go.
WRITE_UNDER_LOCK = """
    import os, sys, time
    from vector_trading import _core
    with _core.FileLock(sys.argv[1]):
        print("held", flush=True)
        time.sleep(1.5)
        os.replace(sys.argv[2], sys.argv[3])
"""


@pytest.mark.parametrize("kind", ["dataset", "store"])
def test_the_migration_keeps_the_bars_another_writer_adds_while_it_waits(
    settings: Settings, tmp_path: Path, kind: str
) -> None:
    hose, _, folder = old_home(settings)
    more = tmp_path / "more.parquet"
    if kind == "dataset":
        lock, target = settings.data_dir / ".lock" / "hose.lock", hose
        daily("FPT", 0, 1).write_parquet(more)
    else:
        lock, target = folder.parent / ".lock" / "1d-2024.lock", folder / "2024.parquet"
        stored(daily("FPT", 0, 1)).write_parquet(more)

    child = spawn(WRITE_UNDER_LOCK, lock, more, target)
    try:
        assert child.stdout is not None
        assert child.stdout.readline() == "held\n"
        data_migrate.ensure(settings)  # waits for the child's write, then reads it
    finally:
        child.communicate(timeout=30)

    assert child.returncode == 0
    assert ends(target) == [NEW_END, NEW_END]
    assert marked(settings)


def test_the_migration_does_not_wait_for_a_lock_it_holds(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # A rewrite locks the dataset again inside the migration's lock on it: no wait may happen.
    hose, other, _ = old_home(settings)
    monkeypatch.setattr(data, "LOCK_WAIT_S", 0.0)
    data_migrate.ensure(settings)
    assert BUSY not in caplog.text
    assert [ends(hose), ends(other)] == [[NEW_END]] * 2
    assert marked(settings)


def test_a_thread_that_holds_a_dataset_never_waits_for_the_migration(settings: Settings) -> None:
    # The other process runs the migration and would wait for the dataset this thread holds:
    # waiting for it here would be the two waiting for each other.
    hose, _, _ = old_home(settings)
    with held_elsewhere(settings.home / "locks" / "datasets.lock"), data.locked(hose):
        started = time.monotonic()
        data_migrate.ensure(settings)
        assert time.monotonic() - started < 5.0  # its own wait is 120 s
    assert not marked(settings)
    data_migrate.ensure(settings)  # not marked as done: the next use outside the lock runs it
    assert marked(settings)


def test_the_panel_of_the_python_api_is_written_under_its_lock(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VT_HOME", str(settings.home))
    write = data.write_parquet_atomic
    seen: list[str] = []

    def probe(frame: pl.DataFrame, target: Path) -> None:
        lock = target.parent / ".lock" / f"{target.stem}.lock"
        with pytest.raises(DataError, match=BUSY), _core.FileLock(str(lock), 0):
            pass
        seen.append(target.name)
        write(frame, target)

    monkeypatch.setattr(data, "write_parquet_atomic", probe)
    panel = data.to_panel(daily("FPT", 0, 1))
    with api._home(panel, "binance_spot"):
        pass
    assert seen == [f"{api.PANEL_ID}.parquet"]


# ---- the lock itself ----------------------------------------------------------------------------


def test_a_wait_over_the_timeout_raises_by_name(tmp_path: Path) -> None:
    lock = tmp_path / ".lock" / "majors_60m.lock"
    with held_elsewhere(lock):
        started = time.monotonic()
        with pytest.raises(DataError) as caught, _core.FileLock(str(lock), 0.4):
            pass
        assert time.monotonic() - started >= 0.4
    assert str(caught.value) == f"majors_60m {BUSY}"


def test_a_killed_holder_frees_its_lock(tmp_path: Path) -> None:
    lock = tmp_path / "a.lock"
    with held_elsewhere(lock) as child:
        child.send_signal(signal.SIGKILL)
        child.wait(timeout=30)
        with _core.FileLock(str(lock), 5.0):
            pass
    assert lock.is_file()  # a leftover lock file blocks nobody


def test_a_lock_is_freed_when_the_block_raises(tmp_path: Path) -> None:
    lock = str(tmp_path / "a.lock")
    with pytest.raises(KeyError), _core.FileLock(lock, 0):
        raise KeyError("x")
    with _core.FileLock(lock, 0):
        pass


def test_one_object_is_not_entered_twice(tmp_path: Path) -> None:
    lock = _core.FileLock(str(tmp_path / "a.lock"), 0)
    with lock, pytest.raises(ConfigError, match="already held"), lock:
        pass


@pytest.mark.parametrize("timeout", [-1.0, float("nan"), float("inf")])
def test_a_timeout_that_is_not_a_time_is_refused(tmp_path: Path, timeout: float) -> None:
    with pytest.raises(ConfigError, match="timeout_s"):
        _core.FileLock(str(tmp_path / "a.lock"), timeout)


def test_ctrl_c_stops_a_wait(tmp_path: Path) -> None:
    lock = tmp_path / "a.lock"
    waiter = """
        import sys
        from vector_trading import _core
        print("waiting", flush=True)
        try:
            with _core.FileLock(sys.argv[1], 60.0):
                print("taken")
        except KeyboardInterrupt:
            print("interrupted")
    """
    with held_elsewhere(lock):
        child = spawn(waiter, lock)
        assert child.stdout is not None
        assert child.stdout.readline() == "waiting\n"
        time.sleep(0.5)
        child.send_signal(signal.SIGINT)
        out, _ = child.communicate(timeout=30)
    assert out == "interrupted\n"


# ---- the OHLCV store ----------------------------------------------------------------------------


def test_two_processes_keep_every_bar_of_one_day_file(tmp_path: Path) -> None:
    root = tmp_path / "store"
    go = tmp_path / "go"
    writer = """
        import sys, time
        from datetime import datetime, timedelta, UTC
        from pathlib import Path
        from vector_trading import _core
        store, symbol, go = _core.Store(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
        print("ready", flush=True)
        while not go.exists():
            time.sleep(0.001)
        start = datetime(2026, 3, 2, 3, 0, tzinfo=UTC)
        for i in range(60):
            row = {"datetime": [start + timedelta(minutes=i)], "symbol": [symbol]}
            row |= {k: [1.0] for k in ("open", "high", "low", "close", "volume")}
            store.ingest(row, "dnse", "hose", "1m")
    """
    children = [spawn(writer, root, symbol, go) for symbol in ("AAA", "BBB")]
    for child in children:
        assert child.stdout is not None
        assert child.stdout.readline() == "ready\n"
    go.touch()
    for child in children:
        _, errors = child.communicate(timeout=240)
        assert child.returncode == 0, errors

    assert [p.name for p in sorted((root / "1m").iterdir())] == ["2026-03-02.parquet"]
    kept = pl.read_parquet(root / "1m" / "2026-03-02.parquet")
    assert kept.group_by("symbol").len().sort("symbol").rows() == [("AAA", 60), ("BBB", 60)]
    assert (root / ".lock" / "1m-2026-03-02.lock").is_file()


# ---- dataset files ------------------------------------------------------------------------------


def _upload(settings: Settings, path: Path) -> None:
    data.save_upload(settings, "panel", "new.parquet", path.read_bytes())


def _delete(settings: Settings, path: Path) -> None:
    data.delete_dataset(settings, "panel")


def _append(settings: Settings, path: Path) -> None:
    downloads._append_to_dataset(settings, "panel", bars("ZZZ", 0, 3))


def _save(settings: Settings, path: Path) -> None:
    frame = pl.read_parquet(path)
    dataset_meta.save(path, frame, dataset_meta.identity(path))


def _describe(settings: Settings, path: Path) -> None:
    frame = pl.read_parquet(path)
    dataset_meta.write(path, frame, dataset_meta.identity(path))


def _generate(settings: Settings, path: Path) -> None:
    data.generate_sample(settings, "panel", symbols=1, bars_per_symbol=40)


WRITERS = [_upload, _delete, _append, _save, _describe, _generate]


@pytest.mark.parametrize("write", WRITERS, ids=lambda f: f.__name__.strip("_"))
def test_every_dataset_writer_waits_for_the_lock_and_fails_after_the_wait(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, write: Callable[[Settings, Path], None]
) -> None:
    path = sample(settings)
    sidecar = dataset_meta.sidecar_path(path)
    before = (path.read_bytes(), sidecar.read_bytes())
    monkeypatch.setattr(data, "LOCK_WAIT_S", 0.3)
    with held_elsewhere(settings.data_dir / ".lock" / "panel.lock"):
        started = time.monotonic()
        with pytest.raises(DataError) as caught:
            write(settings, path)
        assert time.monotonic() - started >= 0.3
        assert str(caught.value) == f"panel {BUSY}"
        assert (path.read_bytes(), sidecar.read_bytes()) == before
        assert [f.name for f in settings.data_dir.glob(".*.tmp")] == []
        # readers take no lock
        assert data.dataset_info(settings, "panel")["rows"] == 60
        assert data.load_panel(settings, "panel") is not None
    write(settings, path)  # the holder is gone


def test_a_download_waits_for_the_lock_of_its_dataset(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = sample(settings)
    monkeypatch.setattr(data, "LOCK_WAIT_S", 0.3)
    with held_elsewhere(settings.data_dir / ".lock" / "other.lock"):
        data.generate_sample(settings, path.stem, symbols=1, bars_per_symbol=25)  # not its lock
    assert data.dataset_info(settings, "panel")["rows"] == 25


def test_a_download_keeps_the_bars_written_while_it_fetched(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    serve(monkeypatch, "dnse")
    opened = int(datetime(2024, 3, 4, tzinfo=UTC).timestamp()) * 1000
    during: list[pl.DataFrame] = []

    def vendor(request: httpx.Request) -> httpx.Response:
        for frame in during:  # a live feed appends while the vendor is asked
            downloads._append_to_dataset(settings, "vn", frame)
        return httpx.Response(200, json=[[opened, 20.0, 22.0, 19.0, 21.0, 100.0]])

    def get() -> None:
        body = {
            "source": "dnse",
            "market": "hose",
            "symbols": ["FPT"],
            "interval": "1d",
            "start": "2024-03-01",
            "end": "2024-03-31",
            "dataset_id": "vn",
            "mode": "merge",
        }
        http = Http(httpx.MockTransport(vendor), sleep=lambda seconds: None)
        downloads.run_download(settings, body, http=http)

    get()
    during.append(bars("FPT", 0, 2))
    get()

    kept = pl.read_parquet(settings.data_dir / "vn.parquet")
    assert kept.height == 3
    assert data.dataset_info(settings, "vn")["rows"] == 3


def test_two_processes_appending_to_one_dataset_keep_both(
    settings: Settings, tmp_path: Path
) -> None:
    path = sample(settings)
    before = pl.read_parquet(path).height
    go = tmp_path / "go"
    writer = """
        import sys, time
        from datetime import datetime, timedelta, UTC
        from pathlib import Path
        import polars as pl
        from vector_trading.services import downloads
        from vector_trading.services.settings import load_settings
        settings = load_settings({"VT_HOME": sys.argv[1]})
        symbol, go = sys.argv[2], Path(sys.argv[3])
        print("ready", flush=True)
        while not go.exists():
            time.sleep(0.001)
        start = datetime(2026, 3, 2, 3, 0, tzinfo=UTC)
        for i in range(15):
            row = {"datetime": [start + timedelta(minutes=i)], "symbol": [symbol]}
            row |= {k: [1.0] for k in ("open", "high", "low", "close", "volume")}
            frame = pl.DataFrame(row).with_columns(pl.col("datetime").cast(pl.Datetime("ns", "UTC")))
            downloads._append_to_dataset(settings, "panel", frame)
    """
    children = [spawn(writer, settings.home, symbol, go) for symbol in ("AAA", "BBB")]
    for child in children:
        assert child.stdout is not None
        assert child.stdout.readline() == "ready\n"
    go.touch()
    for child in children:
        _, errors = child.communicate(timeout=240)
        assert child.returncode == 0, errors
    assert pl.read_parquet(path).height == before + 30
    assert data.dataset_info(settings, "panel")["rows"] == before + 30


def test_the_thread_that_holds_a_dataset_may_take_it_again(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = sample(settings)
    monkeypatch.setattr(data, "LOCK_WAIT_S", 0.2)
    with data.locked(path):
        with data.locked(path):
            _save(settings, path)
        # still held after the inner block ended
        with pytest.raises(DataError), _core.FileLock(str(path.parent / ".lock/panel.lock"), 0):
            pass
    with _core.FileLock(str(path.parent / ".lock/panel.lock"), 0):
        pass


@pytest.mark.parametrize("write", [_upload, _delete, _append], ids=["upload", "delete", "append"])
def test_the_one_time_migration_runs_before_a_writer_takes_its_lock(
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    write: Callable[[Settings, Path], None],
) -> None:
    path = sample(settings)
    dataset_meta.sidecar_path(path).unlink()  # a home of an earlier version
    (settings.data_dir / data_migrate.MARKER).unlink(missing_ok=True)
    data_migrate._DONE.clear()
    monkeypatch.setattr(data, "LOCK_WAIT_S", 2.0)
    source = path
    if write is _upload:
        source = settings.home / "new.parquet"
        source.write_bytes(path.read_bytes())

    write(settings, source)

    assert (settings.data_dir / data_migrate.MARKER).is_file()


def test_lock_files_are_not_datasets(settings: Settings) -> None:
    sample(settings)
    assert (settings.data_dir / ".lock" / "panel.lock").is_file()
    assert [d["id"] for d in data.list_datasets(settings)] == ["panel"]
    names = {os.path.splitext(f)[1] for f in os.listdir(settings.data_dir / ".lock")}
    assert names == {".lock"}


# -- the lock of a running run (Spec 12 section 5.1) ----------------------------------------------


def _run_state(db: Path, run_id: str) -> tuple[str, str | None]:
    conn = sqlite3.connect(db)
    try:
        row = conn.execute("SELECT state, error FROM runs WHERE id=?", (run_id,)).fetchone()
    finally:
        conn.close()
    return row[0], row[1]


def test_a_running_run_holds_its_lock_until_its_end_update(settings: Settings) -> None:
    store = Store(settings.db_path)
    store.create_run("0123456789abcdef", "backtest", {})
    lock = store_recover.lock_path(settings.db_path, "0123456789abcdef")
    assert is_locked(lock)
    store.finish_run("0123456789abcdef", "succeeded", 1)
    assert not is_locked(lock)
    assert not lock.exists()
    store.close()


def test_a_run_of_a_live_store_is_not_interrupted_in_its_own_process(settings: Settings) -> None:
    store = Store(settings.db_path)
    store.create_run("0123456789abcdef", "backtest", {})
    assert store_recover.interrupt_dead_runs(settings.db_path) == []
    assert _run_state(settings.db_path, "0123456789abcdef") == ("running", None)
    store.close()
    assert store_recover.interrupt_dead_runs(settings.db_path) == ["0123456789abcdef"]
    assert _run_state(settings.db_path, "0123456789abcdef") == ("failed", "interrupted")


def test_a_running_row_with_no_lock_file_is_interrupted_and_gets_none(settings: Settings) -> None:
    Store(settings.db_path).close()
    conn = sqlite3.connect(settings.db_path)
    conn.execute(
        "INSERT INTO runs (id, kind, state, created, request_json) VALUES (?,?,?,?,?)",
        ("fedcba9876543210", "backtest", "running", "2026-01-01T00:00:00Z", "{}"),
    )
    conn.commit()
    conn.close()
    assert store_recover.interrupt_dead_runs(settings.db_path) == ["fedcba9876543210"]
    assert not store_recover.lock_path(settings.db_path, "fedcba9876543210").exists()


def test_a_run_whose_row_cannot_be_written_keeps_no_lock(settings: Settings) -> None:
    store = Store(settings.db_path)
    store.create_run("0123456789abcdef", "backtest", {})
    store.finish_run("0123456789abcdef", "succeeded", 1)
    with pytest.raises(StoreError):
        store.create_run("0123456789abcdef", "backtest", {})
    assert not is_locked(store_recover.lock_path(settings.db_path, "0123456789abcdef"))
    store.close()


def test_the_lock_file_name_is_plain_for_any_run_id(settings: Settings) -> None:
    lock = store_recover.lock_path(settings.db_path, "../a b/c")
    assert lock.parent == store_recover.lock_dir(settings.db_path)
    assert re.fullmatch(r"[0-9a-f]{32}\.lock", lock.name)


def test_the_run_lock_module_loads_no_heavy_library() -> None:
    code = (
        "import sys\n"
        "import vector_trading.services.store_recover\n"
        "print(sorted({'polars', 'httpx', 'pydantic', 'yaml', 'numpy', 'pandas'} & set(sys.modules)))\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=120, check=True
    )
    assert done.stdout.strip() == "[]"


def test_a_store_opened_through_a_link_locks_its_runs_next_to_the_file(tmp_path: Path) -> None:
    disk = tmp_path / "disk"
    disk.mkdir()
    Store(disk / "vt.sqlite").close()
    link = tmp_path / "home" / "vt.sqlite"
    link.parent.mkdir()
    link.symlink_to(disk / "vt.sqlite")
    store = Store(link)
    store.create_run("0123456789abcdef", "backtest", {})
    assert (
        store_recover.lock_path(link, "0123456789abcdef").parent
        == disk.resolve() / ".vt.sqlite.runs"
    )
    assert store_recover.interrupt_dead_runs(disk / "vt.sqlite") == []
    store.finish_run("0123456789abcdef", "succeeded", 1)
    store.close()
    assert sorted(p.name for p in link.parent.iterdir()) == ["vt.sqlite"]
