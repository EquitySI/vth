"""A page never shows the folder of the machine: a dataset that is not there is "not found", and the
folder it was looked for in goes to the log.

The screen of ``/datasets/symbols`` once said "dataset 'symbols' was not found in /home/<user>/...".
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading.cli.main import app
from vector_trading.errors import DataError
from vector_trading.server.app import create_app
from vector_trading.services import completion
from vector_trading.services import data as data_service
from vector_trading.services.settings import Settings, load_settings

pytestmark = pytest.mark.integration

HEADERS = {"Sec-Fetch-Site": "same-origin", "Host": "localhost:8000"}


@pytest.fixture
def home(tmp_path: Path) -> Path:
    for name in ("data", "alphas", "profiles"):
        (tmp_path / name).mkdir()
    return tmp_path


@pytest.fixture
def settings(home: Path) -> Settings:
    return load_settings({"VT_HOME": str(home)}).ensure()


def _no_path(text: str, home: Path) -> None:
    assert str(home) not in text, text
    assert str(home.resolve()) not in text, text
    assert "/data" not in text, text


def test_a_missing_dataset_is_not_found_without_the_folder(
    settings: Settings, home: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with (
        caplog.at_level(logging.INFO, logger="vector_trading.services.data_errors"),
        pytest.raises(DataError) as caught,
    ):
        data_service.dataset_info(settings, "symbols")

    assert str(caught.value) == "dataset 'symbols' was not found."
    assert any(str(settings.data_dir) in record.getMessage() for record in caplog.records)


# The reads a dataset screen makes, each with the parameters it must carry to get past the checks.
GET_CALLS = (
    ("", {}),
    ("/preview", {}),
    ("/bars", {"symbol": "BTCUSDT"}),
    ("/stats", {}),
    ("/values", {"column": "close"}),
    ("/anomalies", {"a": "BTCUSDT", "b": "ETHUSDT"}),
)


@pytest.mark.parametrize(("suffix", "params"), GET_CALLS, ids=[c[0] or "info" for c in GET_CALLS])
def test_the_api_answers_dataset_not_found_without_the_folder(
    home: Path, monkeypatch: pytest.MonkeyPatch, suffix: str, params: dict[str, str]
) -> None:
    monkeypatch.setattr(completion, "warm_up", lambda: None)
    monkeypatch.delenv("VT_SCHEDULER", raising=False)
    with TestClient(
        create_app(load_settings({"VT_HOME": str(home)}).ensure(), scheduler=False)
    ) as client:
        answer = client.get(f"/api/v1/datasets/symbols{suffix}", params=params, headers=HEADERS)

    assert answer.status_code >= 400, answer.text
    assert "'symbols' was not found" in answer.text
    _no_path(answer.text, home)


@pytest.mark.parametrize(
    "argv",
    [
        ["data", "show", "symbols"],
        ["data", "preview", "symbols"],
        ["data", "bars", "symbols", "--symbol", "BTCUSDT"],
        ["data", "stats", "symbols"],
        ["data", "anomalies", "symbols", "--a", "BTCUSDT", "--b", "ETHUSDT"],
        ["data", "values", "symbols", "close"],
        ["data", "query", "symbols"],
    ],
    ids=lambda argv: argv[1],
)
def test_the_data_calls_of_a_screen_answer_without_the_folder(home: Path, argv: list[str]) -> None:
    result = CliRunner().invoke(app, [*argv, "--json", "--home", str(home)])

    envelope: dict[str, Any] = json.loads(result.stdout)
    assert envelope["ok"] is False, result.stdout
    assert "'symbols' was not found" in envelope["error"]["message"], envelope
    _no_path(result.stdout + result.stderr, home)


# -- the other messages of the same calls --------------------------------------------------------


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a file whatever its mode")
def test_a_file_that_cannot_be_read_is_named_without_its_folder(home: Path) -> None:
    (home / "data" / "locked.csv").write_text("x", encoding="utf-8")
    (home / "data" / "locked.csv").chmod(0)
    (home / "data" / "sealed.parquet").write_bytes(b"")
    (home / "data" / "sealed.parquet").chmod(0)
    (home / "data" / "good.parquet").write_bytes(b"")
    (home / "data" / "good.meta.json").write_text("{}", encoding="utf-8")
    (home / "data" / "good.meta.json").chmod(0)
    try:
        for argv in (["data", "show", "good"], ["data", "stats", "good"]):
            result = CliRunner().invoke(app, [*argv, "--json", "--home", str(home)])
            _no_path(result.stdout + result.stderr, home)
    finally:
        for name in ("locked.csv", "sealed.parquet", "good.meta.json"):
            (home / "data" / name).chmod(0o600)


def test_the_text_of_an_error_loses_the_folders() -> None:
    from vector_trading.services.data_errors import plain

    assert plain(PermissionError(13, "Permission denied", "/home/ann/vth/data/a.json")) == (
        "[Errno 13] Permission denied: 'a.json'"
    )
    polars = (
        "Permission denied (os error 13): ...ann/vth/data/a.csv "
        "(set POLARS_VERBOSE=1 to see full path)"
    )
    assert plain(polars) == "Permission denied (os error 13): a.csv"
    assert plain("parquet: File out of specification") == "parquet: File out of specification"


def test_a_long_run_of_slashes_is_scrubbed_at_once() -> None:
    import time

    from vector_trading.services.data_errors import plain

    started = time.perf_counter()
    for text in ("/" * 100_000, "/a" * 50_000, "x /" * 50_000):
        plain(text)

    assert time.perf_counter() - started < 2.0
