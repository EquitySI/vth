"""A dataset is read while a live feed or a download replaces its file (issue 1290).

vth writes a dataset beside its file and renames it into place. Each read here has its file
replaced once, after it was opened for the first time, and its answer must be that of the whole
old file or of the whole new one.
"""

from __future__ import annotations

import ctypes
import json
import os
import shutil
import struct
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from vector_trading.services import (
    data_read,
    dataset_compare,
    dataset_meta,
    dataset_query,
    download_plan,
)
from vector_trading.services.settings import Settings, load_settings

posix = pytest.mark.skipif(sys.platform == "win32", reason="a scan gets the path on Windows")
linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")

START = datetime(2026, 1, 1, tzinfo=UTC)


def bars(symbols: str, count: int, price: float, **more: float) -> pl.DataFrame:
    """``count`` hourly bars of each letter of ``symbols``, and a column for each of ``more``."""
    numbers = dict.fromkeys(("open", "high", "low", "close"), price) | {"volume": 10.0} | more
    rows = [
        {"datetime": START + timedelta(hours=hour), "symbol": symbol, **numbers}
        for symbol in symbols
        for hour in range(count)
    ]
    return pl.DataFrame(rows, schema_overrides={"datetime": pl.Datetime("ns", "UTC")})


class Dataset:
    """The dataset ``d`` of a home and the two files that its reads may see. The sidecar is that of
    the old one: vth renames the data file first and the sidecar after it."""

    def __init__(self, settings: Settings, folder: Path, kind: str) -> None:
        self.settings = settings
        self.path = settings.data_dir / f"d.{kind}"
        self.old, self.new = folder / f"old.{kind}", folder / f"new.{kind}"
        # A feed may also bring a column, as a later version of a source does.
        old, new = bars("ABC", 4_000, 1.0), bars("AB", 900, 2.0, funding=0.5)
        if kind == "parquet":
            described = dataset_meta.sample("random-walk", 1, ["A", "B", "C"], interval="1h")
            dataset_meta.save(self.path, old, described)
            shutil.copy2(self.path, self.old)
            new.write_parquet(self.new)
        else:
            old.write_csv(self.old)
            new.write_csv(self.new)
            self.put(self.old)
        self.left = 0

    def put(self, source: Path) -> None:
        """Replace the dataset's file as a feed does: written beside it, then renamed."""
        beside = self.path.with_name(".beside.tmp")
        shutil.copy2(source, beside)
        os.replace(beside, self.path)

    def replace_once(self, *_: object) -> None:
        if self.left:
            self.left -= 1
            self.put(self.new)

    def assert_whole(self, read: Callable[[Dataset], Any]) -> None:
        """``read`` answers for one of the two files, though the file is replaced meanwhile."""
        answers = []
        for source in (self.new, self.old):
            self.put(source)
            answers.append(read(self))
        assert answers[0] != answers[1]
        self.left = 1
        got = read(self)
        assert self.left == 0, "the file was not replaced"
        assert got in answers


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return load_settings({"VT_HOME": str(tmp_path / "home")}).ensure()


@pytest.fixture
def dataset(settings: Settings, tmp_path: Path, request: pytest.FixtureRequest) -> Dataset:
    return Dataset(settings, tmp_path, getattr(request, "param", "parquet"))


# ---- the reads through Polars ----------------------------------------------------------------


def _filtered(data: Dataset) -> Any:
    wanted = [{"column": "close", "op": "gt", "value": 0.5}]
    return dataset_query.query(data.settings, "d", filters=wanted, sort="datetime", limit=5)


#: Every read that scans the Parquet file of a dataset.
SCANS: dict[str, Callable[[Dataset], Any]] = {
    "rows": lambda data: dataset_query.query(data.settings, "d", offset=700, limit=5),
    "filter": _filtered,
    "values": lambda data: dataset_query.values(data.settings, "d", "symbol"),
    "stats": lambda data: dataset_query.stats(data.settings, "d"),
    "chart": lambda data: dataset_compare.compare(data.settings, "d", "A", "B"),
    "inspect": lambda data: data_read.inspect_file(data.path),
    "held": lambda data: download_plan.held(data.settings, "d"),
}


