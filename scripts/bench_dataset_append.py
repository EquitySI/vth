"""Benchmark: how to append realtime OHLCV bars to a Polars dataset.

Two storage layouts are compared on simulated 1-minute bars:

* ``A`` - ONE frame for all symbols (``ohlcv 1m -> one dataset``)
* ``B`` - ONE frame per symbol    (``vn30f1m_ohlcv_1m -> one dataset per symbol``)

Duplicates only ever hit the newest minute: a bar is re-sent while it forms, so a tick holds the
previous minute again (changed), the new minute and the new minute updated once more. Last write
wins and only the tail of the stored data is checked.

Sections (``python scripts/bench_dataset_append.py <section> [--quick]``):
  convert  list of rows -> DataFrame
  append   append cost per layout / batch shape / store size
  frag     chunk fragmentation of ``concat(rechunk=False)``
  threads  one or more writers plus readers on the same data
  resample append + get + resample
  disk     persisted store: whole-file rewrite vs per-symbol vs per-day vs segments
  segments append-only segment files: read cost vs segment count
  rust     the shipped store (vt-io, Rust) through _core.Store
  verify   every layout gives the same data as a brute-force reference

Results are printed as JSON lines (``RESULT {...}``) so a run can be parsed into a report.
No numpy / pandas: the repository forbids them.
"""

# ruff: noqa: B023, S311, RUF005, RUF012, SIM108, SIM114, UP031
# (a benchmark: seeded `random` is simulated data, closures run inside their own loop turn)
from __future__ import annotations

import json
import random
import statistics
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import polars as pl

from vector_trading import _core
from vector_trading.services.settings import Settings


class _Legacy:
    """The single-file Python store that this benchmark measured first (kept as the baseline): one
    ``ohlcv.parquet``, an append reads it all, runs ``unique`` on the 5-column key, sorts, and
    rewrites it. The shipped store is ``vt-io`` (Rust): see the ``rust`` section."""

    STORE = "store/ohlcv.parquet"
    KEY = ["source", "market", "symbol", "interval", "datetime"]
    SCHEMA: dict[str, Any] = {
        "datetime": pl.Datetime("us", "UTC"), "source": pl.String, "market": pl.String,
        "symbol": pl.String, "instrument": pl.String, "interval": pl.String,
        "open": pl.Float64, "high": pl.Float64, "low": pl.Float64, "close": pl.Float64,
        "volume": pl.Float64, "scale": pl.Float64,
    }  # fmt: skip

    @staticmethod
    def store_path(settings: Settings) -> Path:
        return settings.data_dir / _Legacy.STORE

    @staticmethod
    def ingest(settings: Settings, frame: pl.DataFrame, *, source: str, market: str,
               interval: str, suffix: str = "", scale: float | None = None) -> int:  # fmt: skip
        new = (
            frame.select("datetime", "symbol", "open", "high", "low", "close", "volume")
            .with_columns(
                pl.lit(source).alias("source"),
                pl.lit(market).alias("market"),
                pl.lit(interval).alias("interval"),
                (pl.col("symbol") + pl.lit(suffix)).alias("instrument"),
                pl.lit(float(scale or 1.0)).alias("scale"),
            )
            .select(list(_Legacy.SCHEMA))
            .cast(_Legacy.SCHEMA)  # type: ignore[arg-type]
        )
        path = _Legacy.store_path(settings)
        old = pl.read_parquet(path) if path.is_file() else None
        merged = new if old is None else pl.concat([old, new])
        merged = merged.unique(subset=_Legacy.KEY, keep="last", maintain_order=True).sort(
            _Legacy.KEY
        )
        if old is not None and merged.equals(old):
            return 0
        path.parent.mkdir(parents=True, exist_ok=True)
        merged.write_parquet(path, row_group_size=200_000, statistics=True)
        return merged.height - (old.height if old is not None else 0) or 1

    @staticmethod
    def resample(frame: pl.DataFrame, src_s: int, dst_s: int) -> pl.DataFrame:
        bucket = (pl.col("datetime") - pl.duration(seconds=src_s)).dt.truncate(f"{dst_s}s")
        grouped = (
            frame.sort("symbol", "datetime")
            .with_columns(bucket.alias("_b"))
            .group_by("symbol", "_b", maintain_order=True)
            .agg(
                pl.col("datetime").max(), pl.col("open").first(), pl.col("high").max(),
                pl.col("low").min(), pl.col("close").last(), pl.col("volume").sum(),
            )
        )  # fmt: skip
        newest = pl.col("_b") == pl.col("_b").max().over("symbol")
        unfinished = pl.col("_b") + pl.duration(seconds=dst_s) > pl.col("datetime").max().over(
            "symbol"
        )
        return grouped.filter(~(newest & unfinished)).select(
            "datetime", "symbol", "open", "high", "low", "close", "volume"
        )


ohlcv = _Legacy

T0 = datetime(2025, 1, 1, tzinfo=UTC)
MIN = timedelta(minutes=1)
BARS = ["open", "high", "low", "close", "volume"]
SCHEMA: dict[str, Any] = {
    "datetime": pl.Datetime("us", "UTC"),
    "symbol": pl.String,
    "open": pl.Float64,
    "high": pl.Float64,
    "low": pl.Float64,
    "close": pl.Float64,
    "volume": pl.Float64,
}
KEY = ["symbol", "datetime"]
QUICK = "--quick" in sys.argv


def emit(section: str, **fields: Any) -> None:
    print("RESULT " + json.dumps({"section": section, **fields}, default=str), flush=True)


def timeit(fn: Callable[[], Any], repeat: int = 7, warm: int = 1) -> dict[str, float]:
    for _ in range(warm):
        fn()
    xs = []
    for _ in range(repeat):
        t = time.perf_counter()
        fn()
        xs.append((time.perf_counter() - t) * 1000)
    return stats(xs)


