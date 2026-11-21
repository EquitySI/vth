"""A dataset file is replaced atomically: a reader never sees a half-written Parquet file."""

from __future__ import annotations

from pathlib import Path

import polars as pl

from vector_trading.services.data import write_parquet_atomic


def test_the_file_is_replaced_and_no_temporary_file_is_left(tmp_path: Path) -> None:
    target = tmp_path / "d.parquet"
    write_parquet_atomic(pl.DataFrame({"a": [1, 2]}), target)
    write_parquet_atomic(pl.DataFrame({"a": [1, 2, 3]}), target)
    assert pl.read_parquet(target).height == 3
    assert [p.name for p in tmp_path.iterdir()] == ["d.parquet"]


def test_the_target_is_never_written_in_place(tmp_path: Path) -> None:
    """The data goes to a temporary file first, so the target is only ever replaced whole."""
    target = tmp_path / "d.parquet"
    write_parquet_atomic(pl.DataFrame({"a": [1]}), target)
    seen: list[Path] = []
    original = pl.DataFrame.write_parquet

    def spy(self: pl.DataFrame, file: Path, *args: object, **kwargs: object) -> None:
        seen.append(Path(file))
        original(self, file, *args, **kwargs)  # type: ignore[arg-type]

    pl.DataFrame.write_parquet = spy  # type: ignore[method-assign]
    try:
        write_parquet_atomic(pl.DataFrame({"a": [1, 2]}), target)
    finally:
        pl.DataFrame.write_parquet = original  # type: ignore[method-assign]
    assert seen and seen[0] != target and seen[0].parent == target.parent
    assert pl.read_parquet(target).height == 2
