"""``data stats`` on a file that cannot be read ends as a classified error that names the file, not
the folder of the server's home.

It once ended as an unclassified ``INTERNAL`` error: a raw ``PermissionError`` from the read
escaped the data service's own message code, and its text held the whole path.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from typer.testing import CliRunner

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading.cli.main import app
from vector_trading.errors import DataError
from vector_trading.services import dataset_query
from vector_trading.services.settings import Settings, load_settings

pytestmark = pytest.mark.integration

KINDS = ("csv", "parquet")


@pytest.fixture
def home(tmp_path: Path) -> Path:
    for name in ("data", "alphas", "profiles"):
        (tmp_path / name).mkdir()
    return tmp_path


@pytest.fixture
def settings(home: Path) -> Settings:
    return load_settings({"VT_HOME": str(home)}).ensure()


def _write(home: Path, kind: str) -> Path:
    """A small synthetic price panel as ``bars.<kind>``."""
    start = datetime(2024, 1, 1, tzinfo=UTC)
    frame = pl.DataFrame(
        {
            "datetime": [start + timedelta(hours=i) for i in range(6)],
            "symbol": ["BTCUSDT"] * 6,
            "open": [1.0 + i for i in range(6)],
            "high": [2.0 + i for i in range(6)],
            "low": [0.5 + i for i in range(6)],
            "close": [1.5 + i for i in range(6)],
            "volume": [10.0] * 6,
        }
    )
    path = home / "data" / f"bars.{kind}"
    if kind == "csv":
        frame.write_csv(path)
    else:
        frame.write_parquet(path)
    return path


def _no_path(text: str, home: Path) -> None:
    assert str(home) not in text, text
    assert str(home.resolve()) not in text, text
    assert "/data" not in text, text


def _stats(home: Path) -> tuple[int, dict[str, Any], str]:
    result = CliRunner().invoke(app, ["data", "stats", "bars", "--json", "--home", str(home)])
    return result.exit_code, json.loads(result.stdout), result.stdout + result.stderr


@pytest.mark.parametrize("kind", KINDS)
def test_a_readable_file_still_has_stats(home: Path, kind: str) -> None:
    _write(home, kind)

    _, envelope, _ = _stats(home)

    assert envelope["ok"] is True, envelope
    assert envelope["data"]["rows"] == 6


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a file whatever its mode")
@pytest.mark.parametrize("kind", KINDS)
def test_stats_on_a_file_with_no_read_permission_is_a_classified_error(
    home: Path, kind: str, caplog: pytest.LogCaptureFixture
) -> None:
    path = _write(home, kind)
    path.chmod(0)
    try:
        with caplog.at_level(logging.INFO, logger="vector_trading.services.data_errors"):
            code, envelope, shown = _stats(home)
    finally:
        path.chmod(0o600)

    assert envelope["ok"] is False, envelope
    assert envelope["error"]["code"] == "DATA_ERROR", envelope
    assert envelope["error"]["code"] != "INTERNAL"
    assert envelope["error"]["message"].startswith(f"cannot read bars.{kind}:"), envelope
    assert code != 70, code  # not the exit code of a bug
    _no_path(shown, home)
    assert any(str(home) in record.getMessage() for record in caplog.records)  # the log has it


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("error", [PermissionError, OSError], ids=["permission", "os"])
def test_a_reader_that_fails_with_an_os_error_is_a_classified_error(
    settings: Settings,
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    error: type[OSError],
) -> None:
    """The mapping, whoever runs the test (root is not refused a file)."""
    path = _write(home, kind)

    def refuse(*args: object, **kwargs: object) -> pl.LazyFrame:
        raise error(13, "Permission denied", str(path))

    monkeypatch.setattr(pl, "scan_parquet", refuse)
    monkeypatch.setattr(pl, "read_csv", refuse)

    with pytest.raises(DataError) as caught:
        dataset_query.stats(settings, "bars")

    assert str(caught.value).startswith(f"cannot read bars.{kind}:"), caught.value
    _no_path(str(caught.value), home)


def test_a_read_that_fails_while_the_data_is_collected_is_a_classified_error(
    settings: Settings, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A parquet file is scanned lazily: the read can fail after the schema was read."""
    path = _write(home, "parquet")
    scanned = pl.scan_parquet(path)

    def late_failure(self: pl.LazyFrame, *args: object, **kwargs: object) -> pl.DataFrame:
        raise PermissionError(13, "Permission denied", str(path))

    monkeypatch.setattr(pl.LazyFrame, "collect", late_failure)
    monkeypatch.setattr(pl, "scan_parquet", lambda *a, **k: scanned)

    with pytest.raises(DataError) as caught:
        dataset_query.stats(settings, "bars")

    assert str(caught.value).startswith("cannot read bars.parquet:"), caught.value
    _no_path(str(caught.value), home)


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a file whatever its mode")
def test_stats_with_a_sidecar_that_cannot_be_read_names_no_folder(home: Path) -> None:
    _write(home, "csv")
    sidecar = home / "data" / "bars.meta.json"
    sidecar.write_text("{}", encoding="utf-8")
    sidecar.chmod(0)
    try:
        _, envelope, shown = _stats(home)
    finally:
        sidecar.chmod(0o600)

    assert envelope["ok"] is False, envelope
    assert envelope["error"]["code"] == "DATA_ERROR", envelope
    _no_path(shown, home)