def stats(xs: list[float]) -> dict[str, float]:
    xs = sorted(xs)
    return {
        "p50_ms": round(statistics.median(xs), 3),
        "mean_ms": round(statistics.fmean(xs), 3),
        "p95_ms": round(xs[min(len(xs) - 1, int(len(xs) * 0.95))], 3),
        "max_ms": round(xs[-1], 3),
        "n": len(xs),
    }


# ---- simulated data ---------------------------------------------------------------------------


def symbols(n: int) -> list[str]:
    return [f"S{i:04d}" for i in range(n)]


def history(n_sym: int, bars: int) -> pl.DataFrame:
    """``bars`` minutes for ``n_sym`` symbols, symbol-major, bar ends T0+1m .. T0+bars m."""
    stamps = pl.datetime_range(T0 + MIN, T0 + bars * MIN, "1m", time_zone="UTC", eager=True)
    frame = pl.DataFrame({"symbol": symbols(n_sym)}).join(
        pl.DataFrame({"datetime": stamps}), how="cross"
    )
    i = pl.int_range(pl.len())
    noise = lambda salt: ((i + salt).hash(7) % 2001 - 1000).cast(pl.Float64) / 1e4  # noqa: E731
    base = 100.0 + (pl.col("symbol").hash(3) % 100).cast(pl.Float64)
    return (
        frame.with_columns(
            (base + noise(1)).alias("open"),
            (base + noise(2)).alias("close"),
            (noise(3).abs()).alias("_h"),
            (noise(4).abs()).alias("_l"),
            ((i + 5).hash(7) % 1000 + 100).cast(pl.Float64).alias("volume"),
        )
        .with_columns(
            (pl.max_horizontal("open", "close") + pl.col("_h")).alias("high"),
            (pl.min_horizontal("open", "close") - pl.col("_l")).alias("low"),
        )
        .select(list(SCHEMA))
        .cast(SCHEMA)  # type: ignore[arg-type]
    )


def tick(minute: int, syms: list[str], rng: random.Random, history_bars: int) -> list[tuple]:
    """The rows one consumer buffer holds for minute number ``minute`` (1 = the first minute after
    the history): per symbol the previous minute re-sent (changed), the new minute and the new
    minute updated again."""
    end = T0 + (history_bars + minute) * MIN
    prev = end - MIN
    rows = []
    for s in syms:
        p = 100.0 + rng.random()
        rows.append((prev, s, p, p + 0.3, p - 0.3, p + rng.random() * 0.1, 500.0 + rng.random()))
        rows.append((end, s, p, p + 0.1, p - 0.1, p + 0.05, 100.0))
        rows.append((end, s, p, p + 0.2, p - 0.2, p + 0.07, 180.0 + rng.random()))
    return rows


def to_df(rows: list[tuple]) -> pl.DataFrame:
    return pl.DataFrame(rows, schema=SCHEMA, orient="row")  # type: ignore[arg-type]


def dedupe_new(df: pl.DataFrame) -> pl.DataFrame:
    return df.unique(subset=KEY, keep="last", maintain_order=True)


# ---- layouts ----------------------------------------------------------------------------------
#
# Every layout offers: append(rows), last(symbol, n), history(symbol), window(since), everything().
# The frame is replaced, never mutated, so a reader that grabbed the old reference stays valid.


class Layout:
    name = "?"

    def append(self, rows: list[tuple]) -> None: ...

    def last(self, symbol: str, n: int) -> pl.DataFrame: ...

    def history(self, symbol: str) -> pl.DataFrame: ...

    def window(self, since: datetime) -> pl.DataFrame: ...

    def everything(self) -> pl.DataFrame: ...

    def nrows(self) -> int: ...


class ASymbolMajorCurrent(Layout):
    """A, the way ``ohlcv.ingest`` works today: concat, ``unique`` over the whole frame, sort."""

    name = "A symbol-major, full unique+sort (current)"

    def __init__(self, hist: pl.DataFrame):
        self.f = hist.sort("symbol", "datetime")

    def append(self, rows: list[tuple]) -> None:
        merged = pl.concat([self.f, to_df(rows)])
        self.f = merged.unique(subset=KEY, keep="last", maintain_order=True).sort(KEY)

    def last(self, symbol: str, n: int) -> pl.DataFrame:
        return self.f.filter(pl.col("symbol") == symbol).tail(n)

    def history(self, symbol: str) -> pl.DataFrame:
        return self.f.filter(pl.col("symbol") == symbol)

    def window(self, since: datetime) -> pl.DataFrame:
        return self.f.filter(pl.col("datetime") >= since)

    def everything(self) -> pl.DataFrame:
        return self.f

    def nrows(self) -> int:
        return self.f.height


class ASymbolMajorAnti(ASymbolMajorCurrent):
    """A, dedupe only the batch, anti-join the old rows with the batch keys, concat, sort."""

    name = "A symbol-major, batch dedupe + anti-join + sort"

    def append(self, rows: list[tuple]) -> None:
        new = dedupe_new(to_df(rows))
        kept = self.f.join(new.select(KEY), on=KEY, how="anti")
        self.f = pl.concat([kept, new]).sort(KEY)


