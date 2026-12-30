"""What an empty chat suggests, by what the home has: ``suggestions`` of ``chat sessions list``."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from vector_trading.cli.main import app
from vector_trading.services.chat.suggestions import ITEMS, suggestions
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.store import Store


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return load_settings({"VT_HOME": str(tmp_path)}).ensure()


def _dataset(settings: Settings, name: str = "vn30_1d.parquet") -> None:
    (settings.data_dir / name).write_bytes(b"not read")


def _alpha(settings: Settings, name: str = "momentum.py") -> None:
    # Reading it would be an error, and running it would leave a file behind.
    mark = settings.home / "ran"
    (settings.alphas_dir / name).write_text(f"open({str(mark)!r}, 'w')\nraise SystemExit(3)\n")


def _run(settings: Settings, kind: str = "backtest", state: str = "succeeded") -> None:
    Store(settings.db_path)
    with closing(sqlite3.connect(settings.db_path)) as conn, conn:
        conn.execute(
            "INSERT INTO runs (id, kind, state, created, request_json) VALUES (?, ?, ?, ?, '{}');",
            (f"r_{kind}_{state}", kind, state, "2026-12-31T00:00:00Z"),
        )


def _basis(settings: Settings) -> str:
    found = suggestions(settings)
    assert found["items"] == list(ITEMS[found["basis"]])
    assert len(found["items"]) == 3
    return str(found["basis"])


def test_the_basis_follows_what_the_home_has(settings: Settings) -> None:
    assert _basis(settings) == "no_data"
    _dataset(settings)
    assert _basis(settings) == "no_alpha"
    _alpha(settings)
    assert _basis(settings) == "no_run"
    _run(settings)
    assert _basis(settings) == "ready"
    assert not (settings.home / "ran").exists()


def test_an_alpha_without_data_still_needs_data(settings: Settings) -> None:
    _alpha(settings)
    _run(settings)
    assert _basis(settings) == "no_data"


def test_what_is_no_dataset_no_alpha_and_no_good_backtest_does_not_count(
    settings: Settings,
) -> None:
    _dataset(settings, "vn30_1d.meta.json")
    _dataset(settings, ".hidden.parquet")
    (settings.data_dir / "folder.parquet").mkdir()
    assert _basis(settings) == "no_data"
    _dataset(settings, "prices.csv")
    _alpha(settings, "_helpers.py")
    _alpha(settings, "notes.txt")
    assert _basis(settings) == "no_alpha"
    _alpha(settings)
    _run(settings, state="failed")
    _run(settings, kind="optimize")
    assert _basis(settings) == "no_run"


def test_a_missing_folder_and_a_broken_run_store_never_fail(settings: Settings) -> None:
    settings.data_dir.rename(settings.home / "moved")
    assert _basis(settings) == "no_data"
    (settings.home / "moved").rename(settings.data_dir)
    _dataset(settings)
    _alpha(settings)
    settings.db_path.write_bytes(b"this is no database")
    assert _basis(settings) == "no_run"


def _listed(home: Path, *options: str) -> dict[str, Any]:
    result = CliRunner().invoke(
        app, ["chat", "sessions", "list", *options, "--home", str(home), "--json"]
    )
    assert result.exit_code == 0, result.output
    data: dict[str, Any] = json.loads(result.stdout)["data"]
    return data


def test_the_list_of_chats_has_them_for_the_person_and_not_for_an_agent(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _listed(settings.home)
    assert data == {
        "items": [],
        "suggestions": {
            "basis": "no_data",
            "items": [
                "Help me get my first dataset",
                "What can you do for me here?",
                "What data do I need for a first test?",
            ],
        },
    }

    monkeypatch.setenv("VT_BOT_ID", "scout")
    assert _listed(settings.home, "--bot", "scout") == {"items": []}
