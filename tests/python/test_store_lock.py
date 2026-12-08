"""Writes of the store and of dataset files across processes (Spec 27 section 11.5): every writer
takes the lock, a wait over the timeout fails by name, a dead holder frees it, and two processes
never lose each other's bars. Temporary homes only."""

from __future__ import annotations

import os
import signal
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

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading import _core
from vector_trading.errors import ConfigError, DataError
from vector_trading.services import data, data_migrate, dataset_meta, downloads
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.sources import Http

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


def test_a_download_keeps_the_bars_written_while_it_fetched(settings: Settings) -> None:
    stamp = int(datetime(2024, 3, 4, tzinfo=UTC).timestamp())
    during: list[pl.DataFrame] = []

    def vendor(request: httpx.Request) -> httpx.Response:
        for frame in during:  # a live feed appends while the vendor is asked
            downloads._append_to_dataset(settings, "vn", frame)
        quote = {"t": [stamp], "o": [20.0], "h": [22.0], "l": [19.0], "c": [21.0], "v": [100.0]}
        return httpx.Response(200, json=quote)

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