class ATimeMajor(Layout):
    """A with the frame sorted by ``(datetime, symbol)``: the newest minutes ARE the tail, so a
    realtime append touches a slice found by binary search. ``rechunk_every`` None copies the
    whole frame on every append (``rechunk=True``); a number appends a chunk and only copies every
    that many appends."""

    def __init__(self, hist: pl.DataFrame, rechunk_every: int | None = None, cat: bool = False):
        self.cat = cat
        f = hist.sort("datetime", "symbol")
        self.f = f.with_columns(pl.col("symbol").cast(pl.Categorical)) if cat else f
        self.every = rechunk_every
        self.count = 0
        tag = "categorical symbol, " if cat else ""
        mode = (
            "rechunk each append" if rechunk_every is None else f"chunked, rechunk/{rechunk_every}"
        )
        self.name = f"A time-major, tail dedupe, {tag}{mode}"

    def append(self, rows: list[tuple]) -> None:
        new = dedupe_new(to_df(rows)).sort("datetime", "symbol")
        if self.cat:
            new = new.with_columns(pl.col("symbol").cast(pl.Categorical))
        f = self.f
        cut = f["datetime"].search_sorted(new["datetime"][0], "left")
        head, tail = f.slice(0, cut), f.slice(cut)
        kept = tail.join(new.select(KEY), on=KEY, how="anti")
        fresh = pl.concat([kept, new]).sort("datetime", "symbol")
        self.count += 1
        every = self.every
        if every is None:
            self.f = pl.concat([head, fresh], rechunk=True)
        elif self.count % every == 0:
            self.f = pl.concat([head, fresh], rechunk=True)
        else:
            self.f = pl.concat([head, fresh], rechunk=False)

    def _sym(self, symbol: str) -> pl.Expr:
        return pl.col("symbol") == (pl.lit(symbol, dtype=pl.Categorical) if self.cat else symbol)

    def last(self, symbol: str, n: int) -> pl.DataFrame:
        return self.f.filter(self._sym(symbol)).tail(n)

    def history(self, symbol: str) -> pl.DataFrame:
        return self.f.filter(self._sym(symbol))

    def window(self, since: datetime) -> pl.DataFrame:
        f = self.f
        return f.slice(f["datetime"].search_sorted(since, "left"))

    def everything(self) -> pl.DataFrame:
        return self.f

    def nrows(self) -> int:
        return self.f.height


class BPerSymbol(Layout):
    """B: ``dict[symbol] -> DataFrame``. An append touches only the symbols in the batch."""

    def __init__(self, hist: pl.DataFrame, rechunk_every: int | None = None):
        parts = hist.sort("symbol", "datetime").partition_by("symbol", as_dict=True)
        self.f: dict[str, pl.DataFrame] = {k[0]: v for k, v in parts.items()}  # type: ignore[index]
        self.every = rechunk_every
        self.counts: dict[str, int] = {}
        mode = (
            "rechunk each append" if rechunk_every is None else f"chunked, rechunk/{rechunk_every}"
        )
        self.name = f"B per-symbol frames, tail dedupe, {mode}"

    def _merge(self, sym: str, g: pl.DataFrame) -> None:
        old = self.f.get(sym)
        g = g.sort("datetime")
        if old is None:
            self.f[sym] = g
            return
        cut = old["datetime"].search_sorted(g["datetime"][0], "left")
        head, tail = old.slice(0, cut), old.slice(cut)
        kept = tail.join(g.select("datetime"), on="datetime", how="anti")
        fresh = pl.concat([kept, g]).sort("datetime")
        n = self.counts.get(sym, 0) + 1
        self.counts[sym] = n
        every = self.every
        rechunk = every is None or n % every == 0
        self.f[sym] = pl.concat([head, fresh], rechunk=rechunk)

    def append(self, rows: list[tuple]) -> None:
        new = dedupe_new(to_df(rows))
        for key, g in new.partition_by("symbol", as_dict=True).items():
            self._merge(key[0], g)  # type: ignore[index]

    def last(self, symbol: str, n: int) -> pl.DataFrame:
        return self.f[symbol].tail(n)

    def history(self, symbol: str) -> pl.DataFrame:
        return self.f[symbol]

    def window(self, since: datetime) -> pl.DataFrame:
        parts = []
        for df in self.f.values():
            parts.append(df.slice(df["datetime"].search_sorted(since, "left")))
        return pl.concat(parts)

    def everything(self) -> pl.DataFrame:
        return pl.concat(list(self.f.values()))

    def nrows(self) -> int:
        return sum(d.height for d in self.f.values())


class HotCold(Layout):
    """A with a hot tail: ``cold`` is a big time-major frame that is never touched by an append,
    ``hot`` holds the newest bars. An append dedupes inside ``hot`` only; when ``hot`` passes
    ``limit`` rows it is folded into ``cold`` (one O(N) concat, once per ``limit`` rows)."""

    def __init__(self, hist: pl.DataFrame, limit: int):
        self.cold = hist.sort("datetime", "symbol")
        self.hot = self.cold.clear()
        self.limit = limit
        self.name = f"A hot/cold, hot folded every {limit} rows"

    def append(self, rows: list[tuple]) -> None:
        new = dedupe_new(to_df(rows)).sort("datetime", "symbol")
        hot = self.hot
        cut = hot["datetime"].search_sorted(new["datetime"][0], "left") if hot.height else 0
        head, tail = hot.slice(0, cut), hot.slice(cut)
        kept = tail.join(new.select(KEY), on=KEY, how="anti")
        # the newest cold minutes can repeat too, but only when the hot part is empty
        if hot.height == 0:
            cold = self.cold
            cc = cold["datetime"].search_sorted(new["datetime"][0], "left")
            ctail = cold.slice(cc).join(new.select(KEY), on=KEY, how="anti")
            if ctail.height != cold.height - cc:
                self.cold = pl.concat([cold.slice(0, cc), ctail])
        self.hot = pl.concat([head, kept, new]).sort("datetime", "symbol")
        if self.hot.height > self.limit:
            self.cold = pl.concat([self.cold, self.hot], rechunk=True)
            self.hot = self.hot.clear()

    def last(self, symbol: str, n: int) -> pl.DataFrame:
        part = self.hot.filter(pl.col("symbol") == symbol)
        if part.height >= n:
            return part.tail(n)
        old = self.cold.filter(pl.col("symbol") == symbol).tail(n - part.height)
        return pl.concat([old, part])

    def history(self, symbol: str) -> pl.DataFrame:
        a = self.cold.filter(pl.col("symbol") == symbol)
        return pl.concat([a, self.hot.filter(pl.col("symbol") == symbol)])

    def window(self, since: datetime) -> pl.DataFrame:
        c = self.cold
        return pl.concat([c.slice(c["datetime"].search_sorted(since, "left")), self.hot])

    def everything(self) -> pl.DataFrame:
        return pl.concat([self.cold, self.hot])

    def nrows(self) -> int:
        return self.cold.height + self.hot.height


