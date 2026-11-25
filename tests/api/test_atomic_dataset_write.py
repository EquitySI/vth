"""A dataset file is replaced atomically: a reader never sees a half-written Parquet file."""

from __future__ import annotations

from pathlib import Path

import polars as pl

from vector_trading.services.data import write_parquet_atomic, write_text_atomic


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


def test_a_sidecar_is_replaced_whole_and_no_temporary_file_is_left(tmp_path: Path) -> None:
    target = tmp_path / "d.meta.json"
    write_text_atomic(target, '{"live": true}')
    write_text_atomic(target, '{"live": false}')
    assert target.read_text() == '{"live": false}'
    assert [p.name for p in tmp_path.iterdir()] == ["d.meta.json"]


def test_the_sidecar_is_never_written_in_place(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """A reader that opens the sidecar between truncate and write would see an empty file, which
    does not parse and reads as "not live"."""
    target = tmp_path / "d.meta.json"
    write_text_atomic(target, "old")
    written: list[Path] = []
    original = Path.write_text

    def spy(self: Path, data: str, *args: object, **kwargs: object) -> int:
        written.append(self)
        return original(self, data, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "write_text", spy)
    write_text_atomic(target, "new")
    assert written and target not in written and written[0].parent == target.parent
    assert target.read_text() == "new"