@posix
@pytest.mark.parametrize("name", SCANS)
def test_a_scan_is_of_one_file(
    dataset: Dataset, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """Polars has read the end of the file when a query is planned, and then opens a path again
    for the data: the file is replaced between the two."""
    collect = pl.LazyFrame.collect

    def collect_late(self: pl.LazyFrame, *args: Any, **options: Any) -> Any:
        return collect(self, *args, post_opt_callback=dataset.replace_once, **options)

    monkeypatch.setattr(pl.LazyFrame, "collect", collect_late)
    dataset.assert_whole(SCANS[name])


@pytest.mark.parametrize(
    ("dataset", "owner", "step"),
    [("parquet", dataset_meta, "current"), ("csv", data_read, "_read")],
    indirect=["dataset"],
    ids=["footer", "fingerprint"],
)
def test_the_facts_are_of_one_file(
    dataset: Dataset, monkeypatch: pytest.MonkeyPatch, owner: Any, step: str
) -> None:
    """The size and the time come first, then the footer or the rows, then the fingerprint."""
    real = getattr(owner, step)

    def then_replaced(*args: Any, **options: Any) -> Any:
        found = real(*args, **options)
        dataset.replace_once()
        return found

    monkeypatch.setattr(owner, step, then_replaced)
    dataset.assert_whole(lambda data: data_read.dataset_info(data.settings, "d"))


class Opens:
    """Counts how often a file is opened, by any library of this process (inotify)."""

    OPEN, CLOSE = 0x20, 0x10

    def __init__(self, path: Path) -> None:
        libc = ctypes.CDLL(None, use_errno=True)
        self.fd = libc.inotify_init1(os.O_NONBLOCK)
        # The closes keep two opens apart: equal events in a row are counted as one.
        assert libc.inotify_add_watch(self.fd, os.fsencode(path), self.OPEN | self.CLOSE) > 0

    def count(self) -> int:
        try:
            events = os.read(self.fd, 1 << 16)
        except BlockingIOError:
            return 0
        finally:
            os.close(self.fd)
        return sum(bool(mask & self.OPEN) for _, mask, _, _ in struct.iter_unpack("iIII", events))


@linux
@pytest.mark.parametrize("dataset", ["csv"], indirect=True)
@pytest.mark.parametrize(
    "read",
    [
        lambda data: dataset_query.query(data.settings, "d", limit=5),
        lambda data: data_read.inspect_file(data.path),
        lambda data: data_read.read_frame(data.settings, "d"),
    ],
    ids=["rows", "inspect", "frame"],
)
def test_a_csv_file_is_opened_once(dataset: Dataset, read: Callable[[Dataset], Any]) -> None:
    """Polars opens the path of a CSV file twice inside one call, where no test can step in."""
    read(dataset)
    opens = Opens(dataset.path)
    read(dataset)
    assert opens.count() == 1


# ---- the view that DuckDB reads --------------------------------------------------------------

# The steps of the SQL child, with the file replaced at the step argv[2]. A process of its own:
# only ``data_sql``'s child imports DuckDB.
SQL_CHILD = """\
import json, os, shutil, sys
import duckdb
from vector_trading.services import data_sql

data, step, new = json.loads(sys.argv[1]), sys.argv[2], sys.argv[3]

def replace(now):
    if now == step:
        shutil.copy2(new, ".beside.tmp")
        os.replace(".beside.tmp", data["file"])

class Connection:
    step = "columns"
    def __init__(self, real):
        self.real = real
    def __getattr__(self, name):
        return getattr(self.real, name)
    def sql(self, *args):
        found = self.real.sql(*args)
        found.columns
        replace(self.step)
        return found

con = Connection(data_sql._connect(duckdb, 512))
data_sql._open_box(con, data)
replace("question")
con.step = "rows"
sql = "SELECT * EXCLUDE (datetime) FROM data ORDER BY symbol DESC"
page = data_sql._page(duckdb, con, {"sql": sql, "offset": 0, "limit": 1})
print(json.dumps([[column["name"] for column in page["columns"]], page["rows"][0]]))
"""


@linux
@pytest.mark.parametrize("dataset", ["parquet", "csv"], indirect=True)
@pytest.mark.parametrize("step", ["columns", "question", "rows"])
def test_a_sql_question_is_of_one_file(dataset: Dataset, step: str) -> None:
    """The file is replaced after DuckDB looked at its columns for the view, before the question,
    and between the columns of the answer and its rows."""
    data = {"folder": str(dataset.path.parent.resolve()), "file": dataset.path.name}
    done = subprocess.run(
        [sys.executable, "-c", SQL_CHILD, json.dumps(data), step, str(dataset.new)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    names = ["symbol", "open", "high", "low", "close", "volume"]
    old = [names, ["C", 1.0, 1.0, 1.0, 1.0, 10.0]]
    new = [[*names, "funding"], ["B", 2.0, 2.0, 2.0, 2.0, 10.0, 0.5]]
    assert json.loads(done.stdout) in (old, new)
    assert dataset.path.read_bytes() == dataset.new.read_bytes()
