"""A dataset file is replaced atomically: a reader never sees a half-written Parquet file."""

from __future__ import annotations

import io
import threading
from pathlib import Path

import polars as pl

from vector_trading.services.data import write_parquet_atomic


def test_the_file_is_replaced_and_no_temporary_file_is_left(tmp_path: Path) -> None:
    target = tmp_path / "d.parquet"
    write_parquet_atomic(pl.DataFrame({"a": [1, 2]}), target)
    write_parquet_atomic(pl.DataFrame({"a": [1, 2, 3]}), target)
    assert pl.read_parquet(target).height == 3
    assert [p.name for p in tmp_path.iterdir()] == ["d.parquet"]


def test_a_reader_during_rewrites_always_gets_a_whole_file(tmp_path: Path) -> None:
    target = tmp_path / "d.parquet"
    write_parquet_atomic(pl.DataFrame({"a": list(range(50_000))}), target)
    stop = threading.Event()
    errors: list[BaseException] = []

    def writer() -> None:
        n = 0
        while not stop.is_set():
            n += 1
            write_parquet_atomic(pl.DataFrame({"a": list(range(50_000 + n))}), target)

    thread = threading.Thread(target=writer)
    thread.start()
    try:
        for _ in range(60):
            try:
                # readers take the whole file in one read (see services.data._read)
                assert pl.read_parquet(io.BytesIO(target.read_bytes())).height >= 50_000
            except BaseException as exc:  # a panic in the reader is a BaseException
                errors.append(exc)
    finally:
        stop.set()
        thread.join()
    assert not errors, errors[:1]