def layouts(hist: pl.DataFrame, n_sym: int) -> list[Layout]:
    return [
        ASymbolMajorCurrent(hist),
        ASymbolMajorAnti(hist),
        ATimeMajor(hist),
        ATimeMajor(hist, rechunk_every=100),
        BPerSymbol(hist),
        BPerSymbol(hist, rechunk_every=100),
        HotCold(hist, limit=n_sym * 20),
    ]


def reference(hist: pl.DataFrame, batches: list[list[tuple]]) -> pl.DataFrame:
    frames = [hist] + [to_df(b) for b in batches]
    return pl.concat(frames).unique(subset=KEY, keep="last", maintain_order=True).sort(KEY)


# ---- sections ---------------------------------------------------------------------------------


def sec_verify() -> None:
    n_sym, bars = 20, 300
    hist = history(n_sym, bars)
    rng = random.Random(1)
    syms = symbols(n_sym)
    batches = [tick(m, syms if m % 3 else syms[:5], rng, bars) for m in range(1, 41)]
    batches.append(tick(41, syms, rng, bars) + tick(42, syms[:7], rng, bars))  # catch-up batch
    want = reference(hist, batches)
    for lay in layouts(hist, n_sym):
        for b in batches:
            lay.append(b)
        got = lay.everything().with_columns(pl.col("symbol").cast(pl.String)).sort(KEY)
        ok = got.equals(want)
        emit("verify", layout=lay.name, ok=ok, rows=got.height, expected=want.height)
        if not ok:
            raise SystemExit(f"layout differs from reference: {lay.name}")


