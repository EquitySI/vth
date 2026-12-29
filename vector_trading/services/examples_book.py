"""The example profiles, and what the example book reads besides ``example_sim`` (Spec 18 section
8.2)."""

from __future__ import annotations

import contextlib
from datetime import UTC, datetime

from vector_trading.examples import book as example_book
from vector_trading.services.settings import Settings

BOOK_FILE = "example_book.yaml"


def _futures_dataset(settings: Settings) -> None:
    """Makes the dataset ``example_fut``: the simulated index future, with the ``contract`` each
    bar belongs to. The ``synthetic`` source makes the bars on this PC; a download keeps no
    ``contract`` column yet, so the file is written here and imported as an uploaded file is."""
    import io

    import polars as pl

    from vector_trading.services import data as data_service
    from vector_trading.services.sources.base import DownloadRequest, parse_day
    from vector_trading.services.sources.synthetic import SyntheticSource

    now = datetime.now(UTC)
    request = DownloadRequest(
        "synthetic",
        "futures-sim",
        [example_book.FUTURES_SYMBOL],
        "1d",
        parse_day(example_book.DATA_START, now),
        parse_day(example_book.DATA_END, now),
    )
    source = SyntheticSource()
    bars = [bar for chunk in source.plan(request) for bar in source.fetch(chunk, request)]
    frame = pl.DataFrame(
        {
            "datetime": [bar.end for bar in bars],
            "symbol": [example_book.FUTURES_SYMBOL] * len(bars),
            "open": [bar.open for bar in bars],
            "high": [bar.high for bar in bars],
            "low": [bar.low for bar in bars],
            "close": [bar.close for bar in bars],
            "volume": [bar.volume for bar in bars],
            "contract": [getattr(bar, "contract", "") for bar in bars],
        },
        schema={
            "datetime": pl.Datetime("ns", "UTC"),
            "symbol": pl.String,
            "open": pl.Float64,
            "high": pl.Float64,
            "low": pl.Float64,
            "close": pl.Float64,
            "volume": pl.Float64,
            "contract": pl.String,
        },
    )
    buffer = io.BytesIO()
    frame.write_parquet(buffer)
    name = example_book.FUTURES_DATASET
    data_service.save_upload(
        settings, name, f"{name}.parquet", buffer.getvalue(), "synthetic", "futures-sim"
    )


def copy_profiles(settings: Settings, *ids: str) -> None:
    """Writes the example profiles ``ids`` that the home's profiles folder does not hold; a file
    that exists stays as it is."""
    settings.profiles_dir.mkdir(parents=True, exist_ok=True)
    for market_id in ids:
        with (
            contextlib.suppress(FileExistsError),
            (settings.profiles_dir / f"{market_id}.yaml").open("x", encoding="utf-8") as file,
        ):
            file.write(example_book.PROFILES[market_id])


def remove_profile(settings: Settings, market_id: str) -> None:
    """Removes an example profile from the home's profiles folder while it is what vth wrote."""
    path = settings.profiles_dir / f"{market_id}.yaml"
    with contextlib.suppress(OSError, UnicodeDecodeError):
        if path.read_text(encoding="utf-8") == example_book.PROFILES[market_id]:
            path.unlink()


def prepare_book(settings: Settings) -> None:
    """What the example book reads besides ``example_sim``: its two profiles in the home's
    profiles folder and the dataset ``example_fut``, and the book itself as ``example_book.yaml``
    in the home, for ``vth backtest --book``. A file that exists stays as it is."""
    copy_profiles(settings, example_book.STOCK_PROFILE, example_book.FUTURE_PROFILE)
    name = example_book.FUTURES_DATASET
    if not (settings.data_dir / f"{name}.parquet").is_file():
        _futures_dataset(settings)
    with (
        contextlib.suppress(FileExistsError),
        (settings.home / BOOK_FILE).open("x", encoding="utf-8") as file,
    ):
        file.write(example_book.BOOK_YAML)