def sec_convert() -> None:
    syms = symbols(500)
    rng = random.Random(2)
    for k in (1, 100, 1500, 15000):
        rows = [r for m in range(1, k // 1500 + 2) for r in tick(m, syms, rng, 100)][:k]
        cols = {name: [r[i] for r in rows] for i, name in enumerate(SCHEMA)}
        dicts = [dict(zip(SCHEMA, r, strict=True)) for r in rows]
        cases = {
            "tuples orient=row + schema": lambda: pl.DataFrame(rows, schema=SCHEMA, orient="row"),
            "dict of column lists + schema": lambda: pl.DataFrame(cols, schema=SCHEMA),
            "list of dicts + schema": lambda: pl.DataFrame(dicts, schema=SCHEMA),
            "pl.from_dicts + schema": lambda: pl.from_dicts(dicts, schema=SCHEMA),
        }
        for name, fn in cases.items():
            emit("convert", rows=len(rows), how=name, **timeit(fn, repeat=15))


def sec_append(quick: bool) -> None:
    sizes = [(30, 20_000), (100, 50_000)] if quick else [(30, 20_000), (100, 50_000), (400, 50_000)]
    shapes = {
        "1 record (1 symbol, 3 rows)": lambda s: s[:1],
        "10 symbols (30 rows)": lambda s: s[:10],
        "full tick (all symbols, 3 rows each)": lambda s: s,
    }
    for n_sym, bars in sizes:
        hist = history(n_sym, bars)
        syms = symbols(n_sym)
        for shape, pick in shapes.items():
            for lay in layouts(hist, n_sym):
                rng = random.Random(3)
                times = []
                minute = 0
                for _ in range(2):  # warm
                    minute += 1
                    lay.append(tick(minute, pick(syms), rng, bars))
                for _ in range(25 if n_sym * bars < 10_000_000 else 12):
                    minute += 1
                    rows = tick(minute, pick(syms), rng, bars)
                    t = time.perf_counter()
                    lay.append(rows)
                    times.append((time.perf_counter() - t) * 1000)
                emit(
                    "append",
                    symbols=n_sym,
                    bars=bars,
                    total_rows=n_sym * bars,
                    shape=shape,
                    layout=lay.name,
                    **stats(times),
                )
            del lay
        # catch-up: 30 minutes arrive in one buffer
        for lay in layouts(hist, n_sym):
            rng = random.Random(4)
            times = []
            minute = 0
            for _ in range(6):
                rows = []
                for _ in range(30):
                    minute += 1
                    rows += tick(minute, syms, rng, bars)
                t = time.perf_counter()
                lay.append(rows)
                times.append((time.perf_counter() - t) * 1000)
            emit(
                "append",
                symbols=n_sym,
                bars=bars,
                total_rows=n_sym * bars,
                shape="catch-up: 30 minutes x all symbols in one buffer",
                layout=lay.name,
                **stats(times[1:]),
            )


def sec_frag() -> None:
    """How a frame degrades when every append adds a chunk (``rechunk=False``)."""
    n_sym, bars = 100, 50_000
    hist = history(n_sym, bars)
    syms = symbols(n_sym)
    lay = ATimeMajor(hist, rechunk_every=10**9)  # never rechunk
    rng = random.Random(5)
    appended = 0
    for target in (0, 100, 300, 1000, 2000):
        times = []
        while appended < target:
            appended += 1
            rows = tick(appended, syms, rng, bars)
            t = time.perf_counter()
            lay.append(rows)
            times.append((time.perf_counter() - t) * 1000)
        chunks = lay.f.n_chunks()
        g = timeit(lambda: lay.last("S0007", 500), repeat=5)
        h = timeit(lambda: lay.history("S0007"), repeat=5)
        emit(
            "frag",
            appended=appended,
            chunks=chunks,
            append_p50_ms=stats(times)["p50_ms"] if times else None,
            last500_p50_ms=g["p50_ms"],
            history_p50_ms=h["p50_ms"],
        )
    t = time.perf_counter()
    lay.f = lay.f.rechunk()
    emit(
        "frag",
        note="one rechunk() of the whole frame",
        ms=round((time.perf_counter() - t) * 1000, 1),
    )
    g = timeit(lambda: lay.history("S0007"), repeat=5)
    emit("frag", note="history after rechunk", history_p50_ms=g["p50_ms"])


# ---- threads ----------------------------------------------------------------------------------


class Guarded:
    """Wraps a layout with a lock strategy. ``lock``: one RLock for every read and write.
    ``cow``: copy-on-write, a writer swaps the frame and readers take no lock (the frame is
    immutable, so a reader keeps a consistent snapshot); writers of one layout are serialized by a
    write lock. ``shard``: B only, one write lock per symbol shard, readers lock-free."""

    def __init__(self, lay: Layout, mode: str, shards: int = 1):
        self.lay, self.mode = lay, mode
        self.rl = threading.RLock()
        self.wl = [threading.Lock() for _ in range(shards)]

    def write(self, shard: int, rows: list[tuple]) -> None:
        if self.mode == "lock":
            with self.rl:
                self.lay.append(rows)
        elif self.mode == "cow":
            with self.wl[0]:
                self.lay.append(rows)
        else:
            with self.wl[shard]:
                self.lay.append(rows)

    def read(self, fn: Callable[[], Any]) -> Any:
        if self.mode == "lock":
            with self.rl:
                return fn()
        return fn()


def run_threads(
    name: str,
    lay: Layout,
    mode: str,
    writers: int,
    readers: int,
    n_sym: int,
    bars: int,
    seconds: float,
) -> None:
    syms = symbols(n_sym)
    guard = Guarded(lay, mode, shards=max(1, writers))
    shard_syms = [syms[w::writers] for w in range(writers)] if writers else []
    stop = threading.Event()
    wlat: list[list[float]] = [[] for _ in range(writers)]
    rlat: dict[str, list[float]] = {"last500": [], "history": []}
    rlock = threading.Lock()
    ticks = [0] * writers

    def writer(w: int) -> None:
        rng = random.Random(10 + w)
        pre = [tick(m, shard_syms[w], rng, bars) for m in range(1, 1500)]
        for rows in pre:
            if stop.is_set():
                break
            t = time.perf_counter()
            guard.write(w, rows)
            wlat[w].append((time.perf_counter() - t) * 1000)
            ticks[w] += 1

    def reader(r: int) -> None:
        rng = random.Random(100 + r)
        mine: dict[str, list[float]] = {"last500": [], "history": []}
        i = 0
        while not stop.is_set():
            s = syms[rng.randrange(n_sym)]
            kind = "history" if i % 4 == 3 else "last500"
            i += 1
            t = time.perf_counter()
            if kind == "history":
                guard.read(lambda s=s: lay.history(s))
            else:
                guard.read(lambda s=s: lay.last(s, 500))
            mine[kind].append((time.perf_counter() - t) * 1000)
        with rlock:
            for k, v in mine.items():
                rlat[k] += v

    pool = [threading.Thread(target=writer, args=(w,)) for w in range(writers)]
    pool += [threading.Thread(target=reader, args=(r,)) for r in range(readers)]
    t0 = time.perf_counter()
    for t in pool:
        t.start()
    time.sleep(seconds)
    stop.set()
    for t in pool:
        t.join()
    wall = time.perf_counter() - t0
    allw = [x for w in wlat for x in w]
    out: dict[str, Any] = {
        "strategy": name,
        "writers": writers,
        "readers": readers,
        "ticks_per_s": round(sum(ticks) * 1.0 / wall / 1, 2),
    }
    if allw:
        s = stats(allw)
        out |= {"write_p50_ms": s["p50_ms"], "write_p95_ms": s["p95_ms"]}
    for k, v in rlat.items():
        if v:
            s = stats(v)
            out |= {
                f"{k}_ops_per_s": round(len(v) / wall, 1),
                f"{k}_p50_ms": s["p50_ms"],
                f"{k}_p95_ms": s["p95_ms"],
            }
    emit("threads", symbols=n_sym, bars=bars, **out)


def sec_threads(quick: bool) -> None:
    n_sym, bars = 100, 50_000
    seconds = 3.0 if quick else 5.0
    hist = history(n_sym, bars)
    # a "tick" in this section is the writer's share of the symbols (all of them with 1 writer)
    plans = [
        ("A time-major, one RLock (naive)", lambda: ATimeMajor(hist, rechunk_every=100), "lock", 1),
        ("A time-major, copy-on-write", lambda: ATimeMajor(hist, rechunk_every=100), "cow", 1),
        ("A time-major, copy-on-write, 4 writers", lambda: ATimeMajor(hist, 100), "cow", 4),
        ("A hot/cold, copy-on-write", lambda: HotCold(hist, n_sym * 20), "cow", 1),
        ("B per-symbol, one RLock (naive)", lambda: BPerSymbol(hist, 100), "lock", 1),
        ("B per-symbol, copy-on-write", lambda: BPerSymbol(hist, 100), "cow", 1),
        ("B per-symbol, sharded writers x4", lambda: BPerSymbol(hist, 100), "shard", 4),
        ("B per-symbol, sharded writers x8", lambda: BPerSymbol(hist, 100), "shard", 8),
    ]
    for name, make, mode, writers in plans:
        for w, r in ((writers, 0), (0, 4), (writers, 4)):
            run_threads(name, make(), mode, w, r, n_sym, bars, seconds)


# ---- resample ---------------------------------------------------------------------------------


def sec_resample(quick: bool) -> None:
    sizes = [(100, 50_000)] if quick else [(30, 50_000), (100, 50_000), (400, 50_000)]
    for n_sym, bars in sizes:
        hist = history(n_sym, bars)
        syms = symbols(n_sym)
        sym = syms[n_sym // 2]
        since2d = T0 + (bars - 2880) * MIN
        lays: list[Layout] = [
            ASymbolMajorCurrent(hist),
            ATimeMajor(hist),
            ATimeMajor(hist, cat=True),
            BPerSymbol(hist),
            HotCold(hist, n_sym * 20),
        ]
        for lay in lays:
            rng = random.Random(6)
            minute = [0]

            def append() -> None:
                minute[0] += 1
                lay.append(tick(minute[0], syms, rng, bars))

            queries: dict[str, tuple[Callable[[], pl.DataFrame], str]] = {
                "q1 last 2 days of 1 symbol -> 5m": (
                    lambda: lay.last(sym, 2880).with_columns(pl.col("symbol").cast(pl.String)),
                    "5m",
                ),
                "q2 full history of 1 symbol -> 1h": (
                    lambda: lay.history(sym).with_columns(pl.col("symbol").cast(pl.String)),
                    "1h",
                ),
                "q3 last 2 days of ALL symbols -> 5m": (
                    lambda: lay.window(since2d).with_columns(pl.col("symbol").cast(pl.String)),
                    "5m",
                ),
                "q4 full history of ALL symbols -> 1h": (
                    lambda: lay.everything().with_columns(pl.col("symbol").cast(pl.String)),
                    "1h",
                ),
            }
            for qn, (get, to) in queries.items():
                if qn.startswith("q4") and n_sym * bars > 10_000_000:
                    continue
                rep = 3 if qn.startswith("q4") else 7
                a = timeit(append, repeat=rep, warm=1)
                g = timeit(get, repeat=rep, warm=1)
                frame = get()
                r = timeit(
                    lambda: ohlcv.resample(frame, 60, {"5m": 300, "1h": 3600}.get(to, 3600)),
                    repeat=rep,
                    warm=1,
                )
                emit(
                    "resample",
                    symbols=n_sym,
                    bars=bars,
                    query=qn,
                    layout=lay.name,
                    append_ms=a["p50_ms"],
                    get_ms=g["p50_ms"],
                    resample_ms=r["p50_ms"],
                    rows_resampled=frame.height,
                )
        # resample implementation: project's sort+group_by vs group_by_dynamic, all symbols
        frame = hist.sort("symbol", "datetime")
        dyn = lambda: (  # noqa: E731
            frame.sort("symbol", "datetime")
            .group_by_dynamic(
                "datetime", every="1h", group_by="symbol", closed="right", label="right"
            )
            .agg(
                pl.col("open").first(),
                pl.col("high").max(),
                pl.col("low").min(),
                pl.col("close").last(),
                pl.col("volume").sum(),
            )
        )
        emit(
            "resample_impl",
            symbols=n_sym,
            bars=bars,
            impl="project resample()",
            **timeit(lambda: ohlcv.resample(frame, 60, 3600), repeat=3),
        )
        emit(
            "resample_impl",
            symbols=n_sym,
            bars=bars,
            impl="group_by_dynamic",
            **timeit(dyn, repeat=3),
        )


# ---- disk -------------------------------------------------------------------------------------


STORE_SCHEMA = ohlcv.SCHEMA


def store_frame(n_sym: int, bars: int) -> pl.DataFrame:
    h = history(n_sym, bars)
    return h.with_columns(
        pl.lit("sim").alias("source"),
        pl.lit("stocks").alias("market"),
        pl.lit("1m").alias("interval"),
        pl.col("symbol").alias("instrument"),
        pl.lit(1.0).alias("scale"),
    ).select(list(STORE_SCHEMA))


def day_key(df: pl.DataFrame) -> pl.Series:
    return (df["datetime"] - timedelta(seconds=1)).dt.date()


def sec_disk(quick: bool) -> None:
    n_sym = 100
    sizes = [10_000, 50_000] if quick else [10_000, 50_000, 200_000]
    syms = symbols(n_sym)
    for bars in sizes:
        total = n_sym * bars
        root = Path(tempfile.mkdtemp(prefix="vtbench_", dir="/tmp/claude-1000"))
        hist = store_frame(n_sym, bars)
        shapes = {"1 record (1 symbol)": syms[:1], "full tick (100 symbols)": syms}

        # D1 - the current store: one parquet, read all, unique, sort, rewrite
        d1 = root / "d1"
        settings = Settings(d1, d1 / "data", d1 / "a", d1 / "p", d1 / "vt.sqlite", 1, 1)
        (settings.data_dir / "store").mkdir(parents=True)
        hist.sort(ohlcv.KEY).write_parquet(
            ohlcv.store_path(settings), row_group_size=200_000, statistics=True
        )
        # D2 - one parquet per symbol
        d2 = root / "d2"
        d2.mkdir()
        core = hist.select(list(SCHEMA))  # a per-interval dataset needs no constant columns
        for k, g in core.partition_by("symbol", as_dict=True).items():
            g.sort("datetime").write_parquet(d2 / f"{k[0]}.parquet", row_group_size=50_000)  # type: ignore[index]
        # D5 - one parquet per UTC day, all symbols, time-major
        d5 = root / "d5"
        d5.mkdir()
        tm = core.sort("datetime", "symbol")
        hh = tm.with_columns(pl.Series("_d", day_key(tm)))
        for k, g in hh.partition_by("_d", as_dict=True).items():
            g.drop("_d").write_parquet(d5 / f"{k[0]}.parquet", row_group_size=50_000)  # type: ignore[index]
        # D3 - day partition kept as append-only segments (a base file per day plus tiny files)
        d3 = root / "d3"
        (d3 / "seg").mkdir(parents=True)
        for p in d5.glob("*.parquet"):
            (d3 / p.name).write_bytes(p.read_bytes())

        minute = [0]
        rng = random.Random(8)

        def new_rows(picked: list[str]) -> list[tuple]:
            minute[0] += 1
            return tick(minute[0], picked, rng, bars)

        def full_batch(rows: list[tuple]) -> pl.DataFrame:
            b = dedupe_new(to_df(rows))
            return b.with_columns(
                pl.lit("sim").alias("source"),
                pl.lit("stocks").alias("market"),
                pl.lit("1m").alias("interval"),
                pl.col("symbol").alias("instrument"),
                pl.lit(1.0).alias("scale"),
            ).select(list(STORE_SCHEMA))

        def d1_append(rows: list[tuple]) -> None:
            b = to_df(rows)
            ohlcv.ingest(
                settings,
                b.select("datetime", "symbol", *BARS),
                source="sim",
                market="stocks",
                interval="1m",
            )

        def d2_append(rows: list[tuple]) -> None:
            b = dedupe_new(to_df(rows))
            parts = b.partition_by("symbol", as_dict=True)

            def one(item: Any) -> None:
                (s,), g = item[0], item[1]
                path = d2 / f"{s}.parquet"
                old = pl.read_parquet(path)
                cut = old["datetime"].search_sorted(g["datetime"].min(), "left")
                tail = old.slice(cut).join(g.select(KEY), on=KEY, how="anti")
                out = pl.concat([old.slice(0, cut), tail, g.sort("datetime")])
                tmp = path.with_suffix(".tmp")
                out.write_parquet(tmp, row_group_size=50_000)
                tmp.replace(path)

            with ThreadPoolExecutor(8) as ex:
                list(ex.map(one, parts.items()))

        def d5_append(rows: list[tuple]) -> None:
            b = dedupe_new(to_df(rows)).sort("datetime", "symbol")
            keys = day_key(b)
            b = b.with_columns(pl.Series("_d", keys))
            for k, g in b.partition_by("_d", as_dict=True).items():
                path = d5 / f"{k[0]}.parquet"  # type: ignore[index]
                g = g.drop("_d")
                if path.exists():
                    old = pl.read_parquet(path)
                    cut = old["datetime"].search_sorted(g["datetime"].min(), "left")
                    tail = old.slice(cut).join(g.select(KEY), on=KEY, how="anti")
                    g = pl.concat([old.slice(0, cut), tail, g]).sort("datetime", "symbol")
                tmp = path.with_suffix(".tmp")
                g.write_parquet(tmp, row_group_size=50_000)
                tmp.replace(path)

        segno = [0]

        def d3_append(rows: list[tuple]) -> None:
            b = dedupe_new(to_df(rows))
            segno[0] += 1
            b.write_parquet(d3 / "seg" / f"{segno[0]:08d}.parquet")

        impls = {
            "D1 one file, rewrite all (current)": d1_append,
            "D2 file per symbol (read+rewrite touched files)": d2_append,
            "D5 file per day, all symbols (rewrite today's file)": d5_append,
            "D3 append-only tiny segment files": d3_append,
        }
        for shape, picked in shapes.items():
            for name, fn in impls.items():
                if name.startswith("D1") and total > 10_000_000 and len(picked) == 1:
                    reps = 3
                else:
                    reps = 5
                times = []
                for _ in range(reps):
                    rows = new_rows(picked)
                    t = time.perf_counter()
                    fn(rows)
                    times.append((time.perf_counter() - t) * 1000)
                emit(
                    "disk_append",
                    total_rows=total,
                    symbols=n_sym,
                    shape=shape,
                    impl=name,
                    **stats(times),
                )

        # reads: last 500 bars of one symbol, and one full symbol history
        sym = syms[50]

        def r1() -> pl.DataFrame:
            return (
                ohlcv_scan(settings)
                .filter(pl.col("symbol") == sym)
                .sort("datetime")
                .tail(500)
                .collect()
            )

        def r2() -> pl.DataFrame:
            return pl.scan_parquet(d2 / f"{sym}.parquet").tail(500).collect()

        def r5() -> pl.DataFrame:
            files = sorted(d5.glob("*.parquet"))[-2:]
            return (
                pl.scan_parquet(files)
                .filter(pl.col("symbol") == sym)
                .sort("datetime")
                .tail(500)
                .collect()
            )

        def r3() -> pl.DataFrame:
            files = sorted(d3.glob("*.parquet"))[-1:] + sorted((d3 / "seg").glob("*.parquet"))
            return (
                pl.scan_parquet(files)
                .filter(pl.col("symbol") == sym)
                .sort("datetime")
                .tail(500)
                .collect()
            )

        for name, fn in {
            "D1": r1,
            "D2": r2,
            "D5": r5,
            "D3 (after %d segments)" % segno[0]: r3,
        }.items():
            emit(
                "disk_read",
                total_rows=total,
                what="last 500 bars of one symbol",
                impl=name,
                **timeit(fn, repeat=5),
            )
        emit(
            "disk_size",
            total_rows=total,
            d1_mb=round(ohlcv.store_path(settings).stat().st_size / 1e6, 1),
            d2_mb=round(sum(p.stat().st_size for p in d2.glob("*")) / 1e6, 1),
            d2_files=len(list(d2.glob("*"))),
            d5_mb=round(sum(p.stat().st_size for p in d5.glob("*")) / 1e6, 1),
            d5_files=len(list(d5.glob("*"))),
        )
        import shutil

        shutil.rmtree(root)


def sec_segments() -> None:
    """Append-only segment files: read cost as one day's segments pile up, and compaction."""
    import shutil

    n_sym, bars = 100, 10_000
    syms = symbols(n_sym)
    root = Path(tempfile.mkdtemp(prefix="vtseg_", dir="/tmp/claude-1000"))
    history(n_sym, bars).sort("datetime", "symbol").write_parquet(
        root / "base.parquet", row_group_size=50_000
    )
    (root / "seg").mkdir()
    rng = random.Random(1)
    sym = syms[50]

    def read() -> pl.DataFrame:
        files = [root / "base.parquet"] + sorted((root / "seg").glob("*.parquet"))
        return (
            pl.scan_parquet(files)
            .filter(pl.col("symbol") == sym)
            .unique(subset=KEY, keep="last", maintain_order=True)
            .sort("datetime")
            .tail(500)
            .collect()
        )

    def compact() -> None:
        files = [root / "base.parquet"] + sorted((root / "seg").glob("*.parquet"))
        out = (
            pl.scan_parquet(files)
            .unique(subset=KEY, keep="last", maintain_order=True)
            .sort("datetime", "symbol")
            .collect()
        )
        out.write_parquet(root / "compact.parquet", row_group_size=50_000)

    for m in range(1, 1441):
        dedupe_new(to_df(tick(m, syms, rng, bars))).write_parquet(root / "seg" / f"{m:06d}.parquet")
        if m in (1, 10, 60, 240, 720, 1440):
            emit("segments", segments=m, read_last500=timeit(read, repeat=5))
    emit(
        "segments",
        note="compact 1440 segments + base into one file",
        **timeit(compact, repeat=2, warm=0),
    )
    shutil.rmtree(root)


def sec_rust(quick: bool) -> None:
    """The shipped store: ``vt-io`` (Rust) through ``_core.Store``. 100 symbols of 1m bars, a store
    of 1M / 5M / 20M rows: the append of a tick and of one record, the read of a symbol, and
    panels (resample to 60m, merge of 30 instruments)."""
    import shutil

    n_sym = 100
    sizes = [10_000, 50_000] if quick else [10_000, 50_000, 200_000]
    syms = symbols(n_sym)
    base_ns = int(T0.timestamp()) * 10**9
    for bars in sizes:
        root = Path(tempfile.mkdtemp(prefix="vtrust_", dir="/tmp/claude-1000"))
        store = _core.Store(str(root / "store"))
        began = time.perf_counter()
        for first in range(0, bars, 1440):  # one day of every symbol per call
            n = min(1440, bars - first)
            cols: dict[str, list[Any]] = {
                k: [] for k in ("datetime", "symbol", "open", "high", "low", "close", "volume")
            }
            for i in range(n):
                t = base_ns + (first + i + 1) * 60 * 10**9
                for k, name in enumerate(syms):
                    px = 100.0 + k
                    for key, value in zip(
                        cols, (t, name, px, px + 1.0, px - 1.0, px + 0.5, 100.0), strict=True
                    ):
                        cols[key].append(value)
            store.ingest(cols, "bench", "sim", "1m")
        fill = time.perf_counter() - began
        total = n_sym * bars
        emit("rust_fill", total_rows=total, seconds=round(fill, 1), rows_per_s=round(total / fill))
        rng = random.Random(8)
        minute = [0]

        def tick_columns(picked: list[str]) -> dict[str, list[Any]]:
            minute[0] += 1
            rows = tick(minute[0], picked, rng, bars)
            return {
                "datetime": [int(r[0].timestamp()) * 10**9 for r in rows],
                "symbol": [r[1] for r in rows],
                **{
                    k: [r[i] for r in rows]
                    for i, k in enumerate(("open", "high", "low", "close", "volume"), 2)
                },
            }

        for shape, picked in (("1 record (1 symbol)", syms[:1]), ("full tick (100 symbols)", syms)):
            times = []
            for _ in range(15):
                cols = tick_columns(picked)
                t = time.perf_counter()
                store.ingest(cols, "bench", "sim", "1m")
                times.append((time.perf_counter() - t) * 1000)
            emit("rust_append", total_rows=total, shape=shape, **stats(times[2:]))
        last_day = (T0 + timedelta(minutes=bars - 1440)).strftime("%Y-%m-%dT%H:%M:%SZ")
        sym = syms[50]
        reads = {
            "last day of 1 symbol": lambda: store.select(
                {"instruments": [sym], "interval": "1m", "start": last_day}
            ),
            "whole history of 1 symbol": lambda: store.select(
                {"instruments": [sym], "interval": "1m"}
            ),
        }
        for name, fn in reads.items():
            emit("rust_read", total_rows=total, what=name, **timeit(fn, repeat=5))
        panels = {
            "panel: 1 symbol, whole history, 60m": {"instruments": [sym], "interval": "60m"},
            "panel: 30 symbols merged, last day, 1m": {
                "instruments": syms[:30],
                "interval": "1m",
                "start": last_day,
            },
            "panel: 30 symbols, last day, 5m": {
                "instruments": syms[:30],
                "interval": "5m",
                "start": last_day,
            },
        }
        for name, selection in panels.items():
            emit(
                "rust_panel",
                total_rows=total,
                what=name,
                **timeit(lambda sel=selection: store.panel(sel), repeat=5),
            )
        shutil.rmtree(root)


def ohlcv_scan(settings: Settings) -> pl.LazyFrame:
    return pl.scan_parquet(ohlcv.store_path(settings))


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    section = args[0] if args else "verify"
    emit("env", polars=pl.__version__, threads=pl.thread_pool_size(), quick=QUICK)
    {
        "verify": sec_verify,
        "convert": sec_convert,
        "append": lambda: sec_append(QUICK),
        "frag": sec_frag,
        "threads": lambda: sec_threads(QUICK),
        "resample": lambda: sec_resample(QUICK),
        "disk": lambda: sec_disk(QUICK),
        "segments": sec_segments,
        "rust": lambda: sec_rust(QUICK),
    }[section]()


if __name__ == "__main__":
    main()
